"""Discord Rich Presence: "Listening to <your app>" with the song, the artist,
the cover and a progress bar, through Discord's local IPC socket.

No dependency: the protocol is a few framed JSON messages over
``discord-ipc-N`` (a Unix socket in ``$XDG_RUNTIME_DIR`` / ``/tmp``, also the
Flatpak and Snap paths; a named pipe on Windows). Discord needs the id of an
"application" (https://discord.com/developers/applications, free): its name is
what Discord shows after "Listening to". It is ``discord_app_id`` in
spt_config.json (Settings > Scrobbling & stats > Discord); without it, or with
Discord closed, nothing happens.

Everything runs on one worker thread: ``update()`` only stores the latest
state, never blocks, and only a real change (song, play/pause, a seek) is sent.
"""

from __future__ import annotations

import json
import os
import socket
import struct
import sys
import threading
import time
import uuid
from typing import Optional

from ..config import logger

OP_HANDSHAKE, OP_FRAME, OP_CLOSE = 0, 1, 2
ACTIVITY_LISTENING = 2
RETRY_S = 20.0               # Discord not running: look again this often
SEEK_JUMP_MS = 3000          # a position this far from the expected one = a seek


def ipc_paths() -> list:
    if sys.platform.startswith("win"):
        return [rf"\\?\pipe\discord-ipc-{i}" for i in range(10)]
    bases = []
    for var in ("XDG_RUNTIME_DIR", "TMPDIR", "TMP", "TEMP"):
        v = os.environ.get(var)
        if v and v not in bases:
            bases.append(v)
    if "/tmp" not in bases:
        bases.append("/tmp")
    dirs = []
    for b in bases:
        dirs += [b, os.path.join(b, "app", "com.discordapp.Discord"), os.path.join(b, "snap.discord"),
                 os.path.join(b, ".flatpak", "dev.vencord.Vesktop", "xdg-run")]
    return [os.path.join(d, f"discord-ipc-{i}") for d in dirs for i in range(10)]


class _Conn:
    """One open IPC connection (socket or Windows pipe)."""

    def __init__(self, path: str):
        self.path = path
        if sys.platform.startswith("win"):
            self._f = open(path, "r+b", buffering=0)
            self._s = None
        else:
            self._s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            self._s.settimeout(3.0)
            self._s.connect(path)
            self._f = None

    def send(self, op: int, payload: dict) -> None:
        data = json.dumps(payload, separators=(",", ":")).encode("utf-8")
        msg = struct.pack("<II", op, len(data)) + data
        if self._s is not None:
            self._s.sendall(msg)
        else:
            self._f.write(msg); self._f.flush()

    def _read(self, n: int) -> bytes:
        buf = b""
        while len(buf) < n:
            chunk = self._s.recv(n - len(buf)) if self._s is not None else self._f.read(n - len(buf))
            if not chunk:
                raise ConnectionError("discord closed the connection")
            buf += chunk
        return buf

    def recv(self) -> tuple:
        op, size = struct.unpack("<II", self._read(8))
        if size > 1_000_000:
            # Anything can sit on the socket path: never read a forged 4 GiB (F3C-13).
            raise ConnectionError(f"discord frame too large ({size} bytes)")
        return op, json.loads(self._read(size).decode("utf-8") or "{}")

    def close(self) -> None:
        for c in (self._s, self._f):
            try:
                if c is not None:
                    c.close()
            except Exception:
                pass


def build_activity(track: dict, pos_ms: int, dur_ms: int, *, now: Optional[float] = None,
                   provider: str = "") -> dict:
    """The SET_ACTIVITY payload for a playing track (pure: tested without Discord)."""
    now = time.time() if now is None else now
    name = str(track.get("name") or "")[:128] or "—"
    # "name": null in an artist made join() raise and dropped the connection (F3C-5).
    artists = ", ".join(str(a.get("name")) for a in (track.get("artists") or [])
                        if isinstance(a, dict) and a.get("name"))
    album = track.get("album") if isinstance(track.get("album"), dict) else {}
    act = {"type": ACTIVITY_LISTENING, "details": name.ljust(2)[:128],
           "state": (artists or provider or " ")[:128].ljust(2)}
    if dur_ms and dur_ms > 0:
        start = int((now - pos_ms / 1000.0) * 1000)
        act["timestamps"] = {"start": start, "end": start + int(dur_ms)}
    img = ""
    for i in (album.get("images") or []):
        if isinstance(i, dict) and str(i.get("url") or "").startswith("https://"):
            img = i["url"]; break
    assets = {}
    if img:
        assets["large_image"] = img
    if album.get("name"):
        assets["large_text"] = str(album["name"])[:128].ljust(2)
    if assets:
        act["assets"] = assets
    return act


class DiscordPresence:
    def __init__(self, app_id: str, *, connect=None, clock=time.time, mono=time.monotonic):
        self.app_id = str(app_id or "").strip()
        self._connect = connect or self._open
        self._clock, self._mono = clock, mono
        self._lock = threading.Lock()
        self._wake = threading.Event()
        self._want: Optional[tuple] = None          # (track, pos, dur, playing, provider, at_mono)
        self._sent_key = None
        self._conn: Optional[_Conn] = None
        self._next_try = 0.0
        self._stop = False
        self._thread: Optional[threading.Thread] = None
        self.sent = 0

    # -- public (any thread, never blocks) --------------------------------- #
    def update(self, track: Optional[dict], pos_ms: int, dur_ms: int, playing: bool, provider: str = "") -> None:
        with self._lock:
            self._want = (dict(track) if track else None, int(pos_ms or 0), int(dur_ms or 0), bool(playing),
                          provider, self._mono())
        self._ensure_thread()
        self._wake.set()

    def close(self, wait: float = 0.0) -> None:
        """Stop the worker; it clears the presence on its way out. ``wait`` > 0
        (at app exit) gives it that long to do so before the process ends (L4-16)."""
        self._stop = True
        self._wake.set()
        t = self._thread
        if wait > 0 and t is not None and t.is_alive() and t is not threading.current_thread():
            t.join(wait)

    # -- worker -------------------------------------------------------------- #
    def _ensure_thread(self) -> None:
        if self._thread is None or not self._thread.is_alive():
            self._thread = threading.Thread(target=self._loop, name="spt-discord", daemon=True)
            self._thread.start()

    def _loop(self) -> None:
        while not self._stop:
            self._wake.wait(RETRY_S)
            self._wake.clear()
            if self._stop:
                break
            try:
                self.step()
            except Exception:
                logger.debug("discord: step failed", exc_info=True)
                self._drop()
        if self._conn is not None:
            try:
                self._send_activity(None)
            except Exception:
                pass
            self._drop()

    def _key(self, want) -> Optional[tuple]:
        if want is None or want[0] is None or not want[3]:
            return ("clear",)
        track, pos, dur, _playing, _prov, at = want
        # Where the song "started" in wall time (ms): stable while it just plays
        # on, moves on a seek. Compared with a tolerance in _same, not rounded to
        # buckets: jitter at a bucket edge re-sent the activity again and again (L4-16).
        start = self._clock() - (self._mono() - at) - pos / 1000.0
        return (track.get("id") or track.get("uri") or track.get("name"), int(start * 1000))

    @staticmethod
    def _same(key, sent) -> bool:
        if key is None or sent is None or len(key) != len(sent):
            return key == sent
        if key == ("clear",):
            return sent == ("clear",)
        return key[0] == sent[0] and abs(key[1] - sent[1]) <= SEEK_JUMP_MS

    def step(self) -> None:
        """Send the latest state if it changed (worker thread; public for tests)."""
        with self._lock:
            want = self._want
        key = self._key(want)
        if self._same(key, self._sent_key):
            return
        if self._conn is None and not self._open_conn():
            return
        if key == ("clear",):
            self._send_activity(None)
        else:
            track, pos, dur, _p, prov, at = want
            pos = pos + int((self._mono() - at) * 1000)
            self._send_activity(build_activity(track, pos, dur, now=self._clock(), provider=prov))
        self._sent_key = key
        self.sent += 1

    def _open(self, path: str) -> _Conn:
        return _Conn(path)

    def _open_conn(self) -> bool:
        if not self.app_id or self._mono() < self._next_try:
            return False
        for path in ipc_paths():
            if not sys.platform.startswith("win") and not os.path.exists(path):
                continue
            c = None
            try:
                c = self._connect(path)
                c.send(OP_HANDSHAKE, {"v": 1, "client_id": self.app_id})
                op, data = c.recv()
                if op == OP_CLOSE or (data or {}).get("evt") == "ERROR":
                    logger.info("discord: handshake refused: %s", (data or {}).get("message") or data)
                    c.close()
                    self._next_try = self._mono() + RETRY_S * 6     # wrong id: do not hammer
                    return False
                self._conn = c
                self._sent_key = None
                logger.info("discord: connected (%s)", path)
                return True
            except Exception:
                logger.debug("discord: %s not usable", path, exc_info=True)
                if c is not None:
                    c.close()          # a handshake that failed half-way (L4-16)
        self._next_try = self._mono() + RETRY_S
        return False

    def _send_activity(self, activity: Optional[dict]) -> None:
        payload = {"cmd": "SET_ACTIVITY", "args": {"pid": os.getpid()}, "nonce": str(uuid.uuid4())}
        if activity is not None:
            payload["args"]["activity"] = activity
        try:
            self._conn.send(OP_FRAME, payload)
            self._conn.recv()
        except Exception:
            self._drop()
            raise

    def _drop(self) -> None:
        if self._conn is not None:
            self._conn.close()
        self._conn = None
        self._sent_key = None
