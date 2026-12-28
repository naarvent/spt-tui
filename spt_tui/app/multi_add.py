"""Multi-Add (Ctrl+L) and Save to playlist (F): put songs in a playlist you choose.

Both open as modal screens over the list you were in, so it is still there,
with its scroll and cursor, when they close.

* **Multi-Add**: the songs of the list (only the ones a "/" filter shows) with
  a mark column and a live "N of M marked" counter. Enter or x marks / unmarks
  and moves down, Shift+↑/↓ marks a range as you move, a marks all (again: none),
  i inverts, u undoes the last change, F (or the Add to Playlist key) goes on to
  the playlist picker, Esc cancels (twice when there are marks, so a stray Esc
  does not throw them away). Esc in the picker comes back here with the marks.
* **Save to playlist (F)**: the song that is playing (paused counts), or the
  highlighted song when nothing is loaded; the picker's title names it.

The picker lists only the playlists that can take songs (``playlist_writable``:
your own or collaborative on Spotify, yours on Subsonic, the local ones on the
library providers) and says how many it left out. The result goes to the status
line: "Added 12 songs to «Gym»", or why not.
"""
from __future__ import annotations

import re
import threading
from typing import Callable, Iterable, List, Optional, Sequence, Set

from rich.text import Text
from textual.app import ComposeResult
from textual.containers import Vertical
from textual.screen import ModalScreen
from textual.widgets import DataTable, OptionList, Static
from textual.widgets.option_list import Option

from ..ui import keymap as km
from ..config import logger
from ..i18n import t as _t
from ..ui.keymap import esc as rich_escape

ADDABLE = ("track", "episode")        # what a playlist takes
UNDO_DEPTH = 50
ESC_ARM_S = 3.0                       # the second Esc must come within this


# --------------------------------------------------------------------------- #
# Rows of a list (pure, tested)
# --------------------------------------------------------------------------- #
def spotify_web_url(uri: str, typ: str = "track") -> str:
    """``spotify:album:ID`` (or a bare id of kind ``typ``) as its open.spotify.com page; "" if it has none."""
    parts = str(uri or "").split(":")
    if parts[0] == "spotify" and len(parts) >= 3:
        typ, ident = parts[-2], parts[-1]
    else:
        ident = str(uri or "")
    if typ not in ("track", "album", "artist", "playlist", "episode", "show") or not ident.isalnum():
        return ""
    return f"https://open.spotify.com/{typ}/{ident}"


def rows_from_table(table) -> List[dict]:
    """The songs of a content table that a playlist can take, in the order on
    screen; with a "/" filter, only the rows it shows. Each row:
    ``{"index", "uri", "id", "type", "title", "artist", "album"}`` (index = the
    table's model index)."""
    model = list(getattr(table, "_model_rows", None) or [])
    r2u = getattr(table, "row_to_uri", None) or {}
    r2id = getattr(table, "row_to_id", None) or {}
    r2t = getattr(table, "row_to_type", None) or {}
    r2title = getattr(table, "row_to_title", None) or {}
    vis = getattr(table, "_filter_rows", None)
    if vis is not None:
        order = list(vis)
    elif model:
        order = list(range(len(model)))
    else:
        order = sorted(set(r2u) | set(r2id))
    out = []
    for i in order:
        m = model[i] if isinstance(i, int) and 0 <= i < len(model) and isinstance(model[i], dict) else {}
        typ = str(r2t.get(i) or m.get("type") or "track")
        if typ not in ADDABLE:
            continue                          # an album / artist / playlist row
        uri = r2u.get(i) or m.get("uri") or r2id.get(i) or m.get("id")
        if not uri:
            continue
        out.append({"index": i, "uri": str(uri), "id": m.get("id") or r2id.get(i), "type": typ,
                    "title": str(m.get("title") or r2title.get(i) or ""),
                    "artist": str(m.get("artist") or ""), "album": str(m.get("album") or "")})
    return out


# Progress suffixes that the list views put on their title while they load
# (library.py, saved_views.py). They are true for a moment only: Multi-Add
# copied them into its card and they stayed there ("loading 100/176" for ever).
# "(incomplete)" / "(partial — Ctrl+R to retry)" are not here: they are the
# final state of the list and still true while marking.
TRANSIENT_SUFFIXES = (
    "  [dim](loading {}/{})[/dim]",
    "  [dim](checking likes…)[/dim]",
    "  [dim](refreshing…)[/dim]",
    "{}  [dim](refreshing…)[/dim]",
    "{}  [dim](loading {}…)[/dim]",
)


def _plain(markup: str) -> str:
    try:
        return Text.from_markup(str(markup)).plain
    except Exception:
        return str(markup)


def _transient_patterns() -> List["re.Pattern[str]"]:
    """English and active-language forms (built per call: the language can
    change in Settings)."""
    out, seen = [], set()
    for tpl in TRANSIENT_SUFFIXES:
        for form in (tpl, _t(tpl)):
            form = str(form)
            if form.startswith("{}"):
                form = form[2:]                  # the "{}" in front is the title itself
            plain = _plain(form)
            if not plain.strip() or plain in seen:
                continue
            seen.add(plain)
            # Only as a suffix: at the end, or before the frame's own hints
            # ("   (hidden: …)", "   · filter …"), never inside a real name.
            out.append(re.compile(re.escape(plain).replace(r"\{\}", r"[^()]*?") + r"(?=\s*$|   [·(])"))
    return out


def clean_list_title(title: str) -> "tuple[str, bool]":
    """``(plain title without the loading suffixes, whether it had one)``.
    Works on the markup title of a view and on the plain (escaped) text of the
    panel frame alike; the result is plain text (escape it for markup)."""
    plain = _plain(title or "")
    found = False
    for rx in _transient_patterns():
        plain, n = rx.subn("", plain)
        found = found or n > 0
    return plain.rstrip(), found


def merge_new_rows(old: Sequence[dict], new: Sequence[dict]) -> List[dict]:
    """The rows of ``new`` that ``old`` does not have yet (by URI, counting
    repeats: a playlist can hold the same song twice), in ``new``'s order."""
    have: dict = {}
    for r in old:
        have[r.get("uri")] = have.get(r.get("uri"), 0) + 1
    out = []
    for r in new:
        u = r.get("uri")
        if have.get(u, 0) > 0:
            have[u] -= 1
            continue
        out.append(r)
    return out


class MarkSet:
    """The marks of a Multi-Add session, with undo (pure, tested)."""

    def __init__(self, n: int, marked: Iterable[int] = ()):
        self.n = int(n)
        self.marked: Set[int] = {i for i in marked if 0 <= i < self.n}
        self._undo: List[Set[int]] = []

    def _snap(self) -> None:
        self._undo.append(set(self.marked))
        del self._undo[:-UNDO_DEPTH]

    def toggle(self, i: int) -> None:
        if 0 <= i < self.n:
            self._snap()
            self.marked ^= {i}

    def mark(self, idxs: Iterable[int]) -> bool:
        new = {i for i in idxs if 0 <= i < self.n} - self.marked
        if not new:
            return False
        self._snap()
        self.marked |= new
        return True

    def all_or_none(self) -> None:
        self._snap()
        self.marked = set() if len(self.marked) == self.n else set(range(self.n))

    def invert(self) -> None:
        self._snap()
        self.marked = set(range(self.n)) - self.marked

    def undo(self) -> bool:
        if not self._undo:
            return False
        self.marked = self._undo.pop()
        return True

    def ordered(self) -> List[int]:
        return sorted(self.marked)

    def grow(self, n: int) -> None:
        """More rows arrived (the list was still loading): same marks."""
        self.n = max(self.n, int(n))


def split_writable(provider, playlists: Sequence[dict]):
    """``(offered, hidden)``: the playlists that can take songs (or might: the
    provider cannot tell) and how many were left out."""
    fn = getattr(provider, "playlist_writable", None)
    offered, hidden, seen = [], 0, set()
    for p in playlists or []:
        if not isinstance(p, dict) or not p.get("id"):
            continue
        if str(p["id"]) in seen:
            continue        # a repeated id made OptionList raise DuplicateID and close the app (F3C-1)
        seen.add(str(p["id"]))
        ok = None
        if callable(fn):
            try:
                ok = fn(p)
            except Exception:
                logger.debug("playlist_writable failed", exc_info=True)
        if ok is False:
            hidden += 1
        else:
            offered.append(p)
    return offered, hidden


def _keys(keymap, action: str, default: str) -> Set[str]:
    try:
        spec = keymap.keys_for(action) if keymap is not None else default
    except Exception:
        spec = default
    return {k for k in km.split_keys(spec)} if spec else set()


# --------------------------------------------------------------------------- #
# Screens
# --------------------------------------------------------------------------- #
class MultiAddScreen(ModalScreen):
    """Mark songs; dismisses with ``{"marked": [...], "cursor": int, "go": bool}``
    (go False = cancelled)."""

    DEFAULT_CSS = """
    MultiAddScreen { align: center middle; background: $background 70%; }
    #ma_card { width: 96%; max-width: 150; height: 90%; border: round $primary;
        border-title-color: $primary; border-title-style: bold; border-subtitle-color: $secondary;
        background: $surface; padding: 0 1; }
    #ma_count { height: 1; color: $spt-text-hi; padding: 0 1; }
    #ma_count.-armed { color: $warning; text-style: bold; }
    /* No nested border around the list (one clean frame, the card's): that rule lives in
       the app CSS (app/__init__.py), because app CSS beats this DEFAULT_CSS. */
    #ma_table { height: 1fr; background: $surface; }
    #ma_hint { height: auto; color: $text-muted; background: $panel; padding: 0 1; }
    """

    def __init__(self, rows: List[dict], marks: MarkSet, *, cursor: int = 0, title: str = "",
                 accent: str = "#27e1c1", done_keys: Iterable[str] = (), exit_keys: Iterable[str] = (),
                 loading: bool = False):
        super().__init__()
        self.rows, self.marks = rows, marks
        self._loading = bool(loading)
        self._cursor0 = max(0, min(int(cursor or 0), max(0, len(rows) - 1)))
        self._title = title
        self._accent = accent
        self._done_keys = set(done_keys) or {"F"}
        self._exit_keys = set(exit_keys)
        self._esc_armed_at: Optional[float] = None
        self._disarm_timer = None
        # The key that goes on to the picker, as the user set it (F4-1).
        self._done_label = km.display_key(sorted(self._done_keys, key=lambda k: (len(k), k))[0])

    # -- layout -------------------------------------------------------------- #
    def compose(self) -> ComposeResult:
        table = DataTable(id="ma_table", cursor_type="row", zebra_stripes=False)
        card = Vertical(
            Static("", id="ma_count"),
            table,
            Static(_t("Enter / x  mark · Shift+↑↓  mark a range · a  all / none · i  invert · u  undo · "
                      "{}  choose the playlist · Esc  cancel", rich_escape(self._done_label)), id="ma_hint"),
            id="ma_card")
        card.border_title = _t("Multi-Add: mark the songs to add")
        if self._title:
            card.border_subtitle = self._title
        yield card

    def list_changed(self, new_rows: Sequence[dict], title: Optional[str], loading: bool) -> None:
        """The list under this window went on loading: add the songs that
        arrived (at the end, marks untouched), refresh the title."""
        try:
            t = self.query_one("#ma_table", DataTable)
            card = self.query_one("#ma_card")
        except Exception:
            return                              # not mounted yet / closing
        start = len(self.rows)
        self.rows.extend(new_rows)
        self.marks.grow(len(self.rows))
        for i in range(start, len(self.rows)):
            t.add_row(*self._cells(i), key=str(i))
        if title is not None:
            self._title = title
            card.border_subtitle = title or None
        self._loading = bool(loading)
        self._paint_count(armed=self._esc_armed_at is not None)

    def on_mount(self) -> None:
        t = self.query_one("#ma_table", DataTable)
        t.add_column(" ", key="m", width=1)
        t.add_column("#", key="n")
        t.add_column(_t("Title"), key="t")
        t.add_column(_t("Artist"), key="a")
        t.add_column(_t("Album"), key="al")
        for i, r in enumerate(self.rows):
            t.add_row(*self._cells(i), key=str(i))
        t.focus()
        if self.rows:
            try:
                t.move_cursor(row=self._cursor0)
            except Exception:
                logger.debug("multi-add: cursor restore failed", exc_info=True)
        self._paint_count()
        self.call_after_refresh(self._fit_columns)

    def on_resize(self, event=None) -> None:
        self.call_after_refresh(self._fit_columns)

    def _fit_columns(self) -> None:
        """Give the columns exactly the table's width (no horizontal scrollbar:
        it was a thick bar under the list; long cells end in «…»)."""
        try:
            t = self.query_one("#ma_table", DataTable)
        except Exception:
            return
        total = t.size.width - 1   # vertical scrollbar: 1 column
        if total < 20:
            return
        pad = 2 * len(t.columns)
        n_w = max(3, len(str(max(1, len(self.rows)))) + 1)
        flex = max(12, total - pad - 1 - n_w)
        title_w = int(flex * 0.40)
        artist_w = int(flex * 0.32)
        widths = {"m": 1, "n": n_w, "t": title_w, "a": artist_w, "al": flex - title_w - artist_w}
        for key, w in widths.items():
            col = t.columns.get(key)
            if col is not None and (col.width != w or col.auto_width):
                col.width = w
                col.auto_width = False
        t.refresh(layout=True)

    def _cells(self, i: int):
        r = self.rows[i]
        on = i in self.marks.marked
        st = f"bold {self._accent}" if on else ""
        from ..constants import USE_ASCII      # "x" where "●" may not draw (SPT_TUI_ASCII)
        return (Text(("x" if USE_ASCII else "●") if on else "·", style=f"bold {self._accent}" if on else "dim"),
                Text(str(i + 1), style="dim"),
                Text(r.get("title") or "—", style=st, no_wrap=True, overflow="ellipsis"),
                Text(r.get("artist") or "", style=st, no_wrap=True, overflow="ellipsis"),
                Text(r.get("album") or "", style=st if on else "dim", no_wrap=True, overflow="ellipsis"))

    def _repaint(self, idxs: Iterable[int]) -> None:
        t = self.query_one("#ma_table", DataTable)
        idxs = list(idxs)
        if len(idxs) > 200:
            # Many rows at once (a / i / undo): rebuild, faster than 5 cells each.
            cur = t.cursor_row
            t.clear()
            for i in range(len(self.rows)):
                t.add_row(*self._cells(i), key=str(i))
            try:
                t.move_cursor(row=cur)
            except Exception:
                logger.debug("multi-add: cursor restore failed", exc_info=True)
        else:
            for i in idxs:
                for key, cell in zip(("m", "n", "t", "a", "al"), self._cells(i)):
                    try:
                        t.update_cell(str(i), key, cell)
                    except Exception:
                        logger.debug("multi-add: cell update failed", exc_info=True)
        self._paint_count()

    def _paint_count(self, armed: bool = False) -> None:
        n, total = len(self.marks.marked), len(self.rows)
        w = self.query_one("#ma_count", Static)
        w.set_class(armed, "-armed")
        more = _t("  [dim]· the list is still loading: the rest of the songs appear here as they arrive[/dim]") \
            if self._loading else ""
        if armed:
            w.update(_t("Esc again to discard the {} marked songs (any other key keeps them).", n) if n != 1
                     else _t("Esc again to discard the marked song (any other key keeps it)."))
        elif n:
            w.update(_t("[b]{}[/b] of {} marked · {}: choose the playlist", n, total,
                        rich_escape(self._done_label)) + more)
        else:
            w.update(_t("0 of {} marked · Enter marks the highlighted song", total) + more)

    def _disarm(self) -> None:
        self._disarm_timer = None
        if self._esc_armed_at is not None:
            self._esc_armed_at = None
            try:
                self._paint_count()
            except Exception:
                logger.debug("multi-add: disarm repaint failed", exc_info=True)

    # -- keys -------------------------------------------------------------- #
    def _cur(self) -> Optional[int]:
        t = self.query_one("#ma_table", DataTable)
        if not self.rows:
            return None
        r = t.cursor_row
        return r if isinstance(r, int) and 0 <= r < len(self.rows) else None

    def _move(self, step: int) -> None:
        t = self.query_one("#ma_table", DataTable)
        cur = self._cur()
        if cur is None:
            return
        t.move_cursor(row=max(0, min(len(self.rows) - 1, cur + step)))

    def on_key(self, event) -> None:
        key = getattr(event, "key", "")
        handled = True
        armed = self._esc_armed_at is not None
        if key != "escape" and key not in self._exit_keys:
            self._esc_armed_at = None
            if self._disarm_timer is not None:
                self._disarm_timer.stop()
                self._disarm_timer = None
        before = set(self.marks.marked)
        cur = self._cur()
        if key in ("enter", "x"):
            if cur is not None:
                self.marks.toggle(cur)
                self._repaint([cur])
                self._move(1)
        elif key in ("shift+down", "shift+up"):
            if cur is not None:
                step = 1 if key == "shift+down" else -1
                nxt = max(0, min(len(self.rows) - 1, cur + step))
                if self.marks.mark([cur, nxt]):
                    self._repaint(self.marks.marked ^ before)
                self._move(step)
        elif key in ("a", "ctrl+a"):
            self.marks.all_or_none()
            self._repaint(self.marks.marked ^ before)
        elif key == "i":
            self.marks.invert()
            self._repaint(range(len(self.rows)))
        elif key in ("u", "ctrl+z"):
            if self.marks.undo():
                self._repaint(self.marks.marked ^ before)
            else:
                self.app.bell()
        elif key in self._done_keys:
            if self.marks.marked:
                self.dismiss({"marked": self.marks.ordered(), "cursor": cur or 0, "go": True})
            else:
                self.app.bell()
                self._paint_count()
        elif key == "escape" or key in self._exit_keys:
            import time
            now = time.monotonic()
            if self.marks.marked and not (armed and now - self._esc_armed_at <= ESC_ARM_S):
                self._esc_armed_at = now
                self._paint_count(armed=True)
                # The warning goes when the second Esc no longer counts (F3C-4).
                if self._disarm_timer is not None:
                    self._disarm_timer.stop()
                self._disarm_timer = self.set_timer(ESC_ARM_S, self._disarm)
            else:
                self.dismiss({"marked": [], "cursor": cur or 0, "go": False})
        else:
            handled = False
            if armed:
                self._paint_count()
        if handled:
            event.stop()
            event.prevent_default()


class PlaylistPickScreen(ModalScreen):
    """Choose a playlist; dismisses with its dict, or None (Esc)."""

    DEFAULT_CSS = """
    PlaylistPickScreen { align: center middle; background: $background 70%; }
    #pp_card { width: 90; max-width: 96%; height: auto; max-height: 90%; border: round $primary;
        border-title-color: $primary; border-title-style: bold; background: $surface; padding: 1 2; }
    #pp_sub { color: $spt-text-hi; padding-bottom: 1; }
    /* 35vh, not a fixed 24 rows: with 24 the card outgrew an 80x24 / 70x20 terminal and the
       highlighted playlist, the note and the key hint were cut off (small terminals, 2026-11-26). */
    #pp_options { height: auto; max-height: 35vh; border: round $spt-dim; background: $surface; padding: 0 1; }
    #pp_options:focus { border: round $primary; }
    #pp_options > .option-list--option-highlighted { background: $spt-sel3; color: $spt-text-hi; }
    #pp_note { color: $text-muted; padding-top: 1; }
    #pp_hint { margin-top: 1; color: $text-muted; background: $panel; padding: 0 1; }
    """

    def __init__(self, what: str, playlists: List[dict], hidden: int = 0, back_label: str = ""):
        super().__init__()
        self._what, self._pls, self._hidden = what, playlists, hidden
        self._back = back_label or _t("cancel")

    def compose(self) -> ComposeResult:
        opts = []
        for p in self._pls:
            total = (p.get("tracks") or p.get("items") or {})
            n = total.get("total") if isinstance(total, dict) else None
            label = rich_escape(p.get("name") or _t("(no name)"))
            if isinstance(n, int) and n > 0:
                label += f"  [dim]{rich_escape(_t('{} songs', n))}[/dim]"
            if p.get("collaborative"):
                label += f"  [dim]{rich_escape(_t('collaborative'))}[/dim]"
            opts.append(Option(label, id=str(p.get("id"))))
        parts = [Static(self._what, id="pp_sub")]
        if opts:
            parts.append(OptionList(*opts, id="pp_options"))
        else:
            parts.append(Static(_t("[b]No playlist can take songs here.[/b] Create one first "
                                   "(Library > Playlists) and try again."), id="pp_options_empty"))
        if self._hidden:
            parts.append(Static(_t("{} playlists are not listed: they belong to someone else "
                                   "(you can only add to yours or to collaborative ones).", self._hidden),
                                id="pp_note"))
        parts.append(Static(_t("↑↓ choose · Enter add · Esc {}", self._back), id="pp_hint"))
        card = Vertical(*parts, id="pp_card")
        card.border_title = _t("Add to playlist")
        yield card

    def on_mount(self) -> None:
        try:
            self.query_one("#pp_options", OptionList).focus()
        except Exception:
            pass                       # no playlists: only Esc

    def on_option_list_option_selected(self, event: OptionList.OptionSelected) -> None:
        event.stop()
        pid = event.option.id
        self.dismiss(next((p for p in self._pls if str(p.get("id")) == pid), None))

    def on_key(self, event) -> None:
        if getattr(event, "key", "") == "escape":
            event.stop()
            event.prevent_default()
            self.dismiss(None)


# --------------------------------------------------------------------------- #
# The app side
# --------------------------------------------------------------------------- #
class MultiAddMixin:
    # The last Multi-Add (rows + marks), so Esc in the picker comes back to it.
    _multi_add_session: Optional[dict] = None

    # -- F: save the current song ---------------------------------------- #
    def _save_target(self) -> Optional[dict]:
        """The song F saves: the one playing / paused, else the highlighted row.
        When the bar only shows the last played song (nothing loaded), the
        highlighted row comes first and that song is the fallback (F3C-3)."""
        cur = getattr(self, "_bar_last_track", None)
        if getattr(self, "_bar_track_is_recent", False):
            row = self._highlighted_target()
            if row is not None:
                return row
            src = "recent"
        else:
            src = "playing"
        if isinstance(cur, dict) and (cur.get("uri") or cur.get("id")):
            typ = str(cur.get("type") or "track")
            if typ in ADDABLE:
                artists = cur.get("artists") or []
                names = [str((a.get("name") if isinstance(a, dict) else a) or "") for a in artists]
                return {"uri": cur.get("uri") or cur.get("id"), "type": typ, "title": str(cur.get("name") or ""),
                        "artist": ", ".join(n for n in names if n), "source": src}
        return self._highlighted_target()

    def _highlighted_target(self) -> Optional[dict]:
        focused = getattr(self, "focused", None)
        if isinstance(focused, DataTable):
            row = self._get_cursor_row(focused)
            if row is None:
                return None
            for r in rows_from_table(focused):
                if r["index"] == row:
                    return dict(r, source="row")
        return None

    def _modal_open(self) -> bool:
        """Another window is up (Multi-Add, a picker, the key editor…): the app
        keys F / Ctrl+L must not stack a picker on top of it."""
        try:
            return len(self.screen_stack) > 1
        except Exception:
            return False

    def action_save_to_playlist(self) -> None:
        if self._modal_open():
            return                     # Multi-Add handles F itself; never a picker over a picker
        if not self._require_cap("can_edit_playlists"):
            return
        target = self._save_target()
        if target is None:
            self._notify(_t("[b]Nothing to save:[/b] play a song, or highlight one in a list."), warn=True)
            return
        uri = self._as_add_uri(target["uri"], target["type"])
        if not uri:
            self._notify(_t("[b]Could not determine the URI for the selected item.[/b]"), warn=True)
            return
        song = rich_escape(target["title"] or uri) + (f" — {rich_escape(target['artist'])}" if target["artist"] else "")
        what = {"playing": _t("Save the current song, [b]{}[/b], to:", song),
                "recent": _t("Save the last played song, [b]{}[/b], to:", song)}.get(
                    target["source"]) or _t("Save the highlighted song, [b]{}[/b], to:", song)
        self._pick_playlist(what, [uri], label=target["title"] or uri)

    # -- Z: link back to Spotify (Developer Policy II.4.2) -------------- #
    def _spotify_web_url(self) -> str:
        """open.spotify.com address of the highlighted row, else of the song playing."""
        uri = typ = ""
        focused = getattr(self, "focused", None)
        if isinstance(focused, DataTable):
            row = self._get_cursor_row(focused)
            if row is not None:
                uri = str((getattr(focused, "row_to_uri", None) or {}).get(row)
                          or (getattr(focused, "row_to_id", None) or {}).get(row) or "")
                typ = str((getattr(focused, "row_to_type", None) or {}).get(row) or "track")
        if not uri:
            cur = getattr(self, "_bar_last_track", None) or {}
            uri, typ = str(cur.get("uri") or cur.get("id") or ""), str(cur.get("type") or "track")
        return spotify_web_url(uri, typ)

    def action_open_in_spotify(self) -> None:
        if self._modal_open():
            return
        if getattr(getattr(self, "spotify", None), "name", None) != "spotify":
            self._notify(_t("Open in Spotify works with the Spotify source."), warn=True)
            return
        url = self._spotify_web_url()
        if not url:
            self._notify(_t("[b]Nothing to open:[/b] play a song, or highlight a row."), warn=True)
            return
        opened = self._open_url_in_browser(url)
        if opened is False:
            self._notify(url, seconds=15)

    # -- Ctrl+L: Multi-Add ------------------------------------------------ #
    def action_toggle_multi_add(self) -> None:
        if self._modal_open():
            return                     # Multi-Add handles its own exit key
        if not self._require_cap("can_edit_playlists"):
            return
        focused = getattr(self, "focused", None)
        if not isinstance(focused, DataTable):
            self._notify(_t("[b]Multi-Add:[/b] open a list of songs (a playlist, Liked Songs, an album, "
                            "search results…) and press it there."), warn=True)
            return
        rows = rows_from_table(focused)
        if not rows:
            self._notify(_t("[b]Multi-Add:[/b] this list has no songs that a playlist can take."), warn=True)
            return
        row = self._get_cursor_row(focused)
        cursor = next((k for k, r in enumerate(rows) if r["index"] == row), 0)
        title, loading = self._multi_add_title(focused)
        self._multi_add_session = {"rows": rows, "marks": MarkSet(len(rows)), "cursor": cursor, "title": title,
                                   "table": focused, "loading": loading}
        self._open_multi_add()

    def _multi_add_title(self, table) -> "tuple[str, bool]":
        """The card's subtitle for ``table``: its name without the loading
        progress (plus the "/" filter hint), and whether it was still loading.

        The panel frame says "Gym (loading 100/176)" while a playlist streams
        in; that text was copied as is and never changed again (D-1)."""
        raw = getattr(table, "_view_title", None)
        if raw is None:
            try:
                raw = str(getattr(self.right_panel, "border_title", "") or "")
            except Exception:
                raw = ""
            plain, loading = clean_list_title(raw)   # already the frame text, hints included
            return rich_escape(plain) if plain else "", loading
        _, loading = clean_list_title(str(raw))
        base = getattr(table, "_pl_base_title", None)
        if base is not None:
            try:
                raw = self._pl_title(base)          # name + sort, rebuilt clean
            except Exception:
                logger.debug("multi-add: _pl_title failed", exc_info=True)
        plain, _ = clean_list_title(str(raw))
        out = rich_escape(plain) if plain else ""
        try:
            out += self._filter_hint(table) or ""
        except Exception:
            logger.debug("multi-add: filter hint failed", exc_info=True)
        return out, loading

    def _multi_add_sync(self, table) -> None:
        """Called whenever a list view's title changes (tables._set_table_title):
        if Multi-Add (or its picker) was opened on that list while it loaded,
        bring in the new songs and the final title."""
        s = self._multi_add_session
        if not s or s.get("table") is not table:
            return
        if not s.get("loading"):
            return                              # it was complete when opened: nothing to follow
        try:
            title, loading = self._multi_add_title(table)
            new = merge_new_rows(s["rows"], rows_from_table(table))
        except Exception:
            logger.debug("multi-add: sync failed", exc_info=True)
            return
        s["title"], s["loading"] = title, loading
        screen = None
        try:
            top = self.screen_stack[-1]
            if isinstance(top, MultiAddScreen) and top.rows is s["rows"]:
                screen = top
        except Exception:
            screen = None
        if screen is not None:
            screen.list_changed(new, title, loading)
        else:
            # The picker is up (or the window is closing): keep the session in
            # step so "back to the marks" shows everything.
            s["rows"].extend(new)
            s["marks"].grow(len(s["rows"]))

    def _open_multi_add(self) -> None:
        s = self._multi_add_session
        if not s:
            return
        keymap = getattr(self, "keymap", None)
        done = _keys(keymap, "add_to_playlist", "ctrl+shift+p") | _keys(keymap, "save_to_playlist", "F")
        exits = _keys(keymap, "toggle_multi_add", "ctrl+l")
        try:
            accent = self._accent_hex()
        except Exception:
            accent = "#27e1c1"
        self.push_screen(MultiAddScreen(s["rows"], s["marks"], cursor=s["cursor"], title=s["title"],
                                        accent=accent, done_keys=done, exit_keys=exits,
                                        loading=bool(s.get("loading"))),
                         self._multi_add_closed)

    def _multi_add_closed(self, result) -> None:
        s = self._multi_add_session
        if not s or not isinstance(result, dict):
            self._multi_add_session = None
            return
        s["cursor"] = int(result.get("cursor") or 0)
        if not result.get("go"):
            self._multi_add_session = None
            self._notify(_t("[b]Multi-Add cancelled:[/b] nothing was added."))
            return
        idxs = [i for i in result.get("marked") or [] if 0 <= i < len(s["rows"])]
        uris = []
        for i in idxs:
            r = s["rows"][i]
            u = self._as_add_uri(r["uri"], r["type"])
            if u:
                uris.append(u)
        if not uris:
            self._multi_add_session = None
            self._notify(_t("[b]No songs selected to add.[/b]"), warn=True)
            return
        what = _t("Add the [b]{}[/b] marked songs to:", len(uris)) if len(uris) != 1 else \
            _t("Add the marked song, [b]{}[/b], to:", rich_escape(s["rows"][idxs[0]]["title"] or uris[0]))
        self._pick_playlist(what, uris, label="", back=self._open_multi_add,
                            back_label=_t("back to the marks"))

    # -- the picker and the add ------------------------------------------- #
    def _pick_playlist(self, what: str, uris: List[str], *, label: str = "",
                       back: Optional[Callable[[], None]] = None, back_label: str = "") -> None:
        sp = self.spotify
        has_token = getattr(sp, "has_cached_token", None)
        if callable(has_token) and not has_token():
            self._open_spotify_setup(_t("Sign in to Spotify to list your playlists."))
            return

        def show(pls):
            self._pl_pick_busy = False
            if self.spotify is not sp:
                return              # the provider was switched meanwhile (F3C-14)
            offered, hidden = split_writable(sp, pls or [])

            def picked(pl):
                if pl is None:
                    if back is not None:
                        back()
                    else:
                        self._notify(_t("[b]Add cancelled.[/b]"))
                    return
                self._multi_add_session = None
                self._add_to_picked(pl, uris, label)
            self.push_screen(PlaylistPickScreen(what, offered, hidden, back_label), picked)

        pls = list(getattr(self, "playlists_cache", None) or [])
        if pls:
            show(pls)
            return
        if getattr(self, "_pl_pick_busy", False):
            return                  # a second F while the list loads: one picker, not two (F3C-14)
        self._pl_pick_busy = True
        from .playlist_dialogs import open_reading

        def cancelled() -> None:
            self._pl_pick_busy = False
        card = open_reading(self, _t("Add to playlist"), _t("[dim]Loading playlists…[/dim]"), cancelled)
        if card is None:
            self._notify(_t("[dim]Loading playlists…[/dim]"), seconds=20)
        mark = self._input_mark()

        def fetch():
            ok = False
            try:
                ok = self._load_playlists(force=True) is not False
            except Exception:
                logger.exception("save to playlist: could not load the playlists")

            def after():
                self._clear_status_line()
                if card is None and self._modal_open():
                    self._pl_pick_busy = False
                    return          # another window opened while the list loaded (F3C-14)
                got = list(getattr(self, "playlists_cache", None) or [])
                if not got and not ok:
                    # A failed load is not "you have no playlists" (F3C-14).
                    self._pl_pick_busy = False
                    self._notify(_t("[b]Could not load your playlists.[/b] Check the connection and try again."),
                                 warn=True, seconds=8)
                    return
                if card is None and got and self._input_mark() != mark:
                    # Keys pressed while the list loaded: a window popping up now
                    # would take the focus from them (reported 2026-11-25). The list
                    # is cached, so the same key opens it at once.
                    self._pl_pick_busy = False
                    self._notify(_t("[b]Playlists loaded:[/b] press the same key again to choose one."), seconds=6)
                    return
                show(got)
            try:
                self.call_from_thread(after if card is None else lambda: card.finish(after))
            except Exception:
                self._pl_pick_busy = False
                logger.debug("save to playlist: picker dropped", exc_info=True)
        threading.Thread(target=fetch, name="spt-pl-pick", daemon=True).start()

    def _add_to_picked(self, pl: dict, uris: List[str], label: str = "") -> None:
        pl_id, name = pl.get("id"), str(pl.get("name") or "")
        n = len(uris)
        self._notify(_t("[b]Adding to playlist:[/b] {} …", rich_escape(name)), seconds=30)

        def worker():
            sp = self.spotify
            err = None
            try:
                ok = bool(sp.add_items_to_playlist(pl_id, uris))
            except Exception as exc:
                ok, err = False, exc
                logger.exception("add to playlist %s failed", pl_id)

            def done():
                if ok:
                    try:
                        self._invalidate_playlist_cache(pl_id)
                    except Exception:
                        logger.debug("playlist cache invalidation failed", exc_info=True)
                    skipped = getattr(sp, "last_add_skipped", 0)
                    added = n - skipped if isinstance(skipped, int) and 0 < skipped < n else n
                    if added == 1 and label:
                        msg = _t("[b]Saved[/b] {} [b]to[/b] {}", rich_escape(label), rich_escape(name))
                    else:
                        msg = _t("[b]Added {} songs to[/b] {}", added, rich_escape(name))
                    if isinstance(skipped, int) and skipped > 0:
                        msg += " " + _t("({} local files left out: Spotify cannot add them.)", skipped)
                    self._notify(msg, seconds=6)
                    threading.Thread(target=lambda: self._load_playlists(force=True), daemon=True).start()
                    return
                text = str(err or "")
                prog = getattr(sp, "last_add_progress", None)
                skipped = getattr(sp, "last_add_skipped", 0)
                if not text and isinstance(skipped, int) and skipped >= n > 0:
                    self._notify(_t("[b]Not added:[/b] {}", _t("({} local files left out: Spotify cannot add them.)",
                                                                  skipped)), warn=True, seconds=8)
                elif getattr(sp, "last_add_error", None) == "scope":
                    self._notify(_t("[b]Not added:[/b] your Spotify sign-in is older than the permission to change "
                                    "playlists. Sign in again to grant it."), warn=True, seconds=10)
                    try:
                        self._open_spotify_setup(_t("Spotify needs permission to change your playlists: "
                                                    "authorize again."))
                    except Exception:
                        logger.debug("re-authorize screen not opened", exc_info=True)
                elif getattr(sp, "last_add_error", None) == "rate":
                    self._notify(_t("[b]Not added:[/b] Spotify is limiting requests right now. "
                                    "Try again in a minute."), warn=True, seconds=8)
                elif ("403" in text or "forbidden" in text.lower()
                      or getattr(sp, "last_add_error", None) == "forbidden"):
                    self._notify(_t("[b]Not added:[/b] the service refused it. You can only add to your own "
                                    "playlists or to collaborative ones."), warn=True, seconds=8)
                elif isinstance(prog, tuple) and len(prog) == 2 and 0 < prog[0] < prog[1]:
                    self._notify(_t("[b]Failed to add to playlist:[/b] {} of {} songs were added; trying "
                                    "again adds only the rest.", prog[0], prog[1]), warn=True, seconds=8)
                elif text:
                    self._notify(_t("[b]Error adding to playlist:[/b] {}", rich_escape(text)), warn=True, seconds=8)
                else:
                    self._notify(_t("[b]Failed to add to playlist.[/b]"), warn=True, seconds=6)
            try:
                self.call_from_thread(done)
            except Exception:
                logger.debug("add to playlist: result dropped", exc_info=True)
        threading.Thread(target=worker, name="spt-pl-add", daemon=True).start()
