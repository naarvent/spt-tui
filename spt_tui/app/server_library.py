"""Library > Server Library: browse everything a Subsonic / Navidrome server holds.

One entry in Library, several views of the same library. The ``b`` key cycles
them (and, from anywhere else -- an artist page opened from the list, another
playlist -- jumps back to the list):

* Artists          -> Enter opens the artist page (albums, singles, top songs)
* Albums A-Z       -> Enter opens the album
* Albums by artist -> same, ordered by artist
* Newest albums    -> same, most recently added first
* Genres           -> Enter lists the songs of that genre
* Songs            -> every song in one table, ``s`` / ``S`` to sort

Song tables (Songs and a genre) are plain track tables, so ``a`` / Multi-Add
(add to playlist), ♥, radio, download and play all work. The last view is
remembered (``server_mode`` in the local config). Data is fetched once per
provider and view in a worker thread; opening the entry from the menu refetches.
"""
from __future__ import annotations

import threading
import time
from typing import Dict, List

from ..ui.keymap import esc as rich_escape  # Textual-safe: escapes every "[" (A5/C5)

from .. import config
from ..config import logger
from ..i18n import t as _t

SERVER_ENTRY = "Server Library"

# (mode, label, provider grouping or None for the song list, table layout)
SERVER_MODES = [
    ("artists", "Artists", "artists", "server_artists"),
    ("albums_name", "Albums A-Z", "albums_name", "server_albums"),
    ("albums_artist", "Albums by artist", "albums_artist", "server_albums"),
    ("albums_new", "Newest albums", "albums_new", "server_albums"),
    ("genres", "Genres", "genres", "server_genres"),
    ("songs", "Songs", None, None),
]
_MODE_NAMES = [m[0] for m in SERVER_MODES]
DEFAULT_MODE = "artists"


def _kind(mode: str) -> str:
    return "server" if mode == "songs" else f"server_{mode}"


def entry_label(prov) -> str:
    """The entry's name on screen: with local files there is no server."""
    return _t("All my music") if getattr(prov, "name", "") == "local" else _t(SERVER_ENTRY)


class ServerLibraryMixin:
    # ------------------------------------------------------------------ #
    # Helpers
    # ------------------------------------------------------------------ #
    def _server_call(self, fn, *args) -> None:
        try:
            self.call_from_thread(fn, *args)
        except Exception:
            if not getattr(self, "_closing", False):
                logger.debug("server library: UI update dropped")

    def _server_label(self) -> str:
        return entry_label(getattr(self, "spotify", None))

    def _server_mode(self) -> str:
        mode = config.LOCAL_CFG.get("server_mode") if isinstance(config.LOCAL_CFG, dict) else None
        return mode if mode in _MODE_NAMES else DEFAULT_MODE

    def _server_set_mode(self, mode: str) -> None:
        try:
            if not isinstance(config.LOCAL_CFG, dict):
                config.LOCAL_CFG = {}
            config.LOCAL_CFG["server_mode"] = mode
            config.save_local_config(config.LOCAL_CFG)
        except Exception:
            logger.exception("saving the server library view failed")

    def _server_title(self, mode: str, extra: str = "") -> str:
        label = _t(next(m[1] for m in SERVER_MODES if m[0] == mode))
        return _t("[b]{}[/b] · {}{}  [dim](b: change view)[/dim]", self._server_label(), label, extra)

    def _server_open_token(self, kind: str, ident: str, push_stack: bool) -> int:
        if push_stack:
            return self._new_view_token(kind, ident)
        token = self._restamp_view()   # same view again (back / refresh): see _restamp_view
        self._right_view = (kind, ident, token, None)
        return token

    def _server_stopper(self, prov):
        return lambda: prov is not self.spotify or getattr(self, "_closing", False)

    # ------------------------------------------------------------------ #
    # `b`
    # ------------------------------------------------------------------ #
    def action_server_browse(self) -> None:
        """`b`: next Server Library view; from any other view, back to the list."""
        req = getattr(self, "_require_cap", None)
        if callable(req) and not req("can_browse_server"):
            return
        rv = getattr(self, "_right_view", None)
        kind = rv[0] if rv else ""
        mode = self._server_mode()
        if kind in {_kind(m) for m in _MODE_NAMES}:
            mode = _MODE_NAMES[(_MODE_NAMES.index(mode) + 1) % len(_MODE_NAMES)]
        self._open_server_library(mode=mode)

    # ------------------------------------------------------------------ #
    # The list views
    # ------------------------------------------------------------------ #
    def _open_server_library(self, push_stack: bool = True, mode: str = None) -> None:
        if mode is not None:
            self._leave_lyrics_mode()   # `b` is not routed through _open_library_item
        mode = mode if mode in _MODE_NAMES else self._server_mode()
        self._server_set_mode(mode)
        if mode == "songs":
            self._open_server_songs(push_stack)
        else:
            self._open_server_groups(mode, push_stack)

    def _open_server_groups(self, mode: str, push_stack: bool) -> None:
        kind = _kind(mode)
        token = self._server_open_token(kind, "", push_stack)
        prov = self.spotify
        grouping, layout = next((m[2], m[3]) for m in SERVER_MODES if m[0] == mode)
        cache = getattr(self, "_server_group_cache", None)
        if cache is None:
            cache = self._server_group_cache = {}
        hit = cache.get(mode)
        if hit is not None and hit[0] is prov and not push_stack:
            self._server_show_groups(mode, hit[1], layout, token)
            return
        self._clear_right().update(_t("{}\n"
                                      "\n"
                                      "[dim]Loading from the server…[/dim]", self._server_title(mode)))

        def work():
            try:
                items = prov.server_browse(grouping, should_stop=self._server_stopper(prov))
            except Exception as e:
                logger.exception("server library %s failed", mode)
                self._server_call(self._server_failed, str(e), kind, "", token)
                return
            self._server_call(self._server_groups_loaded, prov, mode, items, layout, token)
        threading.Thread(target=work, name="spt-server-library", daemon=True).start()

    def _server_groups_loaded(self, prov, mode, items, layout, token) -> None:
        if prov is not self.spotify:
            return
        cache = getattr(self, "_server_group_cache", None)
        if cache is None:
            cache = self._server_group_cache = {}
        cache[mode] = (prov, items)
        self._server_show_groups(mode, items, layout, token)

    def _server_show_groups(self, mode: str, items: List[dict], layout: str, token: int) -> None:
        kind = _kind(mode)
        if not self._is_current_view(kind, "", token):
            return
        rows = self._server_group_rows(mode, items)
        if not rows:
            self._clear_right().update(_t("{}\n"
                                          "\n"
                                          "The server has nothing here (or the library scan has not finished).", self._server_title(mode)))
            return
        self._render_search_table(self._server_title(mode, f" · {len(rows)}"), rows,
                                  check_saved=False, layout=layout)

    @staticmethod
    def _server_group_rows(mode: str, items: List[dict]) -> List[Dict]:
        rows = []
        for it in items:
            if mode == "artists":
                n = it.get("_albums")
                rows.append({"type": "artist", "id": it.get("id"), "uri": it.get("uri"),
                             "title": it.get("name", ""), "artist": "",
                             "album": (_t("{} albums", n) if n != 1 else _t("1 album")) if n is not None else "",
                             "raw": it})
            elif mode == "genres":
                rows.append({"type": "genre", "type_label": "GEN", "id": it["name"], "uri": "",
                             "title": it["name"], "artist": "",
                             "album": _t("{} songs · {} albums", it.get('songs', 0), it.get('albums', 0)),
                             "raw": it})
            else:
                artists = ", ".join(a.get("name", "") for a in it.get("artists") or [] if isinstance(a, dict))
                year = it.get("release_date") or ""
                n = it.get("_songs")
                extra = " · ".join(x for x in (year, _t("{} songs", n) if n else "") if x)
                rows.append({"type": "album", "id": it.get("id"), "uri": it.get("uri"),
                             "title": it.get("name", ""), "artist": artists, "album": extra, "raw": it})
        return rows

    def _server_failed(self, msg: str, kind: str, ident: str, token: int) -> None:
        if self._is_current_view(kind, ident, token):
            self._clear_right().update(_t("[b]{}[/b]\n"
                                          "\n"
                                          "[b]Could not load the server's library.[/b]\n"
                                          "{}", self._server_label(), rich_escape(msg)))

    # ------------------------------------------------------------------ #
    # Song tables: all songs, or one genre
    # ------------------------------------------------------------------ #
    def _open_server_songs(self, push_stack: bool = True) -> None:
        token = self._server_open_token("server", "", push_stack)
        prov = self.spotify
        cache = getattr(self, "_server_cache", None)
        # A reopen from the menu refetches (new songs on the server); a
        # refresh of the same view (push_stack False) reuses what is loaded.
        if cache is not None and cache[0] is prov and not push_stack:
            self._show_server_rows(cache[1], "server", "", token, self._server_title("songs", f" · {len(cache[1])}"))
            return
        self._clear_right().update(_t("{}\n"
                                      "\n"
                                      "[dim]Loading songs from the server…[/dim]", self._server_title('songs')))

        def progress(n):
            if self._is_current_view("server", "", token):
                self._server_call(self._server_progress, n, token)

        def work():
            try:
                songs = prov.server_songs(on_progress=progress, should_stop=self._server_stopper(prov))
            except Exception as e:
                logger.exception("server library failed")
                self._server_call(self._server_failed, str(e), "server", "", token)
                return
            self._server_call(self._server_loaded, prov, songs, token)
        threading.Thread(target=work, name="spt-server-library", daemon=True).start()

    def _server_progress(self, n: int, token: int) -> None:
        if self._is_current_view("server", "", token):
            self._clear_right().update(_t("{}\n"
                                          "\n"
                                          "[dim]Loading songs from the server… {}[/dim]", self._server_title('songs'), n))

    def _server_loaded(self, prov, songs: List[dict], token: int) -> None:
        if prov is not self.spotify:
            return
        self._server_cache = (prov, songs)
        self._show_server_rows(songs, "server", "", token, self._server_title("songs", f" · {len(songs)}"))

    def _open_server_genre(self, genre: str, push_stack: bool = True) -> None:
        """Enter on a genre: its songs, as a sortable track table."""
        if not genre:
            return
        token = self._server_open_token("server_genre", genre, push_stack)
        prov = self.spotify
        self._clear_right().update(_t("[b]{}[/b] · {}\n"
                                      "\n"
                                      "[dim]Loading songs…[/dim]", self._server_label(), rich_escape(genre)))

        def work():
            try:
                songs = prov.server_genre_songs(genre, should_stop=self._server_stopper(prov))
            except Exception as e:
                logger.exception("server genre failed")
                self._server_call(self._server_failed, str(e), "server_genre", genre, token)
                return
            title = (_t("[b]{}[/b] · Genre: {} · {} songs  [dim](b: back to the list)[/dim]", self._server_label(), rich_escape(genre), len(songs)))
            self._server_call(self._show_server_rows, songs, "server_genre", genre, token, title)
        threading.Thread(target=work, name="spt-server-genre", daemon=True).start()

    def _show_server_rows(self, songs: List[dict], kind: str, ident: str, token: int, base: str) -> None:
        rows = self._server_rows(songs)
        if not self._is_current_view(kind, ident, token):
            return
        if not rows:
            self._clear_right().update(_t("{}\n"
                                          "\n"
                                          "No songs here (or the library scan has not finished).", base))
            return
        srows, _ = self._pl_sorted(rows, None, "server")
        table = self._render_tracks_table(self._pl_title(base, "server"), srows, None,
                                          context_uris=[r["uri"] for r in srows], profile="playlist")
        table._pl_base_title = base
        table._sort_profile = "server"
        table._queue_name = self._server_label()
        self._fill_track_likes(table, table._model_rows,
                               lambda: self._is_current_view(kind, ident, token))

    def _server_rows(self, songs: List[dict]) -> List[Dict]:
        """Rows with the hidden sort keys (``_pos`` = server order, ``_dur_ms``,
        ``_added_at`` = server creation date, ``_year``, ``_genre``)."""
        fmt = getattr(self.spotify, "fmt_duration", None)
        rows = []
        for t in songs:
            if not t.get("uri"):
                continue
            artists = [a.get("name", "") for a in (t.get("artists") or []) if isinstance(a, dict)]
            dur = int(t.get("duration_ms") or 0)
            alb = t.get("album")
            created = t.get("_created") or ""
            if isinstance(created, (int, float)):       # an older local index kept the mtime
                created = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(created)) if created else ""
            created = str(created)
            year = t.get("_year")
            rows.append({"_pos": len(rows), "id": t.get("id"), "uri": t.get("uri"), "type": "track",
                         "title": t.get("name", ""), "artist": ", ".join(artists),
                         "_artist0": artists[0] if artists else "",
                         "album": alb.get("name", "") if isinstance(alb, dict) else "",
                         "dur": (fmt(dur) if callable(fmt) else "") if dur else "",
                         "_dur_ms": dur, "_added_at": created, "added": created[:10],
                         "_year": year if isinstance(year, int) else None,
                         "_genre": t.get("_genre") or "", "raw": t})
        return rows
