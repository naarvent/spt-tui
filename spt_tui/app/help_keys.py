"""Help panel (? key, with its filter box) and the key map: loading keys.json and the key editor."""

from __future__ import annotations

import threading
from textual.widgets import Input, Static
from ..ui.keymap import esc as rich_escape  # Textual-safe: escapes every "[" (A5/C5)
from ..config import logger, LOG_PATH
from ..i18n import t
from ..ui.widgets import HelpScroll
from ..i18n import t as _t


class HelpKeysMixin:
    """Help view and key-map actions (part of CoreMixin)."""

    def _help_markup(self, query: str = "") -> str:
        from ..ui import keymap as _km
        width = 0
        try:
            # The scroll's own width (minus its scrollbar) once Help is up;
            # before that, the panel's.
            sc = getattr(self, "help_scroll", None)
            src = sc if sc is not None and sc.is_attached else self.right_panel
            width = max(0, int(src.size.width) - 3)
        except Exception:
            logger.debug("_help_markup: no width yet", exc_info=True)
        return _km.help_markup(getattr(self, "keymap", None), query, log_path=LOG_PATH,
                               keys_file=_km.file_path(), width=width,
                               plain=self.has_class("-transparent"))

    def _open_help_filter(self) -> bool:
        """`/` while Help is open: filter its rows instead of leaving for Search."""
        box = getattr(self, "help_filter", None)
        if not getattr(self, "_help_on", False) or box is None or not box.is_attached:
            return False
        box.display = True
        box.focus()
        return True

    def _close_help_filter(self) -> bool:
        """Esc with a Help filter: clear it and go back to the text. False if there is none."""
        box = getattr(self, "help_filter", None)
        if box is None or not box.is_attached or not (box.display or box.value):
            return False
        box.value = ""
        box.display = False
        self._apply_help_filter("")
        try:
            self.help_scroll.focus()
        except Exception:
            logger.debug("_close_help_filter: ignored exception", exc_info=True)
        return True

    def _apply_help_filter(self, query: str, keep_scroll: bool = False) -> None:
        try:
            self.query_one("#help_text", Static).update(self._help_markup(query))
            if not keep_scroll:
                self.help_scroll.scroll_home(animate=False)
        except Exception:
            logger.debug("help filter repaint failed", exc_info=True)

    # ------------------------------------------------------------------ #
    # Keys (spt_tui/ui/keymap.py)
    # ------------------------------------------------------------------ #
    def _load_keymap(self) -> None:
        from ..ui import keymap as _km
        self.keymap = _km.Keymap.load()
        _km.apply_to_app(self, self.keymap)
        if self.keymap.problems:
            more = _t(" (+{} more)", len(self.keymap.problems) - 1) if len(self.keymap.problems) > 1 else ""
            self._notify(f"[b]keybindings.json:[/b] {rich_escape(self.keymap.problems[0])}{more}",
                         warn=True, seconds=10)

    def action_edit_keys(self) -> None:
        from ..ui import keymap as _km
        from .keys_screen import KeysScreen
        if isinstance(self.screen, KeysScreen):
            return
        if getattr(self, "keymap", None) is None:
            self.keymap = _km.Keymap.load()

        def changed(km) -> None:
            _km.apply_to_app(self, km)
        self.push_screen(KeysScreen(self.keymap, on_change=changed))

    def action_help(self):
        try:
            if getattr(self, '_help_on', False):
                try:
                    self._go_to_menu()
                except Exception:
                    try: self.set_focus(getattr(self, 'search_input', None))
                    except Exception: logger.debug("action_help: ignored exception", exc_info=True)
                try: self._help_on = False
                except Exception: logger.debug("action_help: ignored exception", exc_info=True)
                return
        except Exception:
            logger.debug("action_help: ignored exception", exc_info=True)
        self._leave_lyrics_mode()   # opening Help exits lyrics
        help_text = self._help_markup("")
        right = self._clear_right()
        # Same frame as a playlist / the Queue: the title sits on #right's border and the scroll
        # fills the panel (no padded text block inside the frame).
        try:
            right.add_class("table-view")
            right.border_title = t("Help & Keybindings  (/ filter · ↑↓ scroll · Esc close)")
        except Exception:
            logger.debug("action_help: ignored exception", exc_info=True)
        try:
            # The "/" filter: hidden until asked for (action_focus_search).
            self.help_filter = Input(placeholder=_t("Filter the keys: type a key or a word…"),
                                     classes="view-filter")
            self.help_filter.display = False
            right.mount(self.help_filter)
            # A focusable scroll container so Up/Down/PageUp/PageDown/Home/End
            # scroll the (long) help text with the keyboard, not just the mouse.
            self.help_scroll = HelpScroll(Static(help_text, markup=True, id="help_text"), id="help_scroll")
            right.mount(self.help_scroll)
            try:
                self.help_scroll.focus()
            except Exception:
                logger.debug("action_help: ignored exception", exc_info=True)
        except Exception:
            right.update(help_text)
        try:
            if self.spotify.has_cached_token():
                threading.Thread(target=self._load_playlists_if_stale, daemon=True).start()
        except Exception:
            logger.exception("Could not start playlist loader when opening help")
        try:
            self._help_on = True
        except Exception:
            logger.debug("action_help: ignored exception", exc_info=True)
        try:
            self.level = self.LVL_VIEW
        except Exception:
            logger.debug("action_help: ignored exception", exc_info=True)
