"""«Terminal too small» notice (2026-11-25, accessibility pass).

Below ``MIN_COLS`` x ``MIN_ROWS`` the layout cannot work: the 38-column sidebar
leaves no room for the content, frames are cut and the now bar eats the rest.
Instead of a broken screen, a full-screen notice says how big the terminal is
and how big it must be. It sits on top of whatever was open (main view, a card,
Multi-Add…) and goes away by itself when the terminal grows again, giving the
focus back to where it was. Ctrl+Q still quits.

``TooSmallMixin._check_too_small(size)`` is called from ``CoreMixin.on_resize``
(and once on mount) with the new terminal size.
"""
from __future__ import annotations

import logging

from textual.app import ComposeResult
from textual.containers import Vertical
from textual.screen import ModalScreen
from textual.widgets import Static

from ..i18n import t as _t

logger = logging.getLogger(__name__)

MIN_COLS = 70
MIN_ROWS = 20
NARROW_COLS = 100      # below this the sidebar is 30 columns instead of 38 (#grid.-narrow)


def is_too_small(cols: int, rows: int) -> bool:
    return cols < MIN_COLS or rows < MIN_ROWS


def too_small_text(cols: int, rows: int) -> str:
    """Plain text (no markup, no colour needed to understand it)."""
    return "\n".join([
        _t("Terminal too small"),
        "",
        _t("Now: {cols} x {rows}").format(cols=cols, rows=rows),
        _t("Needed: at least {cols} x {rows}").format(cols=MIN_COLS, rows=MIN_ROWS),
        "",
        _t("Make the window bigger or the font smaller."),
        _t("Ctrl+Q quits."),
    ])


class TooSmallScreen(ModalScreen):
    DEFAULT_CSS = """
    TooSmallScreen { align: center middle; background: $background; }
    TooSmallScreen > #too_small_box { width: auto; max-width: 100%; height: auto; max-height: 100%;
        padding: 0 1; border: round $warning; }
    TooSmallScreen #too_small_text { width: auto; text-align: center; }
    """

    def __init__(self, cols: int, rows: int) -> None:
        super().__init__()
        self._cols, self._rows = cols, rows

    def compose(self) -> ComposeResult:
        with Vertical(id="too_small_box"):
            yield Static(too_small_text(self._cols, self._rows), id="too_small_text", markup=False)

    def on_screen_resume(self) -> None:
        # Another screen (a card) was opened over the notice and has just closed: if the
        # terminal grew meanwhile, the notice is stale.
        try:
            size = self.app.size
            if not is_too_small(size.width, size.height):
                self.call_later(self.app.pop_screen)
        except Exception:
            logger.debug("too-small resume check failed", exc_info=True)

    def update_size(self, cols: int, rows: int) -> None:
        self._cols, self._rows = cols, rows
        try:
            self.query_one("#too_small_text", Static).update(too_small_text(cols, rows))
        except Exception:
            logger.debug("too-small text update failed", exc_info=True)


class TooSmallMixin:
    def _check_too_small(self, size) -> None:
        try:
            cols, rows = int(size.width), int(size.height)
        except Exception:
            return
        # NO_COLOR (Textual pops it into App.no_color): CSS shows the focus by shape instead.
        self.set_class(bool(getattr(self, "no_color", False)), "-no-color")
        try:
            # The main screen (the bottom of the stack), even with a card on top.
            grid = self.screen_stack[0].query_one("#grid") if self.screen_stack else None
            if grid is not None:
                grid.set_class(cols < NARROW_COLS, "-narrow")
        except Exception:
            logger.debug("narrow sidebar toggle failed", exc_info=True)
        screen = self.screen if self.screen_stack else None
        showing = isinstance(screen, TooSmallScreen)
        if is_too_small(cols, rows):
            if showing:
                screen.update_size(cols, rows)
            elif not any(isinstance(s, TooSmallScreen) for s in self.screen_stack):
                self.push_screen(TooSmallScreen(cols, rows))
        elif showing:
            self.pop_screen()
