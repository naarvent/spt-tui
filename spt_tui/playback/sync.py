"""State and rules of the playback poll (the app's threads and painting stay in app/playback.py):
when to ask the provider, which answers are stale, how long to back off while it cannot be
reached, and what is remembered of its last real answer."""

from __future__ import annotations

from ..config import logger


class PlaybackSync:
    """Every time is a ``time.monotonic()`` value given by the caller."""

    def __init__(self) -> None:
        # the last poll sent
        self.last_mono = 0.0
        self.last_prov = None
        self.idle_since = None            # nothing playing since then
        self.seq = 0                      # newer than a worker's own = its answer is stale
        self.lock = None                  # one poll in flight; made by the app on the first one
        # back-off
        self.skip_until = 0.0
        self.offline = False
        # when the user last moved the playback (play / pause / seek / skip)
        self.local_edit_mono = 0.0
        # the provider's answers
        self.last_seen = None             # (id(provider), item, position ms, duration ms)
        self.uncertain = False            # the last answer was empty: it may mean nothing
        self.empty_since = None
        self.sample_wall_ms = None        # when the position of the current answer was true

    # ------------------------------ when to ask ------------------------------
    def due(self, prov, *, now, playing, dur_ms, position, interval, long_idle_after, long_idle) -> bool:
        """``position()`` is the estimated position in ms, ``interval(playing)`` the seconds
        between polls. A local provider (no rate limit) is always due."""
        left = getattr(prov, "rate_limit_left", None)
        if not callable(left):
            return True                       # not a remote provider
        try:
            if float(left()) > 0:
                return False                  # rate-limited: leave Spotify alone
        except Exception:
            logger.debug("_sync_due: rate_limit_left failed", exc_info=True)
        last = float(self.last_mono or 0.0)
        if not last or self.last_prov is not prov:
            return True
        try:
            changed = getattr(prov, "state_changed_at", None)
            if callable(changed) and float(changed()) > last and now - float(changed()) >= 0.3:
                self.idle_since = None
                return True                   # we just played / skipped / seeked: look again
        except Exception:
            logger.debug("_sync_due: state_changed_at failed", exc_info=True)
        if playing:
            try:
                if dur_ms and position() >= dur_ms - 800 and now - last >= 1.0:
                    return True               # the song is ending: find the next one
                waiting = getattr(prov, "feed_waiting", None)
                if (dur_ms and now - last >= 5.0 and callable(waiting) and waiting()
                        and position() >= dur_ms - 20000):
                    return True               # its next song has to be queued before it ends
            except Exception:
                logger.debug("_sync_due: position failed", exc_info=True)
        every = interval(playing)
        if playing:
            self.idle_since = None
        elif self.idle_since is None:
            self.idle_since = now
        elif now - self.idle_since >= long_idle_after:
            every = max(every, long_idle)     # left open and forgotten
        return now - last >= every

    def waiting(self, now) -> bool:
        return now < float(self.skip_until or 0.0)

    def sent(self, prov, now) -> int:
        """A poll goes out; returns its sequence number."""
        self.last_mono = now
        self.last_prov = prov
        self.seq += 1
        return self.seq

    # ------------------------------ stale answers ----------------------------
    def superseded(self, seq: int) -> bool:
        return seq != self.seq

    def invalidate(self) -> None:
        """Whatever is in flight must be dropped."""
        self.seq += 1

    def edited_since(self, started) -> bool:
        return float(self.local_edit_mono or 0.0) >= started

    # ------------------------------ back-off ---------------------------------
    def back_off(self, fails: int, now, max_delay: float):
        """``fails``: consecutive failed requests. Returns "offline" or "online" when
        that has just changed (to be said once), else None."""
        was_down = bool(self.offline)
        if fails <= 0:
            self.skip_until = 0.0
            if was_down:
                self.offline = False
                return "online"
            return None
        self.skip_until = now + min(max_delay, 1.5 * (2 ** min(fails, 6)))
        if not was_down:
            self.offline = True
            return "offline"
        return None

    # ------------------------------ the last real answer ----------------------
    def answered(self, prov, item, pos_ms: int, dur_ms: int) -> None:
        self.last_seen = (id(prov), item, pos_ms, dur_ms)
        self.uncertain = False
        self.empty_since = None

    def from_history(self, prov, item, dur_ms: int) -> None:
        """Asked once: later empty polls reuse it (no history call every 1.5 s)."""
        self.last_seen = (id(prov), item, 0, dur_ms)

    def empty_answer(self, prov, *, now, was_playing, position, grace):
        """(item, position, duration, playing) to show after an empty answer, or None
        when this provider has not answered before."""
        seen = self.last_seen
        if not seen or seen[0] != id(prov):
            return None
        _, item, seen_pos, dur = seen
        # This answer says nothing for sure (a failed / rate-limited poll looks
        # the same): flagged so auto-radio and the like do not act on it.
        self.uncertain = True
        if self.empty_since is None:
            self.empty_since = now
        pos = position()
        if dur:
            pos = min(pos, dur)
        if was_playing and now - self.empty_since < grace:
            # Music was playing: keep it playing where it should be by now (showing
            # "paused" a few seconds back also slowed the polling to the idle rate).
            return item, pos, dur, True
        return item, pos if was_playing else seen_pos, dur, False

    def forget_provider(self) -> None:
        """The provider was switched: nothing learnt from the old one applies."""
        self.last_seen = None
        self.skip_until = 0.0
        self.offline = False
        self.empty_since = None
        self.uncertain = False
