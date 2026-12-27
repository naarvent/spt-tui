"""Global key router: NavigationMixin.on_key (every key the focused widget did not consume) and the LEFT/RIGHT handling of right-panel views."""

from __future__ import annotations

import time
from textual.widgets import Input, ListView, DataTable
from textual.events import Key
from ..config import logger


class KeyDispatchMixin:
    """App-wide on_key dispatch and _view_arrow (part of NavigationMixin)."""

    def _view_arrow(self, focused, key: str) -> bool:
        """LEFT / RIGHT handled by the view open on the right. True = consumed.

        * Listening Stats: the arrows walk the period tabs.
        * Settings, focus on a field of a page: LEFT goes back to the category
          list (an Input only when its cursor is already at the start, so the
          arrow still moves through the text). From the category list LEFT
          keeps leaving to the sidebar, as in every other view."""
        if focused is None:
            return False
        try:
            if self._stats_focused(focused):
                self._stats_step_period(-1 if key == "left" else 1)
                return True
        except Exception:
            logger.debug("_view_arrow: stats check failed", exc_info=True)
        if key != "left":
            return False
        try:
            if not self._settings_open() or focused is self.settings_nav:
                return False
            pages = self.settings_nav.parent
            node = focused
            while node is not None and node is not pages:
                node = node.parent
            if node is None:
                return False                # the focus is outside Settings
            if isinstance(focused, Input) and int(getattr(focused, "cursor_position", 0) or 0) > 0:
                return False
            return bool(self._settings_back_to_nav())
        except Exception:
            logger.debug("_view_arrow: settings check failed", exc_info=True)
        return False

    def on_key(self, event: Key) -> None:
        # A modal screen (the provider picker) owns the keyboard: none of the
        # main-screen navigation below (Esc -> menu, arrows, Tab) applies.
        try:
            if len(self.screen_stack) > 1:
                return
        except Exception:
            logger.debug("on_key: ignored exception", exc_info=True)
        try:
            if self._key_search_capture(event):
                return
            focused = getattr(self, "focused", None)
            # The order is the behaviour: the first handler that takes the key wins
            # (tests/test_key_dispatch.py).
            for handler in (
                self._key_tab,
                self._key_form_button_arrows,
                self._key_view_arrows,
                self._key_right_to_view,
                self._key_right_from_help,
                self._key_left_from_help,
                self._key_form_input_arrows,
                self._key_settings_input,
                self._key_right_between_panels,
                self._key_left_between_panels,
                self._key_last,
            ):
                if handler(event, focused):
                    return
        except Exception:
            logger.exception("on_key error")

    def _key_search_capture(self, event: Key) -> bool:
        """The key right after "/" belongs to the Search input."""
        if getattr(self, "_search_capture_next", False) and getattr(self, "focused", None) is not getattr(self, "search_input", None) \
                and time.monotonic() - getattr(self, "_search_capture_at", 0.0) > 1.5:
            self._search_capture_next = False     # stale: only the key right after "/" (D-1)
        if getattr(self, "_search_capture_next", False):
            k = event.key
            if isinstance(k, str) and len(k) == 1:
                try:
                    self.search_input.value = (getattr(self, 'search_input', None).value or "") + k
                    self.search_input.focus()
                except Exception:
                    logger.exception("Failed inserting captured char into search_input")
                self._search_capture_next = False
                event.stop(); return True
            else:

                try: self.search_input.focus()
                except Exception: logger.debug("on_key: ignored exception", exc_info=True)
                self._search_capture_next = False
        return False

    def _key_tab(self, event: Key, focused) -> bool:
        """Tab / Shift+Tab: the fields of a form, then the top-level stops."""
        # Tab / Shift+Tab cycle focus across the top-level stops (Search,
        # Help, Library, Playlists, main content) without diving into any
        # section's content. A form Input keeps its normal Tab traversal, and
        # the search grid's own panels consume Tab before this (widgets.py),
        # so this never fires while cycling result panels.
        if getattr(event, "key", "") in ("tab", "shift+tab", "backtab"):
            step = -1 if event.key in ("shift+tab", "backtab") else 1
            # A form view on the right (Settings, Import, Rename, Create…):
            # Tab walks every field in order, then leaves to the next stop;
            # Shift+Tab on the first field goes back. Never trapped.
            if self._in_right_panel(focused) and not isinstance(focused, DataTable):
                fields = self._right_form_fields()
                if focused in fields:
                    j = fields.index(focused) + step
                    if 0 <= j < len(fields):
                        try: event.stop(); event.prevent_default()
                        except Exception: logger.debug("on_key: ignored exception", exc_info=True)
                        fields[j].focus()
                        return True
            elif isinstance(focused, Input) and focused is not getattr(self, "search_input", None):
                return True
            try: event.stop(); event.prevent_default()
            except Exception: logger.debug("on_key: ignored exception", exc_info=True)
            self._cycle_tab(step)
            return True
        return False

    def _key_form_button_arrows(self, event: Key, focused) -> bool:
        """Up / Down on a Button of a right-panel form."""
        # Up/Down on a Button of a right-panel form (e.g. "Import selected") walk the form's fields.
        # A Button does not use the arrows, so they used to reach the app binding and throw the
        # focus out to the sidebar sections.
        try:
            from textual.widgets import Button
            if getattr(event, "key", "") in ("up", "down") and isinstance(focused, Button) \
                    and self._in_right_panel(focused) \
                    and self._focus_adjacent_form_field(focused, 1 if event.key == "down" else -1):
                event.stop(); event.prevent_default()
                return True
        except Exception:
            logger.exception("arrow on a form button failed")
        return False

    def _key_view_arrows(self, event: Key, focused) -> bool:
        """Left / Right that belong to the open view itself."""
        # LEFT / RIGHT that belong to the open view itself: Settings (a
        # field -> back to its category list) and Listening Stats (the
        # period tabs). Without this LEFT fell through to the generic
        # "leave to the sidebar" below and threw the focus to Library.
        try:
            if getattr(event, "key", "") in ("left", "right") and not getattr(event, "ctrl", False) \
                    and self._view_arrow(focused, event.key):
                try: event.stop(); event.prevent_default()
                except Exception: logger.debug("on_key: ignored exception", exc_info=True)
                return True
        except Exception:
            logger.exception("view arrow navigation failed")
        return False

    def _key_right_to_view(self, event: Key, focused) -> bool:
        """Right from the sections or inside the open view."""
        # RIGHT arrow behaviour:
        #  - inside an open view (LVL_VIEW): do nothing, never steal focus out.
        #  - on the Search section: always go to the Help box.
        #  - on Library/Playlists: jump (back) into the open right-side view.
        try:
            if getattr(event, "key", "") == "right" and not getattr(event, "ctrl", False) and not getattr(self, "_help_focused", False):
                if self.level == self.LVL_VIEW:
                    # Inside the open view: never steal focus out. But if the
                    # focus was moved elsewhere (a click on Playlists /
                    # Library / Search) while the view stays open, Right
                    # brings it back — it used to do nothing and the view
                    # (e.g. Settings) could not be reached again.
                    if not self._in_right_panel(focused):
                        self._focus_right_view()
                    event.stop(); return True
                if self.level in (self.LVL_SECTIONS, self.LVL_SECTION_CONTENT):
                    if self.level == self.LVL_SECTIONS and self.section_order[self.section_idx] == "search":
                        self._focus_help_box(); event.stop(); return True
                    if self._focus_right_view():
                        event.stop(); return True
        except Exception:
            logger.exception("right-arrow navigation failed")
        return False

    def _key_right_from_help(self, event: Key, focused) -> bool:
        """Right on the Help box with a view open."""
        # RIGHT while on the Help box with a view open on the right (e.g.
        # Settings): back into that view.
        try:
            if getattr(event, "key", "") == "right" and not getattr(event, "ctrl", False) \
                    and getattr(self, "_help_focused", False) and getattr(self, "_right_view", None):
                if self._focus_right_view():
                    self._help_focused = False
                    try:
                        self._update_section_highlight(None)
                    except Exception:
                        logger.debug("on_key: ignored exception", exc_info=True)
                    event.stop(); return True
        except Exception:
            logger.exception("right-arrow from Help failed")
        return False

    def _key_left_from_help(self, event: Key, focused) -> bool:
        """Left on the Help box: back to Search."""
        # LEFT while on the Help box -> back to the Search section.
        try:
            if getattr(event, "key", "") == "left" and not getattr(event, "ctrl", False) and getattr(self, "_help_focused", False):
                try:
                    self._focus_section_by_idx(self.section_order.index("search"))
                except Exception:
                    self._focus_section_by_idx(0)
                event.stop(); return True
        except Exception:
            logger.exception("left-arrow from Help failed")
        return False

    def _key_form_input_arrows(self, event: Key, focused) -> bool:
        """Up / Down in an input of a right-panel form."""
        try:
            # Up/Down in a form field of any other right-panel form (Create
            # playlist, Rename, Import…): next/previous field, never out of
            # the view to the sidebar with the form still open (D-9). The
            # "/" filter box of a table keeps its own behaviour.
            if event.key in ("up", "down") and self._is_form_input(focused):
                self._focus_adjacent_form_field(focused, -1 if event.key == "up" else 1)
                event.stop(); return True
        except Exception:
            logger.debug("form field arrows failed", exc_info=True)
        return False

    def _key_settings_input(self, event: Key, focused) -> bool:
        """Any key left over by a focused Settings input."""
        try:
            rv = getattr(self, '_right_view', None)
            if isinstance(focused, Input) and rv and isinstance(rv, (tuple, list)) and len(rv) >= 1 and rv[0] == 'settings':
                key = getattr(event, 'key', None)
                inputs = []
                try:
                    # Every field of the form, in screen order (the numeric
                    # ones, the provider list and the Subsonic fields).
                    inputs = self._right_form_fields()
                except Exception:
                    inputs = []
                try:
                    if key in ('up', 'down'):
                        idx = None
                        for i, w in enumerate(inputs):
                            try:
                                # Identity only: the Settings inputs have no id
                                # (DuplicateIds), so None == None matched the first.
                                if w is focused:
                                    idx = i; break
                            except Exception:
                                continue
                        if idx is None:
                            try: event.stop()
                            except Exception: logger.debug("on_key: ignored exception", exc_info=True)
                            return True
                        if key == 'down':
                            if idx < len(inputs) - 1:
                                try: inputs[idx + 1].focus()
                                except Exception: logger.debug("on_key: ignored exception", exc_info=True)
                            try: event.stop()
                            except Exception: logger.debug("on_key: ignored exception", exc_info=True)
                            return True
                        else:
                            if idx > 0:
                                try: inputs[idx - 1].focus()
                                except Exception: logger.debug("on_key: ignored exception", exc_info=True)
                            try: event.stop()
                            except Exception: logger.debug("on_key: ignored exception", exc_info=True)
                            return True

                    return True
                except Exception:
                    try: event.stop()
                    except Exception: logger.debug("on_key: ignored exception", exc_info=True)
                    return True
        except Exception:
            logger.debug("on_key: ignored exception", exc_info=True)
        return False

    @staticmethod
    def _is_within(widget, container_id) -> bool:
        """`widget` is the container with that id or sits inside it."""
        try:
            cur = widget
            while cur is not None:
                if getattr(cur, 'id', None) == container_id:
                    return True
                cur = getattr(cur, 'parent', None)
        except Exception:
            logger.debug("_is_within: ignored exception", exc_info=True)
        return False

    def _key_right_between_panels(self, event: Key, focused) -> bool:
        """Right: from the left column into the panel, or back."""
        try:
            if event.key in ("right",) and not getattr(event, 'ctrl', False):
                try:
                    left_col = self.query_one('#left_col')
                    try:
                        rv = getattr(self, '_right_view', None)
                        if left_col and self._is_within(focused, 'left_col') and rv and isinstance(rv, (tuple, list)) and len(rv) >= 1 and rv[0] == 'settings':
                            rp = getattr(self, 'right_panel', None)
                            if rp:
                                # focus first Input child
                                for ch in rp.children:
                                    try:
                                        if isinstance(ch, Input) or getattr(ch, 'focus', None):
                                            ch.focus(); event.stop(); return True
                                    except Exception:
                                        continue
                    except Exception:
                        logger.debug("_is_within: ignored exception", exc_info=True)
                    if left_col and self._is_within(focused, 'left_col'):
                        if getattr(self, '_last_right_focus', None) is not None:
                            try:
                                lr = self._last_right_focus

                                if isinstance(lr, tuple) and lr[0] == 'listview':
                                    try:
                                        lv = self.query_one(f"#{lr[1]}")
                                        try:
                                            if lr[2] is not None:
                                                lv.index = lr[2]
                                        except Exception:
                                            logger.debug("_is_within: ignored exception", exc_info=True)
                                        try:
                                            lv.focus(); event.stop();

                                            try: del self._last_right_focus
                                            except Exception: self._last_right_focus = None
                                            return True
                                        except Exception:
                                            logger.debug("_is_within: ignored exception", exc_info=True)
                                    except Exception:
                                        logger.debug("_is_within: ignored exception", exc_info=True)
                                elif isinstance(lr, tuple) and lr[0] == 'widget':
                                    try:
                                        w = lr[1]
                                        if getattr(w, 'focus', None):
                                            w.focus(); event.stop();
                                            try: del self._last_right_focus
                                            except Exception: self._last_right_focus = None
                                            return True
                                    except Exception:
                                        logger.debug("_is_within: ignored exception", exc_info=True)
                                else:
                                    try:
                                        if getattr(lr, 'focus', None):
                                            lr.focus(); event.stop(); return True
                                    except Exception:
                                        try: del self._last_right_focus
                                        except Exception: self._last_right_focus = None
                            except Exception:
                                try: del self._last_right_focus
                                except Exception: self._last_right_focus = None
                        try:
                            rv = getattr(self, '_right_view', None)
                            if rv and isinstance(rv, (tuple, list)) and len(rv) >= 1 and rv[0] == 'settings':
                                rp = getattr(self, 'right_panel', None)
                                if rp:
                                    for ch in rp.children:
                                        try:
                                            if isinstance(ch, Input) or getattr(ch, 'focus', None):
                                                ch.focus(); event.stop(); return True
                                        except Exception:
                                            continue
                        except Exception:
                            logger.debug("_is_within: ignored exception", exc_info=True)
                except Exception:
                    logger.debug("_is_within: ignored exception", exc_info=True)
                try:
                    rp = getattr(self, 'right_panel', None)
                    if rp and (self._is_within(focused, 'right') or getattr(focused, 'id', '') in ('right', 'pl_list', 'lib_list')):
                        try:
                            left_col = self.query_one('#left_col')
                            self.level = self.LVL_SECTIONS
                            left_col.focus(); event.stop(); return True
                        except Exception:
                            logger.debug("_is_within: ignored exception", exc_info=True)
                except Exception:
                    logger.debug("_is_within: ignored exception", exc_info=True)

                if isinstance(focused, ListView) and getattr(focused, 'id', '') in ('pl_list', 'lib_list'):
                    if getattr(focused, 'index', None) is not None:
                        try:
                            self.action_open(); event.stop(); return True
                        except Exception:
                            logger.debug("_is_within: ignored exception", exc_info=True)

                try:
                    rp = getattr(self, 'right_panel', None)
                    if rp:
                        for ch in rp.children:
                            try:
                                if getattr(ch, 'focus', None):
                                    ch.focus(); event.stop(); return True
                            except Exception:
                                continue
                except Exception:
                    logger.debug("_is_within: ignored exception", exc_info=True)
        except Exception:
            logger.exception('left/right navigation failed')
        return False

    def _key_left_between_panels(self, event: Key, focused) -> bool:
        """Left: from the panel (or a sidebar list) to the left column."""
        try:
            if event.key in ("left",) and not getattr(event, 'ctrl', False):
                try:

                    try:
                        left_col = self.query_one('#left_col')
                        try:
                            if self._is_within(focused, 'right') or getattr(focused, 'id', '') in ('pl_list', 'lib_list'):
                                try:
                                    def _find_parent_listview(w):
                                        cur = w
                                        while cur is not None:
                                            if getattr(cur, 'id', '') in ('pl_list', 'lib_list') or cur.__class__.__name__ == 'ListView':
                                                return cur
                                            cur = getattr(cur, 'parent', None)
                                        return None

                                    lv = _find_parent_listview(focused)
                                    if lv is not None:
                                        if getattr(focused, 'id', '') in ('pl_list', 'lib_list') or focused is lv:
                                            idx = getattr(focused, 'index', None)
                                            self._last_right_focus = ('listview', getattr(lv, 'id', ''), idx)
                                        else:
                                            idx = None
                                            try:
                                                for i, ch in enumerate(lv.children):
                                                    if ch is focused:
                                                        idx = i; break
                                            except Exception:
                                                idx = getattr(focused, 'index', None)
                                            self._last_right_focus = ('listview', getattr(lv, 'id', ''), idx)
                                    else:
                                        try:
                                            self._last_right_focus = ('widget', focused)
                                        except Exception:
                                            self._last_right_focus = None
                                except Exception:
                                    self._last_right_focus = None
                        except Exception:
                            logger.debug("_find_parent_listview: ignored exception", exc_info=True)
                        self.level = self.LVL_SECTIONS
                        left_col.focus(); event.stop(); return True
                    except Exception:
                        logger.debug("_find_parent_listview: ignored exception", exc_info=True)
                except Exception:
                    logger.debug("_find_parent_listview: ignored exception", exc_info=True)
        except Exception:
            logger.exception('left/right navigation failed')
        return False

    def _key_last(self, event: Key, focused) -> bool:
        """Enter, Escape and the arrows nobody else wanted."""
        if isinstance(focused, Input):
            return True
        if event.key == "enter":
            self._enter_key_at = time.monotonic()     # RowSelected of the same Enter: see core (D-12)
            focused = getattr(self, "focused", None)
            self.action_open(); event.stop(); return True

        if event.key == "escape":
            # One physical Esc = ONE action_escape_to_menu: the app binding
            # ("escape", "escape_to_menu") runs it after this handler anyway
            # (event.stop() does not prevent that). Calling it here too made
            # every "cancel something" Esc (remove a track, Multi-Add, the "/"
            # filter, an import…) cancel AND go back to the menu.
            return True

        if event.key in ("up", "down", "j", "k") and self.level == self.LVL_SECTIONS:
            event.stop()
        return False
