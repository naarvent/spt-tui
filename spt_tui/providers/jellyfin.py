"""Jellyfin provider.

Jellyfin has its own REST API, not Subsonic's. Its music model maps closely
onto it, so this class reuses :class:`SubsonicProvider` (paging, playlists,
likes, radio, offline copies, scrobble rules) and only replaces what touches the
server: :meth:`_call` translates each Subsonic endpoint into Jellyfin requests
and answers in Subsonic's shape.

The password is exchanged for an access token (``AuthenticateByName``), kept in
memory only and sent in the ``Authorization`` header. The audio URL handed to
mpv is the one place where it goes as ``ApiKey`` in the query (redacted in the
log like any other credential).

Configuration (``spt_config.json``; env vars override): ``jellyfin_url`` /
``SPT_JELLYFIN_URL``, ``jellyfin_user`` / ``SPT_JELLYFIN_USER``; the password
comes from ``SPT_JELLYFIN_PASSWORD`` or the system keyring.
"""

from __future__ import annotations

import hashlib
import os
import platform
import threading
from typing import List, Optional
from urllib.parse import quote, urlencode

from .. import __version__
from ..config import logger
from ..i18n import t as _t
from ..privacy.secret_store import SecretStore, default_store
from .base import ProviderError, ProviderUnsupported
from .subsonic import (CLIENT_NAME, SubsonicError, SubsonicProvider, _cfg,
                       _close_quietly, offline_store_for)

PASSWORD_ENV = "SPT_JELLYFIN_PASSWORD"
TICKS_PER_SECOND = 10_000_000
SONG_FIELDS = "Genres,DateCreated"


def password_account(url: str, user: str) -> str:
    """Keyring account name for one server + user."""
    return f"jellyfin:{user}@{(url or '').rstrip('/')}"


class JellyfinError(SubsonicError):
    """A subclass, so the inherited ``except SubsonicError`` clauses apply."""


class JellyfinProvider(SubsonicProvider):
    name = "jellyfin"
    display_name = "Jellyfin"
    _token: Optional[str] = None
    _user_id: Optional[str] = None
    _announced: Optional[str] = None          # the song reported as "now playing"

    def __init__(self, *, url: Optional[str] = None, user: Optional[str] = None,
                 password: Optional[str] = None, secret_store: Optional[SecretStore] = None,
                 offline="auto", **kwargs):
        url = (url or _cfg("jellyfin_url", "SPT_JELLYFIN_URL") or "").rstrip("/")
        user = user or _cfg("jellyfin_user", "SPT_JELLYFIN_USER") or ""
        store = secret_store or default_store()
        if password is None and url and user:
            try:
                password = store.get(password_account(url, user), env=PASSWORD_ENV)
            except Exception:
                logger.exception("Jellyfin: password lookup failed")
                password = os.getenv(PASSWORD_ENV)
        if offline == "auto":
            offline = offline_store_for(url, user, self.name)
        # "" (not None) keeps the parent from looking up the Subsonic settings.
        super().__init__(url=url or "-", user=user or "-", password=password or "",
                         secret_store=store, offline=offline, **kwargs)
        self.url, self.user = url, user
        self._auth_lock = threading.Lock()

    def unavailable_reason(self) -> Optional[str]:
        if self._session is None:
            return _t("the 'requests' package is missing.")
        if not self.url or not self.user:
            return _t("no server configured (set the Jellyfin URL and user in Settings, "
                      "or SPT_JELLYFIN_URL / SPT_JELLYFIN_USER).")
        if not self._password:
            return _t("no password (save it in Settings to store it in the system keyring, or export {}).",
                      PASSWORD_ENV)
        return None

    # ------------------------------------------------------------------ #
    # HTTP
    # ------------------------------------------------------------------ #
    def _auth_header(self) -> str:
        device = platform.node() or "computer"
        device_id = hashlib.sha256(f"{CLIENT_NAME}:{device}:{self.user}".encode()).hexdigest()[:32]
        head = (f'MediaBrowser Client="{CLIENT_NAME}", Device="{quote(device)}", '
                f'DeviceId="{device_id}", Version="{__version__}"')
        return head + (f', Token="{self._token}"' if self._token else "")

    def _login(self, stale: Optional[str] = None) -> None:
        """Get a token (once; ``stale``: the one the server just refused)."""
        if self.unavailable_reason():
            raise JellyfinError(self.unavailable_reason())
        with self._auth_lock:
            if self._token and self._token != stale:
                return
            self._token = None
            try:
                r = self._session.post(f"{self.url}/Users/AuthenticateByName",
                                       json={"Username": self.user, "Pw": self._password},
                                       headers={"Authorization": self._auth_header()}, timeout=15)
                if r.status_code == 401:
                    raise JellyfinError(_t("Jellyfin refused the user or password."))
                r.raise_for_status()
                body = r.json()
                self._user_id = body["User"]["Id"]
                self._token = body["AccessToken"]
            except JellyfinError:
                raise
            except Exception as exc:
                raise JellyfinError(_t("Jellyfin request '{}' failed: {}", "login",
                                       type(exc).__name__)) from None

    def _send(self, method: str, path: str, *, params=None, body=None, timeout=20, stream=False):
        """One authenticated request; a refused token is renewed once."""
        self._login()
        for attempt in (1, 2):
            token = self._token
            try:
                r = self._session.request(method, f"{self.url}{path}", params=params, json=body,
                                          headers={"Authorization": self._auth_header()},
                                          timeout=timeout, stream=stream)
                if r.status_code == 401 and attempt == 1:
                    _close_quietly(r)
                    self._login(stale=token)
                    continue
                r.raise_for_status()
                return r
            except JellyfinError:
                raise
            except Exception as exc:
                code = getattr(getattr(exc, "response", None), "status_code", None)
                raise JellyfinError(_t("Jellyfin request '{}' failed: {}", path,
                                       code or type(exc).__name__)) from None

    def _json(self, method: str, path: str, **kw):
        r = self._send(method, path, **kw)
        if not r.content:
            return {}
        try:
            return r.json()
        except Exception:
            raise JellyfinError(_t("Jellyfin request '{}' failed: {}", path, "bad response")) from None

    def _items(self, path: str = "/Items", **params) -> List[dict]:
        self._login()
        query = {"userId": self._user_id, **{k: v for k, v in params.items() if v is not None}}
        data = self._json("GET", path, params=query)
        return (data.get("Items") or []) if isinstance(data, dict) else []

    def _item(self, item_id: str) -> dict:
        self._login()
        return self._json("GET", f"/Items/{quote(str(item_id), safe='')}", params={"userId": self._user_id})

    # ------------------------------------------------------------------ #
    # Jellyfin items -> Subsonic-shaped dicts
    # ------------------------------------------------------------------ #
    @staticmethod
    def _song_of(i: dict) -> dict:
        artists = i.get("ArtistItems") or i.get("AlbumArtists") or []
        first = artists[0] if artists else {}
        cover = None
        if i.get("AlbumPrimaryImageTag"):
            cover = i.get("AlbumId")
        elif (i.get("ImageTags") or {}).get("Primary"):
            cover = i.get("Id")
        ud = i.get("UserData") or {}
        return {"id": i.get("Id"), "title": i.get("Name"),
                "artist": ", ".join(a.get("Name") or "" for a in artists) or i.get("AlbumArtist"),
                "artistId": first.get("Id"), "album": i.get("Album"), "albumId": i.get("AlbumId"),
                "duration": int(i.get("RunTimeTicks") or 0) // TICKS_PER_SECOND,
                "track": i.get("IndexNumber"), "suffix": str(i.get("Container") or "").split(",")[0],
                "starred": (i.get("DateCreated") or "1970-01-01") if ud.get("IsFavorite") else None,
                "coverArt": cover, "year": i.get("ProductionYear"),
                "genre": (i.get("Genres") or [""])[0], "created": i.get("DateCreated")}

    @staticmethod
    def _album_of(i: dict) -> dict:
        artists = i.get("AlbumArtists") or i.get("ArtistItems") or []
        first = artists[0] if artists else {}
        return {"id": i.get("Id"), "name": i.get("Name"), "artist": i.get("AlbumArtist") or first.get("Name"),
                "artistId": first.get("Id"), "songCount": i.get("ChildCount"), "year": i.get("ProductionYear"),
                "starred": (i.get("DateCreated") or "1970-01-01") if (i.get("UserData") or {}).get("IsFavorite") else None}

    @staticmethod
    def _artist_of(i: dict) -> dict:
        return {"id": i.get("Id"), "name": i.get("Name"), "albumCount": i.get("AlbumCount")}

    def _playlist_of(self, i: dict) -> dict:
        return {"id": i.get("Id"), "name": i.get("Name"), "songCount": i.get("ChildCount"),
                "comment": i.get("Overview") or ""}

    def _songs(self, **params) -> List[dict]:
        params.setdefault("Fields", SONG_FIELDS)
        return [self._song_of(i) for i in self._items(IncludeItemTypes="Audio", Recursive="true", **params)]

    def _albums(self, **params) -> List[dict]:
        params.setdefault("Fields", "ChildCount,DateCreated")
        return [self._album_of(i) for i in self._items(IncludeItemTypes="MusicAlbum", Recursive="true", **params)]

    def _playlist_entries(self, playlist_id: str) -> List[dict]:
        return self._items(f"/Playlists/{playlist_id}/Items", Fields=SONG_FIELDS)

    # ------------------------------------------------------------------ #
    # The Subsonic endpoints the parent class calls
    # ------------------------------------------------------------------ #
    def _call(self, endpoint: str, params=None, *, post: bool = False) -> dict:
        pairs = list(params.items()) if isinstance(params, dict) else list(params or [])
        many: dict = {}
        for k, v in pairs:
            if v is not None:
                many.setdefault(k, []).append(v)
        handler = getattr(self, "_ep_" + endpoint, None)
        if handler is None:
            raise JellyfinError(_t("Jellyfin request '{}' failed: {}", endpoint, "not supported"))
        return handler({k: v[0] for k, v in many.items()}, many)

    def _ep_ping(self, one, many):
        self._json("GET", "/System/Info")
        return {}

    def _ep_search3(self, one, many):
        q = one.get("query") or None
        res = {}
        n = int(one.get("songCount") or 0)
        if n:
            res["song"] = self._songs(searchTerm=q, StartIndex=int(one.get("songOffset") or 0), Limit=n,
                                      SortBy=None if q else "AlbumArtist,Album,ParentIndexNumber,IndexNumber")
        n = int(one.get("albumCount") or 0)
        if n:
            res["album"] = self._albums(searchTerm=q, StartIndex=int(one.get("albumOffset") or 0), Limit=n)
        n = int(one.get("artistCount") or 0)
        if n:
            res["artist"] = [self._artist_of(a) for a in self._items(
                "/Artists", searchTerm=q, StartIndex=int(one.get("artistOffset") or 0), Limit=n)]
        return {"searchResult3": res}

    def _ep_getArtists(self, one, many):
        arts = self._items("/Artists/AlbumArtists", SortBy="SortName")
        return {"artists": {"index": [{"artist": [self._artist_of(a) for a in arts]}]}}

    def _ep_getGenres(self, one, many):
        gs = self._items("/MusicGenres", Fields="ItemCounts", IncludeItemTypes="Audio", Recursive="true")
        return {"genres": {"genre": [{"value": g.get("Name"), "songCount": g.get("SongCount"),
                                      "albumCount": g.get("AlbumCount")} for g in gs]}}

    _ALBUM_SORT = {"alphabeticalByName": ("SortName", "Ascending"),
                   "alphabeticalByArtist": ("AlbumArtist,SortName", "Ascending"),
                   "newest": ("DateCreated", "Descending")}

    def _ep_getAlbumList2(self, one, many):
        by, order = self._ALBUM_SORT[one["type"]]
        return {"albumList2": {"album": self._albums(SortBy=by, SortOrder=order, Limit=int(one["size"]),
                                                     StartIndex=int(one.get("offset") or 0))}}

    def _ep_getSongsByGenre(self, one, many):
        return {"songsByGenre": {"song": self._songs(
            Genres=one["genre"], Limit=int(one["count"]), StartIndex=int(one.get("offset") or 0),
            SortBy="AlbumArtist,Album,IndexNumber")}}

    def _ep_getSong(self, one, many):
        return {"song": self._song_of(self._item(one["id"]))}

    def _ep_getAlbum(self, one, many):
        return {"album": {"song": self._songs(ParentId=one["id"], SortBy="ParentIndexNumber,IndexNumber,SortName")}}

    def _ep_getArtist(self, one, many):
        art = self._item(one["id"])
        albums = self._albums(AlbumArtistIds=one["id"], SortBy="ProductionYear,SortName")
        return {"artist": {"id": art.get("Id"), "name": art.get("Name"), "album": albums}}

    def _ep_getArtistInfo2(self, one, many):
        sim = self._items(f"/Artists/{one['id']}/Similar", Limit=int(one.get("count") or 20))
        return {"artistInfo2": {"similarArtist": [self._artist_of(a) for a in sim
                                                  if a.get("Type") in (None, "MusicArtist")]}}

    def _mix(self, item_id: str, count) -> List[dict]:
        items = self._items(f"/Items/{quote(str(item_id), safe='')}/InstantMix",
                            Limit=int(count or 50), Fields=SONG_FIELDS)
        return [self._song_of(i) for i in items]

    def _ep_getSimilarSongs(self, one, many):
        return {"similarSongs": {"song": self._mix(one["id"], one.get("count"))}}

    def _ep_getSimilarSongs2(self, one, many):
        return {"similarSongs2": {"song": self._mix(one["id"], one.get("count"))}}

    def _ep_getPlaylists(self, one, many):
        items = self._items(IncludeItemTypes="Playlist", Recursive="true", SortBy="SortName",
                            Fields="ChildCount,Overview")
        return {"playlists": {"playlist": [self._playlist_of(p) for p in items
                                           if p.get("MediaType") in (None, "", "Audio", "Unknown")]}}

    def _is_public(self, playlist_id: str) -> Optional[bool]:
        """None when the server does not say (only the owner may ask)."""
        try:
            return bool(self._json("GET", f"/Playlists/{playlist_id}").get("OpenAccess"))
        except JellyfinError:
            return None

    def _ep_getPlaylist(self, one, many):
        pid = one["id"]
        out = self._playlist_of(self._item(pid))
        out["entry"] = [self._song_of(i) for i in self._playlist_entries(pid)]
        out["songCount"] = len(out["entry"])
        out["public"] = bool(self._is_public(pid))
        return {"playlist": out}

    def _ep_getStarred2(self, one, many):
        artists = self._items("/Artists", isFavorite="true")
        return {"starred2": {
            "song": self._songs(Filters="IsFavorite", SortBy="DateCreated", SortOrder="Descending"),
            "album": self._albums(Filters="IsFavorite", SortBy="SortName"),
            "artist": [self._artist_of(a) for a in artists]}}

    def _favorite(self, method: str, many) -> dict:
        self._login()
        for key in ("id", "albumId", "artistId"):
            for item_id in many.get(key) or []:
                self._send(method, f"/UserFavoriteItems/{quote(str(item_id), safe='')}",
                           params={"userId": self._user_id})
        return {}

    def _ep_star(self, one, many):
        return self._favorite("POST", many)

    def _ep_unstar(self, one, many):
        return self._favorite("DELETE", many)

    def _ep_createPlaylist(self, one, many):
        self._login()
        made = self._json("POST", "/Playlists", body={"Name": one["name"], "UserId": self._user_id,
                                                     "MediaType": "Audio", "Ids": [], "IsPublic": False})
        return {"playlist": {"id": made.get("Id"), "name": one["name"], "songCount": 0}}

    # Ids go in the query of these two: in batches, a long URL is refused.
    BATCH = 100

    def _ep_updatePlaylist(self, one, many):
        pid = one["playlistId"]
        details = {}
        if one.get("name") is not None:
            details["Name"] = one["name"]
        if one.get("public") is not None:
            details["IsPublic"] = str(one["public"]).lower() == "true"
        if details:
            self._send("POST", f"/Playlists/{pid}", body=details)
        drop = sorted({int(p) for p in many.get("songIndexToRemove") or []})
        if drop:
            entries = self._playlist_entries(pid)
            ids = [entries[p].get("PlaylistItemId") or entries[p].get("Id")
                   for p in drop if 0 <= p < len(entries)]
            for i in range(0, len(ids), self.BATCH):
                self._send("DELETE", f"/Playlists/{pid}/Items",
                           params={"entryIds": ",".join(ids[i:i + self.BATCH])})
        add = [str(i) for i in many.get("songIdToAdd") or []]
        for i in range(0, len(add), self.BATCH):
            self._send("POST", f"/Playlists/{pid}/Items",
                       params={"ids": ",".join(add[i:i + self.BATCH]), "userId": self._user_id})
        return {}

    def _ep_deletePlaylist(self, one, many):
        self._send("DELETE", f"/Items/{quote(str(one['id']), safe='')}")
        return {}

    def _ep_scrobble(self, one, many):
        self._login()
        item_id = str(one["id"])
        if str(one.get("submission")).lower() == "true":
            self._send("POST", f"/UserPlayedItems/{quote(item_id, safe='')}", params={"userId": self._user_id})
        else:
            self._send("POST", "/Sessions/Playing", body={"ItemId": item_id, "PlayMethod": "DirectPlay"})
            self._announced = item_id
        return {}

    def close(self) -> None:
        item_id, self._announced = self._announced, None
        if item_id and self._token:
            try:          # position 0: the server must not count it as a play
                self._send("POST", "/Sessions/Playing/Stopped", timeout=3,
                           body={"ItemId": item_id, "PositionTicks": 0})
            except Exception:
                logger.debug("Jellyfin: could not report the stop", exc_info=True)
        super().close()

    # ------------------------------------------------------------------ #
    # Where Jellyfin differs from what the parent does
    # ------------------------------------------------------------------ #
    @classmethod
    def _uri(cls, kind: str, item_id) -> str:
        return f"{cls.name}:{kind}:{item_id}"

    def artist_top_tracks(self, artist_id, artist_name=None, limit=10):
        """The artist's most played songs on this server."""
        songs = self._songs(ArtistIds=artist_id, SortBy="PlayCount,SortName", SortOrder="Descending",
                            Limit=int(limit or 10))
        return [self._map_song(s) for s in songs]

    def radio(self, seed_kind, seed_id, *, seed=None, limit=50) -> dict:
        try:
            return super().radio(seed_kind, seed_id, seed=seed, limit=limit)
        except ProviderUnsupported:
            raise
        except ProviderError as exc:
            raise ProviderError(_t("Jellyfin radio failed ({}).", exc.__cause__ or exc)) from exc

    def playlist_writable(self, playlist: dict):
        return None             # the listing does not say who owns a playlist

    def playlist_edit_spec(self, playlist: dict) -> dict:
        pid = str((playlist or {}).get("id") or "")
        full = next((p for p in self._all_playlists(force=True) if str(p.get("id")) == pid), None)
        if full is None:
            return {"editable": False, "fields": [], "values": {},
                    "reason": _t("The playlist is no longer on the server.")}
        public = self._is_public(pid)
        fields, values = ["name"], {"name": full.get("name") or ""}
        if public is not None:
            fields.append("public")
            values["public"] = public
        return {"editable": True, "reason": "", "fields": fields, "values": values}

    def move_playlist_item(self, playlist_id: str, pos: int, new_pos: int, track_id=None) -> bool:
        pos, new_pos = int(pos), int(new_pos)
        entries = self._playlist_entries(playlist_id)
        if not (0 <= pos < len(entries)) or not (0 <= new_pos < len(entries)) \
                or (track_id and str(entries[pos].get("Id")) != str(track_id)):
            raise ProviderError(_t("The playlist changed on the server: reload it (Ctrl+R)."))
        if pos != new_pos:
            entry = entries[pos].get("PlaylistItemId") or entries[pos].get("Id")
            self._send("POST", f"/Playlists/{playlist_id}/Items/{entry}/Move/{new_pos}")
            with self._lock:
                self._playlists_cache = None
                self._pl_pages = None
        return True

    # ------------------------------------------------------------------ #
    # Audio, covers, downloads
    # ------------------------------------------------------------------ #
    def stream_url(self, track: dict) -> str:
        self._login()
        query = urlencode({"static": "true", "ApiKey": self._token})
        return f"{self.url}/Audio/{quote(str(track.get('id')), safe='')}/stream?{query}"

    def cover_art(self, track: dict, size: int = 800) -> Optional[bytes]:
        cid = track.get("coverArt") or track.get("id")
        if not cid or self.unavailable_reason():
            return None
        r = None
        try:
            r = self._send("GET", f"/Items/{quote(str(cid), safe='')}/Images/Primary",
                           params={"maxWidth": int(size), "maxHeight": int(size)}, stream=True)
            if not (r.headers.get("content-type") or "").startswith("image/"):
                return None
            buf = bytearray()
            for chunk in r.iter_content(65536):
                buf += chunk
                if len(buf) > self.MAX_COVER_BYTES:
                    return None
            return bytes(buf)
        except Exception as exc:
            logger.info("Jellyfin: no cover (%s)", type(exc).__name__)
            return None
        finally:
            _close_quietly(r)

    def _fetch_to(self, endpoint: str, track_id: str, dest_base: str, suffix: Optional[str]) -> str:
        tid = quote(str(track_id), safe="")
        path = f"/Items/{tid}/Download" if endpoint == "download" else f"/Audio/{tid}/stream"
        r = self._send("GET", path, params=None if endpoint == "download" else {"static": "true"},
                       timeout=60, stream=True)
        try:
            return self._write_response(r, endpoint, dest_base, suffix)
        except SubsonicError:
            raise JellyfinError(_t("Jellyfin refused the download.")) from None
        finally:
            _close_quietly(r)
