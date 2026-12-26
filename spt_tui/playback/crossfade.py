"""Crossfade for the providers that play through mpv (YouTube Music, Subsonic,
local files). Spotify's own crossfade lives in the Spotify app.

mpv cannot overlap two entries of one playlist, so the overlap is made with a
second, short-lived mpv ("tail"): ``seconds`` before the song ends, the tail
opens the SAME song at the same position and fades it out, while the main
player moves on to the next entry and fades it in. The queue, the position, the
scrobbling and the Now Playing bar keep following the main player only, so
nothing else has to know about the crossfade.

If the tail cannot start in time (a slow stream), the crossfade is skipped and
the song ends normally. Short songs, repeat-one, a paused player or nothing
after the current entry skip it too.
"""

from __future__ import annotations

import threading
import time
from typing import Callable, Optional

from ..config import logger

MIN_S, MAX_S = 0, 12
POLL_S = 0.2
STEPS_PER_S = 12            # volume steps of the ramp


def clamp_seconds(v) -> int:
    try:
        v = int(round(float(v)))
    except (TypeError, ValueError):
        return 0
    return max(MIN_S, min(MAX_S, v))


class Crossfader:
    def __init__(self, main, *, seconds: Callable[[], int], has_next: Callable[[], bool],
                 make_tail: Callable[[], object], sleep=time.sleep, mono=time.monotonic):
        self.main = main
        self._seconds = seconds
        self._has_next = has_next
        self._make_tail = make_tail
        self._sleep = sleep
        self._mono = mono
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._faded_for = None          # (path, duration) already crossfaded
        self._start_lock = threading.Lock()     # two callers must not start two loops (L2-7)
        self.fading = False
        self.done = 0

    # -- lifecycle --------------------------------------------------------- #
    def ensure_running(self) -> None:
        with self._start_lock:
            if self._thread is None or not self._thread.is_alive():
                self._stop.clear()
                self._thread = threading.Thread(target=self._loop, name="spt-crossfade", daemon=True)
                self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                wait = self.tick()
            except Exception:
                logger.exception("crossfade: tick failed")
                wait = 2.0
            self._stop.wait(wait)

    # -- one look at the player (public for tests) ------------------------------ #
    def tick(self) -> float:
        """Start a crossfade if it is time. Returns how long to wait before the next look."""
        secs = clamp_seconds(self._seconds())
        if secs <= 0:
            return 2.0
        main = self.main
        if not main.is_running():
            return 1.0
        st = main.state()
        if not st.get("running") or st.get("idle") or st.get("paused"):
            return 0.5
        pos, dur = float(st.get("position") or 0), float(st.get("duration") or 0)
        if dur <= 2 * secs + 1:
            return 1.0                  # too short to overlap
        left = dur - pos
        if left > secs + 1.5:
            # Out of the fade window: the same song next (a duplicate, repeat of
            # one track) may crossfade again when it ends (L2-7).
            self._faded_for = None
            return min(1.0, max(POLL_S, (left - secs - 1.0) / 2))
        if left < 0.5:
            return POLL_S
        path = main.get("path")
        key = (path, round(dur))
        if not path or key == self._faded_for or self.fading:
            return POLL_S
        if not self._has_next():
            return 0.5
        self._faded_for = key
        self._fade(path, pos, min(float(secs), left))
        return POLL_S

    def _fade(self, path: str, pos: float, secs: float) -> None:
        main = self.main
        target = int(getattr(main, "_volume", 70) or 0)
        tail = None
        self.fading = True
        t0 = self._mono()
        try:
            tail = self._make_tail()
            tail.set_volume(target)
            tail.load([path], paused=True)
            # Open the same song where the main player is now (+ the time it took).
            ok = False
            while self._mono() - t0 < min(2.5, secs / 2):
                s = tail.state()
                if s.get("running") and not s.get("idle") and float(s.get("duration") or 0) > 0:
                    ok = True
                    break
                self._sleep(0.05)
            if not ok:
                logger.info("crossfade: the tail did not open in time; normal transition")
                return
            # The user may have skipped, paused or the song ended while the tail
            # opened: next() would then skip one song too many (L2-1).
            now = main.state()
            if main.get("path") != path or now.get("paused") or now.get("idle"):
                logger.info("crossfade: the song changed or paused meanwhile; no crossfade")
                return
            elapsed = self._mono() - t0
            tail.seek(pos + elapsed)
            tail.set("pause", False)
            left = max(0.5, secs - elapsed)
            main.ramping = True
            main.set("volume", 0)
            main.next()
            steps = max(2, int(left * STEPS_PER_S))
            check_every = max(1, STEPS_PER_S // 4)
            for i in range(1, steps + 1):
                if self._stop.is_set():
                    break
                if i % check_every == 0:
                    try:
                        if main.state().get("paused"):
                            # Paused during the fade: the old song must not go on
                            # playing in the tail (L2-7).
                            break
                    except Exception:
                        logger.debug("crossfade: state read failed", exc_info=True)
                f = i / steps
                target = int(getattr(main, "_volume", target) or 0)     # the user may change it meanwhile
                try:
                    main.set("volume", round(target * f))
                    tail.set("volume", round(target * (1 - f)))
                except Exception:
                    logger.debug("crossfade: volume step failed", exc_info=True)
                self._sleep(left / steps)
            self.done += 1
        except Exception:
            logger.exception("crossfade failed")
        finally:
            try:
                main.set("volume", int(getattr(main, "_volume", target) or 0))
            except Exception:
                pass
            main.ramping = False
            if tail is not None:
                try:
                    tail.close()
                except Exception:
                    pass
            self.fading = False
