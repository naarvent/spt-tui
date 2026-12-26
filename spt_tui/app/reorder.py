"""Hand ordering with Shift+↑ / Shift+↓ (§4.13, paso 4, 2026-11-26).

The same keys that move a song in the Queue view (``queue_move_up`` /
``queue_move_down``) now move what is highlighted:

* a playlist of the sidebar: the order is kept per provider in
  ``spt_config.json`` (``playlist_order``) and applied every time the list is
  painted; playlists the saved order does not know (new ones) go first, in
  the provider's order;
* an entry of the Library menu: ``library_order`` (one list for every
  provider; entries the active provider does not show keep their place);
* a song of an open playlist, when the provider can reorder it
  (``Provider.move_playlist_item``: Spotify own playlists, Subsonic /
  Navidrome, local playlists of YouTube Music / Local files), the view is in
  its default order (no ``s`` sort) and not filtered with ``/``. The row moves
  at once; if the server refuses, it moves back and the status line says why.
"""

from __future__ import annotations

import threading
import time
from typing import Dict, List, Optional

from textual.widgets import DataTable, Label

from .. import config
from ..config import logger
from ..i18n import t as _t
from ..ui.keymap import esc as rich_escape

PLAYLIST_ORDER_KEY = "playlist_order"
LIBRARY_ORDER_KEY = "library_order"


def ordered_by(items: List[dict], order: Optional[List[str]], key: str = "id") -> List[dict]:
    """``items`` in the saved ``order``; the ones it does not know go first, in
    their own order (a new playlist shows on top, like Spotify)."""
    if not order:
        return list(items)
    rank = {k: i for i, k in enumerate(order) if isinstance(k, str)}
    new = [it for it in items if it.get(key) not in rank]
    known = sorted((it for it in items if it.get(key) in rank), key=lambda it: rank[it.get(key)])
    return new + known


def ordered_names(names: List[str], order: Optional[List[str]]) -> List[str]:
    """Library entries in the saved order; entries it does not know stay at the
    end, in their default order."""
    if not order:
        return list(names)
    rank = {k: i for i, k in enumerate(order) if isinstance(k, str)}
    known = sorted((n for n in names if n in rank), key=lambda n: rank[n])
    return known + [n for n in names if n not in rank]


class ReorderMixin:
    REORDER_WAIT_S = 4.0

    # -- saved orders -------------------------------------------------- #
    def _cfg_dict(self) -> dict:
        if not isinstance(config.LOCAL_CFG, dict):
            config.LOCAL_CFG = {}
        return config.LOCAL_CFG

    def _order_provider_key(self) -> str:
        prov = getattr(self, "spotify", None)
        return str(getattr(prov, "name", None) or "default")

    def _saved_playlist_order(self) -> Optional[List[str]]:
        cfg = config.LOCAL_CFG if isinstance(config.LOCAL_CFG, dict) else {}
        allp = cfg.get(PLAYLIST_ORDER_KEY)
        if not isinstance(allp, dict):
            return None
        lst = allp.get(self._order_provider_key())
        return [x for x in lst if isinstance(x, str)] if isinstance(lst, list) else None

    def _apply_playlist_order(self, items: List[dict]) -> List[dict]:
        try:
            return ordered_by(items, self._saved_playlist_order())
        except Exception:
            logger.debug("playlist order not applied", exc_info=True)
            return list(items)

    def _apply_library_order(self, names: List[str]) -> List[str]:
        cfg = config.LOCAL_CFG if isinstance(config.LOCAL_CFG, dict) else {}
        order = cfg.get(LIBRARY_ORDER_KEY)
        try:
            return ordered_names(names, order if isinstance(order, list) else None)
        except Exception:
            logger.debug("library order not applied", exc_info=True)
            return list(names)

    def _save_order(self, key: str, value) -> None:
        cfg = self._cfg_dict()
        cfg[key] = value
        persist = getattr(self, "_persist_local_cfg", None)
        if callable(persist):
            try:
                persist()
            except Exception:
                logger.exception("could not save %s", key)

    # -- the keys ------------------------------------------------------- #
    def _reorder_focused(self, delta: int) -> bool:
        """Shift+↑/↓ outside the Queue view. True when it was handled."""
        f = getattr(self, "focused", None)
        if f is not None and f is getattr(self, "pl_list", None):
            self._move_sidebar_playlist(delta)
            return True
        if f is not None and f is getattr(self, "lib_list", None):
            self._move_library_entry(delta)
            return True
        if isinstance(f, DataTable) and getattr(f, "id", "") == "tracks_table":
            rv = getattr(self, "_right_view", None)
            if rv and rv[0] == "playlist":
                self._move_playlist_track(f, delta)
                return True
        return False

    @staticmethod
    def _swap_list_items(lv, i: int, j: int) -> None:
        a, b = lv.children[i], lv.children[j]
        da, db = getattr(a, "data", None), getattr(b, "data", None)
        la, lb = a.query_one(Label), b.query_one(Label)
        # What each label shows now (already translated; markup=False kept).
        ta = getattr(la, "content", None)
        tb = getattr(lb, "content", None)
        if ta is None or tb is None:
            ta, tb = la.render(), lb.render()
        a.data, b.data = db, da
        la.update(tb)
        lb.update(ta)

    def _move_sidebar_playlist(self, delta: int) -> None:
        lv = getattr(self, "pl_list", None)
        items = list(getattr(self, "playlists_cache", None) or [])
        if lv is None or not items:
            return
        i = lv.index
        n = len(lv.children)
        if i is None or n != len(items) or not (0 <= i < n):
            return
        j = i + delta
        if not (0 <= j < n):
            return                       # no wrap-around: the ends stay ends
        try:
            self._swap_list_items(lv, i, j)
        except Exception:
            logger.exception("moving a sidebar playlist failed")
            return
        items[i], items[j] = items[j], items[i]
        self.playlists_cache = items
        lv.index = j
        try:
            self.pl_index = j
        except Exception:
            pass
        allp = self._cfg_dict().get(PLAYLIST_ORDER_KEY)
        allp = dict(allp) if isinstance(allp, dict) else {}
        allp[self._order_provider_key()] = [str(p.get("id")) for p in items if p.get("id")]
        self._save_order(PLAYLIST_ORDER_KEY, allp)
        try:
            self._save_playlists_disk(items)
        except Exception:
            logger.debug("playlists disk cache not rewritten after a move", exc_info=True)

    def _move_library_entry(self, delta: int) -> None:
        lv = getattr(self, "lib_list", None)
        if lv is None:
            return
        n = len(lv.children)
        i = lv.index
        if i is None or not (0 <= i < n):
            return
        j = i + delta
        if not (0 <= j < n):
            return
        try:
            self._swap_list_items(lv, i, j)
        except Exception:
            logger.exception("moving a Library entry failed")
            return
        lv.index = j
        visible = [(getattr(li, "data", {}) or {}).get("name") for li in lv.children]
        visible = [v for v in visible if isinstance(v, str)]
        old = self._cfg_dict().get(LIBRARY_ORDER_KEY)
        old = [x for x in old if isinstance(x, str)] if isinstance(old, list) else []
        self._save_order(LIBRARY_ORDER_KEY, visible + [x for x in old if x not in visible])

    # -- songs of a playlist -------------------------------------------- #
    def _reorder_busy(self) -> bool:
        since = getattr(self, "_reorder_busy_since", None)
        if since is None:
            return False
        if time.monotonic() - since > self.REORDER_WAIT_S:
            self._reorder_busy_since = None
            return False
        return True

    def _move_playlist_track(self, table: DataTable, delta: int) -> None:
        prov = getattr(self, "spotify", None)
        rv = getattr(self, "_right_view", None)
        pdata = rv[3] if rv and len(rv) > 3 and isinstance(rv[3], dict) else {}
        pl_id = (rv[1] if rv and len(rv) > 1 else "") or pdata.get("id") or ""
        rows = getattr(table, "_model_rows", None)
        if not pl_id or not isinstance(rows, list) or not rows:
            return
        if not callable(getattr(prov, "move_playlist_item", None)) or \
                not getattr(prov, "can_move_playlist_items", lambda _p: False)(pl_id):
            self._notify(_t("[b]{}[/b] does not let apps reorder this playlist.",
                            rich_escape(_t(str(getattr(prov, "display_name", "") or "")))), warn=True)
            return
        key, desc = self._pl_sort_pref()
        if key != "default" or desc:
            self._notify(_t("Songs can only be reordered in the playlist's own order (press [b]s[/b] to cycle back to it)."),
                         warn=True)
            return
        if getattr(table, "_filter_query", ""):
            self._notify(_t("Clear the filter (/) to reorder the songs."), warn=True)
            return
        if prov.playlist_writable(pdata) is False:
            self._notify(_t("This playlist is not yours: it cannot be reordered."), warn=True)
            return
        from .multi_add import clean_list_title
        if clean_list_title(str(getattr(table, "_view_title", "") or ""))[1]:
            # The pages on their way were asked for with the old order.
            self._notify(_t("Wait for the playlist to finish loading to reorder it."), warn=True)
            return
        if self._reorder_busy():
            return                         # the last move is not confirmed yet
        try:
            i = int(table.cursor_row)
        except Exception:
            return
        j = i + delta
        if not (0 <= i < len(rows)) or not (0 <= j < len(rows)) or table.row_count != len(rows):
            return
        tid = rows[i].get("id")
        # Positions in the playlist, not on screen: entries that are gone from the provider have
        # no row, and still count there.
        src, dst = self._playlist_pos(rows, i), self._playlist_pos(rows, j)
        self._swap_playlist_rows(table, i, j)
        self._reorder_busy_since = time.monotonic()
        token = (pl_id, getattr(table, "_model_rows", None))

        def work():
            err = None
            try:
                ok = prov.move_playlist_item(pl_id, src, dst, track_id=tid)
            except Exception as exc:
                ok, err = False, (str(exc) or type(exc).__name__)
            self._reorder_busy_since = None
            try:
                self._invalidate_playlist_cache(pl_id)
            except Exception:
                logger.debug("playlist cache not invalidated after a move", exc_info=True)

            def back():
                cur = getattr(self, "_right_view", None)
                if ok or not cur or cur[1] != pl_id or getattr(table, "_model_rows", None) is not token[1]:
                    return
                self._swap_playlist_rows(table, j, i)
                self._notify(_t("[b]Could not reorder:[/b] {}", rich_escape(err or _t("the server refused it"))),
                             warn=True)
            if not ok:
                try:
                    self.call_from_thread(back)
                except Exception:
                    logger.debug("reorder rollback dropped (app closing?)", exc_info=True)
        threading.Thread(target=work, daemon=True, name="playlist-reorder").start()

    @staticmethod
    def _playlist_pos(rows, i: int) -> int:
        p = rows[i].get("_pos") if isinstance(rows[i], dict) else None
        return p if isinstance(p, int) else i

    def _swap_playlist_rows(self, table: DataTable, i: int, j: int) -> None:
        """Swap model rows i and j (and every per-row map) and repaint both."""
        rows = table._model_rows
        src, dst = self._playlist_pos(rows, i), self._playlist_pos(rows, j)
        rows[i], rows[j] = rows[j], rows[i]
        # The moved song takes ``dst``; the one it passed moves a single place.
        for k, pos in ((j, dst), (i, dst - 1 if dst > src else dst + 1)):
            if isinstance(rows[k], dict) and "_pos" in rows[k]:
                rows[k]["_pos"] = pos
        for attr in ("row_to_uri", "row_to_title", "row_to_id"):
            m = getattr(table, attr, None)
            if isinstance(m, dict):
                a, b = m.get(i), m.get(j)
                for k, v in ((i, b), (j, a)):
                    if v is None:
                        m.pop(k, None)
                    else:
                        m[k] = v
        lm = getattr(table, "_liked_map", None)
        if isinstance(lm, dict):
            lm[i], lm[j] = lm.get(j, False), lm.get(i, False)
        cu = getattr(table, "_context_uris", None)
        if isinstance(cu, list) and max(i, j) < len(cu):
            cu[i], cu[j] = cu[j], cu[i]
        if not self._repaint_track_rows(table, [i, j]):
            self._repaint_rows_from_model(table)
        try:
            table.move_cursor(row=j)
        except Exception:
            logger.debug("cursor not moved after a reorder", exc_info=True)

    def _ordered_snapshot(self) -> Dict[str, object]:
        """For tests and debugging: the saved orders."""
        cfg = config.LOCAL_CFG if isinstance(config.LOCAL_CFG, dict) else {}
        return {PLAYLIST_ORDER_KEY: cfg.get(PLAYLIST_ORDER_KEY), LIBRARY_ORDER_KEY: cfg.get(LIBRARY_ORDER_KEY)}
