"""Search bar feedback: the in-flight spinner/subtitle, cancelling a search, and the focus pulse."""

from __future__ import annotations

from ..ui.keymap import esc as rich_escape  # Textual-safe: escapes every "[" (A5/C5)
from ..config import logger
from ..i18n import t as _t
from textual.css.query import QueryError
from textual.app import ScreenStackError


class SearchFeedbackMixin:
    """Search spinner, cancel and focus-pulse helpers (part of NavigationMixin)."""

    # Search bar feedback ---------------------------------------------------------------
    _SPIN = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"
    _SEARCH_HINT = "⏎ search · esc leave"

    def _search_subtitle(self, text: str) -> None:
        try:
            self.query_one("#search_wrap").border_subtitle = text
        except (QueryError, ScreenStackError):
            logger.debug("_search_subtitle: ignored exception", exc_info=True)

    def _start_search_spinner(self, token: int, raw: str) -> None:
        """Enter pressed in Search: the bar's frame turns 'busy' and its hint spins until the results
        for ``token`` are up (then a green ✓ for a moment), or the search is superseded / fails."""
        self._stop_search_spinner()
        self._spin_token = token
        self._spin_i = 0
        try:
            w = self.query_one("#search_wrap")
            w.remove_class("-done"); w.add_class("-searching")
        except Exception:
            return
        self._search_subtitle(_t("{} searching…", self._SPIN[0]))
        try:
            self._spin_timer = self.set_interval(0.09, self._search_spinner_tick, pause=False)
        except Exception:
            self._spin_timer = None

    def _search_spinner_tick(self) -> None:
        token = getattr(self, "_spin_token", None)
        if getattr(self, "_closing", False):
            self._stop_search_spinner()
            return
        if getattr(self, "_search_rendered_token", None) == token and token is not None:
            return self._finish_search_spinner(ok=getattr(self, "_searching_token", None) == token)
        if getattr(self, "_last_search_worker", None) != token:      # a newer search took over
            return self._stop_search_spinner()
        if getattr(self, "_searching_token", None) != token:
            # Something cleared the view (_clear_right resets _searching_token: Esc, another
            # playlist, a menu...): nobody will ever render these results, stop spinning.
            return self._abandon_search_spinner()
        self._spin_i = (getattr(self, "_spin_i", 0) + 1) % len(self._SPIN)
        self._search_subtitle(_t("{} searching…", self._SPIN[self._spin_i]))

    def _abandon_search_spinner(self) -> None:
        """The search was cancelled / superseded by another view: stop the spinner and leave the
        bar as at rest (hint only while it has the focus). Idempotent."""
        self._stop_search_spinner()
        try:
            w = self.query_one("#search_wrap")
            w.remove_class("-done")
        except (QueryError, ScreenStackError):
            logger.debug("_abandon_search_spinner: ignored exception", exc_info=True)
        try:
            focused = self.focused
        except Exception:
            focused = None
        self._search_subtitle(_t(self._SEARCH_HINT) if focused is getattr(self, "search_input", None) else "")

    def _search_in_flight(self) -> bool:
        tok = getattr(self, "_last_search_worker", None)
        return tok is not None and getattr(self, "_search_rendered_token", None) != tok \
            and (getattr(self, "_spin_timer", None) is not None
                 or getattr(self, "_searching_token", None) == tok)

    def _cancel_search(self) -> None:
        """Esc while a search runs: its results are discarded when they arrive (the workers check
        the tokens), the bar goes back to rest and the panel says so."""
        self._last_search_worker = None
        self._searching_token = None
        self._abandon_search_spinner()
        prev_title = getattr(self, "_search_prev_title", None)
        try:
            if len(self.query("#search_grid")) > 0 or len(self.query("#search_table")) > 0:
                if prev_title is not None:
                    self.right_panel.border_title = prev_title
            else:
                # Only «Searching for: …» was on the panel (the view it replaced
                # is gone): the neutral menu view, the message on the status
                # line (2026-11-26; no «(Esc: menu)» text left behind).
                self._clear_right()
                self._paint_welcome()
        except Exception:
            logger.exception("_cancel_search: repainting the panel failed")
        self._notify(_t("[b]Search cancelled.[/b]"))

    def _stop_search_spinner(self) -> None:
        t = getattr(self, "_spin_timer", None)
        if t is not None:
            t.stop()
            self._spin_timer = None
        try:
            w = self.query_one("#search_wrap")
            w.remove_class("-searching")
        except (QueryError, ScreenStackError):
            logger.debug("_stop_search_spinner: ignored exception", exc_info=True)

    def _finish_search_spinner(self, ok: bool = True) -> None:
        self._stop_search_spinner()
        try:
            w = self.query_one("#search_wrap")
            if ok:
                w.add_class("-done")
        except Exception:
            return
        self._search_subtitle(_t("✓ results") if ok else "")

        def _clear():
            try: self.query_one("#search_wrap").remove_class("-done")
            except (QueryError, ScreenStackError): logger.debug("_clear: ignored exception", exc_info=True)
            # This timer can fire while the app is shutting down (a test that
            # ends <1.2 s after a search): App.focused then raises
            # ScreenStackError, which getattr's default does not catch.
            try:
                focused = self.focused
            except Exception:
                return
            self._search_subtitle(_t(self._SEARCH_HINT) if focused is getattr(self, "search_input", None) else "")
        try:
            self.set_timer(1.2, _clear)
        except Exception:
            _clear()

    # ------------------------------------------------------------------ #
    # Search focus feedback: a short outline pulse + text hint. Uses Textual
    # timers only (no threads); restarts cleanly and never stacks timers.
    # ------------------------------------------------------------------ #
    _SEARCH_PULSE_STEPS = 6        # 6 * 0.22s ~= 1.3s, within the 0.8–1.5s window

    def _apply_search_pulse(self, on: bool):
        try:
            w = self.query_one("#search_wrap")
            if on:
                w.add_class("-search-pulse")
            else:
                w.remove_class("-search-pulse")
        except (QueryError, ScreenStackError):
            logger.debug("_apply_search_pulse: ignored exception", exc_info=True)

    def _start_search_pulse(self):
        # Restart from scratch so repeated activations don't accumulate timers.
        self._stop_search_pulse(restore_title=False)
        self._search_pulse_count = 0
        self._apply_search_pulse(True)
        try:
            self.search_title.update(_t("Search •"))     # "Search •" — colour-independent hint
        except Exception:
            logger.debug("_start_search_pulse: ignored exception", exc_info=True)
        try:
            self._search_pulse_timer = self.set_interval(0.22, self._search_pulse_tick, pause=False)
        except Exception:
            logger.exception("could not start search pulse")
            self._search_pulse_timer = None

    def _search_pulse_tick(self):
        self._search_pulse_count = getattr(self, "_search_pulse_count", 0) + 1
        self._apply_search_pulse(self._search_pulse_count % 2 == 0)
        if self._search_pulse_count >= self._SEARCH_PULSE_STEPS:
            self._stop_search_pulse()

    def _stop_search_pulse(self, restore_title: bool = True):
        t = getattr(self, "_search_pulse_timer", None)
        if t is not None:
            try:
                self._drop_timer(t)      # may run inside its own tick
            except Exception:
                logger.debug("_stop_search_pulse: ignored exception", exc_info=True)
            self._search_pulse_timer = None
        self._apply_search_pulse(False)
        if restore_title:
            try:
                txt = (self.search_input.value or "") if getattr(self, "search_input", None) else ""
                self.search_title.update(_t("Search: {}", rich_escape(txt)) if txt else _t("Search"))
            except Exception:
                logger.debug("_stop_search_pulse: ignored exception", exc_info=True)
