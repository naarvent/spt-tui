"""macOS media controls ("Now Playing"): the macOS counterpart of the MPRIS server
(spt_tui/integrations/mpris_server.py) and of SMTC on Windows (spt_tui/integrations/smtc_server.py), with
the same small interface, so app/mpris_view.py uses one or another.

With it the keyboard's media keys (F7/F8/F9, AirPods, headphones) reach the app,
and Control Center's Now Playing box and the lock screen show the song, its
cover and its position, with play/pause, next, previous and seeking.

How
---
Apple's public MediaPlayer framework, through PyObjC
(``pyobjc-framework-MediaPlayer``, installed on macOS only):

* ``MPNowPlayingInfoCenter.defaultCenter()`` gets the song
  (``setNowPlayingInfo_``) and, on macOS, the playback state explicitly
  (``setPlaybackState_``): macOS cannot infer it from an audio session.
* ``MPRemoteCommandCenter.sharedCommandCenter()`` delivers the buttons: a
  handler per command (``addTargetWithHandler_``) that returns
  ``MPRemoteCommandHandlerStatusSuccess`` (0).
* Those callbacks need a live Cocoa run loop and an initialised
  ``NSApplication`` (activation policy Prohibited: no Dock icon, no menu bar).

Textual owns this process's main thread (asyncio), so all of that runs in a
small HELPER PROCESS (``python -m spt_tui.integrations.macos_nowplaying``) whose main thread
is the Cocoa run loop. The app talks to it through pipes, one JSON object per
line: state goes in on stdin, button presses come back on stdout. The helper
quits when its stdin closes (the app exited or died), so it never outlives it.
Without PyObjC (or on another OS) the server simply stays off: no error.

Sources consulted (2026-11-24):
* Apple: MPNowPlayingInfoCenter, MPRemoteCommandCenter,
  MPNowPlayingPlaybackState (macOS 10.12.2+), MPChangePlaybackPositionCommandEvent
  (developer.apple.com/documentation/mediaplayer/...).
* Apple Developer Forums 772758 / 685333 ("On macOS you need to update the
  playing state on MPNowPlayingInfoCenter").
* PyObjC gist by cosven (gist.github.com/cosven/22c519d7d82a5c205824d0258dc531a5):
  defaultCenter / sharedCommandCenter, handlers returning 0, NSRunLoop.
* spotatui (a Rust terminal Spotify client), src/infra/macos_media.rs:
  NSApplication.sharedApplication + setActivationPolicy(Prohibited) "to route
  media key events", NSRunLoop.runUntilDate ticks, the same six commands.
NOT verified on a real Mac (no Mac available): see the review notes.
"""

from __future__ import annotations

import json
import logging
import os
import queue
import subprocess
import sys
import threading
import time
from typing import Callable, Optional

logger = logging.getLogger("spt_tui")

SEEK_JUMP_MS = 2000
COMMANDS = ("play", "pause", "playpause", "next", "previous", "stop")
MAX_COVER_BYTES = 8 * 1024 * 1024

# Raw values (MediaPlayer headers), used when PyObjC does not export the names.
STATE_PLAYING, STATE_PAUSED, STATE_STOPPED = 1, 2, 3
HANDLER_SUCCESS, HANDLER_FAILED = 0, 200
ACTIVATION_PROHIBITED = 2


def _cover_url(track: Optional[dict]) -> str:
    album = (track or {}).get("album") if isinstance((track or {}).get("album"), dict) else {}
    for img in album.get("images") or []:
        if not isinstance(img, dict):
            continue
        url = str(img.get("url") or "")
        if url.startswith(("https://", "http://", "file://")):
            return url
    return ""


def pyobjc_available() -> bool:
    """Whether the helper could import what it needs (cheap: no import)."""
    import importlib.util
    try:
        return all(importlib.util.find_spec(m) is not None for m in ("MediaPlayer", "AppKit", "Foundation"))
    except Exception:
        return False


# ============================================================ the app's side
def messages_for(st: dict, sent: dict, now: float) -> list:
    """What the helper must be told for state ``st`` given what was already
    sent (``sent`` is updated). Pure: the tests drive it directly."""
    out = []
    t = st.get("track")
    if not t:
        if sent.get("key") is not None:
            out.append({"op": "clear"})
            sent.clear()
        return out
    key = (t.get("id") or t.get("uri"), t.get("name"))
    artists = [a.get("name", "") for a in (t.get("artists") or []) if isinstance(a, dict)]
    album = t.get("album") if isinstance(t.get("album"), dict) else {}
    meta = {"op": "meta", "title": str(t.get("name") or ""),
            "artist": ", ".join(a for a in artists if a), "album": str(album.get("name") or ""),
            "duration": round(max(0, int(st.get("dur_ms") or 0)) / 1000.0, 3), "cover": _cover_url(t)}
    meta_key = (key, meta["artist"], meta["album"], meta["duration"], meta["cover"])
    new_song = key != sent.get("key")
    if meta_key != sent.get("meta_key"):
        out.append(meta)
        sent["meta_key"] = meta_key
    playing = bool(st.get("playing"))
    pos = max(0, int(st.get("pos_ms") or 0))
    expected = sent.get("pos_ms", 0) + ((now - sent.get("pos_at", now)) * 1000 if sent.get("playing") else 0)
    can_seek = bool(st.get("can_seek", True))
    if (new_song or out or playing != sent.get("playing") or can_seek != sent.get("can_seek")
            or abs(pos - expected) > SEEK_JUMP_MS):
        out.append({"op": "state", "playing": playing, "position": round(pos / 1000.0, 3),
                    "can_seek": can_seek})
        sent.update(playing=playing, pos_ms=pos, pos_at=now, can_seek=can_seek)
    sent["key"] = key
    return out


class NowPlayingServer:
    """Same interface as MprisServer / SmtcServer: ``start()``, ``update(...)``,
    ``stop()``; button presses call ``on_command(name, *args)`` from a reader
    thread (the app hops to its UI thread itself)."""

    def __init__(self, on_command: Callable[..., None], *, spawn: Optional[Callable] = None,
                 available: Optional[Callable[[], bool]] = None, mono: Callable[[], float] = time.monotonic):
        self.on_command = on_command
        self._spawn = spawn
        self._available = available or pyobjc_available
        self._mono = mono
        self._lock = threading.Lock()
        self._jobs: "queue.Queue" = queue.Queue()
        self._state = {"track": None, "pos_ms": 0, "dur_ms": 0, "playing": False, "can_seek": True}
        self._sent: dict = {}
        self.proc = None
        self.running = False
        self.error: Optional[str] = None

    # -- lifecycle ------------------------------------------------------------ #
    def _default_spawn(self):
        pkg_parent = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        env = dict(os.environ)
        env["PYTHONPATH"] = os.pathsep.join([pkg_parent] + ([env["PYTHONPATH"]] if env.get("PYTHONPATH") else []))
        env["PYTHONUNBUFFERED"] = "1"
        return subprocess.Popen([sys.executable, "-m", "spt_tui.integrations.macos_nowplaying"],
                                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                text=True, encoding="utf-8", errors="replace", bufsize=1, env=env)

    def start(self, wait: Optional[float] = None) -> bool:
        """Spawn the helper. Never blocks the UI (``wait`` is accepted for
        interface parity and ignored: readiness is reported asynchronously)."""
        if self._spawn is None:
            if sys.platform != "darwin":
                return False
            if getattr(sys, "frozen", False):
                return False                 # no `python -m` in a frozen build
            if not self._available():
                logger.info("nowplaying: PyObjC (pyobjc-framework-MediaPlayer) not installed; media keys off")
                return False
        try:
            self.proc = (self._spawn or self._default_spawn)()
        except Exception as exc:
            logger.info("nowplaying: helper could not start (%s)", exc)
            return False
        self.running = True
        threading.Thread(target=self._reader, name="spt-nowplaying-in", daemon=True).start()
        threading.Thread(target=self._writer, name="spt-nowplaying-out", daemon=True).start()
        return True

    def stop(self) -> None:
        self._jobs.put(None)
        p, self.proc = self.proc, None
        self.running = False
        if p is None:
            return
        try:
            if p.stdin:
                p.stdin.close()             # EOF: the helper clears Now Playing and quits
        except Exception:
            pass
        try:
            p.wait(timeout=1.5)
        except Exception:
            try:
                p.terminate()
                p.wait(timeout=1.0)
            except Exception:
                logger.debug("nowplaying: helper did not exit", exc_info=True)

    # -- state from the app (UI thread; never blocks) -------------------------- #
    def update(self, track: Optional[dict], pos_ms: int, dur_ms: int, playing: bool, *,
               shuffle: bool = False, repeat: str = "off", volume=None, can_seek: bool = True) -> None:
        # shuffle / repeat / volume: Now Playing on macOS shows none of them.
        with self._lock:
            self._state = {"track": dict(track) if track else None, "pos_ms": int(pos_ms or 0),
                           "dur_ms": int(dur_ms or 0), "playing": bool(playing), "can_seek": bool(can_seek)}
        if self.running:
            self._jobs.put("sync")

    def _writer(self) -> None:
        while True:
            job = self._jobs.get()
            if job is None:
                return
            while not self._jobs.empty():            # only the latest state matters
                if self._jobs.get_nowait() is None:
                    return
            p = self.proc
            if p is None:
                return
            with self._lock:
                st = dict(self._state)
            try:
                for msg in messages_for(st, self._sent, self._mono()):
                    p.stdin.write(json.dumps(msg, ensure_ascii=False) + "\n")
                p.stdin.flush()
            except Exception:
                logger.info("nowplaying: helper gone; media keys off")
                self.running = False
                return

    def _reader(self) -> None:
        p = self.proc
        try:
            for line in p.stdout:
                try:
                    msg = json.loads(line)
                except ValueError:
                    continue
                if not isinstance(msg, dict):
                    continue
                if "error" in msg:
                    self.error = str(msg["error"])[:300]
                    logger.info("nowplaying: helper failed: %s", self.error)
                    continue
                if msg.get("ready"):
                    logger.info("nowplaying: macOS media controls ready")
                    continue
                self._dispatch(msg)
        except Exception:
            logger.debug("nowplaying: reader stopped", exc_info=True)
        self.running = False

    def _dispatch(self, msg: dict) -> None:
        name = msg.get("cmd")
        if name in COMMANDS:
            self.on_command(name)
        elif name == "seek":
            try:
                ms = int(float(msg.get("ms")))
            except (TypeError, ValueError):
                return
            self.on_command("seek", max(0, ms))


# ============================================================ the helper process
def load_pyobjc():
    """The PyObjC modules the helper needs, as one namespace (tests pass a fake)."""
    from types import SimpleNamespace
    import AppKit                   # type: ignore  # pyobjc-framework-Cocoa
    import Foundation               # type: ignore
    import MediaPlayer              # type: ignore  # pyobjc-framework-MediaPlayer
    return SimpleNamespace(AppKit=AppKit, Foundation=Foundation, MP=MediaPlayer)


def _fetch_cover(url: str) -> Optional[bytes]:
    if url.startswith("file://"):
        from urllib.parse import unquote, urlparse
        path = unquote(urlparse(url).path)
        with open(path, "rb") as fh:
            return fh.read(MAX_COVER_BYTES + 1)[:MAX_COVER_BYTES]
    import urllib.request
    req = urllib.request.Request(url, headers={"User-Agent": "spt-tui"})
    with urllib.request.urlopen(req, timeout=10) as r:          # noqa: S310 (http/https/file only)
        data = r.read(MAX_COVER_BYTES + 1)
    return None if len(data) > MAX_COVER_BYTES else data


class Helper:
    """Runs in the helper process. Every Cocoa call happens on its main thread
    (``run``); the stdin reader and cover downloads only feed ``self.inbox``."""

    def __init__(self, ns, out, *, fetch: Callable[[str], Optional[bytes]] = _fetch_cover):
        self.ns = ns
        self.out = out
        self.fetch = fetch
        self.inbox: "queue.Queue" = queue.Queue()
        self.info: dict = {}
        self.cover_url = ""
        self._out_lock = threading.Lock()
        mp = ns.MP
        self.center = mp.MPNowPlayingInfoCenter.defaultCenter()
        self.cc = mp.MPRemoteCommandCenter.sharedCommandCenter()

    def _const(self, name: str, default):
        return getattr(self.ns.MP, name, default)

    def emit(self, obj: dict) -> None:
        with self._out_lock:
            self.out.write(json.dumps(obj) + "\n")
            self.out.flush()

    def setup(self) -> None:
        ak = self.ns.AppKit
        app = ak.NSApplication.sharedApplication()
        app.setActivationPolicy_(getattr(ak, "NSApplicationActivationPolicyProhibited", ACTIVATION_PROHIBITED))
        cc = self.cc
        for name, getter in (("play", "playCommand"), ("pause", "pauseCommand"),
                             ("playpause", "togglePlayPauseCommand"), ("next", "nextTrackCommand"),
                             ("previous", "previousTrackCommand"), ("stop", "stopCommand")):
            cmd = getattr(cc, getter)()
            cmd.setEnabled_(True)
            cmd.addTargetWithHandler_(self._handler(name))
        pos = cc.changePlaybackPositionCommand()
        pos.setEnabled_(True)
        pos.addTargetWithHandler_(self._seek_handler)

    def _handler(self, name: str):
        def handle(_event):
            try:
                self.emit({"cmd": name})
                return self._const("MPRemoteCommandHandlerStatusSuccess", HANDLER_SUCCESS)
            except Exception:
                return self._const("MPRemoteCommandHandlerStatusCommandFailed", HANDLER_FAILED)
        return handle

    def _seek_handler(self, event):
        try:
            self.emit({"cmd": "seek", "ms": int(float(event.positionTime()) * 1000)})
            return self._const("MPRemoteCommandHandlerStatusSuccess", HANDLER_SUCCESS)
        except Exception:
            return self._const("MPRemoteCommandHandlerStatusCommandFailed", HANDLER_FAILED)

    # -- messages from the app (main thread) --------------------------------- #
    def apply(self, msg: dict) -> None:
        op = msg.get("op")
        k = self._const
        if op == "meta":
            self.info = {
                k("MPMediaItemPropertyTitle", "title"): str(msg.get("title") or ""),
                k("MPMediaItemPropertyArtist", "artist"): str(msg.get("artist") or ""),
                k("MPMediaItemPropertyAlbumTitle", "albumTitle"): str(msg.get("album") or ""),
                k("MPMediaItemPropertyPlaybackDuration", "playbackDuration"): float(msg.get("duration") or 0.0),
                k("MPNowPlayingInfoPropertyMediaType", "MPNowPlayingInfoPropertyMediaType"):
                    k("MPNowPlayingInfoMediaTypeAudio", 1),
            }
            self.center.setNowPlayingInfo_(dict(self.info))
            url = str(msg.get("cover") or "")
            self.cover_url = url
            if url:
                threading.Thread(target=self._load_cover, args=(url,), daemon=True).start()
        elif op == "state":
            playing = bool(msg.get("playing"))
            self.info[k("MPNowPlayingInfoPropertyElapsedPlaybackTime", "elapsed")] = float(msg.get("position") or 0.0)
            self.info[k("MPNowPlayingInfoPropertyPlaybackRate", "rate")] = 1.0 if playing else 0.0
            self.center.setNowPlayingInfo_(dict(self.info))
            self.center.setPlaybackState_(k("MPNowPlayingPlaybackStatePlaying", STATE_PLAYING) if playing
                                          else k("MPNowPlayingPlaybackStatePaused", STATE_PAUSED))
            self.cc.changePlaybackPositionCommand().setEnabled_(bool(msg.get("can_seek", True)))
        elif op == "clear":
            self.clear()
        elif op == "cover":                   # internal: a downloaded cover (from _load_cover)
            if msg.get("url") != self.cover_url or not self.info:
                return
            art = self._artwork(msg.get("data") or b"")
            if art is not None:
                self.info[k("MPMediaItemPropertyArtwork", "artwork")] = art
                self.center.setNowPlayingInfo_(dict(self.info))

    def clear(self) -> None:
        self.info = {}
        self.cover_url = ""
        self.center.setNowPlayingInfo_(None)
        self.center.setPlaybackState_(self._const("MPNowPlayingPlaybackStateStopped", STATE_STOPPED))

    def _load_cover(self, url: str) -> None:
        try:
            data = self.fetch(url)
        except Exception:
            return
        if data:
            self.inbox.put({"op": "cover", "url": url, "data": data})

    def _artwork(self, data: bytes):
        try:
            fd, ak = self.ns.Foundation, self.ns.AppKit
            img = ak.NSImage.alloc().initWithData_(fd.NSData.dataWithBytes_length_(data, len(data)))
            if img is None:
                return None
            # requestHandler: a block (CGSize) -> NSImage; the same image for any size.
            return self.ns.MP.MPMediaItemArtwork.alloc().initWithBoundsSize_requestHandler_(
                img.size(), lambda _size: img)
        except Exception:
            return None

    # -- the loop ----------------------------------------------------------------- #
    def read_stdin(self, stream) -> None:
        try:
            for line in stream:
                try:
                    msg = json.loads(line)
                except ValueError:
                    continue
                if isinstance(msg, dict) and msg.get("op") in ("meta", "state", "clear"):
                    self.inbox.put(msg)
        except Exception:
            pass
        self.inbox.put(None)                     # EOF: the app is gone

    def run(self, stream, *, tick: float = 0.1, max_ticks: Optional[int] = None) -> None:
        fd = self.ns.Foundation
        threading.Thread(target=self.read_stdin, args=(stream,), daemon=True).start()
        loop = fd.NSRunLoop.currentRunLoop()
        n = 0
        while True:
            try:
                while True:
                    msg = self.inbox.get_nowait()
                    if msg is None:
                        self.clear()
                        return
                    try:
                        self.apply(msg)
                    except Exception as exc:
                        self.emit({"error": f"apply {msg.get('op')}: {type(exc).__name__}: {exc}"})
            except queue.Empty:
                pass
            # Let Cocoa deliver the media-key / Control Center events to the handlers.
            loop.runUntilDate_(fd.NSDate.dateWithTimeIntervalSinceNow_(tick))
            n += 1
            if max_ticks is not None and n >= max_ticks:
                return


def helper_main(stdin=None, stdout=None, *, load: Callable = load_pyobjc) -> int:
    stdin = stdin if stdin is not None else sys.stdin
    stdout = stdout if stdout is not None else sys.stdout
    try:
        h = Helper(load(), stdout)
        h.setup()
    except Exception as exc:
        try:
            stdout.write(json.dumps({"error": f"{type(exc).__name__}: {exc}"}) + "\n")
            stdout.flush()
        except Exception:
            pass
        return 1
    h.emit({"ready": True})
    h.run(stdin)
    return 0


if __name__ == "__main__":
    sys.exit(helper_main())
