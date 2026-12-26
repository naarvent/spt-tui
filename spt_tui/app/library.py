"""Playlists and saved-library views (albums, artists, podcasts...)."""

from __future__ import annotations

import os
import json
import threading
import time
from typing import Dict, List, Optional

from textual.widgets import DataTable, ListItem, Label, ListView
from ..ui.keymap import esc as rich_escape  # Textual-safe: escapes every "[" (A5/C5)

try:
    import requests
except Exception:
    requests = None
try:
    import pyfiglet
except Exception:
    pyfiglet = None

from .. import config
from ..library import playlist_sort
from ..library.local_library import atomic_write_json
from ..config import logger
from ..providers.spotify_fmt import SpotifyFmt

from ..i18n import t as _t
from .settings_fields import SettingsFieldsMixin
from .saved_views import SavedViewsMixin


class LibraryMixin(SavedViewsMixin, SettingsFieldsMixin):
    def action_prompt_import_playlists(self) -> None:
        """Ctrl+T, from anywhere: the import window over the open view."""
        if len(getattr(self, "screen_stack", ()) or ()) > 1:
            return
        if not self._require_cap("can_import_playlists"):
            return
        from .playlist_dialogs import ImportPlaylistsScreen
        self.push_screen(ImportPlaylistsScreen(*self._import_prompt_texts()), self._import_playlists_answer)

    def _import_prompt_texts(self) -> tuple:
        """(help text, input placeholder) of Library > Import Playlists for the active provider."""
        from ..spotify import spotify_import as _si
        prov = getattr(self, 'spotify', None)
        caps = getattr(prov, 'capabilities', None)
        return _si.import_playlists_text(getattr(prov, 'name', '') or '',
                                         getattr(caps, 'can_import_from_spotify', False) is True)

    def action_prompt_create_playlist(self) -> None:
        req = getattr(self, "_require_cap", None)
        if callable(req) and not req("can_edit_playlists"):
            return
        try:
            which = self.section_order[self.section_idx]
            if which != 'lib':
                return
            if not hasattr(self, 'lib_list') or self.lib_list is None:
                return
            if self.lib_list.index is None:
                return
            li: ListItem = self.lib_list.children[self.lib_list.index]
            name = (getattr(li, 'data', {}) or {}).get('name', '')
            if name != 'Create Playlist':
                return

            if not self.spotify.has_cached_token():
                self._open_spotify_setup(_t("Sign in to Spotify to create playlists."))
                return
            if len(getattr(self, "screen_stack", ()) or ()) > 1:
                return                      # a card / window is already up
            self._create_playlist_state = {}
            where = (_t("in the local library") if self._cap("local_library")
                     else _t("on {}", _t(getattr(self.spotify, 'display_name', 'Spotify'))))
            from .playlist_dialogs import CreatePlaylistScreen
            self.push_screen(CreatePlaylistScreen(str(where), visibility=self._cap("playlist_visibility"),
                                                  description=self._cap("playlist_description")),
                             self._create_playlist_answer)
            return
        except Exception:
            logger.exception('action_prompt_create_playlist failed')

    def action_edit_playlist(self) -> None:
        """Ctrl+E on a sidebar playlist: the Edit card (name, description,
        public, collaborative: what the provider keeps), only for your own
        playlists. The provider is asked in a thread (Spotify reads it fresh)."""
        try:
            focused = getattr(self, 'focused', None)
            if not isinstance(focused, ListView) or getattr(focused, 'id', '') != 'pl_list' \
                    or focused.index is None:
                self._notify(_t('[b]Select a playlist in the sidebar to edit it.[/b]'), warn=True)
                return
            if len(getattr(self, "screen_stack", ()) or ()) > 1:
                return
            pdata = getattr(focused.children[focused.index], 'data', {}) or {}
            pid = pdata.get('id')
            if not pid:
                return
            entry = next((p for p in (getattr(self, 'playlists_cache', None) or [])
                          if isinstance(p, dict) and p.get('id') == pid), None) or dict(pdata)
            prov = self.spotify
            if getattr(self, '_edit_playlist_busy', False):
                return
            self._edit_playlist_busy = True
            self._notify(_t('Reading the playlist…'))
        except Exception:
            logger.exception('action_edit_playlist failed')
            return

        def worker():
            try:
                spec = prov.playlist_edit_spec(entry)
            except Exception as exc:
                logger.exception('playlist_edit_spec failed')
                spec = {"editable": False, "reason": str(exc) or type(exc).__name__}

            def show():
                self._edit_playlist_busy = False
                if prov is not self.spotify or len(getattr(self, "screen_stack", ()) or ()) > 1:
                    self._clear_status_line()
                    return
                if not isinstance(spec, dict) or not spec.get("editable"):
                    reason = (spec or {}).get("reason") if isinstance(spec, dict) else ""
                    self._notify(_t("[b]This playlist cannot be edited.[/b] {}", rich_escape(str(reason or ""))),
                                 warn=True, seconds=8)
                    return
                self._clear_status_line()
                where = (_t("in the local library") if self._cap("local_library")
                         else _t("on {}", _t(getattr(self.spotify, 'display_name', 'Spotify'))))
                from .playlist_dialogs import EditPlaylistScreen
                values = dict(spec.get("values") or {})
                self.push_screen(EditPlaylistScreen(str(where), spec.get("fields") or [], values),
                                 lambda ch: self._edit_playlist_answer(prov, pid, values, ch))
            try:
                self.call_from_thread(show)
            except Exception:
                self._edit_playlist_busy = False
                logger.debug("edit playlist: show dropped", exc_info=True)
        threading.Thread(target=worker, daemon=True).start()

    def _edit_playlist_answer(self, prov, pid: str, old: dict, changes) -> None:
        if not isinstance(changes, dict) or not changes:
            self._notify(_t('[b]Edit cancelled.[/b]'))
            return
        name = str(changes.get("name") or old.get("name") or "")

        def worker():
            try:
                ok, err = bool(prov.update_playlist_details(pid, changes)), ''
            except Exception as exc:
                logger.exception('update_playlist_details failed')
                ok, err = False, str(exc) or type(exc).__name__

            def done():
                if ok:
                    self._notify(_t("[b]Playlist saved:[/b] {}", rich_escape(name)))
                    # The open playlist view shows the new name at once (its title).
                    if "name" in changes and self._still_at("playlist", pid):
                        try:
                            rv = self._right_view
                            pdata = dict(rv[3]) if len(rv) >= 4 and isinstance(rv[3], dict) else {"id": pid}
                            pdata["name"] = changes["name"]
                            self._open_playlist_table(pdata)
                        except Exception:
                            logger.debug("edit playlist: view not reopened", exc_info=True)
                else:
                    self._notify(_t("[b]Could not save the playlist.[/b] {}", rich_escape(err)), warn=True, seconds=8)
            try:
                self.call_from_thread(done)
            except Exception:
                logger.debug("edit playlist: done dropped", exc_info=True)
            if ok and prov is self.spotify:
                self._load_playlists(force=True)
        threading.Thread(target=worker, daemon=True).start()

    def _open_library_item(self, name: str) -> bool:
        """Single source of truth for opening a Library list item, so keyboard
        (action_open) and mouse (on_list_view_selected) behave identically.
        Returns True if the name was recognised."""
        handlers = {
            "Create Playlist": self.action_prompt_create_playlist,
            "Import Playlists": self._open_import_playlists,
            "Recently Played": self._open_recently_table,
            "Liked Songs": self._open_liked_table,
            "Saved Artists": self._open_saved_artists,
            "Saved Albums": self._open_saved_albums,
            "Saved Podcasts": self._open_saved_podcasts,
            "Saved Episodes": self._open_saved_episodes,
            "Import from Spotify": self.action_import_spotify_menu,
            "Review doubtful matches": self.action_review_matches,
            "Downloaded": self._open_downloaded_table,
            "Server Library": self._open_server_library,
            "Listening Stats": self._open_stats,
            "Send to Navidrome": self._open_navidrome,
        }
        fn = handlers.get(name)
        if fn is None:
            return False
        self._leave_lyrics_mode()   # opening any library view exits lyrics
        try:
            fn()
        except Exception:
            logger.exception("Error opening library item %r", name)
        return True

    def _playlists_cache_path(self) -> str:
        # One cache per provider family: after switching to Subsonic the
        # startup paint must not show (and let the user open) Spotify playlists.
        # Both Spotify modes share the historical file name.
        name = getattr(getattr(self, "spotify", None), "name", None)
        if isinstance(name, str) and name != "spotify" and name.isidentifier():
            return os.path.join(config.CACHE_DIR, f"playlists_cache_{name}.json")
        return os.path.join(config.CACHE_DIR, "playlists_cache.json")

    def _save_playlists_disk(self, items, *, allow_empty: bool = False) -> None:
        # Never overwrite a valid on-disk cache with an empty list unless the API
        # unambiguously confirmed an empty library. Write atomically (tmp + replace)
        # so a crash mid-write can't leave a truncated/corrupt cache.
        if not items and not allow_empty:
            return
        try:
            minimal = [{"name": p.get("name"), "id": p.get("id"), "uri": p.get("uri")}
                       for p in (items or []) if p]
            # Unique temp file per write: two loads finishing together used to
            # share `<path>.tmp` and one os.replace() then failed with
            # FileNotFoundError.
            atomic_write_json(self._playlists_cache_path(), minimal)
        except Exception:
            logger.exception("could not save playlists cache")

    def paint_playlists_from_disk(self) -> None:
        """Instant startup paint from the on-disk cache; the network refresh
        (``_load_playlists``) then overwrites it a moment later."""
        try:
            path = self._playlists_cache_path()
            if not os.path.exists(path):
                return
            with open(path, "r", encoding="utf-8") as f:
                items = json.load(f) or []
        except Exception:
            logger.exception("could not load playlists cache")
            return
        if not items:
            return
        items = self._apply_playlist_order(items)      # §4.13: the user's order
        self.playlists_cache = items
        try:
            self.pl_list.clear()
            for p in items:
                li = ListItem(Label(p.get("name") or _t("(no title)"), markup=False))
                li.data = {"type": "playlist", "name": p.get("name"), "id": p.get("id"), "uri": p.get("uri")}
                self.pl_list.append(li)
        except Exception:
            logger.exception("could not paint cached playlists")

    PLAYLISTS_FRESH_S = 300.0

    def _load_playlists_if_stale(self) -> None:
        """Reload the playlists only when the list is older than PLAYLISTS_FRESH_S
        (going back to the menu or opening Help used to reload them every time:
        one or more Spotify calls per Esc). Ctrl+R and edits still force a reload."""
        at = float(getattr(self, "_playlists_loaded_mono", 0.0) or 0.0)
        if getattr(self, "playlists_cache", None) and at and time.monotonic() - at < self.PLAYLISTS_FRESH_S:
            return
        self._load_playlists(True)

    _PLAYLISTS_GEN_LOCK = threading.Lock()

    def _bump_playlists_gen(self) -> int:
        """A8: the generation counter is bumped from several threads."""
        with self._PLAYLISTS_GEN_LOCK:
            self._playlists_gen = int(getattr(self, "_playlists_gen", 0)) + 1
            return self._playlists_gen

    def _load_playlists(self, force: bool = False):
        """Load the sidebar playlists. Returns True when the list is settled (a
        valid answer, also a confirmed empty library, or a newer load took
        over), False when it failed and a retry makes sense (A8)."""
        if not force and not getattr(self, '_auto_load_playlists', False):
            return False
        # Generation guard: many events trigger a reload (startup, escape, help,
        # retry worker, Ctrl+R). Only the newest load may replace the list, so a
        # slow older worker can never overwrite a newer result.
        gen = self._bump_playlists_gen()
        # One provider for the whole load: a switch half-way used to page the
        # rest from the new one (D-16).
        prov = self.spotify
        try:
            # Gate on a cached token, not a currently-*valid* one: an expired
            # token is refreshed transparently by ensure() on the API call below.
            if not prov.has_cached_token():
                # A transient token miss must not wipe an already-loaded list.
                if not self.playlists_cache:
                    def _paint_empty():
                        try:
                            self.pl_list.clear()
                        except Exception:
                            logger.debug("_paint_empty: ignored exception", exc_info=True)
                    try:
                        self.call_from_thread(_paint_empty)
                    except Exception:
                        if getattr(self, '_closing', False):
                            logger.debug("playlists empty paint dropped during teardown")
                        else:
                            logger.exception("playlists empty paint: call_from_thread failed")
                return False

            items: List[Dict] = []
            offset = 0
            total = None
            ok = True
            while True:
                page = prov.user_playlists(limit=50, offset=offset)
                if not isinstance(page, dict) or "items" not in page:
                    ok = False   # malformed / unexpected shape -> treat as a failure
                    break
                if total is None:
                    total = page.get("total")
                items.extend(page.get("items") or [])
                if page.get("next"):
                    offset += 50
                else:
                    break

            if gen != getattr(self, "_playlists_gen", gen) or prov is not self.spotify:
                return True   # superseded by a newer load; do not touch anything

            # Only trust an empty result if the API unambiguously reports 0 total.
            confirmed_empty = ok and not items and (total == 0)
            if not ok:
                logger.warning("playlists load: malformed response, keeping current list")
                return False
            if not items and not confirmed_empty:
                logger.warning("playlists load: unexpected empty response, keeping current list")
                return False

            # Valid, complete result (non-empty, or a confirmed empty library).
            if prov is not self.spotify:
                return True   # switched just now: not the new provider's list or cache file (D-16)
            items = self._apply_playlist_order(items)      # §4.13: the user's order (Shift+↑/↓)
            self.playlists_cache = items
            self._playlists_loaded_mono = time.monotonic()
            self._save_playlists_disk(items, allow_empty=confirmed_empty)

            def paint():
                if gen != getattr(self, "_playlists_gen", gen):
                    return
                # Keep the highlighted playlist across a reload (Ctrl+R, after an
                # add…): by id, the position may change (D-3).
                keep_id = None
                try:
                    i = self.pl_list.index
                    if i is not None and 0 <= i < len(self.pl_list.children):
                        keep_id = (getattr(self.pl_list.children[i], "data", {}) or {}).get("id")
                        # If that playlist is gone (deleted), the cursor stays at
                        # this position, not at the one of an older reload
                        # (reported 2026-11-25: the cursor went back).
                        if items:
                            self.pl_index = min(i, len(items) - 1)
                except Exception:
                    logger.debug("playlists paint: no previous highlight", exc_info=True)
                self.pl_list.clear()
                for p in items:
                    li = ListItem(Label(p.get("name") or _t("(no title)"), markup=False))
                    li.data = {"type": "playlist", "name": p.get("name"), "id": p.get("id"), "uri": p.get("uri")}
                    self.pl_list.append(li)
                if keep_id is not None:
                    for i, p in enumerate(items):
                        if p.get("id") == keep_id:
                            self.pl_index = i
                            break
                # Setting .index only highlights (no Selected): arming
                # _suppress_first_selection here swallowed the next real click (D-3).
                if self.pl_list.children and 0 <= self.pl_index < len(self.pl_list.children):
                    self.pl_list.index = self.pl_index
            try:
                self.call_from_thread(paint)
            except Exception:
                if getattr(self, '_closing', False):
                    logger.debug("playlists paint dropped during teardown")
                else:
                    logger.exception("playlists paint: call_from_thread failed")
            return True
        except Exception:
            # Never wipe a valid list on error: keep data (memory + disk), log,
            # and do not repaint (so a Welcome refresh can't replace the welcome).
            logger.exception("Error loading playlists")
            return False

    def _playlist_page_rows(self, page, page_offset=0):
        """Rows and likeable track ids of one ``playlist_items`` page (shared by the
        open and the quiet periodic refresh of §4.6)."""
        page_rows, page_track_ids = [], []
        for n, it in enumerate(page.get("items", [])):
            track = SpotifyFmt.playlist_entry_track(it)
            if not track:
                continue
            artists = track.get("artists") or []
            page_rows.append({
                "id": track.get("id"),
                "uri": track.get("uri"),
                "title": track.get("name", _t("(no title)")),
                "artist": ", ".join(a.get("name", "") for a in track.get("artists", [])),
                "album": (track.get("album", {}) or {}).get("name", ""),
                "dur": self.spotify.fmt_duration(track.get("duration_ms") or 0),
                "added": SpotifyFmt.fmt_date(it.get("added_at")),
                # View-only sort keys. `_pos` is the entry's position in the
                # playlist: playback offsets use it, so a sorted row still
                # starts the right track.
                "_pos": page_offset + n,
                "_artist0": ((artists[0] or {}).get("name") or "") if artists else "",
                "_dur_ms": track.get("duration_ms") or 0,
                "_added_at": it.get("added_at") or "",
                "_added_file": bool(it.get("added_is_file_date")),   # Subsonic: file date, not «added to the playlist»
            })
            # Only real tracks can be "liked"; episodes/podcasts would make
            # current_user_saved_tracks_contains 400 and (via the per-id
            # retry) drag the whole load to a crawl.
            if track.get("id") and (track.get("type") or "track") == "track":
                page_track_ids.append(track.get("id"))
        return page_rows, page_track_ids

    def _open_playlist_table(self, pdata: Dict):
        self._leave_lyrics_mode()
        pl_id = pdata.get("id",""); pl_name = pdata.get("name","")

        token = self._new_view_token("playlist", pl_id)
        rv = getattr(self, "_right_view", None)
        if rv and len(rv) >= 3:
            try:
                self._right_view = (rv[0], rv[1], rv[2], pdata)
            except Exception:
                logger.exception("_open_playlist_table: failed attaching pdata to right_view")
        pl_uri = pdata.get("uri", "")
        self._clear_right()
        self._safe_update_right("playlist", pl_id, token, _t("[b]Loading playlist:[/b] {} …", rich_escape(pl_name)))

        if getattr(self, "_playlist_cache", None) is None:
            self._playlist_cache = {}
        cached = self._playlist_cache.get(pl_id)
        # With a cache hit the rows go up at once and the worker only repaints at
        # the end; streaming pages into an already-full table would double them.
        progressive = cached is None

        # Only request the fields we actually render; big playlists return huge
        # track objects otherwise, which dominates the load time.
        # Spotify (Feb 2026) renamed the per-entry `track` to `item`; ask for both
        # so the filter doesn't strip the payload on either API shape.
        _TR = "id,uri,name,type,duration_ms,artists(name),album(name)"
        FIELDS = f"items(added_at,item({_TR}),track({_TR})),total"

        base_title = f"[b]{rich_escape(pl_name)}[/b]"

        def _title(suffix=""):
            # Re-read on every call: the sort can change while pages stream in.
            return self._pl_title(base_title) + suffix

        def _extract(page, page_offset=0):
            return self._playlist_page_rows(page, page_offset)

        # The table this open created, plus any pages that arrived before it was
        # mounted. Looking the table up by id instead would, right after
        # reopening, still find the *previous* playlist's table (Textual's
        # remove() is async) and append the pages to a dying widget.
        state = {"table": None, "pending": []}

        def _mount(rows, liked):
            """Render the table once the previous view's table is really gone.

            `_clear_right` only *schedules* the old table's removal, so opening a
            playlist while another is still loading could mount a second widget
            with id "tracks_table" — DuplicateIds, which killed the new load.
            Retry on the next frames instead, and flush whatever pages landed in
            the meantime."""
            def attempt(retries=4):
                if not self._is_current_view("playlist", pl_id, token):
                    return
                try:
                    still_there = len(self.query("#tracks_table")) > 0
                except Exception:
                    still_there = False
                if still_there and retries > 0:
                    self.call_after_refresh(lambda: attempt(retries - 1))
                    return
                srows, sliked = self._pl_sorted(rows, liked)
                state["table"] = self._render_tracks_table(
                    _title(), srows, sliked, context_uri=pl_uri,
                    context_uris=[r["uri"] for r in srows], profile="playlist",
                )
                state["table"]._pl_base_title = base_title
                if state["pending"]:
                    _add_rows(state["table"], state["pending"])
                    state["pending"] = []
            attempt()

        def _add_rows(table, page_rows):
            key, desc = self._pl_sort_pref()
            if key == "default" and not desc:
                self._append_track_rows(table, page_rows)
            else:
                # A new page can land anywhere in a sorted view, and re-sorting +
                # repainting the whole table per page was O(n²) on a long
                # playlist. Only extend the model here (as an unpainted tail, so
                # the indices of the rows on screen stay valid); _paint_final
                # does the single full sort + repaint.
                model = getattr(table, "_model_rows", None)
                if model is None:
                    model = table._model_rows = []
                model.extend(page_rows)

        def _paint_preview(rows):
            self.call_from_thread(lambda: _mount(rows, None))

        def _paint_page(page_rows):
            # Append each page as it lands. Holding the rows back until the
            # likes lookup finished made a big playlist look stuck on its first
            # page until the hearts resolved.
            def do():
                if not self._is_current_view("playlist", pl_id, token):
                    return
                table = state["table"]
                if table is None:
                    # The preview is still waiting for the old table to go.
                    state["pending"].extend(page_rows)
                    return
                _add_rows(table, page_rows)
            self.call_from_thread(do)

        def _paint_final(rows, liked):
            def do():
                if not self._is_current_view("playlist", pl_id, token):
                    return
                table = state["table"]
                if table is None:
                    # No preview was shown (single-page playlist), or it is still
                    # waiting for the old table: render the full list instead.
                    state["pending"] = []
                    _mount(rows, liked)
                    return
                # Update the preview table in place — mounting a second widget
                # with id "tracks_table" would collide (remove() is async).
                table._context_uri = pl_uri
                self._resort_playlist_table(table, replace=(rows, liked))
            self.call_from_thread(do)

        def _paint_hearts(id_to_liked):
            # Hearts land one API batch (50 ids) at a time; touch just those
            # cells so a long playlist lights up progressively instead of
            # staying blank until the last batch returns.
            def do():
                table = state["table"]
                if table is None or not self._is_current_view("playlist", pl_id, token):
                    return
                liked_map = getattr(table, "_liked_map", None)
                if liked_map is None:
                    liked_map = table._liked_map = {}
                for i, r in enumerate(getattr(table, "_model_rows", []) or []):
                    val = id_to_liked.get(r.get("id"))
                    if val is None or bool(liked_map.get(i, False)) == bool(val):
                        continue
                    liked_map[i] = bool(val)
                    self._set_heart_icon(table, i, bool(val))
            self.call_from_thread(do)

        def _set_title(text):
            # Checked when it runs, on the UI thread: a load that finishes after
            # another playlist (or Liked Songs) took #tracks_table wrote its own
            # name and "(loading n/total)" on that table's frame (D-13).
            def do():
                if current():
                    self._set_table_title("tracks_table", text)
            self.call_from_thread(do)

        def current():
            # The user left, opened something else, or the app is closing: stop
            # downloading. Without this a big playlist kept paging (and then ran
            # the whole liked lookup) for a view nobody is looking at.
            return (not getattr(self, "_closing", False)) and \
                self._is_current_view("playlist", pl_id, token)

        if cached:
            cached_rows, cached_liked = cached
            # Painting cached rows synchronously here happens in the same UI-thread
            # callstack that just wrote "Loading playlist…", so Textual never paints
            # that frame and the open looks like nothing happened. Defer the cached
            # paint by a short beat so the loading line is actually visible first.
            # Guarded: skip if a fast background refresh already mounted the table,
            # or if the user left the view before the timer fired.
            def _paint_cached():
                if state["table"] is not None or not current():
                    return
                state["cached_painted"] = True
                _mount(list(cached_rows), list(cached_liked))
                if not state.get("fresh"):
                    self._set_table_title("tracks_table", _title(_t("  [dim](refreshing…)[/dim]")))
            self.set_timer(self._CACHE_LOADING_MIN_S, _paint_cached)

        # P1 (2026-11-26): Ctrl+R always downloads the whole playlist.
        force_full = bool(getattr(self, "_pl_force_reload", False))
        self._pl_force_reload = False
        cached_snap = self._cached_playlist_snapshot(pl_id) if cached else None

        def _keep_cached():
            """The snapshot_id did not change: the cached copy is the playlist.
            Only the hearts of the first rows are asked again (one request)."""
            def do():
                state["fresh"] = True
                if not current():
                    return
                if state.get("cached_painted") and state["table"] is not None:
                    self._set_table_title("tracks_table", _title())

                def _hearts():
                    tbl = state["table"]
                    if tbl is not None and current():
                        self._revalidate_liked_column(tbl, max_rows=40, force=True)
                self.set_timer(self._CACHE_LOADING_MIN_S + 0.5, _hearts)
            self.call_from_thread(do)

        def worker():
            snap = None
            try:
                snap_fn = getattr(self.spotify, "playlist_snapshot", None)
                if callable(snap_fn):
                    snap = snap_fn(pl_id)
            except Exception:
                logger.debug("playlist snapshot check failed; full download", exc_info=True)
                snap = None
            if (cached and not force_full and snap and cached_snap
                    and snap == cached_snap and current()):
                logger.debug("playlist %s unchanged (snapshot_id): cached copy kept", pl_id)
                _keep_cached()
                return
            try:
                # First page: paged sequentially (spotipy shares one HTTP
                # session/auth manager, so parallel calls corrupt responses).
                first = self.spotify.playlist_items(pl_id, limit=100, offset=0, fields=FIELDS) or {}
                total = int(first.get("total") or 0)
                rows, track_ids = _extract(first)

                # Multi-page playlist: show the first page right away so the user
                # isn't staring at "Loading…" while the rest streams in.
                multipage = total > len(rows)
                if multipage and progressive:
                    _paint_preview(list(rows))
                    _set_title(_title(_t("  [dim](loading {}/{})[/dim]", len(rows), total)))

                offset = 100
                state["complete"] = True
                while offset < total:
                    if not current():
                        return
                    page = self.spotify.playlist_items(pl_id, limit=100, offset=offset, fields=FIELDS) or {}
                    page_rows, page_track_ids = _extract(page, offset)
                    if not page.get("items"):
                        # The server gave nothing before `total`: what we have is
                        # shown but not cached as the whole playlist (A12).
                        state["complete"] = False
                        break
                    if not page_rows:
                        # A whole page of removed tracks (null entries) is not
                        # the end of the playlist (A12): go on.
                        offset += 100
                        continue
                    rows += page_rows
                    track_ids += page_track_ids
                    offset += 100
                    if progressive:
                        _paint_page(list(page_rows))
                        _set_title(_title(_t("  [dim](loading {}/{})[/dim]", min(len(rows), total), total)))

                if not current():
                    return
                _set_title(_title(_t("  [dim](checking likes…)[/dim]")) if multipage else _title())
                liked_by_id = {}

                def _on_liked_batch(start, vals):
                    batch = dict(zip(track_ids[start:start + len(vals)], vals))
                    liked_by_id.update(batch)
                    if multipage or not progressive:
                        _paint_hearts(batch)

                if track_ids:
                    self.spotify.check_saved_tracks(track_ids, on_batch=_on_liked_batch)
                # None = the lookup could not tell (429 / network): keep the
                # heart the cached copy had instead of painting "not saved".
                prev_liked = ({r.get("id"): bool(lk) for r, lk in zip(cached[0], cached[1])}
                              if cached else {})
                liked = [bool(liked_by_id[r.get("id")]) if liked_by_id.get(r.get("id")) is not None
                         else prev_liked.get(r.get("id"), False) for r in rows]
            except Exception as e:
                logger.exception("_open_playlist_table worker failed")
                # Don't leave "Loading playlist…" on screen forever. Typical cause:
                # Spotify only returns items for playlists the user owns or
                # collaborates on (403 otherwise, since Feb 2026).
                status = getattr(e, "http_status", None)
                if status == 403:
                    msg = (_t("[b]Can't load this playlist's tracks[/b]\n"
                           "[dim]Spotify only allows reading items of playlists you own "
                           "or collaborate on.[/dim]"))
                else:
                    msg = _t("[b]Couldn't load playlist[/b]\n"
                             "[dim]{}[/dim]", rich_escape(str(e)[:200]))
                try:
                    if state.get("table") is not None:
                        # The table is already on screen (a page failed half-way):
                        # a panel update would sit hidden under it and the title
                        # would say "loading n/total" for ever (D-5).
                        if current():
                            _set_title(_title(_t("  [dim](incomplete)[/dim]")))
                            self._notify_from_thread(_t("[b]Playlist only partly loaded:[/b] {}",
                                                        rich_escape(str(e)[:160])), warn=True)
                    else:
                        self.call_from_thread(lambda: self._safe_update_right("playlist", pl_id, token, msg))
                except Exception:
                    logger.debug("playlist load error not shown (app closing?)", exc_info=True)
                return

            # Cache the finished list even if the user has since left: the work
            # is done, and the next open should not repeat it.
            if state.get("complete", True):
                self._cache_playlist(pl_id, rows, liked, snapshot=snap)

            # Final render: full track list with hearts resolved, clean title.
            _paint_final(rows, liked)
            _set_title(_title())
        threading.Thread(target=worker, daemon=True).start()

    # --- View-only sort of the open playlist (`s` / `S`) ------------------ #

    def _pl_sort_pref(self, profile: str = "playlist"):
        """(key, desc) for playlist tables (or another sort profile, e.g.
        Library > Downloaded), read once from spt_config.json."""
        if profile != "playlist":
            prefs = getattr(self, "_sort_prefs", None)
            if prefs is None:
                prefs = self._sort_prefs = {}
            if profile not in prefs:
                keys, ck, cdk, _ = playlist_sort.profile(profile)
                prefs[profile] = playlist_sort.load_pref(config.LOCAL_CFG, keys=keys, cfg_key=ck, cfg_desc_key=cdk)
            return prefs[profile]
        pref = getattr(self, "_pl_sort", None)
        if pref is None:
            pref = self._pl_sort = playlist_sort.load_pref(config.LOCAL_CFG)
        return pref

    def _pl_title(self, base_title, profile: str = "playlist"):
        lab = playlist_sort.label(*self._pl_sort_pref(profile))
        return f"{base_title}  [dim]({lab})[/dim]" if lab else base_title

    def _pl_sorted(self, rows, liked, profile: str = "playlist"):
        """Rows and their liked flags, both in the current view order."""
        rows = list(rows or [])
        liked = list(liked) if liked else []
        flag = {id(r): bool(liked[i]) if i < len(liked) else False for i, r in enumerate(rows)}
        keys, _, _, missing_last = playlist_sort.profile(profile)
        key, desc = self._pl_sort_pref(profile)
        out = playlist_sort.sort_rows(rows, key, desc, keys=keys, missing_last=missing_last)
        return out, [flag[id(r)] for r in out]

    @staticmethod
    def _pl_row_ident(r):
        # Rows are rebuilt on a cache refresh, so match by position + URI.
        return (r.get("_pos"), r.get("uri")) if isinstance(r, dict) else None

    def _resort_playlist_table(self, table, *, extra_rows=None, replace=None, follow=False):
        """Re-order a playlist table's model and repaint it.

        Row keys/indices are view positions, so everything indexed by them
        (liked map, row_to_* maps, context URIs, Multi-Add selection) is
        rebuilt from the sorted model. ``follow`` (user-initiated sort) jumps to
        the top row; otherwise the highlighted track stays highlighted and the
        scroll offset is kept (pages streaming in).
        """
        model = list(getattr(table, "_model_rows", None) or [])
        liked_map = getattr(table, "_liked_map", None) or {}
        cur = None
        try:
            cur = self._get_cursor_row(table)
        except Exception:
            cur = None
        cur_ident = self._pl_row_ident(model[cur]) if cur is not None and 0 <= cur < len(model) else None
        # Untouched cursor on row 0 while loading: stay at the top.
        if not follow and cur == 0:
            cur_ident = None

        if replace is not None:
            rows, liked = replace
            pairs_rows, pairs_liked = list(rows or []), list(liked or [])
        else:
            pairs_rows = model + list(extra_rows or [])
            pairs_liked = [bool(liked_map.get(i, False)) for i in range(len(model))] + \
                [False] * len(extra_rows or [])
        new_rows, new_liked = self._pl_sorted(pairs_rows, pairs_liked,
                                              getattr(table, "_sort_profile", "playlist"))

        table._model_rows = new_rows
        table._liked_map = dict(enumerate(new_liked))
        table._context_uris = [r.get("uri") for r in new_rows]
        table.row_to_uri = {}; table.row_to_title = {}; table.row_to_id = {}
        self._repaint_rows_from_model(table)

        if follow and new_rows:
            # User-initiated sort: jump to the top of the new order.
            try:
                col = int(getattr(getattr(table, "cursor_coordinate", None), "column", 0) or 0)
                table.move_cursor(row=0, column=col, animate=False, scroll=True)
                table.scroll_home(animate=False)
            except Exception:
                logger.debug("_resort_playlist_table: jump to top failed")
        elif cur_ident is not None:
            for i, r in enumerate(new_rows):
                if self._pl_row_ident(r) == cur_ident:
                    # With a "/" filter the model index is not the screen row.
                    shown = self._model_to_display_row(table, i)
                    if shown is None:
                        break
                    try:
                        col = int(getattr(getattr(table, "cursor_coordinate", None), "column", 0) or 0)
                        table.move_cursor(row=shown, column=col, animate=False, scroll=follow)
                    except Exception:
                        logger.debug("_resort_playlist_table: cursor restore failed")
                    break

    def _open_playlist_tracks_table(self):
        rv = getattr(self, "_right_view", None)
        if not rv or rv[0] not in ("playlist", "downloaded", "server", "server_genre"):
            return None
        try:
            table = self.query_one("#tracks_table", DataTable)
        except Exception:
            return None
        return table if getattr(table, "_pl_base_title", None) is not None else None

    def action_sort_playlist(self) -> None:
        """`s`: next sort criterion for the open playlist (view only)."""
        self._change_playlist_sort(cycle=True)

    def action_reverse_playlist_sort(self) -> None:
        """`S`: flip ascending/descending for the open playlist (view only)."""
        self._change_playlist_sort(reverse=True)

    def _change_playlist_sort(self, *, cycle=False, reverse=False) -> None:
        table = self._open_playlist_tracks_table()
        if table is None:
            self._notify(_t("[b]Open a playlist (or Library > Downloaded / Server Library) to sort its tracks.[/b]"))
            return
        prof = getattr(table, "_sort_profile", "playlist")
        keys, ck, cdk, _ = playlist_sort.profile(prof)
        key, desc = self._pl_sort_pref(prof)
        if cycle:
            key, desc = playlist_sort.next_key(key, keys), False
        if reverse:
            desc = not desc
        if prof == "playlist":
            self._pl_sort = (key, desc)
        else:
            self._pl_sort_pref(prof)
            self._sort_prefs[prof] = (key, desc)
        try:
            if not isinstance(config.LOCAL_CFG, dict):
                config.LOCAL_CFG = {}
            config.LOCAL_CFG[ck] = key
            config.LOCAL_CFG[cdk] = desc
            config.save_local_config(config.LOCAL_CFG)
        except Exception:
            logger.exception("saving playlist sort failed")
        self._resort_playlist_table(table, follow=True)
        self._set_table_title("tracks_table", self._pl_title(table._pl_base_title, prof))
        arrow = "↓" if desc else "↑"
        what = {"downloaded": _t("the copies are unchanged"), "server": _t("the server is unchanged")}.get(prof, _t("the playlist is unchanged"))
        self._notify(_t("[b]Sorted by {} {}[/b]  [dim](view only; {})[/dim]", _t(playlist_sort.SORT_LABELS[key]), arrow, what))

    # How many playlists keep their tracks in memory. Enough to make going back
    # and forth instant without holding every big playlist of a long session.
    _PLAYLIST_CACHE_MAX = 8

    # A cache hit paints instantly, which reads as "nothing happened". Hold the
    # "Loading…" line up for this long before swapping in the cached rows, so
    # opening a playlist / library view always has a short visual acknowledgement.
    # Cold loads show loading naturally (network latency) and are untouched.
    _CACHE_LOADING_MIN_S = 0.25

    def _playlist_cache_lock(self) -> threading.Lock:
        # Two playlists can finish loading at once, and read-modify-write on the
        # dict (the eviction loop especially) is not atomic even under the GIL.
        lock = getattr(self, "_pl_cache_lock", None)
        if lock is None:
            # Created once even when two loaders ask at the same moment: each
            # got its own lock before and the cache was not guarded at all (D-19).
            with self._PLAYLISTS_GEN_LOCK:
                lock = self.__dict__.get("_pl_cache_lock")
                if lock is None:
                    lock = self._pl_cache_lock = threading.Lock()
        return lock

    def _playlist_snaps(self) -> Dict[str, str]:
        snaps = getattr(self, "_playlist_snapshot_ids", None)
        if snaps is None:
            snaps = self._playlist_snapshot_ids = {}
        return snaps

    def _cached_playlist_snapshot(self, pl_id: str) -> Optional[str]:
        with self._playlist_cache_lock():
            if pl_id not in (getattr(self, "_playlist_cache", None) or {}):
                return None
            return self._playlist_snaps().get(pl_id)

    def _cache_playlist(self, pl_id: str, rows: List[Dict], liked: List[bool],
                        snapshot: Optional[str] = None) -> None:
        if not pl_id:
            return
        with self._playlist_cache_lock():
            if getattr(self, "_playlist_cache", None) is None:
                self._playlist_cache = {}
            cache = self._playlist_cache
            snaps = self._playlist_snaps()
            # Re-insert so the dict order is least- to most-recently loaded.
            cache.pop(pl_id, None)
            cache[pl_id] = (list(rows), list(liked))
            # P1: the snapshot_id read *before* paging. A change made while the
            # pages were coming only makes the next open download again.
            if snapshot:
                snaps[pl_id] = snapshot
            else:
                snaps.pop(pl_id, None)
            while len(cache) > self._PLAYLIST_CACHE_MAX:
                try:
                    old = next(iter(cache))
                    cache.pop(old)
                    snaps.pop(old, None)
                except StopIteration:
                    break

    def _patch_playlist_cache_liked(self, track_id: str, liked: bool) -> None:
        """A heart toggled in the app: fix it in the cached playlists too, or a
        reopen served from the cache (P1, unchanged snapshot) would show it stale."""
        if not track_id:
            return
        with self._playlist_cache_lock():
            cache = getattr(self, "_playlist_cache", None) or {}
            for key, (rows, lk) in list(cache.items()):
                for i, r in enumerate(rows):
                    if i < len(lk) and r.get("id") == track_id:
                        lk[i] = bool(liked)

    def _invalidate_playlist_cache(self, pl_id: str) -> None:
        """Drop a playlist's cached tracks after it has been modified, so the
        next open refetches instead of painting rows that no longer match."""
        if not pl_id:
            return
        with self._playlist_cache_lock():
            cache = getattr(self, "_playlist_cache", None)
            if cache:
                cache.pop(pl_id, None)
            self._playlist_snaps().pop(pl_id, None)
