"""Plays a list of songs on a device that refuses ``uris``.

Since November 2026 Spotify sends a Web API play of ``uris`` to librespot under the context uri
``spotify:webapi``; librespot 0.8.0 tries to resolve it, fails, and the call returns 403
«Restriction violated» (librespot #1870). A play of a context (album, playlist) still works, so
the song is played inside its own album and the next one of the list is added to the queue
shortly before it ends: a device's queue cannot be emptied from the Web API, so sending the whole
list there would leave it behind when the user picks something else.

Only the official Web API. Goes unused once librespot accepts the lists again."""
from __future__ import annotations

import random
import threading
import time
from typing import List, Optional

from ..config import logger
from ..i18n import t as _t
from .base import ProviderError


def refuses_uris(exc: BaseException) -> bool:
    return getattr(exc, "http_status", None) == 403 and "restriction violated" in str(exc).lower()


class SpotifyFeedMixin:
    FEED_LEFT_MS = 25000         # queue the next song when this is left of the current one
    FEED_GRACE_S = 20.0          # a poll may still show the previous song this long

    def _feed_needed(self, device_id) -> bool:
        return device_id in getattr(self, "_no_uris_devices", ())

    def _feed_mark(self, device_id) -> None:
        if not self._feed_needed(device_id):
            logger.info("play: this device refuses a list of songs (librespot 0.8.0); playing them one by one")
            self._no_uris_devices = set(getattr(self, "_no_uris_devices", ())) | {device_id}

    def _feed_context(self, uri: str) -> str:
        kind, sid = (str(uri).split(":") + ["", ""])[1:3]
        sp = self.ensure()
        if kind == "track":
            ctx = ((sp.track(sid) or {}).get("album") or {}).get("uri")
        elif kind == "episode":
            ctx = ((sp.episode(sid) or {}).get("show") or {}).get("uri")
        else:
            ctx = None
        if not ctx:
            raise ProviderError(_t("The local player cannot play this song on its own."))
        return ctx

    def _feed_play(self, device_id, uri: str, position_ms: Optional[int] = None) -> None:
        kw = {"position_ms": int(position_ms)} if position_ms else {}
        self.ensure().start_playback(device_id=device_id, context_uri=self._feed_context(uri),
                                     uris=None, offset={"uri": uri}, **kw)

    def _feed_start(self, device_id, uris: List[str], idx: int, old=None) -> None:
        """Follow ``uris`` from ``idx``, the song just sent. ``old``: the list it replaces. What it
        left in the device's queue cannot be taken out and comes next, so it is counted in this
        list; else hearing it would look like the user playing something else."""
        uris, orig, queued = list(uris), list(uris), 0
        if old and old["queued"] and old["device"] == device_id:
            queued = old["queued"]
            uris[idx + 1:idx + 1] = old["list"][old["idx"] + 1:old["idx"] + 1 + queued]
        # "queued": how many songs after idx are already in the device's queue.
        self._feed = {"device": device_id, "list": uris, "orig": orig, "idx": idx, "queued": queued,
                      "started": False, "busy": False, "t": time.monotonic()}

    def _feed_pick_next(self, feed) -> Optional[str]:
        """The next song; with shuffle on, a random one of those left is moved there. At the end,
        the list again if «repeat list» is on."""
        lst, n = feed["list"], feed["idx"] + 1
        if n >= len(lst):
            if getattr(self, "_last_repeat", "off") != "context":
                return None
            lst.extend(feed["orig"])
        if getattr(self, "_last_shuffle", False) and not feed["queued"]:
            k = random.randrange(n, len(lst))
            lst[n], lst[k] = lst[k], lst[n]
        return lst[n]

    def feed_upcoming(self) -> Optional[List[str]]:
        """What comes after the song playing, or None if no list is being followed. Spotify's own
        queue would show the rest of the album."""
        with self._PLAY_LOCK:
            feed = getattr(self, "_feed", None)
            return list(feed["list"][feed["idx"] + 1:]) if feed else None

    def _feed_user_queued(self, uri: str) -> None:
        """The user added a song to the queue: it plays before the rest of the list."""
        with self._PLAY_LOCK:
            feed = getattr(self, "_feed", None)
            if feed:
                feed["queued"] += 1
                feed["list"].insert(feed["idx"] + feed["queued"], uri)

    def feed_waiting(self) -> bool:
        """A song is still to be queued: the app must look before the current one ends."""
        feed = getattr(self, "_feed", None)
        return bool(feed and not feed["queued"] and (
            feed["idx"] + 1 < len(feed["list"]) or getattr(self, "_last_repeat", "off") == "context"))

    def _feed_tick(self, cur_uris, progress_ms: int, duration_ms: int, is_playing: bool) -> bool:
        """From the playback poll. True if it started a thread that queues the next song."""
        with self._PLAY_LOCK:
            feed = getattr(self, "_feed", None)
            if not feed or feed["busy"]:
                return False
            lst, idx = feed["list"], feed["idx"]
            # Several may have gone by between two polls (skipped quickly).
            step = next((k for k in range(1, feed["queued"] + 1) if lst[idx + k] in cur_uris), 0)
            if step and (lst[idx] not in cur_uris or progress_ms < feed.get("progress", 0) - 1500):
                feed.update(idx=idx + step, queued=feed["queued"] - step)
            elif lst[idx] not in cur_uris:
                if feed["started"] or time.monotonic() - feed["t"] > self.FEED_GRACE_S:
                    logger.info("play one by one: another song is playing; list over")
                    self._feed = None
                return False
            feed.update(started=True, progress=progress_ms)
            if (not is_playing or feed["queued"] or not duration_ms
                    or duration_ms - progress_ms > self.FEED_LEFT_MS):
                return False
            nxt = self._feed_pick_next(feed)
            if nxt is None:
                self._feed = None        # the last one: nothing left to follow
                return False
            feed["busy"] = True
        threading.Thread(target=self._feed_queue, args=(feed, nxt), name="spt-play-feed", daemon=True).start()
        return True

    def _feed_queue(self, feed, uri: str) -> None:
        try:
            with self._PLAY_LOCK:
                if getattr(self, "_feed", None) is not feed:
                    return               # the user played something else meanwhile
                self.ensure().add_to_queue(uri, device_id=feed["device"])
                feed["queued"] += 1
        except Exception:
            logger.exception("play one by one: the next song could not be queued")
        finally:
            feed["busy"] = False

    def _feed_step(self, delta: int) -> Optional[bool]:
        """Next / previous inside the list; None = not ours, use Spotify's own."""
        with self._PLAY_LOCK:
            feed = getattr(self, "_feed", None)
            if not feed or (delta > 0 and feed["queued"]):
                return None              # already in the device's queue: its own «next» plays it
            to = feed["idx"] + delta
            if delta > 0 and self._feed_pick_next(feed) is None:
                return None
            if not 0 <= to < len(feed["list"]):
                return None
            try:
                self._feed_play(feed["device"], feed["list"][to])
            except Exception as exc:
                self._device_failed(exc)
                logger.exception("play one by one: could not change song")
                return False
            # Going back with songs queued: they still come first, then the one just left.
            if delta < 0 and feed["queued"]:
                feed["list"].insert(to + 1 + feed["queued"], feed["list"].pop(to + 1))
            feed.update(idx=to, started=False, t=time.monotonic(), progress=0)
            return True
