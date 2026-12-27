"""Favourites: the f key on songs, albums, artists, podcasts and playlists (like/save/follow), with per-item locks and repainting the heart columns."""

from __future__ import annotations

import threading
from textual.widgets import DataTable
from ..config import logger
from ..i18n import t as _t

_FAV_GUARD_INIT = threading.Lock()


class FavoritesMixin:
    """Like / save / follow toggles (part of PlaybackMixin)."""

    @staticmethod
    def _call_first(sp, names, *args):
        """Call the first available method name on `sp` (spotipy version drift)."""
        for nm in names:
            try:
                if hasattr(sp, nm):
                    return getattr(sp, nm)(*args)
            except Exception:
                logger.debug("method %s failed", nm)
        return None

    @staticmethod
    def _call_first_ok(sp, names, *args):
        """Like _call_first but returns True only if a matching method existed
        and ran without raising. Used by favourite toggles so a failed mutation
        is not reported as success (P6)."""
        for nm in names:
            if hasattr(sp, nm):
                try:
                    getattr(sp, nm)(*args)
                    return True
                except Exception:
                    logger.exception("method %s failed", nm)
                    return False
        return False

    @staticmethod
    def _followed_artists_page(sp, after=None):
        """One cursor page of followed artists: ``(items, next_cursor)``.
        ``next_cursor`` is None on the last page. Errors propagate."""
        try:
            page = (sp.current_user_followed_artists(limit=50, after=after) if after
                    else sp.current_user_followed_artists(limit=50)) or {}
        except TypeError:
            if after:
                raise
            page = sp.current_user_followed_artists() or {}   # signature drift only
        arts = page.get('artists') or {}
        cur = (arts.get('cursors') or {}).get('after') if arts.get('next') else None
        return [a for a in (arts.get('items') or []) if a], cur

    @classmethod
    def _followed_artist_ids(cls, sp, stop_at=None, max_pages=100):
        """A3/B6: ids of every followed artist (Spotify pages 50 at a time by
        cursor). Stops early once ``stop_at`` is found. Errors propagate, so
        callers treat a failed check as "unknown", never as "not followed"."""
        ids, after = set(), None
        for _ in range(max_pages):
            items, after = cls._followed_artists_page(sp, after)
            ids.update(a.get('id') for a in items if a.get('id'))
            if not after or (stop_at is not None and stop_at in ids):
                break
        return ids

    def _warn_state_unknown(self):
        """Worker thread: the saved/followed check failed (429, network), so the
        toggle would be a guess. Say so and change nothing."""
        try:
            self.call_from_thread(lambda: self._notify(
                _t("[b]Couldn't check the current state[/b] — nothing changed, try again in a moment."),
                warn=True))
        except Exception:
            logger.debug("_warn_state_unknown: ignored exception", exc_info=True)

    def _fav_lock_for(self, rid):
        """Return a per-id lock so favourite read-modify-write on the SAME item
        is serialized (two quick presses can't both read the pre-state and issue
        duplicate ops), while different ids stay independent and concurrent (P7)."""
        guard = getattr(self, '_fav_locks_guard', None)
        if guard is None:
            with _FAV_GUARD_INIT:            # two first presses: one guard (D-19)
                guard = self.__dict__.get('_fav_locks_guard')
                if guard is None:
                    guard = self._fav_locks_guard = threading.Lock()
        with guard:
            locks = getattr(self, '_fav_locks', None)
            if locks is None:
                locks = self._fav_locks = {}
            lk = locks.get(rid)
            if lk is None:
                lk = locks[rid] = threading.Lock()
            return lk

    def _revalidate_saved_if_search(self, table):
        """After a favourite toggle in search results, re-check its saved column."""
        if table is None or getattr(table, 'id', '') != 'search_table':
            return
        try:
            threading.Thread(target=lambda: self._revalidate_saved_column(table, max_rows=200), daemon=True).start()
        except Exception:
            try:
                self._revalidate_saved_column(table, max_rows=200)
            except Exception:
                logger.debug("_revalidate_saved_if_search: ignored exception", exc_info=True)

    def _rows_for_track(self, table, tid):
        """Current row indices of track ``tid`` in ``table`` (row_to_id first,
        then the model rows' ids)."""
        rows = [rk for rk, v in (getattr(table, 'row_to_id', {}) or {}).items() if v == tid]
        if rows:
            return rows
        model = getattr(table, '_model_rows', None) or []
        out = []
        for i, r in enumerate(model):
            if not isinstance(r, dict):
                continue
            rid = r.get('id')
            if not rid and r.get('uri'):
                try: rid = self.spotify._normalize_track_id(r.get('uri'))
                except Exception: rid = None
            if rid == tid:
                out.append(i)
        return out

    def _toggle_track_favorite(self, tid, table, row):
        def worker():
            # P7: serialize read-modify-write per track id.
            lock = self._fav_lock_for(tid)
            lock.acquire()
            try:
                # None (or an exception) = the check could not tell; toggling on a
                # guess would save a liked track instead of removing it.
                try:
                    was_liked = (self.spotify.check_saved_tracks([tid]) or [None])[0]
                except Exception:
                    logger.warning("toggle favorite: saved check failed", exc_info=True)
                    was_liked = None
                if was_liked is None:
                    self._warn_state_unknown()
                    return
                if was_liked:
                    ok = self.spotify.remove_tracks([tid]); new_liked = False
                else:
                    ok = self.spotify.save_tracks([tid]); new_liked = True

                if not ok:
                    # P6: mutation failed -> never show a confirmed state.
                    try:
                        self.call_from_thread(lambda: self._notify(_t('[b]Could not update Liked Songs[/b]'), warn=True))
                    except Exception:
                        logger.debug("worker: ignored exception", exc_info=True)
                    return
                # The Queue view's 60 s heart cache must learn it too, or its next
                # 5 s refresh paints the old heart back (L3-3).
                lc = getattr(self, '_queue_liked_cache', None)
                if isinstance(lc, dict):
                    import time as _time
                    lc[tid] = (new_liked, _time.time())

                def paint():
                    try:
                        if table is not None and row is not None:
                            if not hasattr(table, '_liked_map'):
                                table._liked_map = {}
                            # The table may have been re-sorted/repainted while the
                            # request ran, so `row` can now hold another track:
                            # find the track's current row(s) by id instead.
                            for r in self._rows_for_track(table, tid):
                                table._liked_map[r] = new_liked
                                try: self._set_heart_icon(table, r, new_liked)
                                except Exception: logger.debug("paint: ignored exception", exc_info=True)
                        try: self._sync_liked_state_across_tables(tid, new_liked)
                        except Exception: logger.debug("paint: ignored exception", exc_info=True)
                        self._notify(_t("[b]{} Liked Songs[/b]", (_t('Added to') if new_liked else _t('Removed from'))))
                    except Exception:
                        logger.exception('paint after toggle favorite failed')
                try:
                    self.call_from_thread(paint)
                except Exception:
                    if getattr(self, '_closing', False):
                        logger.debug("toggle favorite paint dropped during teardown")
                    else:
                        logger.exception("toggle favorite paint: call_from_thread failed")

                # P6: revalidate the search saved-column only after success.
                self._revalidate_saved_if_search(table)
            except Exception:
                logger.exception('toggle track favorite failed')
            finally:
                lock.release()
        threading.Thread(target=worker, daemon=True).start()

    def _toggle_saved_item(self, sp, item_id, *, contains_name, add_names, del_names, label, view_key, refresh_fn, table=None):
        """Add/remove an album, show or episode from the library (shared shape)."""
        mark = self._input_mark()     # the refresh below must not undo keys pressed since
        def worker():
            # P7: serialize read-modify-write per item id.
            lock = self._fav_lock_for(item_id)
            lock.acquire()
            try:
                # _call_first returns None when the check failed: unknown, so do
                # not guess (it used to save an item the user meant to remove).
                try:
                    c = self._call_first(sp, [contains_name], [item_id])
                    if isinstance(c, list):
                        was = (None if not c or c[0] is None else bool(c[0]))
                    else:
                        was = None if c is None else bool(c)
                except Exception:
                    logger.warning("%s: saved check failed", label, exc_info=True)
                    was = None
                if was is None:
                    self._warn_state_unknown()
                    return
                if was:
                    ok = self._call_first_ok(sp, del_names, [item_id]); new = False
                else:
                    ok = self._call_first_ok(sp, add_names, [item_id]); new = True
                if not ok:
                    # P6: mutation failed -> never show a confirmed state.
                    try:
                        self.call_from_thread(lambda: self._notify(_t("[b]Could not update {}[/b]", label), warn=True))
                    except Exception:
                        logger.debug("worker: ignored exception", exc_info=True)
                    return
                try:
                    self.call_from_thread(lambda: (self._notify(f"[b]{_t('Saved') if new else _t('Removed from')} {_t(label)}[/b]"),
                                                   self._paint_saved_rows(table, item_id, new)))
                except Exception:
                    logger.debug("worker: ignored exception", exc_info=True)
                try:
                    # On the UI thread, as every view opening (L3-12): the view
                    # counters / _right_view were written from this worker, and
                    # the check is made again there in case the view changed.
                    def refresh():
                        rv = getattr(self, '_right_view', None)
                        if rv and rv[0] == view_key:
                            self._reopen_late(mark, refresh_fn)
                    self.call_from_thread(refresh)
                except Exception:
                    logger.debug("worker: ignored exception", exc_info=True)
                # P6: revalidate the search saved-column only after success.
                self._revalidate_saved_if_search(table)
            except Exception:
                logger.exception('%s save/remove failed', label)
            finally:
                lock.release()
        threading.Thread(target=worker, daemon=True).start()

    def _toggle_artist_favorite(self, sp, aid, table=None):
        mark = self._input_mark()     # the refresh below must not undo keys pressed since
        def worker():
            # P7: serialize read-modify-write per artist id.
            lock = self._fav_lock_for(aid)
            lock.acquire()
            try:
                try:
                    following = aid in self._followed_artist_ids(sp, stop_at=aid)
                except Exception:
                    logger.warning("artist follow: check failed", exc_info=True)
                    self._warn_state_unknown()
                    return
                if following:
                    ok = self._call_first_ok(sp, ['current_user_unfollow_artists', 'user_unfollow_artists', 'unfollow_artists'], [aid]); new = False
                else:
                    ok = self._call_first_ok(sp, ['current_user_follow_artists', 'user_follow_artists', 'follow_artists'], [aid]); new = True
                if not ok:
                    # P6: mutation failed -> never show a confirmed state.
                    try:
                        self.call_from_thread(lambda: self._notify(_t('[b]Could not update Artist follow[/b]'), warn=True))
                    except Exception:
                        logger.debug("worker: ignored exception", exc_info=True)
                    return
                try:
                    self.call_from_thread(lambda: (self._notify(_t("[b]{} Artist[/b]", (_t('Followed') if new else _t('Unfollowed')))),
                                                   self._paint_saved_rows(table, aid, new)))
                except Exception:
                    logger.debug("worker: ignored exception", exc_info=True)
                try:
                    def refresh():
                        rv = getattr(self, '_right_view', None)
                        if rv and rv[0] == 'artists':
                            self._reopen_late(mark, self._open_saved_artists)
                    self.call_from_thread(refresh)       # L3-12
                except Exception:
                    logger.debug("worker: ignored exception", exc_info=True)
                # P6: revalidate the search saved-column only after success.
                self._revalidate_saved_if_search(table)
            except Exception:
                logger.exception('artist follow/unfollow failed')
            finally:
                lock.release()
        threading.Thread(target=worker, daemon=True).start()

    def _paint_saved_rows(self, table, item_id, saved: bool) -> None:
        """UI thread: show the new saved/followed heart on the row(s) of
        ``item_id`` in ``table`` (search grid panels, artist pages…), right
        after a successful toggle — those tables are not re-checked later."""
        if table is None or getattr(table, 'parent', None) is None:
            return
        try:
            model = getattr(table, '_model_rows', None) or []
            rows = self._rows_for_track(table, item_id)
            if not rows:
                return
            if not hasattr(table, '_liked_map') or table._liked_map is None:
                table._liked_map = {}
            for r in rows:
                if r < len(model) and isinstance(model[r], dict):
                    model[r]['saved'] = bool(saved)
                table._liked_map[r] = bool(saved)
            self._repaint_rows_from_model(table)
        except Exception:
            logger.exception('saved heart repaint failed')

    def _toggle_playlist_follow(self, sp, pid, table=None):
        def worker():
            lock = self._fav_lock_for(pid)
            lock.acquire()
            try:
                try:
                    was = (sp.current_user_follows_playlists_contains([pid]) or [None])[0]
                except Exception:
                    logger.warning("playlist follow: check failed", exc_info=True)
                    was = None
                if was is None:
                    self._warn_state_unknown()
                    return
                was = bool(was)
                try:
                    (sp.local_unfollow_playlists if was else sp.local_follow_playlists)([pid])
                    ok = True
                except Exception:
                    logger.exception('playlist follow toggle failed')
                    ok = False
                if not ok:
                    try:
                        self.call_from_thread(lambda: self._notify(_t('[b]Could not update Playlists[/b]'), warn=True))
                    except Exception:
                        logger.debug("worker: ignored exception", exc_info=True)
                    return
                new = not was

                def paint():
                    self._notify(_t("[b]{} Playlists[/b]", (_t('Removed from') if was else _t('Added to'))))
                    self._paint_saved_rows(table, pid, new)
                try:
                    self.call_from_thread(paint)
                except Exception:
                    logger.debug("paint: ignored exception", exc_info=True)
                self._load_playlists(force=True)
            finally:
                lock.release()
        threading.Thread(target=worker, daemon=True).start()

    def action_toggle_favorite(self):
        if not self._playback_allowed("can_like"):
            return
        if getattr(self, "_refuse_foreign_focused", lambda: False)():
            return
        try:
            focused = getattr(self, 'focused', None)
            table = row = rtype = item_id = uri = None
            # Sidebar playlist + local-follow provider: f unfollows / removes it.
            try:
                from textual.widgets import ListView
                if isinstance(focused, ListView) and getattr(focused, 'id', '') == 'pl_list' \
                        and focused.index is not None:
                    sp = self.spotify.ensure()
                    if hasattr(sp, 'current_user_follows_playlists_contains'):
                        pdata = getattr(focused.children[focused.index], 'data', {}) or {}
                        if pdata.get('id'):
                            if pdata.get('_local') or str(pdata['id']).startswith('local:'):
                                # P-1: f never deletes a local playlist (it would take
                                # every song with it); deleting has its own action.
                                self._notify(_t("Local playlists are not removed with f."), warn=True)
                                return
                            self._toggle_playlist_follow(sp, pdata['id'])
                            return
            except Exception:
                logger.exception('sidebar playlist favourite failed')

            if isinstance(focused, DataTable):
                table = focused
                row = self._get_cursor_row(table)
                if row is not None:
                    try:
                        model_rows = getattr(table, '_model_rows', []) or []
                        obj = model_rows[row] if row < len(model_rows) else {}
                    except Exception:
                        obj = {}
                    rtype = getattr(table, 'row_to_type', {}).get(row) or (obj.get('type') if isinstance(obj, dict) else None)
                    item_id = getattr(table, 'row_to_id', {}).get(row) or (obj.get('id') if isinstance(obj, dict) else None)
                    uri = getattr(table, 'row_to_uri', {}).get(row) or (obj.get('uri') if isinstance(obj, dict) else None)

            # Resolved straight from the focused row: dispatch (mutation already
            # runs on its own worker).
            if item_id or uri:
                self._toggle_favorite_dispatch(rtype, item_id, uri, table, row)
                return

            # P5: nothing focused -> resolve the currently-playing item. Prefer
            # the cached now-playing state (kept fresh by _sync_playback) so the
            # UI thread never blocks; only if that is empty fall back to a
            # get_playback() lookup, and run it on a worker so this keypress
            # returns immediately.
            cached = getattr(self, '_bar_last_track', None) or {}
            c_id, c_uri = cached.get('id'), cached.get('uri')
            if c_id or c_uri:
                self._toggle_favorite_dispatch(cached.get('type'), c_id, c_uri, None, None)
                return

            def _resolve_worker():
                try:
                    item = (self.spotify.get_playback() or {}).get('item') or {}
                except Exception:
                    logger.exception('toggle favorite: get_playback failed')
                    item = {}
                r_type, r_id, r_uri = item.get('type'), item.get('id'), item.get('uri')
                if not r_id and not r_uri:
                    try:
                        self.call_from_thread(lambda: self._notify(_t('[b]No item selected or playing[/b]'), warn=True))
                    except Exception:
                        logger.debug("_resolve_worker: ignored exception", exc_info=True)
                    return
                try:
                    self.call_from_thread(lambda: self._toggle_favorite_dispatch(r_type, r_id, r_uri, None, None))
                except Exception:
                    self._toggle_favorite_dispatch(r_type, r_id, r_uri, None, None)
            threading.Thread(target=_resolve_worker, daemon=True).start()
        except Exception:
            logger.exception("action_toggle_favorite failed")

    def _toggle_favorite_dispatch(self, rtype, item_id, uri, table, row):
        try:
            if not item_id and uri:
                try: item_id = self.spotify._normalize_track_id(uri)
                except Exception: logger.debug("_toggle_favorite_dispatch: ignored exception", exc_info=True)
            if not item_id and not uri:
                try: self._notify(_t('[b]No item selected or playing[/b]'), warn=True)
                except Exception: logger.debug("_toggle_favorite_dispatch: ignored exception", exc_info=True)
                return

            sp = self.spotify.ensure()
            typ = (str(rtype or '')).lower()
            if not typ and uri and 'track' in uri:
                typ = 'track'
            rid = item_id or (self.spotify._normalize_track_id(uri) if uri else None)

            if typ in ('track', ''):
                if not rid:
                    self._notify(_t('[b]Could not determine track id[/b]'), warn=True); return
                self._toggle_track_favorite(rid, table, row)
            elif typ in ('album', 'single'):
                if not rid:
                    self._notify(_t('[b]Could not determine album id[/b]'), warn=True); return
                self._toggle_saved_item(sp, rid,
                    contains_name='current_user_saved_albums_contains',
                    add_names=['current_user_saved_albums_add', 'current_user_saved_albums_save'],
                    del_names=['current_user_saved_albums_delete', 'current_user_saved_albums_remove'],
                    label='Saved Albums', view_key='albums', refresh_fn=self._open_saved_albums, table=table)
            elif typ == 'artist':
                if not rid:
                    self._notify(_t('[b]Could not determine artist id[/b]'), warn=True); return
                self._toggle_artist_favorite(sp, rid, table=table)
            elif typ == 'playlist' and hasattr(sp, 'current_user_follows_playlists_contains'):
                # Providers whose playlist "follow" is local (YouTube Music):
                # f adds it to / removes it from the sidebar Playlists.
                # (Spotify's client has no such method: unchanged there.)
                if not rid:
                    self._notify(_t('[b]Could not determine playlist id[/b]'), warn=True); return
                self._toggle_playlist_follow(sp, rid, table=table)
            elif typ in ('podcast', 'show'):
                if not rid:
                    self._notify(_t('[b]Could not determine show id[/b]'), warn=True); return
                self._toggle_saved_item(sp, rid,
                    contains_name='current_user_saved_shows_contains',
                    add_names=['current_user_saved_shows_add', 'current_user_saved_shows_save'],
                    del_names=['current_user_saved_shows_delete', 'current_user_saved_shows_remove'],
                    label='Saved Podcasts', view_key='podcasts', refresh_fn=self._open_saved_podcasts, table=table)
            elif typ == 'episode':
                if not rid:
                    self._notify(_t('[b]Could not determine episode id[/b]'), warn=True); return
                self._toggle_saved_item(sp, rid,
                    contains_name='current_user_saved_episodes_contains',
                    add_names=['current_user_saved_episodes_add', 'current_user_saved_episodes_save'],
                    del_names=['current_user_saved_episodes_delete', 'current_user_saved_episodes_remove'],
                    label='Saved Episodes', view_key='episodes', refresh_fn=self._open_saved_episodes, table=table)
            else:
                try: self._notify(_t('[b]Favorite action not supported for this item type[/b]'))
                except Exception: logger.debug("_toggle_favorite_dispatch: ignored exception", exc_info=True)
                return
            # P6: the search saved-column revalidation is now chained inside each
            # toggle worker, after the mutation succeeds (no longer fired here,
            # where it raced the mutation).
        except Exception:
            logger.exception("_toggle_favorite_dispatch failed")
