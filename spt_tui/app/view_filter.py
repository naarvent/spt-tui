"""The '/' filter over the rows already loaded in a table: matching, repaint debounce, open/leave/close."""

from __future__ import annotations

import unicodedata
from typing import List, Optional
from textual.widgets import DataTable
from ..ui.keymap import esc as rich_escape  # Textual-safe: escapes every "[" (A5/C5)
from ..config import logger
from ..i18n import t as _t


class ViewFilterMixin:
    """View filter over track/search/queue/devices tables (part of TablesMixin)."""

    # --- "/" filter over the rows already loaded ---------------------------- #
    # Row keys and every row_to_* map stay keyed by the MODEL index; the filter
    # only decides which of those rows are added to the DataTable. The display
    # row -> model index translation lives in _get_cursor_row (navigation.py),
    # so Enter, f, Ctrl+D, Multi-Add… keep addressing the real track and a
    # filtered row plays from its real position in the playlist/album.
    FILTERABLE_TABLES = ("tracks_table", "search_table", "queue_table", "devices_table")
    # Typing repaints after this pause, not on every key (a long playlist
    # re-adds thousands of rows per repaint).
    FILTER_DEBOUNCE_S = 0.12

    @staticmethod
    def _fold_text(s) -> str:
        """Lower-case, accent-free text for matching ("Beyoncé" ~ "beyonce")."""
        s = unicodedata.normalize("NFKD", str(s or ""))
        return "".join(ch for ch in s if not unicodedata.combining(ch)).casefold()

    @classmethod
    def _filter_tokens(cls, query) -> List[str]:
        return cls._fold_text(query).split()

    @classmethod
    def _row_matches_filter(cls, row, tokens) -> bool:
        """Every word of the filter appears in the row's title, artist or album."""
        if not tokens:
            return True
        if not isinstance(row, dict):
            return False
        hay = cls._fold_text(" ".join(str(row.get(k) or "") for k in ("title", "artist", "album")))
        return all(t in hay for t in tokens)

    def _visible_indices(self, table, rows) -> Optional[List[int]]:
        """Model indices that pass the table's filter, or None when unfiltered."""
        tokens = self._filter_tokens(getattr(table, "_filter_query", "") or "")
        if not tokens:
            return None
        return [i for i, r in enumerate(rows or []) if self._row_matches_filter(r, tokens)]

    def _model_to_display_row(self, table, model_idx) -> Optional[int]:
        """Where model row ``model_idx`` sits on screen (None if filtered out)."""
        vis = getattr(table, "_filter_rows", None)
        if vis is None:
            return model_idx
        try:
            return vis.index(model_idx)
        except ValueError:
            return None

    def _filterable_table(self, widget=None):
        """The content table "/" filters: the focused one, else the one on screen."""
        w = widget if widget is not None else getattr(self, "focused", None)
        if isinstance(w, DataTable) and getattr(w, "id", "") in self.FILTERABLE_TABLES \
                and hasattr(w, "_model_rows"):
            return w
        if isinstance(w, DataTable):
            return None
        for tid in self.FILTERABLE_TABLES:
            try:
                t = self.query_one(f"#{tid}", DataTable)
            except Exception:
                continue
            if hasattr(t, "_model_rows") and getattr(t, "parent", None) is getattr(self, "right_panel", None):
                return t
        return None

    def _filter_input_for(self, table):
        inp = getattr(table, "_filter_input", None)
        if inp is not None and getattr(inp, "parent", None) is not None:
            return inp
        return None

    def _open_view_filter(self, table=None) -> bool:
        """`/` on a content table: show (or re-focus) its filter box."""
        table = table if table is not None else self._filterable_table()
        if table is None:
            return False
        from ..ui.widgets import ViewFilterInput
        inp = self._filter_input_for(table)
        if inp is None:
            inp = ViewFilterInput(placeholder=_t("Filter loaded rows (title, artist, album)  ·  "
                                              "Enter/↓ keep  ·  Esc clear"),
                                  classes="view-filter")
            inp._filter_table = table
            table._filter_input = inp
            parent = getattr(table, "parent", None)
            if parent is None:
                return False
            try:
                parent.mount(inp, before=table)
            except Exception:
                logger.exception("mounting the view filter failed")
                return False
            inp.value = getattr(table, "_filter_query", "") or ""
        try:
            inp.focus()
        except Exception:
            logger.debug("_open_view_filter: ignored exception", exc_info=True)
        self._notify(_t("[b]Filter:[/b] type to narrow the loaded rows. Enter/↓ back to the list, Esc clears."))
        return True

    def _schedule_view_filter(self, inp, value: str) -> None:
        """Input.Changed on the filter box: repaint after a short pause."""
        table = getattr(inp, "_filter_table", None)
        if table is None:
            return
        old = getattr(self, "_filter_timer", None)
        if old is not None:
            try: old.stop()
            except Exception: logger.debug("_schedule_view_filter: ignored exception", exc_info=True)
        self._filter_timer = self.set_timer(
            self.FILTER_DEBOUNCE_S, lambda: self._apply_view_filter(table, value))

    def _apply_view_filter(self, table, query: str, *, announce: bool = True) -> None:
        """Set the filter text of ``table`` and repaint only the matching rows."""
        self._filter_timer = None
        query = (query or "").strip()
        if (getattr(table, "_filter_query", "") or "") == query and \
                getattr(table, "_filter_applied", False):
            return
        table._filter_query = query
        table._filter_applied = True
        self._repaint_rows_from_model(table)
        try:
            if table.row_count:
                col = int(getattr(getattr(table, "cursor_coordinate", None), "column", 0) or 0)
                table.move_cursor(row=0, column=col, animate=False, scroll=True)
        except Exception:
            logger.debug("_apply_view_filter: ignored exception", exc_info=True)
        self._refresh_table_title(table)
        if announce and query:
            shown = len(getattr(table, "_filter_rows", None) or [])
            total = len(getattr(table, "_model_rows", None) or [])
            if shown == 0:
                self._notify(_t("[b]Filter:[/b] no loaded row matches “{}”.", rich_escape(query)), warn=True)
            else:
                self._notify(_t("[b]Filter:[/b] {} of {} rows.", shown, total))

    def _filter_hint(self, table) -> str:
        # Plain text: the border title is parsed as markup, so "[/ …]" would be
        # read as a closing tag and swallow the hint.
        query = getattr(table, "_filter_query", "") or ""
        vis = getattr(table, "_filter_rows", None)
        if not query or vis is None:
            return ""
        total = len(getattr(table, "_model_rows", None) or [])
        return _t("   · filter “{}”: {} of {}", rich_escape(query), len(vis), total)

    def _leave_view_filter(self) -> None:
        """Enter/↓ in the filter box: apply now and go back to the table."""
        inp = self.focused
        table = getattr(inp, "_filter_table", None)
        if table is None:
            return
        old = getattr(self, "_filter_timer", None)
        if old is not None:
            try: old.stop()
            except Exception: logger.debug("_leave_view_filter: ignored exception", exc_info=True)
        value = getattr(inp, "value", "") or ""
        self._apply_view_filter(table, value, announce=False)
        if not value.strip():
            self._close_view_filter(table)
            return
        try:
            table.focus()
        except Exception:
            logger.debug("_leave_view_filter: ignored exception", exc_info=True)

    def _close_view_filter(self, table=None) -> bool:
        """Esc: drop the filter, remove its box and show every row again.

        Returns False when there was nothing to clear, so Esc keeps its usual
        meaning (back to the menu)."""
        if table is None:
            w = getattr(self, "focused", None)
            table = getattr(w, "_filter_table", None) or self._filterable_table(w)
        if table is None:
            return False
        inp = self._filter_input_for(table)
        had = bool(getattr(table, "_filter_query", "")) or inp is not None
        if not had:
            return False
        old = getattr(self, "_filter_timer", None)
        if old is not None:
            try: old.stop()
            except Exception: logger.debug("_close_view_filter: ignored exception", exc_info=True)
            self._filter_timer = None
        # Keep the highlighted track highlighted once every row is back.
        cur_model = None
        try:
            cur_model = self._get_cursor_row(table)
        except Exception:
            cur_model = None
        table._filter_query = ""
        table._filter_applied = False
        table._filter_input = None
        if inp is not None:
            try: inp.remove()
            except Exception: logger.debug("_close_view_filter: ignored exception", exc_info=True)
        self._repaint_rows_from_model(table)
        if cur_model is not None:
            try:
                col = int(getattr(getattr(table, "cursor_coordinate", None), "column", 0) or 0)
                table.move_cursor(row=int(cur_model), column=col, animate=False, scroll=True)
            except Exception:
                logger.debug("_close_view_filter: ignored exception", exc_info=True)
        self._refresh_table_title(table)
        try:
            table.focus()
        except Exception:
            logger.debug("_close_view_filter: ignored exception", exc_info=True)
        self._notify(_t("[b]Filter cleared.[/b]"))
        return True
