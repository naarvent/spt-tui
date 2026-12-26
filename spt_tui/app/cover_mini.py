"""Small cover art to the left of Now Playing (Settings > Appearance, ``mini_cover``)."""
from __future__ import annotations

import threading
import time

from textual.containers import Container
from textual.widgets import Static

from ..config import logger

COVER_RETRY_S = 15.0   # a cover that failed to download (network) is tried again after this (C19b)
MINI_COVER_ROWS = 3    # the inner height of #now_wrap (5 rows with its border): the cover fits as is


class CoverMiniMixin:
    def _apply_mini_cover(self, on: bool) -> None:
        wrap = self.query_one("#now_wrap")
        if on:
            from ..system import terminal_caps
            on = terminal_caps.images_ok()      # a text-only terminal never gets the small cover
        if not on:
            self._mini_gen = getattr(self, "_mini_gen", 0) + 1
            t = getattr(self, "_mini_timer", None)
            self._mini_timer = None
            if t is not None:
                try:
                    t.stop()
                except Exception:
                    logger.debug("_apply_mini_cover: ignored exception", exc_info=True)
            from ..ui import cover_art
            for w in self.query("#np_mini_cover"):
                cover_art.release_images(w)
                w.remove()
            self._mini_key = None
            return
        if len(self.query("#np_mini_cover")):
            return
        wrap.mount(Container(id="np_mini_cover"), before=0)
        self._mini_key = None
        self._mini_gen = getattr(self, "_mini_gen", 0) + 1
        self._mini_timer = self.set_interval(1.0, self._mini_tick)
        self._mini_tick()

    def _mini_show(self, widget) -> None:
        from ..ui import cover_art
        # Explicit box width: cover (3 rows, square from the real cell size) + padding + the line.
        # "auto" is circular here (the image takes its width from this box) and collapsed to 0.
        cover_cols = max(4, round(MINI_COVER_ROWS * (cover_art.cell_aspect() if cover_art.graphics() else 2.0)))
        for box in self.query("#np_mini_cover"):
            try:
                box.styles.width = cover_cols + 2
                cover_art.release_images(box)
                box.remove_children()
                if widget is not None:
                    box.mount(widget)
            except Exception:
                logger.exception("could not update the small cover")

    def _mini_tick(self) -> None:
        """Every second: when the track changes, load its cover (disk cache, then provider / URL)."""
        track = getattr(self, "_bar_last_track", None)
        key = str((track or {}).get("uri") or (track or {}).get("id") or "") if isinstance(track, dict) else ""
        retry = getattr(self, "_mini_retry", None)
        if retry and retry[0] == key and time.monotonic() >= retry[1]:
            self._mini_retry = None           # a failed download is tried again (C19b)
            self._mini_key = None
        if key == getattr(self, "_mini_key", None):
            return
        self._mini_key = key
        self._mini_gen += 1
        if not key:
            self._mini_show(None)
            return
        threading.Thread(target=self._mini_worker, args=(track, self._mini_gen), daemon=True).start()

    def _mini_worker(self, track: dict, gen: int) -> None:
        from ..ui import cover_art
        try:
            data = cover_art.load(self.spotify, track)
        except Exception as exc:
            if not isinstance(exc, cover_art.CoverUnavailable):
                logger.warning("small cover failed: %s", type(exc).__name__)
                self._mini_retry = (str(track.get("uri") or track.get("id") or ""),
                                    time.monotonic() + COVER_RETRY_S)
            data = None

        def done():
            if gen != getattr(self, "_mini_gen", None):
                return
            if data is None:
                self._mini_show(None)
                return
            try:
                if cover_art.graphics():
                    w = cover_art.make_widget(data)
                    w.styles.height = MINI_COVER_ROWS
                    w.styles.width = "auto"            # square in pixels, from the real cell size
                    self._mini_show(w)
                else:
                    self._mini_show(Static(cover_art.render(data, MINI_COVER_ROWS * 2, MINI_COVER_ROWS)))
            except cover_art.CoverUnavailable:
                self._mini_show(None)
        try:
            self.call_from_thread(done)
        except Exception:
            logger.debug("done: ignored exception", exc_info=True)
