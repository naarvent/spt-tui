"""Responsive welcome screen: picks the banner variant that fits the right panel and paints it."""

from __future__ import annotations

from ..config import logger


class WelcomeMixin:
    """Welcome banner sizing and painting (part of CoreMixin)."""

    # ------------------------------------------------------------------ #
    # Responsive welcome screen
    # ------------------------------------------------------------------ #
    def _welcome_dims(self, tw: int, th: int):
        """Approximate the right panel's content area from a terminal size.

        Layout chrome: the 38-col left column + ~6 cols of grid gutter/borders,
        and ~15 rows for the search bar + now-playing bar. When the left column
        is collapsed only the borders are subtracted."""
        collapsed = False
        try:
            collapsed = self.query_one("#grid").has_class("left-collapsed")
        except Exception:
            collapsed = False
        return max(0, int(tw or 0) - (6 if collapsed else 44)), max(0, int(th or 0) - 15)

    def _welcome_panel_size(self):
        """The right panel's real content area (what the art has to fit). Falls back to an estimate
        from the terminal size before the panel has been laid out."""
        try:
            cs = self.right_panel.content_size
            if int(cs.width or 0) > 0 and int(cs.height or 0) > 0:
                return int(cs.width), int(cs.height)
        except Exception:
            logger.debug("_welcome_panel_size: ignored exception", exc_info=True)
        try:
            return self._welcome_dims(int(self.size.width or 0), int(self.size.height or 0))
        except Exception:
            return 80, 24

    _WELCOME_LEVELS = ("large", "medium", "compact", "small", "minimal")

    def _welcome_variant_for(self, w: int, h: int) -> str:
        """The richest welcome whose art fits a w x h content area (sizes come from the art itself):
          large   Spotify + TUI + author, with the headphones portrait on the right
          medium  Spotify + TUI + author, stacked
          compact Spotify + author
          small   3-line text header + author
          minimal title + author only
        """
        from ..constants import welcome_size
        w, h = int(w or 0), int(h or 0)
        for v in self._WELCOME_LEVELS[:-1]:
            sw, sh = welcome_size(v)
            if w >= sw and h >= sh:
                return v
        return "minimal"

    def _render_welcome(self, width: int, height: int) -> str:
        from ..constants import build_welcome
        return build_welcome(self._welcome_variant_for(width, height))

    def _paint_welcome(self, only_if_changed: bool = False):
        """Render the size-appropriate welcome into the (already-clear) panel. With
        ``only_if_changed`` a resize that keeps the same level does not repaint (no flicker)."""
        w, h = self._welcome_panel_size()
        variant = self._welcome_variant_for(w, h)
        if only_if_changed and variant == getattr(self, "_welcome_variant", None):
            return
        self._welcome_variant = variant
        try:
            self.right_panel.update(self._render_welcome(w, h))
        except Exception:
            logger.exception("could not paint welcome")
        self._welcome_on = True
