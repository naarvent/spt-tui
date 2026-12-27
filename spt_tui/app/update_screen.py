"""The "a new version is out" card (same card as the sign-in screen and the
playlist cards: ``playlist_dialogs.CardScreen`` / ``card_style``).

Three choices, one row of buttons of the same width, centred: update now (or,
for a source checkout, show the command; for the installer, open the release
page), not now (asks again next time), or skip this version
(``update_ignored``; a newer one asks again). Dismisses with ``"update"``,
``"keep"`` or ``"ignore"``; Esc = not now.
"""

from __future__ import annotations

from textual.app import ComposeResult
from textual.containers import Horizontal
from textual.widgets import Button, Static

from ..i18n import t
from ..ui.keymap import esc as rich_escape
from .playlist_dialogs import CardScreen

KEYS_UPDATE = "Enter or Space choose · ←→ Tab move · Esc not now · Settings > Updates turns the check off"


class UpdateScreen(CardScreen):
    """New-version card. Keys as the other cards (card_nav.CardNav): ←→ along
    the buttons (no wrap), Enter or Space presses, Esc = not now."""

    BINDINGS = [("escape", "keep", t("Close"))]

    def __init__(self, current: str, latest: str, *, install_kind: str, command: str,
                 can_run: bool, url: str):
        super().__init__()
        self._current, self._latest = current, latest
        self._kind, self._command, self._can_run, self._url = install_kind, command, can_run, url

    def compose(self) -> ComposeResult:
        if self._can_run:
            how = t("Updating runs this command (then restart spt):")
            update_label = t("Update now")
        elif self._kind == "git":
            how = t("This is a source checkout: update it yourself (your local changes stay yours):")
            update_label = t("Show the command")
        else:
            how = t("Download the new installer from the release page:")
            update_label = t("Release page")
        parts = [
            Static(t("Version {} is available (you have {}).", rich_escape(self._latest),
                     rich_escape(self._current)), classes="card-step"),
            Static(how, classes="card-text"),
        ]
        if self._command:
            parts.append(Static(rich_escape(self._command), id="upd_cmd", classes="card-code"))
        parts.append(Static(rich_escape(self._url), classes="card-muted"))
        parts.append(Horizontal(
            Button(update_label, variant="primary", id="upd_update", compact=True),
            Button(t("Not now"), id="upd_keep", compact=True),
            Button(t("Skip this version"), id="upd_ignore", compact=True),
            id="upd_buttons", classes="card-buttons"))
        parts.append(Static(t(KEYS_UPDATE), id="upd_keys", classes="card-keys"))
        yield self._card(t("⟳ New version"), *parts, card_id="upd_card", body_id="upd_body")

    def on_mount(self) -> None:
        try:
            self.query_one("#upd_update", Button).focus()
        except Exception:
            pass

    def on_button_pressed(self, event: Button.Pressed) -> None:
        event.stop()
        bid = event.button.id or ""
        self.dismiss({"upd_update": "update", "upd_ignore": "ignore"}.get(bid, "keep"))

    def action_keep(self) -> None:
        self.dismiss("keep")

    def action_cancel(self) -> None:          # CardScreen's Esc, should it be bound
        self.dismiss("keep")


class WhatsNewScreen(CardScreen):
    """"What's new" card: the release notes (markdown) of the version just
    installed, shown once (update_check.whats_new). No buttons: the body
    takes the focus so ↑↓ / PgUp / PgDn scroll it; Esc or Enter closes."""

    BINDINGS = [("escape", "cancel", t("Close")), ("enter", "cancel", t("Close"))]
    # Long text to be read: wider than the other cards and air between the
    # entries. Its solid fill in the see-through theme is in app/__init__.py.
    DEFAULT_CSS = """
    WhatsNewScreen #wn_card { width: 108; height: 90%; padding: 1 3; }
    WhatsNewScreen #wn_body { height: 1fr; }
    WhatsNewScreen #wn_notes { padding: 0 1; }
    WhatsNewScreen MarkdownH3 { color: $primary; text-style: bold; margin: 1 0 1 0;
        border-bottom: solid $primary 30%; }
    WhatsNewScreen MarkdownBulletList Horizontal { margin-bottom: 1; }
    """

    def __init__(self, version: str, notes: str):
        super().__init__()
        self._version, self._notes = version, notes

    def compose(self) -> ComposeResult:
        from textual.widgets import Markdown
        yield self._card(t("✦ What's new in {}", rich_escape(self._version)),
                         Markdown(self._notes, id="wn_notes"),
                         subtitle=t("↑↓ PgUp PgDn scroll · Esc close"),   # in the frame: always in sight
                         card_id="wn_card", body_id="wn_body")

    def on_mount(self) -> None:
        try:
            body = self.query_one("#wn_body")
            body.can_focus = True
            body.focus()
        except Exception:
            pass

    def action_cancel(self) -> None:
        self.dismiss(None)
