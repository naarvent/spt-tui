"""Provider mixin: likes, saved albums/artists and playlists in the local library.

For providers without an account or without remote playlist editing (YouTube
Music today; any future one the same way). Spotify never uses this.

The provider class supplies:

* ``self.library``: a :class:`spt_tui.library.local_library.LocalLibrary`;
* ``_resolve_meta(kind, item_id)``: metadata for an id about to be saved
  (from its cache or the network) — may return None when offline, in which
  case a minimal stub is saved and filled in later;
* optionally ``_remote_playlists()`` / ``_follow_remote(pid)`` /
  ``_unfollow_remote(pid)`` / ``_remote_playlist_ids()`` for followed
  ("imported") public playlists, which are listed together with the local ones.
"""

from __future__ import annotations

from typing import List, Optional

from ..config import logger
from ..library.local_library import LocalLibrary
from .base import ProviderError, make_page
from ..i18n import t as _t

_KIND = {"album": "albums", "artist": "artists", "track": "tracks"}


class LocalLibraryMixin:
    library: LocalLibrary

    # -- hooks ----------------------------------------------------------- #
    def _resolve_meta(self, kind: str, item_id: str) -> Optional[dict]:
        return None

    def _remote_playlists(self) -> List[dict]:
        return []

    def _remote_playlist_ids(self) -> List[str]:
        return [p.get("id") for p in self._remote_playlists()]

    def _follow_remote(self, pid: str) -> bool:
        return False

    def _unfollow_remote(self, pid: str) -> bool:
        return False

    # -- helpers --------------------------------------------------------- #
    def _uri_for(self, kind: str, item_id: str) -> str:
        return f"{self.name}:{kind}:{item_id}"

    def _metas(self, kind: str, ids: List[str]) -> List[dict]:
        out = []
        for i in ids or []:
            i = self._normalize_track_id(i)
            if not i:
                continue
            meta = None
            try:
                meta = self._resolve_meta(kind, i)
            except Exception:
                logger.exception("%s: resolving %s %s failed", self.name, kind, i)
            # Offline / not found: keep a stub so the like is not lost.
            out.append(meta or {"id": i, "uri": self._uri_for(kind, i), "name": i})
        return out

    def _flag(self, item: dict) -> dict:
        """Copy of a stored item, marked if it is known to be unavailable."""
        it = dict(item)
        reason = self.library.unavailable_recent(it.get("uri") or "")   # a stale mark is not shown
        # C4: the marks are for the lists only; the real name is kept in
        # ``_plain_name`` so playback (Now Playing, history, scrobbles, tags of a
        # download) uses it (see MpvBackedProvider._remember).
        if reason:
            it["_unavailable"] = reason
            it["_plain_name"] = it.get("name")
            it["name"] = f"{it.get('name') or it.get('id')} (unavailable)"
        elif it.get("import_status") == "doubtful":
            it["_plain_name"] = it.get("name")
            it["name"] = f"{it.get('name') or it.get('id')} (? check match)"
        return it

    # -- liked songs ----------------------------------------------------- #
    def check_saved_tracks(self, ids: List[str], on_batch=None) -> List[bool]:
        out = self.library.contains("tracks", [self._normalize_track_id(i) for i in ids or []])
        if on_batch is not None and out:
            try:
                on_batch(0, list(out))
            except Exception:
                logger.exception("check_saved_tracks: on_batch callback failed")
        return out

    def save_tracks(self, ids: List[str]) -> bool:
        metas = self._metas("track", ids)
        if not metas:
            return False
        self.library.add("tracks", metas)
        return True

    def remove_tracks(self, ids: List[str]) -> bool:
        ids = [self._normalize_track_id(i) for i in ids or [] if i]
        if not ids:
            return False
        self.library.remove("tracks", ids)
        return True

    def _flagged_page(self, kind: str, key: str, limit, offset) -> dict:
        """A page of ``kind`` with only ITS items flagged. Flagging the whole
        collection for every page made a long list O(n²) to open (Liked
        Songs: 60 pages x every song)."""
        items = self.library.items(kind)
        offset = max(0, int(offset or 0))
        chunk = items[offset:] if limit is None else items[offset:offset + max(0, int(limit))]
        entries = [{"added_at": t.get("added_at") or "", key: self._flag(t)} for t in chunk]
        page = make_page(entries, offset=0, limit=limit, total=len(items))
        nxt = chunk and offset + len(chunk) < len(items)
        page["offset"] = offset
        page["next"] = f"offset={offset + len(chunk)}" if nxt else None
        return page

    def saved_tracks(self, limit=50, offset=0) -> dict:
        return self._flagged_page("tracks", "track", limit, offset)

    # -- saved albums / followed artists / followed playlists ------------ #
    def saved_contains(self, kind: str, ids: List[str]) -> List[bool]:
        if kind == "playlist":
            # Playlist ids keep their "local:" prefix (P-1): _normalize_track_id
            # would cut it and a local playlist never matched.
            have = set(self._remote_playlist_ids()) | {p["id"] for p in self.library.playlists()}
            return [self._pid(i) in have for i in ids or []]
        ids = [self._normalize_track_id(i) for i in ids or []]
        if kind in _KIND:
            return self.library.contains(_KIND[kind], ids)
        return [False] * len(ids)

    def save_items(self, kind: str, ids: List[str]) -> bool:
        if kind == "playlist":
            return all(self._follow_remote(i) for i in ids or []) and bool(ids)
        if kind not in _KIND:
            return False
        metas = self._metas(kind, ids)
        if not metas:
            return False
        self.library.add(_KIND[kind], metas)
        return True

    def remove_items(self, kind: str, ids: List[str]) -> bool:
        if kind == "playlist":
            # Unfollow only. A local playlist is never deleted from here: this is
            # what the favourite key reaches, and it would take every song with it
            # without asking (P-1). Deleting goes through delete_playlist.
            ok = False
            for i in ids or []:
                pid = self._pid(i)
                if self.library.is_local_playlist(pid):
                    logger.info("remove_items: local playlist %s is not deleted by unfollow", pid)
                    continue
                ok = self._unfollow_remote(pid) or ok
            return ok
        if kind not in _KIND:
            return False
        self.library.remove(_KIND[kind], [self._normalize_track_id(i) for i in ids or []])
        return True

    def saved_albums(self, limit=50, offset=0) -> dict:
        return self._flagged_page("albums", "album", limit, offset)

    def followed_artists(self, limit: int = 50) -> dict:
        return make_page([self._flag(a) for a in self.library.items("artists")],
                         offset=0, limit=limit)

    # -- playlists: followed public ones + local ones -------------------- #
    def _local_playlist_dict(self, p: dict) -> dict:
        n = len(p.get("tracks") or [])
        return {"id": p["id"], "uri": f"{self.name}:playlist:{p['id']}", "type": "playlist",
                "name": p.get("name") or "(no name)", "description": p.get("description") or "",
                "owner": {"id": "local", "display_name": _t("local library")},
                "tracks": {"total": n}, "items": {"total": n}, "images": [], "_local": True}

    def user_playlists(self, limit=50, offset=0) -> dict:
        items = [self._flag(p) for p in self._remote_playlists()]
        items += [self._local_playlist_dict(p) for p in self.library.playlists()]
        return make_page(items, offset=offset, limit=limit)

    def _pid(self, playlist_id: str) -> str:
        s = str(playlist_id or "")
        prefix = f"{self.name}:playlist:"
        return s[len(prefix):] if s.startswith(prefix) else s

    def local_playlist_entries(self, pid: str) -> Optional[List[dict]]:
        pl = self.library.playlist(self._pid(pid))
        if pl is None:
            return None
        return [self._playlist_entry(t) for t in pl.get("tracks") or []]

    def local_playlist_page(self, pid: str, limit, offset) -> Optional[dict]:
        """A page of a local playlist with only ITS songs flagged (see _flagged_page)."""
        pl = self.library.playlist(self._pid(pid))
        if pl is None:
            return None
        page = make_page(pl.get("tracks") or [], offset=offset, limit=limit)
        page["items"] = [self._playlist_entry(t) for t in page["items"]]
        return page

    def _playlist_entry(self, t: dict) -> dict:
        return {"added_at": t.get("added_at") or "", "item": self._flag(t), "track": self._flag(t)}

    def create_playlist(self, name: str, public: bool = True, collaborative: bool = False,
                        description: str = ""):
        self._last_create_error = None
        try:
            return self._local_playlist_dict(self.library.create_playlist(name, description))
        except Exception as exc:
            self._last_create_error = str(exc)
            logger.exception("%s: creating a local playlist failed", self.name)
            return None

    def can_rename_playlist(self, playlist_id: str) -> bool:
        return self.library.is_local_playlist(self._pid(playlist_id))

    def rename_playlist(self, playlist_id: str, name: str) -> bool:
        pid = self._pid(playlist_id)
        if not self.library.is_local_playlist(pid):
            raise ProviderError(_t("Only local playlists can be renamed."))
        return self.library.rename_playlist(pid, (name or "").strip())

    def playlist_edit_spec(self, playlist: dict) -> dict:
        """Local playlists: name and description (the library keeps nothing
        else). A followed remote one is someone else's."""
        pl = playlist if isinstance(playlist, dict) else {}
        pid = self._pid(str(pl.get("id") or ""))
        own = self.library.playlist(pid) if self.library.is_local_playlist(pid) else None
        if own is None:
            return {"editable": False, "fields": [], "values": {},
                    "reason": _t("This playlist is not yours (it is followed from {}): only your "
                                 "local playlists can be edited.", getattr(self, "display_name", self.name))}
        return {"editable": True, "reason": "", "fields": ["name", "description"],
                "values": {"name": own.get("name") or "", "description": own.get("description") or ""}}

    def update_playlist_details(self, playlist_id: str, changes: dict) -> bool:
        pid = self._pid(playlist_id)
        if not self.library.is_local_playlist(pid):
            raise ProviderError(_t("Only local playlists can be edited."))
        ch = changes or {}
        if not self.library.update_playlist(pid, name=ch.get("name"), description=ch.get("description")):
            raise ProviderError(_t("The playlist was not found in the local library."))
        return True

    def playlist_writable(self, playlist: dict):
        """Only the local playlists take songs; a followed public one is someone else's."""
        pl = playlist if isinstance(playlist, dict) else {}
        if pl.get("_local"):
            return True
        pid = pl.get("id")
        if not pid:
            return None
        try:
            return bool(self.library.is_local_playlist(self._pid(pid)))
        except Exception:
            return None

    def add_items_to_playlist(self, playlist_id: str, uris: List[str]) -> bool:
        pid = self._pid(playlist_id)
        if not self.library.is_local_playlist(pid):
            # Followed public playlists belong to someone else.
            return False
        tracks = []
        for u in uris or []:
            t = self._lookup(u) if hasattr(self, "_lookup") else None
            tid = self._normalize_track_id(u)
            tracks.append(t or {"id": tid, "uri": self._uri_for("track", tid), "name": tid})
        return self.library.add_tracks(pid, tracks) > 0

    def can_move_playlist_items(self, playlist_id: str) -> bool:
        try:
            return bool(self.library.is_local_playlist(self._pid(playlist_id)))
        except Exception:
            return False

    def move_playlist_item(self, playlist_id: str, pos: int, new_pos: int, track_id=None) -> bool:
        pid = self._pid(playlist_id)
        if not self.library.is_local_playlist(pid):
            return False
        return self.library.move_track(pid, int(pos), int(new_pos), track_id=track_id)

    def remove_playlist_positions(self, playlist_id: str, positions: List[int]) -> bool:
        pid = self._pid(playlist_id)
        if not self.library.is_local_playlist(pid):
            return False
        return self.library.remove_positions(pid, positions) > 0

    def remove_playlist_uris(self, playlist_id: str, uris: List[str]) -> bool:
        pid = self._pid(playlist_id)
        pl = self.library.playlist(pid) if self.library.is_local_playlist(pid) else None
        if pl is None:
            return False
        want = {self._normalize_track_id(u) for u in uris or []}
        pos = [i for i, t in enumerate(pl.get("tracks") or []) if t.get("id") in want]
        return bool(pos) and self.library.remove_positions(pid, pos) > 0

    def delete_playlist(self, playlist_id: str) -> bool:
        pid = self._pid(playlist_id)
        if self.library.is_local_playlist(pid):
            return self.library.delete_playlist(pid)
        return self._unfollow_remote(pid)
