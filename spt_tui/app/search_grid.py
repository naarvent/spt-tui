"""Combined search 2x2 dashboard (Songs / Artists / Albums / Playlists): panel sizing, filling, focus between panels and relayout on resize."""

from __future__ import annotations

import time
import threading
from typing import Dict, List, Optional
from textual.containers import Container
from textual.css.query import NoMatches
from rich.text import Text
from ..i18n import t as _t
from ..config import logger
from ..constants import GLYPHS
from ..ui.widgets import SearchPanel


class SearchGridMixin:
    """The search grid view (part of SearchMixin)."""

    # ------------------------------------------------------------------ #
    # Combined-search 2x2 dashboard (Songs / Artists / Albums / Playlists)
    # ------------------------------------------------------------------ #
    _GRID_SPECS = [("songs", "Songs"), ("artists", "Artists"),
                   ("albums", "Albums"), ("playlists", "Playlists")]
    _GRID_ORDER = ["songs", "artists", "albums", "playlists"]
    _GRID_POS = {"songs": (0, 0), "artists": (0, 1), "albums": (1, 0), "playlists": (1, 1)}
    _GRID_POS_INV = {(0, 0): "songs", (0, 1): "artists", (1, 0): "albums", (1, 1): "playlists"}

    def _grid_avail_width(self) -> int:
        """Inner width available to the results grid, derived from the TERMINAL
        width (right content ~= terminal - 44: the 38-col left column plus grid
        and panel borders). Deliberately not the right panel's content_size —
        that is inflated by the panels' current column widths, so on a shrink it
        would stay wide and never re-flow. Falls back to content_size only if the
        terminal size is not yet known."""
        try:
            tw = int(self.size.width or 0)
        except Exception:
            tw = 0
        if tw > 0:
            return max(0, tw - 44)
        right = getattr(self, "right_panel", None)
        cs = getattr(right, "content_size", None) if right is not None else None
        if cs is not None:
            return max(0, int(getattr(cs, "width", 0) or 0))
        return 40

    def _grid_is_stacked(self) -> bool:
        """Below this width a side-by-side 2x2 leaves each panel too narrow, so
        stack the four panels vertically (single column)."""
        return self._grid_avail_width() < 46

    def _grid_col_width(self, stacked: bool) -> int:
        aw = self._grid_avail_width() or 40
        panel_w = aw if stacked else max(8, (aw - 1) // 2)
        # Leave room for the panel border + the DataTable's cell padding.
        return max(8, panel_w - 4)

    # Grid panels are borderless and carry one flexible column (plus the heart on
    # Songs), so they go through the same fitter as the full-width tables.
    def _grid_panel_columns(self, panel_key: str):
        if panel_key == "songs":
            return ["heart", "title"], ["♥", "Songs"]
        return ["title"], [panel_key.capitalize()]

    def _grid_panel_width(self, table, stacked: bool | None = None) -> int:
        w = 0
        for attr in ("content_size", "size"):
            sz = getattr(table, attr, None)
            w = int(getattr(sz, "width", 0) or 0) if sz is not None else 0
            if w:
                break
        if not w:
            # Not laid out yet (first render): approximate from the grid, and let
            # the deferred relayout correct it once the panels have a size.
            if stacked is None:
                stacked = self._grid_is_stacked()
            w = self._grid_col_width(stacked) + 4
        return w

    def _fit_grid_panel(self, table, panel_key: str, stacked: bool | None = None):
        """Column widths for one grid panel, fitted to the quadrant it occupies."""
        fields, labels = self._grid_panel_columns(panel_key)
        return self._fit_columns(fields, labels,
                                 panel_w=self._grid_panel_width(table, stacked),
                                 chrome=self._CHROME_BORDERLESS)

    def _refit_grid_panel(self, table) -> None:
        """Re-fit one panel's columns to its current width. Called by the panel
        itself on resize (mount, terminal resize, 2x2 <-> stacked reflow)."""
        panel_key = (getattr(table, "id", "") or "").replace("_table", "")
        if not panel_key:
            return
        try:
            cols = list(table.ordered_columns)
        except Exception:
            return
        _, _, widths = self._fit_grid_panel(table, panel_key)
        if len(cols) != len(widths):
            return
        changed = False
        for col, wd in zip(cols, widths):
            try:
                if int(getattr(col, "width", -1)) != int(wd):
                    col.width = int(wd); changed = True
            except Exception:
                logger.debug("_refit_grid_panel: ignored exception", exc_info=True)
        if changed:
            try:
                table.refresh(layout=True)
            except Exception:
                logger.debug("_refit_grid_panel: ignored exception", exc_info=True)

    def _grid_song_line(self, r: Dict) -> str:
        title = r.get("title", "") or ""
        artist = r.get("artist", "") or ""
        return f"{title} {GLYPHS['sep']} {artist}" if artist else title

    def _grid_line(self, panel_key: str, r: Dict) -> str:
        title = r.get("title", "") or ""
        if panel_key == "albums":
            artist = r.get("artist", "") or ""
            return f"{title} {GLYPHS['sep']} {artist}" if artist else title
        # artists / playlists: just the name (owner omitted to stay compact in a
        # narrow panel). Overlong text is truncated to the column width by the
        # DataTable, never producing a horizontal scrollbar.
        return title

    def _fill_grid_panel(self, table, panel_key: str, rows: List[Dict]) -> None:
        """(Re)build one panel's columns and rows. Reused in place on a repeated
        search / resize so no widget is remounted (no DuplicateIds)."""
        try:
            table.clear(columns=True)
        except Exception:
            logger.debug("_fill_grid_panel: ignored exception", exc_info=True)
        # Fresh results start in panel-selection mode: no row cursor shown.
        try:
            table.show_cursor = False
        except Exception:
            logger.debug("_fill_grid_panel: ignored exception", exc_info=True)
        is_songs = (panel_key == "songs")
        _, keep_labels, widths = self._fit_grid_panel(table, panel_key)
        self._apply_columns(table, keep_labels, widths)
        if is_songs:
            table._col_heart = 0
        table.row_to_uri = {}; table.row_to_id = {}; table.row_to_title = {}
        table.row_to_type = {}; table.row_to_obj = {}
        table._model_rows = rows
        table._panel_key = panel_key
        liked_map = {}
        for i, r in enumerate(rows):
            if is_songs:
                liked_map[i] = False
                table.add_row(Text(""), self._grid_song_line(r), key=i)
            else:
                table.add_row(self._grid_line(panel_key, r), key=i)
            table.row_to_uri[i] = r.get("uri")
            if r.get("id"):
                table.row_to_id[i] = r.get("id")
            table.row_to_type[i] = r.get("type")
            table.row_to_obj[i] = r.get("raw")
            table.row_to_title[i] = f"{r.get('title','')} {GLYPHS['sep']} {r.get('artist','')}"
        if is_songs:
            table._liked_map = liked_map

    def _render_search_grid(self, track_rows, artist_rows, album_rows, playlist_rows, my_search_token):
        rows_by = {"songs": track_rows, "artists": artist_rows,
                   "albums": album_rows, "playlists": playlist_rows}
        stacked = self._grid_is_stacked()
        # Results that land after the user went elsewhere (typing a new search,
        # the sidebar…) do not take the focus nor the level (_view_focus_guard).
        may_focus = self._view_focus_guard()
        try:
            grid = self.query_one("#search_grid", Container)
        except NoMatches:
            grid = None

        if grid is None:
            right = self._clear_right()
            panel_widgets = []
            for pk, title in self._GRID_SPECS:
                tbl = SearchPanel(id=f"{pk}_table", zebra_stripes=True)
                tbl.show_cursor = False
                tbl.cursor_type = "row"
                tbl.show_header = False
                self._fill_grid_panel(tbl, pk, rows_by[pk])
                try: tbl._search_token = my_search_token
                except Exception: logger.debug("_render_search_grid: ignored exception", exc_info=True)
                panel = Container(tbl, id=f"panel_{pk}", classes="search-panel")
                panel_widgets.append((panel, title))
            grid = Container(*[p for p, _ in panel_widgets], id="search_grid")
            grid.set_class(stacked, "-stacked")
            right.mount(grid)
            for panel, title in panel_widgets:
                try: panel.border_title = _t(title)
                except Exception: logger.debug("_render_search_grid: ignored exception", exc_info=True)
        else:
            grid.set_class(stacked, "-stacked")
            for pk, _ in self._GRID_SPECS:
                t = self._grid_panel_table(pk)
                if t is not None:
                    self._fill_grid_panel(t, pk, rows_by[pk])
                    try: t._search_token = my_search_token
                    except Exception: logger.debug("_render_search_grid: ignored exception", exc_info=True)

        if may_focus():
            self.level = self.LVL_VIEW
        # Fresh results begin at the panel-selection level, not inside the rows.
        self._grid_mode = "select"
        # Results are up: clear any 'Searching…' indicator on the frame.
        try: self.right_panel.border_title = ""
        except Exception: logger.debug("_render_search_grid: ignored exception", exc_info=True)

        # Focus and the liked lookup must wait until the freshly-mounted panels
        # are actually in the tree (a just-mounted widget can't take focus, and
        # a fast liked lookup could otherwise apply() before .parent is set and
        # get dropped). call_after_refresh runs once the DOM has settled.
        before = getattr(self, "focused", None)
        has_rows = any(rows_by.values())

        waits = [0]

        def _post():
            # On a busy machine this can run before the grid's mount finished
            # (the panels are not in the DOM yet): wait for them, up to ~4 s.
            if (has_rows and not self._grid_nonempty() and waits[0] < 80
                    and getattr(self, "_last_search_worker", my_search_token) == my_search_token):
                waits[0] += 1
                try:
                    self.set_timer(self.GRID_FOCUS_RETRY_S, _post)
                    return
                except Exception:
                    logger.debug("_render_search_grid: wait timer failed", exc_info=True)
            # The panels only get their real width once mounted, so the first
            # fit used an approximation: re-fit now that they have a size.
            try:
                self._relayout_search_grid()
            except Exception:
                logger.debug("_render_search_grid: relayout failed", exc_info=True)
            if may_focus():
                self._grid_initial_focus()
                self._grid_ensure_focus(my_search_token, before, has_rows=has_rows)
            songs = self._grid_panel_table("songs")
            if songs is not None:
                self._fetch_liked_for_grid(songs, track_rows, my_search_token)
        try:
            self.call_after_refresh(_post)
        except Exception:
            _post()
        return grid

    def _grid_panel_table(self, panel_key: str):
        try:
            return self.query_one(f"#{panel_key}_table", SearchPanel)
        except NoMatches:
            return None

    def _grid_nonempty(self) -> List[str]:
        out = []
        for pk in self._GRID_ORDER:
            t = self._grid_panel_table(pk)
            if t is not None and int(getattr(t, "row_count", 0) or 0) > 0:
                out.append(pk)
        return out

    def _focus_grid_panel(self, panel_key: str) -> bool:
        """Focus a panel for SELECTION (no row cursor). Used when moving the
        selection across the grid; entering a panel's rows is _grid_enter_content."""
        t = self._grid_panel_table(panel_key)
        if t is None or int(getattr(t, "row_count", 0) or 0) == 0:
            return False
        try:
            t.show_cursor = (getattr(self, "_grid_mode", "select") == "content")
        except Exception:
            logger.debug("_focus_grid_panel: ignored exception", exc_info=True)
        try:
            t.focus()
        except Exception:
            try: self.set_focus(t)
            except Exception: logger.debug("_focus_grid_panel: ignored exception", exc_info=True)
        # Focusing a panel means we are inside the results view; keep the level
        # in sync so the app's edge handlers (e.g. Right on a right-edge panel)
        # behave as a view, not as the section menu.
        self.level = self.LVL_VIEW
        self._grid_focus_key = panel_key
        return True

    def _grid_enter_content(self, panel_key: str) -> None:
        """Enter a selected panel's rows (Enter in select mode): show the row
        cursor and let Up/Down navigate results."""
        t = self._grid_panel_table(panel_key)
        if t is None or int(getattr(t, "row_count", 0) or 0) == 0:
            return
        self._grid_mode = "content"
        self._grid_focus_key = panel_key
        try:
            t.show_cursor = True
            row = getattr(t, "cursor_row", None)
            row = 0 if row is None else max(0, min(int(row), int(t.row_count) - 1))
            t.move_cursor(row=row, column=0, animate=False)
        except Exception:
            logger.debug("_grid_enter_content: ignored exception", exc_info=True)
        try:
            t.focus()
        except Exception:
            logger.debug("_grid_enter_content: ignored exception", exc_info=True)

    def _grid_exit_to_select(self, panel_key: str) -> None:
        """Step back out of a panel's rows to panel selection (Left/Right in
        content mode): hide the row cursor, keep this panel selected."""
        self._grid_mode = "select"
        t = self._grid_panel_table(panel_key)
        if t is not None:
            try: t.show_cursor = False
            except Exception: logger.debug("_grid_exit_to_select: ignored exception", exc_info=True)
            try: t.focus()
            except Exception: logger.debug("_grid_exit_to_select: ignored exception", exc_info=True)

    GRID_FOCUS_RETRY_S = 0.05
    GRID_FOCUS_WINDOW_S = 4.0

    def _grid_ensure_focus(self, token, before, tries: int = 0, *, has_rows: bool = False,
                           deadline: Optional[float] = None) -> None:
        """The initial focus can be lost without an error on a busy machine:
        call_after_refresh may run before the grid's mount has finished, so the
        panels cannot be found yet (_grid_nonempty() is empty) or cannot take
        focus. Check it really landed and try again for a while, but only while
        the focus is still where it was before the search (search box, sidebar,
        nothing): never take it back from somewhere the user moved meanwhile."""
        now = time.monotonic()
        if deadline is None:
            deadline = now + self.GRID_FOCUS_WINDOW_S
        if getattr(self, "_last_search_worker", token) != token:
            return                                  # a newer search took over
        focused = getattr(self, "focused", None)
        if (getattr(focused, "id", "") or "").endswith("_table") and isinstance(focused, SearchPanel):
            return                                  # landed
        if focused is not before and focused is not None:
            return                                  # the user went somewhere else
        if now >= deadline or not (has_rows or self._grid_nonempty()):
            return
        if tries:
            self._grid_initial_focus()
        try:
            self.set_timer(self.GRID_FOCUS_RETRY_S,
                           lambda: self._grid_ensure_focus(token, before, tries + 1,
                                                           has_rows=has_rows, deadline=deadline))
        except Exception:
            logger.debug("_grid_ensure_focus: timer failed", exc_info=True)

    def _grid_initial_focus(self) -> None:
        nonempty = self._grid_nonempty()
        if not nonempty:
            return
        self._grid_mode = "select"
        target = "songs" if "songs" in nonempty else nonempty[0]
        self._focus_grid_panel(target)

    def _search_grid_key(self, panel_key: str, direction: str) -> bool:
        """Move focus between panels. Called from SearchPanel.on_key so the app's
        global on_key is untouched. Returns True if it acted."""
        nonempty = self._grid_nonempty()
        if not nonempty:
            return False
        if direction in ("next", "prev"):
            if panel_key not in nonempty:
                return self._focus_grid_panel(nonempty[0])
            i = nonempty.index(panel_key)
            j = (i + (1 if direction == "next" else -1)) % len(nonempty)
            return self._focus_grid_panel(nonempty[j])
        pos = self._GRID_POS.get(panel_key)
        if pos is None:
            return False
        r, c = pos
        target = None
        if direction == "left":
            if c == 0:
                # Left-edge panel: let the event fall through to the app's
                # existing 'back to the main menu' handler (same as the
                # single-table search view), so the behaviour stays consistent.
                return False
            target = self._GRID_POS_INV.get((r, c - 1))
        elif direction == "right":
            target = self._GRID_POS_INV.get((r, c + 1))
        elif direction == "up":
            target = self._GRID_POS_INV.get((r - 1, c))
        elif direction == "down":
            target = self._GRID_POS_INV.get((r + 1, c))
        if target:
            return self._focus_grid_panel(target)
        return False

    def _fetch_liked_for_grid(self, songs_table, song_rows, my_search_token):
        """Resolve liked hearts for the Songs panel off the UI thread (like
        _fetch_liked_for_search) and paint them only if this search is still
        current and the panel is still mounted."""
        track_ids = [r["id"] for r in song_rows if r.get("id")]

        def worker():
            try:
                liked = self.spotify.check_saved_tracks(track_ids) if track_ids else []
            except Exception:
                logger.exception("grid liked lookup failed")
                return
            id_to = {}
            li = 0
            for r in song_rows:
                if r.get("id"):
                    v = liked[li] if li < len(liked) else False
                    # None = unknown (429 / network): kept, not painted as "not liked" (F3E-17).
                    id_to[r["id"]] = None if v is None else bool(v)
                    li += 1

            def apply():
                if getattr(self, "_last_search_worker", None) != my_search_token:
                    return
                if getattr(songs_table, "_search_token", None) != my_search_token:
                    return
                if getattr(songs_table, "parent", None) is None:
                    return
                old = getattr(songs_table, "_liked_map", None) or {}
                liked_map = {}
                for i, r in enumerate(song_rows):
                    v = id_to.get(r.get("id"), False)
                    liked_map[i] = old.get(i) if v is None else v   # unknown: keep what it showed
                try:
                    songs_table._liked_map = liked_map
                    self._repaint_rows_from_model(songs_table)
                except Exception:
                    logger.exception("applying grid liked hearts failed")

            try:
                self.call_from_thread(apply)
            except Exception:
                logger.debug("apply: ignored exception", exc_info=True)

        threading.Thread(target=worker, daemon=True).start()

    def _relayout_search_grid(self) -> None:
        """Resize hook: re-flow the 2x2 <-> stacked layout and resize the panel
        columns in place, preserving rows / cursor / focus (no re-query)."""
        try:
            grid = self.query_one("#search_grid", Container)
        except NoMatches:
            return
        stacked = self._grid_is_stacked()
        grid.set_class(stacked, "-stacked")
        for pk, _ in self._GRID_SPECS:
            t = self._grid_panel_table(pk)
            if t is None:
                continue
            self._refit_grid_panel(t)
