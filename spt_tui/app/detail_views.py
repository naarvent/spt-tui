"""Detail tables opened from a row: an album's songs, an artist's page (top songs, albums, singles, playlists) and a podcast's episodes."""

from __future__ import annotations

import threading
from typing import Dict, List, Optional
from textual.widgets import DataTable
from textual.css.query import NoMatches
from ..ui.keymap import esc as rich_escape  # Textual-safe: escapes every "[" (A5/C5)
from ..config import logger
from ..i18n import t as _t


def _all_page_items(fetch, cap: int = 5000) -> list:
    """Items of every page of a Spotify-shaped paged answer: ``fetch(offset)``
    until there is no ``next``. ``cap`` guards against a server that ignores
    the offset."""
    items, offset = [], 0
    while True:
        page = fetch(offset) or {}
        got = page.get("items") or []
        items.extend(got)
        if not got or not page.get("next") or len(items) >= cap:
            return items
        offset += len(got)


class DetailViewsMixin:
    """Album / artist / podcast tables (part of TablesMixin)."""

    def _open_album_table(self, album_item: dict, push_stack: bool = True):
        try:
            album_id = album_item.get("id")
            album_name = album_item.get("name")
            if push_stack:
                token = self._new_view_token("album", album_id)

                rv = getattr(self, "_right_view", None)
                if rv and len(rv) >= 3:
                    self._right_view = (rv[0], rv[1], rv[2], album_item)
            else:

                token = self._restamp_view()   # same view again (back / refresh): see _restamp_view
                self._right_view = ("album", album_id, token, album_item)
            right = self._clear_right()
            right.update(_t("[b]Loading album:[/b] {} …", rich_escape(album_name)))
            def worker():
                try:
                    body()
                except Exception:
                    # B3: never a forever "Loading album…" with nothing in the log.
                    logger.exception("album load failed")
                    self._view_load_failed("album", album_id, token)

            def body():
                rows = []
                sp = self.spotify.ensure()
                # Every page (B14): albums of more than 50 tracks were cut short.
                for tr in _all_page_items(lambda off: sp.album_tracks(album_id, limit=50, offset=off)):
                    if not tr:
                        continue
                    rows.append({
                        "id": tr.get("id"),
                        "uri": tr.get("uri"),
                        "title": tr.get("name"),
                        "artist": ", ".join(a.get("name", "") for a in tr.get("artists", [])),
                        "album": album_name,
                        "dur": self.spotify.fmt_duration(tr.get("duration_ms") or 0),
                        "raw": tr,
                    })
                # Stage 1: show the album immediately (hearts blank), guarded by the
                # view token so a slow album cannot paint over a newer view.
                def paint():
                    if not self._is_current_view("album", album_id, token):
                        return
                    title = _t("[b]Album:[/b] {}", rich_escape(album_name))
                    self._render_tracks_table(title, rows, None, context_uris=[r["uri"] for r in rows], profile="album")
                self.call_from_thread(paint)

                # Stage 2: resolve liked state off the UI thread. album_tracks never
                # carries saved-state, so check_saved_tracks (id-aligned, never
                # raises) is the only source. Map liked by id — not row index — so
                # tracks without an id (local/unavailable) stay blank and a partial
                # failure only blanks its own id, never the whole album.
                ids = [r["id"] for r in rows if r.get("id")]
                try:
                    liked_list = self.spotify.check_saved_tracks(ids) if ids else []
                except Exception:
                    # The album is already on screen: a failed heart lookup keeps it.
                    logger.exception("album liked lookup failed")
                    return
                id_to_liked = dict(zip(ids, liked_list or []))

                def apply_likes():
                    if not self._is_current_view("album", album_id, token):
                        return
                    try:
                        table = self.query_one("#tracks_table", DataTable)
                    except NoMatches:
                        return
                    # Only touch the table that still belongs to THIS album render.
                    if getattr(table, "_model_rows", None) is not rows:
                        return
                    table._liked_map = {i: bool(id_to_liked.get(r.get("id"), False))
                                        for i, r in enumerate(rows)}
                    self._repaint_rows_from_model(table)
                try:
                    self.call_from_thread(apply_likes)
                except Exception:
                    if getattr(self, "_closing", False):
                        logger.debug("album liked repaint dropped during teardown")
                    else:
                        logger.exception("album liked repaint: call_from_thread failed")
            threading.Thread(target=worker, daemon=True).start()
        except Exception:
            logger.exception("_open_album_table failed")

    def _open_artist_table(self, artist_item: dict, push_stack: bool = True):
        try:
            artist_id = artist_item.get("id")
            artist_name = artist_item.get("name")
            if push_stack:
                token = self._new_view_token("artist", artist_id)
                rv = getattr(self, "_right_view", None)
                if rv and len(rv) >= 3:
                    self._right_view = (rv[0], rv[1], rv[2], artist_item)
            else:
                token = self._restamp_view()   # same view again (back / refresh): see _restamp_view
                self._right_view = ("artist", artist_id, token, artist_item)
            right = self._clear_right()
            right.update(_t("[b]Loading artist:[/b] {} …", rich_escape(artist_name)))
            def worker():
                try:
                    body()
                except Exception:
                    logger.exception("artist page failed")      # B3
                    self._view_load_failed("artist", artist_id, token)

            def body():
                ov = self._artist_overview(artist_id, artist_name)
                rows = self._artist_page_rows(ov)
                rows.extend(self._artist_owned_playlists(artist_id, artist_name))
                n_top = sum(1 for r in rows if r.get("_section") == "top")

                def paint():
                    if not self._is_current_view("artist", artist_id, token): return
                    title = _t("[b]Artist:[/b] {}", rich_escape(artist_name)) + self._artist_counts(ov)
                    table = self._render_search_table(title, rows, layout="artist_page")
                    # Top tracks come first, so their model indices ARE their
                    # positions in this list: Enter on one plays the top tracks
                    # from there (see _play_row's range guard for other rows).
                    table._context_uris = [r["uri"] for r in rows[:n_top]] if n_top else None
                    table._artist_overview_notes = list(ov.get("notes") or [])
                    table._queue_name = _t("{} · top tracks", artist_name)
                    # One notice: a second one replaced the first at once (D-20).
                    msgs = []
                    if not rows:
                        msgs.append(_t("[b]Nothing to show for[/b] {}.", rich_escape(artist_name)))
                    msgs.extend(rich_escape(n) for n in (ov.get("notes") or []))
                    if msgs:
                        self._notify("  ·  ".join(msgs), warn=True,
                                     seconds=7.0 if ov.get("notes") else None)

                self.call_from_thread(paint)
            threading.Thread(target=worker, daemon=True).start()
        except Exception:
            logger.exception("_open_artist_table failed")

    # --- Artist page ------------------------------------------------------- #
    # Section label shown in the Type column of the artist page.
    _ARTIST_SECTION_LABELS = {"top": "TOP", "album": "ALB", "single": "SNG",
                              "playlist": "PLY", "related": "REL"}

    def _artist_overview(self, artist_id, artist_name) -> dict:
        """The provider's artist_overview, or the generic per-section build
        for objects without one (test fakes, adapters)."""
        from ..providers.base import build_artist_overview
        fn = getattr(self.spotify, "artist_overview", None)
        try:
            ov = fn(artist_id, artist_name=artist_name) if callable(fn) else \
                build_artist_overview(self.spotify, artist_id, artist_name)
        except Exception as exc:
            logger.exception("artist overview failed")
            ov = {"notes": [_t("The artist page could not be loaded ({}).", type(exc).__name__)]}
        for k in ("top_tracks", "albums", "singles", "related", "notes"):
            ov.setdefault(k, [])
        return ov

    @staticmethod
    def _artist_counts(ov) -> str:
        parts = []
        for key, label in (("top_tracks", "top tracks"), ("albums", "albums"),
                           ("singles", "singles"), ("related", "related")):
            n = len(ov.get(key) or [])
            if n:
                parts.append(f"{n} {_t(label)}")
        return ("  —  " + " · ".join(parts)) if parts else ""

    def _artist_page_rows(self, ov) -> List[Dict]:
        """Rows for the artist page, in section order: top tracks, albums,
        singles, related artists. Each row keeps its real type (Enter plays a
        track, opens an album or another artist) and a section label."""
        rows: List[Dict] = []
        fmt = getattr(self.spotify, "fmt_duration", None)
        seen = set()
        for t in ov.get("top_tracks") or []:
            if not isinstance(t, dict) or not t.get("uri") or t.get("uri") in seen:
                continue
            seen.add(t.get("uri"))
            rows.append({
                "type": "track", "_section": "top", "type_label": self._ARTIST_SECTION_LABELS["top"],
                "id": t.get("id"), "uri": t.get("uri"), "title": t.get("name", _t("(no title)")),
                "artist": ", ".join(a.get("name", "") for a in (t.get("artists") or []) if isinstance(a, dict)),
                "album": (t.get("album") or {}).get("name", "") if isinstance(t.get("album"), dict) else "",
                "dur": fmt(t.get("duration_ms") or 0) if callable(fmt) else "",
                "raw": t,
            })
        for key, rtype in (("albums", "album"), ("singles", "single")):
            for a in ov.get(key) or []:
                if not isinstance(a, dict) or not a.get("id") or ("a", a.get("id")) in seen:
                    continue
                seen.add(("a", a.get("id")))
                year = str(a.get("release_date") or "")[:4]
                rows.append({
                    "type": rtype, "_section": rtype, "type_label": self._ARTIST_SECTION_LABELS[rtype],
                    "id": a.get("id"), "uri": a.get("uri"), "title": a.get("name", _t("(no title)")),
                    "artist": ", ".join(x.get("name", "") for x in (a.get("artists") or []) if isinstance(x, dict)),
                    "album": year, "dur": "", "raw": a,
                })
        for a in ov.get("related") or []:
            if not isinstance(a, dict) or not a.get("id") or ("r", a.get("id")) in seen:
                continue
            seen.add(("r", a.get("id")))
            rows.append({
                "type": "artist", "_section": "related", "type_label": self._ARTIST_SECTION_LABELS["related"],
                "id": a.get("id"), "uri": a.get("uri"), "title": a.get("name", _t("(no name)")),
                "artist": "", "album": a.get("_info", "") or ", ".join((a.get("genres") or [])[:2]),
                "dur": "", "raw": a,
            })
        return rows

    def _artist_owned_playlists(self, artist_id, artist_name) -> List[Dict]:
        """Playlists published by the artist's own account (Spotify-style
        search filtered by owner). Best effort: any failure is just no rows.
        limit=10: the February 2026 Web API change caps search at 10 for
        development-mode apps (a bigger limit is a 400)."""
        try:
            pls_res = self.spotify.ensure().search(artist_name, type="playlist", limit=10) or {}
            pls = (pls_res.get("playlists") or {}).get("items", []) or []
        except Exception:
            return []

        def _norm(s: Optional[str]) -> str:
            return (s or "").strip().lower()

        name_n, id_n = _norm(artist_name), _norm(artist_id)
        out = []
        for p in pls:
            if not p:
                continue
            owner = p.get("owner") or {}
            oid = _norm(owner.get("id"))
            oname = _norm(owner.get("display_name") or owner.get("id"))
            if (oid and id_n and oid == id_n) or (oname and name_n and oname == name_n) \
                    or (oid and name_n and name_n.replace(" ", "") == oid):
                # Equal, not "contained": the artist Yes matched user "yesterday_dj" (L3-5).
                out.append({
                    "type": "playlist", "_section": "playlist",
                    "type_label": self._ARTIST_SECTION_LABELS["playlist"],
                    "id": p.get("id"), "uri": p.get("uri"), "title": p.get("name", _t("(no name)")),
                    "artist": owner.get("display_name", ""), "album": "", "dur": "", "raw": p,
                })
        return out

    def _open_podcast_table(self, show_item: dict, push_stack: bool = True):
        try:
            show_id = show_item.get("id")
            show_name = show_item.get("name")
            if push_stack:
                token = self._new_view_token("podcast", show_id)
                rv = getattr(self, "_right_view", None)
                if rv and len(rv) >= 3:
                    self._right_view = (rv[0], rv[1], rv[2], show_item)
            else:
                token = self._restamp_view()   # same view again (back / refresh): see _restamp_view
                self._right_view = ("podcast", show_id, token, show_item)
            right = self._clear_right()
            right.update(_t("[b]Loading podcast:[/b] {} …", rich_escape(show_name)))

            def worker():
                rows = []
                try:
                    try:
                        sp = self.spotify.ensure()
                        # Every page (B14): only the newest 50 episodes were listed.
                        eps = _all_page_items(lambda off: sp.show_episodes(show_id, limit=50, offset=off))
                    except Exception:
                        # B3: a network error is not an empty podcast.
                        logger.exception("podcast episodes failed")
                        self._view_load_failed("podcast", show_id, token)
                        return

                    for ep in eps:
                        if not ep: continue
                        rows.append({
                            "id": ep.get("id"),
                            "uri": ep.get("uri"),
                            "title": ep.get("name", _t("(Podcast episode)")),
                            "artist": (show_name or ""),
                            "album": (show_name or ""),
                            "dur": self.spotify.fmt_duration(ep.get("duration_ms") or 0),
                            "raw": ep,
                            "type": "episode",
                        })
                except Exception:
                    logger.exception("_open_podcast_table worker failed")

                def paint():
                    if not self._is_current_view("podcast", show_id, token): return
                    title = _t("[b]Podcast:[/b] {}", rich_escape(show_name))
                    table = self._render_tracks_table(title, rows, None, context_uris=[r["uri"] for r in rows], profile="album")
                    self._revalidate_liked_column(table, max_rows=200)

                self.call_from_thread(paint)

            threading.Thread(target=worker, daemon=True).start()
        except Exception:
            logger.exception("_open_podcast_table failed")
