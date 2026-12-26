"""Add to playlist (a key): one song, or every song of a highlighted album/artist/playlist/show with a confirmation over 25, and the playlist picker."""

from __future__ import annotations

import threading
import time
from textual.widgets import DataTable
from ..ui.keymap import esc as rich_escape  # Textual-safe: escapes every "[" (A5/C5)
from ..i18n import t as _t
from ..config import logger
from ..providers.spotify_fmt import SpotifyFmt


class PlaylistAddMixin:
    """Adding rows or whole containers to a playlist (part of QueueDevicesMixin)."""

    def action_add_to_playlist(self):
        req = getattr(self, "_require_cap", None)
        if callable(req) and not req("can_edit_playlists"):
            return
        if getattr(self, "_refuse_foreign_focused", lambda: False)():
            return
        try:
            focused = self.focused
            if not isinstance(focused, DataTable):
                self._notify(_t("[b]Select a track or episode in the list first.[/b]"))
                return
            row = self._get_cursor_row(focused)
            if row is None:
                self._notify(_t("[b]No row selected. Move to a track and try again.[/b]"), warn=True)
                return
            rtype, item_id, uri, name = self._row_add_target(focused, row)

            # A single playable item adds straight away. This is the common case
            # and also what happens when you are *inside* an album/playlist/artist
            # looking at its individual track (or episode) rows.
            if rtype in ("track", "episode"):
                norm = self._as_add_uri(uri or item_id, rtype)
                if not norm:
                    self._notify(_t('[b]Could not determine the URI for the selected item.[/b]'), warn=True)
                    return
                self._pick_playlist(_t("Save the highlighted song, [b]{}[/b], to:", rich_escape(name or norm)),
                                    [norm], label=name)
                return

            # A container row (album/single/playlist/artist/podcast) selected from
            # a listing: gather every track/episode it holds and add them all.
            if not item_id:
                self._notify(_t('[b]Could not identify the selected item.[/b]'), warn=True)
                return
            self._gather_container_and_add(rtype, item_id, name)
        except Exception:
            logger.exception('action_add_to_playlist failed')

    # A container with more than this many tracks asks for confirmation before
    # the bulk add, so a stray Ctrl+Shift+P on a huge playlist or an artist's
    # whole discography cannot silently dump hundreds of tracks into a playlist.
    _BULK_ADD_CONFIRM_MIN = 25

    def _row_add_target(self, table, row):
        """(rtype, item_id, uri, name) for the row under the cursor.

        A ``tracks_table`` has no ``row_to_type`` (its rows are always plain
        tracks); the search / saved-library tables carry the type per row."""
        rtype = (getattr(table, "row_to_type", {}) or {}).get(row) or "track"
        item_id = (getattr(table, "row_to_id", {}) or {}).get(row)
        uri = (getattr(table, "row_to_uri", {}) or {}).get(row)
        obj = (getattr(table, "row_to_obj", {}) or {}).get(row) or {}
        if not item_id:
            item_id = obj.get("id")
        model = getattr(table, "_model_rows", None)
        name = ""
        if model and 0 <= row < len(model):
            name = (model[row] or {}).get("title", "") or ""
        return rtype, item_id, uri, name

    def _as_add_uri(self, raw, rtype="track"):
        """Normalise a single item's URI for ``playlist_add_items``. Tracks and
        episodes are the only kinds a playlist accepts."""
        if not raw:
            return None
        s = str(raw)
        if s.startswith("spotify:"):
            return s
        if "open.spotify.com" in s:
            kind = "episode" if "/episode/" in s else "track"
            try:
                ident = s.split("/")[-1].split("?")[0]
                return f"spotify:{kind}:{ident}"
            except Exception:
                return s
        kind = "episode" if rtype == "episode" else "track"
        ident = (self.spotify._normalize_track_id(s) or s)
        return f"spotify:{kind}:{ident}"

    def _gather_container_and_add(self, rtype, item_id, name):
        """Fetch every track/episode a container holds (off the UI thread) and
        then hand off to the playlist picker, confirming first when it is big."""
        # Snapshot the view we launched from: an artist's whole discography is
        # many calls, and a gather that finishes after the user has moved on must
        # not pop a picker over an unrelated view.
        rv = getattr(self, "_right_view", None)
        origin = tuple(rv[:3]) if rv and len(rv) >= 3 else None
        label = name or rtype
        # Gathered a moment ago but not shown (the user had moved on): reuse it.
        kept = getattr(self, "_gathered_uris", None)
        if kept and kept[0] == (rtype, item_id) and time.monotonic() - kept[1] < 300:
            self._gathered_uris = None
            self._offer_gathered(list(kept[2]), label)
            return
        mark = self._input_mark()
        try:
            self._notify(_t("[b]Gathering tracks from[/b] {} …", rich_escape(label)), seconds=20)
        except Exception:
            logger.debug("_gather_container_and_add: ignored exception", exc_info=True)

        def worker():
            try:
                uris = self._collect_container_uris(rtype, item_id)
            except Exception:
                logger.exception("gather container %s %s failed", rtype, item_id)
                uris = None

            def done():
                cur = getattr(self, "_right_view", None)
                cur3 = tuple(cur[:3]) if cur and len(cur) >= 3 else None
                # Left the view while gathering: never a picker over the new view, but the
                # tracks are kept (same key on the item opens it) and an error is still said.
                # It used to return here silently, «Gathering tracks…» left on screen.
                moved_away = origin is not None and cur3 != origin
                try: self._clear_status_line()
                except Exception: logger.debug("done: ignored exception", exc_info=True)
                if uris is None:
                    self._notify(_t("[b]Could not gather tracks from[/b] {}.", rich_escape(label)), warn=True)
                    return
                if not uris:
                    self._notify(_t("[b]Nothing to add from[/b] {}.", rich_escape(label)), warn=True)
                    return
                if moved_away or self._input_mark() != mark:
                    # (moved_away: the user left the view while gathering. The tracks used to be
                    # thrown away silently, «Gathering tracks…» still on screen.)
                    # Keys pressed while gathering: the picker would take the
                    # panel and the focus from where the user went (as reported,
                    # 2026-11-25). Keep the tracks; the same key opens it at once.
                    self._gathered_uris = ((rtype, item_id), time.monotonic(), list(uris))
                    self._notify(_t("[b]{} tracks from[/b] {} [b]ready:[/b] press the same key on it to choose the playlist.",
                                    len(uris), rich_escape(label)), seconds=8)
                    return
                self._offer_gathered(uris, label)

            try:
                self.call_from_thread(done)
            except Exception:
                if not getattr(self, "_closing", False):
                    logger.exception("gather container done() failed")

        threading.Thread(target=worker, daemon=True).start()

    def _offer_gathered(self, uris, label):
        """The gathered tracks go to the playlist picker (confirming a big set)."""
        if len(uris) > self._BULK_ADD_CONFIRM_MIN:
            self._confirm_bulk_add(uris, label)
        else:
            self._pick_for_container(uris, label)

    def _pick_for_container(self, uris, label):
        """The same window as F and Multi-Add: it opens over the list, which stays where it was."""
        self._pick_playlist(_t("Add the {} songs of [b]{}[/b] to:", len(uris), rich_escape(str(label or ""))), list(uris))

    def _collect_container_uris(self, rtype, item_id):
        sp = self.spotify.ensure()
        if rtype in ("album", "single"):
            return self._album_track_uris(sp, item_id)
        if rtype == "playlist":
            return self._playlist_track_uris(item_id)
        if rtype == "podcast":
            return self._show_episode_uris(sp, item_id)
        if rtype == "artist":
            return self._artist_track_uris(sp, item_id)
        return []

    @staticmethod
    def _album_track_uris(sp, album_id):
        uris, offset = [], 0
        while True:
            pg = sp.album_tracks(album_id, limit=50, offset=offset) or {}
            for t in pg.get("items", []) or []:
                u = (t or {}).get("uri")
                if u:
                    uris.append(u)
            if pg.get("next"):
                offset += 50
            else:
                break
        return uris

    def _playlist_track_uris(self, playlist_id):
        uris, offset = [], 0
        while True:
            pg = self.spotify.playlist_items(
                playlist_id, limit=100, offset=offset,
                fields="items(item(uri),track(uri)),next") or {}
            items = pg.get("items", []) or []
            for it in items:
                u = SpotifyFmt.playlist_entry_track(it).get("uri")
                if u:
                    uris.append(u)
            if pg.get("next") and items:
                offset += 100
            else:
                break
        return uris

    @staticmethod
    def _show_episode_uris(sp, show_id):
        uris, offset = [], 0
        while True:
            pg = sp.show_episodes(show_id, limit=50, offset=offset) or {}
            items = pg.get("items", []) or []
            for e in items:
                u = (e or {}).get("uri")
                if u:
                    uris.append(u)
            if pg.get("next"):
                offset += 50
            else:
                break
        return uris

    def _artist_track_uris(self, sp, artist_id):
        """Every track across the artist's albums and singles (the full
        discography the user asked for), de-duplicated."""
        album_ids, seen = [], set()
        for atype in ("album", "single"):
            offset = 0
            while True:
                try:
                    pg = sp.artist_albums(artist_id, album_type=atype, limit=50, offset=offset) or {}
                except TypeError:
                    pg = sp.artist_albums(artist_id, album_type=atype, limit=50) or {}
                    for a in pg.get("items", []) or []:
                        aid = (a or {}).get("id")
                        if aid and aid not in seen:
                            seen.add(aid); album_ids.append(aid)
                    break
                for a in pg.get("items", []) or []:
                    aid = (a or {}).get("id")
                    if aid and aid not in seen:
                        seen.add(aid); album_ids.append(aid)
                if pg.get("next"):
                    offset += 50
                else:
                    break
        uris, seen_u = [], set()
        for aid in album_ids:
            for u in self._album_track_uris(sp, aid):
                if u and u not in seen_u:
                    seen_u.add(u); uris.append(u)
        return uris

    def _confirm_bulk_add(self, uris, label):
        """Make the user acknowledge the count before taking over the picker:
        a card (ConfirmBulkAddScreen), the view under it stays (2026-11-26)."""
        from .playlist_dialogs import ConfirmBulkAddScreen
        uris = list(uris)
        self._pending_container_add = {"uris": uris, "label": label}

        def answer(ok) -> None:
            self._pending_container_add = None
            if not ok:
                self._notify(_t("[b]Add cancelled:[/b] nothing was added."))
                return
            self._pick_for_container(uris, label)
        self.push_screen(ConfirmBulkAddScreen(len(uris), str(label or "")), answer)
