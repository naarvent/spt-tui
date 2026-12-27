"""Custom Textual widgets."""

from __future__ import annotations

from textual.containers import VerticalScroll
from textual.widgets import DataTable, Footer, Input, Static
from rich.text import Text
from ..i18n import t as _t


_SHARED_TEXT: dict = {}


def shared_text(text: str, style=None) -> Text:
    """One Text per (text, style) for table cells that repeat on every row (the
    heart, an empty download mark...). A 3000-row list made 6000 identical Text
    objects (RAM pass, 2026-11-26). Never mutate the result: DataTable only renders
    it, and a changed cell is replaced with ``update_cell``."""
    key = (text, str(style) if style is not None else None)
    t = _SHARED_TEXT.get(key)
    if t is None:
        if len(_SHARED_TEXT) > 256:
            _SHARED_TEXT.clear()
        t = _SHARED_TEXT[key] = Text(text, style=style) if style is not None else Text(text)
    return t


def update_if_changed(widget, content, **kw) -> bool:
    """``widget.update(content)`` only when it differs from what the Static
    already holds. ``Static.update`` always re-lays out and repaints, so a
    timer that rewrites the same text (Now Playing every 0.5 s, the lyrics every
    0.4 s) sent the same lines to the terminal again and again. True if updated."""
    try:
        if widget.content == content:
            return False
    except Exception:
        pass
    widget.update(content, **kw)
    return True


def _plain(cell):
    """A5/C5: a ``str`` cell is formatted by DataTable with Rich markup, so a
    title like "[live] take" lost its brackets and "[/]" raised MarkupError
    while rendering (the whole app stopped). Cells are data: plain text."""
    return Text(cell) if isinstance(cell, str) else cell


class _PlainCells:
    """Mixin for the app's DataTables: string cells are never markup."""

    def add_row(self, *cells, **kw):
        return super().add_row(*[_plain(c) for c in cells], **kw)

    def update_cell(self, row_key, column_key, value, **kw):
        return super().update_cell(row_key, column_key, _plain(value), **kw)

    def update_cell_at(self, coordinate, value, **kw):
        return super().update_cell_at(coordinate, _plain(value), **kw)


class WrapTable(_PlainCells, DataTable):
    """DataTable whose Up on the first row jumps to the last, and Down on the
    last row jumps to the first (wrap-around).

    Smaller render caches (RAM pass, 2026-11-26): Textual keeps up to 10000
    rendered cells and 1000 rows/lines per table, keyed by an update counter,
    so every page streamed into a long list left stale entries behind (8000+
    cells after opening 3000 Liked Songs, without scrolling). A few screens'
    worth is enough: the cost of a miss is re-rendering one visible cell."""

    CELL_CACHE = 3000
    ROW_CACHE = 400

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        try:
            from textual.cache import LRUCache
            self._cell_render_cache = LRUCache(self.CELL_CACHE)
            self._row_render_cache = LRUCache(self.ROW_CACHE)
            self._row_renderable_cache = LRUCache(self.ROW_CACHE)
            self._line_cache = LRUCache(self.ROW_CACHE)
        except Exception:      # another Textual: keep its own caches
            pass

    def action_cursor_up(self) -> None:
        if self.cursor_type == "row" and self.row_count > 1 and self.cursor_row <= 0:
            self.move_cursor(row=self.row_count - 1)
            return
        super().action_cursor_up()

    def action_cursor_down(self) -> None:
        if self.cursor_type == "row" and self.row_count > 1 and self.cursor_row >= self.row_count - 1:
            self.move_cursor(row=0)
            return
        super().action_cursor_down()


class ContentPanel(Static):
    """The right-hand content panel.

    It reports its own resize so the visible table can re-fit its columns to the
    real panel width. App.on_resize is too early for that: while it runs, the
    panel's content_size still holds its pre-resize value, so a fit done there
    sizes the columns to the old width.
    """

    def on_resize(self, event) -> None:
        try:
            self.app._recompute_all_table_widths()
        except Exception:
            pass
        # Settings picks -narrow / -tight from this panel's width, decided when it was built:
        # redo it with the real new width. Not event.size: that is the OUTER width (border
        # included, 2 more columns) and disagreed with the build at 108-109 / 134-135 columns;
        # _settings_apply_width reads content_size, already updated here.
        try:
            self.app._settings_relayout()
        except Exception:
            pass
        # The welcome art has to fit THIS panel: now that it has its real size, re-pick the level.
        try:
            if getattr(self.app, "_welcome_on", False):
                self.app._paint_welcome(only_if_changed=True)
        except Exception:
            pass


class SearchPanel(_PlainCells, DataTable):
    """One quadrant of the combined-search 2x2 results grid (Songs / Artists /
    Albums / Playlists).

    Navigation is two-level, and lives here so navigation.py's global on_key
    stays untouched:

    * "select" mode (the initial state): you pick WHICH panel. Arrow keys move
      the selection across the 2x2 (Left/Right horizontally, Up/Down vertically,
      Tab/Shift+Tab to cycle); no row is highlighted. Enter dives into the
      selected panel's content. Left from a left-edge panel falls through to the
      app's existing 'back to the main menu' handler.
    * "content" mode: you're inside a panel's rows. Up/Down move the row cursor
      (DataTable's own bindings); Left OR Right step back out to panel selection;
      Enter / f / Escape bubble to the app (play/open, favourite, menu)."""

    def on_resize(self, event) -> None:
        # Same reason as ContentPanel: the panel's real width is only readable
        # once it has been laid out, so it re-fits its own columns here rather
        # than from the app's resize handler.
        try:
            self.app._refit_grid_panel(self)
        except Exception:
            pass

    _SELECT_NAV = {
        "left": "left", "right": "right", "up": "up", "down": "down",
        "tab": "next", "shift+tab": "prev", "backtab": "prev",
    }

    def on_key(self, event) -> None:
        key = getattr(event, "key", "")
        app = self.app
        panel_key = (getattr(self, "id", "") or "").replace("_table", "")
        mode = getattr(app, "_grid_mode", "select")

        if mode == "content":
            # Left OR Right steps back out to panel selection; everything else
            # (Up/Down rows, Enter open, f, Escape) bubbles as usual.
            if key in ("left", "right"):
                fn = getattr(app, "_grid_exit_to_select", None)
                if fn is not None:
                    try: fn(panel_key)
                    except Exception: pass
                try: event.stop(); event.prevent_default()
                except Exception: pass
            return

        # select mode
        if key == "enter":
            fn = getattr(app, "_grid_enter_content", None)
            if fn is not None:
                try: fn(panel_key)
                except Exception: pass
            try: event.stop(); event.prevent_default()
            except Exception: pass
            return

        direction = self._SELECT_NAV.get(key)
        if direction is None:
            return
        moved = False
        nav = getattr(app, "_search_grid_key", None)
        if nav is not None:
            try:
                moved = bool(nav(panel_key, direction))
            except Exception:
                moved = False
        # Consume the key, EXCEPT an unhandled Left (from a left-edge panel):
        # let that fall through to the app's back-to-the-menu handler.
        if moved or key != "left":
            try:
                event.stop(); event.prevent_default()
            except Exception:
                pass


class HelpScroll(VerticalScroll):
    """Focusable scroll container for the Help view. Arrow / page / home-end keys
    scroll it; because these bindings live on the focused widget they take
    precedence over the app's global cursor bindings while Help is open. Escape
    is deliberately left unbound so it bubbles to the app and closes Help."""

    BINDINGS = [
        ("up", "scroll_up", _t("Up")),
        ("down", "scroll_down", _t("Down")),
        ("pageup", "page_up", _t("Page Up")),
        ("pagedown", "page_down", _t("Page Down")),
        ("home", "scroll_home", "Home"),
        ("end", "scroll_end", "End"),
    ]


class ViewFilterInput(Input):
    """The "/" filter box above a content table (tracks / search results).

    Typing narrows the rows already loaded (no new search). Down or Enter go
    back to the table and keep the filter; Escape bubbles to the app, which
    clears it (``_close_view_filter``). The bindings live on the widget so they
    win over the app's global cursor bindings while the box has focus."""

    BINDINGS = [
        ("down", "back_to_table", _t("To table")),
    ]

    def action_back_to_table(self) -> None:
        fn = getattr(self.app, "_leave_view_filter", None)
        if fn is not None:
            fn()


class KeyHints(Footer):
    """The key-hints bar, without Textual's leak (8.2.8): every redraw makes new keys bound to
    ``Footer.compact`` and the bindings of the old ones are never dropped, so they (and their
    styles) stayed in memory for the whole session. Hidden (the default) it draws no keys at all;
    shown, the old bindings are dropped after each redraw."""

    def compose(self):
        if self.display:
            yield from super().compose()

    async def recompose(self) -> None:
        # Hidden and already empty: nothing to draw, and Textual would restyle the screen.
        if not self.display and not self.children:
            return
        await super().recompose()
        bound = getattr(self, "__watchers", {}).get("compact")
        if bound:
            bound[:] = [(node, callback) for node, callback in bound if node is self or node.is_attached]
