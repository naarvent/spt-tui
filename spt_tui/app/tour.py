"""A short guided tour, offered once to new users and always in the command palette (Ctrl+P)."""
from __future__ import annotations

import os

from textual.app import ComposeResult
from textual.containers import Horizontal
from textual.widgets import Button, Static

from .. import config
from ..i18n import t as _t
from .playlist_dialogs import CardScreen

PAGES = (
    "Move with Tab and the arrows; Enter opens or plays. Esc goes back.",
    "Space play / pause, n and p next and previous, d devices, T sleep timer.",
    "Type in Search. f likes a song, F saves it to a playlist.",
    "P changes the music source. < opens Settings, ? shows every key, Ctrl+P finds any action.",
)


class TourScreen(CardScreen):
    DEFAULT_CSS = """
    TourScreen .card { width: 70; }
    """

    def __init__(self) -> None:
        super().__init__()
        self.page = 0

    def compose(self) -> ComposeResult:
        yield self._card(
            _t("Quick tour"),
            Static(_t(PAGES[0]), classes="card-text", id="tour_text"),
            Static(f"1 / {len(PAGES)}", classes="card-help", id="tour_page"),
            Horizontal(Button(_t("Skip"), id="tour_skip", compact=True),
                       Button(_t("Next"), variant="primary", id="tour_next", compact=True),
                       classes="card-buttons"))

    def on_mount(self) -> None:
        self.query_one("#tour_next", Button).focus()

    def on_button_pressed(self, event: Button.Pressed) -> None:
        event.stop()
        if event.button.id == "tour_next" and self.page + 1 < len(PAGES):
            self.page += 1
            self.query_one("#tour_text", Static).update(_t(PAGES[self.page]))
            self.query_one("#tour_page", Static).update(f"{self.page + 1} / {len(PAGES)}")
            return
        self.dismiss(None)

    def action_cancel(self) -> None:
        self.dismiss(None)


def offer_tour_once(app) -> None:
    """New installs only (no settings file yet), once."""
    cfg = config.LOCAL_CFG if isinstance(config.LOCAL_CFG, dict) else {}
    if config.CONFIG_LOADED or cfg.get("tour_seen") or os.environ.get("SPT_NO_TOUR"):
        return
    cfg["tour_seen"] = True
    config.LOCAL_CFG = cfg
    config.save_local_config(cfg)
    app.push_screen(TourScreen())
