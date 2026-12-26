"""Search: query building, dispatch and result rendering."""

from __future__ import annotations

import time
import threading
from typing import Dict, List, Optional

from textual.widgets import DataTable
from textual.css.query import NoMatches
from ..ui.keymap import esc as rich_escape  # Textual-safe: escapes every "[" (A5/C5)
from rich.text import Text

try:
    import requests
except Exception:
    requests = None
try:
    import pyfiglet
except Exception:
    pyfiglet = None

from ..i18n import t as _t
from ..config import logger
from ..constants import GLYPHS
from ..ui.theming import heart_style
from .search_grid import SearchGridMixin


class SearchMixin(SearchGridMixin):
    # Per-panel cap for the combined (no-prefix) 2x2 dashboard: each of Songs /
    # Artists / Albums / Playlists is filled with up to this many results.
    GRID_LIMIT = 20

    def _build_search_query(self, raw: str) -> str:
        parts = raw.split()
        tokens = []
        for p in parts:
            if ":" in p:
                k, v = p.split(":", 1)
                k = k.lower()
                if k in {"artist","album","title","year","label","isrc"} and v:
                    tokens.append(f"{k}:{v}")
                else:
                    tokens.append(p)
            else:
                tokens.append(p)
        return " ".join(tokens)

    def _parse_forced_type(self, raw: str):
        """Pull a leading /TRK, /ART, ... type filter off the query. Returns
        (forced_type or None, cleaned_query)."""
        mapping = {'TRK': 'track', 'ART': 'artist', 'ALB': 'album', 'PLY': 'playlist',
                   'SNG': 'single', 'EPS': 'episode', 'PDC': 'podcast'}
        try:
            parts = raw.split(None, 1)
            if parts and parts[0].startswith('/') and len(parts[0]) > 1:
                code = parts[0][1:].upper()
                if code in mapping:
                    return mapping[code], (parts[1] if len(parts) > 1 else '')
        except Exception:
            logger.debug("_parse_forced_type: ignored exception", exc_info=True)
        return None, raw

    def _begin_search_feedback(self, raw: str, token: int):
        """Immediate on-submit feedback (UI thread): drop the previous view so no
        stale table hides the state, show a clear 'Searching for: <query>', and
        schedule a one-shot 'taking longer' update tied to this token via a
        Textual timer (no extra thread; stops on teardown)."""
        try:
            # If a reusable results widget is already up (the 2x2 grid or the
            # single table), keep it mounted — the upcoming render refills it in
            # place. Clearing it here would schedule an async removal that races
            # the re-fill; the grid's larger widget tree removes over several
            # cycles and would vanish on a Ctrl+R / back-to-back search. When
            # nothing reusable is up (Welcome / another view), clear and show the
            # immediate 'Searching for:' feedback. _clear_right() resets
            # _searching_token, so mark this search active right after either way.
            reusable = (len(self.query("#search_grid")) > 0
                        or len(self.query("#search_table")) > 0)
            if reusable:
                # Keep the current results mounted (clearing would race the
                # re-fill and blank the grid) but show a searching indicator on
                # the frame, so a search started from within a results view still
                # gives immediate visual feedback.
                try:
                    self._search_prev_title = self.right_panel.border_title
                    self.right_panel.border_title = _t("Searching: {} …", rich_escape(raw))
                except Exception: logger.debug("_begin_search_feedback: ignored exception", exc_info=True)
            else:
                self._clear_right().update(_t("[b]Searching for:[/b] {}", rich_escape(raw)))
            self._searching_token = token
        except Exception:
            logger.exception("_begin_search_feedback failed")

        def _slow():
            if (getattr(self, "_closing", False)
                    or getattr(self, "_searching_token", None) != token
                    or getattr(self, "_last_search_worker", None) != token
                    or getattr(self, "_search_rendered_token", None) == token):
                return
            try:
                if (len(self.query("#search_grid")) > 0
                        or len(self.query("#search_table")) > 0):
                    self.right_panel.border_title = _t("Searching: {} (taking longer) …", rich_escape(raw))
                else:
                    self.right_panel.update(
                        _t("[b]Searching for:[/b] {}\n"
                           "[dim]This is taking longer than expected…[/dim]", rich_escape(raw)))
            except Exception:
                logger.debug("_slow: ignored exception", exc_info=True)
        try:
            self.set_timer(6.0, _slow)
        except Exception:
            logger.debug("_slow: ignored exception", exc_info=True)

    def _search_mark(self, token):
        """The key count when search ``token`` was submitted (now, if unknown)."""
        m = getattr(self, "_search_input_mark", None)
        return m[1] if m and m[0] == token else self._input_mark()

    def _dispatch_search(self, raw: str, forced_type: Optional[str] = None):
        """Start a search from the UI thread (submit or Ctrl+R): assign the token
        synchronously so submit order wins, show immediate feedback, then run the
        query on a worker with that token."""
        raw = (raw or "").strip()
        if not raw:
            return
        self._leave_lyrics_mode()   # running a search exits lyrics
        cleaned = raw
        if forced_type is None:
            forced_type, cleaned = self._parse_forced_type(raw)
            if forced_type and not cleaned.strip():
                # "/TRK" alone: an empty search answered "Search failed" (F3E-15).
                self._notify(_t("Type something after {}.", rich_escape(raw.split(None, 1)[0])), warn=True)
                return
        self._search_seq = int(getattr(self, "_search_seq", 0)) + 1
        token = self._search_seq
        self._last_search_worker = token
        self._search_rendered_token = None
        # Keys pressed from here on are the user's: the results must not take the
        # focus from where they go meanwhile (_search_mark / _view_focus_guard).
        self._search_input_mark = (token, self._input_mark())
        self._begin_search_feedback(raw, token)
        self._start_search_spinner(token, raw)
        everywhere = self._unified_query(raw) if hasattr(self, "_unified_query") else None
        if everywhere:
            threading.Thread(target=self._unified_search, args=(everywhere, raw, token),
                             name="spt-unified-search", daemon=True).start()
            return
        q = self._build_search_query(cleaned)
        threading.Thread(target=self._do_search, args=(q, raw, forced_type, token), daemon=True).start()

    def _do_search(self, q: str, raw: str, force_type: Optional[str] = None, my_search_token: Optional[int] = None):
        try:
            # The token is normally assigned on the UI thread at submit (so submit
            # order == token order); _dispatch_search also sets _searching_token.
            # Assign both here for any direct caller that bypasses that path.
            if my_search_token is None:
                self._search_seq = int(getattr(self, "_search_seq", 0)) + 1
                my_search_token = self._search_seq
                self._last_search_worker = my_search_token
                self._searching_token = my_search_token
            if force_type == 'track':
                res = self.spotify.ensure().search(q, type='track', limit=25) or {}
                res = {'tracks': res.get('tracks') or {}}
            elif force_type == 'artist':
                res = self.spotify.ensure().search(q, type='artist', limit=25) or {}
                res = {'artists': res.get('artists') or {}}
            elif force_type == 'album' or force_type == 'single':
                res = self.spotify.ensure().search(q, type='album', limit=25) or {}
                res = {'albums': res.get('albums') or {}}
            elif force_type == 'playlist':
                res = self.spotify.ensure().search(q, type='playlist', limit=25) or {}
                res = {'playlists': res.get('playlists') or {}}
            elif force_type == 'episode':
                res = self.spotify.ensure().search(q, type='episode', limit=25) or {}
                res = {'episodes': res.get('episodes') or {}}
            elif force_type == 'podcast':
                res = self.spotify.ensure().search(q, type='show', limit=25) or {}
                res = {'shows': res.get('shows') or {}}
            else:
                # Combined (no-prefix) search: fill each of the four panels
                # (Songs / Artists / Albums / Playlists) with up to GRID_LIMIT
                # results each. Podcasts/episodes are intentionally not requested
                # here; they remain reachable via /PDC and /EPS. The calls stay
                # sequential on the shared spotipy session (no parallel calls on
                # one session).
                gl = self.GRID_LIMIT
                # B8: one request per kind; keep what worked and retry only what
                # failed, once — never after a 429 (it would only extend it).
                kinds = [('track', 'tracks'), ('album', 'albums'), ('artist', 'artists'), ('playlist', 'playlists')]
                got, failed, limited = {}, [], False
                for attempt in (0, 1):
                    todo = [k for k in kinds if k[1] not in got] if attempt else kinds
                    if attempt and (limited or not todo):
                        break
                    failed = []
                    for typ, key in todo:
                        if limited:
                            failed.append(key)
                            continue
                        try:
                            got[key] = (self.spotify.ensure().search(q, type=typ, limit=gl) or {}).get(key)
                        except Exception as exc:
                            failed.append(key)
                            if getattr(exc, 'http_status', None) == 429:
                                limited = True
                            logger.warning("search %s failed: %s", typ, exc)
                # Every request failed -> this is an error, not zero results.
                if len(failed) >= len(kinds):
                    raise RuntimeError("all search requests failed")
                res = {key: got.get(key) or {'items': []} for _, key in kinds}
        except Exception:
            logger.exception("search failed")
            def show_err():
                # Superseded by a newer search, or the user left Search: don't paint.
                if (getattr(self, '_last_search_worker', None) != my_search_token
                        or getattr(self, '_searching_token', None) != my_search_token):
                    return
                self._search_rendered_token = my_search_token
                self._clear_right().update(
                    _t("[b]Search failed for:[/b] {}\n"
                       "[dim]Press Enter to try again.[/dim]", rich_escape(raw)))
            try:
                self.call_from_thread(show_err)
            except Exception:
                if getattr(self, '_closing', False):
                    logger.debug("search error paint dropped during teardown")
                else:
                    logger.exception("search error paint: call_from_thread failed")
            return

        # Drop the render if the app is closing: scheduling a callback on a
        # torn-down loop otherwise raises an unhandled RuntimeError out of this
        # worker (and leaks an un-awaited coroutine). P9.
        if getattr(self, '_closing', False):
            return
        try:
            self.call_from_thread(lambda: self._render_search_results(res, raw, force_type, my_search_token))
        except Exception:
            logger.debug("search render dropped during teardown")

    def _render_search_results(self, res, raw, force_type, my_search_token):
        # Drop stale renders before touching any widget. A newer search advances
        # _last_search_worker; leaving Search (escape / opening another view)
        # clears _searching_token via _clear_right. Either means this render must
        # not paint (never over a newer search or over the menu).
        try:
            if my_search_token is not None and (
                    getattr(self, '_last_search_worker', None) != my_search_token
                    or getattr(self, '_searching_token', None) != my_search_token):
                return
        except Exception:
            logger.debug("_render_search_results: ignored exception", exc_info=True)
        try:
            # Do NOT clear the right panel here: the render methods below reuse an
            # existing #search_grid / #search_table in place (else they clear and
            # mount fresh). Clearing first would schedule the reusable widget for
            # async removal and race the re-fill (the grid would vanish on a
            # Ctrl+R / back-to-back search).
            if not res:
                self._clear_right().update(_t("[b]No results:[/b] {}", rich_escape(raw)))
                # Mark rendered so the 8s watchdog won't overwrite this message.
                try:
                    self._search_rendered_token = my_search_token
                except Exception:
                    logger.debug("_render_search_results: ignored exception", exc_info=True)
                return
            rows = []
            ids = []
            artist_rows = []
            album_rows = []
            track_rows = []
            playlist_rows = []
            episode_rows = []
            show_rows = []

            tracks = (res.get("tracks") or {}).get("items", [])
            for tr in tracks:
                if not tr:
                    continue
                item = {
                    "type": "track",
                    "id": tr.get("id"),
                    "uri": tr.get("uri"),
                    "title": tr.get("name") or _t("(no title)"),
                    "artist": ", ".join(a.get("name", "") for a in tr.get("artists", [])),
                    "album": (tr.get("album") or {}).get("name", ""),
                    "dur": self.spotify.fmt_duration(tr.get("duration_ms") or 0),
                    "raw": tr,
                }
                track_rows.append(item)
                if tr.get("id"): ids.append(tr.get("id"))

            albums = (res.get("albums") or {}).get("items", [])
            for a in albums:
                if not a:
                    continue
                item = {
                    "type": "album",
                    "id": a.get("id"),
                    "uri": a.get("uri"),
                    "title": a.get("name"),
                    "artist": ", ".join([x.get("name", "") for x in (a.get("artists") or [])]),
                    "album": "",
                    "dur": "",
                    "raw": a,
                }
                album_rows.append(item)

            artists = (res.get("artists") or {}).get("items", [])
            for ar in artists:
                if not ar:
                    continue
                item = {
                    "type": "artist",
                    "id": ar.get("id"),
                    "uri": ar.get("uri"),
                    "title": ar.get("name"),
                    "artist": "",
                    "album": "",
                    "dur": "",
                    "raw": ar,
                }
                artist_rows.append(item)

            plays = (res.get("playlists") or {}).get("items", [])
            for p in plays:
                if not p:
                    continue
                item = {
                    "type": "playlist",
                    "id": p.get("id"),
                    "uri": p.get("uri"),
                    "title": p.get("name"),
                    "artist": (p.get("owner") or {}).get("display_name", ""),
                    "album": "",
                    "dur": "",
                    "raw": p,
                }
                playlist_rows.append(item)

            episodes = (res.get("episodes") or {}).get("items", [])
            for ep in episodes:
                if not ep:
                    continue
                try:
                    show = (ep.get('show') or {})
                except Exception:
                    show = {}
                item = {
                    "type": "episode",
                    "id": ep.get("id"),
                    "uri": ep.get("uri"),
                    "title": ep.get("name") or _t("(no title)"),
                    "artist": (show.get("name") or ""),
                    "album": (show.get("name") or ""),
                    "dur": self.spotify.fmt_duration(ep.get("duration_ms") or 0),
                    "raw": ep,
                }
                episode_rows.append(item)

            shows = (res.get("shows") or {}).get("items", [])
            for s in shows:
                if not s:
                    continue
                item = {
                    "type": "podcast",
                    "id": s.get("id"),
                    "uri": s.get("uri"),
                    "title": s.get("name"),
                    "artist": s.get("publisher", ""),
                    "album": "",
                    "dur": "",
                    "raw": s,
                }
                show_rows.append(item)

            if force_type:
                # A prefix search shows one specialized type and keeps the larger
                # fetched limit (25); the tight combined caps must not apply here.
                pass
            else:
                # Combined (no-prefix) view: fill each panel up to GRID_LIMIT,
                # and no podcasts/episodes (reachable only via /PDC and /EPS).
                gl = self.GRID_LIMIT
                artist_rows = artist_rows[:gl]
                album_rows = album_rows[:gl]
                track_rows = track_rows[:gl]
                playlist_rows = playlist_rows[:gl]
                show_rows = []
                episode_rows = []

            exact_artist_ids = [ar['raw'].get('id') for ar in artist_rows if (ar.get('title','').strip().lower() == (raw or '').strip().lower()) and ar.get('raw')]
            if exact_artist_ids:
                ea_set = {x for x in exact_artist_ids if x}
                ordered = []

                for ar in artist_rows:
                    if ar.get('raw') and ar['raw'].get('id') in ea_set:
                        ordered.append(ar)

                for al in album_rows:
                    try:
                        a_artists = [x.get('id') for x in (al.get('raw',{}).get('artists') or [])]
                    except Exception:
                        a_artists = []
                    if any(aid in ea_set for aid in a_artists):
                        ordered.append(al)

                for tr in track_rows:
                    try:
                        t_artists = [x.get('id') for x in (tr.get('raw',{}).get('artists') or [])]
                    except Exception:
                        t_artists = []
                    if any(tid in ea_set for tid in t_artists):
                        ordered.append(tr)

                for ar in artist_rows:
                    if not (ar.get('raw') and ar['raw'].get('id') in ea_set):
                        ordered.append(ar)

                for al in album_rows:
                    try:
                        a_artists = [x.get('id') for x in (al.get('raw',{}).get('artists') or [])]
                    except Exception:
                        a_artists = []
                    if not any(aid in ea_set for aid in a_artists):
                        ordered.append(al)
                for tr in track_rows:
                    try:
                        t_artists = [x.get('id') for x in (tr.get('raw',{}).get('artists') or [])]
                    except Exception:
                        t_artists = []
                    if not any(tid in ea_set for tid in t_artists):
                        ordered.append(tr)
                ordered.extend(show_rows)
                ordered.extend(episode_rows)
                ordered.extend(playlist_rows)
                rows = ordered
            else:

                rows = artist_rows + show_rows + album_rows + episode_rows + track_rows + playlist_rows

            if force_type:
                ft = force_type
                if ft == 'track':
                    rows = track_rows
                elif ft == 'album':
                    rows = album_rows
                elif ft == 'artist':
                    rows = artist_rows
                elif ft == 'playlist':
                    rows = playlist_rows
                elif ft == 'single':

                    single_rows = []
                    for a in album_rows:
                        try:
                            if (a.get('raw') or {}).get('album_type') == 'single':
                                nr = dict(a)
                                nr['type'] = 'single'
                                single_rows.append(nr)
                        except Exception:
                            logger.debug("_render_search_results: ignored exception", exc_info=True)
                    rows = single_rows

            if not rows:
                # Zero results is a distinct, clear state (not an error, not an
                # empty table).
                self._clear_right().update(_t("[b]No results for:[/b] {}", rich_escape(raw)))
                self._search_rendered_token = my_search_token
                return

            title = _t("[b]Results for:[/b] {}", rich_escape(raw))

            try:

                self._new_view_token_as_of(self._search_mark(my_search_token), "search", raw)

                rv = getattr(self, "_right_view", None)
                if rv and len(rv) >= 3:
                    self._right_view = (rv[0], rv[1], rv[2], rows)
            except Exception:
                logger.exception("_do_search: failed setting search view token")
            if not force_type:
                # A combined (no-prefix) search shows the 2x2 dashboard: Songs /
                # Artists on top, Albums / Playlists below. Each panel is a
                # single specialized type (no mixed-type table).
                self._render_search_grid(track_rows, artist_rows, album_rows,
                                         playlist_rows, my_search_token)
            else:
                # A forced single-type search keeps the specialized single-type
                # table with a layout tailored to that type.
                layout = "full"
                if force_type in ("album", "single"):
                    layout = "albums"
                elif force_type == "playlist":
                    layout = "playlists"
                elif force_type == "artist":
                    layout = "artists"
                table = self._render_search_table(title, rows, layout=layout)
                # Stamp the token so late saved/liked updates (this render's own
                # worker, and post-favourite revalidation) can verify the table
                # is still the current search before painting.
                try:
                    table._search_token = my_search_token
                except Exception:
                    logger.debug("_render_search_results: ignored exception", exc_info=True)

                # P2: the saved-state lookup is a network call — never run it on
                # the UI thread. _render_search_table (check_saved) already
                # started the one lookup on a worker: _revalidate_saved_column
                # paints the hearts AND fills the liked map, only if this search
                # is still current (B6(c): it used to be two queries). Without
                # that worker (no "saved" check started) fall back to the old one.
                if not getattr(table, '_saved_check_done', False):
                    self._fetch_liked_for_search(table, rows, my_search_token)

            # Mark this token as rendered (suppresses the 8s watchdog nag).
            try:
                self._search_rendered_token = my_search_token
            except Exception:
                logger.debug("_render_search_results: ignored exception", exc_info=True)
        except Exception:
            # Log the traceback; never show internals to the user. We are already
            # on the UI thread here (called via call_from_thread), so update directly.
            logger.exception("paint search failed")
            try:
                self._clear_right().update(
                    _t("[b]Could not display results for:[/b] {}\n"
                       "[dim]Press Enter to try again.[/dim]", rich_escape(raw)))
            except Exception:
                logger.debug("_render_search_results: ignored exception", exc_info=True)

    _TYPE_LABELS = {"track": "TRK", "album": "ALB", "artist": "ART", "playlist": "PLY",
                    "single": "SNG", "episode": "EPS", "podcast": "PDC"}

    # Column layouts for the shared search_table: (labels, fields). `fields` maps
    # 1:1 to the cells built by _search_cells, and their widths come from the
    # shared catalogue in TablesMixin. Source is dropped from every content table
    # (only the Queue keeps it).
    # First column shows the saved/liked/followed state as a heart (its exact
    # semantics stay per-type: liked track, saved album, followed artist, saved
    # show/episode — see _revalidate_saved_column). The glyph is unified, the
    # endpoints are not.
    _SEARCH_LAYOUTS = {
        "full": (["↓", "♥", "Type", "Title", "Artist/Owner", "Album", "Duration"],
                 ["dl", "saved", "type", "title", "artist", "album", "dur"]),
        "artists": (["♥", "Type", "Name"], ["saved", "type", "title"]),
        # Search every provider (spt_tui/app/unified_search.py): songs with their provider.
        "everywhere": (["Title", "Artist", "Album", "Duration", "Source"],
                       ["title", "artist", "album", "dur", "source"]),
        # Artist page: top tracks / albums / singles / related in one list. The
        # Album column holds the track's album, a release's year, or a related
        # artist's info.
        "artist_page": (["↓", "♥", "Type", "Title", "Album / Year", "Duration"],
                        ["dl", "saved", "type", "title", "album", "dur"]),
        "podcasts": (["♥", "Type", "Name", "Owner"], ["saved", "type", "title", "artist"]),
        # Search albums / playlists have no meaningful Duration.
        "albums": (["♥", "Type", "Name", "Artist"], ["saved", "type", "title", "artist"]),
        "playlists": (["♥", "Type", "Name", "Owner"], ["saved", "type", "title", "artist"]),
        # Library > Server Library groupings (no hearts).
        "server_artists": (["Type", "Artist", "Albums"], ["type", "title", "album"]),
        "server_albums": (["Type", "Album", "Artist", "Year / Songs"], ["type", "title", "artist", "album"]),
        "server_genres": (["Type", "Genre", "Songs / Albums"], ["type", "title", "album"]),
    }

    def _search_cells(self, r: Dict, fields: List[str]):
        """Build search_table cells for the given field list (see _SEARCH_LAYOUTS)."""
        t = (r.get("type") or "")
        cell_map = {
            "dl": self._dl_cell(r),
            "saved": Text(GLYPHS["heart"], style=heart_style()) if r.get('saved', False) else Text(""),
            "type": r.get("type_label") or self._TYPE_LABELS.get(t, t.upper()),
            "title": r.get("title", ""),
            "artist": r.get("artist", ""),
            "album": r.get("album", ""),
            "dur": r.get("dur", ""),
            "source": r.get("source", ""),
        }
        return [cell_map[f] for f in fields]

    def _render_search_table(self, title: str, rows: List[Dict], check_saved: bool = True, layout: str = "full"):
        # Reuse an already-mounted search_table in place. Textual's remove() is
        # async, so calling _clear_right() and immediately mounting a second
        # widget with the same id in the same callback raises DuplicateIds (seen
        # in the log on saved-view reopen and back-to-back searches). The id is
        # also a behaviour discriminator elsewhere, so it must stay stable.
        col_labels, fields = self._SEARCH_LAYOUTS.get(layout, self._SEARCH_LAYOUTS["full"])
        try:
            table = self.query_one("#search_table", DataTable)
        except NoMatches:
            table = None
        reused = table is not None
        if reused:
            try:
                # Reset columns to this layout (also refreshes widths for the
                # current size); clear(columns=True) drops both rows and columns,
                # so a layout change reuses the widget without a remount.
                table.clear(columns=True)
                col_labels = [_t(lbl) for lbl in col_labels]
                keep_fields, keep_labels, widths = self._fit_columns(fields, col_labels)
                table._width_spec = (list(col_labels), list(fields))
                table._fit_fields = list(keep_fields)
                table._fields_attr = "_search_fields"
                fields = keep_fields
                self._apply_columns(table, keep_labels, widths)
            except Exception:
                reused = False
                table = None
        if not reused:
            right = self._clear_right()
            table = self._create_table_with_full_width(
                col_labels, fields, widget_id="search_table", fields_attr="_search_fields",
            )
            fields = getattr(table, "_search_fields", fields)
        table.row_to_uri = {}; table.row_to_title = {}; table.row_to_id = {}; table.row_to_type = {}; table.row_to_obj = {}
        table._search_fields = list(fields)
        table._col_saved = fields.index("saved") if "saved" in fields else 0
        table._saved_check_done = False
        # New results in a reused table: a "/" filter from the previous ones
        # must not hide (or mis-map) these rows.
        table._filter_query = ""; table._filter_rows = None; table._filter_applied = False
        # Only the artist page sets a play-context list on this table.
        table._context_uris = None
        # Nor the hearts and the search stamp of the previous results (F3E-14):
        # the caller stamps its own token after this.
        table._liked_map = {}
        table._search_token = None
        table._queue_name = None; table._artist_overview_notes = None
        old_box = getattr(table, "_filter_input", None)
        table._filter_input = None
        if old_box is not None:
            try: old_box.remove()
            except Exception: logger.debug("_render_search_table: ignored exception", exc_info=True)
        for i, r in enumerate(rows):
            table.add_row(*self._search_cells(r, fields), key=i)
            table.row_to_uri[i] = r.get("uri")
            table.row_to_title[i] = f"{r.get('title','')} {GLYPHS['sep']} {r.get('artist','')}"
            if r.get("id"): table.row_to_id[i] = r.get("id")
            table.row_to_type[i] = r.get("type")
            table.row_to_obj[i] = r.get("raw")
        table._model_rows = rows
        # The borderless table borrows #right's frame (single clean border, no
        # grey bleed); #right shows the title and drops its padding.
        self.right_panel.add_class("table-view")
        # Escaped again: a name with "[...]" was read as markup (F3E-1).
        self.right_panel.border_title = rich_escape(self._content_title(title))
        may_focus = self._view_focus_guard()     # see _render_tracks_table
        def _after_mount():
            self._restore_kept_cursor(table)
            if may_focus():
                table.focus()
            self._refit_after_mount(table)
        if not reused:
            self._mount_in_right(right, table, _after_mount)
        else:
            _after_mount()
        if may_focus():
            self.level = self.LVL_VIEW
        try:
            if check_saved and not getattr(table, '_saved_check_done', False):
                table._saved_check_done = True
                def _one_shot():
                    try:
                        time.sleep(0.05)
                        self._revalidate_saved_column(table, max_rows=200)
                    except Exception:
                        try: self._revalidate_saved_column(table, max_rows=200)
                        except Exception: logger.debug("_one_shot: ignored exception", exc_info=True)
                threading.Thread(target=_one_shot, daemon=True).start()
        except Exception:
            logger.debug("_one_shot: ignored exception", exc_info=True)
        return table

    def _fetch_liked_for_search(self, table, rows, my_search_token):
        """Look up liked/saved state for a rendered search table off the UI
        thread (P2). The table is already on screen; we only fill in the liked
        map. Results are applied via call_from_thread and only if this search is
        still the current one and the table is still mounted, so a table that
        was unmounted (view changed / newer search) never causes an error and a
        failed lookup never wipes the already-rendered results."""
        track_ids = [r["id"] for r in rows if r.get("type") == "track" and r.get("id")]

        def worker():
            try:
                liked = self.spotify.check_saved_tracks(track_ids) if track_ids else []
            except Exception:
                # Leave the already-rendered results untouched on failure.
                logger.exception("search liked lookup failed")
                return

            # Map by id: track rows without an id are not in ``track_ids``, so a
            # positional index would shift every heart after them (A5b).
            id_to = dict(zip(track_ids, liked or []))
            liked_map = {i: bool(r.get("type") == "track" and id_to.get(r.get("id")))
                         for i, r in enumerate(rows)}

            def apply():
                # Re-check the search token and that the table is still on
                # screen before mutating any state tied to a widget. Note: a
                # detached DataTable keeps is_mounted == True in Textual, so we
                # test .parent (None once the table has been removed from the
                # tree) as the reliable "still current view" signal.
                if getattr(self, '_last_search_worker', None) != my_search_token:
                    return
                if getattr(table, '_search_token', None) != my_search_token:
                    return
                if getattr(table, 'parent', None) is None:
                    return
                try:
                    table._liked_map = liked_map
                except Exception:
                    logger.exception("applying liked map to search table failed")

            try:
                self.call_from_thread(apply)
            except Exception:
                # Loop gone (shutdown) — nothing to paint.
                pass

        threading.Thread(target=worker, daemon=True).start()
