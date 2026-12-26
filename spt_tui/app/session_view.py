"""App side of "resume where you left off" (spt_tui/playback/session.py).

The provider knows what is loaded (``session_snapshot`` / ``restore_session``);
this mixin decides when to write it (every SAVE_EVERY seconds while the
playback poll runs, on a provider switch and on exit) and hands it back after
a start or a switch.
"""

from __future__ import annotations

import threading
import time

from ..playback import session
from ..config import logger
from ..i18n import t as _t


_SCROBBLER_LOCK = __import__("threading").Lock()      # one Scrobbler, whichever thread asks first


class SessionMixin:
    SESSION_SAVE_EVERY = 10.0

    def _session_provider(self):
        prov = getattr(self, "spotify", None)
        if callable(getattr(prov, "session_snapshot", None)) and isinstance(getattr(prov, "name", None), str):
            return prov
        return None

    def _session_save(self, force: bool = False, prov=None) -> None:
        """Write the provider's session (any thread). Throttled unless ``force``."""
        if prov is None:
            prov = self._session_provider()
        if prov is None or not callable(getattr(prov, "session_snapshot", None)) or not session.enabled():
            return
        now = time.monotonic()
        if not force and now - float(getattr(self, "_session_saved_at", 0.0) or 0.0) < self.SESSION_SAVE_EVERY:
            return
        self._session_saved_at = now
        try:
            snap = prov.session_snapshot()
            if snap:
                ctx = getattr(self, "_play_context", None)
                if isinstance(ctx, dict):
                    snap["name"] = str(ctx.get("name") or snap.get("name") or "")
                    snap["source"] = str(ctx.get("source") or "")
            # Compare without the position: a paused / pending session is not rewritten forever.
            key = (repr(snap.get("tracks")), snap.get("index"), snap.get("position_ms"),
                   snap.get("repeat")) if snap else None
            if key == getattr(self, "_session_last_key", "unset"):
                return
            self._session_last_key = key
            # An empty player keeps the last file: finishing the queue (or quitting
            # right after a start that was never resumed) must not forget it.
            if snap:
                session.save(prov.name, snap)
        except Exception:
            logger.exception("saving the session failed")

    def _session_restore(self) -> bool:
        """Give the active provider its last session back (UI thread; no I/O beyond one small file)."""
        prov = self._session_provider()
        if prov is None or not session.enabled():
            return False
        try:
            snap = session.load(prov.name)
            if not snap or not prov.restore_session(snap):
                return False
            if snap.get("name"):
                self._play_context = {"name": snap["name"], "source": snap.get("source") or "Playlist"}
            t = snap["tracks"][snap["index"]]
            self._bar_last_track = dict(t)
            logger.info("session: %d tracks waiting to be resumed (%s)", len(snap["tracks"]), prov.name)
            return True
        except Exception:
            logger.exception("restoring the session failed")
            return False

    # ------------------------------------------------------------------ #
    # Scrobbling (spt_tui/integrations/scrobble.py): fed from the same playback poll.
    # ------------------------------------------------------------------ #
    def _scrobbler_get(self):
        from ..integrations import scrobble
        with _SCROBBLER_LOCK:
            return self._scrobbler_get_locked(scrobble)

    def _scrobbler_get_locked(self, scrobble):
        sc = getattr(self, "_scrobbler", None)
        if sc is None:
            def on_error(reason: str) -> None:
                try:
                    self.call_from_thread(
                        self._notify, _t("[b]ListenBrainz refused the token:[/b] scrobbling is paused. "
                        "Set it again in Settings > Scrobbling."), warn=True, seconds=10)
                except Exception:
                    logger.debug("scrobble error notice dropped")
            sc = self._scrobbler = scrobble.Scrobbler(on_error=on_error)
        return sc

    def _lastfm_scrobbler_get(self):
        """A second Scrobbler that sends to Last.fm (its own queue file)."""
        from ..integrations import scrobble, lastfm
        with _SCROBBLER_LOCK:
            sc = getattr(self, "_lastfm_scrobbler", None)
            if sc is None:
                def on_error(reason: str) -> None:
                    try:
                        self.call_from_thread(
                            self._notify, _t("[b]Last.fm refused the session:[/b] scrobbling to it is "
                            "paused. Connect again in Settings > Scrobbling."), warn=True, seconds=10)
                    except Exception:
                        logger.debug("lastfm error notice dropped")
                import os
                from .. import config
                sc = self._lastfm_scrobbler = scrobble.Scrobbler(
                    client_factory=lastfm.default_client, on_error=on_error, label="lastfm",
                    queue_path=os.path.join(config.CACHE_DIR, lastfm.QUEUE_FILE))
            return sc

    def _history_scrobbler_get(self):
        """A third one that only writes the local history (spt_tui/library/history.py)."""
        from ..integrations import scrobble
        from ..library import history
        with _SCROBBLER_LOCK:
            sc = getattr(self, "_history_scrobbler", None)
            if sc is None:
                import os
                from .. import config
                sink = history.HistorySink()
                sc = self._history_scrobbler = scrobble.Scrobbler(
                    client_factory=lambda: sink, meta_fn=history.record_for, label="history",
                    queue_path=os.path.join(config.CACHE_DIR, "scrobble_queue_history.json"))
            return sc

    def _scrobble_flush_pending(self) -> threading.Thread | None:
        """Send the listens a previous session left on disk (D21): before,
        they only went out when a new listen reached the threshold. In a
        thread (building a client may read the keyring); each Scrobbler
        sends from its own worker. Never raises. Returns the thread (tests)."""
        from ..integrations import scrobble
        from ..library import history
        getters = []
        if history.enabled():
            getters.append(self._history_scrobbler_get)
        if scrobble.enabled():
            getters += [self._scrobbler_get, self._lastfm_scrobbler_get]
        if not getters:
            return None

        def work():
            for get in getters:
                try:
                    get().flush()
                except Exception:
                    logger.debug("pending scrobbles not sent at start", exc_info=True)
        th = threading.Thread(target=work, name="spt-scrobble-flush", daemon=True)
        th.start()
        return th

    def _scrobble_tick(self, prov, item, pos_ms, dur_ms, is_playing) -> None:
        """Any thread; never blocks (the scrobblers send from their own workers)."""
        from ..integrations import scrobble
        from ..library import history
        try:
            name = getattr(prov, "name", None)
            if not isinstance(name, str):
                return
            is_track = (item or {}).get("type", "track") == "track"
            # Discord first, for every type: on an episode it gets "nothing", so the
            # presence does not stay on the last song (L4-7).
            dtick = getattr(self, "_discord_tick", None)
            if callable(dtick):
                try:
                    dtick(prov, item if is_track else None, int(pos_ms or 0), int(dur_ms or 0),
                          bool(is_playing) and is_track)
                except Exception:
                    logger.debug("discord tick failed", exc_info=True)
            if not is_track:
                return
            args = (name, item, int(pos_ms or 0), int(dur_ms or 0), bool(is_playing))
            # The local history counts every provider; the services only the chosen ones.
            if history.enabled():
                self._history_scrobbler_get().update(*args)
            if not scrobble.enabled() or name not in scrobble.providers_enabled():
                return
            self._scrobbler_get().update(*args)
            self._lastfm_scrobbler_get().update(*args)
        except Exception:
            logger.exception("scrobble tick failed")
