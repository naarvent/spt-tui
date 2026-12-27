"""Library views of saved items: liked songs, saved albums/artists/podcasts/episodes, recently played and Import Playlists, plus the streamed loader they share."""

from __future__ import annotations

import threading
from ..config import logger
from ..providers.spotify_fmt import SpotifyFmt
from ..providers.base import liked_signature
from ..i18n import t as _t


class SavedViewsMixin:
    """Saved-library tables (part of LibraryMixin)."""

    def _open_saved_artists(self):
        req = getattr(self, "_require_cap", None)
        if callable(req) and not req("can_follow_artists"):
            return
        # Unified with the other saved-list views via the shared streaming loader:
        # gains the session cache, generation/token guard and empty-vs-error
        # distinction. Followed artists uses cursor pagination (A3): the loader
        # asks by offset (0, 50, …), so remember the cursor for the next offset.
        cursors = {0: None}

        def fetch_page(offset):
            if offset not in cursors:
                return [], False
            sp = self.spotify.ensure()
            # A real API error propagates so the loader shows an error state
            # instead of a false "empty".
            artists, nxt = self._followed_artists_page(sp, cursors[offset])
            if nxt:
                cursors[offset + 50] = nxt
            rows = []
            for it in artists:
                if not it:
                    continue
                rows.append({
                    "type": "artist", "id": it.get("id"),
                    "uri": it.get("uri") or (it.get("external_urls") or {}).get("spotify", ""),
                    "title": it.get("name") or _t("(no name)"),
                    "artist": "", "album": "", "dur": "", "raw": it, "saved": True,
                })
            return rows, bool(nxt)
        self._stream_library_view(
            key="artists", title=_t("[b]Saved Artists[/b]"),
            loading_msg=_t("[b]Loading Saved Artists…[/b]"),
            empty_msg=_t("[b]No saved artists yet.[/b]") + self._navidrome_empty_hint("artists"),
            fetch_page=fetch_page, tracks_mode=False, layout="artists")

    def _navidrome_empty_hint(self, kind: str) -> str:
        """With Navidrome active, an empty Liked Songs / Saved Artists usually means
        they were never brought over (Navidrome keeps them as stars): say how,
        instead of a bare "nothing yet"."""
        if getattr(getattr(self, "spotify", None), "name", "") != "subsonic":
            return ""
        if kind == "liked":
            return "\n\n" + _t("Nothing starred on your Navidrome yet. To bring your Liked Songs from Spotify or "
                                 "YouTube Music: Library > Send to Navidrome (or [b]u[/b]) > Import from my Spotify "
                                 "account / my YouTube Music library > Liked Songs.")
        return "\n\n" + _t("No artist starred on your Navidrome yet. To bring the artists you follow: Library > Send "
                             "to Navidrome (or [b]u[/b]) > Import… > Followed Artists. An artist is starred only once "
                             "some of their songs are on the server, so import songs or albums first (or in the same go).")

    def _stream_library_view(self, *, key, title, loading_msg, empty_msg, fetch_page, tracks_mode, layout="full",
                             signature=None, page_signature=None):
        """Responsive, deduplicated loader shared by the saved-library views.

        - Immediate uniform feedback (Loading…) and, when a same-session cache
          exists, an instant paint of the cached rows before the network runs.
        - Progressive per-page paint on a cold load; the table widget is reused
          so the cursor/scroll are preserved (see _repaint_rows_from_model).
        - A single source of truth per view via the view token: a newer open (or
          leaving the view, or teardown) stops this worker fetching and painting,
          so a double Enter / Ctrl+R never accumulates workers and a stale load
          never overwrites a newer view.
        - Errors are kept distinct from an empty collection; partial data is
          preserved and never blanked.

        ``fetch_page(offset) -> (rows, has_next)`` runs in the worker and may
        raise; ``tracks_mode`` picks the tracks vs search render path.

        P1 (2026-11-26): ``signature()`` (worker thread) asks the provider for a
        cheap fingerprint of the list and ``page_signature()`` returns the one
        seen on the first page of the last full download. When both are equal
        and not None, the cached rows are the list and nothing is paged again.
        Any doubt (None, error, Ctrl+R) downloads the whole list as before.
        """
        token = self._new_view_token(key, "")
        rv = getattr(self, "_right_view", None)
        if rv and len(rv) >= 3:
            try:
                self._right_view = (rv[0], rv[1], rv[2], None)
            except Exception:
                logger.debug("_stream_library_view: ignored exception", exc_info=True)

        if getattr(self, "_lib_cache", None) is None:
            self._lib_cache = {}
        cache = self._lib_cache
        # Newest-load-per-key marker: lets a worker fill the cache even after the
        # user leaves the view, while a superseding load still wins the cache.
        if getattr(self, "_lib_gen", None) is None:
            self._lib_gen = {}
        self._lib_gen[key] = token
        cached = cache.get(key)
        progressive = cached is None
        state = {"table": None}
        if getattr(self, "_lib_cache_sig", None) is None:
            self._lib_cache_sig = {}
        sigs = self._lib_cache_sig
        force_full = bool(getattr(self, "_lib_force_reload", False))
        self._lib_force_reload = False

        def current():
            return (not getattr(self, "_closing", False)) and self._is_current_view(key, "", token)

        def render_first(rows):
            if tracks_mode:
                return self._render_tracks_table(
                    title, rows, [True] * len(rows),
                    context_uris=[r["uri"] for r in rows],
                )
            # Saved-library items are saved by definition — skip the redundant
            # saved-state revalidation the search view would otherwise fire.
            return self._render_search_table(title, rows, check_saved=False, layout=layout)

        def refresh_model(tbl, rows):
            if tbl is None:
                return render_first(rows)
            old = getattr(tbl, "_model_rows", None)
            if (tracks_mode and getattr(tbl, "id", "") == "tracks_table" and isinstance(old, list)
                    and len(old) <= len(rows) and all(a is b for a, b in zip(old, rows))):
                # A page more of the same list (nothing sorted it meanwhile):
                # append only the new rows. Re-adding every row per page was
                # O(n²): 3000 Liked Songs took ~6 s of CPU to open.
                tail = rows[len(old):]
                if tail:
                    lm = getattr(tbl, "_liked_map", None)
                    if lm is None:
                        lm = tbl._liked_map = {}
                    for i in range(len(old), len(rows)):
                        lm[i] = True
                    if getattr(tbl, "_context_uris", None) is None:
                        tbl._context_uris = [r["uri"] for r in old]
                    self._append_track_rows(tbl, tail)
                return tbl
            tbl._model_rows = list(rows)
            if tracks_mode:
                tbl._liked_map = dict.fromkeys(range(len(rows)), True)
                tbl._context_uris = [r["uri"] for r in rows]
            self._repaint_rows_from_model(tbl)
            return tbl

        def set_status(msg):
            # Progress now rides in the table's integrated border title (a no-op
            # until the table is mounted).
            # Saved albums / artists / podcasts paint in #search_table: "loading…"
            # and "partial — Ctrl+R" never showed there (F3E-4).
            self._set_table_title("tracks_table" if tracks_mode else "search_table", msg)

        def setup():
            if not current():
                return
            right = self._clear_right()
            right.update(loading_msg)
            if cached:
                # Same as the playlist path: rendering the cached rows in this
                # callstack overwrites loading_msg before Textual paints it, so a
                # cache hit reads as no response. Defer the cached paint a short
                # beat; guard against a fast refresh finishing first or the user
                # leaving the view.
                def _paint_cached():
                    if state["table"] is not None or not current():
                        return
                    state["table"] = render_first(list(cached))
                    if not state.get("fresh"):
                        set_status(_t("{}  [dim](refreshing…)[/dim]", title))
                self.set_timer(self._CACHE_LOADING_MIN_S, _paint_cached)

        def worker():
            try:
                self.call_from_thread(setup)
            except Exception:
                if getattr(self, "_closing", False):
                    logger.debug("library %s setup dropped during teardown", key)
                    return
                logger.exception("library %s setup failed", key)

            if cached and not force_full and callable(signature) and sigs.get(key) is not None:
                try:
                    now_sig = signature()
                except Exception:
                    logger.debug("library %s signature failed; full download", key, exc_info=True)
                    now_sig = None
                if now_sig is not None and now_sig == sigs.get(key) and current():
                    logger.debug("library %s unchanged: cached copy kept", key)
                    keep = list(cached)

                    def keep_cached():
                        state["fresh"] = True
                        if not current():
                            return
                        if state["table"] is not None:
                            state["table"] = refresh_model(state["table"], keep)
                            set_status(title)
                    try:
                        self.call_from_thread(keep_cached)
                    except Exception:
                        logger.debug("library %s keep-cached paint dropped", key, exc_info=True)
                    return

            rows = []
            errored = False
            offset = 0
            pages = 0
            try:
                while True:
                    if not current():
                        return  # superseded / left / closing: stop fetching
                    pages += 1
                    if pages > 400:
                        # A provider that always says "more" must not loop forever (F3E-18).
                        logger.warning("library %s: stopped after %d pages", key, pages - 1)
                        break
                    page_rows, has_next = fetch_page(offset)
                    rows += page_rows
                    if progressive:
                        snap, hn = list(rows), has_next
                        def emit(snap=snap, hn=hn):
                            if not current():
                                return
                            state["table"] = refresh_model(state["table"], snap)
                            set_status(_t("{}  [dim](loading {}…)[/dim]", title, len(snap)) if hn else title)
                        try:
                            self.call_from_thread(emit)
                        except Exception:
                            if getattr(self, "_closing", False):
                                return
                            logger.exception("library %s progressive paint failed", key)
                    if not has_next:
                        break
                    offset += 50
            except Exception:
                logger.exception("library %s page fetch failed", key)
                errored = True

            # Cache a clean full load independently of painting: a worker may
            # finish after the user left the view (it fills the cache) but only
            # the newest load for this key is allowed to write it.
            if not errored and rows and self._lib_gen.get(key) == token:
                cache[key] = list(rows)
                new_sig = page_signature() if callable(page_signature) else None
                if new_sig is not None:
                    sigs[key] = new_sig
                else:
                    sigs.pop(key, None)
            elif not errored and not rows and self._lib_gen.get(key) == token:
                # Emptied since the last load: drop the old rows, or the next open
                # paints them again (and keeps them if that load fails).
                cache.pop(key, None)
                sigs.pop(key, None)

            def finalize():
                if not current():
                    return
                if errored:
                    if state["table"] is not None or cached:
                        # Keep whatever we already have; never blank on a
                        # transient failure.
                        set_status(_t("{}  [dim](partial — Ctrl+R to retry)[/dim]", title))
                    else:
                        self._clear_right().update(_t("[b]Could not load. Press Ctrl+R to retry.[/b]"))
                        self._focus_sidebar_if_view_empty()
                    return
                if not rows:
                    self._clear_right().update(empty_msg)
                    self._focus_sidebar_if_view_empty()
                    return
                state["table"] = refresh_model(state["table"], rows)
                set_status(title)
            try:
                self.call_from_thread(finalize)
            except Exception:
                if getattr(self, "_closing", False):
                    logger.debug("library %s finalize dropped during teardown", key)
                else:
                    logger.exception("library %s finalize failed", key)

        threading.Thread(target=worker, daemon=True).start()

    def _open_saved_podcasts(self):
        req = getattr(self, "_require_cap", None)
        if callable(req) and not req("can_podcasts"):
            return
        def fetch_page(offset):
            sp = self.spotify.ensure()
            try:
                page = sp.current_user_saved_shows(limit=50, offset=offset) or {}
            except TypeError:
                # No offset support: only the first page, or it repeats forever (F3E-18).
                page = (sp.current_user_saved_shows(limit=50) or {}) if not offset else {}
            rows = []
            for it in page.get('items', []):
                show = (it.get('show') or {})
                if not show:
                    continue
                rows.append({
                    "type": "podcast", "id": show.get("id"),
                    "uri": show.get("uri") or show.get("external_urls", {}).get("spotify", ""),
                    "title": show.get("name", _t("(no title)")), "artist": show.get('publisher', ''),
                    "album": "", "dur": "", "raw": show, "saved": True,
                })
            return rows, bool(page.get('next'))
        self._stream_library_view(
            key="podcasts", title=_t("[b]Saved Podcasts[/b]"),
            loading_msg=_t("[b]Loading Saved Podcasts…[/b]"),
            empty_msg=_t("[b]No saved podcasts yet.[/b]"),
            fetch_page=fetch_page, tracks_mode=False, layout="podcasts")

    def _open_saved_episodes(self):
        req = getattr(self, "_require_cap", None)
        if callable(req) and not req("can_podcasts"):
            return
        def fetch_page(offset):
            sp = self.spotify.ensure()
            try:
                page = sp.current_user_saved_episodes(limit=50, offset=offset) or {}
            except TypeError:
                page = (sp.current_user_saved_episodes(limit=50) or {}) if not offset else {}
            rows = []
            for it in page.get('items', []):
                if not it:
                    continue
                ep = (it.get('episode') or {})
                if not ep:
                    continue
                # Spotify returns "tombstone" episode objects (every field None)
                # for unavailable episodes: the keys exist but the values are
                # null, so .get(key, default) yields None, not the default.
                # Coalesce explicitly and degrade instead of inventing data.
                show = (ep.get('show') or {})
                name = ep.get('name')
                dur_ms = ep.get('duration_ms')
                rows.append({
                    "type": "episode", "id": ep.get("id"),
                    "uri": ep.get("uri") or (ep.get("external_urls") or {}).get("spotify", ""),
                    "title": name or _t("(unavailable episode)"),
                    "artist": show.get('name') or "",
                    "album": "",
                    "dur": self.spotify.fmt_duration(dur_ms) if dur_ms else "",
                    "raw": ep, "saved": True,
                })
            return rows, bool(page.get('next'))
        self._stream_library_view(
            key="episodes", title=_t("[b]Saved Episodes[/b]"),
            loading_msg=_t("[b]Loading Saved Episodes…[/b]"),
            empty_msg=_t("[b]No saved episodes yet.[/b]"),
            fetch_page=fetch_page, tracks_mode=False)

    def _liked_page_rows(self, page) -> list:
        """Rows of one Liked Songs page (the open and the §4.6 quiet refresh)."""
        rows = []
        for it in (page or {}).get("items", []):
            track = (it.get("track") or {})
            if not track:
                continue
            rows.append({
                "id": track.get("id"), "uri": track.get("uri"),
                "title": track.get("name", ""),
                "artist": ", ".join(a.get("name", "") for a in track.get("artists", [])),
                "album": (track.get("album", {}) or {}).get("name", ""),
                "dur": self.spotify.fmt_duration(track.get("duration_ms") or 0),
                "added": SpotifyFmt.fmt_date(it.get("added_at")),
            })
        return rows

    def _open_liked_table(self):
        seen = {}

        def fetch_page(offset):
            page = self.spotify.saved_tracks(limit=50, offset=offset) or {}
            if offset == 0:
                seen["sig"] = liked_signature(page)
            return self._liked_page_rows(page), bool(page.get("next"))
        # A Liked Songs view implies every track is saved — no check_saved_tracks.
        self._stream_library_view(
            key="liked", title=_t("[b]Liked Songs[/b]"),
            loading_msg=_t("[b]Loading Liked Songs…[/b]"),
            empty_msg=_t("[b]No Liked Songs yet.[/b]") + self._navidrome_empty_hint("liked"),
            fetch_page=fetch_page, tracks_mode=True,
            signature=getattr(self.spotify, "saved_tracks_signature", None),
            page_signature=lambda: seen.get("sig"))

    def _open_recently_table(self):
        token = self._new_view_token("recent", "")
        rv = getattr(self, "_right_view", None)
        if rv and len(rv) >= 3:
            self._right_view = (rv[0], rv[1], rv[2], None)
        # Clear any stale view first so the loading message is actually visible —
        # a bare right_panel.update() leaves a previously-mounted table on top of
        # it, which is why opening Recently Played looked like nothing happened.
        # Runs on the UI thread (keyboard Enter and Ctrl+R both call this here).
        right = self._clear_right()
        if self._is_current_view("recent", "", token):
            right.update(_t("[b]Loading Recently Played…[/b]"))
        def worker():
            # A6: a failure (429, network, no history) is shown, never a
            # forever "Loading…" with nothing in the log.
            try:
                body()
            except Exception:
                logger.exception("Recently Played failed")
                def fail():
                    if self._is_current_view("recent", "", token):
                        self._clear_right().update(_t("[b]Could not load. Press Ctrl+R to retry.[/b]"))
                try:
                    self.call_from_thread(fail)
                except Exception:
                    logger.debug("recently played: error paint dropped", exc_info=True)

        def body():
            rows, ids = [], []
            page = self.spotify.recently_played(limit=50) or {}
            for it in page.get("items", []):
                track = (it.get("track") or {})
                if not track: continue
                rows.append({
                    "id": track.get("id"),
                    "uri": track.get("uri"),
                    "title": track.get("name", ""),
                    "artist": ", ".join(a.get("name", "") for a in track.get("artists", [])),
                    "album": (track.get("album", {}) or {}).get("name", ""),
                    "dur": self.spotify.fmt_duration(track.get("duration_ms") or 0),
                    "added": SpotifyFmt.fmt_date(it.get("played_at")),
                })
                if track.get("id"): ids.append(track.get("id"))
            got = dict(zip(ids, (self.spotify.check_saved_tracks(ids) if ids else []) or []))
            liked = [bool(got.get(r["id"])) for r in rows]   # by id: rows without one shift nothing
            def paint():
                if not self._is_current_view("recent", "", token): return
                if not rows:
                    self._clear_right().update(_t("[b]Nothing played yet.[/b]"))
                    return
                table = self._render_tracks_table(_t("[b]Recently Played[/b]"), rows, liked, context_uris=[r["uri"] for r in rows], profile="recent")
                if table is not None:
                    self._revalidate_liked_column(table, max_rows=100)
            self.call_from_thread(paint)
        threading.Thread(target=worker, daemon=True).start()

    def _open_saved_albums(self):
        def fetch_page(offset):
            page = self.spotify.ensure().current_user_saved_albums(limit=50, offset=offset) or {}
            rows = []
            for it in page.get("items", []):
                # Spotify returns a null item for an unavailable saved album;
                # accessing it.get() on None was crashing the whole page fetch.
                if not it:
                    continue
                album = (it.get("album") or {})
                if not album:
                    continue
                rows.append({
                    "type": "album", "id": album.get("id"),
                    "uri": album.get("uri") or album.get("external_urls", {}).get("spotify", ""),
                    "title": album.get("name", _t("(no title)")),
                    "artist": ", ".join([a.get("name", "") for a in (album.get("artists") or [])]),
                    "album": "", "dur": "", "raw": album, "saved": True,
                })
            return rows, bool(page.get("next"))
        self._stream_library_view(
            key="albums", title=_t("[b]Saved Albums[/b]"),
            loading_msg=_t("[b]Loading Saved Albums…[/b]"),
            empty_msg=_t("[b]No saved albums yet.[/b]"),
            fetch_page=fetch_page, tracks_mode=False)

    def _open_import_playlists(self):
        try:
            self._new_view_token('import_input', '')
            right = self._clear_right()
            _text, _hint = self._import_prompt_texts()
            right.update(_t("[b]Import playlists[/b]\n[dim]Fill it in in the window (Esc cancels).[/dim]"))
            self.level = self.LVL_VIEW
            if len(getattr(self, "screen_stack", ()) or ()) > 1:
                return
            from .playlist_dialogs import ImportPlaylistsScreen
            self.push_screen(ImportPlaylistsScreen(_text, _hint), self._import_playlists_answer)
        except Exception:
            logger.exception("_open_import_playlists simplified prompt failed")
