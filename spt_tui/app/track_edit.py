"""Editing a playlist's songs from the table: Delete with its confirmation, and removing a track.
Multi-Add lives in multi_add.py."""

from __future__ import annotations

import threading
from textual.widgets import ListView, ListItem, DataTable
from ..ui.keymap import esc as rich_escape  # Textual-safe: escapes every "[" (A5/C5)
from ..config import logger
from ..providers.spotify_fmt import SpotifyFmt
from ..i18n import t as _t


class TrackEditMixin:
    """Multi-add toggle and track removal (part of NavigationMixin)."""

    def action_delete(self) -> None:
        req = getattr(self, "_require_cap", None)
        if callable(req) and not req("can_edit_playlists"):
            return
        if len(getattr(self, "screen_stack", ()) or ()) > 1:
            return                          # a card is up: it handles its own keys
        try:
            # A removal is armed: this second press is the confirmation.
            if getattr(self, "_pending_remove_track", None):
                self._apply_pending_remove_track()
                return
            focused = getattr(self, 'focused', None)
            if isinstance(focused, ListView) and getattr(focused, 'id', '') == 'pl_list' and focused.index is not None:
                li: ListItem = focused.children[focused.index]
                pdata = getattr(li, 'data', {}) or {}
                pl_name = pdata.get('name') or ''
                pl_id = pdata.get('id')
                if not pl_id:
                    try: self._notify(_t('[b]Could not determine playlist id to delete.[/b]'), warn=True)
                    except Exception: logger.debug("action_delete: ignored exception", exc_info=True)
                    return
                self._pending_delete_playlist = {'id': pl_id, 'name': pl_name}
                from .playlist_dialogs import DeletePlaylistScreen, delete_effect, playlist_track_count
                # Context from what the sidebar already has (no network): the
                # track count when known, and what "delete" means here.
                entry = next((p for p in (getattr(self, "playlists_cache", None) or [])
                              if isinstance(p, dict) and p.get("id") == pl_id), None)
                prov = getattr(self, "spotify", None)
                effect = delete_effect(str(getattr(prov, "name", "") or ""), entry,
                                       str(getattr(prov, "display_name", "") or ""), str(pl_id))
                where = (_t("in the local library") if self._cap("local_library")
                         else _t("on {}", _t(getattr(self.spotify, 'display_name', 'Spotify'))))
                keys = set()
                try:
                    from ..ui import keymap as km
                    km_obj = getattr(self, "keymap", None)
                    spec = km_obj.keys_for("delete") if km_obj is not None else "ctrl+d"
                    keys = set(km.split_keys(spec)) if spec else set()
                except Exception:
                    logger.debug("action_delete: keymap lookup failed", exc_info=True)
                pending = self._pending_delete_playlist
                # The request rides in the callback: nothing that clears
                # _pending_delete_playlist meanwhile can swallow the answer.
                self.push_screen(DeletePlaylistScreen(pl_name, str(where), confirm_keys=keys,
                                                      tracks=playlist_track_count(entry), effect=effect),
                                 lambda ok, p=pending: self._delete_playlist_answer(ok, p))
                return

            focused = getattr(self, 'focused', None)
            if isinstance(focused, DataTable) and getattr(focused, 'id', '') == 'tracks_table':
                row = self._get_cursor_row(focused)
                if row is None:
                    try: self._notify(_t('[b]No track selected to delete.[/b]'), warn=True)
                    except Exception: logger.debug("action_delete: ignored exception", exc_info=True)
                    return
                rv = getattr(self, '_right_view', None)
                pl_id = None; pdata = None
                if rv and len(rv) >= 3 and rv[0] == 'playlist':
                    pl_id = rv[1]; pdata = rv[3]
                if not pl_id:
                    try: self._notify(_t('[b]Not viewing a playlist; cannot delete track here.[/b]'))
                    except Exception: logger.debug("action_delete: ignored exception", exc_info=True)
                    return
                uri = getattr(focused, 'row_to_uri', {}).get(row) or getattr(focused, 'row_to_id', {}).get(row)
                if not uri:
                    try: self._notify(_t('[b]Could not determine track URI to remove.[/b]'), warn=True)
                    except Exception: logger.debug("action_delete: ignored exception", exc_info=True)
                    return

                title = getattr(focused, 'row_to_title', {}).get(row, '') or _t('this track')
                position = None
                try:
                    mr = getattr(focused, '_model_rows', None) or []
                    if 0 <= row < len(mr) and isinstance(mr[row], dict):
                        position = mr[row].get('_pos')
                except Exception:
                    position = None
                self._confirm_remove_track(pl_id, uri, title, pdata, position=position)
                return

            try:
                self._notify(_t('[b]Delete action not applicable in current context.[/b]'))
            except Exception:
                logger.debug("action_delete: ignored exception", exc_info=True)
        except Exception:
            logger.exception('action_delete failed')

    def _confirm_remove_track(self, pl_id: str, track_uri: str, title: str, pdata=None, position=None) -> None:
        """Arm a removal and ask first.

        Deleting a whole playlist makes you type its name, but removing a track
        used to fire on the keypress — the small destructive action had less of a
        safety net than the big one.
        """
        rv = getattr(self, "_right_view", None)
        self._pending_remove_track = {"playlist": pl_id, "uri": track_uri,
                                      "title": title, "pdata": pdata,
                                      "position": position,
                                      "view": tuple(rv[:3]) if rv else None}
        self._notify(_t("[b]Remove[/b] {} [b]from the playlist?[/b]  Ctrl+D again to confirm, Esc to cancel.", rich_escape(str(title))), warn=True, sticky=True)

    def _cancel_remove_track(self) -> None:
        if getattr(self, "_pending_remove_track", None) is None:
            return
        self._pending_remove_track = None
        self._notify(_t("[b]Removal cancelled.[/b]"))

    def _apply_pending_remove_track(self) -> None:
        pending = getattr(self, "_pending_remove_track", None)
        if not pending:
            return
        origin = pending.get("view")
        current = getattr(self, "_right_view", None)
        if origin is not None and (not current or tuple(current[:3]) != origin):
            self._pending_remove_track = None
            self._clear_status_line()
            return
        self._pending_remove_track = None
        self._clear_status_line()
        self._remove_track_from_playlist(pending["playlist"], pending["uri"],
                                         pending.get("pdata"),
                                         position=pending.get("position"))

    def _remove_track_from_playlist(self, pl_id: str, track_uri: str, pdata=None, position=None) -> None:
        """Remove one track from a playlist, off-thread, then reopen the view.

        spotipy renamed this call across versions, so the known names are tried
        in turn, each with the plain URI and then a normalised one.

        With ``position`` (the entry's real index in the playlist) only that
        occurrence is removed, so a duplicated track keeps its other copies.
        If that call fails (the playlist changed since it was loaded) the URI is
        looked up again and the nearest occurrence is removed instead; never
        "remove every occurrence", which would delete more than was selected.
        """
        rv0 = getattr(self, "_right_view", None)
        view0 = tuple(rv0[:3]) if isinstance(rv0, tuple) and len(rv0) >= 3 else None
        mark = self._input_mark()

        def reopen():
            # Only where the removal was confirmed: not over a view opened since (F3E-9).
            # Keys pressed meanwhile keep their focus and cursor (_reopen_late).
            rv = getattr(self, "_right_view", None)
            if view0 is None or (isinstance(rv, tuple) and tuple(rv[:3]) == view0):
                self._reopen_late(mark, lambda: self._open_playlist_table(pdata))

        def worker():
            try:
                sp = self.spotify.ensure()
                tid = self.spotify._normalize_track_id(track_uri) or track_uri
                candidates = [track_uri, f'spotify:track:{tid}', f'spotify:episode:{tid}']
                removed = False
                if isinstance(position, int) and not isinstance(position, bool) and position >= 0:
                    func = getattr(sp, 'playlist_remove_specific_occurrences_of_items', None)
                    if func is not None:
                        for cand in candidates[:2]:
                            try:
                                func(pl_id, [{'uri': cand, 'positions': [position]}])
                                removed = True; break
                            except Exception:
                                logger.exception('remove specific occurrence failed')
                        if not removed:
                            # The playlist changed since it was loaded (no
                            # snapshot_id is kept), so `position` no longer holds
                            # this URI. Find the URI in the current playlist and
                            # remove the occurrence nearest the old position:
                            # still exactly one copy, never all of them.
                            try:
                                new_pos = self._nearest_playlist_position(pl_id, candidates[:3], position)
                                if new_pos is not None:
                                    cand, p = new_pos
                                    func(pl_id, [{'uri': cand, 'positions': [p]}])
                                    removed = True
                            except Exception:
                                logger.exception('remove occurrence by URI fallback failed')
                    methods = []
                else:
                    # No position (a row without _pos): first the nearest copy by
                    # URI, one occurrence only, as the docstring promises; "remove
                    # every occurrence" only as the very last resort (A-3).
                    func = getattr(sp, 'playlist_remove_specific_occurrences_of_items', None)
                    if func is not None:
                        try:
                            new_pos = self._nearest_playlist_position(pl_id, candidates[:3], 0)
                            if new_pos is not None:
                                cand, p = new_pos
                                func(pl_id, [{'uri': cand, 'positions': [p]}])
                                removed = True
                        except Exception:
                            logger.exception('remove one occurrence by URI failed')
                    methods = [] if removed else [
                        'playlist_remove_items',
                        'playlist_remove_tracks',
                        'playlist_remove_all_occurrences_of_items',
                    ]
                for mname in methods:
                    try:
                        if hasattr(sp, mname):
                            func = getattr(sp, mname)
                            func(pl_id, [candidates[0]])
                            removed = True; break
                    except Exception:
                        try:
                            func(pl_id, [candidates[1]])
                            removed = True; break
                        except Exception:
                            logger.debug("worker: ignored exception", exc_info=True)
                if removed:
                    # Before the reopen below, or it would paint the cached rows
                    # and the deleted track would flash back on screen.
                    self._invalidate_playlist_cache(pl_id)
                    self._last_removed = (pl_id, candidates[0] if str(candidates[0]).startswith("spotify:")
                                          else candidates[1],
                                          position if isinstance(position, int) and position >= 0 else None)
                    try:
                        if pdata:
                            self.call_from_thread(reopen)
                        else:
                            try: threading.Thread(target=lambda: self._load_playlists(force=True), daemon=True).start()
                            except Exception: logger.debug("worker: ignored exception", exc_info=True)
                        self.call_from_thread(lambda: self._notify(_t('[b]Track removed from playlist.[/b]')))
                    except Exception:
                        logger.debug("worker: ignored exception", exc_info=True)
                else:
                    try: self.call_from_thread(lambda: self._notify(_t('[b]Could not remove track from playlist.[/b]'), warn=True))
                    except Exception: logger.debug("worker: ignored exception", exc_info=True)
            except Exception:
                logger.exception('Error removing track from playlist')
                # Confirmed twice and then nothing at all on screen (F3E-9).
                try:
                    self.call_from_thread(lambda: self._notify(
                        _t('[b]Could not remove track from playlist.[/b]'), warn=True))
                except Exception:
                    logger.debug("remove track: error notice dropped", exc_info=True)

        threading.Thread(target=worker, daemon=True).start()

    def _nearest_playlist_position(self, pl_id, uris, position):
        """(uri, index) of the entry matching one of ``uris`` closest to
        ``position`` in the playlist as it is now, or None. Worker thread."""
        wanted = {u for u in uris if u}
        best = None
        offset = 0
        while True:
            pg = self.spotify.playlist_items(
                pl_id, limit=100, offset=offset,
                fields="items(item(uri),track(uri)),next") or {}
            items = pg.get("items", []) or []
            for n, it in enumerate(items):
                u = SpotifyFmt.playlist_entry_track(it).get("uri")
                if u in wanted:
                    idx = offset + n
                    if best is None or abs(idx - position) < abs(best[1] - position):
                        best = (u, idx)
            if pg.get("next") and items:
                offset += 100
            else:
                break
        return best
