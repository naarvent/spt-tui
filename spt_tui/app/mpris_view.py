"""App side of the system media controls: the MPRIS server on Linux
(spt_tui/integrations/mpris_server.py: media keys, playerctl, waybar...) and Windows' media
controls (spt_tui/integrations/smtc_server.py: media keys, the media flyout, the lock screen).
and macOS' Now Playing (spt_tui/integrations/macos_nowplaying.py: media keys, Control Center,
lock screen) — chosen by platform_support.media_controls.
Both have the same small interface: start it, feed it the playback state from the
Now Playing paint, and turn its commands into the app's own actions on the UI thread.

On by default; Settings > Playback > Media keys (`mpris`, the same switch on both).
"""

from __future__ import annotations

from ..config import logger
from .. import config


class MprisMixin:
    def _mpris_enabled(self) -> bool:
        import os
        if (os.getenv("SPT_MPRIS") or "").strip().lower() in ("0", "off", "false", "no"):
            return False
        cfg = config.LOCAL_CFG if isinstance(config.LOCAL_CFG, dict) else {}
        return cfg.get("mpris", True) is not False

    def _mpris_start(self) -> None:
        if getattr(self, "_mpris", None) is not None or not self._mpris_enabled():
            return
        try:
            from ..system import platform_support as plat
            kind = plat.media_controls()
            if kind is None:
                logger.info("mpris: no system media controls on this platform")
                return
            if kind == "smtc":
                from ..integrations.smtc_server import SmtcServer as Server
            elif kind == "nowplaying":
                # macOS: a PyObjC helper process (off without PyObjC, never an error).
                from ..integrations.macos_nowplaying import NowPlayingServer as Server
            else:
                from ..integrations.mpris_server import MprisServer as Server
            srv = Server(self._mpris_command)
            # Windows: no wait for WinRT (up to 5 s of frozen window at start, L4-5);
            # macOS: the helper reports readiness on its own.
            started = srv.start(wait=0) if kind in ("smtc", "nowplaying") else srv.start()
            if started:
                self._mpris = srv
        except Exception:
            logger.exception("mpris: could not start")

    def _mpris_stop(self) -> None:
        srv = getattr(self, "_mpris", None)
        self._mpris = None
        if srv is not None:
            srv.stop()

    def _mpris_feed(self, item, pos_ms: int, dur_ms: int, is_playing: bool) -> None:
        """UI thread, from the Now Playing paint (cheap: only real changes become signals)."""
        srv = getattr(self, "_mpris", None)
        if srv is None:
            return
        self._mpris_cover(srv, item)
        vol = getattr(self, "_now_volume", None)
        srv.update(item if isinstance(item, dict) else None, pos_ms, dur_ms, is_playing,
                   shuffle=bool(getattr(self, "_now_shuffle", False)),
                   repeat=str(getattr(self, "_now_repeat_state", "off") or "off"),
                   # 0 (muted) is a volume too, not "unknown" (B9)
                   volume=(int(vol) / 100.0) if isinstance(vol, (int, float)) and not isinstance(vol, bool) else None,
                   can_seek=self._cap("can_seek") if hasattr(self, "_cap") else True)

    def _mpris_cover(self, srv, item) -> None:
        """Linux: once per song, have its cover on disk (the covers cache) and announce the file.
        Many MPRIS readers do not open https URLs. Until it is ready the URL is announced."""
        if not isinstance(item, dict) or not hasattr(srv, "set_art"):
            return
        key = str(item.get("uri") or item.get("id") or "")
        if not key or key == getattr(self, "_mpris_cover_key", None):
            return
        self._mpris_cover_key = key
        provider, track = self.spotify, dict(item)

        def work():
            from ..ui import cover_art
            try:
                path = cover_art.load_file(provider, track)
                if path:
                    srv.set_art(track, path)
            except cover_art.CoverUnavailable:
                pass
            except Exception as exc:
                logger.info("mpris: no local cover (%s)", type(exc).__name__)
        import threading
        threading.Thread(target=work, name="spt-mpris-cover", daemon=True).start()

    def _mpris_command(self, name: str, *args) -> None:
        """Called on the MPRIS thread: hop to the UI thread."""
        if getattr(self, "_closing", False):
            return
        try:
            self.call_from_thread(self._mpris_do, name, *args)
        except Exception:
            logger.debug("mpris command %s dropped", name, exc_info=True)

    def _mpris_do(self, name: str, *args) -> None:
        playing = bool(getattr(self, "_now_internal_is_playing", False))
        if name == "playpause" or (name == "play" and not playing) or (name in ("pause", "stop") and playing):
            self.action_play_pause()
        elif name == "next":
            self.action_next()
        elif name == "previous":
            self.action_prev_logic()
        elif name == "seek" and args:
            self._mpris_seek(int(args[0]))
        elif name == "shuffle" and args:
            if bool(args[0]) != bool(getattr(self, "_now_shuffle", False)):
                self.action_toggle_shuffle()
        elif name == "repeat" and args:
            for _ in range(len(getattr(self, "repeat_state_cycle", ()) or ())):
                if getattr(self, "_now_repeat_state", "off") == args[0]:
                    break
                self.action_toggle_repeat()
        elif name == "volume" and args:
            if self._playback_allowed("can_set_volume"):
                vol = int(round(float(args[0]) * 100))
                self._now_volume = vol
                self._volume_call(vol)

    def _mpris_seek(self, ms: int) -> None:
        if not self._playback_allowed("can_seek"):
            return
        dur = int(getattr(self, "_now_internal_dur_ms", 0) or 0)
        new_pos = max(0, min(ms, dur - 200) if dur else ms)
        from time import monotonic
        self._now_internal_pos_ms = new_pos
        self._now_internal_last_wall_ms = monotonic() * 1000.0
        try:
            self._update_now_bar()
        except Exception:
            logger.debug("mpris seek repaint failed", exc_info=True)
        self._run_playback_call(lambda: self.spotify.seek_ms(new_pos), resync_after=0.35)
