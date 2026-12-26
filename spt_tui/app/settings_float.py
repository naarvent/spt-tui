"""Settings as a floating card over the current view (§4.15, paso 4, 2026-11-26).

ISOLATED ON PURPOSE (so it can be reverted). Everything of the floating
Settings lives in this file, plus three small branches marked ``§4.15`` in
``settings_fields.action_prompt_settings`` and ``settings_view``. To go back to
Settings as a view in the right panel:

* quickest: ``"settings_floating": false`` in spt_config.json (or
  ``SPT_SETTINGS_FLOATING=0``), no code change; or
* in code: ``ENABLED_DEFAULT = False`` here; or remove this file and the
  ``§4.15`` branches.

The card holds exactly the same shell the panel used (category list + pages,
built by ``SettingsMixin._mount_settings_shell``); the App keeps handling the
fields' events (they bubble from the modal screen to the App). A modal screen
owns the keyboard (``KeyDispatchMixin.on_key`` returns early with a screen on
top), so Esc and ← are handled here: Esc inside a page goes back to the
categories, Esc on the categories closes the card; ← at the start of a field
goes back to the categories. The view under the card is not touched.
"""

from __future__ import annotations

import json
import os
from typing import List

from textual.containers import Vertical
from textual.content import Content
from textual.screen import ModalScreen
from textual.widgets import Button, Input

from .. import config
from ..config import logger
from ..ui.keymap import normalize_key, split_keys

ENABLED_DEFAULT = True
CFG_KEY = "settings_floating"
ENV_KEY = "SPT_SETTINGS_FLOATING"


def enabled(cfg=None) -> bool:
    env = (os.environ.get(ENV_KEY) or "").strip().lower()
    if env in ("0", "off", "false", "no"):
        return False
    if env in ("1", "on", "true", "yes"):
        return True
    cfg = cfg if isinstance(cfg, dict) else (config.LOCAL_CFG if isinstance(config.LOCAL_CFG, dict) else {})
    v = cfg.get(CFG_KEY)
    return ENABLED_DEFAULT if v is None else bool(v)


class SettingsScreen(ModalScreen):
    """The floating Settings card. ``parts`` = the widgets the panel version mounted."""

    # Not scoped: the ``.-transparent`` rules below look at the App's class.
    SCOPED_CSS = False
    DEFAULT_CSS = """
    SettingsScreen { align: center middle; background: $background 60%; }
    SettingsScreen #settings_card {
        width: 96%; max-width: 140; height: 94%; max-height: 48;
        border: round $primary; border-title-color: $primary; border-title-style: bold;
        background: $surface; padding: 0 1;
        border-subtitle-align: right; border-subtitle-color: $accent; border-subtitle-style: bold;
    }
    SettingsScreen #settings_card.-msgwarn { border-subtitle-color: #ffb454; }
    SettingsScreen .settings-shell { width: 1fr; height: 1fr; }
    SettingsScreen .settings-form { width: 1fr; max-width: 118; height: 1fr; text-align: left;
        content-align: left top; padding: 0 1; scrollbar-gutter: stable; }
    .-transparent SettingsScreen { background: ansi_default; }
    .-transparent SettingsScreen #settings_card { background: ansi_default; }
    """

    def __init__(self, parts: List) -> None:
        super().__init__()
        self._parts = list(parts)
        self._sent = None               # the Input just submitted: not "typed and unsent"
        self._message = ("", False)

    def compose(self):
        yield Vertical(id="settings_card")

    def on_mount(self) -> None:
        card = self.query_one("#settings_card")
        try:
            self.app._mount_settings_shell(card, self._parts)
        except Exception:
            logger.exception("floating Settings: the shell could not be mounted")
        self._parts = []
        self.show_message(str(getattr(self.app, "_status_markup", "") or ""),
                          bool(getattr(self.app, "_status_warn", False)))

    # -- messages on the frame -------------------------------------------- #
    def show_message(self, markup: str, warn: bool = False) -> None:
        """The status line's message on the bottom border of the card, like the
        Now Playing frame (the line itself is behind the card). "" clears it."""
        try:
            card = self.query_one("#settings_card")
        except Exception:
            return
        self._message = (markup, warn)
        card.set_class(bool(markup) and warn, "-msgwarn")
        if not markup:
            card.border_subtitle = ""
            return
        flat = " ".join(str(markup).split())
        try:
            content = Content.from_markup(flat)
        except Exception:
            content = Content(flat)
        room = max(10, (card.region.width or int(self.app.size.width * 0.96)) - 6)
        if content.cell_length > room:
            if getattr(self.app, "_border_logged", None) != markup:
                self.app._border_logged = markup
                logger.info("message (cut on screen): %s", content.plain)
            content = content.truncate(room, ellipsis=True)
        card.border_subtitle = content

    # -- new values at once ------------------------------------------------ #
    async def replace(self, parts: List) -> None:
        """Rebuild the card's contents in place (a value was saved, or the
        language changed): same page, field, scroll and text not sent yet."""
        app = self.app
        try:
            card = self.query_one("#settings_card")
            cat = app._settings_cat
            fields = app._settings_page_fields()
            focus = next((i for i, w in enumerate(fields) if w is app.focused), None)
            page = app._settings_pages.get(cat)
            scroll = page.scroll_y if page is not None else 0
            typed = {}
            for name in app._settings_pages:
                for i, w in enumerate(app._settings_page_fields(name)):
                    if isinstance(w, Input) and w.value and w is not self._sent:
                        typed[(name, i)] = w.value
            self._sent = None
            await card.remove_children()
            app._settings_cat = cat
            # Awaited: the fields do not exist until the pages are mounted.
            await app._mount_settings_shell(card, parts)
        except Exception:
            logger.exception("floating Settings: could not be rebuilt")
            return

        def restore() -> None:
            try:
                for (name, i), value in typed.items():
                    new = app._settings_page_fields(name)
                    if i < len(new) and isinstance(new[i], Input):
                        new[i].value = value
                new = app._settings_page_fields()
                if focus is not None and focus < len(new):
                    app.settings_nav.parent.remove_class("-nav-focus")
                    new[focus].focus(scroll_visible=False)
                shown = app._settings_pages.get(app._settings_cat)
                if shown is not None:
                    self.call_after_refresh(shown.scroll_to, y=scroll, animate=False)
            except Exception:
                logger.debug("floating Settings: focus not restored after a rebuild", exc_info=True)

        # On the App queue, behind the shell's own "focus the categories".
        app.call_after_refresh(restore)

    def _maybe_changed(self) -> None:
        self.app.set_timer(0.08, self.app._settings_refresh_if_changed)

    def on_input_submitted(self, event) -> None:      # not stopped: the App saves it
        self._sent = event.input
        self._maybe_changed()

    def on_option_list_option_selected(self, event) -> None:
        self._maybe_changed()

    def on_selection_list_selected_changed(self, event) -> None:
        self._maybe_changed()

    def on_button_pressed(self, event) -> None:
        self._maybe_changed()

    def on_resize(self, event) -> None:
        # Read when it runs: the first resize comes before on_mount set the message.
        self.call_after_refresh(lambda: self.show_message(*self._message))
        try:
            card = self.query_one("#settings_card")
            for shell in self.query(".settings-shell"):
                self.app._settings_apply_width(shell, card, int(card.content_size.width or 0))
        except Exception:
            logger.debug("floating Settings: relayout failed", exc_info=True)

    def _back_to_nav(self) -> bool:
        try:
            return bool(self.app._settings_back_to_nav())
        except Exception:
            logger.debug("floating Settings: back to the categories failed", exc_info=True)
            return False

    def _fields(self) -> list:
        return list(self.app._settings_page_fields())

    def focus_adjacent_field(self, widget, step: int) -> bool:
        """↑/↓ inside a page of the card: the next / previous field. The App's own
        walk only looks at the right panel, so here the arrows just scrolled the
        page (or wrapped inside a list). Stops at both ends; False when
        ``widget`` is not a field of the shown page (the category list)."""
        fields = self._fields()
        if widget not in fields:
            return False
        j = fields.index(widget) + step
        if 0 <= j < len(fields):
            fields[j].focus()
        return True

    def _closes(self, event) -> bool:
        """The key that opens Settings (``<`` unless rebound) also closes it. A
        text field keeps it: it never bubbles up from an Input."""
        try:
            keys = {normalize_key(k) for k in split_keys(self.app.keymap.keys_for("prompt_settings"))}
        except Exception:
            keys = {"less_than_sign"}
        return normalize_key(event.key) in keys and not isinstance(self.app.focused, Input)

    def on_key(self, event) -> None:
        if self._closes(event):
            event.stop()
            event.prevent_default()
            self.dismiss(None)
            return
        # Lists walk out by themselves at their edges (form_lists); a text field
        # or a button does not use ↑/↓, which scrolled the page.
        if event.key in ("up", "down") and isinstance(self.app.focused, (Input, Button)) \
                and self.focus_adjacent_field(self.app.focused, 1 if event.key == "down" else -1):
            event.stop()
            event.prevent_default()
            return
        if event.key == "escape":
            event.stop()
            event.prevent_default()
            if not self._back_to_nav():
                self.dismiss(None)
            return
        if event.key == "left":
            nav = getattr(self.app, "settings_nav", None)
            focused = self.app.focused
            if nav is None or focused is None or focused is nav:
                return
            if isinstance(focused, Input) and int(getattr(focused, "cursor_position", 0) or 0) > 0:
                return
            if self._back_to_nav():
                event.stop()
                event.prevent_default()


class SettingsFloatMixin:
    def _settings_floating(self) -> bool:
        return enabled()

    def _open_settings_float(self, parts: List) -> None:
        """Show the floating card, or rebuild the one on top (a saved value, a
        language change)."""
        self._settings_sig = self._settings_signature()
        if isinstance(self.screen, SettingsScreen):
            self.call_later(self.screen.replace, parts)
            return
        self._settings_return_focus = self.focused
        self.push_screen(SettingsScreen(parts), self._settings_float_closed)

    @staticmethod
    def _settings_signature() -> str:
        return json.dumps(config.LOCAL_CFG, sort_keys=True, default=str)

    def _settings_refresh(self) -> None:
        """Rebuild the open card so it shows what is true now."""
        if isinstance(self.screen, SettingsScreen):
            self.action_prompt_settings()

    def _settings_refresh_if_changed(self) -> None:
        # Only after a real change: a rebuild would wipe the answer of an action
        # (a confirmation to press again, a check in progress).
        if self._settings_signature() != getattr(self, "_settings_sig", None):
            self._settings_refresh()

    def _settings_card_message(self, markup: str, warn: bool) -> None:
        for screen in self.screen_stack:
            if isinstance(screen, SettingsScreen):
                screen.show_message(markup, warn)

    def _settings_float_closed(self, _result=None) -> None:
        """Back on the main screen: the focus returns where it was."""
        w = getattr(self, "_settings_return_focus", None)
        self._settings_return_focus = None
        try:
            if w is not None and getattr(w, "is_attached", False):
                w.focus()
        except Exception:
            logger.debug("floating Settings: focus not restored", exc_info=True)
