"""Sleep timer (T) and the command palette's entries (Ctrl+P): every action of the key map by name."""
from __future__ import annotations

import threading
import time

from textual.app import SystemCommand
from textual.command import CommandPalette

from ..config import logger
from ..i18n import t as _t
from ..ui.keymap import KEYS
from .keys_screen import KeysScreen
from .tour import TourScreen

SLEEP_STEPS = (15, 30, 60, 90, 0)       # minutes; 0 = off
SLEEP_CHOOSE_S = 4.0                    # pressed again within this: the next step


class ExtrasMixin:
    def action_command_palette(self) -> None:
        # Its entries act on the main screen: not while a card owns the keyboard (nor over itself).
        if len(self.screen_stack) > 1:
            if isinstance(self.screen, KeysScreen):
                self.screen.take_key("ctrl+p")          # says it is reserved
            return
        self.push_screen(CommandPalette(placeholder=_t("Search for an action…"), id="--command-palette"))

    def get_system_commands(self, screen):
        # Not Textual's own list: its themes lack this app's colours ($spt-…), so choosing one
        # closed the app, and its key panel does not know the user's keys.
        yield SystemCommand(_t("Quit"), _t("Close spt-tui"), self.action_quit)
        yield SystemCommand(_t("Screenshot"), _t("Save a picture (SVG) of the screen"),
                            lambda: self.set_timer(0.1, self.deliver_screenshot))
        yield SystemCommand(_t("Quick tour"), _t("Learn the keys on a practice player"), self.action_quick_tour)
        for kd in KEYS:
            if kd.fixed:
                continue
            yield SystemCommand(_t(kd.label), _t(kd.help),
                                lambda action=kd.action: self.run_worker(self.run_action(action)))

    def _leave_mini_mode(self) -> bool:
        """Opening a view or Esc: what was asked for must be seen."""
        if not getattr(self, "_mini", False):
            return False
        self.action_mini_mode()
        return True

    def action_mini_mode(self) -> None:
        self._mini = not getattr(self, "_mini", False)
        if self._mini:
            self._mini_focus = self.focused
        for selector in ("#top_bar", "#left_col", "#right"):
            for widget in self.screen_stack[0].query(selector):
                if self._mini:
                    widget.display = False
                else:       # not "True": that beat the rule that hides the sidebar (Ctrl+B)
                    widget.styles.inline.clear_rule("display")
                    widget.refresh(layout=True)
        if not self._mini:
            back, self._mini_focus = getattr(self, "_mini_focus", None), None
            if back is not None and back.is_attached and self.screen_stack[0].focused is None:
                self.call_after_refresh(lambda: back.focus() if back.is_attached
                                        and self.screen_stack[0].focused is None else None)

    def action_quick_tour(self) -> None:
        self.push_screen(TourScreen())

    def action_sleep_timer(self) -> None:
        now = time.monotonic()
        step = getattr(self, "_sleep_step", -1)
        running = getattr(self, "_sleep_timer", None) is not None
        if running and now - getattr(self, "_sleep_pressed", 0.0) > SLEEP_CHOOSE_S:
            left = max(1, int((self._sleep_ends - now) / 60 + 0.5))
            self._sleep_pressed = now
            self._notify(_t("The music stops in {} min. Press the key again to change it.", left))
            return
        step = (step + 1) % len(SLEEP_STEPS)
        self._sleep_step, self._sleep_pressed = step, now
        self._stop_sleep_timer()
        minutes = SLEEP_STEPS[step]
        if not minutes:
            self._sleep_step = -1
            self._notify(_t("Sleep timer off."))
            return
        self._sleep_ends = now + minutes * 60
        self._sleep_timer = self.set_timer(minutes * 60, self._sleep_now)
        self._notify(_t("The music will stop in {} min.", minutes))

    def _stop_sleep_timer(self) -> None:
        timer = getattr(self, "_sleep_timer", None)
        if timer is not None:
            timer.stop()
        self._sleep_timer = None

    def _sleep_paused(self, provider) -> None:
        """The bar stops now, not at the next poll."""
        if provider is self.spotify and getattr(self, "_now_internal_is_playing", False):
            self._now_internal_pos_ms = self._cached_pos_ms()
            self._now_internal_is_playing = False
            self._now_internal_last_wall_ms = time.monotonic() * 1000.0
            self._update_now_bar()

    def _sleep_now(self) -> None:
        self._sleep_timer, self._sleep_step = None, -1
        provider = self.spotify

        def work() -> None:
            try:
                provider.pause()
                self.call_from_thread(self._sleep_paused, provider)
            except Exception:
                logger.warning("sleep timer: pause failed", exc_info=True)
        threading.Thread(target=work, name="spt-sleep", daemon=True).start()
        self._notify(_t("Sleep timer: paused."), seconds=10.0)
