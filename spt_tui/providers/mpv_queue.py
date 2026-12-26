"""Queue of mpv-backed providers: add-to-queue as play-next, pruning consumed entries, and the queue view (rows, play position, move, remove)."""

from __future__ import annotations

from typing import List, Optional
from ..config import logger
from ..players.mpv import MpvError
from .base import ProviderError
from ..i18n import t as _t


class MpvQueueMixin:
    """Queue methods of MpvBackedProvider (part of MpvBackedProvider)."""

    # ------------------------------------------------------------------ #
    # "Add to queue" = play next, after the ones already queued (like Spotify), not at the very end.
    # A queued entry is consumed like in Spotify: once mpv has moved past it, it is REMOVED from
    # mpv's playlist, so shuffle / repeat=context never bring it back as part of the context.
    # ------------------------------------------------------------------ #
    def _entries(self) -> List[dict]:
        """mpv's playlist entries, or [] when mpv is not running / the player cannot list them."""
        fn = getattr(self._player, "playlist_entries", None)
        try:
            return list(fn()) if callable(fn) and self._player.is_running() else []
        except Exception:
            logger.exception("%s: reading mpv playlist entries failed", self.name)
            return []

    @staticmethod
    def _current_index(entries: List[dict]) -> Optional[int]:
        """Index of the entry mpv is on (its ``current`` flag): the real position, even when the
        same song is in the playlist more than once."""
        return next((i for i, e in enumerate(entries) if e.get("current")), None)

    def _enqueue_next(self, url: str) -> None:
        with self._queue_lock:
            self._prune_queue()
            entries = self._entries()
            cur = self._current_index(entries)
            insert_at = getattr(self._player, "insert_at", None)
            if cur is None or insert_at is None:
                self._player.append(url)          # nothing playing: this starts it
                return
            with self._meta_lock:
                ahead = [i for i, e in enumerate(entries)
                         if e.get("id") in self._queued_ids and i > cur]
            new_id = insert_at(url, (max(ahead) if ahead else cur) + 1)
            if new_id is not None:
                with self._meta_lock:
                    self._queued_ids.append(new_id)

    def _prune_queue(self) -> None:
        """Bring the user's queue up to date with mpv: a queued entry that is now current moves to
        "playing"; one mpv has moved past (or a "playing" one that is no longer current) is removed
        from mpv's playlist; ids that are gone are forgotten. Call it BEFORE reordering mpv's
        playlist. Does nothing while no entry is current (idle / between two entries). Never raises."""
        try:
            with self._queue_lock:
                with self._meta_lock:
                    if not self._queued_ids and not self._playing_queued:
                        return
                entries = self._entries()
                cur = self._current_index(entries)
                if cur is None:
                    return
                cur_id = entries[cur].get("id")
                pos = {e.get("id"): i for i, e in enumerate(entries)}
                with self._meta_lock:
                    pending, playing, played = [], [], []
                    for q in self._queued_ids:
                        i = pos.get(q)
                        if i is None:
                            continue
                        if q == cur_id:
                            playing.append(q)
                        elif i > cur:
                            pending.append(q)
                        else:
                            played.append(q)
                    for q in self._playing_queued:
                        if q == cur_id:
                            if q not in playing:
                                playing.append(q)
                        elif q in pos:
                            played.append(q)
                    self._queued_ids, self._playing_queued = pending, playing
                if played:
                    remove = getattr(self._player, "remove_ids", None)
                    if callable(remove) and remove(played):
                        self._queue_version += 1      # indexes moved: recompute the prefetch window
        except Exception:
            logger.exception("%s: updating the queue failed", self.name)

    def _pin_queue(self, current_first: bool = False) -> None:
        """Put the user's queued entries right after the current one, in the order they were added
        (shuffle / unshuffle scatter them). With ``current_first`` the current entry also moves to
        the top, so every other entry is still ahead of it. Never raises."""
        try:
            entries = self._entries()
            with self._meta_lock:
                queued = list(self._queued_ids)
            cur = self._current_index(entries)
            if cur is None or not (queued or (current_first and cur > 0)):
                return
            ids = [e.get("id") for e in entries]
            cur_id = ids[cur]
            q = [x for x in queued if x in ids and x != cur_id]
            if current_first:
                rest_before = [cur_id]
                rest_after = [x for x in ids if x != cur_id and x not in q]
            else:
                rest_before = [x for x in ids[:cur + 1] if x not in q]
                rest_after = [x for x in ids[cur + 1:] if x not in q]
            want = rest_before + q + rest_after
            if want != ids:
                self._player.reorder(want)
        except Exception:
            logger.exception("%s: re-pinning the queue failed", self.name)

    def add_to_queue(self, uri: str) -> None:
        self._check_playback()
        t = self._lookup(uri)
        if not t:
            raise ProviderError(_t("Could not resolve that item."))
        self._only_offline([t], 0)
        p = self._pending_idle()
        if p:
            # Queue it right after the track waiting to be resumed, after the ones
            # already queued there (S-7: each new one went first).
            n = int(p.get("queued") or 0)
            at = min(p["index"] + 1 + n, len(p["tracks"]))
            p["tracks"].insert(at, dict(t))
            p["queued"] = n + 1
            return
        try:
            url = self._playable(t)
            self._enqueue_next(url)
        except MpvError as exc:
            raise ProviderError(f"mpv: {exc}") from exc
        if self._resolver is not None:
            with self._meta_lock:
                self._order.append(self._direct_to_watch.get(url, url))
            self._queue_changed()

    def play_queue_position(self, position: int) -> None:
        """Jump to the ``position``-th track (0-based) of what ``queue()`` lists, i.e. the one the
        user picked in the Queue view. Entries skipped on the way are dropped from the user's
        queue by ``_prune_queue`` like any played one."""
        self._check_playback()
        p = self._pending_idle()
        if p:
            i = p["index"] + 1 + int(position)
            if not (p["index"] < i < len(p["tracks"])):
                raise ProviderError(_t("That queue entry is no longer there."))
            self._play_pending(i, 0)
            return
        self._drain_player_errors()
        self._prune_queue()
        entries, known, _nq = self._queue_rows()
        if known is None:
            raise ProviderError(_t("Nothing is playing."))
        if not (0 <= position < len(known)):
            raise ProviderError(_t("That queue entry is no longer there."))
        self._safe(self._player.play_index, known[position])
        self._queue_changed()

    can_edit_queue = True

    def _queue_rows(self):
        """(mpv entries, the mpv indexes of the rows ``queue()`` lists, in THAT order, how many of
        them are the user's queued entries). Same order as ``queue()``: the user's queued tracks
        first, then the context (none with repeat=track); known tracks only. The view's row n and
        every action by position (play, move, remove) must mean the same entry (S-1)."""
        entries = self._entries()
        cur = self._current_index(entries)
        if cur is None:
            return entries, None, 0
        order = list(range(cur + 1, len(entries)))
        if self._repeat == "context":
            order += list(range(0, cur))
        with self._meta_lock:
            queued = set(self._queued_ids)
            known = [i for i in order if self._url_to_track.get(entries[i].get("filename"))]
        mine = [i for i in known if entries[i].get("id") in queued]
        rest = [i for i in known if entries[i].get("id") not in queued] if self._repeat != "track" else []
        return entries, mine + rest, len(mine)

    def queue_move(self, position: int, delta: int) -> int:
        self._check_playback()
        position, delta = int(position), int(delta)
        p = self._pending_idle()
        if p:
            base = p["index"] + 1
            i, j = base + position, base + position + delta
            if not (base <= i < len(p["tracks"]) and base <= j < len(p["tracks"])):
                return position
            p["tracks"][i], p["tracks"][j] = p["tracks"][j], p["tracks"][i]
            return position + delta
        with self._queue_lock:
            self._prune_queue()
            entries, rows, nq = self._queue_rows()
            if rows is None:
                raise ProviderError(_t("Nothing is playing."))
            target = position + delta
            if not (0 <= position < len(rows) and 0 <= target < len(rows)):
                return position
            if (position < nq) != (target < nq):
                # A queued track and one of the context: the view always lists the
                # queued ones first, so the swap could not be shown (S-1).
                return position
            ids = [e.get("id") for e in entries]
            a, b = rows[position], rows[target]
            ids[a], ids[b] = ids[b], ids[a]
            if not self._player.reorder(ids):
                raise ProviderError(_t("The queue changed meanwhile: try again."))
            # The user's own queued entries keep the order they now have in mpv.
            with self._meta_lock:
                order = {eid: k for k, eid in enumerate(ids)}
                self._queued_ids.sort(key=lambda q: order.get(q, 1 << 30))
        self._queue_changed()
        return target

    def queue_remove(self, position: int) -> None:
        self._check_playback()
        position = int(position)
        p = self._pending_idle()
        if p:
            i = p["index"] + 1 + position
            if p["index"] < i < len(p["tracks"]):
                del p["tracks"][i]
                if position < int(p.get("queued") or 0):
                    p["queued"] = int(p["queued"]) - 1
            return
        with self._queue_lock:
            self._prune_queue()
            entries, rows, _nq = self._queue_rows()
            if rows is None or not (0 <= position < len(rows)):
                raise ProviderError(_t("That queue entry is no longer there."))
            eid = entries[rows[position]].get("id")
            if not self._player.remove_ids([eid]):
                raise ProviderError(_t("That queue entry is no longer there."))
            with self._meta_lock:
                self._queued_ids = [q for q in self._queued_ids if q != eid]
        self._queue_changed()

    def queue(self) -> dict:
        """Spotify-shaped ``{"currently_playing": track, "queue": [track, ...]}`` in the order mpv
        will really play (shuffle and repeat=context included). The user's own queued tracks come
        first and carry ``"_queued": True`` (all of them); the rest of the context follows, at most
        QUEUE_CONTEXT_LIMIT. Nothing already played and never the current entry; with
        repeat=track only the user's queue is listed (the context does not advance)."""
        try:
            self._drain_player_errors()   # a failed direct URL is restored before the queue is read
        except Exception:
            logger.exception("%s: draining mpv errors failed", self.name)
        self._prune_queue()
        entries = self._entries()
        cur = self._current_index(entries)
        if cur is None:
            p = self._pending_idle()
            if p:
                nq = int(p.get("queued") or 0)
                rest = p["tracks"][p["index"] + 1:]
                if self._repeat == "track":
                    rest = rest[:nq]              # what the user queued still plays
                return {"currently_playing": dict(p["tracks"][p["index"]]),
                        "queue": [{**t, "_queued": True} if i < nq else dict(t)
                                  for i, t in enumerate(rest[:self._queue_context_limit()])]}
            return {"currently_playing": self._current_track() if entries else None, "queue": []}
        n = len(entries)
        order = list(range(cur + 1, n))
        if self._repeat == "context":
            order += list(range(0, cur))
        with self._meta_lock:
            queued = set(self._queued_ids)
            current = self._url_to_track.get(entries[cur].get("filename"))
            look = [(self._url_to_track.get(entries[i].get("filename")), entries[i].get("id") in queued)
                    for i in order]
        mine, rest = [], []
        limit = self._queue_context_limit()
        for t, is_q in look:
            if not t:
                continue
            if is_q:
                item = dict(t)
                item["_queued"] = True
                mine.append(item)
            elif self._repeat != "track" and len(rest) < limit:
                rest.append(dict(t))
        return {"currently_playing": current, "queue": mine + rest}
