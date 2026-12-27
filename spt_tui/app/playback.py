"""Playback control, now-playing bar and progress rendering."""

from __future__ import annotations

import time
import threading
from time import monotonic as _mono
from typing import Optional

from ..ui.keymap import esc as rich_escape  # Textual-safe: escapes every "[" (A5/C5)

try:
    import requests
except Exception:
    requests = None

from .. import config
from ..config import logger
from ..i18n import t as _t
from .now_bar import NowBarMixin
from .favorites import FavoritesMixin


def playback_reason(exc: BaseException) -> str:
    """Why a playback call failed, in one line: spotipy's text starts with «http status: 403,
    code: -1 - https://…», which says nothing to anybody."""
    text = str(getattr(exc, "msg", None) or exc or "").strip()
    text = text.splitlines()[-1].strip() if text else type(exc).__name__
    low = text.lower()
    if "restriction violated" in low:
        return _t("the device does not allow it right now")
    if "no active device" in low or "device not found" in low:
        return _t("no active Spotify device: choose one in Devices (D)")
    return text[:160]


class _PollDown(Exception):
    """Internal: the playback poll failed, skip the follow-up requests."""


class PlaybackMixin(FavoritesMixin, NowBarMixin):
    # Last track shown in the Now Playing bar; read before any playback has been
    # seen (e.g. while every request fails), so it needs a default.
    _bar_last_track = None
    _bar_track_is_recent = False     # the bar shows the last played song, nothing is loaded

    def _cached_pos_ms(self) -> int:
        """Estimated playback position from cached state + wall clock — no
        network call. Used both by the now-bar tick and the lyrics view so the
        two never disagree and neither blocks on a fresh get_playback()."""
        base = int(getattr(self, "_now_internal_pos_ms", 0) or 0)
        if getattr(self, "_now_internal_is_playing", False):
            elapsed = int((_mono() * 1000.0) - float(getattr(self, "_now_internal_last_wall_ms", 0.0) or 0.0))
        else:
            elapsed = 0
        pos = max(0, base + elapsed)
        dur = int(getattr(self, "_now_internal_dur_ms", 0) or 0)
        if dur and pos > dur:
            pos = dur
        return pos

    def _get_current_or_last_track(self) -> tuple[dict | None, int, int, bool]:
        # One provider for the whole poll, and its answer only written into the
        # app's state while it is still the active one: a poll in flight when
        # the provider was switched put the old provider's song in the new
        # one's "last seen" (its bar showed it, paused) and its shuffle/volume,
        # and its follow-up look-ups went to the new provider (D-15).
        prov = self.spotify

        def mine() -> bool:
            return prov is getattr(self, "spotify", None)

        try:
            # Spotify sampled progress_ms somewhere between sending the request
            # and receiving the answer: remember the midpoint so _sync_playback
            # can anchor the position there, not at the end of this whole call
            # (which may also include track()/episode() metadata look-ups).
            t0 = _mono()
            pb = prov.get_playback() or {}
            self._pb_sample_wall_ms = (t0 + _mono()) * 500.0
            item = pb.get("item") or pb.get("track") or pb.get("episode") or None
            ctype = (pb.get("currently_playing_type") or "").lower()

            is_playing = False
            progress_ms = 0
            duration_ms = 0
            if not item and ctype == "episode":
                try:
                    try:
                        extra_pb = prov.ensure().current_playback(additional_types='episode,track')
                    except TypeError:
                        try:
                            extra_pb = prov.ensure().currently_playing()
                        except Exception:
                            extra_pb = None
                    except Exception:
                        extra_pb = None

                    if extra_pb:
                        ei = extra_pb.get('item') or extra_pb.get('track') or extra_pb.get('episode')
                        if ei:
                            item = ei
                            progress_ms = int(extra_pb.get('progress_ms') or progress_ms or 0)
                            duration_ms = int((item or {}).get('duration_ms') or duration_ms or 0)
                            is_playing = bool(extra_pb.get('is_playing') or is_playing)
                except Exception:
                    logger.exception("NowBar get_current: explicit current_playback attempt failed")
                if not item:
                    try:
                        placeholder = {
                            "type": "episode",
                            "name": _t("(Podcast episode)"),
                            "publisher": None,
                            "duration_ms": 0,
                            "id": None,
                            "uri": None,
                        }
                        return placeholder, int(pb.get("progress_ms") or 0), 0, bool(pb.get("is_playing"))
                    except Exception:
                        logger.debug("_get_current_or_last_track: ignored exception", exc_info=True)
            # Only a real answer says what shuffle / repeat / volume are: an empty one
            # (idle device, failed or rate-limited poll) used to switch them "off" and
            # set the volume to 0, which the next volume key then started from.
            if pb and mine():
                try:
                    # A7: a poll in flight when shuffle/repeat was pressed brings
                    # the old value: keep ours for a moment (like the volume).
                    hold = self._mode_hold_active()
                    if "shuffle_state" in pb and not hold:
                        self._now_shuffle = bool(pb.get("shuffle_state"))
                    if "repeat_state" in pb and not hold:
                        self._now_repeat_state = str(pb.get("repeat_state") or "off")
                    vol = (pb.get("device") or {}).get("volume_percent")
                    if vol is not None and not self._volume_hold_active():
                        self._now_volume = int(vol)
                except Exception:
                    logger.debug("playback state fields unreadable", exc_info=True)
            is_playing = bool(pb.get("is_playing"))
            progress_ms = int(pb.get("progress_ms") or 0)
            duration_ms = int((item or {}).get("duration_ms") or 0)

            if item and duration_ms <= 0:
                try:
                    itid = item.get("id")
                    ittype = (item.get("type") or "").lower()
                    if itid:
                        if ittype == "episode":
                            try:
                                full = prov.ensure().episode(itid) or {}
                                duration_ms = int(full.get("duration_ms") or 0)
                                item = {**item, **full}
                            except Exception:
                                logger.debug("_get_current_or_last_track: ignored exception", exc_info=True)
                        else:
                            try:
                                full = prov.ensure().track(itid) or {}
                                duration_ms = int(full.get("duration_ms") or 0)
                                item = {**item, **full}
                            except Exception:
                                logger.debug("_get_current_or_last_track: ignored exception", exc_info=True)
                except Exception:
                    logger.exception("Could not fetch full item metadata for duration")

            if item:
                if mine():
                    self._bar_last_track = item
                    self._bar_track_is_recent = False
                    self._pb_last_seen = (id(prov), item, progress_ms, duration_ms)
                    self._pb_uncertain = False
                    self._pb_empty_since = None
                return item, progress_ms, duration_ms, is_playing
            # An empty answer after a real one (Spotify drops a paused, idle
            # device now and then, and a rate-limited poll looks the same):
            # keep that track where it was. Falling back to "recently played"
            # here made the bar flip between the paused song and the last
            # FINISHED one on every other poll.
            seen = getattr(self, "_pb_last_seen", None)
            if seen and seen[0] == id(prov):
                _, s_item, s_pos, s_dur = seen
                # This answer says nothing for sure (a failed / rate-limited poll looks
                # the same): flagged so auto-radio and the like do not act on it.
                self._pb_uncertain = True
                now = _mono()
                if getattr(self, "_pb_empty_since", None) is None:
                    self._pb_empty_since = now
                was_playing = bool(getattr(self, "_now_internal_is_playing", False))
                pos = self._cached_pos_ms()
                if s_dur:
                    pos = min(pos, s_dur)
                if was_playing and now - self._pb_empty_since < self.PB_EMPTY_GRACE_S:
                    # Music was playing: keep it playing where it should be by now (showing
                    # "paused" a few seconds back also slowed the polling to the idle rate).
                    return s_item, pos, s_dur, True
                return s_item, pos if was_playing else s_pos, s_dur, False
            try:
                # The poll itself just failed (network down): asking for the
                # history would only fail too. Fall through to the last track.
                if getattr(prov, "net_fails", 0):
                    raise _PollDown()
                rp = prov.recently_played(limit=1) or {}
                arr = rp.get("items") or []
                if arr:
                    it = arr[0] or {}
                    last_track = it.get("track") or it.get("episode") or None
                    if last_track and mine():
                        dur = int(last_track.get("duration_ms") or 0)
                        if dur <= 0:
                            try:
                                lid = last_track.get("id")
                                ltype = (last_track.get("type") or "").lower()
                                if lid:
                                    if ltype == "episode":
                                        try:
                                            full = prov.ensure().episode(lid) or {}
                                            dur = int(full.get("duration_ms") or 0)
                                            last_track = {**last_track, **full}
                                        except Exception:
                                            logger.debug("_get_current_or_last_track: ignored exception", exc_info=True)
                                    else:
                                        try:
                                            full = prov.ensure().track(lid) or {}
                                            dur = int(full.get("duration_ms") or 0)
                                            last_track = {**last_track, **full}
                                        except Exception:
                                            logger.debug("_get_current_or_last_track: ignored exception", exc_info=True)
                            except Exception:
                                logger.exception("Could not fetch duration for recently_played item")
                        self._bar_last_track = last_track
                        # From the history, not loaded: F saves the highlighted row first (F3C-3).
                        self._bar_track_is_recent = True
                        # Asked once: later empty polls reuse it (no history call every 1.5 s).
                        self._pb_last_seen = (id(prov), last_track, 0, dur)
                        return last_track, 0, dur, False
            except _PollDown:
                pass
            except Exception:
                logger.exception("recently_played failed on _get_current_or_last_track")
            if self._bar_last_track:
                lt = self._bar_last_track
                return lt, 0, int(lt.get("duration_ms") or 0), False
            return None, 0, 0, False
        except Exception:
            logger.exception("Error in _get_current_or_last_track")
            return None, 0, 0, False

    # Spotify is polled over the network and its API rate-limits: the position
    # is extrapolated locally, so it is asked every SYNC_REMOTE_PLAYING s while
    # playing and every SYNC_REMOTE_IDLE s paused / idle, right away when the
    # song is about to end, and after each of the user's own actions (force).
    # Local providers (mpv) keep the 1.5 s timer: their poll costs nothing.
    # Both can be changed in Settings > Providers > Spotify requests
    # (`spotify_poll_playing` / `spotify_poll_idle` in spt_config.json).
    SYNC_REMOTE_PLAYING = 5.0
    SYNC_REMOTE_IDLE = 15.0
    POLL_PLAYING_RANGE = (2, 60)
    POLL_IDLE_RANGE = (5, 300)
    SYNC_LONG_IDLE_AFTER = 300.0      # nothing playing for this long: ask less often
    SYNC_LONG_IDLE = 45.0

    def _poll_interval(self, playing: bool) -> float:
        """Seconds between Spotify playback polls (from the config, clamped)."""
        key, default, (lo, hi) = (("spotify_poll_playing", self.SYNC_REMOTE_PLAYING, self.POLL_PLAYING_RANGE)
                                  if playing else
                                  ("spotify_poll_idle", self.SYNC_REMOTE_IDLE, self.POLL_IDLE_RANGE))
        cfg = config.LOCAL_CFG if isinstance(config.LOCAL_CFG, dict) else {}
        try:
            v = float(cfg.get(key, default))
        except (TypeError, ValueError):
            v = default
        return float(max(lo, min(hi, v)))

    def _sync_due(self) -> bool:
        prov = getattr(self, "spotify", None)
        left = getattr(prov, "rate_limit_left", None)
        if not callable(left):
            return True                       # not a remote provider
        try:
            if float(left()) > 0:
                return False                  # rate-limited: leave Spotify alone
        except Exception:
            logger.debug("_sync_due: rate_limit_left failed", exc_info=True)
        now = _mono()
        last = float(getattr(self, "_sync_last_mono", 0.0) or 0.0)
        if not last or getattr(self, "_sync_last_prov", None) is not prov:
            return True
        try:
            changed = getattr(prov, "state_changed_at", None)
            if callable(changed) and float(changed()) > last and now - float(changed()) >= 0.3:
                self._idle_since = None
                return True                   # we just played / skipped / seeked: look again
        except Exception:
            logger.debug("_sync_due: state_changed_at failed", exc_info=True)
        playing = bool(getattr(self, "_now_internal_is_playing", False))
        if playing:
            dur = int(getattr(self, "_now_internal_dur_ms", 0) or 0)
            try:
                if dur and self._cached_pos_ms() >= dur - 800 and now - last >= 1.0:
                    return True               # the song is ending: find the next one
                waiting = getattr(prov, "feed_waiting", None)
                if (dur and now - last >= 5.0 and callable(waiting) and waiting()
                        and self._cached_pos_ms() >= dur - 20000):
                    return True               # its next song has to be queued before it ends
            except Exception:
                logger.debug("_sync_due: position failed", exc_info=True)
        interval = self._poll_interval(playing)
        if playing:
            self._idle_since = None
        else:
            since = getattr(self, "_idle_since", None)
            if since is None:
                self._idle_since = now
            elif now - since >= self.SYNC_LONG_IDLE_AFTER:
                interval = max(interval, self.SYNC_LONG_IDLE)     # left open and forgotten
        return now - last >= interval

    def _sync_playback(self, force: bool = False) -> None:
        # Runs off a 1.5s timer (main thread); do the network fetch on a worker
        # so the event loop never blocks, then apply UI updates on the main thread.
        #
        # P4: a non-blocking guard keeps at most one sync worker in flight, so a
        # slow (>1.5s) fetch cannot pile up workers. A sequence number lets a
        # worker drop its result if a newer sync has meanwhile taken over, so an
        # old, slow worker can never overwrite a newer one's published state.
        # Never poll while the provider is being swapped: the old one is
        # being closed and its answer would be stale anyway.
        if getattr(self, "_switching_provider", False):
            return
        # Backoff while the provider cannot be reached (see _sync_backoff).
        if _mono() < float(getattr(self, "_sync_skip_until", 0.0) or 0.0):
            return
        if not force and not self._sync_due():
            return
        lock = getattr(self, "_sync_worker_lock", None)
        if lock is None:
            # The timer (UI thread) and a playback worker's resync can both be
            # first: one lock for both, or two polls ran at once (D-19).
            with self._LATEST_LOCK:
                lock = self.__dict__.get("_sync_worker_lock")
                if lock is None:
                    lock = self._sync_worker_lock = threading.Lock()
        if not lock.acquire(blocking=False):
            return  # a sync worker is already running; skip this tick
        self._sync_last_mono = _mono()
        self._sync_last_prov = getattr(self, "spotify", None)

        self._sync_seq = int(getattr(self, "_sync_seq", 0)) + 1
        my_seq = self._sync_seq

        def worker():
            try:
                started = _mono()
                self._pb_sample_wall_ms = None
                prov = self.spotify
                try:
                    item, pos_ms, dur_ms, is_playing = self._get_current_or_last_track()
                except Exception:
                    logger.exception("_sync_playback failed")
                    return
                # The provider was swapped while this ran: drop the answer, and
                # neither its backoff nor its notices apply to the new one (D-6).
                if prov is not self.spotify:
                    return
                self._sync_backoff(prov)
                self._show_provider_notices(prov)
                if is_playing:
                    self._session_save(prov=prov)
                self._scrobble_tick(prov, item, pos_ms, dur_ms, is_playing)
                # B14: a long list sent in parts; the provider sends the next part.
                tick = getattr(prov, "play_window_tick", None)
                if callable(tick):
                    try:
                        tick(item, int(pos_ms or 0), int(dur_ms or 0), bool(is_playing))
                    except Exception:
                        logger.exception("play window tick failed")
                # Drop stale results: a newer sync has superseded this one.
                if my_seq != getattr(self, "_sync_seq", my_seq):
                    return
                # A seek / play-pause / skip issued while this fetch was in
                # flight: the answer predates it and would drag the position
                # (and the lyrics) back until the next tick. Keep the local state.
                if float(getattr(self, "_now_local_edit_mono", 0.0) or 0.0) >= started:
                    return
                try:
                    # Before the new answer replaces it: for "the queue has ended" (radio.py).
                    prev_state = (getattr(self, "_now_internal_track_id", None), self._cached_pos_ms(),
                                  int(getattr(self, "_now_internal_dur_ms", 0) or 0),
                                  bool(getattr(self, "_now_internal_is_playing", False)))
                except Exception:
                    prev_state = None
                new_id = (item or {}).get('id') if item else None
                track_changed = new_id != getattr(self, "_now_internal_track_id", None)
                self._now_internal_track_id = new_id
                self._now_internal_pos_ms = int(pos_ms or 0)
                self._now_internal_dur_ms = int(dur_ms or 0)
                self._now_internal_is_playing = bool(is_playing)
                observe = getattr(self, "_auto_radio_observe", None)
                if callable(observe):
                    try:
                        observe(prev_state, item, int(pos_ms or 0), int(dur_ms or 0), bool(is_playing))
                    except Exception:
                        logger.exception("auto radio check failed")
                sample = getattr(self, "_pb_sample_wall_ms", None)
                self._now_internal_last_wall_ms = sample if sample is not None else _mono() * 1000.0
                if item:
                    self._bar_last_track = item
                    self._bar_track_is_recent = False

                def apply():
                    # Re-check under the same sequence before touching widgets.
                    if my_seq != getattr(self, "_sync_seq", my_seq):
                        return
                    if track_changed:
                        try:
                            self._refresh_playing_highlight()
                        except Exception:
                            logger.debug("apply: ignored exception", exc_info=True)
                        # The queue on screen must not keep showing the track that just
                        # started (or a queued one that already played).
                        rv = getattr(self, "_right_view", None)
                        if rv and rv[0] == "queue":
                            try:
                                self._refresh_queue_table()
                            except Exception:
                                logger.exception("refreshing the queue on track change failed")
                    try:
                        self._update_now_bar()
                    except Exception:
                        logger.debug("apply: ignored exception", exc_info=True)
                try:
                    self.call_from_thread(apply)
                except Exception:
                    logger.debug("apply: ignored exception", exc_info=True)
            finally:
                lock.release()
        threading.Thread(target=worker, daemon=True).start()

    # Poll every 1.5 s while healthy; after consecutive failures wait 3, 6, 12,
    # 24, then 30 s between attempts.
    SYNC_BACKOFF_MAX = 30.0

    def _sync_backoff(self, prov) -> None:
        """Space the playback polls out while the provider is unreachable and say
        so once on the status line (and once more when it comes back)."""
        fails = int(getattr(prov, "net_fails", 0) or 0)
        was_down = bool(getattr(self, "_sync_offline", False))
        if fails <= 0:
            self._sync_skip_until = 0.0
            if was_down:
                self._sync_offline = False
                self._notify_from_thread(_t("Back online"))
            return
        delay = min(self.SYNC_BACKOFF_MAX, 1.5 * (2 ** min(fails, 6)))
        self._sync_skip_until = _mono() + delay
        if not was_down:
            self._sync_offline = True
            self._notify_from_thread(_t("No connection: retrying in the background"), warn=True)

    def _notify_from_thread(self, message: str, **kw) -> None:
        if getattr(self, "_closing", False):
            return
        try:
            self.call_from_thread(lambda: self._notify(message, **kw))
        except Exception:
            logger.debug("could not post a status message from a worker")

    def _show_provider_notices(self, prov) -> None:
        """Background messages from the provider (e.g. an unavailable track
        mpv skipped) go to the status line."""
        take = getattr(prov, "take_notices", None)
        if not callable(take):
            return
        try:
            notes = take()
        except Exception:
            logger.exception("take_notices failed")
            return
        if not isinstance(notes, list) or not notes:
            return
        msg = " · ".join(dict.fromkeys(str(n) for n in notes[-3:]))
        try:
            self.call_from_thread(self._notify, f"[b]{rich_escape(msg)}[/b]", warn=True, seconds=6.0)
        except Exception:
            logger.debug("provider notice dropped")

    def _ellipsis_middle(self, text: str, max_len: int) -> str:
        s = str(text or "")
        if len(s) <= max_len: return s
        keep = max(1, max_len - 1)
        left = keep // 2
        right = keep - left
        return s[:left] + "…" + s[-right:]

    def _run_playback_call(self, fn, *, resync_after: float = None):
        """Fire a mutating Spotify call on a background thread so the single
        keypress that triggered it never blocks the UI on a network round
        trip. Optionally re-syncs cached state afterwards (for actions whose
        outcome isn't fully predictable locally, e.g. next/prev/seek).

        Those calls change the position, so a sync fetch started before the
        call reached Spotify is discarded (see _now_local_edit_mono).

        The calls go out one at a time, in the order of the key presses: one
        thread per press let Space pressed twice send "pause" before "play"
        (the music played on while the bar said paused) and two quick "next"
        race each other inside the provider (D-14). None is dropped (three
        presses of next skip three songs)."""
        if resync_after is not None:
            self._now_local_edit_mono = _mono()
        with self._LATEST_LOCK:
            fifo = self.__dict__.get("_pb_fifo")
            if fifo is None:
                fifo = self._pb_fifo = []
            fifo.append((fn, resync_after))
            if self.__dict__.get("_pb_fifo_busy"):
                return
            self._pb_fifo_busy = True

        def worker():
            resync = None
            while True:
                with self._LATEST_LOCK:
                    if not fifo:
                        self._pb_fifo_busy = False
                        break
                    f, after = fifo.pop(0)
                try:
                    if f() is False:       # refused: Spotify's transport calls only logged it
                        self._playback_error(getattr(self.spotify, "transport_error", None)
                                             or RuntimeError(_t("it was not accepted")))
                except Exception as exc:
                    logger.exception("playback call failed")
                    self._playback_error(exc)
                if after is not None:
                    self._now_local_edit_mono = _mono()
                    resync = max(resync or 0.0, float(after))
            if resync is not None:
                try:
                    time.sleep(resync)
                    self._sync_playback(force=True)
                except Exception:
                    logger.debug("worker: ignored exception", exc_info=True)
        threading.Thread(target=worker, name="spt-playback", daemon=True).start()

    MODE_HOLD_S = 2.0                   # A7: the poll does not overwrite shuffle/repeat just set
    _LATEST_LOCK = threading.Lock()

    def _mode_hold_active(self) -> bool:
        return _mono() < float(getattr(self, "_mode_hold_until", 0.0) or 0.0)

    def _latest_call(self, kind: str, fn, *, resync_after: float = None, hold_mode: bool = False):
        """A7: like _run_playback_call, but per ``kind`` (seek, shuffle, repeat)
        one worker sends the calls one at a time and only the LATEST pending one
        (the ones in between are dropped), so a held key cannot leave an older
        value arriving last. ``hold_mode`` keeps the poll from overwriting
        shuffle/repeat until MODE_HOLD_S after the last call finished."""
        lock = self._LATEST_LOCK
        with lock:
            pending = getattr(self, "_latest_pending", None)
            if pending is None:
                pending = self._latest_pending = {}
            busy = getattr(self, "_latest_busy", None)
            if busy is None:
                busy = self._latest_busy = set()
            pending[kind] = fn
            if resync_after is not None:
                self._now_local_edit_mono = _mono()
            if hold_mode:
                self._mode_hold_until = _mono() + self.MODE_HOLD_S
            if kind in busy:
                return
            busy.add(kind)

        def worker():
            while True:
                with lock:
                    f = pending.pop(kind, None)
                    if f is None:
                        busy.discard(kind)
                        break
                try:
                    f()
                except Exception as exc:
                    logger.exception("playback call failed (%s)", kind)
                    self._playback_error(exc)
                with lock:
                    if resync_after is not None:
                        self._now_local_edit_mono = _mono()
                    if hold_mode:
                        self._mode_hold_until = _mono() + self.MODE_HOLD_S
            if resync_after is not None:
                try:
                    time.sleep(resync_after)
                    self._sync_playback(force=True)
                except Exception:
                    logger.debug("latest call resync failed", exc_info=True)
        threading.Thread(target=worker, name=f"spt-{kind}", daemon=True).start()

    def _playback_error(self, exc: BaseException) -> None:
        """A failed next/prev/pause/seek/shuffle/repeat used to be log-only: with
        "No active device" or a Free account the key just did nothing (D-10).
        One short line, at most every VOLUME_ERROR_EVERY seconds."""
        now = _mono()
        if now - float(getattr(self, "_playback_err_at", 0.0) or 0.0) < self.VOLUME_ERROR_EVERY:
            return
        self._playback_err_at = now
        self._notify_from_thread(_t("[b]Playback:[/b] {}", rich_escape(playback_reason(exc))), warn=True, seconds=6.0)

    def _nothing_to_control(self) -> bool:
        """Nothing loaded: say so, or the key looks broken."""
        if getattr(self, "_bar_last_track", None) or getattr(self, "_now_internal_track_id", None):
            return False
        prov = self.spotify
        if not callable(getattr(prov, "has_next", None)):
            return False           # a remote player (Spotify) may have something the app has not seen yet
        idle = getattr(prov, "_pending_idle", None)
        if callable(idle) and idle():
            return False           # last session, waiting to be resumed
        self._notify(_t("[b]Nothing is playing:[/b] choose a song and press Enter."))
        return True

    PB_EMPTY_GRACE_S = 20.0             # empty answers while playing: keep "playing" this long
    VOLUME_ERROR_EVERY = 6.0
    VOLUME_HOLD_S = 2.0                 # the poll does not overwrite a volume just set
    _VOLUME_LOCK = threading.Lock()

    def _volume_hold_active(self) -> bool:
        return _mono() < float(getattr(self, "_volume_hold_until", 0.0) or 0.0)

    def _volume_call(self, vol: int) -> None:
        """Set the volume on the device that plays (any thread-safe caller).

        Holding the key sends many values: one worker sends them one at a time and
        always the LATEST (the ones in between are dropped), so requests cannot
        arrive out of order and leave an older value. For VOLUME_HOLD_S after the
        last change the playback poll keeps our value (a poll already in flight
        would bring the old one back and the next key press would start from it).
        When the device refuses (phones usually do not allow remote volume), say
        why, at most every few seconds, and re-read the real volume so the bar
        does not lie."""
        prov = self.spotify
        lock = self._VOLUME_LOCK
        with lock:
            self._volume_want = int(vol)
            self._volume_hold_until = _mono() + self.VOLUME_HOLD_S
            if getattr(self, "_volume_busy", False):
                return
            self._volume_busy = True

        def worker():
            while True:
                with lock:
                    v = getattr(self, "_volume_want", None)
                    self._volume_want = None
                    if v is None:
                        self._volume_busy = False
                        return
                try:
                    prov.set_volume(v)
                except Exception as exc:
                    with lock:
                        self._volume_want = None          # the device refuses: drop the rest
                        self._volume_busy = False
                        self._volume_hold_until = 0.0     # let the resync show the real volume
                    logger.info("volume: %s", exc)
                    now = _mono()
                    if now - float(getattr(self, "_volume_err_at", 0.0) or 0.0) >= self.VOLUME_ERROR_EVERY:
                        self._volume_err_at = now
                        msg = rich_escape(str(exc) or type(exc).__name__)
                        self._notify_from_thread(_t("[b]Volume:[/b] {}", msg), warn=True, seconds=6.0)
                    try:
                        self._sync_playback(force=True)
                    except Exception:
                        logger.debug("volume resync failed", exc_info=True)
                    return
                with lock:
                    self._volume_hold_until = _mono() + self.VOLUME_HOLD_S
        threading.Thread(target=worker, name="spt-volume", daemon=True).start()

    def _volume_base(self) -> int:
        """The volume a key press starts from (0 is a real value, not "unknown")."""
        v = getattr(self, "_now_volume", None)
        try:
            return max(0, min(100, int(v))) if v is not None else 50
        except (TypeError, ValueError):
            return 50

    def _playback_allowed(self, cap: str) -> bool:
        """Capability gate for the playback keys (Free/Subsonic/... may not
        support them). Objects without the helper (bare mixin use) allow all."""
        req = getattr(self, "_require_cap", None)
        return req(cap) if callable(req) else True

    def action_next(self):
        if not self._playback_allowed("can_control_playback"):
            return
        if self._nothing_to_control():
            return
        prov = self.spotify

        def go():
            more = getattr(prov, "has_next", None)
            if callable(more) and more() is False:
                self._notify_from_thread(_t("[b]No more songs in the queue.[/b]"))
                return None
            return prov.next()
        self._run_playback_call(go, resync_after=0.4)

    def action_play_pause(self):
        # Toggle from cached state (refreshed at least every 1.5s by
        # _sync_playback) instead of blocking the UI on a fresh get_playback().
        if not self._playback_allowed("can_control_playback"):
            return
        if self._nothing_to_control():
            return
        was_playing = bool(getattr(self, '_now_internal_is_playing', False))
        new_playing = not was_playing
        # Freeze the extrapolated position first: re-stamping the clock alone
        # threw away the time played since the last sync (up to 1.5 s), so a
        # pause jumped the bar/lyrics back and a quick resume stayed behind.
        self._now_internal_pos_ms = self._cached_pos_ms()
        self._now_internal_is_playing = new_playing
        self._now_internal_last_wall_ms = _mono() * 1000.0
        try:
            self._update_now_bar()
        except Exception:
            logger.debug("action_play_pause: ignored exception", exc_info=True)
        self._run_playback_call(self.spotify.resume if new_playing else self.spotify.pause, resync_after=0.4)

    def action_prev_logic(self):
        if not self._playback_allowed("can_control_playback"):
            return
        if self._nothing_to_control():
            return
        progress = self._cached_pos_ms()
        if progress > 3000:
            # Back at 0 here too: a second press right away (before the poll)
            # still saw > 3 s and restarted the song again instead of going to
            # the previous one (D-17).
            self._now_internal_pos_ms = 0
            self._now_internal_last_wall_ms = _mono() * 1000.0
            try:
                self._update_now_bar()
            except Exception:
                logger.debug("action_prev_logic: ignored exception", exc_info=True)
            self._run_playback_call(lambda: self.spotify.seek_ms(0), resync_after=0.4)
        else:
            self._run_playback_call(self.spotify.prev, resync_after=0.4)

    def _seek_step_ms(self, typ: Optional[str]) -> int:
        try:
            track_s = int((config.LOCAL_CFG.get('seek_seconds_track') if isinstance(config.LOCAL_CFG, dict) else None) or 5)
        except (TypeError, ValueError):
            track_s = 5
        try:
            episode_s = int((config.LOCAL_CFG.get('seek_seconds_episode') if isinstance(config.LOCAL_CFG, dict) else None) or 15)
        except (TypeError, ValueError):
            episode_s = 15
        return (episode_s * 1000) if typ == "episode" else (track_s * 1000)

    @staticmethod
    def _volume_step(key: str) -> int:
        """A4: percent per volume key press, from Settings (default 5)."""
        try:
            v = int((config.LOCAL_CFG.get(key) if isinstance(config.LOCAL_CFG, dict) else None) or 5)
        except (TypeError, ValueError):
            v = 5
        return max(1, min(100, v))

    def action_seek_back(self):
        if not self._playback_allowed("can_seek"):
            return
        item = getattr(self, '_bar_last_track', None) or {}
        delta_ms = self._seek_step_ms(item.get('type'))
        new_pos = max(0, self._cached_pos_ms() - delta_ms)
        self._now_internal_pos_ms = new_pos
        self._now_internal_last_wall_ms = _mono() * 1000.0
        try:
            self._update_now_bar()
        except Exception:
            logger.debug("action_seek_back: ignored exception", exc_info=True)
        self._latest_call("seek", lambda: self.spotify.seek_ms(new_pos), resync_after=0.35)

    def action_seek_fwd(self):
        if not self._playback_allowed("can_seek"):
            return
        item = getattr(self, '_bar_last_track', None) or {}
        delta_ms = self._seek_step_ms(item.get('type'))
        dur = int(getattr(self, '_now_internal_dur_ms', 0) or 0)
        new_pos = self._cached_pos_ms() + delta_ms
        if dur and new_pos > dur:
            new_pos = max(0, dur - 200)
        self._now_internal_pos_ms = new_pos
        self._now_internal_last_wall_ms = _mono() * 1000.0
        try:
            self._update_now_bar()
        except Exception:
            logger.debug("action_seek_fwd: ignored exception", exc_info=True)
        self._latest_call("seek", lambda: self.spotify.seek_ms(new_pos), resync_after=0.35)

    def action_toggle_shuffle(self):
        if not self._playback_allowed("can_shuffle_repeat"):
            return
        new_state = not bool(getattr(self, '_now_shuffle', False))
        self._now_shuffle = new_state
        self._latest_call("shuffle", lambda: self.spotify.shuffle(new_state), hold_mode=True)

    def action_toggle_repeat(self):
        if not self._playback_allowed("can_shuffle_repeat"):
            return
        # A7: step from the state shown (it may have been changed on the phone),
        # not from a local index that the poll never updates.
        cyc = self.repeat_state_cycle
        cur = getattr(self, '_now_repeat_state', None)
        idx = cyc.index(cur) if cur in cyc else self.repeat_idx
        self.repeat_idx = (idx + 1) % len(cyc)
        new_state = cyc[self.repeat_idx]
        self._now_repeat_state = new_state
        self._latest_call("repeat", lambda: self.spotify.repeat(new_state), hold_mode=True)

    def action_volume_down(self):
        if not self._playback_allowed("can_set_volume"):
            return
        vol = max(0, self._volume_base() - self._volume_step('seek_volume_down'))
        self._now_volume = vol
        self._volume_call(vol)

    def action_volume_up(self):
        if not self._playback_allowed("can_set_volume"):
            return
        vol = min(100, self._volume_base() + self._volume_step('seek_volume_up'))
        self._now_volume = vol
        self._volume_call(vol)

    def action_toggle_mute(self):
        if not self._playback_allowed("can_set_volume"):
            return
        vol = self._volume_base()
        if vol == 0:
            # Back to the volume before muting (50 if unknown, e.g. muted elsewhere).
            target = int(getattr(self, "_volume_before_mute", 0) or 0) or 50
            self._now_volume = target
            self._notify(_t("[b]Volume restored to {}%[/b]", target))
            self._volume_call(target)
        else:
            self._volume_before_mute = vol
            self._now_volume = 0
            self._notify(_t("[b]Muted[/b]"))
            self._volume_call(0)

    # ------------------------------------------------------------------ #
    # Equalizer and speed (mpv providers; spt_tui/players/mpv.py)
    # ------------------------------------------------------------------ #
    def _set_audio_setting(self, key: str, value, unsupported_msg: str = "") -> bool:
        """Save one audio setting and apply it to the running player. False (with
        a notice: ``unsupported_msg`` or the generic one) when the active
        provider does not play through mpv."""
        apply = getattr(getattr(self, "spotify", None), "apply_audio_settings", None)
        if not isinstance(config.LOCAL_CFG, dict):
            config.LOCAL_CFG = {}
        config.LOCAL_CFG[key] = value
        config.save_local_config(config.LOCAL_CFG)
        if not callable(apply):
            self._notify(unsupported_msg or _t("[b]Saved.[/b] The equalizer and the speed apply to YouTube Music, "
                         "Subsonic, Jellyfin and local files (Spotify plays on its own device)."), warn=True, seconds=7)
            return False
        self._run_playback_call(apply)
        return True

    def action_eq_next(self) -> None:
        from ..players.mpv import EQ_PRESETS, audio_settings
        names = list(EQ_PRESETS)
        if config.LOCAL_CFG.get("eq_bands") if isinstance(config.LOCAL_CFG, dict) else None:
            names.append("custom")
        cur = audio_settings()["eq"]
        nxt = names[(names.index(cur) + 1) % len(names)] if cur in names else names[0]
        # On Spotify: say which preset was saved for the mpv providers (2026-11-26).
        other = _t("[b]Equalizer:[/b] {}. It applies to YouTube Music, Subsonic, Jellyfin and local files; "
                   "Spotify plays on its own device.", nxt)
        if self._set_audio_setting("eq_preset", nxt, other):
            self._notify(f"[b]Equalizer:[/b] {nxt}")

    def _speed_step(self, delta: float) -> None:
        from ..players.mpv import audio_settings, clamp_speed
        new = clamp_speed(audio_settings()["speed"] + delta)
        if self._set_audio_setting("speed", new):
            self._notify(f"[b]Speed:[/b] {new:g}×")

    def action_speed_down(self) -> None:
        self._speed_step(-0.05)

    def action_speed_up(self) -> None:
        self._speed_step(0.05)

    def action_speed_reset(self) -> None:
        if self._set_audio_setting("speed", 1.0):
            self._notify(_t("[b]Speed:[/b] 1×"))
