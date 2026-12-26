"""Quiet periodic refresh of the views while an import / upload runs (§4.6, 2026-11-26).

With Navidrome (Subsonic) as the active provider and a Send to Navidrome job
running, every ``view_refresh_s`` seconds (Settings > Upload to Navidrome;
default 60, 0 = off) the app re-reads, in a background thread:

* the sidebar playlists (``_load_playlists``: keeps the highlight by id);
* the open playlist or Liked Songs, repainted only when something changed,
  with the highlighted song kept highlighted (by identity, not by row number)
  and no "Loading…"/"(refreshing…)" title or status message, so it never
  competes with the job's progress on the Now Playing border.

Nothing runs while you type in a field, while the previous refresh is still on
its way, or with any other provider (the job writes to Navidrome only). The
timer exists only while a job runs.
"""

from __future__ import annotations

import threading
from typing import List, Optional

from textual.widgets import DataTable, Input

from .. import config
from ..config import logger

REFRESH_KEY = "view_refresh_s"
REFRESH_DEFAULT = 60
REFRESH_CHOICES = (0, 30, 60, 120)
MAX_PAGES = 200            # 20000 songs: a provider that always says "more" stops here


def refresh_every(cfg) -> int:
    v = (cfg or {}).get(REFRESH_KEY) if isinstance(cfg, dict) else None
    if v is None or isinstance(v, bool):
        return REFRESH_DEFAULT
    try:
        n = int(v)
    except (TypeError, ValueError):
        return REFRESH_DEFAULT
    return 0 if n <= 0 else max(15, n)


class LiveRefreshMixin:
    def _start_live_refresh(self) -> None:
        """UI thread, when a Navidrome job starts."""
        secs = refresh_every(config.LOCAL_CFG)
        self._stop_live_refresh()
        if not secs:
            return
        try:
            self._live_refresh_timer = self.set_interval(float(secs), self._live_refresh_tick)
        except Exception:
            logger.debug("live refresh timer not started", exc_info=True)

    def _stop_live_refresh(self) -> None:
        t = getattr(self, "_live_refresh_timer", None)
        self._live_refresh_timer = None
        if t is not None:
            try:
                t.stop()
            except Exception:
                logger.debug("live refresh timer stop failed", exc_info=True)

    def _live_refresh_tick(self) -> None:
        running = getattr(self, "_navidrome_running_now", None)
        if callable(running) and not running():
            self._stop_live_refresh()
            return
        prov = getattr(self, "spotify", None)
        if getattr(prov, "name", "") != "subsonic" or getattr(self, "_closing", False):
            return
        if isinstance(getattr(self, "focused", None), Input):
            return                          # typing: never under the user's fingers
        if getattr(self, "_live_refresh_busy", False):
            return
        rv = getattr(self, "_right_view", None)
        kind = rv[0] if rv else None
        key = rv[1] if rv and len(rv) > 1 else ""
        table = self._live_table()
        self._live_refresh_busy = True

        def work():
            try:
                inv = getattr(prov, "invalidate_caches", None)
                if callable(inv):
                    inv()
                try:
                    self._load_playlists(force=True)
                except Exception:
                    logger.debug("live refresh: sidebar playlists failed", exc_info=True)
                if table is None:
                    return
                if kind == "playlist" and key:
                    rows, liked = self._live_fetch_playlist(prov, key)
                elif kind == "liked":
                    rows = self._live_fetch_liked(prov)
                    liked = [True] * len(rows) if rows is not None else None
                else:
                    return
                if rows is None:
                    return
                self.call_from_thread(lambda: self._live_apply(kind, key, rv, table, rows, liked))
            except Exception:
                logger.debug("live refresh failed", exc_info=True)
            finally:
                self._live_refresh_busy = False
        threading.Thread(target=work, daemon=True, name="live-refresh").start()

    def _live_table(self) -> Optional[DataTable]:
        try:
            for t in self.query(DataTable):
                if getattr(t, "id", "") == "tracks_table" and isinstance(getattr(t, "_model_rows", None), list):
                    return t
        except Exception:
            pass
        return None

    def _live_fetch_playlist(self, prov, pl_id: str):
        rows: List[dict] = []
        ids: List[str] = []
        offset = 0
        for _ in range(MAX_PAGES):
            page = prov.playlist_items(pl_id, limit=100, offset=offset) or {}
            r, i = self._playlist_page_rows(page, offset)
            if not page.get("items"):
                break
            rows += r
            ids += i
            offset += 100
            total = int(page.get("total") or 0)
            if offset >= total:
                break
        vals = prov.check_saved_tracks(ids) if ids else []
        by_id = {tid: v for tid, v in zip(ids, vals or [])}
        liked = [bool(by_id.get(r.get("id"))) for r in rows]
        return rows, liked

    def _live_fetch_liked(self, prov):
        rows: List[dict] = []
        offset = 0
        for _ in range(MAX_PAGES):
            page = prov.saved_tracks(limit=50, offset=offset) or {}
            rows += self._liked_page_rows(page)
            if not page.get("next"):
                break
            offset += 50
        return rows

    @staticmethod
    def _live_same(table, rows, liked) -> bool:
        old = getattr(table, "_model_rows", None) or []
        if len(old) != len(rows):
            return False
        lm = getattr(table, "_liked_map", {}) or {}
        for i, (a, b) in enumerate(zip(old, rows)):
            if a.get("id") != b.get("id") or a.get("title") != b.get("title"):
                return False
            if liked is not None and bool(lm.get(i, False)) != bool(liked[i]):
                return False
        return True

    def _live_apply(self, kind, key, rv, table, rows, liked) -> None:
        """UI thread: only the same view, the same table, and only if it changed."""
        if getattr(self, "_right_view", None) != rv or not getattr(table, "is_attached", True):
            return
        if getattr(table, "_filter_query", ""):
            return                        # a "/" filter is on: leave the rows the user filtered
        if self._live_same(table, rows, liked):
            return
        # Keep the highlighted song by id (row 0 untouched = stay at the top).
        cur_id, cur_row = None, None
        try:
            r = table.cursor_row
            old = table._model_rows
            if r is not None and 0 < r < len(old):
                cur_id, cur_row = old[r].get("id"), r
        except Exception:
            cur_id = None
        if kind == "playlist":
            self._resort_playlist_table(table, replace=(rows, liked))
            try:
                self._cache_playlist(key, rows, liked)
            except Exception:
                logger.debug("live refresh: playlist cache not updated", exc_info=True)
            self._live_restore_cursor(table, cur_id, cur_row)
            return
        table._model_rows = list(rows)
        table._liked_map = dict.fromkeys(range(len(rows)), True)
        table._context_uris = [x.get("uri") for x in rows]
        self._repaint_rows_from_model(table)
        lib = getattr(self, "_lib_cache", None)
        if isinstance(lib, dict):
            lib["liked"] = list(rows)
        self._live_restore_cursor(table, cur_id, cur_row)

    def _live_restore_cursor(self, table, cur_id, cur_row) -> None:
        if cur_id is None:
            return
        model = getattr(table, "_model_rows", None) or []
        try:
            if 0 <= table.cursor_row < len(model) and model[table.cursor_row].get("id") == cur_id:
                return
        except Exception:
            pass
        hits = [i for i, x in enumerate(model) if x.get("id") == cur_id]
        if not hits:
            return                        # it left the list: the cursor stays on that row
        i = min(hits, key=lambda k: abs(k - (cur_row or 0)))   # the same song twice: the nearest
        try:
            shown = self._model_to_display_row(table, i)
            table.move_cursor(row=i if shown is None else shown, animate=False, scroll=False)
        except Exception:
            logger.debug("live refresh: cursor not restored", exc_info=True)
