"""Shared playback for providers whose audio is played locally by ``mpv``.

Subsonic and YouTube Music have no remote "player" to control: we play their
streams ourselves through :class:`spt_tui.players.mpv.MpvPlayer`. This base


class turns the UI's Spotify-style playback calls (``start_playback`` with a
context URI or a list of URIs, ``pause``, ``next``, ``seek_ms``...) into mpv
commands, and turns mpv's state back into a Spotify-shaped ``get_playback()``
dict so the progress bar, the now-playing line and the lyrics view work as is.

Subclasses implement :meth:`stream_url`, :meth:`fetch_track` and
:meth:`context_tracks`, and call :meth:`_remember` on every track they hand to
the UI so a URI can later be resolved back to its metadata.
"""

from __future__ import annotations

import os
import threading
import time
from typing import Dict, List, Optional

from ..config import logger
from ..players.mpv import MpvError, MpvPlayer
from .base import Capabilities, Provider, ProviderError
from ..i18n import t as _t
from .mpv_offline import MpvOfflineMixin
from .mpv_queue import MpvQueueMixin

MPV_DEVICE_ID = "spt-tui-mpv"


class _Bounded(dict):
    """A dict that forgets its oldest entries past ``cap``. The track look-up
    tables only need what mpv may still play, but they used to keep every track
    ever listed for the whole session. ``_play_tracks`` raises the cap of an
    instance to fit the list it loads (the class value is the minimum)."""

    cap = 6000

    def __setitem__(self, key, value) -> None:
        if key in self:
            super().__delitem__(key)      # re-inserting makes it the newest
        super().__setitem__(key, value)
        if len(self) > self.cap:
            for old in list(self)[: len(self) - self.cap + self.cap // 10]:
                super().__delitem__(old)


class MpvBackedProvider(MpvQueueMixin, MpvOfflineMixin, Provider):
    # Extra mpv command-line arguments (YouTube needs the ytdl format).
    MPV_ARGS: tuple = ()
    # This many tracks failing in a row (no track played in between) means the problem is the
    # network / yt-dlp / the service, not those tracks: none of them is marked unavailable.
    FAIL_STREAK_LIMIT = 3
    # How many upcoming queue entries get their direct stream URL resolved ahead (needs _resolver).
    PREFETCH_AHEAD = 3
    # queue(): how many upcoming tracks of the context ("Next from ...") are listed; the user's own
    # queued tracks are always listed in full.
    # None = `queue_context_limit` from spt_config.json (QUEUE_CONTEXT_DEFAULT,
    # clamped to 20–1000), so the Queue view can fill the panel.
    QUEUE_CONTEXT_LIMIT = None
    QUEUE_CONTEXT_DEFAULT = 300

    def _queue_context_limit(self) -> int:
        if self.QUEUE_CONTEXT_LIMIT is not None:
            return int(self.QUEUE_CONTEXT_LIMIT)
        from .. import config
        cfg = config.LOCAL_CFG if isinstance(config.LOCAL_CFG, dict) else {}
        try:
            n = int(cfg.get("queue_context_limit") or self.QUEUE_CONTEXT_DEFAULT)
        except (TypeError, ValueError):
            n = self.QUEUE_CONTEXT_DEFAULT
        return max(20, min(1000, n))

    def __init__(self, *, player: Optional[MpvPlayer] = None) -> None:
        super().__init__()
        if player is None:
            from ..players.mpv import audio_settings
            player = MpvPlayer(extra_args=self.MPV_ARGS, audio=audio_settings())
        self._player = player
        self._known: Dict[str, dict] = _Bounded()      # uri -> track
        self._url_to_track: Dict[str, dict] = _Bounded()
        self._repeat = "off"
        self._shuffle = False
        self._meta_lock = threading.Lock()
        self._notices: List[str] = []
        self._last_started_id: Optional[str] = None
        self._fail_streak: List[str] = []      # uris of consecutive load failures (see on_track_error)
        # Optional LocalLibrary: play history, availability marks (and, for
        # account-less providers, the whole library; see LocalLibraryMixin).
        self.library = None
        # Optional StreamResolver (spt_tui/playback/stream_cache.py), set by YouTube Music. When None,
        # nothing below about "direct" URLs runs and playback is exactly as without it.
        self._resolver = None
        self._direct_to_watch: Dict[str, str] = _Bounded()   # direct stream URL -> its watch URL
        self._queued_ids: List[int] = []            # mpv entry ids the user queued, not played yet
        self._playing_queued: List[int] = []        # queued entry ids that are (or were) playing
        self._queue_lock = threading.RLock()        # reorders vs. reaping played queued entries
        self._order: List[str] = []                 # watch URLs in unshuffled queue order
        self._queue_version = 0
        self._window_key = None
        self._window_pending: List[str] = []
        self._window_lock = threading.RLock()
        # Optional OfflineStore (spt_tui/library/offline.py), set by providers that can
        # download (YouTube Music, Subsonic). A track with an offline copy is
        # handed to mpv as its local file: no stream URL, no yt-dlp, no network.
        self.offline = None
        # A session restored from disk and not started yet (spt_tui/playback/session.py).
        self._pending: Optional[dict] = None
        self._queue_name = ""

    # ------------------------------------------------------------------ #
    # To implement
    # ------------------------------------------------------------------ #
    def stream_url(self, track: dict) -> str:
        raise NotImplementedError

    def fetch_track(self, track_id: str) -> dict:
        return {}

    def context_tracks(self, context_uri: str) -> List[dict]:
        return []

    def playback_unavailable_reason(self) -> Optional[str]:
        """Why local playback cannot work (missing mpv...), or None."""
        return self._player.unavailable_reason()

    # ------------------------------------------------------------------ #
    # Capabilities
    # ------------------------------------------------------------------ #
    def _playback_caps(self, base: Capabilities) -> Capabilities:
        if self.playback_unavailable_reason():
            return base.replace(can_play=False, can_control_playback=False, can_seek=False,
                                can_set_volume=False, can_shuffle_repeat=False,
                                can_control_queue=False, can_list_devices=False)
        return base

    def status_notice(self) -> Optional[str]:
        reason = self.playback_unavailable_reason()
        if reason:
            return _t("{}: playback disabled — {} Browsing still works.", self.display_name, reason)
        return None

    def unsupported_message(self, capability: str) -> str:
        reason = self.playback_unavailable_reason()
        if reason and capability in ("can_play", "can_control_playback", "can_seek",
                                     "can_set_volume", "can_shuffle_repeat",
                                     "can_control_queue", "can_list_devices"):
            return _t("Playback is disabled: {}", reason)
        return super().unsupported_message(capability)

    def apply_audio_settings(self) -> None:
        """Re-read gapless / normalization from the config (Settings changed them)."""
        from ..players.mpv import audio_settings
        fn = getattr(self._player, "set_audio", None)
        if callable(fn):
            fn(audio_settings())
        self._crossfade_maybe_start()

    # ------------------------------------------------------------------ #
    # Crossfade (spt_tui/playback/crossfade.py; Settings > Audio, `crossfade_s`)
    # ------------------------------------------------------------------ #
    @staticmethod
    def _crossfade_seconds() -> int:
        from .. import config
        from ..playback.crossfade import clamp_seconds
        cfg = config.LOCAL_CFG if isinstance(config.LOCAL_CFG, dict) else {}
        return clamp_seconds(cfg.get("crossfade_s", 0))

    def _crossfade_has_next(self) -> bool:
        if self._repeat == "track":
            return False
        try:
            entries = self._entries()
        except Exception:
            return False
        cur = self._current_index(entries)
        if cur is None:
            return False
        return cur + 1 < len(entries) or (self._repeat == "context" and len(entries) > 1)

    def _crossfade_maybe_start(self) -> None:
        """Start the crossfade watcher once it is on (a real mpv only)."""
        if self._crossfade_seconds() <= 0 or not isinstance(self._player, MpvPlayer):
            return
        cf = getattr(self, "_crossfader", None)
        if cf is None:
            from ..playback.crossfade import Crossfader
            from ..players.mpv import audio_settings
            cf = self._crossfader = Crossfader(
                self._player, seconds=self._crossfade_seconds, has_next=self._crossfade_has_next,
                make_tail=lambda: MpvPlayer(extra_args=self.MPV_ARGS, audio=audio_settings(),
                                            initial_volume=getattr(self._player, "_volume", 70)))
        cf.ensure_running()

    def stop_all(self) -> None:
        """Stop what plays and empty the queue (the source was turned off)."""
        cf = getattr(self, "_crossfader", None)
        if cf is not None:
            cf.stop()
        if self._resolver is not None:
            try:
                self._resolver.cancel_pending()
            except Exception:
                logger.exception("%s: stream cache cancel failed", self.name)
        self._pending = None
        self._window_pending = []
        with self._meta_lock:
            self._order, self._queued_ids, self._playing_queued = [], [], []
        if self._player.is_running():
            self._safe(self._player.command, "stop")

    def close(self) -> None:
        cf = getattr(self, "_crossfader", None)
        if cf is not None:
            cf.stop()
        r, self._resolver = self._resolver, None
        if r is not None:
            try:
                r.close()
            except Exception:
                logger.exception("closing the stream resolver failed")
        try:
            self._player.close()
        except Exception:
            logger.exception("closing mpv failed")

    # ------------------------------------------------------------------ #
    # Track bookkeeping
    # ------------------------------------------------------------------ #
    def _remember(self, track: dict) -> dict:
        if isinstance(track, dict) and "_plain_name" in track:
            # C4: a list copy marked "(? check match)" / "(unavailable)": what
            # plays carries the real name.
            plain = track.get("_plain_name")
            track = {k: v for k, v in track.items() if k != "_plain_name"}
            track["name"] = plain
        if isinstance(track, dict) and track.get("uri"):
            with self._meta_lock:
                self._known[track["uri"]] = track
        return track

    def _fit_known(self, n: int) -> None:
        """Raise the caps of the look-up tables to hold ``n`` tracks (each with
        its watch and direct URL). Only grows: the class cap is the minimum."""
        need = 2 * int(n) + 1000
        for table in (getattr(self, "_known", None), getattr(self, "_url_to_track", None),
                      getattr(self, "_direct_to_watch", None)):
            if isinstance(table, _Bounded) and table.cap < need:
                table.cap = max(_Bounded.cap, need)

    def _lookup(self, uri: str) -> Optional[dict]:
        with self._meta_lock:
            t = self._known.get(uri)
        if t:
            return t
        tid = self._normalize_track_id(uri)
        if not tid:
            return None
        # An offline copy carries its own metadata: playing it after a restart
        # (or with no network) must not need fetch_track.
        st = self.offline
        if st is not None:
            try:
                t = st.track(tid)
                if t and t.get("uri") == uri:
                    return self._remember(t)
            except Exception:
                logger.exception("%s: offline metadata lookup failed", self.name)
        lib = self.library
        if lib is not None:
            stored = lib.find_track(tid)
            if stored:
                stored.pop("added_at", None)
                return self._remember(stored)
        try:
            t = self.fetch_track(tid) or None
        except Exception:
            logger.exception("%s: could not resolve %s", self.name, uri)
            t = None
        return self._remember(t) if t else None

    def _url_for(self, track: dict) -> str:
        local = self._offline_path(track)
        if local:
            try:
                self.offline.touch(track["id"])
            except Exception:
                pass
            with self._meta_lock:
                self._url_to_track[local] = track
            return local
        url = self.stream_url(track)
        with self._meta_lock:
            self._url_to_track[url] = track
        return url

    # ------------------------------------------------------------------ #
    # Direct stream URLs (only with self._resolver)
    #
    # mpv's queue holds watch URLs (stable identity). When the resolver has the direct audio URL
    # of an UPCOMING entry, that entry is swapped in place for the direct URL (never the one
    # playing), so mpv skips yt-dlp when it gets there. _url_to_track maps both URLs to the
    # track, _direct_to_watch maps the direct one back. Any error here is logged and ignored:
    # playback then simply uses the watch URLs, as without a resolver.
    # ------------------------------------------------------------------ #
    def _playable(self, track: dict) -> str:
        url = self._url_for(track)
        r = self._resolver
        if r is None or os.path.isabs(url):
            return url          # no resolver, or an offline copy (a local file)
        try:
            direct = None if self._is_marked_unavailable(track) else r.get(url)
        except Exception:
            logger.exception("%s: stream cache lookup failed", self.name)
            direct = None
        if direct:
            self._register_direct(direct, url)
            return direct
        return url

    def _register_direct(self, direct: str, watch: str) -> None:
        with self._meta_lock:
            self._direct_to_watch[direct] = watch
            t = self._url_to_track.get(watch)
            if t is not None:
                self._url_to_track[direct] = t

    def _window_from(self, entries: List[dict]) -> List[str]:
        """Filenames of the next PREFETCH_AHEAD entries after the current one, in mpv's real
        order (so shuffle is respected), wrapping around with repeat=context."""
        cur = next((i for i, e in enumerate(entries) if e.get("current")), None)
        if cur is None or self._repeat == "track":
            return []
        n, out = len(entries), []
        for k in range(1, self.PREFETCH_AHEAD + 1):
            j = cur + k
            if j >= n:
                if self._repeat != "context":
                    break
                j %= n
            if j == cur:
                break
            fn = entries[j].get("filename")
            if fn:
                out.append(fn)
        return out

    def _substitute(self, watch: str, direct: str) -> None:
        replace = getattr(self._player, "replace_entry", None)
        if replace is None:
            return
        # Re-read just before: the user may have skipped since the window was computed.
        # Under the queue lock: _prune_queue must not write back the old entry id
        # after replace_entry gave it a new one (S-19). Order: _window_lock ->
        # _queue_lock -> _meta_lock, as everywhere else.
        with self._queue_lock:
            for i, e in enumerate(self._player.playlist_entries()):
                if e.get("filename") == watch and not e.get("current"):
                    if replace(i, direct, watch):
                        self._register_direct(direct, watch)
                        self._remap_queued(e.get("id"), i)

    def _remap_queued(self, old_id, index: int) -> None:
        """replace_entry gives the entry a NEW mpv id: a queued entry must stay queued."""
        with self._meta_lock:
            if old_id not in self._queued_ids:
                return
        try:
            entries = self._player.playlist_entries()
            new_id = entries[index].get("id") if 0 <= index < len(entries) else None
        except Exception:
            logger.exception("%s: reading mpv playlist entries failed", self.name)
            new_id = None
        with self._meta_lock:
            self._queued_ids = [new_id if q == old_id else q for q in self._queued_ids
                                if not (q == old_id and new_id is None)]

    def _queue_changed(self) -> None:
        if self._resolver is None:
            return
        self._queue_version += 1
        self._prefetch_tick()

    def _prefetch_tick(self, st: Optional[dict] = None) -> None:
        """Recompute the prefetch window when the position / queue / repeat changed, and swap in
        any direct URL that became ready. Never raises."""
        r = self._resolver
        if r is None:
            return
        try:
            with self._window_lock:
                if st is None:
                    st = self._player.state()
                if not st.get("running") or st.get("idle") or st.get("paused"):
                    return
                key = (st.get("index"), self._repeat, self._queue_version)
                if key != self._window_key:
                    wanted = []
                    for fn in self._window_from(self._player.playlist_entries()):
                        with self._meta_lock:
                            direct_already = fn in self._direct_to_watch
                            track = self._url_to_track.get(fn)
                        if direct_already or track is None or self._is_marked_unavailable(track):
                            continue
                        if os.path.isabs(fn):
                            continue        # an offline copy: nothing to resolve
                        wanted.append(fn)
                    r.prefetch(wanted)
                    self._window_key = key
                    self._window_pending = wanted
                for watch in list(self._window_pending):
                    direct = r.get(watch)
                    if direct:
                        self._window_pending.remove(watch)
                        self._substitute(watch, direct)
        except Exception:
            logger.exception("%s: stream prefetch failed (playing without it)", self.name)

    def _direct_failed(self, entry_id, direct: str, watch: str) -> None:
        """mpv could not play a DIRECT URL (expired, 403, IP changed by a VPN...). That says
        nothing about the track: forget the URL and put the watch URL back in the same place.
        If mpv has just moved past it (to the following entry) or went idle, play it again from
        there, so the track the user expected still plays (via yt-dlp, as without prefetch)."""
        try:
            self._resolver.invalidate(watch, failed=True)
        except Exception:
            logger.exception("%s: stream cache invalidate failed", self.name)
        with self._meta_lock:
            self._direct_to_watch.pop(direct, None)
        try:
            # Under the queue lock, like _substitute: _prune_queue must not forget a
            # queued entry between its new mpv id and _remap_queued.
            with self._queue_lock:
                entries = self._player.playlist_entries()
                idx = next((i for i, e in enumerate(entries) if e.get("id") == entry_id), None)
                if idx is None or not self._player.replace_entry(idx, watch, direct):
                    return
                self._remap_queued(entry_id, idx)
                entries = self._player.playlist_entries()
                n = len(entries)
                cur = next((i for i, e in enumerate(entries) if e.get("current")), None)
                if cur is None or (n and cur == (idx + 1) % n and cur != idx):
                    self._player.play_index(idx)
                self._queue_version += 1
        except Exception:
            logger.exception("%s: restoring the watch URL failed", self.name)

    def _fix_unshuffle(self) -> None:
        """mpv's playlist-unshuffle puts entries inserted after the shuffle (our swapped ones)
        first. Put everything back in the order the queue was built (self._order)."""
        try:
            entries = self._player.playlist_entries()
            with self._meta_lock:
                keys = [self._direct_to_watch.get(e.get("filename"), e.get("filename")) for e in entries]
            slots: Dict[str, List[int]] = {}
            for i, w in enumerate(self._order):
                slots.setdefault(w, []).append(i)
            ranked = []
            for i, (e, w) in enumerate(zip(entries, keys)):
                s = slots.get(w)
                ranked.append((s.pop(0) if s else len(self._order) + i, e.get("id")))
            ids = [eid for _, eid in sorted(ranked, key=lambda x: x[0])]
            if ids != [e.get("id") for e in entries]:
                self._player.reorder(ids)
        except Exception:
            logger.exception("%s: restoring the unshuffled order failed", self.name)

    # ------------------------------------------------------------------ #
    # Playback
    # ------------------------------------------------------------------ #
    def _notice(self, msg: str) -> None:
        with self._meta_lock:
            if self._notices and self._notices[-1] == msg:
                return          # the same message twice in a row says nothing new
            self._notices.append(msg)
            del self._notices[:-20]

    def take_notices(self) -> List[str]:
        with self._meta_lock:
            out, self._notices = self._notices, []
        return out

    def _is_marked_unavailable(self, track: dict) -> bool:
        # Only a FRESH mark counts. A stale one may have been a network hiccup, and a skipped
        # track never gets the chance to clear its own mark, so it would stay hidden forever.
        lib = self.library
        return bool(lib is not None and track.get("uri") and lib.unavailable_recent(track["uri"]))

    def on_track_started(self, track: dict) -> None:
        """A track really started playing: record it and clear any stale
        "unavailable" mark (it plays again, so it is available)."""
        lib = self.library
        with self._meta_lock:
            self._fail_streak.clear()
        if lib is None or not track:
            return
        try:
            lib.record_played(track)
            if track.get("uri"):
                lib.clear_unavailable(track["uri"])
        except Exception:
            logger.exception("%s: recording play history failed", self.name)

    def on_track_error(self, track: dict, reason: str) -> None:
        """mpv could not play ``track`` (removed / private video, server
        error) and moved on. Mark it, never delete it, and tell the user."""
        name = (track or {}).get("name") or _t("a track")
        uri = (track or {}).get("uri")
        lib = self.library
        with self._meta_lock:
            n = len(self._fail_streak)
            if n >= self.FAIL_STREAK_LIMIT:
                return         # already told, marks undone; a long outage must not redo it per song
            if uri and uri not in self._fail_streak:
                self._fail_streak.append(uri)
            n = len(self._fail_streak)
            streak = list(self._fail_streak)
        if n >= self.FAIL_STREAK_LIMIT:
            # Everything is failing at once: not the tracks' fault. Undo the marks this streak made
            # and stop marking until something plays again.
            if lib is not None:
                for u in streak:
                    try:
                        lib.clear_unavailable(u)
                    except Exception:
                        logger.exception("%s: clearing a streak mark failed", self.name)
            msg = _t("{} tracks in a row failed to load, so they are not marked unavailable. Check your "
                     "connection (or update yt-dlp) and try again.", n)
            if self.name == "ytmusic":
                from ..youtube.ytdlp_opts import missing_text
                js = missing_text()
                msg = f"{msg} {js}" if js else msg
            self._notice(msg)
            return
        self._notice(_t("Skipped unavailable track: {}", name))
        if lib is not None and uri:
            try:
                lib.mark_unavailable(uri, reason or "unavailable")
            except Exception:
                logger.exception("%s: marking unavailable failed", self.name)

    def recently_played(self, limit=50) -> dict:
        lib = self.library
        if lib is None:
            return {"items": []}
        return {"items": lib.recent(limit)}

    def _check_playback(self) -> None:
        reason = self.playback_unavailable_reason()
        if reason:
            raise ProviderError(_t("Playback is disabled: {}", reason))

    def _streaming_unavailable_reason(self) -> Optional[str]:
        """Why only offline copies can be played right now (YouTube Music without yt-dlp), or None."""
        return None

    def _only_offline(self, tracks: List[dict], start: int):
        """``(tracks, start)`` cut to the ones with an offline copy when nothing else can be played."""
        reason = self._streaming_unavailable_reason()
        if not reason or not tracks:
            return tracks, start
        start = start if 0 <= start < len(tracks) else 0
        if not self._offline_path(tracks[start]):
            raise ProviderError(_t("Playback is disabled: {}", reason))
        kept = [i for i, t in enumerate(tracks) if i == start or self._offline_path(t)]
        return [tracks[i] for i in kept], kept.index(start)

    def start_playback(self, *, context_uri: Optional[str] = None,
                       uris: Optional[List[str]] = None, offset: Optional[dict] = None,
                       position_ms: Optional[int] = None):
        self._check_playback()
        start = 0
        tracks: List[dict] = []
        if context_uri:
            tracks = [self._remember(t) for t in (self.context_tracks(context_uri) or []) if t]
            if isinstance(offset, dict):
                if isinstance(offset.get("position"), int):
                    start = offset["position"]
                elif offset.get("uri"):
                    start = next((i for i, t in enumerate(tracks)
                                  if t.get("uri") == offset["uri"]), 0)
        elif uris:
            # Room for the whole list first: each track fetched below would
            # otherwise push out others still to be looked up (F3A-2).
            self._fit_known(len(uris))
            want_uri = offset.get("uri") if isinstance(offset, dict) else None
            want_pos = offset.get("position") if isinstance(offset, dict) else None
            found = False
            for k, u in enumerate(uris):
                t = self._lookup(u)
                if t:
                    # The offset is honoured as with context_uri (S-20); positions
                    # are of ``uris``, moved past the ones that did not resolve.
                    # (The one asked for did not resolve: the next that did, not the first.)
                    if isinstance(want_pos, int) and k >= want_pos and not found:
                        start, found = len(tracks), True
                    elif want_uri and u == want_uri and not found:
                        start, found = len(tracks), True
                    tracks.append(t)
        self._play_tracks(tracks, start)
        if position_ms:
            # Best effort, like Spotify's position_ms (the base signature has it).
            try:
                self.seek_ms(int(position_ms))
            except Exception:
                logger.debug("%s: start position not applied", self.name, exc_info=True)

    def _urls_skipping_gone(self, tracks: List[dict], start: int, url_of):
        """C3: the URL of each track; one that cannot be played (a local file
        deleted, a disk unmounted) is left out with a notice instead of failing
        the whole list. Raises the first error only when nothing is left.
        Returns (tracks, urls, start) with ``start`` moved to the same track,
        or the next one kept when that one was left out."""
        kept, urls, first_exc = [], [], None
        new_start = None
        for i, t in enumerate(tracks):
            try:
                u = url_of(t)
            except ProviderError as exc:
                logger.warning("%s: skipping %s: %s", self.name, t.get("id"), exc)
                first_exc = first_exc or exc
                continue
            if new_start is None and i >= start:
                new_start = len(kept)
            kept.append(t)
            urls.append(u)
        if not urls:
            raise first_exc or ProviderError(_t("Nothing playable was found."))
        if len(kept) < len(tracks):
            self._notice(_t("Skipped {} unavailable track(s).", len(tracks) - len(kept)))
        return kept, urls, (new_start if new_start is not None else 0)

    def _play_tracks(self, tracks: List[dict], start: int = 0, *, paused: bool = False) -> None:
        if not tracks:
            raise ProviderError(_t("Nothing playable was found."))
        tracks, start = self._only_offline(tracks, start)
        # Whatever was waiting to be resumed is replaced, but only once mpv took
        # the new list: a failed start keeps it ("resume" still works, S-10).
        # Tracks already known to be unavailable are skipped (with a notice)
        # when playing a list; a single explicit track is always retried.
        if len(tracks) > 1:
            chosen = tracks[start] if 0 <= start < len(tracks) else None
            kept = [t for t in tracks if not self._is_marked_unavailable(t) or t is chosen]
            skipped = len(tracks) - len(kept)
            if skipped:
                self._notice(_t("Skipped {} unavailable track(s).", skipped))
                # By identity: two equal copies of the chosen song compare equal (S-8).
                start = next((i for i, t in enumerate(kept) if t is chosen), 0)
                tracks = kept
        self._last_started_id = None
        self._started_max_ms = 0
        # The look-up tables must hold the whole list mpv gets (a long playlist or
        # album list can pass the default cap, and the oldest entries, the start
        # among them, were dropped): room for each track's watch and direct URL.
        self._fit_known(len(tracks))
        if self._resolver is not None:
            # A new queue: drop pending resolutions and the old queue's direct entries (the
            # cache keeps the URLs themselves: still valid for the same tracks).
            try:
                self._resolver.cancel_pending()
            except Exception:
                logger.exception("%s: stream cache cancel failed", self.name)
            with self._meta_lock:
                for d in self._direct_to_watch:
                    self._url_to_track.pop(d, None)
                self._direct_to_watch.clear()
            self._window_pending = []
            tracks, urls, start = self._urls_skipping_gone(tracks, start, self._playable)
            with self._meta_lock:
                self._order = [self._direct_to_watch.get(u, u) for u in urls]
        else:
            tracks, urls, start = self._urls_skipping_gone(tracks, start, self._url_for)
        with self._meta_lock:
            self._queued_ids = []         # a new play replaces the whole queue, the user's too
            self._playing_queued = []
        try:
            if paused:
                self._player.load(urls, start, paused=True)
            else:
                self._player.load(urls, start)
        except MpvError as exc:
            raise ProviderError(f"mpv: {exc}") from exc
        self._pending = None
        if getattr(self, "_loop_unsent", False):  # repeat chosen while mpv was not running
            self._loop_unsent = False
            self._safe(self._player.set_loop, self._repeat)
        if self._shuffle and not paused:
            # Shuffle stays on across plays (shuffle_state says so): a new list is
            # shuffled too, the chosen track first (S-2). The app's own
            # shuffle(False) / play / shuffle(True) still ends the same way.
            with self._queue_lock:
                self._safe(self._player.command, "playlist-shuffle")
                self._pin_queue(current_first=True)
        self._queue_changed()
        self._crossfade_maybe_start()

    # ------------------------------------------------------------------ #
    # Session: resume where you left off (spt_tui/playback/session.py)
    # ------------------------------------------------------------------ #
    def session_snapshot(self) -> Optional[dict]:
        """What to write to disk now: the queue in the order mpv will play it,
        the current entry and its position. A restored session nobody started
        is kept as it is. None when nothing is loaded."""
        from ..playback import session
        pending = self._pending
        try:
            entries = self._entries()
            cur = self._current_index(entries)
            if cur is None:
                return dict(pending) if pending else None
            with self._meta_lock:
                tracks = [self._url_to_track.get(e.get("filename")) for e in entries]
            keep = [(i, t) for i, t in enumerate(tracks) if t]
            index = next((n for n, (i, _) in enumerate(keep) if i == cur), None)
            if index is None:
                return None
            pos = float(self._player.get("time-pos", 0.0) or 0.0)
            return session.make_snapshot([t for _, t in keep], index, int(pos * 1000),
                                         repeat=self._repeat, name=self._queue_name)
        except Exception:
            logger.exception("%s: session snapshot failed", self.name)
            return dict(pending) if pending else None

    def restore_session(self, snap: Optional[dict]) -> bool:
        """Keep ``snap`` as the pending session (nothing is loaded yet)."""
        from ..playback import session
        if not session.valid(snap) or self._entries():
            return False
        for t in snap["tracks"]:
            self._remember(t)
        self._pending = snap
        self._repeat = snap.get("repeat") or "off"
        return True

    def _pending_idle(self) -> Optional[dict]:
        """The pending session, if mpv is not playing anything of its own."""
        p = self._pending
        if p is None:
            return None
        try:
            if self._player.is_running() and self._current_index(self._entries()) is not None:
                self._pending = None      # something else is playing: the old session is gone
                return None
        except Exception:
            logger.exception("%s: pending session check failed", self.name)
        return p

    def _play_pending(self, index: Optional[int] = None, position_ms: Optional[int] = None) -> None:
        snap, self._pending = self._pending, None
        if not snap:
            return
        try:
            self._resume_snapshot(snap, index, position_ms)
        except Exception:
            if self._pending is None:
                self._pending = snap       # mpv did not start: keep the session to resume (S-10)
            raise

    def _resume_snapshot(self, snap: dict, index: Optional[int], position_ms: Optional[int]) -> None:
        from ..playback import session
        self._check_playback()
        tracks = [self._remember(dict(t)) for t in snap["tracks"]]
        same = index is None or index == snap["index"]
        index = snap["index"] if index is None else max(0, min(int(index), len(tracks) - 1))
        pos = int(snap.get("position_ms") or 0) if position_ms is None and same else int(position_ms or 0)
        self._queue_name = snap.get("name") or ""
        if pos < session.MIN_POSITION_MS:
            self._play_tracks(tracks, index)
        else:
            # Load paused, jump, then play: no half second of the intro first.
            self._play_tracks(tracks, index, paused=True)
            wait = getattr(self._player, "wait_loaded", None)
            if callable(wait) and wait():
                self._safe(self._player.seek, pos / 1000.0)
            self._safe(self._player.resume)
        self._safe(self._player.set_loop, self._repeat)

    def _pending_playback(self, snap: dict) -> dict:
        t = snap["tracks"][snap["index"]]
        return {
            "is_playing": False,
            "progress_ms": int(snap.get("position_ms") or 0),
            "item": dict(t),
            "currently_playing_type": "track",
            "shuffle_state": False,
            "repeat_state": self._repeat,
            "device": self._device(volume=getattr(self._player, "_volume", 0)),
            "_resumable": True,
        }

    def _safe(self, fn, *args) -> None:
        try:
            fn(*args)
        except MpvError:
            logger.exception("%s: mpv command failed", self.name)

    def _mpv_up(self) -> bool:
        """mpv is running. Every command starts it, so pause / repeat /
        shuffle with nothing loaded used to launch an idle mpv just to fail
        or do nothing (C14)."""
        fn = getattr(self._player, "is_running", None)
        try:
            return bool(fn()) if callable(fn) else True
        except Exception:
            return True

    def pause(self) -> None:
        if not self._mpv_up():
            return
        self._safe(self._player.pause)

    def resume(self) -> None:
        if self._pending_idle():
            self._play_pending()
            return
        if not self._mpv_up():
            return
        self._safe(self._player.resume)

    def has_next(self) -> bool:
        """False only when «next» would do nothing: the last song, without repeat."""
        p = self._pending_idle()
        if self._repeat == "context":
            return True
        if p:
            return p["index"] + 1 < len(p["tracks"])
        if not self._mpv_up():
            return True
        entries = self._player.playlist_entries() or []
        cur = next((i for i, e in enumerate(entries) if e.get("current")), None)
        return cur is None or cur + 1 < len(entries)

    def next(self) -> None:
        p = self._pending_idle()
        if p:
            n = len(p["tracks"])
            i = p["index"] + 1
            if i >= n and self._repeat != "context":
                return
            self._play_pending(i % n, 0)
            return
        if not self._mpv_up():      # nothing loaded: do not start an idle mpv (F3A-8)
            return
        r = self._resolver
        if r is not None:
            # The next entry is still a watch URL but its direct URL is cached: swap it now.
            try:
                nxt = self._window_from(self._player.playlist_entries())[:1]
                with self._meta_lock:
                    is_direct = bool(nxt) and nxt[0] in self._direct_to_watch
                direct = r.get(nxt[0]) if nxt and not is_direct else None
                if direct:
                    self._substitute(nxt[0], direct)
            except Exception:
                logger.exception("%s: swapping in the next stream failed", self.name)
        self._safe(self._player.next)
        self._queue_changed()

    def prev(self) -> None:
        p = self._pending_idle()
        if p:
            self._play_pending(max(0, p["index"] - 1), 0)
            return
        if not self._mpv_up():
            return
        self._safe(self._player.prev)
        self._queue_changed()

    def seek_ms(self, ms: int) -> None:
        p = self._pending_idle()
        if p:
            dur = int(p["tracks"][p["index"]].get("duration_ms") or 0)
            ms = max(0, int(ms or 0))
            p["position_ms"] = min(ms, dur) if dur else ms
            return
        if not self._mpv_up():
            return
        seconds = max(0, int(ms or 0)) / 1000.0
        self._seek_gen = gen = getattr(self, "_seek_gen", 0) + 1
        try:
            self._player.seek(seconds)
        except MpvError:
            # The song is still loading (mpv cannot seek yet): try again when it is.
            path = self._player.get("path", None)
            threading.Thread(target=self._seek_when_loaded, args=(gen, path, seconds),
                             name="spt-seek", daemon=True).start()

    def _seek_when_loaded(self, gen: int, path, seconds: float, *, tries: int = 40, pause: float = 0.25) -> None:
        for _ in range(tries):
            time.sleep(pause)
            # A later seek, another song or nothing loaded: this one no longer applies.
            if gen != self._seek_gen or not path or self._player.get("path", None) != path:
                return
            try:
                self._player.seek(seconds)
                return
            except MpvError:
                continue
        logger.info("%s: the seek was dropped, the song did not load in time", self.name)

    def set_volume(self, volume: int) -> None:
        self._safe(self._player.set_volume, volume)

    def repeat(self, state: str) -> None:
        self._repeat = state if state in ("off", "context", "track") else "off"
        if not self._mpv_up():
            self._loop_unsent = True          # sent when something is played (C14)
            self._queue_changed()
            return
        self._safe(self._player.set_loop, self._repeat)
        self._queue_changed()

    def shuffle(self, state: bool) -> None:
        self._shuffle = bool(state)
        if not self._mpv_up():               # nothing loaded: nothing to scatter (C14)
            return
        with self._queue_lock:            # nobody reaps the queue while it is scattered
            self._prune_queue()
            self._safe(self._player.command, "playlist-shuffle" if state else "playlist-unshuffle")
            if self._resolver is not None and not state:
                self._fix_unshuffle()
            # mpv's shuffle moves the current entry too: with it in the middle, everything before it
            # would never play. Like Spotify, the current track stays first and the whole rest of
            # the context follows (the user's queue right after it).
            self._pin_queue(current_first=bool(state))
        if self._resolver is not None:
            self._queue_changed()

    def _current_track(self) -> Optional[dict]:
        path = self._player.get("path") if self._player.is_running() else None
        if not path:
            return None
        with self._meta_lock:
            return self._url_to_track.get(path)

    def on_playback_state(self, track: Optional[dict], position_ms: int,
                          duration_ms: int, is_playing: bool) -> None:
        """Hook called on every state read (Subsonic scrobbles from here)."""
        return

    def _drain_player_errors(self) -> None:
        take = getattr(self._player, "take_errors", None)
        errs = take() if callable(take) else []
        if not errs:
            return
        by_id = {}
        try:
            by_id = {e.get("id"): e.get("filename") for e in self._player.playlist_entries()}
        except Exception:
            logger.exception("%s: reading mpv playlist entries failed", self.name)
        for err in errs:
            url = by_id.get(err.get("playlist_entry_id"))
            with self._meta_lock:
                track = self._url_to_track.get(url) if url else None
                watch = self._direct_to_watch.get(url) if url else None
            if watch is not None and self._resolver is not None:
                # A stale direct URL failed, not the track: no mark, no streak, no notice.
                self._direct_failed(err.get("playlist_entry_id"), url, watch)
                continue
            self.on_track_error(track or {}, str(err.get("file_error") or "unavailable"))

    def get_playback(self) -> dict:
        try:
            self._drain_player_errors()
        except Exception:
            logger.exception("%s: draining mpv errors failed", self.name)
        self._prune_queue()               # a queued track that already played leaves mpv's playlist
        st = self._player.state()
        if not st.get("running") or st.get("idle"):
            self.on_playback_state(None, 0, 0, False)
            p = self._pending
            return self._pending_playback(p) if p else {}
        self._prefetch_tick(st)
        track = self._current_track()
        if not track:
            return {}
        mpv_dur = float(st.get("duration") or 0)
        dur_ms = int(round(mpv_dur * 1000)) or int(track.get("duration_ms") or 0)
        pos_ms = int(round(float(st.get("position") or 0) * 1000))
        # While mpv is still opening the stream (yt-dlp resolving, buffering)
        # there is no duration yet: report "not playing" so the bar does not
        # extrapolate a position that then jumps back.
        loading = mpv_dur <= 0 and pos_ms <= 0
        is_playing = not bool(st.get("paused")) and not loading
        if is_playing:
            # The same song again (repeat=track, a duplicate next in the list) is a
            # new start too: back near 0 after more than half was heard (S-9).
            # Tracks without an id are told apart by uri / name.
            key = track.get("id") or track.get("uri") or track.get("name")
            seen_ms = int(getattr(self, "_started_max_ms", 0) or 0)
            again = (key == self._last_started_id and pos_ms < 3000 and dur_ms > 0
                     and seen_ms > dur_ms // 2)
            if key != self._last_started_id or again:
                self._last_started_id = key
                self._started_max_ms = 0
                self.on_track_started(track)
            self._started_max_ms = max(int(getattr(self, "_started_max_ms", 0) or 0), pos_ms)
        item = dict(track)
        if dur_ms:
            item["duration_ms"] = dur_ms
        try:
            self.on_playback_state(track, pos_ms, dur_ms, is_playing)
        except Exception:
            logger.exception("%s: playback hook failed", self.name)
        return {
            "is_playing": is_playing,
            "progress_ms": pos_ms,
            "item": item,
            "currently_playing_type": "track",
            "shuffle_state": self._shuffle,
            "repeat_state": self._repeat,
            "device": self._device(volume=st.get("volume")),
        }

    def _device(self, volume=None) -> dict:
        return {"id": MPV_DEVICE_ID, "name": f"mpv ({_t(self.display_name)})", "type": "Computer",
                "is_active": True, "volume_percent": int(volume if volume is not None else 0)}

    def devices(self) -> List[dict]:
        if self.playback_unavailable_reason():
            return []
        return [self._device(volume=getattr(self._player, "_volume", 0))]
