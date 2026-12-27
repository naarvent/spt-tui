"""Keyboard navigation, focus handling and section movement."""

from __future__ import annotations

import threading
import time

from textual.widgets import Input, Static, ListView, ListItem, DataTable
from textual.css.query import NoMatches, QueryError

try:
    import requests
except Exception:
    requests = None
try:
    import pyfiglet
except Exception:
    pyfiglet = None

from ..playback.local_player import LOCAL_START_SENTINEL
from ..config import logger
from ..i18n import t as _t
from .key_dispatch import KeyDispatchMixin
from .search_feedback import SearchFeedbackMixin
from .track_edit import TrackEditMixin
from textual.app import ScreenStackError


class NavigationMixin(TrackEditMixin, SearchFeedbackMixin, KeyDispatchMixin):
    def _new_view_token(self, kind: str, ident: str = "") -> int:
        # A destructive confirmation belongs to the view where it was armed.
        # Do not carry it into a search, another playlist, or any other view.
        if getattr(self, "_pending_remove_track", None):
            self._pending_remove_track = None
            try:
                self._clear_status_line()
            except Exception:
                logger.debug("_new_view_token: ignored exception", exc_info=True)
        self._view_counter += 1
        token = self._view_counter
        # The keys pressed after this are the user's, not the request's: a view
        # that shows up late must not take the focus from them (_user_moved_on).
        # A late reopen of the same view (_reopen_late) keeps the mark of the
        # action that asked for it.
        as_of = getattr(self, "_view_mark_as_of", None)
        self._view_input_mark = getattr(self, "_user_input_count", 0) if as_of is None else as_of

        self._right_view = (kind, ident, token, None)
        return token

    def _restamp_view(self) -> int:
        """A new token for the view on screen opened again without a new entry
        in the back stack (Esc back to it, a refresh): stamps the key mark like
        _new_view_token, so a table that comes back after a fetch knows which
        keys came after it was asked (_user_moved_on)."""
        self._view_counter += 1
        as_of = getattr(self, "_view_mark_as_of", None)
        self._view_input_mark = getattr(self, "_user_input_count", 0) if as_of is None else as_of
        return self._view_counter

    def _drop_timer(self, t) -> None:
        """Let go of a timer: paused now, stopped on the next turn. pause() alone
        left its task alive for good (F3E-6); stop() from inside the timer's own
        callback (the pulse's last tick, the queue interval) cancelled the task
        that was running it."""
        if t is None:
            return
        try:
            t.pause()
        except Exception:
            logger.debug("_drop_timer: pause failed", exc_info=True)
        stop = getattr(t, "stop", None)
        if callable(stop):
            try:
                self.call_later(stop)
            except Exception:
                logger.debug("_drop_timer: stop not scheduled", exc_info=True)

    def _is_current_view(self, kind: str, ident: str, token: int) -> bool:
        try:
            rv = getattr(self, "_right_view", None)
            if not rv: return False
            return tuple(rv[:3]) == (kind, ident, token)
        except Exception:
            return False

    def _safe_update_right(self, kind: str, ident: str, token: int, content: str):
        if self._is_current_view(kind, ident, token):
            self.right_panel.update(content)

    def _focus_section_by_idx(self, idx: int):
        # Leaving/returning to the sections cancels any running search pulse so
        # it never lingers or stacks (a fresh focus restarts it).
        self._stop_search_pulse()

        self.level = self.LVL_SECTIONS
        self.section_idx = idx % len(self.section_order)
        which = self.section_order[self.section_idx]
        self._help_focused = False
        try:
            self.query_one("#help_wrap").remove_class("-active")
        except (QueryError, ScreenStackError):
            logger.debug("_focus_section_by_idx: ignored exception", exc_info=True)
        for sec_id in ("search", "lib", "pl"):
            sec = getattr(self, f"section_{sec_id}", None)
            if sec:
                if sec_id == which: sec.add_class("-active")
                else: sec.remove_class("-active")

        try:
            self.set_focus(self.query_one("#left_col"))
        except Exception:
            logger.exception("Error setting section focus")

    def _update_section_highlight(self, which: str):
        for sec_id in ("search", "lib", "pl"):
            sec = getattr(self, f"section_{sec_id}", None)
            if not sec: continue
            if sec_id == which: sec.add_class("-active")
            else: sec.remove_class("-active")
        try:
            hw = self.query_one("#help_wrap")
            if which == "help": hw.add_class("-active")
            else: hw.remove_class("-active")
        except (QueryError, ScreenStackError):
            logger.debug("_update_section_highlight: ignored exception", exc_info=True)

    def _in_right_panel(self, widget) -> bool:
        rp = getattr(self, "right_panel", None)
        node = widget
        while node is not None:
            if node is rp:
                return True
            node = getattr(node, "parent", None)
        return False

    def _right_form_fields(self) -> list:
        """Focusable form widgets of the right panel, in screen order."""
        from textual.widgets import Button, OptionList
        rp = getattr(self, "right_panel", None)
        if rp is None:
            return []
        out = []
        for w in rp.query("*"):
            # Buttons too (e.g. "Import selected"): without them Tab left the form
            # at its last list instead of reaching the button.
            if isinstance(w, (Input, OptionList, Button)) and getattr(w, "focusable", False):
                # Settings keeps every page mounted and shows one: the hidden
                # pages' fields are not part of the form the keyboard walks.
                node, shown = w, True
                while node is not None and node is not rp:
                    if not node.display:
                        shown = False
                        break
                    node = node.parent
                if shown:
                    out.append(w)
        return out

    def _focus_adjacent_form_field(self, widget, step: int) -> bool:
        """Move focus from ``widget`` to the next (step=1) / previous (step=-1) field of the open
        right-panel form. At either end of the form it does nothing (no wrapping) and still returns
        True, so a list's arrow key is consumed instead of wrapping inside the list. Returns False
        only when ``widget`` is not a field of the form."""
        fields = self._right_form_fields()
        idx = next((i for i, w in enumerate(fields) if w is widget), None)
        if idx is None:
            return False
        j = idx + step
        if 0 <= j < len(fields):
            try:
                fields[j].focus()
            except Exception:
                logger.exception("moving focus to the adjacent form field failed")
        return True

    def on_descendant_blur(self, event) -> None:
        if getattr(event, "control", None) is getattr(self, "search_input", None) \
                and getattr(self, "_spin_timer", None) is None:
            self._search_subtitle("")

    def on_descendant_focus(self, event) -> None:
        """Remember the last widget focused inside the right panel, so focus can
        come back to the same field of a form view (Settings, Import, Rename…)
        after visiting the sidebar, Search or Help."""
        w = getattr(event, "control", None)
        if w is not None and w is getattr(self, "search_input", None) \
                and getattr(self, "_spin_timer", None) is None:
            self._search_subtitle(_t(self._SEARCH_HINT))
        # Whatever way the sidebar lists get focus (Enter, Tab, arrows, mouse), their current item
        # must look selected.
        if w is not None and w in (getattr(self, "pl_list", None), getattr(self, "lib_list", None)):
            self._ensure_list_highlight(w)
        try:
            inside = w is not None and self._in_right_panel(w)
            if inside:
                self._last_right_widget = w
            # Only the place you are in is lit: with the focus in the content, the
            # sidebar / search / help frames go dim (see `-in-content` in the app CSS)
            # and the content frame lights up; elsewhere, the other way round.
            if self.has_class("-in-content") != inside:
                self.set_class(inside, "-in-content")
        except Exception:
            logger.debug("on_descendant_focus: ignored exception", exc_info=True)

    def _focus_right_view(self) -> bool:
        """Focus the content view open on the right so it can be used again:
        its table / list first (as before), otherwise the field that last had
        focus there (forms such as Settings), otherwise its first focusable
        widget (Input, OptionList, the Help scroll…). Returns False if nothing
        focusable is open."""
        right = getattr(self, "right_panel", None)
        if right is None:
            return False

        def _go(w) -> bool:
            self.level = self.LVL_VIEW
            try:
                w.focus()
            except Exception:
                self.set_focus(w)
            return True
        try:
            for wtype in (DataTable, ListView):
                nodes = list(right.query(wtype))
                if nodes:
                    return _go(nodes[0])
            last = getattr(self, "_last_right_widget", None)
            if last is not None and getattr(last, "is_attached", False) \
                    and self._in_right_panel(last) and getattr(last, "focusable", False):
                return _go(last)
            for w in right.query("*"):
                if getattr(w, "focusable", False):
                    return _go(w)
        except Exception:
            logger.exception("_focus_right_view failed")
        return False

    def _focus_sidebar_if_view_empty(self, mark=None) -> None:
        """Deferred: the table being replaced is still mounted (and focusable) until
        the panel has refreshed."""
        try:
            self.call_after_refresh(self._focus_sidebar_if_view_empty_now, mark)
        except Exception:
            logger.debug("_focus_sidebar_if_view_empty: ignored exception", exc_info=True)

    def _focus_sidebar_if_view_empty_now(self, mark=None) -> None:
        """A view that ended as a plain message ("No Liked Songs yet", "Could not load")
        has nothing to focus. The focus used to stay on the right panel while the frame
        lit was the sidebar's, and the arrows did nothing until Left. Give the focus
        (and the level) back to the sidebar, unless the user already moved on."""
        try:
            if mark is not None and self._user_moved_on(mark):
                return
            right = getattr(self, "right_panel", None)
            if right is None or any(getattr(w, "focusable", False) for w in right.query("*")):
                return
            if isinstance(self.focused, Input):
                return                  # typing in the search box: leave it
            # (The focus can already be on the sidebar, e.g. the Playlists list, while
            # `level` still says "in the view": the arrows then did nothing.)
            self.level = self.LVL_SECTIONS
            self.query_one('#left_col').focus()
        except Exception:
            logger.debug("_focus_sidebar_if_view_empty: ignored exception", exc_info=True)

    def _focus_help_box(self):
        """Move focus to the Help box (Enter there opens Help)."""
        try:
            hb = self.query_one("#help_box", Static)
            try:
                hb.can_focus = True
            except Exception:
                logger.debug("_focus_help_box: ignored exception", exc_info=True)
            self._help_focused = True
            self.level = self.LVL_SECTIONS
            self._update_section_highlight("help")
            try:
                hb.focus()
            except Exception:
                self.set_focus(hb)
        except Exception:
            logger.exception("_focus_help_box failed")

    # Tab order across the top-level focus stops, matching the visual layout:
    # Search and Help on top, then Library and Playlists, then the open content.
    _TAB_STOPS = ("search", "help", "lib", "pl", "content")

    def _current_tab_stop(self) -> str:
        if getattr(self, "_help_focused", False):
            return "help"
        # Focus somewhere inside the right-hand content panel?
        try:
            foc = getattr(self, "focused", None)
            rp = getattr(self, "right_panel", None)
            node = foc
            while node is not None:
                if node is rp:
                    return "content"
                node = getattr(node, "parent", None)
        except Exception:
            logger.debug("_current_tab_stop: ignored exception", exc_info=True)
        if self.level in (self.LVL_SECTIONS, self.LVL_SECTION_CONTENT):
            if 0 <= self.section_idx < len(self.section_order):
                return self.section_order[self.section_idx]
        return "search"

    def _focus_tab_stop(self, stop: str) -> bool:
        """Move focus to one stop without entering a section's content. Returns
        False if the stop has nothing to focus (e.g. no content view is open)."""
        try:
            if stop == "help":
                self._focus_help_box(); return True
            if stop == "content":
                return self._focus_right_view()
            if stop in self.section_order:
                self._focus_section_by_idx(self.section_order.index(stop))
                return True
        except Exception:
            logger.exception("_focus_tab_stop(%r) failed", stop)
        return False

    def _cycle_tab(self, step: int) -> None:
        stops = self._TAB_STOPS
        try:
            i = stops.index(self._current_tab_stop())
        except ValueError:
            i = 0
        n = len(stops)
        # Walk to the next focusable stop, skipping any that can't take focus
        # (e.g. "content" when only the welcome screen is up).
        for k in range(1, n + 1):
            if self._focus_tab_stop(stops[(i + step * k) % n]):
                return

    def _is_form_input(self, focused) -> bool:
        """A field of a right-panel form other than Settings (Create playlist,
        Rename, Import…): Up/Down move between its fields (D-9). Not the "/"
        filter box of a table, the search box or the Help filter."""
        rv = getattr(self, "_right_view", None)
        return (isinstance(focused, Input)
                and not (rv and isinstance(rv, (tuple, list)) and rv[0] == "settings")
                and getattr(focused, "_filter_table", None) is None
                and focused is not getattr(self, "search_input", None)
                and focused is not getattr(self, "help_filter", None)
                and self._in_right_panel(focused))

    def action_cursor_up(self):
        try:
            focused = getattr(self, 'focused', None)
            rv = getattr(self, '_right_view', None)
            if isinstance(focused, Input) and rv and isinstance(rv, (tuple, list)) and len(rv) >= 1 and rv[0] == 'settings':
                return
            if self._is_form_input(focused):
                return          # on_key moved to the adjacent field (D-9)
            self._focus_section_by_idx((self.section_idx - 1) % len(self.section_order))
        except Exception:
            logger.exception("action_cursor_up failed")

    def action_cursor_down(self):
        try:
            focused = getattr(self, 'focused', None)
            rv = getattr(self, '_right_view', None)
            if isinstance(focused, Input) and rv and isinstance(rv, (tuple, list)) and len(rv) >= 1 and rv[0] == 'settings':
                return
            if self._is_form_input(focused):
                return          # on_key moved to the adjacent field (D-9)
            self._focus_section_by_idx((self.section_idx + 1) % len(self.section_order))
        except Exception:
            logger.exception("action_cursor_down failed")

    def action_toggle_sidebar(self) -> None:
        """Hide/show the left column, giving its 38 fixed columns to the content.

        The CSS for the collapsed state already existed and `_welcome_dims` read
        the class, but nothing ever set it, so the sidebar could not be hidden.
        """
        try:
            grid = self.query_one("#grid")
            left = self.query_one("#left_col")
        except NoMatches:
            return
        collapsed = not grid.has_class("left-collapsed")
        grid.set_class(collapsed, "left-collapsed")
        left.set_class(collapsed, "left-collapsed")
        if collapsed:
            # Focus cannot stay on a hidden widget.
            try:
                self._focus_right_view()
            except Exception:
                logger.debug("focusing the content panel after collapsing failed")
        self._notify(_t("[b]Sidebar hidden:[/b] press again to show it") if collapsed
                     else _t("[b]Sidebar shown[/b]"))
        if getattr(self, "_welcome_on", False):
            # The welcome art is sized to the panel, so re-render it at the new
            # width; tables re-fit themselves from ContentPanel.on_resize.
            try:
                self.call_after_refresh(self._paint_welcome)
            except Exception:
                logger.debug("repainting the welcome after collapsing failed")

    def _esc_cancel_pending(self) -> bool:
        """Cancel the innermost pending thing (in this order) and return True,
        or return False when there is nothing to cancel."""
        # A search still running: cancel it (the bar must not stay on "searching…").
        if self._search_in_flight():
            self._cancel_search()
            return True
        # Settings: Esc inside a page goes back to the category list first.
        try:
            if self._settings_back_to_nav():
                return True
        except Exception:
            logger.exception("settings: back to the categories failed")
        # The "/" filter on the content table.
        try:
            closer = getattr(self, "_close_view_filter", None)
            if callable(closer) and closer():
                return True
        except Exception:
            logger.exception("clearing the view filter failed")
        # The "/" filter of the Help view.
        try:
            if self._close_help_filter():
                return True
        except Exception:
            logger.exception("clearing the help filter failed")
        # Ctrl+D on a sidebar playlist: "type the name" / "are you sure (y/N)".
        if getattr(self, "_pending_delete_playlist", None):
            for attr in ("confirm_delete_input", "confirm_delete_confirm_input"):
                w = getattr(self, attr, None)
                if w is not None:
                    try: w.remove()
                    except Exception: logger.debug("_esc_cancel_pending: ignored exception", exc_info=True)
                    try: delattr(self, attr)
                    except Exception: logger.debug("_esc_cancel_pending: ignored exception", exc_info=True)
            try: del self._pending_delete_playlist
            except Exception: logger.debug("_esc_cancel_pending: ignored exception", exc_info=True)
            self._notify(_t("[b]Deletion cancelled.[/b]"))
            return True
        return False

    def action_escape_to_menu(self) -> None:
        # A running import / upload is NOT cancelled by Esc (it won over the menus and stopped imports
        # by accident): it has its own key, Ctrl+X (``action_cancel_job``).
        # Escape backs out of an armed removal instead of leaving the view.
        if getattr(self, "_pending_remove_track", None):
            self._cancel_remove_track()
            return
        # Every Esc that cancels something stays where it is; only an Esc with
        # nothing left to cancel goes back to the menu (the next one).
        if self._esc_cancel_pending():
            return
        self._go_to_menu()

    # -- the automatic return to the menu that ends a change ---------------- #
    def _note_change_started(self, what: str) -> None:
        """A change that will take the user back to the menu when it finishes
        (create / rename / delete a playlist, a provider switch) was just asked."""
        marks = self.__dict__.setdefault("_change_input_marks", {})
        marks[what] = getattr(self, "_user_input_count", 0)

    def _menu_after_change(self, what: str) -> None:
        """``_go_to_menu`` for a change that has just finished. If the user has
        pressed a key or clicked since asking for it, they are already somewhere
        else: the panel goes back to the menu but the focus and the cursor stay
        where they put them (reported 2026-11-25: Esc, walk the Library, and the
        late return threw the cursor back)."""
        mark = (self.__dict__.get("_change_input_marks") or {}).pop(what, None)
        if mark is None or getattr(self, "_user_input_count", 0) == mark:
            self._go_to_menu()
            return
        focused = self.focused
        sidebar = [getattr(self, n, None) for n in ("lib_list", "pl_list", "search_input")]
        sidebar += list(self.query("#left_col, #help_box"))
        if focused is None or focused not in sidebar:
            self._go_to_menu()
            return
        section, level = self.section_idx, self.level
        help_on_box = bool(getattr(self, "_help_focused", False))
        cursors = [(lv, lv.index) for lv in (getattr(self, "lib_list", None), getattr(self, "pl_list", None))
                   if lv is not None]
        self._go_to_menu()
        try:
            if level == self.LVL_VIEW:      # left over from the view that is gone
                level = self.LVL_SECTION_CONTENT if focused in sidebar[:3] else self.LVL_SECTIONS
            self.section_idx, self.level = section, level
            self._help_focused = help_on_box
            for lv, index in cursors:
                if index is not None and index < len(lv.children):
                    lv.index = index
                    self._ensure_list_highlight(lv)
            self._update_section_highlight("help" if help_on_box else self.section_order[section])
            self.set_focus(focused)
        except Exception:
            logger.debug("cursor not restored after a change", exc_info=True)

    # -- the late focus of a view that took its time ------------------------- #
    def _focus_in_right(self, widget=None) -> bool:
        """Whether ``widget`` (default: the focused one) is inside the right panel."""
        w = self.focused if widget is None else widget
        right = getattr(self, "right_panel", None)
        if w is None or right is None:
            return False
        return w is right or right in w.ancestors

    def _user_moved_on(self, mark=None) -> bool:
        """True when the user pressed a key or clicked since ``mark`` (default:
        the request of the view on screen, _new_view_token) and the focus is now
        outside the right panel: a view, a reload or a remount that lands now
        must not take the focus, the level or the cursor away from where they
        went (reported 2026-11-25). Without keys since, or with the focus still in
        the right panel, the late view behaves as before."""
        if mark is None:
            mark = getattr(self, "_view_input_mark", None)
        if mark is None or getattr(self, "_user_input_count", 0) == mark:
            return False
        return self.focused is not None and not self._focus_in_right()

    def _view_focus_guard(self):
        """For a view being rendered now whose widget gets the focus later (after
        its mount): returns ``may_focus()``. Decided now (the focused table being
        replaced is still there; once it is removed Textual moves the focus
        elsewhere by itself) and checked again when it runs, against the keys
        pressed after this call."""
        moved = self._user_moved_on()
        mark = getattr(self, "_user_input_count", 0)
        return lambda: not moved and not self._user_moved_on(mark)

    def _new_view_token_as_of(self, mark, kind: str, ident: str = "") -> int:
        """_new_view_token for a view asked at ``mark`` that is created only
        when its data arrives (a search): keys pressed meanwhile still count."""
        prev = getattr(self, "_view_mark_as_of", None)
        self._view_mark_as_of = mark
        try:
            return self._new_view_token(kind, ident)
        finally:
            self._view_mark_as_of = prev

    def _input_mark(self) -> int:
        """The key/click count now: taken when an action that ends late starts."""
        return int(getattr(self, "_user_input_count", 0))

    def _reopen_late(self, mark: int, reopen) -> None:
        """Run ``reopen`` (the same view opened again to show a change that has
        just finished: a track removed, an artist unfollowed…) as if asked at
        ``mark``. If the user pressed keys since, the new view does not take the
        focus from outside the right panel (its token keeps ``mark``) and its
        table opens on the row the cursor is on now, not on the first one.
        Without keys since, exactly as before."""
        row = None
        as_of = mark
        if self._input_mark() != mark:
            focused = self.focused
            table = focused if self._focus_in_right(focused) else None
            if table is None:
                try:
                    table = next(iter(self.right_panel.query("DataTable")), None)
                except Exception:
                    table = None
            if isinstance(getattr(table, "cursor_row", None), int):
                row = table.cursor_row
            if self._focus_in_right(focused):
                # Still in the view: those keys moved inside it, and the focus
                # comes back to the new table unless more keys take it away
                # while it loads (the old table's removal moves it by itself).
                as_of = self._input_mark()
        prev = getattr(self, "_view_mark_as_of", None)
        self._view_mark_as_of = as_of
        try:
            reopen()
        finally:
            self._view_mark_as_of = prev
        rv = getattr(self, "_right_view", None)
        if row is not None and isinstance(rv, tuple) and len(rv) >= 3:
            self._keep_cursor_row = (rv[2], row)

    def _restore_kept_cursor(self, table) -> None:
        """After a _reopen_late view mounts its table: back to the kept row."""
        kept = getattr(self, "_keep_cursor_row", None)
        rv = getattr(self, "_right_view", None)
        if not kept or not isinstance(rv, tuple) or len(rv) < 3 or rv[2] != kept[0]:
            return
        self._keep_cursor_row = None
        try:
            n = int(getattr(table, "row_count", 0) or 0)
            if n:
                table.move_cursor(row=min(kept[1], n - 1), animate=False)
        except Exception:
            logger.debug("_restore_kept_cursor failed", exc_info=True)

    def _go_to_menu(self) -> None:
        """Back to the menu with no Esc cancel chain: for programmatic callers
        (closing Help/Devices/lyrics, finishing a rename…) that must neither
        stop the pending state of another view nor cancel a running import."""
        try:
            self.right_panel.remove_class("lyrics-mode")
        except Exception: logger.debug("_go_to_menu: ignored exception", exc_info=True)
        self._clear_right()
        self._paint_welcome()   # size-appropriate welcome (responsive)
        # Back at the menu there is no active right-hand view: invalidate the
        # view token so any in-flight loader (library, playlist, search) sees it
        # is no longer current and does not paint its table over the menu.
        self._right_view = None
        try:
            if self.spotify.has_cached_token():
                threading.Thread(target=self._load_playlists_if_stale, daemon=True).start()
        except Exception:
            logger.exception("Could not start playlist loader when returning to menu")

        for attr in ("_devices_interval",):
            it = getattr(self, attr, None)
            if it:
                try: self._drop_timer(it)
                except Exception: logger.debug("_go_to_menu: ignored exception", exc_info=True)
                setattr(self, attr, None)
        try:
            if getattr(self, '_queue_interval', None):
                try: self._drop_timer(self._queue_interval)
                except Exception: logger.debug("_go_to_menu: ignored exception", exc_info=True)
                self._queue_interval = None
        except Exception:
            logger.debug("_go_to_menu: ignored exception", exc_info=True)

        # Full, idempotent lyrics teardown (also stops the 0.4s tick, which the
        # old ad-hoc cleanup here missed — it paused a never-set _lyrics_timer).
        self._leave_lyrics_mode()
        self._stop_search_pulse()

        try:
            if hasattr(self, "lib_list") and self.lib_list is not None:
                self.lib_list.index = None; self.lib_list.blur()
            if hasattr(self, "pl_list") and self.pl_list is not None:
                self.pl_list.index = None; self.pl_list.blur()
        except Exception: logger.debug("_go_to_menu: ignored exception", exc_info=True)
        # A pending big-container add confirmation is abandoned by leaving.
        try:
            self._pending_container_add = None
        except Exception:
            logger.debug("_go_to_menu: ignored exception", exc_info=True)
        try:
            if getattr(self, 'confirm_delete_input', None):
                try: del self.confirm_delete_input
                except Exception: logger.debug("_go_to_menu: ignored exception", exc_info=True)
            try: del self._pending_delete_playlist
            except Exception: logger.debug("_go_to_menu: ignored exception", exc_info=True)
            try:
                if getattr(self, 'confirm_delete_confirm_input', None):
                    try: del self.confirm_delete_confirm_input
                    except Exception: logger.debug("_go_to_menu: ignored exception", exc_info=True)
            except Exception:
                logger.debug("_go_to_menu: ignored exception", exc_info=True)
        except Exception:
            logger.debug("_go_to_menu: ignored exception", exc_info=True)
        try:
            self.level = self.LVL_SECTIONS
            self.section_idx = 0
            self._update_section_highlight(self.section_order[self.section_idx])
            left_col = self.query_one("#left_col"); self.set_focus(left_col)
        except Exception:
            try: self.set_focus(getattr(self, 'search_input', None))
            except Exception: logger.debug("_go_to_menu: ignored exception", exc_info=True)
        try:
            if getattr(self, '_help_on', False):
                self._help_on = False
        except Exception:
            logger.debug("_go_to_menu: ignored exception", exc_info=True)

    def action_focus_search(self) -> None:
        # "/" on a content table (open playlist, album, Liked Songs, search
        # results…) filters the rows already loaded instead of starting a new
        # search. Anywhere else it is still "go to Search".
        try:
            if self._open_help_filter():
                return
        except Exception:
            logger.exception("opening the help filter failed")
        try:
            focused = getattr(self, "focused", None)
            if getattr(focused, "_filter_table", None) is not None:
                return  # already typing in the filter box
            opener = getattr(self, "_open_view_filter", None)
            if isinstance(focused, DataTable) and callable(opener) \
                    and self._filterable_table(focused) is not None:
                if opener(focused):
                    return
        except Exception:
            logger.exception("opening the view filter failed")
        try:

            try:

                idx = self.section_order.index("search") if hasattr(self, 'section_order') else 0
            except Exception:
                idx = 0
            try:
                self._focus_section_by_idx(idx)

                self._enter_section()
            except Exception:
                try: self.search_input.focus()
                except Exception: logger.debug("action_focus_search: ignored exception", exc_info=True)

            self._search_capture_next = True
            self._search_capture_at = time.monotonic()
            self._start_search_pulse()
            return
        except Exception:
            logger.exception("action_focus_search failed")

    def _get_cursor_row(self, table: DataTable):
        """Model index of the highlighted row.

        Without a "/" filter the display row IS the model index. With one, only
        the matching rows are on screen (``table._filter_rows`` lists their
        model indices), so the display row is translated back: every caller
        (Enter, f, Ctrl+D, Multi-Add, sort) keeps addressing the real track."""
        row = getattr(table, "cursor_row", None)
        if row is None:
            coord = getattr(table, "cursor_coordinate", None)
            if coord is not None and hasattr(coord, "row"):
                row = coord.row
        if row is None:
            return None
        vis = getattr(table, "_filter_rows", None)
        if vis is not None:
            try:
                r = int(row)
            except Exception:
                return None
            return vis[r] if 0 <= r < len(vis) else None
        return row

    def action_open(self):
        if getattr(self, "_help_focused", False):
            self._help_focused = False
            try:
                self.query_one("#help_wrap").remove_class("-active")
            except (QueryError, ScreenStackError):
                logger.debug("action_open: ignored exception", exc_info=True)
            self.action_help(); return
        if self.level == self.LVL_SECTIONS:
            self._enter_section(); return
        focused = self.focused
        which = self.section_order[self.section_idx]
        # The Visualizer has no focusable widget: opened from the sidebar it leaves the focus in the
        # list but sets LVL_VIEW, and Enter did nothing. With it open, a focused sidebar list opens
        # its item whatever self.level says.
        in_sidebar_list = (getattr(self, "_vis_on", False) and isinstance(focused, ListView)
                           and focused.id in ("lib_list", "pl_list"))
        if self.level == self.LVL_SECTION_CONTENT or in_sidebar_list:
            if in_sidebar_list:
                which = "lib" if focused.id == "lib_list" else "pl"
            if which == "search" and self.level == self.LVL_SECTION_CONTENT:
                self.search_input.focus(); return
            if which == "lib" and isinstance(focused, ListView) and focused.id == "lib_list" and focused.index is not None:
                li: ListItem = focused.children[focused.index]
                name = (getattr(li, "data", {}) or {}).get("name", "")
                self._sidebar_opened = (focused.id, focused.index, time.monotonic())
                self._open_library_item(name)
                return
            if which == "pl" and isinstance(focused, ListView) and focused.id == "pl_list" and focused.index is not None:
                li: ListItem = focused.children[focused.index]
                pdata = getattr(li, "data", {})
                if pdata.get("type") == "playlist":
                    self._sidebar_opened = (focused.id, focused.index, time.monotonic())
                    self._open_playlist_table(pdata); return
        if isinstance(focused, DataTable):
            fid = getattr(focused, "id", "")
            if fid == "tracks_table" and hasattr(focused, "row_to_uri"):
                row = self._get_cursor_row(focused)
                if row is not None: self._play_row(row, focused)
            elif fid == "queue_table":
                row = self._get_cursor_row(focused)
                if row is not None: self._play_queue_row(row, focused)
            elif fid in ("search_table", "songs_table", "artists_table",
                         "albums_table", "playlists_table") and hasattr(focused, "row_to_type"):
                row = self._get_cursor_row(focused)
                if row is None: return
                rtype = focused.row_to_type.get(row)
                if rtype == "track":

                    self._play_row(row, focused); return
                if rtype == "playlist":
                    obj = focused.row_to_obj.get(row)
                    if obj: self._open_playlist_table(obj); return
                if rtype == "album":
                    obj = focused.row_to_obj.get(row)
                    if obj: self._open_album_table(obj); return
                if rtype == "single":

                    obj = focused.row_to_obj.get(row)
                    if obj:
                        self._open_album_table(obj); return

                    uri = getattr(focused, 'row_to_uri', {}).get(row)
                    if uri and ('track' in (uri or '')):
                        self._play_row(row, focused); return
                if rtype == "artist":
                    obj = focused.row_to_obj.get(row)
                    if obj: self._open_artist_table(obj); return
                if rtype == "genre":
                    obj = focused.row_to_obj.get(row)
                    if obj: self._open_server_genre(obj.get("name")); return
                if rtype == "episode":
                    self._play_row(row, focused); return
                if rtype == "podcast":
                    obj = focused.row_to_obj.get(row)
                    if obj: self._open_podcast_table(obj); return
            elif fid == "devices_table" and hasattr(focused, "row_to_device"):
                row = self._get_cursor_row(focused)
                if row is not None:
                    dev_id = focused.row_to_device.get(row)
                    if dev_id:
                        # Same route as RowSelected (debounced there): it knows the
                        # local player's "(start)" row. Transferring that sentinel id
                        # straight to Spotify was the "404 Device not found".
                        self._select_device(dev_id)
                        if dev_id != LOCAL_START_SENTINEL:      # that one may open a card: stay in Devices
                            self._back_one_level()

    @staticmethod
    def _ensure_list_highlight(lv) -> None:
        """Paint the highlight of the list's current item. A ListView whose index was already 0 when
        its items were added (the first Playlists entry) never got the `-highlight` class, because
        Textual only applies it when the index CHANGES: the first entry looked unselected until you
        moved down and back up."""
        try:
            idx = lv.index
            kids = list(lv.children)
            if idx is None or not (0 <= idx < len(kids)):
                return
            for i, c in enumerate(kids):
                if hasattr(c, "highlighted"):
                    c.highlighted = (i == idx)
        except Exception:
            logger.exception("_ensure_list_highlight failed")

    def _enter_section(self):
        which = self.section_order[self.section_idx]
        self.level = self.LVL_SECTION_CONTENT
        if which == "search":
            self.search_input.focus()
        elif which == "lib":
            if self.lib_list.index is None and self.lib_list.children:
                self.lib_list.index = 0          # highlight only, no Selected (D-3)
            self._ensure_list_highlight(self.lib_list)
            self.lib_list.focus()
        elif which == "pl":
            if self.pl_list.index is None and self.pl_list.children:
                self.pl_list.index = 0          # highlight only, no Selected (D-3)
            self._ensure_list_highlight(self.pl_list)
            self.pl_list.focus()

    def _back_one_level(self):
        # Leaving any view via "back" must stop the devices poller if it was
        # running (e.g. the post-transfer exit path). Idempotent no-op otherwise.
        self._stop_devices_interval()

        if self.level == self.LVL_VIEW:
            # Enter on a device runs here twice (action_open and RowSelected):
            # the second call, right after, must not climb one more level.
            now = time.monotonic()
            if now - getattr(self, "_back_one_level_at", 0.0) < 0.5:
                return
            self._back_one_level_at = now
            # The table is removed, the view token cleared and the menu painted
            # (update(WELCOME) alone left the Devices table on screen, D-4).
            idx = self.section_idx
            self._go_to_menu()
            self.section_idx = idx
            self.level = self.LVL_SECTION_CONTENT
            which = self.section_order[self.section_idx]
            try:
                self._update_section_highlight(which)
            except Exception:
                logger.debug("_back_one_level: highlight", exc_info=True)
            if which == "search": self.search_input.focus()
            elif which == "lib": self._ensure_list_highlight(self.lib_list); self.lib_list.focus()
            else: self._ensure_list_highlight(self.pl_list); self.pl_list.focus()
            return
        if self.level == self.LVL_SECTION_CONTENT:
            if time.monotonic() - getattr(self, "_back_one_level_at", 0.0) < 0.5:
                return
            self._focus_section_by_idx(self.section_idx)
            try: self.query_one("#left_col").focus()
            except Exception: self.focus()
            return
        self._focus_section_by_idx(self.section_idx)
