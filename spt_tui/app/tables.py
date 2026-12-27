"""DataTable building, rendering and liked/saved column upkeep."""

from __future__ import annotations

import time
import threading
from typing import Dict, List, Optional

from textual.widgets import DataTable
from textual.css.query import NoMatches
from textual.coordinate import Coordinate
from ..ui.keymap import esc as rich_escape  # Textual-safe: escapes every "[" (A5/C5)
from rich.text import Text
from ..ui.widgets import shared_text

try:
    import requests
except Exception:
    requests = None
try:
    import pyfiglet
except Exception:
    pyfiglet = None

from ..config import logger
from ..constants import GLYPHS
from ..ui.theming import heart_style
from ..i18n import t as _t
from .view_filter import ViewFilterMixin
from .playback import playback_reason
from .table_columns import TableColumnsMixin
from .detail_views import DetailViewsMixin


class _SkipRow(Exception):
    """Internal: a row the view filter hides (see _append_track_rows)."""


class TablesMixin(DetailViewsMixin, TableColumnsMixin, ViewFilterMixin):
    # Colour used to mark the row that is currently playing: colour role "playing"
    # (Settings > Appearance, §4.11; the purple by default).
    @property
    def PLAYING_STYLE(self) -> str:
        from ..ui.theming import playing_style
        return playing_style()

    # Column profiles for tracks tables: (labels, fields). Widths come from the
    # field catalogue below, so the same column means the same thing in every
    # table and the fitter can reason about it by name.
    _TRACKS_PROFILES = {
        # "dl": the 1-cell offline column (↓ downloaded, ⇣ downloading,
        # · queued), always before the heart (app/offline.py).
        "playlist": (["↓", "♥", "Title", "Artist", "Album", "Duration", "Added"],
                     ["dl", "heart", "title", "artist", "album", "dur", "added"]),
        "recent":   (["↓", "♥", "Title", "Artist", "Album", "Duration", "Played"],
                     ["dl", "heart", "title", "artist", "album", "dur", "added"]),
        "album":    (["↓", "♥", "Title", "Artist", "Duration"],
                     ["dl", "heart", "title", "artist", "dur"]),
        "radio":    (["↓", "♥", "Title", "Artist", "Album", "Duration"],
                     ["dl", "heart", "title", "artist", "album", "dur"]),
    }

    def _track_cells(self, r: Dict, liked: bool, playing: bool, fields):
        """Build the cells for a tracks_table row (purple if playing) for the
        given field list (see _TRACKS_PROFILES)."""
        heart = shared_text(GLYPHS["heart"], heart_style()) if liked else shared_text("")
        style = self.PLAYING_STYLE if playing else None

        def c(val):
            val = val or ""
            return Text(val, style=style) if style else val

        cell_map = {
            "dl": self._dl_cell(r),
            "heart": heart,
            "title": c(r.get("title", "")),
            "artist": c(r.get("artist", "")),
            "album": c(r.get("album", "")),
            "dur": c(r.get("dur", "")),
            "added": c(r.get("added", "")),
            "source": c(r.get("source", "")),
        }
        return [cell_map[f] for f in fields]

    def _repaint_track_rows(self, table: DataTable, indices) -> bool:
        """Repaint only the rows ``indices`` (model indices) of a tracks table, in place.

        A full ``_repaint_rows_from_model`` clears and re-adds every row: on a
        list of thousands that is ~0.5-1 s of CPU, and it ran on every track
        change (the purple playing row), every like and every finished
        download. Rows hidden by the "/" filter are skipped (they are rebuilt
        when the filter changes). False when this table cannot be patched in
        place (not a plain tracks table, columns out of step with the fields):
        the caller then falls back to the full repaint."""
        if getattr(table, "id", "") != "tracks_table" or getattr(table, "_panel_key", None):
            return False
        rows = getattr(table, "_model_rows", None)
        if not isinstance(rows, list):
            return False
        fields = getattr(table, "_track_fields", None)
        try:
            cols = list(table.ordered_columns)
        except Exception:
            return False
        if not fields or len(cols) != len(fields):
            return False
        from textual.widgets.data_table import RowKey
        liked_map = getattr(table, "_liked_map", {}) or {}
        playing_id = getattr(self, "_now_internal_track_id", None)
        present = table.rows
        for i in sorted(set(indices)):
            if not (0 <= i < len(rows)) or not isinstance(rows[i], dict):
                continue
            rk = RowKey(i)   # type: ignore[arg-type]  # rows are keyed by the model index (add_row(key=i))
            if rk not in present:
                continue     # filtered out by "/"
            r = rows[i]
            playing = bool(r.get("id") and r.get("id") == playing_id)
            cells = self._track_cells(r, bool(liked_map.get(i, False)), playing, fields)
            for col, cell in zip(cols, cells):
                table.update_cell(rk, col.key, cell, update_width=False)
        return True

    def _refresh_playing_highlight(self):
        """Re-paint the visible tracks table so the playing row is marked purple.

        Only the rows of the track that stopped and the one that started are
        repainted (``_hl_ids``: every playing id a paint of this table used
        since its last full repaint); a full repaint is the fallback."""
        try:
            table = self.query_one("#tracks_table", DataTable)
        except NoMatches:
            return
        try:
            rows = getattr(table, "_model_rows", None)
            if not rows:
                return
            painted = getattr(table, "_hl_ids", None)
            new_id = getattr(self, "_now_internal_track_id", None)
            if isinstance(painted, set):
                ids = {x for x in painted | {new_id} if x}
                idx = [i for i, r in enumerate(rows) if isinstance(r, dict) and r.get("id") in ids]
                if self._repaint_track_rows(table, idx):
                    table._hl_ids = {new_id}
                    return
            self._repaint_rows_from_model(table)
        except Exception:
            logger.exception("_refresh_playing_highlight failed")

    def _content_title(self, title) -> str:
        """Plain-text (markup-stripped) title for a content table's integrated
        border header — e.g. '[b]Album:[/b] X' -> 'Album: X'."""
        try:
            return Text.from_markup(str(title)).plain
        except Exception:
            return str(title)

    def _set_table_title(self, table_id: str, title) -> None:
        """Update the content view's title, shown on #right's frame (streaming
        progress). No-op if the given content table is not the one on screen."""
        try:
            tables = self.query(f"#{table_id}")
            if len(tables) > 0:
                table = tables.first()
                table._view_title = title
                self._refresh_table_title(table)
                # Multi-Add opened on this list while it loaded follows it (D-1).
                sync = getattr(self, "_multi_add_sync", None)
                if callable(sync):
                    sync(table)
        except Exception:
            logger.debug("_set_table_title: ignored exception", exc_info=True)

    def _render_tracks_table(self, title: str, rows: List[Dict], liked_bools: Optional[List[bool]] = None, *, context_uri: Optional[str] = None, context_uris: Optional[List[str]] = None, profile: str = "playlist"):
        right = self._clear_right()
        col_labels, fields = self._TRACKS_PROFILES.get(
            profile, self._TRACKS_PROFILES["playlist"])
        if profile == "playlist" and rows and all(r.get("_added_file") for r in rows):
            # The server gives no «added to the playlist» date: the column shows the file's date.
            col_labels = [_t("In library") if f == "added" else lbl for lbl, f in zip(col_labels, fields)]
        table = self._create_table_with_full_width(
            col_labels, fields, widget_id="tracks_table", fields_attr="_track_fields",
        )
        # The heart's column index depends on whether the narrow fit kept the
        # "dl" column; _heart_col looks it up from the surviving fields.
        fields = getattr(table, "_track_fields", fields)
        table._col_heart = self._heart_col(table)
        table.row_to_uri = {}; table.row_to_title = {}; table.row_to_id = {}
        playing_id = getattr(self, "_now_internal_track_id", None)
        for i, r in enumerate(rows):
            liked = bool(liked_bools and i < len(liked_bools) and liked_bools[i])
            playing = bool(r.get("id") and r.get("id") == playing_id)
            table.add_row(*self._track_cells(r, liked, playing, fields), key=i)
            table.row_to_uri[i] = r["uri"]
            table.row_to_title[i] = f"{r['title']} {GLYPHS['sep']} {r['artist']}"
            if r.get("id"): table.row_to_id[i] = r["id"]
        table._context_uri = context_uri
        table._context_uris = list(context_uris) if context_uris else None
        table._model_rows = rows
        table._hl_ids = {playing_id}
        table._liked_map = {i: (bool(liked_bools[i]) if liked_bools and i < len(liked_bools) else False) for i in range(len(rows))}
        # The borderless table borrows #right's frame (single clean border, no
        # grey bleed): #right shows the title and drops its padding.
        self.right_panel.add_class("table-view")
        table._view_title = title
        self._refresh_table_title(table)
        # A table that lands after the user went elsewhere (Tab, the sidebar…)
        # does not take the focus nor the level from them (_view_focus_guard).
        may_focus = self._view_focus_guard()
        def _after_mount():
            self._restore_kept_cursor(table)
            if may_focus():
                table.focus()
            self._refit_after_mount(table)
        self._mount_in_right(right, table, _after_mount)
        if may_focus():
            self.level = self.LVL_VIEW
        return table

    def _append_track_rows(self, table: DataTable, new_rows: List[Dict]) -> None:
        """Append a page of tracks to an already-rendered tracks table.

        Progressive loaders call this once per fetched page. Going through
        _repaint_rows_from_model instead would re-add every earlier row on each
        page (O(n²) add_row calls on a long playlist) and clear/restore the
        cursor each time; appending only touches the new rows.
        """
        if not new_rows:
            return
        for attr in ("row_to_uri", "row_to_title", "row_to_id"):
            if not hasattr(table, attr):
                setattr(table, attr, {})
        liked_map = getattr(table, "_liked_map", None)
        if liked_map is None:
            liked_map = table._liked_map = {}
        model = getattr(table, "_model_rows", None)
        if model is None:
            model = table._model_rows = []
        start = len(model)
        playing_id = getattr(self, "_now_internal_track_id", None)
        hl = getattr(table, "_hl_ids", None)
        if isinstance(hl, set):
            hl.add(playing_id)
        fields = getattr(table, "_track_fields",
                         ["dl", "heart", "title", "artist", "album", "dur", "added"])
        tokens = self._filter_tokens(getattr(table, "_filter_query", "") or "")
        vis = getattr(table, "_filter_rows", None)
        if tokens and vis is None:
            vis = table._filter_rows = []
        for j, r in enumerate(new_rows):
            i = start + j
            liked = bool(liked_map.get(i, False))
            playing = bool(r.get("id") and r.get("id") == playing_id)
            shown = (not tokens) or self._row_matches_filter(r, tokens)
            if shown and tokens:
                vis.append(i)
            try:
                if not shown:
                    raise _SkipRow
                table.add_row(*self._track_cells(r, liked, playing, fields), key=i)
            except _SkipRow:
                pass
            except Exception:
                heart = shared_text(GLYPHS["heart"], heart_style()) if liked else shared_text("")
                try:
                    table.add_row(heart, r.get("title", ""), key=i)
                except Exception:
                    logger.debug("_append_track_rows: ignored exception", exc_info=True)
            table.row_to_uri[i] = r.get("uri")
            table.row_to_title[i] = f"{r.get('title','')} {GLYPHS['sep']} {r.get('artist','')}"
            if r.get("id"):
                table.row_to_id[i] = r.get("id")
            liked_map.setdefault(i, False)
        model.extend(new_rows)
        ctx = getattr(table, "_context_uris", None)
        if ctx is not None:
            ctx.extend(r.get("uri") for r in new_rows)
        if tokens:
            self._refresh_table_title(table)
        try: table.refresh()
        except Exception: logger.debug("_append_track_rows: ignored exception", exc_info=True)

    def _normalize_id_safe(self, uri):
        try:
            return self.spotify._normalize_track_id(uri) if uri else None
        except Exception:
            return None

    def _fill_track_likes(self, table, rows, still_current) -> None:
        """Paint the hearts of a tracks table whose rows came without liked
        state (Downloaded, Radio). One ``check_saved_tracks`` call for all ids
        (the provider batches it). A local library (YouTube Music) answers from
        memory, so it runs right away; otherwise on a worker thread. Skipped
        when the provider has no likes. ``still_current()`` guards a late
        answer against a newer view."""
        try:
            if not self._cap("can_like"):
                return
        except Exception:
            logger.debug("_fill_track_likes: ignored exception", exc_info=True)
        ids = [r.get("id") for r in rows if isinstance(r, dict) and r.get("id")]
        if not ids:
            return

        def apply(id_to_liked):
            # Not "is the same rows list": s/S replace the model; the map is by id.
            if not still_current() or getattr(table, "parent", None) is None:
                return
            # Map by id, so it holds whatever order s/S or the "/" filter put the rows in.
            table._liked_map = {i: bool(id_to_liked.get(r.get("id"), False))
                                for i, r in enumerate(table._model_rows)}
            self._repaint_rows_from_model(table)

        def lookup():
            try:
                return dict(zip(ids, self.spotify.check_saved_tracks(ids) or []))
            except Exception:
                logger.debug("liked lookup failed")
                return None

        caps = getattr(getattr(self, "spotify", None), "capabilities", None)
        if getattr(caps, "local_library", False) is True:
            res = lookup()
            if res is not None:
                apply(res)
            return

        def worker():
            res = lookup()
            if res is None:
                return
            try:
                self.call_from_thread(apply, res)
            except Exception:
                if not getattr(self, "_closing", False):
                    logger.debug("liked repaint dropped")
        threading.Thread(target=worker, daemon=True).start()

    def _view_load_failed(self, kind, view_id, token) -> None:
        """Worker thread (B3): the view's load failed — replace its "Loading…"
        with a readable error, if the view is still the current one."""
        def paint():
            if self._is_current_view(kind, view_id, token):
                self._clear_right().update(_t("[b]Could not load. Press Ctrl+R to retry.[/b]"))
        try:
            self.call_from_thread(paint)
        except Exception:
            logger.debug("load-failed paint dropped", exc_info=True)

    def _revalidate_liked_column(self, table: DataTable, max_rows: int = 100, force: bool = False):
        try:
            if getattr(table, "id", "") == "search_table":
                return
            if not force and not getattr(self, '_allow_auto_revalidate_likes', False) and not getattr(self, '_force_revalidate_likes_once', False):
                return
            if getattr(self, '_force_revalidate_likes_once', False):
                try: self._force_revalidate_likes_once = False
                except Exception: logger.debug("_revalidate_liked_column: ignored exception", exc_info=True)
            row_keys = [k for k in list(getattr(table, "row_to_id", {}).keys())[:max_rows]
                        if table.row_to_id.get(k)]     # same order as ``ids`` (no shift)
            ids = [table.row_to_id[k] for k in row_keys]
            if not ids:
                return
            view = getattr(self, "_right_view", None)
            prov = self.spotify

            def work():
                # Several HTTP requests with Spotify: never on the UI thread, which
                # froze while they ran (L3-4). Painted only if the view is the same.
                try:
                    bools = prov.check_saved_tracks(ids) or []
                except Exception:
                    logger.exception("The favorites column could not be revalidated.")
                    return

                def paint():
                    if getattr(self, "_right_view", None) != view or not getattr(table, "is_mounted", True):
                        return
                    for rk, liked in zip(row_keys, bools):
                        if liked is None:       # unknown (429/network): keep the heart shown
                            continue
                        self._set_heart_icon(table, rk, bool(liked))
                    table.refresh()
                try:
                    self.call_from_thread(paint)
                except Exception:
                    logger.debug("liked revalidation arrived after the view closed", exc_info=True)
            threading.Thread(target=work, name="spt-revalidate-liked", daemon=True).start()
        except Exception:
            logger.exception("The favorites column could not be revalidated.")

    def _revalidate_saved_column(self, table: DataTable, max_rows: int = 100):
        try:
            if getattr(table, "id", "") != "search_table":
                return
            row_keys = list(getattr(table, "row_to_id", {}).keys())[:max_rows]
            if not row_keys:
                return
            sp = self.spotify.ensure()

            by_type = {"artist": [], "album": [], "episode": [], "podcast": [], "track": [], "playlist": []}
            row_for = {}
            for rk in row_keys:
                rtype = getattr(table, 'row_to_type', {}).get(rk) or ''
                rid = getattr(table, 'row_to_id', {}).get(rk)
                if not rid:
                    try:
                        mr = getattr(table, '_model_rows', [])[rk]
                        rid = (mr or {}).get('id') if isinstance(mr, dict) else None
                    except Exception:
                        rid = None
                if not rid:
                    continue
                rtype = (rtype or '').lower()
                if rtype in ('album', 'single'):   # a "single" row (artist page, /SNG) is an album
                    by_type['album'].append(rid); row_for.setdefault(('album', rid), []).append(rk)
                elif rtype in ('episode',):
                    by_type['episode'].append(rid); row_for.setdefault(('episode', rid), []).append(rk)
                elif rtype in ('podcast', 'show'):
                    by_type['podcast'].append(rid); row_for.setdefault(('podcast', rid), []).append(rk)
                elif rtype in ('artist',):
                    by_type['artist'].append(rid); row_for.setdefault(('artist', rid), []).append(rk)
                elif rtype == 'track':
                    by_type['track'].append(rid); row_for.setdefault(('track', rid), []).append(rk)
                elif rtype == 'playlist' and hasattr(sp, 'current_user_follows_playlists_contains'):
                    by_type['playlist'].append(rid); row_for.setdefault(('playlist', rid), []).append(rk)

            results = {}
            track_checked = False
            logger.debug("_revalidate_saved_column: checking %d rows", len(row_keys))

            def contains(fn, ids, n):
                # B6: the API takes at most 20 album ids / 50 track, show or
                # episode ids per call; a short answer pads with None (unknown).
                out = []
                for i in range(0, len(ids), n):
                    part = ids[i:i + n]
                    vals = list(fn(part) or [])[:len(part)]
                    out.extend(vals + [None] * (len(part) - len(vals)))
                return out
            try:
                if by_type['album']:
                    vals = contains(sp.current_user_saved_albums_contains, by_type['album'], 20)
                    for rid, val in zip(by_type['album'], vals):
                        if val is not None:
                            results[('album', rid)] = bool(val)
            except Exception:
                logger.exception('_revalidate_saved_column: albums contains failed')
            try:
                if by_type['podcast']:
                    vals = contains(sp.current_user_saved_shows_contains, by_type['podcast'], 50)
                    for rid, val in zip(by_type['podcast'], vals):
                        if val is not None:
                            results[('podcast', rid)] = bool(val)
            except Exception:
                logger.exception('_revalidate_saved_column: shows contains failed')
            try:
                if by_type['track']:
                    # B6(c): the only saved lookup of a /TRK search (paint also
                    # fills the liked map from it). The provider's own check when
                    # it has one (its batch size, None = unknown, a bad id retried
                    # alone; Spotify's calls current_user_saved_tracks_contains).
                    cst = getattr(self.spotify, 'check_saved_tracks', None)
                    if callable(cst):
                        vals = list(cst(list(by_type['track'])) or [])
                        vals = vals[:len(by_type['track'])] + [None] * (len(by_type['track']) - len(vals))
                    else:
                        vals = contains(sp.current_user_saved_tracks_contains, by_type['track'], 50)
                    track_checked = True
                    logger.debug("_revalidate_saved_column: tracks contains returned %s", str(vals)[:200])
                    for rid, val in zip(by_type['track'], vals):
                        if val is None:     # unknown (failed check): leave the row as it is
                            continue
                        results[('track', rid)] = bool(val)
            except Exception:
                logger.exception('_revalidate_saved_column: tracks contains failed')
            try:
                if by_type['episode']:
                    vals = contains(sp.current_user_saved_episodes_contains, by_type['episode'], 50)
                    for rid, val in zip(by_type['episode'], vals):
                        if val is not None:
                            results[('episode', rid)] = bool(val)
            except Exception:
                logger.exception('_revalidate_saved_column: episodes contains failed')
            try:
                if by_type['playlist']:
                    vals = sp.current_user_follows_playlists_contains(by_type['playlist'])
                    for rid, val in zip(by_type['playlist'], vals or []):
                        results[('playlist', rid)] = bool(val)
            except Exception:
                logger.exception('_revalidate_saved_column: playlists contains failed')
            try:
                if by_type['artist']:
                    # A3/B6: every page of followed artists; a failed check
                    # raises -> "unknown", the rows keep what they show.
                    followed = self._followed_artist_ids(sp)
                    for rid in by_type['artist']:
                        results[('artist', rid)] = (rid in followed)
            except Exception:
                logger.exception('_revalidate_saved_column: artists check failed')

            def paint():
                try:
                    # P1: if this table came from a token-guarded search, drop
                    # the update when a newer search has superseded it or the
                    # table was removed from the tree. Tables without a search
                    # token (e.g. artist-profile view) are unaffected. A detached
                    # DataTable keeps is_mounted == True, so we test .parent.
                    tok = getattr(table, '_search_token', None)
                    if tok is not None:
                        if tok != getattr(self, '_last_search_worker', None):
                            return
                        if getattr(table, 'parent', None) is None:
                            return
                    col = getattr(table, '_col_saved', 0)
                    if tok is not None and (track_checked or not by_type['track']):
                        # B6(c): the liked map (sort, f, cached heart) of a search
                        # comes from this same lookup; there is no second query.
                        # Same shape as before: every row, True only for a saved
                        # track (unknown counts as not liked); a failed lookup
                        # leaves the map as it was.
                        try:
                            n = len(getattr(table, '_model_rows', None) or []) or len(getattr(table, 'row_to_type', {}) or {})
                            types = getattr(table, 'row_to_type', {}) or {}
                            lm = {i: False for i in range(n)}
                            for (kind, _rid), val in results.items():
                                if kind != 'track':
                                    continue
                                for rk in row_for.get((kind, _rid), []):
                                    if types.get(rk) == 'track':
                                        lm[rk] = bool(val)
                            table._liked_map = lm
                        except Exception:
                            logger.exception('_revalidate_saved_column: liked map failed')
                    try:
                        model_rows = getattr(table, '_model_rows', None)
                        if isinstance(model_rows, list):
                            for key, val in results.items():
                                rows = row_for.get(key, [])
                                for rk in rows:
                                    try:
                                        if rk is not None and rk < len(model_rows) and isinstance(model_rows[rk], dict):
                                            model_rows[rk]['saved'] = bool(val)
                                            logger.debug("_revalidate_saved_column: marked model_rows[%s] saved=%s", rk, bool(val))
                                    except Exception:
                                        logger.exception('_revalidate_saved_column: could not set model_rows saved flag for rk=%s', rk)
                            try:
                                self._repaint_rows_from_model(table)
                            except Exception:
                                logger.exception('_revalidate_saved_column: repaint rows failed')
                        else:
                            for key, val in results.items():
                                rows = row_for.get(key, [])
                                for rk in rows:
                                    cell = shared_text(GLYPHS["heart"], heart_style()) if val else shared_text("")
                                    try:
                                        table.update_cell(rk, col, cell)
                                        logger.debug("_revalidate_saved_column: painted fallback row=%s col=%s val=%s", rk, col, val)
                                    except Exception:
                                        logger.exception('_revalidate_saved_column: fallback paint failed for row=%s col=%s', rk, col)
                    except Exception:
                        logger.exception('_revalidate_saved_column: paint loop failed')
                except Exception:
                    logger.exception('_revalidate_saved_column: paint failed')

            try:
                self.call_from_thread(paint)
            except Exception:
                if getattr(self, '_closing', False):
                    logger.debug("saved-column repaint dropped during teardown")
                else:
                    logger.exception("saved-column repaint: call_from_thread failed")
        except Exception:
            logger.exception('_revalidate_saved_column failed')

    def _set_heart_icon(self, table: DataTable, row_key, liked: bool):
        """Repaint one row's heart in place.

        Addressed by *coordinate*: `update_cell` takes a column **key**, and
        this passed it the column index instead, so both the call and its
        fallback raised and were swallowed — the function silently did nothing
        and every in-place heart update (per-batch playlist hearts, the `f`
        toggle, liked-column revalidation) left the row unchanged until some
        later full repaint happened to fix it.
        """
        if getattr(table, "id", "") == "search_table":
            return
        cell = shared_text(GLYPHS["heart"], heart_style()) if liked else shared_text("")
        col = self._heart_col(table)
        try:
            row = table.get_row_index(row_key)
        except Exception:
            # Rows are keyed by their position, so the key doubles as the index
            # — unless the "/" filter hides rows: then a missing key is a row
            # that is not on screen, and there is nothing to repaint.
            if getattr(table, "_filter_rows", None) is not None:
                key = getattr(row_key, "value", row_key)
                row = self._model_to_display_row(table, key) if isinstance(key, int) else None
            else:
                row = row_key if isinstance(row_key, int) else None
        if row is None:
            return
        try:
            table.update_cell_at(Coordinate(row, col), cell)
        except Exception:
            logger.debug("could not repaint the heart at row %s", row)
            return
        try: table.refresh()
        except Exception: logger.debug("_set_heart_icon: ignored exception", exc_info=True)

    def _restore_table_view(self, table: DataTable, cur_coord, saved_y: int, n_rows: int):
        """Restore the cursor row + vertical scroll after a full repaint. Textual
        resets both to the top on ``clear()``; without this the user is yanked
        back to the start whenever likes load, a like is toggled, or the playing
        row highlight moves. ``cursor_row`` has no setter (assigning it silently
        fails) and ``scroll_to_row`` does not exist in this Textual, so we use
        ``move_cursor(scroll=False)`` + ``scroll_to(animate=False)``."""
        if n_rows <= 0:
            return
        try:
            if cur_coord is not None:
                row = max(0, min(int(getattr(cur_coord, "row", 0) or 0), n_rows - 1))
                col = int(getattr(cur_coord, "column", 0) or 0)
                table.move_cursor(row=row, column=col, animate=False, scroll=False)
        except Exception:
            logger.debug("restore cursor failed")
        try:
            table.scroll_to(y=saved_y, animate=False)
        except Exception:
            logger.debug("restore scroll failed")

    def _repaint_rows_from_model(self, table: DataTable):
        if not hasattr(table, "_model_rows"):
            return
        cur_coord = None
        try:
            cur_coord = getattr(table, "cursor_coordinate", None)
        except Exception:
            cur_coord = None
        saved_y = 0
        try:
            saved_y = int(getattr(getattr(table, "scroll_offset", None), "y", 0) or 0)
        except Exception:
            saved_y = 0

        table.clear()
        rows = getattr(table, "_model_rows", [])
        liked_map = getattr(table, "_liked_map", {})
        if not hasattr(table, "row_to_uri"):
            table.row_to_uri = {}
        if not hasattr(table, "row_to_title"):
            table.row_to_title = {}
        if not hasattr(table, "row_to_id"):
            table.row_to_id = {}
        if not hasattr(table, "row_to_type"):
            table.row_to_type = {}
        if not hasattr(table, "row_to_obj"):
            table.row_to_obj = {}

        if getattr(table, "id", "") == "search_table":
            fields = getattr(table, "_search_fields",
                             ["saved", "type", "title", "artist", "album", "dur", "source"])
            vis = table._filter_rows = self._visible_indices(table, rows)
            shown = None if vis is None else set(vis)
            for i, r in enumerate(rows):
                try:
                    if shown is not None and i not in shown:
                        raise _SkipRow
                    table.add_row(*self._search_cells(r, fields), key=i)
                except _SkipRow:
                    pass
                except Exception:
                    saved_cell = Text(GLYPHS["heart"], style=heart_style()) if r.get('saved', False) else Text("")
                    try:
                        table.add_row(saved_cell, (r.get("type") or "").upper(), r.get("title", ""), key=i)
                    except Exception:
                        logger.debug("_repaint_rows_from_model: ignored exception", exc_info=True)
                table.row_to_uri[i] = r.get("uri")
                table.row_to_title[i] = f"{r.get('title','')} {GLYPHS['sep']} {r.get('artist','')}"
                if r.get("id"):
                    table.row_to_id[i] = r.get("id")
                table.row_to_type[i] = r.get("type")
                table.row_to_obj[i] = r.get("raw")
            try: table.refresh()
            except Exception: logger.debug("_repaint_rows_from_model: ignored exception", exc_info=True)
            self._restore_table_view(table, cur_coord, saved_y, len(rows) if vis is None else len(vis))
            return

        if getattr(table, "id", "") == "devices_table":
            fields = getattr(table, "_device_fields", None) or ["mark", "title", "device_type"]
            vis = table._filter_rows = self._visible_indices(table, rows)
            shown = None if vis is None else set(vis)
            for i, r in enumerate(rows):
                if shown is None or i in shown:
                    try:
                        table.add_row(*[r.get(f, "") for f in fields], key=i)
                    except Exception:
                        logger.debug("_repaint_rows_from_model: ignored exception", exc_info=True)
            try: table.refresh()
            except Exception: logger.debug("_repaint_rows_from_model: ignored exception", exc_info=True)
            self._restore_table_view(table, cur_coord, saved_y, len(rows) if vis is None else len(vis))
            return

        if getattr(table, "id", "") == "queue_table":
            fields = getattr(table, "_queue_fields", None) or [
                "num", "dl", "heart", "title", "artist", "album", "dur", "source"]
            # Position among the real tracks (headers excluded) = what the
            # provider's queue() lists; keyed by model index like every map.
            table.row_to_qpos = {}
            n = 0
            for i, r in enumerate(rows):
                if not r.get("_header"):
                    table.row_to_qpos[i] = n
                    n += 1
            vis = table._filter_rows = self._visible_indices(table, rows)
            shown = None if vis is None else set(vis)
            liked_map = getattr(table, "_liked_map", {}) or {}
            for i, r in enumerate(rows):
                if liked_map.get(i) is not None and not r.get("_header"):
                    r["liked"] = bool(liked_map[i])
                if shown is None or i in shown:
                    try:
                        table.add_row(*self._queue_cells(r, i, fields), key=i)
                    except Exception:
                        logger.debug("_repaint_rows_from_model: ignored exception", exc_info=True)
                table.row_to_uri[i] = r.get("uri")
                table.row_to_title[i] = f"{r.get('title','')} {GLYPHS['sep']} {r.get('artist','')}"
                tid = r.get("id") or self._normalize_id_safe(r.get("uri"))
                if tid and not r.get("_header"):
                    table.row_to_id[i] = tid
            try: table.refresh()
            except Exception: logger.debug("_repaint_rows_from_model: ignored exception", exc_info=True)
            self._restore_table_view(table, cur_coord, saved_y, len(rows) if vis is None else len(vis))
            return

        if getattr(table, "_panel_key", None) == "songs":
            # Combined-search Songs panel: 2 columns (heart + "Title — Artist").
            # Kept in sync here so a favourite toggle / liked lookup repaints its
            # heart without mangling the compact single-line layout.
            for i, r in enumerate(rows):
                liked = bool(liked_map.get(i, False))
                heart = shared_text(GLYPHS["heart"], heart_style()) if liked else shared_text("")
                title = r.get("title", "") or ""
                artist = r.get("artist", "") or ""
                line = f"{title} {GLYPHS['sep']} {artist}" if artist else title
                try:
                    table.add_row(heart, line, key=i)
                except Exception:
                    logger.debug("_repaint_rows_from_model: ignored exception", exc_info=True)
                table.row_to_uri[i] = r.get("uri")
                table.row_to_title[i] = f"{title} {GLYPHS['sep']} {artist}"
                if r.get("id"):
                    table.row_to_id[i] = r.get("id")
                table.row_to_type[i] = r.get("type")
            try: table.refresh()
            except Exception: logger.debug("_repaint_rows_from_model: ignored exception", exc_info=True)
            self._restore_table_view(table, cur_coord, saved_y, len(rows))
            return

        if getattr(table, "_panel_key", None) in ("artists", "albums", "playlists"):
            # Combined-search Artists / Albums / Playlists panels: ONE column with the name (no heart).
            # They used to fall through to the generic track layout below, whose several cells did not
            # fit the single column: every row failed to add and the panel came back EMPTY after a
            # like / follow / save.
            pk = table._panel_key
            for i, r in enumerate(rows):
                try:
                    table.add_row(self._grid_line(pk, r), key=i)
                except Exception:
                    logger.exception("search panel row repaint failed")
                table.row_to_uri[i] = r.get("uri")
                table.row_to_title[i] = f"{r.get('title','')} {GLYPHS['sep']} {r.get('artist','')}"
                if r.get("id"):
                    table.row_to_id[i] = r.get("id")
                table.row_to_type[i] = r.get("type")
                table.row_to_obj[i] = r.get("raw")
            try: table.refresh()
            except Exception: logger.debug("_repaint_rows_from_model: ignored exception", exc_info=True)
            self._restore_table_view(table, cur_coord, saved_y, len(rows))
            return

        playing_id = getattr(self, "_now_internal_track_id", None)
        table._hl_ids = {playing_id}
        fields = getattr(table, "_track_fields", ["dl", "heart", "title", "artist", "album", "dur", "added"])
        vis = table._filter_rows = self._visible_indices(table, rows)
        shown = None if vis is None else set(vis)
        for i, r in enumerate(rows):
            liked = bool(liked_map.get(i, False))
            playing = bool(r.get("id") and r.get("id") == playing_id)
            try:
                if shown is not None and i not in shown:
                    raise _SkipRow
                table.add_row(*self._track_cells(r, liked, playing, fields), key=i)
            except _SkipRow:
                pass
            except Exception:
                heart = shared_text(GLYPHS["heart"], heart_style()) if liked else shared_text("")
                try:
                    table.add_row(heart, r.get("title", ""), key=i)
                except Exception:
                    logger.debug("_repaint_rows_from_model: ignored exception", exc_info=True)
            table.row_to_uri[i] = r.get("uri")
            table.row_to_title[i] = f"{r.get('title','')} {GLYPHS['sep']} {r.get('artist','')}"
            if r.get("id"):
                table.row_to_id[i] = r.get("id")

        self._restore_table_view(table, cur_coord, saved_y, len(rows) if vis is None else len(vis))

        try: table.refresh()
        except Exception: logger.debug("_repaint_rows_from_model: ignored exception", exc_info=True)

    def _open_url_in_browser(self, url: str) -> bool:
        """Open ``url`` with the shared opener (open_command / SPT_OPEN_COMMAND,
        else the platform's: abrir/xdg-open, open, webbrowser). False (logged) if
        nothing could open it — callers then show the URL instead."""
        if not url:
            return False
        from ..system.opener import OpenURLError, open_url
        try:
            open_url(url)
            self._last_open_error = ""
            return True
        except OpenURLError as exc:
            logger.warning("could not open %s: %s", url.split("?")[0], exc)
            self._last_open_error = str(exc)
            return False

    _PLAY_ROW_DEBOUNCE_S = 0.8

    def _play_row(self, row_key, table: DataTable):
        req = getattr(self, "_require_cap", None)
        if callable(req) and not req("can_play"):
            return
        # One Enter reaches here twice (the app's own "open" binding and the table's
        # RowSelected message). The second call used to reload the whole queue ~0.2 s
        # after the first: with mpv the track started, was aborted and restarted from
        # the beginning. Same row on the same table within the window = same Enter.
        now = time.monotonic()
        rk = str(getattr(row_key, "value", row_key))
        last = getattr(self, "_last_play_row", None)
        if last and last[0] == (id(table), rk) and now - last[1] < self._PLAY_ROW_DEBOUNCE_S:
            return
        self._last_play_row = ((id(table), rk), now)
        foreign = self._unified_foreign_row(table, row_key) if hasattr(self, "_unified_foreign_row") else None
        if foreign is not None:
            self._unified_play_foreign(foreign)    # a song from another provider (unified search)
            return
        try:
            ctx_uri = getattr(table, "_context_uri", None)
            ctx_list = getattr(table, "_context_uris", None)

            def resolve_index(rk):
                # DataTable.RowSelected hands a RowKey; its value is the model
                # index (rows are keyed by it, filtered or not).
                rk = getattr(rk, "value", rk)
                try:
                    return int(rk)
                except Exception:
                    logger.debug("resolve_index: ignored exception", exc_info=True)
                try:
                    for k in (getattr(table, 'row_to_uri', {}) or {}):
                        if str(k) == str(rk):
                            try:
                                return int(k)
                            except Exception:
                                return k
                except Exception:
                    logger.debug("resolve_index: ignored exception", exc_info=True)
                try:
                    cur = self._get_cursor_row(table)
                    if cur is not None:
                        return int(cur)
                except Exception:
                    logger.debug("resolve_index: ignored exception", exc_info=True)
                try:
                    u = getattr(table, 'row_to_uri', {}).get(rk) or getattr(table, 'row_to_id', {}).get(rk)
                    if u and ctx_list and u in ctx_list:
                        return int(ctx_list.index(u))
                except Exception:
                    logger.debug("resolve_index: ignored exception", exc_info=True)
                return rk

            resolved_key = resolve_index(row_key)
            uri = getattr(table, 'row_to_uri', {}).get(resolved_key)
            if not uri and ctx_list is not None:
                try:
                    if isinstance(resolved_key, int) and 0 <= resolved_key < len(ctx_list):
                        uri = ctx_list[resolved_key]
                except Exception:
                    uri = None
            title = getattr(table, 'row_to_title', {}).get(resolved_key, '') or getattr(table, 'row_to_title', {}).get(row_key, "")

            # Debounce accidental double-triggers (mouse + Enter) on the same row.
            try:
                last = getattr(self, '_last_played', None) or {}
                if uri and last.get('uri') and str(uri) == str(last.get('uri')) and (time.time() - float(last.get('ts') or 0)) < 0.8:
                    return
            except Exception:
                logger.debug("resolve_index: ignored exception", exc_info=True)

            # Cached shuffle state — no blocking get_playback() on the UI thread.
            was_shuffle = bool(getattr(self, '_now_shuffle', False))
            idx = resolve_index(row_key)
            # A playlist row knows its position in the playlist; once the view is
            # sorted that differs from the row index, and the context offset
            # must use the playlist position.
            ctx_pos = idx
            try:
                mr = (getattr(table, '_model_rows', None) or [])[int(idx)]
                if isinstance(mr, dict) and isinstance(mr.get('_pos'), int):
                    ctx_pos = mr['_pos']
            except Exception:
                logger.debug("resolve_index: ignored exception", exc_info=True)

            def announce(msg, warn=False):
                try:
                    self.call_from_thread(lambda: self._notify(msg, warn=warn))
                except Exception:
                    logger.debug("announce: ignored exception", exc_info=True)

            # What the queue view calls the context ("Next from: <name>", its Source label).
            try:
                # A view can name itself for the queue ("Downloaded", "Radio: X",
                # the artist) instead of its full frame title with counters.
                ctx_name = getattr(table, '_queue_name', None) or self._content_title(
                    getattr(table, '_pl_base_title', None) or getattr(table, '_view_title', None) or '')
                play_context = {'name': ctx_name, 'source': self._queue_source_label(table) or 'Playlist'}
            except Exception:
                play_context = None

            def worker():
                if play_context is not None:
                    self._play_context = play_context
                remember = getattr(self, "_remember_played_rows", None)
                if callable(remember):
                    remember(getattr(table, "_model_rows", None))
                try:
                    if ctx_uri is not None:
                        try:
                            self.spotify.start_playback(context_uri=ctx_uri, offset={"position": int(ctx_pos)})
                            # resolved_key: the table indexes by int, a RowKey found nothing (L3-9).
                            self._last_played = {'uri': getattr(table, 'row_to_uri', {}).get(resolved_key)
                                                 or uri or None, 'ts': time.time()}
                            announce(_t("[b]Playing from playlist:[/b] {}", rich_escape(title)))
                            return
                        except Exception:
                            logger.exception("start_playback with context_uri failed; falling back")

                    # A context list that does not cover this row (the artist
                    # page: only its top tracks form the list) plays just the row.
                    in_ctx = True
                    try:
                        in_ctx = 0 <= int(idx) < len(ctx_list or [])
                    except Exception:
                        in_ctx = True
                    if ctx_list and in_ctx:
                        try:
                            ordered = ctx_list[int(idx):] + ctx_list[:int(idx)]
                        except Exception:
                            u = getattr(table, 'row_to_uri', {}).get(row_key)
                            if u and u in ctx_list:
                                i2 = ctx_list.index(u); ordered = ctx_list[i2:] + ctx_list[:i2]
                            else:
                                ordered = list(ctx_list)
                        if was_shuffle: self.spotify.shuffle(False)
                        try:
                            self.spotify.start_playback(uris=ordered)
                            self._last_played = {'uri': ordered[0] if ordered else None, 'ts': time.time()}
                        finally:
                            if was_shuffle: self.spotify.shuffle(True)
                        # B14: a long list is sent in parts by the provider
                        # (play_window_tick); nothing is left out.
                        announce(_t("[b]Playing list:[/b] {}", rich_escape(title)))
                        return

                    if uri:
                        if was_shuffle: self.spotify.shuffle(False)
                        try:
                            self.spotify.start_playback(uris=[uri])
                            self._last_played = {'uri': uri, 'ts': time.time()}
                        finally:
                            if was_shuffle: self.spotify.shuffle(True)
                        announce(_t("[b]Playing:[/b] {}", rich_escape(title)))
                except Exception as err:
                    logger.exception("_play_row worker failed")
                    announce(_t("[b]Could not play:[/b] {}", rich_escape(playback_reason(err))), warn=True)

            threading.Thread(target=worker, daemon=True).start()
        except Exception as err:
            try:
                self._notify(_t("[b]Could not play:[/b] {}", rich_escape(playback_reason(err))), warn=True)
            except Exception:
                logger.debug("worker: ignored exception", exc_info=True)
            logger.exception("_play_row failed")

    def _sync_liked_state_across_tables(self, track_id: str, liked: bool):
        patch = getattr(self, "_patch_playlist_cache_liked", None)
        if callable(patch):
            try:
                patch(track_id, liked)    # P1: a reopen from the cache shows it right
            except Exception:
                logger.debug("playlist cache heart patch failed", exc_info=True)
        try:
            tables = list(self.query(DataTable))
        except Exception:
            tables = []
        for table in tables:
            try:
                row_to_id = getattr(table, "row_to_id", {}) or {}

                changed = False
                hit = []
                for rk, tid in list(row_to_id.items()):
                    if tid == track_id:

                        try:
                            if not hasattr(table, '_liked_map') or table._liked_map is None:
                                table._liked_map = {}
                            table._liked_map[rk] = bool(liked)
                            changed = True
                            hit.append(rk)
                        except Exception:
                            logger.debug("_sync_liked_state_across_tables: ignored exception", exc_info=True)

                if changed:
                    try:
                        # Only those rows on a tracks table (a full repaint of a long list took ~1 s).
                        if not self._repaint_track_rows(table, hit):
                            self._repaint_rows_from_model(table)
                    except Exception:
                        try: table.refresh()
                        except Exception: logger.debug("_sync_liked_state_across_tables: ignored exception", exc_info=True)
            except Exception:
                logger.exception("Error updating table for track %s", track_id)
