"""Windows media controls (SMTC, System Media Transport Controls): the Windows
counterpart of the MPRIS server (spt_tui/integrations/mpris_server.py), with the same small
interface, so app/mpris_view.py uses one or the other.

With it the keyboard's media keys reach the app, and Windows' media flyout (the
box next to the volume one), Quick Settings (Windows 11) and the lock screen
show the song with its cover and controls.

A console program has no window to hang SMTC on, so it goes through a
``MediaPlayer`` in manual mode (``command_manager.is_enabled = False``): the
player never plays anything, it only owns the controls. Uses the pywinrt
packages (``winrt-Windows.Media.Playback`` and friends, installed on Windows
only); without them, or on another OS, it simply stays off.

All WinRT calls run on one worker thread (updates are queued); the button events
arrive on WinRT's threads and go straight to ``on_command`` (the app hops to its
UI thread itself).
"""

from __future__ import annotations

import queue
import sys
import threading
import time
from datetime import timedelta
from typing import Callable, Optional

from ..config import logger

LOOP = {"off": "NONE", "context": "LIST", "track": "TRACK"}
LOOP_BACK = {v: k for k, v in LOOP.items()}
SEEK_JUMP_MS = 2000


def load_winrt():
    """The WinRT pieces this module needs, as one namespace (tests pass a fake)."""
    from types import SimpleNamespace
    from winrt.windows.media.playback import MediaPlayer
    from winrt.windows.media import (MediaPlaybackStatus, MediaPlaybackType, MediaPlaybackAutoRepeatMode,
                                     SystemMediaTransportControlsButton,
                                     SystemMediaTransportControlsTimelineProperties)
    from winrt.windows.storage.streams import RandomAccessStreamReference
    from winrt.windows.foundation import Uri
    return SimpleNamespace(MediaPlayer=MediaPlayer, Status=MediaPlaybackStatus, Type=MediaPlaybackType,
                           Repeat=MediaPlaybackAutoRepeatMode, Button=SystemMediaTransportControlsButton,
                           Timeline=SystemMediaTransportControlsTimelineProperties,
                           StreamRef=RandomAccessStreamReference, Uri=Uri)


def _cover_url(track: Optional[dict]) -> str:
    album = (track or {}).get("album") if isinstance((track or {}).get("album"), dict) else {}
    for img in album.get("images") or []:
        if not isinstance(img, dict):
            continue                  # a bare string / None: not an image entry (L4-9)
        url = str(img.get("url") or "")
        if url.startswith(("https://", "http://", "file://")):
            return url
    return ""


class SmtcServer:
    def __init__(self, on_command: Callable[..., None], *, identity: str = "spt-tui",
                 winrt_loader: Optional[Callable] = None, mono=time.monotonic):
        self.on_command = on_command
        self.identity = identity
        self._loader = winrt_loader or load_winrt
        self._mono = mono
        self._jobs: "queue.Queue" = queue.Queue()
        self._lock = threading.Lock()
        self._state = {"track": None, "pos_ms": 0, "dur_ms": 0, "playing": False, "shuffle": False,
                       "repeat": "off", "at": mono()}
        self._sent = {}                       # what Windows was last told
        self._thread: Optional[threading.Thread] = None
        self._stop = False
        self.running = False
        self.w = None                         # the winrt namespace
        self.player = None
        self.smtc = None

    # -- lifecycle ------------------------------------------------------------ #
    START_WAIT = 5.0                          # seconds start() waits for the setup

    def start(self, wait: Optional[float] = None) -> bool:
        """Start the worker. Waits up to ``wait`` seconds (START_WAIT by default)
        for the WinRT setup; the app passes 0 so a cold WinRT start never freezes
        the window (L4-5): the controls turn on by themselves when it ends."""
        if not sys.platform.startswith("win") and self._loader is load_winrt:
            return False
        wait = self.START_WAIT if wait is None else max(0.0, float(wait))
        ready = threading.Event()
        ok = [False]

        def run():
            try:
                self._setup()
                ok[0] = True
            except Exception as exc:
                logger.info("smtc: not available (%s)", exc)
            finally:
                # The worker turns itself on: a setup slower than the wait
                # below (WinRT cold start) used to finish with `running` still
                # False, so no update ever reached Windows (D19).
                if ok[0] and not self._stop:
                    self.running = True
                    # The state the app sent while the setup ran (update() only
                    # queues a sync once running): tell Windows now.
                    self._jobs.put("sync")
                ready.set()
            if ok[0]:
                self._loop()

        self._thread = threading.Thread(target=run, name="spt-smtc", daemon=True)
        self._thread.start()
        if not ready.wait(wait):
            if wait:
                logger.info("smtc: setup is slow; the controls turn on when it ends")
            return True
        if ok[0]:
            logger.info("smtc: Windows media controls on")
        return ok[0]

    def stop(self) -> None:
        self._stop = True
        self._jobs.put(None)

    def _setup(self) -> None:
        w = self.w = self._loader()
        p = self.player = w.MediaPlayer()
        p.command_manager.is_enabled = False          # we drive the controls, not the player
        s = self.smtc = p.system_media_transport_controls
        for attr in ("is_play_enabled", "is_pause_enabled", "is_next_enabled", "is_previous_enabled",
                     "is_stop_enabled"):
            setattr(s, attr, True)
        s.is_enabled = True
        s.display_updater.type = w.Type.MUSIC
        s.display_updater.update()
        s.playback_status = w.Status.STOPPED
        s.add_button_pressed(self._on_button)
        for name, handler in (("add_playback_position_change_requested", self._on_seek),
                              ("add_shuffle_enabled_change_requested", self._on_shuffle),
                              ("add_auto_repeat_mode_change_requested", self._on_repeat)):
            add = getattr(s, name, None)
            if callable(add):
                add(handler)

    # -- events from Windows (WinRT threads) --------------------------------------- #
    def _on_button(self, _sender, args) -> None:
        b = self.w.Button
        name = {b.PLAY: "play", b.PAUSE: "pause", b.STOP: "stop", b.NEXT: "next",
                b.PREVIOUS: "previous"}.get(args.button)
        if name:
            self.on_command(name)

    def _on_seek(self, _sender, args) -> None:
        pos = args.requested_playback_position
        ms = int(pos.total_seconds() * 1000) if isinstance(pos, timedelta) else int(pos) // 10_000
        self.on_command("seek", max(0, ms))

    def _on_shuffle(self, _sender, args) -> None:
        self.on_command("shuffle", bool(args.requested_shuffle_enabled))

    def _on_repeat(self, _sender, args) -> None:
        mode = args.requested_auto_repeat_mode
        name = getattr(mode, "name", str(mode)).upper()
        self.on_command("repeat", LOOP_BACK.get(name, "off"))

    # -- state from the app (any thread, never blocks) --------------------------- #
    def update(self, track: Optional[dict], pos_ms: int, dur_ms: int, playing: bool, *,
               shuffle: bool = False, repeat: str = "off", volume=None, can_seek: bool = True) -> None:
        with self._lock:
            self._state = {"track": dict(track) if track else None, "pos_ms": int(pos_ms or 0),
                           "dur_ms": int(dur_ms or 0), "playing": bool(playing), "shuffle": bool(shuffle),
                           "repeat": repeat or "off", "at": self._mono()}
        if self.running:
            self._jobs.put("sync")

    def _loop(self) -> None:
        while not self._stop:
            job = self._jobs.get()
            if job is None:
                break
            while not self._jobs.empty():          # only the latest state matters
                if self._jobs.get_nowait() is None:
                    self._stop = True
            if self._stop:
                break
            try:
                self.sync()
            except Exception:
                logger.exception("smtc: update failed")
        try:
            if self.smtc is not None:
                self.smtc.is_enabled = False
        except Exception:
            pass
        self.running = False

    def sync(self) -> None:
        """Tell Windows what changed (the worker thread; public for tests)."""
        w, s = self.w, self.smtc
        with self._lock:
            st = dict(self._state)
        t = st["track"]
        key = ((t or {}).get("id") or (t or {}).get("uri"), (t or {}).get("name"))
        artists = [a.get("name", "") for a in ((t or {}).get("artists") or []) if isinstance(a, dict)]
        album = (t or {}).get("album") if isinstance((t or {}).get("album"), dict) else {}
        # What Windows shows, not only which song: a cover that arrives later (same
        # id) is sent too (L4-8). The timeline still follows the song (key).
        meta_key = key + (tuple(artists), str(album.get("name") or ""), _cover_url(t))
        if meta_key != self._sent.get("key"):
            du = s.display_updater
            du.type = w.Type.MUSIC
            mp = du.music_properties
            mp.title = str((t or {}).get("name") or "")
            mp.artist = ", ".join(a for a in artists if a)
            mp.album_title = str(album.get("name") or "")
            url = _cover_url(t)
            try:
                du.thumbnail = w.StreamRef.create_from_uri(w.Uri(url)) if url else None
            except Exception:
                logger.debug("smtc: cover not set", exc_info=True)
            du.update()
            self._sent["key"] = meta_key
        status = w.Status.STOPPED if not t else (w.Status.PLAYING if st["playing"] else w.Status.PAUSED)
        if status != self._sent.get("status"):
            s.playback_status = status
            self._sent["status"] = status
        if hasattr(s, "shuffle_enabled") and st["shuffle"] != self._sent.get("shuffle"):
            s.shuffle_enabled = st["shuffle"]
            self._sent["shuffle"] = st["shuffle"]
        if hasattr(s, "auto_repeat_mode") and st["repeat"] != self._sent.get("repeat"):
            s.auto_repeat_mode = getattr(w.Repeat, LOOP.get(st["repeat"], "NONE"))
            self._sent["repeat"] = st["repeat"]
        # The timeline (Windows draws the bar itself): on a new song, play/pause or a jump.
        expected = self._sent.get("pos_ms", 0) + ((self._mono() - self._sent.get("pos_at", 0)) * 1000
                                                  if self._sent.get("tl_playing") else 0)
        if (not t or not st["dur_ms"]) and self._sent.get("tl_key") is not None:
            # No song, or one of unknown length (a live stream): clear the bar, or
            # Windows kept showing the previous song's length and position (F3C-9).
            tl = w.Timeline()
            tl.start_time = tl.min_seek_time = tl.end_time = tl.max_seek_time = tl.position = timedelta(0)
            s.update_timeline_properties(tl)
            self._sent.update(tl_key=None, tl_playing=False, pos_ms=0)
        if t and st["dur_ms"] and (key != self._sent.get("tl_key") or st["playing"] != self._sent.get("tl_playing")
                                   or abs(st["pos_ms"] - expected) > SEEK_JUMP_MS):
            tl = w.Timeline()
            tl.start_time = timedelta(0)
            tl.min_seek_time = timedelta(0)
            tl.end_time = timedelta(milliseconds=st["dur_ms"])
            tl.max_seek_time = timedelta(milliseconds=st["dur_ms"])
            tl.position = timedelta(milliseconds=st["pos_ms"])
            s.update_timeline_properties(tl)
            self._sent.update(tl_key=key, tl_playing=st["playing"], pos_ms=st["pos_ms"], pos_at=st["at"])
