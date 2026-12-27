"""A small ``mpv`` controller shared by the Subsonic and YouTube Music providers.

mpv runs as our own subprocess (``--idle --no-video``) and is driven through its
JSON IPC socket (``--input-ipc-server``): one JSON object per line, each
command tagged with a ``request_id`` so its reply can be told apart from the
asynchronous events mpv also writes to the socket.

The player owns: launching mpv lazily on first use, the playlist (mpv's own
playlist *is* the queue), pause / seek / volume, reading position and duration
for the progress bar, and cleaning the subprocess up on ``close()`` (also
registered with ``atexit`` so a crash does not leave an orphan mpv playing).

Every outside touch point — process factory, socket connector, ``which``,
clock and sleep — is injectable, so the tests need neither mpv nor audio.

Transport: a Unix domain socket on Linux/macOS, a Windows named pipe
(the ``pipe`` namespace, see ``PIPE_PREFIX``) on Windows. Both expose the same tiny interface
(``sendall`` / ``recv`` with timeout / ``close``), so everything above the
connector is platform-independent.
"""

from __future__ import annotations

import atexit
import json
import os
import re
import shutil
import socket
import stat
import subprocess
import tempfile
import threading
import time
from typing import Callable, Iterable, List, Optional

from ..config import logger
from ..i18n import t as _t


_MPV_LOG_WARNED = False       # one warning per run (C15)

# C15: query parameters that carry credentials (Subsonic u/p/t/s, tokens, API
# keys). Their values are replaced with *** before the mpv log reaches disk.
_SECRET_PARAM = re.compile(
    r"(?i)([?&;](?:u|p|t|s|password|pass|passwd|token|salt|apikey|api_key|access_token|key"
    r"|auth|sid|session|[a-z_-]*token)=)"
    r"[^&\s\"'<>;]*")
# user:password@ in a URL, and credential headers (L1-7).
_SECRET_USERINFO = re.compile(r"(?<=://)[^/\s@:\"'<>]+:[^/\s@\"'<>]*@")
_SECRET_HEADER = re.compile(r"(?i)\b((?:authorization|cookie|x-plex-token)\s*[:=]\s*)[^\r\n,\"']+")


def redact_secrets(text: str) -> str:
    """``text`` with credential query parameters, URL user:password and
    credential headers masked (C15, L1-7)."""
    out = _SECRET_PARAM.sub(r"\1***", text or "")
    out = _SECRET_USERINFO.sub("***@", out)
    return _SECRET_HEADER.sub(r"\1***", out)


def _start_log_relay(log_path: str) -> Optional[str]:
    """POSIX: create a FIFO for mpv's ``--log-file`` and a daemon thread that
    copies each line, redacted, to ``log_path`` (appending). Returns the FIFO
    path, or None where FIFOs do not exist (Windows: mpv writes the log
    itself and only the warning protects it)."""
    if not hasattr(os, "mkfifo"):
        return None
    try:
        # A log file that cannot be written must not stop mpv from starting (the
        # relay would close the FIFO and mpv quit at once, L1-6): no log then.
        with open(log_path, "a", encoding="utf-8"):
            pass
    except OSError as exc:
        logger.warning("SPT_MPV_LOG: cannot write %s (%s); mpv runs without its log", log_path, exc)
        return ""
    try:
        d = tempfile.mkdtemp(prefix="spt-mpvlog-")
        fifo = os.path.join(d, "mpv.log")
        os.mkfifo(fifo, 0o600)
    except OSError:
        logger.debug("mpv log relay: no FIFO", exc_info=True)
        return None

    def relay():
        try:
            with open(fifo, "r", encoding="utf-8", errors="replace") as src, \
                    open(log_path, "a", encoding="utf-8") as out:
                for line in src:
                    out.write(redact_secrets(line))
                    out.flush()
        except Exception:
            logger.debug("mpv log relay stopped", exc_info=True)
        finally:
            shutil.rmtree(d, ignore_errors=True)

    threading.Thread(target=relay, name="mpv-log-relay", daemon=True).start()
    return fifo


def _release_log_relay(fifo: Optional[str]) -> None:
    """mpv never opened the FIFO (it did not start): open and close its write
    end so the relay thread sees EOF, ends and removes its folder (L1-6)."""
    if not fifo:
        return
    end = time.monotonic() + 1.0
    while time.monotonic() < end:
        try:
            fd = os.open(fifo, os.O_WRONLY | os.O_NONBLOCK)
        except OSError:          # ENXIO: the relay is not reading yet; ENOENT: it is gone
            if not os.path.exists(fifo):
                return
            time.sleep(0.02)
            continue
        os.close(fd)
        return


def _sweep_orphan_sockets(base: str) -> None:
    """L1-1: an mpv left by a spt that was killed (SIGKILL, crash: atexit never
    ran) idles, or keeps playing, for ever. Its socket name carries the dead
    pid: ask that mpv to quit and remove the socket. Sockets of a pid that is
    still alive (another spt running) are left alone. Never raises.
    POSIX only: Windows uses named pipes, and there os.kill(pid, 0) would
    terminate the process it was meant to probe (pid_alive never signals)."""
    from ..system import platform_support as plat
    if plat.is_windows():
        return
    try:
        names = os.listdir(base)
    except OSError:
        return
    for name in names:
        m = re.match(r"spt-tui-mpv-(\d+)-.+\.sock$", name)
        if not m or int(m.group(1)) == os.getpid():
            continue
        pid = int(m.group(1))
        if plat.pid_alive(pid) is not False:
            continue                      # alive (or not ours to check): keep it
        path = os.path.join(base, name)
        try:
            s = _unix_connect(path, timeout=0.5)
            try:
                s.sendall(b'{"command": ["quit"]}\n')
            finally:
                s.close()
            logger.info("mpv: asked an orphaned mpv (spt pid %d) to quit", pid)
        except OSError:
            pass
        try:
            os.unlink(path)
        except OSError:
            pass


_SWEPT = []

class MpvError(RuntimeError):
    """``closed``: mpv / its socket is gone (the caller reconnects). Decided by this
    flag, never by the message, which is translated."""

    def __init__(self, *args, closed: bool = False):
        super().__init__(*args)
        self.closed = closed


PIPE_PREFIX = r"\\.\pipe" + "\\"


def _is_pipe_path(path: str) -> bool:
    return str(path).startswith(PIPE_PREFIX)


def _unix_connect(path: str, timeout: float = 2.0):
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    s.settimeout(timeout)
    s.connect(path)
    return s


class _WinPipe:
    """Client end of a Windows named pipe with the socket-like surface MpvPlayer uses.

    ``recv`` honours a timeout by polling ``PeekNamedPipe`` (a plain ``ReadFile``
    on a pipe blocks forever if mpv stops answering), and raises ``socket.timeout``
    exactly like a socket would, so ``_read_line`` needs no Windows special case.
    A broken pipe (mpv exited) reads as EOF (``b""``), which becomes "mpv closed
    the IPC socket" and triggers the usual reconnect/restart.
    """

    POLL = 0.01
    ERROR_BROKEN_PIPE = 109
    ERROR_NO_DATA = 232
    ERROR_PIPE_NOT_CONNECTED = 233

    def __init__(self, path: str, timeout: float = 2.0):
        import ctypes
        from ctypes import wintypes
        self._ct = ctypes
        self._wt = wintypes
        k = ctypes.WinDLL("kernel32", use_last_error=True)
        k.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD,
                                  wintypes.LPVOID, wintypes.DWORD, wintypes.DWORD,
                                  wintypes.HANDLE]
        k.CreateFileW.restype = wintypes.HANDLE
        k.ReadFile.argtypes = [wintypes.HANDLE, wintypes.LPVOID, wintypes.DWORD,
                               ctypes.POINTER(wintypes.DWORD), wintypes.LPVOID]
        k.ReadFile.restype = wintypes.BOOL
        k.WriteFile.argtypes = [wintypes.HANDLE, wintypes.LPCVOID, wintypes.DWORD,
                                ctypes.POINTER(wintypes.DWORD), wintypes.LPVOID]
        k.WriteFile.restype = wintypes.BOOL
        k.PeekNamedPipe.argtypes = [wintypes.HANDLE, wintypes.LPVOID, wintypes.DWORD,
                                    ctypes.POINTER(wintypes.DWORD),
                                    ctypes.POINTER(wintypes.DWORD),
                                    ctypes.POINTER(wintypes.DWORD)]
        k.PeekNamedPipe.restype = wintypes.BOOL
        k.CloseHandle.argtypes = [wintypes.HANDLE]
        k.CloseHandle.restype = wintypes.BOOL
        self._k = k
        GENERIC_READ, GENERIC_WRITE, OPEN_EXISTING = 0x80000000, 0x40000000, 3
        h = k.CreateFileW(path, GENERIC_READ | GENERIC_WRITE, 0, None, OPEN_EXISTING, 0, None)
        if h is None or h == wintypes.HANDLE(-1).value:
            raise ctypes.WinError(ctypes.get_last_error())  # an OSError: caller retries
        self._h = h
        self._timeout = timeout

    def settimeout(self, timeout):
        self._timeout = timeout

    def sendall(self, data: bytes) -> None:
        ct, wt = self._ct, self._wt
        view = memoryview(data)
        while len(view):
            n = wt.DWORD(0)
            buf = (ct.c_char * len(view)).from_buffer_copy(view)
            if not self._k.WriteFile(self._h, buf, len(view), ct.byref(n), None):
                raise ct.WinError(ct.get_last_error())
            view = view[n.value:]

    def recv(self, size: int) -> bytes:
        ct, wt = self._ct, self._wt
        deadline = time.monotonic() + (self._timeout if self._timeout is not None else 1e9)
        spins = 0
        while True:
            avail = wt.DWORD(0)
            if not self._k.PeekNamedPipe(self._h, None, 0, None, ct.byref(avail), None):
                err = ct.get_last_error()
                if err in (self.ERROR_BROKEN_PIPE, self.ERROR_NO_DATA,
                           self.ERROR_PIPE_NOT_CONNECTED):
                    return b""
                raise ct.WinError(err)
            if avail.value:
                n = min(int(size), avail.value)
                buf = ct.create_string_buffer(n)
                got = wt.DWORD(0)
                if not self._k.ReadFile(self._h, buf, n, ct.byref(got), None):
                    err = ct.get_last_error()
                    if err in (self.ERROR_BROKEN_PIPE, self.ERROR_NO_DATA,
                               self.ERROR_PIPE_NOT_CONNECTED):
                        return b""
                    raise ct.WinError(err)
                return buf.raw[:got.value]
            if time.monotonic() >= deadline:
                raise socket.timeout("timed out")
            # mpv normally answers in well under a millisecond, so spin (yielding the
            # CPU) for the first moments instead of sleeping: a fixed 10 ms sleep
            # cost ~10 ms per command, and loading a queue is hundreds of commands.
            # Back off when the wait is long (idle event stream) to stay cheap.
            spins += 1
            time.sleep(0 if spins < 50 else 0.0005 if spins < 400 else self.POLL)

    def close(self) -> None:
        h, self._h = getattr(self, "_h", None), None
        if h:
            self._k.CloseHandle(h)


def _pipe_connect(path: str, timeout: float = 2.0):
    return _WinPipe(path, timeout)


# The private folders of _default_ipc_path's fallback (a socket path too long for
# AF_UNIX): ``spt-ipc-<spt pid>-xxxxxxxx``. Older versions called them ``spt-xxxxxxxx``.
IPC_DIR_BASE = "/tmp"
_IPC_DIR_RE = re.compile(r"spt-ipc-(\d+)-.+$")
_OLD_IPC_DIR_RE = re.compile(r"spt-[a-z0-9_]{8}$")
_OLD_IPC_DIR_AGE_S = 3600.0


def _sweep_ipc_dirs(base: str = IPC_DIR_BASE) -> None:
    """F3A-10: those folders stayed in /tmp for ever. At the first start, the ones
    of a dead spt (after telling its orphan mpv to quit) and old empty ones with
    the former name are removed. Only our own real folders, only with ``rmdir``
    (never one with something else inside). POSIX only. Never raises."""
    from ..system import platform_support as plat
    if plat.is_windows():
        return
    try:
        names = os.listdir(base)
    except OSError:
        return
    for name in names:
        m = _IPC_DIR_RE.match(name)
        if not m and not _OLD_IPC_DIR_RE.match(name):
            continue
        path = os.path.join(base, name)
        try:
            st = os.lstat(path)
            if not stat.S_ISDIR(st.st_mode) or st.st_uid != os.getuid():
                continue
            if m:
                pid = int(m.group(1))
                if pid == os.getpid() or plat.pid_alive(pid) is not False:
                    continue
                _sweep_orphan_sockets(path)
            elif time.time() - st.st_mtime < _OLD_IPC_DIR_AGE_S:
                continue        # it may have just been made by a running old version
            os.rmdir(path)
        except OSError:
            pass                # not empty, already gone, not allowed


def _default_connect(path: str):
    return _pipe_connect(path) if _is_pipe_path(path) else _unix_connect(path)


def _default_ipc_path(unique: str) -> str:
    name = f"spt-tui-mpv-{os.getpid()}-{unique}"
    if os.name == "nt":
        return PIPE_PREFIX + name
    # The per-user runtime dir (0700) when there is one: in /tmp any local user
    # could find the predictable name and drive the player.
    base = os.environ.get("XDG_RUNTIME_DIR") or ""
    if not (base and os.path.isdir(base) and os.access(base, os.W_OK)):
        base = tempfile.gettempdir()
    path = os.path.join(base, name + ".sock")
    if len(path.encode("utf-8", "replace")) > 100:
        # AF_UNIX paths stop at 104-108 bytes: a long TMPDIR made every connect
        # fail with an unclear message (L1-12). A private short folder instead.
        try:
            short = tempfile.mkdtemp(prefix=f"spt-ipc-{os.getpid()}-", dir=IPC_DIR_BASE)
            path = os.path.join(short, name + ".sock")
        except OSError:
            pass
    return path


NORMALIZE_MODES = ("off", "track", "album", "dynamic")
# "dynamic": for streams that carry no ReplayGain tags (YouTube): mpv's own
# dynamic normalizer evens out loud and quiet tracks on the fly.
DYNAMIC_FILTER = "dynaudnorm=g=5:f=250:r=0.9:p=0.5"


# Ten-band graphic equalizer (ISO octave centres, Hz) and its presets (dB per band).
EQ_BANDS = (31, 62, 125, 250, 500, 1000, 2000, 4000, 8000, 16000)
EQ_PRESETS = {
    "flat":        (0, 0, 0, 0, 0, 0, 0, 0, 0, 0),
    "bass boost":  (6, 5, 4, 2, 0, 0, 0, 0, 0, 0),
    "bass cut":    (-6, -5, -3, -1, 0, 0, 0, 0, 0, 0),
    "treble boost": (0, 0, 0, 0, 0, 1, 2, 4, 5, 6),
    "vocal":       (-2, -2, -1, 1, 3, 4, 3, 1, 0, -1),
    "rock":        (4, 3, 2, 0, -1, -1, 1, 3, 4, 4),
    "pop":         (-1, 0, 2, 3, 4, 3, 1, 0, -1, -1),
    "jazz":        (3, 2, 1, 2, -1, -1, 0, 1, 2, 3),
    "classical":   (3, 2, 1, 0, 0, 0, -1, 1, 2, 3),
    "electronic":  (5, 4, 1, 0, -2, 1, 0, 2, 4, 5),
    "loudness":    (5, 3, 0, 0, -1, 0, -1, 0, 3, 4),
    "small speakers": (-4, 2, 4, 3, 1, 0, 1, 2, 3, 2),
}
EQ_GAIN_MAX = 12.0
SPEED_MIN, SPEED_MAX = 0.5, 2.0


def eq_gains(preset: str, custom=None) -> tuple:
    """The ten gains for ``preset`` (``custom``: the user's own bands)."""
    if preset == "custom":
        try:
            vals = [max(-EQ_GAIN_MAX, min(EQ_GAIN_MAX, float(v))) for v in (custom or [])][:10]
        except (TypeError, ValueError):
            vals = []
        return tuple(vals + [0.0] * (10 - len(vals)))
    return tuple(float(v) for v in EQ_PRESETS.get(preset, EQ_PRESETS["flat"]))


def clamp_speed(value) -> float:
    try:
        v = float(value)
    except (TypeError, ValueError):
        return 1.0
    return round(max(SPEED_MIN, min(SPEED_MAX, v)), 2)


def audio_settings(cfg: Optional[dict] = None) -> dict:
    """``{"gapless", "normalize", "eq", "eq_bands", "speed"}`` from
    spt_config.json (defaults: gapless on, the rest off / flat / 1.0)."""
    if cfg is None:
        from .. import config
        cfg = config.LOCAL_CFG if isinstance(config.LOCAL_CFG, dict) else {}
    mode = str(cfg.get("normalize") or "off").lower()
    eq = str(cfg.get("eq_preset") or "flat").lower()
    return {"gapless": cfg.get("gapless", True) is not False,
            "normalize": mode if mode in NORMALIZE_MODES else "off",
            "eq": eq if eq in EQ_PRESETS or eq == "custom" else "flat",
            "eq_bands": list(cfg.get("eq_bands") or []),
            "speed": clamp_speed(cfg.get("speed", 1.0))}


def audio_filter(settings: dict) -> str:
    """mpv's ``af`` value: the dynamic normalizer and/or the equalizer, as one
    lavfi graph. Empty when neither is on."""
    filters = []
    gains = eq_gains(settings.get("eq") or "flat", settings.get("eq_bands"))
    if any(abs(g) >= 0.05 for g in gains):
        boost = max(gains)
        if boost > 0:
            # Leave headroom for the largest boost, or loud tracks clip.
            filters.append(f"volume={-boost:.1f}dB")
        filters += [f"equalizer=f={f}:t=o:w=1:g={g:.1f}"
                    for f, g in zip(EQ_BANDS, gains) if abs(g) >= 0.05]
    if (settings.get("normalize") or "off") == "dynamic":
        filters.append(DYNAMIC_FILTER)
    if len(filters) <= 1:
        return filters[0] if filters else ""
    return "lavfi=[" + ",".join(filters) + "]"


def audio_properties(settings: dict) -> dict:
    """mpv properties for those settings (the same names work as --options)."""
    gapless = bool(settings.get("gapless", True))
    mode = settings.get("normalize") or "off"
    return {
        # yes = the audio device stays open between tracks and the next file is
        # decoded ahead, so albums that run on (live, classical, mixes) do not click.
        "gapless-audio": "yes" if gapless else "no",
        "prefetch-playlist": "yes" if gapless else "no",
        "replaygain": mode if mode in ("track", "album") else "no",
        "af": audio_filter(settings),
        # Speed keeps the pitch (mpv's scaletempo, on by default).
        "speed": str(clamp_speed(settings.get("speed", 1.0))),
    }


class MpvPlayer:
    # How long to wait for mpv to create its IPC socket after spawning.
    START_TIMEOUT = 5.0
    # Per-command reply timeout.
    REPLY_TIMEOUT = 3.0
    ramping = False          # a crossfade is moving the volume (playback/crossfade.py)

    def __init__(self, *, binary: Optional[str] = None, extra_args: Iterable[str] = (),
                 socket_path: Optional[str] = None,
                 popen: Callable = subprocess.Popen,
                 connect: Optional[Callable[[str], object]] = None,
                 which: Callable[[str], Optional[str]] = shutil.which,
                 now: Callable[[], float] = time.monotonic,
                 sleep: Callable[[float], None] = time.sleep,
                 initial_volume: int = 70,
                 register_atexit: bool = True,
                 audio: Optional[dict] = None):
        self._binary = binary
        self._extra_args = list(extra_args or ())
        # Per-instance name (id) so two players in one process never collide.
        self._socket_path = socket_path or _default_ipc_path(f"{id(self):x}")
        self._popen = popen
        self._connect = connect or _default_connect
        self._which = which
        self._now = now
        self._sleep = sleep
        self._volume = max(0, min(100, int(initial_volume)))
        # Gapless / normalization (Settings > Audio). None = mpv's own defaults.
        self._audio: Optional[dict] = dict(audio) if audio else None
        self._proc = None
        self._sock = None
        self._buf = b""
        self._req = 0
        self._lock = threading.RLock()
        self._closed = False
        # end-file events with reason "error" (unplayable / removed item),
        # collected while reading replies; drained by take_errors().
        self._errors: List[dict] = []
        if register_atexit:
            atexit.register(self.close)

    # ------------------------------------------------------------------ #
    # Availability and lifecycle
    # ------------------------------------------------------------------ #
    def binary_path(self) -> Optional[str]:
        if self._binary and os.path.isfile(self._binary):
            return self._binary
        if os.name == "nt":
            # Ask for mpv.exe explicitly: a bare "mpv" resolves to mpv.com (the console
            # wrapper) first because .COM precedes .EXE in PATHEXT. The wrapper is a
            # separate process, so terminate() on it can leave the real mpv.exe
            # playing after the app exits.
            exe = self._which("mpv.exe")
            if exe:
                return exe
        return self._which("mpv")

    def unavailable_reason(self) -> Optional[str]:
        if self.binary_path() is None:
            return _t("mpv was not found on PATH (install mpv).")
        return None

    def is_available(self) -> bool:
        return self.unavailable_reason() is None

    def is_running(self) -> bool:
        p = self._proc
        return p is not None and p.poll() is None

    # mpv's own scripts for its window (--no-video: there is none), about 10 MB.
    # The user's scripts and auto profiles still load.
    LEAN_OPTIONS = ("--osc=no", "--load-osd-console=no", "--load-stats-overlay=no", "--load-select=no",
                    "--load-positioning=no", "--load-commands=no", "--load-context-menu=no")
    _lean = True          # False once an mpv that lacks one of them refused to start

    def _argv(self, binary: str) -> List[str]:
        # --ytdl-raw-options=no-playlist=: a watch URL is one track; mpv must
        # never expand it into a list and play on by itself. --keep-open=no:
        # at the end of our queue mpv goes idle (the TUI decides what is next).
        argv = [binary, "--idle=yes", "--no-video", "--no-terminal",
                "--force-window=no", "--audio-display=no", "--keep-open=no",
                "--ytdl-raw-options=no-playlist=",
                f"--volume={self._volume}",
                *(self.LEAN_OPTIONS if self._lean else ()),
                f"--input-ipc-server={self._socket_path}", *self._extra_args]
        from ..system import platform_support as plat
        if plat.is_macos() or plat.is_windows():
            # mpv grabs the media keys there by default (and, on macOS, shows its
            # own Now Playing entry): the app's controls (macos_nowplaying / SMTC)
            # must get them. The option exists only "on macOS and Windows" (mpv(1)).
            # Before the user's extra args, so those can still override it.
            argv.insert(argv.index(f"--input-ipc-server={self._socket_path}"), "--input-media-keys=no")
        if "--ytdl=no" not in self._extra_args:
            # The yt-dlp mpv runs needs a JavaScript runtime for YouTube (spt_tui/youtube/ytdlp_opts.py).
            from ..youtube import ytdlp_opts
            i = argv.index(f"--input-ipc-server={self._socket_path}")
            argv[i:i] = ytdlp_opts.mpv_args()
        if self._audio:
            argv += [f"--{k}={v}" for k, v in audio_properties(self._audio).items()]
        # Diagnostics: SPT_MPV_LOG=<file> makes mpv write a verbose log (stutters,
        # restarts, yt-dlp failures) without touching the normal quiet behaviour.
        log = os.environ.get("SPT_MPV_LOG")
        if log:
            # At this level mpv writes every URL it opens; a Subsonic stream
            # URL carries the user, token and salt (enough to replay it). On
            # POSIX mpv writes to a FIFO and a thread masks those parameters
            # before the line reaches the file (C15); elsewhere only a warning.
            relay = _start_log_relay(log)
            self._log_relay = relay or None
            if relay == "":
                return argv               # the log file cannot be written: no log
            argv += [f"--log-file={relay or log}", "--msg-level=all=v"]
            global _MPV_LOG_WARNED
            if not _MPV_LOG_WARNED:
                _MPV_LOG_WARNED = True
                if relay:
                    logger.warning("SPT_MPV_LOG is on: mpv's verbose log goes to %s "
                                   "(credentials in stream URLs are masked).", log)
                else:
                    logger.warning("SPT_MPV_LOG is on: %s will contain stream URLs, including Subsonic "
                                   "credentials (user, token, salt). Do not share it as it is.", log)
        return argv

    def start(self) -> None:
        """Spawn mpv (if not already running) and connect to its socket."""
        with self._lock:
            if self._closed:
                raise MpvError(_t("player is closed"), closed=True)
            if self.is_running() and self._sock is not None:
                return
            reason = self.unavailable_reason()
            if reason:
                raise MpvError(reason)
            if not self.is_running():
                self._disconnect()
                self._remove_socket_file()
                if not _SWEPT and not _is_pipe_path(self._socket_path):
                    _SWEPT.append(True)
                    _sweep_orphan_sockets(os.path.dirname(self._socket_path))
                    _sweep_ipc_dirs()
                self._log_relay = None
                argv = self._argv(self.binary_path())
                logger.info("mpv: starting %s", " ".join(argv[:1] + argv[1:6]))
                try:
                    self._proc = self._popen(argv, stdin=subprocess.DEVNULL,
                                             stdout=subprocess.DEVNULL,
                                             stderr=subprocess.DEVNULL)
                except OSError as exc:
                    # Not executable, gone meanwhile…: an MpvError the callers catch,
                    # and no relay thread left waiting on its FIFO (L1-6).
                    _release_log_relay(getattr(self, "_log_relay", None))
                    raise MpvError(_t("could not start mpv: {}", type(exc).__name__)) from exc
            deadline = self._now() + self.START_TIMEOUT
            last_exc = None
            while self._now() < deadline:
                if self._proc is not None and self._proc.poll() is not None:
                    # It may have died before opening its log FIFO (L1-6).
                    _release_log_relay(getattr(self, "_log_relay", None))
                    if self._lean:
                        # An option this mpv does not know is fatal: start without them.
                        self._lean = False
                        self._proc = None
                        logger.warning("mpv exited during startup: retrying without LEAN_OPTIONS")
                        return self.start()
                    raise MpvError(_t("mpv exited during startup"))
                try:
                    self._sock = self._connect(self._socket_path)
                    self._buf = b""
                    return
                except OSError as exc:
                    last_exc = exc
                    self._sleep(0.05)
            raise MpvError(_t("could not connect to mpv's IPC socket: {}", last_exc))

    def _disconnect(self) -> None:
        s, self._sock = self._sock, None
        if s is not None:
            try:
                s.close()
            except Exception:
                pass

    def close(self) -> None:
        """Quit mpv and remove its socket. Idempotent; safe at interpreter exit."""
        with self._lock:
            self._closed = True
            if self._sock is not None:
                try:
                    self._send({"command": ["quit"], "request_id": 0})
                except Exception:
                    pass
            self._disconnect()
            p, self._proc = self._proc, None
        try:
            atexit.unregister(self.close)    # one entry per player was kept until exit (L1-4)
        except Exception:
            pass
        if p is not None:
            try:
                if p.poll() is None:
                    p.terminate()
                    try:
                        p.wait(timeout=3)
                    except subprocess.TimeoutExpired:
                        p.kill()
                        try:
                            p.wait(timeout=3)
                        except Exception:
                            logger.exception("mpv did not exit after kill")
            except Exception:
                logger.exception("error stopping mpv")
        self._remove_socket_file()
        self._remove_ipc_dir()

    def _remove_ipc_dir(self) -> None:
        """The fallback folder made for this player goes with it (F3A-10)."""
        folder = os.path.dirname(self._socket_path)
        m = _IPC_DIR_RE.match(os.path.basename(folder))
        if m and int(m.group(1)) == os.getpid():
            try:
                os.rmdir(folder)
            except OSError:
                pass

    def _remove_socket_file(self) -> None:
        if _is_pipe_path(self._socket_path):
            return  # a named pipe vanishes with its last handle; nothing on disk
        try:
            if os.path.exists(self._socket_path):
                os.unlink(self._socket_path)
        except OSError:
            pass

    # ------------------------------------------------------------------ #
    # JSON IPC
    # ------------------------------------------------------------------ #
    def _send(self, obj: dict) -> None:
        data = (json.dumps(obj) + "\n").encode("utf-8")
        self._sock.sendall(data)

    def _read_line(self, deadline: float) -> Optional[bytes]:
        while b"\n" not in self._buf:
            left = deadline - self._now()
            if left < 0:
                return None
            st = getattr(self._sock, "settimeout", None)
            if callable(st):
                try:
                    st(max(0.05, min(2.0, left)))   # never block past the deadline (L1-8)
                except OSError:
                    pass
            try:
                chunk = self._sock.recv(65536)
            except socket.timeout:
                continue
            if not chunk:
                raise MpvError(_t("mpv closed the IPC socket"), closed=True)
            self._buf += chunk
        line, self._buf = self._buf.split(b"\n", 1)
        return line

    def command(self, *args):
        """Run one mpv command and return its ``data``. Raises MpvError when mpv
        answers with an error (e.g. a property is unavailable while idle)."""
        with self._lock:
            self.start()
            self._req += 1
            rid = self._req
            try:
                self._send({"command": list(args), "request_id": rid})
                deadline = self._now() + self.REPLY_TIMEOUT
                while True:
                    line = self._read_line(deadline)
                    if line is None:
                        raise MpvError(_t("mpv did not answer {}", repr(args[0])))
                    try:
                        msg = json.loads(line.decode("utf-8", "replace"))
                    except ValueError:
                        continue
                    if not isinstance(msg, dict):
                        continue             # valid JSON that is no message (L1-5)
                    if msg.get("request_id") != rid:
                        # An event, or a reply to someone else. Keep load
                        # failures: mpv skips an unplayable entry by itself and
                        # the provider must tell the user which one it was.
                        if msg.get("event") == "end-file" and msg.get("reason") == "error":
                            self._errors.append(msg)
                            del self._errors[:-50]
                        continue
                    if msg.get("error") not in (None, "success"):
                        raise MpvError(f"{args[0]}: {msg.get('error')}")
                    return msg.get("data")
            except OSError as exc:
                # Broken pipe / mpv died: forget the socket so the next command
                # restarts mpv instead of failing forever.
                self._disconnect()
                raise MpvError(_t("IPC failure: {}", exc), closed=True) from exc
            except MpvError as exc:
                if getattr(exc, "closed", False):
                    self._disconnect()
                raise

    BATCH = 100   # commands per write: small enough never to fill the socket buffers

    def command_batch(self, commands: List[list]) -> List[tuple]:
        """Run several commands in one round trip per ``BATCH``. Returns one
        ``(error, data)`` per command, ``error`` being None on success; a
        transport failure raises MpvError like ``command``."""
        out: List[tuple] = []
        cmds = [list(c) for c in commands]
        with self._lock:
            self.start()
            try:
                for off in range(0, len(cmds), self.BATCH):
                    chunk = cmds[off:off + self.BATCH]
                    first = self._req + 1
                    self._req += len(chunk)
                    payload = "".join(json.dumps({"command": c, "request_id": first + i}) + "\n"
                                      for i, c in enumerate(chunk))
                    self._sock.sendall(payload.encode("utf-8"))
                    replies: dict = {}
                    deadline = self._now() + self.REPLY_TIMEOUT
                    while len(replies) < len(chunk):
                        line = self._read_line(deadline)
                        if line is None:
                            raise MpvError(_t("mpv did not answer {}", repr(chunk[0][0])))
                        try:
                            msg = json.loads(line.decode("utf-8", "replace"))
                        except ValueError:
                            continue
                        if not isinstance(msg, dict):
                            continue
                        rid = msg.get("request_id")
                        if not isinstance(rid, int) or not first <= rid < first + len(chunk) \
                                or "error" not in msg:
                            if msg.get("event") == "end-file" and msg.get("reason") == "error":
                                self._errors.append(msg)
                                del self._errors[:-50]
                            continue
                        err = msg.get("error")
                        replies[rid] = (None if err in (None, "success") else str(err), msg.get("data"))
                    out.extend(replies[first + i] for i in range(len(chunk)))
            except OSError as exc:
                self._disconnect()
                raise MpvError(_t("IPC failure: {}", exc), closed=True) from exc
            except MpvError as exc:
                if getattr(exc, "closed", False):
                    self._disconnect()
                raise
        return out

    def get(self, prop: str, default=None):
        # A read never brings back an mpv that died: it came back idle with an
        # empty playlist and nobody knew the queue was lost (L1-9). The next
        # play / load starts it again.
        p = self._proc
        if p is not None and p.poll() is not None:
            return default
        try:
            return self.command("get_property", prop)
        except MpvError:
            return default

    def set(self, prop: str, value) -> None:
        self.command("set_property", prop, value)

    # ------------------------------------------------------------------ #
    # Playback API used by the providers
    # ------------------------------------------------------------------ #
    def load(self, urls: List[str], start_index: int = 0, *, paused: bool = False) -> None:
        """Replace the playlist with ``urls`` and start at ``start_index``
        (``paused``: load it but do not start playing)."""
        urls = [u for u in (urls or []) if u]
        if not urls:
            raise MpvError(_t("nothing to play"))
        start_index = max(0, min(int(start_index or 0), len(urls) - 1))
        # One round trip for the whole list (it used to be one per track, and
        # three per track placed before the starting one).
        cmds: List[list] = [["playlist-clear"]]
        if paused:
            cmds.append(["set_property", "pause", True])
        cmds.append(["loadfile", urls[start_index], "replace"])
        # Items before the start go before it, the rest after, so prev/next walk
        # the list in order.
        for u in urls[start_index + 1:]:
            cmds.append(["loadfile", u, "append"])
        count = len(urls) - start_index
        for i, u in enumerate(urls[:start_index]):
            cmds.append(["loadfile", u, "append"])
            # The newly appended entry is last; move it in front of the current one.
            cmds.append(["playlist-move", count + i, i])
        if not paused:
            cmds.append(["set_property", "pause", False])
        for cmd, (err, _data) in zip(cmds, self.command_batch(cmds)):
            if err is not None:
                raise MpvError(f"{cmd[0]}: {err}")

    def wait_loaded(self, timeout: float = 20.0) -> bool:
        """Block until the current file is open (it has a duration), mpv went
        idle (it failed) or ``timeout`` passed. True when it is open."""
        deadline = self._now() + timeout
        while self._now() < deadline:
            if not self.is_running() or bool(self.get("idle-active", True)):
                return False
            if float(self.get("duration", 0.0) or 0.0) > 0:
                return True
            if float(self.get("time-pos", 0.0) or 0.0) > 0:
                return True      # a live stream has no duration but plays (L1-13)
            self._sleep(0.1)
        return False

    def append(self, url: str) -> None:
        """Add ``url`` at the end of the queue (and start it if mpv is idle)."""
        self.command("loadfile", url, "append-play")

    def pause(self) -> None:
        self.set("pause", True)

    def resume(self) -> None:
        self.set("pause", False)

    def next(self) -> None:
        # Like a Spotify skip: the next track plays even if we were paused
        # (mpv keeps `pause` across entries, which froze the progress bar).
        self.command("playlist-next", "force")
        self.set("pause", False)

    def prev(self) -> None:
        self.command("playlist-prev", "force")
        self.set("pause", False)

    def take_errors(self) -> List[dict]:
        """Load failures seen since the last call (end-file reason=error)."""
        with self._lock:
            errs, self._errors = self._errors, []
        return errs

    def playlist_entries(self) -> List[dict]:
        """mpv's playlist entries ({"filename", "id", "current"...})."""
        return [e for e in (self.get("playlist", []) or []) if isinstance(e, dict)]

    def insert_at(self, url: str, index: int) -> Optional[int]:
        """Insert ``url`` at ``index`` of mpv's playlist (it does not start playing) and return the
        id of the new entry, or None if it could not be found afterwards."""
        with self._lock:
            n = len(self.playlist_entries())
            index = max(0, min(int(index), n))
            self.command("loadfile", url, "insert-at", index)
            entries = self.playlist_entries()
            return entries[index].get("id") if 0 <= index < len(entries) else None

    def replace_entry(self, index: int, url: str, expect: str) -> bool:
        """Swap the entry at ``index`` for ``url`` (same place in the queue), only if it still
        holds ``expect`` and is not the one playing. Returns whether it was replaced.
        Used to hand mpv an already-resolved stream URL for an upcoming entry."""
        with self._lock:
            entries = self.playlist_entries()
            if not (0 <= index < len(entries)):
                return False
            e = entries[index]
            if e.get("filename") != expect or e.get("current") or e.get("playing"):
                return False
            self.command("loadfile", url, "insert-at", int(index))
            # mpv moves on by itself: if the old entry became the one playing
            # meanwhile, removing it would skip the song (L1-11). Remove it by
            # its id, and only while it is not current.
            after = self.playlist_entries()
            old = next((i for i, x in enumerate(after) if x.get("id") == e.get("id")), None)
            if old is None or after[old].get("current") or after[old].get("playing"):
                new = next((i for i, x in enumerate(after) if x.get("filename") == url
                            and not x.get("current")), None)
                if new is not None:
                    self.command("playlist-remove", new)    # keep the playing one, drop the copy
                return False
            self.command("playlist-remove", old)
            return True

    def remove_ids(self, ids: Iterable[int]) -> int:
        """Remove the entries with these ``ids`` (never the current one). Returns how many."""
        want = set(ids or ())
        if not want:
            return 0
        with self._lock:
            entries = self.playlist_entries()
            idx = [i for i, e in enumerate(entries)
                   if e.get("id") in want and not e.get("current") and not e.get("playing")]
            for i in reversed(idx):           # from the end, so earlier indexes stay valid
                self.command("playlist-remove", i)
            return len(idx)

    def reorder(self, ids: List[int]) -> bool:
        """Put the entries in the order of their ``ids`` (with playlist-move; the playing entry
        keeps playing). False when the playlist changed meanwhile."""
        with self._lock:
            cur = [e.get("id") for e in self.playlist_entries()]
            if sorted(cur, key=str) != sorted(ids, key=str):
                return False
            for t, eid in enumerate(ids):
                i = cur.index(eid)
                if i != t:
                    self.command("playlist-move", i, t)
                    cur.insert(t, cur.pop(i))
            return True

    def play_index(self, index: int) -> None:
        self.command("playlist-play-index", int(index))
        self.set("pause", False)

    def seek(self, seconds: float) -> None:
        self.command("seek", max(0.0, float(seconds)), "absolute")

    def set_volume(self, volume: int) -> None:
        self._volume = max(0, min(100, int(volume)))
        if self.is_running():
            self.set("volume", self._volume)

    def set_audio(self, settings: dict) -> None:
        """Change gapless / normalization; applies to a running mpv at once
        (the next start uses them as command-line options)."""
        self._audio = dict(settings or {})
        if not self.is_running():
            return
        for prop, value in audio_properties(self._audio).items():
            try:
                self.set(prop, value)
            except MpvError:
                logger.exception("mpv: could not set %s", prop)

    def set_loop(self, state: str) -> None:
        """Spotify-style repeat: 'off', 'context' (whole list), 'track'."""
        self.set("loop-file", "inf" if state == "track" else "no")
        self.set("loop-playlist", "inf" if state == "context" else "no")

    def playlist_urls(self) -> List[str]:
        out = []
        for entry in self.get("playlist", []) or []:
            if isinstance(entry, dict) and entry.get("filename"):
                out.append(entry["filename"])
        return out

    def state(self) -> dict:
        """Snapshot for the now-playing bar. Never raises; when mpv is not
        running everything reads as stopped."""
        if not self.is_running():
            return {"running": False, "idle": True, "paused": True, "position": 0.0,
                    "duration": 0.0, "index": -1, "volume": self._volume}
        try:
            props = ("idle-active", "time-pos", "duration", "pause", "playlist-pos", "volume")
            got = [None if err is not None else data
                   for err, data in self.command_batch([["get_property", p] for p in props])]
            idle = True if got[0] is None else bool(got[0])
            pos = got[1] or 0.0
            dur = got[2] or 0.0
            paused = bool(got[3])
            idx = -1 if got[4] is None else got[4]
            # During a crossfade the real volume is a step of the ramp, not the user's.
            vol = self._volume if got[5] is None or self.ramping else got[5]
        except Exception:
            logger.exception("mpv state read failed")
            return {"running": self.is_running(), "idle": True, "paused": True,
                    "position": 0.0, "duration": 0.0, "index": -1, "volume": self._volume}
        return {"running": True, "idle": idle, "paused": paused,
                "position": float(pos), "duration": float(dur),
                "index": int(idx if idx is not None else -1),
                "volume": int(round(float(vol if vol is not None else self._volume)))}
