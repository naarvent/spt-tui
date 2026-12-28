"""Settings > Keys: change any key from inside the app.

A list of every action with its keys; Enter then the new key rebinds it at
once (and saves ``keybindings.json``). Clashes are refused with the name of
the action that owns the key, so nothing is ever silently unbound.
"""

from __future__ import annotations

from typing import Optional

from textual.app import ComposeResult
from textual.containers import Vertical
from textual.screen import ModalScreen
from textual.widgets import OptionList, Static
from textual.widgets.option_list import Option

from ..i18n import t as _t
from ..ui import keymap as km

rich_escape = km.esc      # Textual markup: a lone "[" must be escaped too


class KeysScreen(ModalScreen):
    BINDINGS = [("escape", "close", _t("Close"))]
    DEFAULT_CSS = """
    KeysScreen { align: center middle; background: $background 70%; }
    #keys_card { width: 96; max-width: 96%; height: 90%; border: round $primary;
        border-title-color: $primary; border-title-style: bold; background: $surface; padding: 1 2; }
    #keys_sub { color: $text-muted; margin-bottom: 1; }
    #keys_list { height: 1fr; border: round $panel-lighten-2; background: $surface; padding: 0 1; }
    #keys_list:focus { border: round $primary; }
    #keys_list > .option-list--option-highlighted { background: $primary 22%; }
    #keys_list:focus > .option-list--option-highlighted { background: $primary 30%; }
    #keys_status { display: none; height: auto; color: $success; }
    #keys_status.-shown { display: block; }
    #keys_status.-warn { color: $warning; }
    #keys_status.-capture { color: $accent; text-style: bold; }
    #keys_hint { color: $text-muted; background: $panel; padding: 0 1; }
    """

    def __init__(self, keymap: km.Keymap, on_change=None):
        super().__init__()
        self._km = keymap
        self._on_change = on_change
        self._capturing: Optional[str] = None

    def compose(self) -> ComposeResult:
        # Children passed explicitly (not `with card:`): this screen is also opened
        # from outside the app's message loop, where the compose stack is not set up.
        sub = _t("Pick an action and press Enter, then the key you want for it. "
                 "[$warning]•[/] marks a key you changed.")
        from ..system.platform_support import option_key_hint
        mac = option_key_hint()            # macOS only: Option reaches the app only as Meta / Esc+
        if mac:
            sub += "\n" + _t("Option keys need the terminal to send Option as Meta ({}). Cmd keys never "
                             "reach the app.", rich_escape(mac))
        card = Vertical(
            Static(sub, id="keys_sub"),
            OptionList(id="keys_list"),
            Static("", id="keys_status"),
            Static(_t("Enter change · Backspace back to default · Delete no key · "
                   "Ctrl+R reset all · Esc close"), id="keys_hint"),
            id="keys_card")
        card.border_title = _t("⌨ Keys")
        yield card

    def on_mount(self) -> None:
        self.call_after_refresh(self._first_fill)

    def _first_fill(self) -> None:
        if not self.query("#keys_list"):          # children not mounted yet
            self.set_timer(0.02, self._first_fill)
            return
        self._fill()
        self.query_one("#keys_list", OptionList).focus()

    # ------------------------------------------------------------------ #
    def _row(self, kd: km.KeyDef) -> Option:
        keys = km.display_keys(self._km.keys_for(kd.action))
        mark = "[$warning]•[/] " if not self._km.is_default(kd.action) else "  "
        return Option(f"{mark}[b $primary]{rich_escape(keys.ljust(18))}[/] {rich_escape(_t(kd.help))}",
                      id=kd.action)

    def _fill(self, keep: Optional[str] = None) -> None:
        ol = self.query_one("#keys_list", OptionList)
        if keep is None and ol.highlighted is not None and ol.option_count:
            keep = ol.get_option_at_index(ol.highlighted).id
        ol.clear_options()
        opts = []
        for section in km.SECTIONS:
            rows = [kd for kd in km.KEYS if kd.section == section and not kd.fixed]
            if not rows:
                continue
            if opts:
                opts.append(None)
            opts.append(Option(f"[b $secondary]{rich_escape(_t(section))}[/]", disabled=True))
            opts += [self._row(kd) for kd in rows]
        ol.add_options(opts)
        ids = [o.id if o is not None else None
               for o in (ol.get_option_at_index(i) for i in range(ol.option_count))]
        target = keep if keep in ids else next((i for i in ids if i), None)
        if target in ids:
            ol.highlighted = ids.index(target)

    def _status(self, text: str, kind: str = "") -> None:
        st = self.query_one("#keys_status", Static)
        st.set_class(kind == "warn", "-warn")
        st.set_class(kind == "capture", "-capture")
        st.set_class(bool(text), "-shown")      # no empty row between the list and the hint
        st.update(text)

    def _current(self) -> Optional[str]:
        ol = self.query_one("#keys_list", OptionList)
        if ol.highlighted is None:
            return None
        return ol.get_option_at_index(ol.highlighted).id

    def _changed(self, action: Optional[str], message: str) -> None:
        saved = self._km.save()
        if self._on_change is not None:
            self._on_change(self._km)
        self._fill(keep=action)
        self._status(message if saved else message + _t(" (could not be saved to disk)"),
                     "" if saved else "warn")

    # ------------------------------------------------------------------ #
    def on_option_list_option_selected(self, event: OptionList.OptionSelected) -> None:
        event.stop()
        action = event.option.id
        if not action:
            return
        self._capturing = action
        self._status(_t("Press the new key for “{}”…  (Esc cancels)", _t(km.BY_ACTION[action].label)), "capture")

    def take_key(self, key: str) -> None:
        """The key pressed for the action being changed (Ctrl+P comes from the app: it never gets here)."""
        if self._capturing is None:
            return
        action, self._capturing = self._capturing, None
        if key == "escape":
            self._status(_t("Cancelled."))
            return
        problem = self._km.set(action, key)
        if problem:
            self._status("▲ " + problem, "warn")
            return
        self._changed(action, _t("“{}” is now {}.", _t(km.BY_ACTION[action].label), km.display_key(key)))

    def on_key(self, event) -> None:
        if self._capturing is not None:
            event.stop()
            event.prevent_default()
            self.take_key(event.key)
            return
        action = self._current()
        if event.key == "backspace" and action:
            event.stop()
            self._km.reset(action)
            self._changed(action, _t("“{}” is back to {}.", _t(km.BY_ACTION[action].label), km.display_keys(self._km.keys_for(action))))
        elif event.key == "delete" and action:
            event.stop()
            self._km.set(action, "")
            self._changed(action, _t("“{}” has no key now.", _t(km.BY_ACTION[action].label)))
        elif event.key == "ctrl+r":
            event.stop()
            self._km.reset()
            self._changed(action, _t("Every key is back to its default."))

    def action_close(self) -> None:
        if self._capturing is not None:      # Esc is consumed by on_key; belt and braces
            self._capturing = None
            return
        self.dismiss(None)
