"""Column catalogue and responsive widths: which columns fit the panel, how they share the width, and rebuilding them on resize."""

from __future__ import annotations

from typing import List, Optional
from textual.widgets import DataTable
from ..ui.widgets import WrapTable
from rich.text import Text
from ..config import logger
from ..i18n import t as _t
from ..ui.keymap import esc


class TableColumnsMixin:
    """Column fitting and table creation at full width (part of TablesMixin)."""

    # --- Column catalogue -------------------------------------------------- #
    # One definition per column, shared by every table (tracks, search, queue,
    # devices), keyed by field name rather than by position.

    # Identity columns: their content has a known size, so they never stretch.
    _FIXED_W = {"dl": 1, "heart": 3, "saved": 3, "num": 3, "mark": 3, "type": 7,
                "dur": 9, "added": 12, "device_type": 14}
    # Everything else splits what is left. Title carries the most weight.
    _FLEX_WEIGHT = {"title": 1.4}
    _FLEX_DEFAULT_WEIGHT = 1.0
    # Narrower than this a column shows nothing useful, so the fitter drops a
    # column instead of squeezing them all.
    _FLEX_MIN = {"title": 16, "artist": 12, "album": 12, "source": 12}
    _FLEX_DEFAULT_MIN = 10
    # Which columns may be dropped on a narrow terminal, least useful first.
    # Anything absent here (heart, Title, Duration, Type) always survives.
    # The 1-cell download column goes first: on a very narrow terminal a
    # title is worth more than the ↓ mark.
    _DROP_ORDER = ("dl", "source", "added", "album", "artist")

    def _panel_width(self) -> int:
        """Width available to a content table (the right panel's content area)."""
        right = getattr(self, "right_panel", None)
        w = 0
        if right is not None:
            cs = getattr(right, "content_size", None)
            if cs is not None:
                w = int(getattr(cs, "width", 0) or 0)
            if not w:
                sz = getattr(right, "size", None)
                if sz is not None:
                    w = int(getattr(sz, "width", 0) or 0)
        if not w:
            try:
                w = int(self.size.width or 80)
            except Exception:
                w = 80
        return w

    # Chrome around the columns: the round border (2) plus room for the vertical
    # scrollbar (1: SCROLLBAR_CSS in app/__init__.py), so a list growing past the
    # viewport never pushes a horizontal one into view. The search-grid panels are
    # borderless and pass their own value.
    _CHROME = 3
    _CHROME_BORDERLESS = 1

    def _fit_columns(self, fields: List[str], col_labels: List[str],
                     panel_w: int | None = None, chrome: int | None = None):
        """Fit a column set to the panel: drop what no longer fits, then hand
        every remaining cell to the flexible columns.

        Returns ``(kept_fields, kept_labels, widths)`` with
        ``sum(widths) == panel_w - overhead``, so the table always reaches the
        right edge — no gap, and never a horizontal scrollbar.
        """
        panel_w = int(panel_w if panel_w else self._panel_width())
        chrome = self._CHROME if chrome is None else int(chrome)
        keep = list(fields)
        keep_labels = list(col_labels)
        while True:
            # A DataTable renders each column as width + 2*cell_padding
            # (cell_padding defaults to 1), on top of the widget's own chrome.
            avail = max(12, panel_w - (chrome + 2 * len(keep)))
            fixed_total = sum(self._FIXED_W[f] for f in keep if f in self._FIXED_W)
            flex = [f for f in keep if f not in self._FIXED_W]
            rem = avail - fixed_total
            need = sum(self._FLEX_MIN.get(f, self._FLEX_DEFAULT_MIN) for f in flex)
            if flex and rem < need and len(keep) > 2:
                drop = next((f for f in self._DROP_ORDER if f in keep), None)
                if drop is not None:
                    i = keep.index(drop)
                    keep.pop(i); keep_labels.pop(i)
                    continue
            break
        return keep, keep_labels, self._spread_widths(keep, flex, avail, rem)

    def _spread_widths(self, keep: List[str], flex: List[str], avail: int, rem: int) -> List[int]:
        """Give each flexible column its minimum, then split the rest by weight.
        The rounding remainder goes to the heaviest column so the widths add up
        to `avail` exactly."""
        widths = [self._FIXED_W.get(f, 0) for f in keep]
        if not flex:
            return widths
        rem = max(0, rem)
        bases = [self._FLEX_MIN.get(f, self._FLEX_DEFAULT_MIN) for f in flex]
        base_total = sum(bases)
        if rem < base_total and base_total:
            # Nothing left to drop and still no room (a terminal narrower than
            # the app really supports): scale the minimums down. Overflowing
            # would show a horizontal scrollbar, which is worse than a cramped
            # column.
            scale = rem / float(base_total)
            bases = [max(1, int(b * scale)) for b in bases]
            while sum(bases) > rem and max(bases) > 1:
                bases[bases.index(max(bases))] -= 1
            base_total = sum(bases)
        extra = max(0, rem - base_total)
        wts = [self._FLEX_WEIGHT.get(f, self._FLEX_DEFAULT_WEIGHT) for f in flex]
        total_w = sum(wts) or 1.0
        share = [int(extra * (wt / total_w)) for wt in wts]
        share[wts.index(max(wts))] += extra - sum(share)
        for f, b, s in zip(flex, bases, share):
            widths[keep.index(f)] = b + s
        return widths

    def _hidden_columns_hint(self, table: DataTable) -> str:
        """' +Album, Added' for the columns the narrow fit dropped, else ''.

        Without it a column simply vanishes on a narrow terminal and there is no
        way to tell it ever existed."""
        spec = getattr(table, "_width_spec", None)
        if not spec or len(spec) != 2:
            return ""
        col_labels, fields = spec
        kept = set(getattr(table, "_fit_fields", []) or [])
        # The 1-cell download column is the first to go and says nothing as a
        # hint ("hidden: ↓"), so it is left out of it.
        hidden = [lbl for lbl, f in zip(col_labels, fields) if f not in kept and f != "dl"]
        return _t("   (hidden: {})", ', '.join(hidden)) if hidden else ""

    def _refresh_table_title(self, table: DataTable) -> None:
        """Put the view's title on #right's frame, plus the hidden-column hint.
        Re-run whenever the fit changes so the hint follows the terminal size."""
        title = getattr(table, "_view_title", None)
        if title is None:
            return
        try:
            # The plain title is escaped again: "Workout [Live]" was read as markup (F3E-1).
            self.right_panel.border_title = (esc(self._content_title(title))
                                             + self._hidden_columns_hint(table)
                                             + self._filter_hint(table))
        except Exception:
            logger.debug("refreshing the table title failed")

    DL_LABEL = "↓"

    def _heart_col(self, table) -> int:
        """Index of the heart / saved column among the columns on screen."""
        attr = getattr(table, "_fields_attr", None)
        fields = getattr(table, attr, None) if attr else None
        fields = fields or getattr(table, "_fit_fields", None) or []
        for name in ("heart", "saved"):
            if name in fields:
                return fields.index(name)
        return int(getattr(table, "_col_heart", 0) or 0)

    def _apply_columns(self, table: DataTable, keep_labels: List[str], widths: List[int]) -> None:
        # The download column's header is dimmed when the provider cannot
        # download (the column stays, the action explains why on the status line).
        can_dl = True
        try:
            can_dl = bool(self._cap("can_download"))
        except Exception:
            logger.debug("_apply_columns: ignored exception", exc_info=True)
        # Same for the heart when the provider has no likes: dimmed, and its
        # cells stay empty (no lookups) instead of reading as "not liked".
        can_like = True
        try:
            can_like = bool(self._cap("can_like"))
        except Exception:
            logger.debug("_apply_columns: ignored exception", exc_info=True)
        keep_labels = [Text(lbl, style=("bold cyan" if can_dl else "#555555")) if lbl == self.DL_LABEL
                       else (Text(lbl, style="#555555") if lbl == "♥" and not can_like else lbl)
                       for lbl in keep_labels]
        for lbl, wd in zip(keep_labels, widths):
            try:
                table.add_column(lbl, width=int(wd))
            except Exception:
                try: table.add_column(lbl)
                except Exception: logger.debug("_apply_columns: ignored exception", exc_info=True)

    def _refit_after_mount(self, table: DataTable) -> None:
        """Re-fit a freshly mounted table once the layout has settled.

        The right panel's content_size still holds its pre-mount value while the
        table is being built (mounting it also drops the panel's padding), so the
        first fit is a few cells short and would leave a gap on the right."""
        try:
            self.call_after_refresh(lambda: self._recompute_table_widths(table))
        except Exception:
            logger.exception("_refit_after_mount failed")

    def _create_table_with_full_width(self, col_labels: list, fields: List[str],
                                      widget_id: Optional[str] = None,
                                      fields_attr: Optional[str] = None) -> DataTable:
        # Column headers are translated here, once, so the fitter measures what is shown.
        col_labels = [_t(lbl) for lbl in col_labels]
        try:
            keep_fields, keep_labels, widths = self._fit_columns(fields, col_labels)
            table = WrapTable(zebra_stripes=True, id=(widget_id or "table"))
            table.show_cursor = True; table.cursor_type = "row"
            # Remember the *full* column set so a widening resize can bring a
            # dropped column back without the caller being involved.
            table._width_spec = (list(col_labels), list(fields))
            table._fit_fields = list(keep_fields)
            # Where the rendering code looks the surviving fields up.
            table._fields_attr = fields_attr
            if fields_attr:
                setattr(table, fields_attr, list(keep_fields))
            self._apply_columns(table, keep_labels, widths)
            return table
        except Exception:
            logger.exception("_create_table_with_full_width failed")
            try:
                t = WrapTable(zebra_stripes=True, id=(widget_id or "table"))
                for lbl in col_labels:
                    try: t.add_column(lbl)
                    except Exception: logger.debug("_create_table_with_full_width: ignored exception", exc_info=True)
                return t
            except Exception:
                raise

    def _recompute_table_widths(self, table) -> None:
        """Re-fit a table's columns to the current panel size (on resize),
        preserving cursor and scroll. When the fit drops or restores a column the
        header is rebuilt and the rows repainted from the model; otherwise only
        the widths change. No-op if nothing changed."""
        spec = getattr(table, "_width_spec", None)
        if not spec or len(spec) != 2:
            return
        col_labels, fields = spec
        keep_fields, keep_labels, widths = self._fit_columns(fields, col_labels)
        if list(keep_fields) != list(getattr(table, "_fit_fields", []) or []):
            self._rebuild_columns(table, keep_fields, keep_labels, widths)
            return
        try:
            cols = list(table.ordered_columns)
        except Exception:
            return
        if len(cols) != len(widths):
            return
        changed = False
        for col, wd in zip(cols, widths):
            try:
                if int(getattr(col, "width", -1)) != int(wd):
                    col.width = int(wd); changed = True
            except Exception:
                logger.debug("_recompute_table_widths: ignored exception", exc_info=True)
        if changed:
            try:
                table.refresh(layout=True)
            except Exception:
                try: table.refresh()
                except Exception: logger.debug("_recompute_table_widths: ignored exception", exc_info=True)

    def _recompute_all_table_widths(self) -> None:
        """Re-fit every visible table (deferred resize handler, see on_resize)."""
        try:
            for t in self.query(DataTable):
                self._recompute_table_widths(t)
        except Exception:
            logger.exception("table resize recompute failed")

    def _rebuild_columns(self, table: DataTable, keep_fields: List[str],
                         keep_labels: List[str], widths: List[int]) -> None:
        """Swap a table's header for a different column set and repaint the rows.

        clear(columns=True) drops rows and columns together, so the widget is
        reused (no remount, no DuplicateIds). Cursor and scroll are captured
        before the clear wipes them and restored after the repaint."""
        try:
            try:
                cur_coord = getattr(table, "cursor_coordinate", None)
            except Exception:
                cur_coord = None
            try:
                saved_y = int(getattr(getattr(table, "scroll_offset", None), "y", 0) or 0)
            except Exception:
                saved_y = 0
            table.clear(columns=True)
            self._apply_columns(table, keep_labels, widths)
            table._fit_fields = list(keep_fields)
            attr = getattr(table, "_fields_attr", None)
            if attr:
                setattr(table, attr, list(keep_fields))
            self._repaint_rows_from_model(table)
            self._restore_table_view(table, cur_coord, saved_y,
                                     len(getattr(table, "_model_rows", []) or []))
            self._refresh_table_title(table)
        except Exception:
            logger.exception("_rebuild_columns failed")
