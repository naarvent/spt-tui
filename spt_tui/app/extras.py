"""Sleep timer (T) and the command palette's entries (Ctrl+P): every action of the key map by name."""
from __future__ import annotations

import time

from textual.app import SystemCommand

from ..config import logger
from ..i18n import t as _t
from ..ui.keymap import KEYS
from .tour import TourScreen

SLEEP_STEPS = (15, 30, 60, 90, 0)       # minutes; 0 = off
SLEEP_CHOOSE_S = 4.0                    # pressed again within this: the next step


class ExtrasMixin:
    def get_system_commands(self, screen):
        yield from super().get_system_commands(screen)
        yield SystemCommand(_t("Quick tour"), _t("The basics in four steps"), self.action_quick_tour)
        for kd in KEYS:
            if kd.fixed:
                continue
            yield SystemCommand(_t(kd.label), _t(kd.help),
                                lambda action=kd.action: self.run_worker(self.run_action(action)))

    def action_mini_mode(self) -> None:
        self._mini = not getattr(self, "_mini", False)
        for selector in ("#top_bar", "#left_col", "#right"):
            for widget in self.screen_stack[0].query(selector):
                widget.display = not self._mini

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

    def _sleep_now(self) -> None:
        self._sleep_timer, self._sleep_step = None, -1
        provider = self.spotify

        def work() -> None:
            try:
                provider.pause()
            except Exception:
                logger.warning("sleep timer: pause failed", exc_info=True)
        self.run_worker(work, thread=True)
        self._notify(_t("Sleep timer: paused."), seconds=10.0)
