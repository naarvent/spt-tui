"""Subsonic / OpenSubsonic provider (Navidrome, Airsonic, Gonic, ...).

Talks to the server's REST API (``<url>/rest/<endpoint>``) with token
authentication: every request carries ``u`` (user), ``t = md5(password +
salt)``, ``s`` (a fresh random salt), ``v`` (API version), ``c`` (client name)
and ``f=json``. The clear-text password never goes on the wire and is never
written to ``spt_config.json``: it comes from ``SPT_SUBSONIC_PASSWORD`` or the
system keyring (see :mod:`spt_tui.privacy.secret_store`).

Features: ``search3`` search, playlists (list / open / create / add / remove /
delete), favourites through ``star`` / ``unstar`` (shown as Liked Songs),
``scrobble`` (now-playing on track start, a submission once a track has been
played for half its length or 4 minutes) and audio through the ``stream``
endpoint played by mpv.

Configuration (``spt_config.json``; env vars override):
``subsonic_url`` / ``SPT_SUBSONIC_URL``, ``subsonic_user`` / ``SPT_SUBSONIC_USER``.
"""

from __future__ import annotations

import re
import hashlib
import os
import secrets
import threading
import time
from typing import Callable, List, Optional, Tuple
from urllib.parse import urlparse, urlencode

try:
    import requests
except Exception:  # pragma: no cover - requests is a core dependency
    requests = None

from .. import config
from ..config import logger
from ..library.local_library import LocalLibrary, shared_library
from ..privacy.secret_store import SecretStore, default_store
from .base import Capabilities, ProviderError, ProviderUnsupported, make_page
from .mpv_backed import MpvBackedProvider
from ..i18n import t as _t

API_VERSION = "1.16.1"
CLIENT_NAME = "spt-tui"
PASSWORD_ENV = "SPT_SUBSONIC_PASSWORD"


def password_account(url: str, user: str) -> str:
    """Keyring account name for one server + user."""
    return f"subsonic:{user}@{(url or '').rstrip('/')}"


def _cfg(key: str, env: str) -> Optional[str]:
    v = os.getenv(env)
    if v and v.strip():
        return v.strip()
    cfg = config.LOCAL_CFG if isinstance(config.LOCAL_CFG, dict) else {}
    val = cfg.get(key)
    return val.strip() if isinstance(val, str) and val.strip() else None


def _close_quietly(r) -> None:
    fn = getattr(r, "close", None)
    if callable(fn):
        try:
            fn()
        except Exception:
            pass


class SubsonicError(ProviderError):
    pass


def offline_store_for(url: str, user: str, name: str = "subsonic"):
    """The offline store (Downloaded) of one Subsonic server + user, SHARED in the process
    (``offline.shared_store``): Send to Navidrome writes kept copies into it while the active
    Subsonic provider reads it (two instances would overwrite each other's index).
    CACHE_DIR/offline/subsonic/<host>_<user>-<hash>/; no secret in the path. None without
    url / user."""
    if not url or not user:
        return None
    from ..library.offline import safe_name, shared_store
    u = urlparse(url)
    host = u.netloc or url
    base = (u.path or "").strip("/")  # two servers behind one proxy differ only by path
    if base:
        host = f"{host}_{base}"
    return shared_store(f"{name}/{safe_name(host + '_' + user)}")


class SubsonicProvider(MpvBackedProvider):
    name = "subsonic"
    display_name = "Subsonic"

    # Scrobble once a track has played this long (Last.fm's rule).
    SCROBBLE_MIN_MS = 4 * 60 * 1000
    SCROBBLE_RETRY_S = 60.0
    _scrobble_retry_at = 0.0             # a refused one waits, instead of going out on every poll
    STARRED_TTL = 20.0
    _own_session = False
    _starred: Optional[Tuple[float, set]] = None
    _starred_src: Optional[dict] = None      # the answer _starred was made from
    _star_gen = 0                            # +1 per star / unstar / invalidation

    def __init__(self, *, url: Optional[str] = None, user: Optional[str] = None,
                 password: Optional[str] = None, session=None, player=None,
                 secret_store: Optional[SecretStore] = None,
                 salt_factory: Callable[[], str] = lambda: secrets.token_hex(6),
                 now: Callable[[], float] = time.monotonic,
                 library: Optional[LocalLibrary] = None, offline="auto"):
        super().__init__(player=player)
        # Subsonic keeps likes and playlists on the server; only the play
        # history (Recently Played) and availability marks are local.
        # Shared with any other instance (unified search's copy, a reload with P): two
        # LocalLibrary objects on one file overwrite each other's history / marks.
        self.library = library if library is not None else shared_library(self.name)
        self.url = (url or _cfg("subsonic_url", "SPT_SUBSONIC_URL") or "").rstrip("/")
        self.user = user or _cfg("subsonic_user", "SPT_SUBSONIC_USER") or ""
        store = secret_store or default_store()
        if password is None and self.url and self.user:
            try:
                password = store.get(password_account(self.url, self.user), env=PASSWORD_ENV)
            except Exception:
                logger.exception("Subsonic: password lookup failed")
                password = os.getenv(PASSWORD_ENV)
        self._password = password or None
        self._own_session = session is None      # only ours is closed by close()
        if session is None and requests is not None:
            session = requests.Session()
        self._session = session
        self._salt = salt_factory
        self._now = now
        self._playlists_cache: Optional[List[dict]] = None
        self._lock = threading.Lock()
        # Offline copies, one folder per server + user (ids are only unique per
        # server): CACHE_DIR/offline/subsonic/<host>_<user>-<hash>/. No secret
        # goes into the path.
        if offline == "auto":
            offline = None
            if self.url and self.user:
                offline = offline_store_for(self.url, self.user, self.name)
        self.offline = offline
        # Scrobble bookkeeping for the track currently playing.
        self._scrobble_id: Optional[str] = None
        self._scrobble_max_ms = 0
        self._scrobble_dur_ms = 0
        self._scrobble_done = False

    # ------------------------------------------------------------------ #
    # Availability / capabilities
    # ------------------------------------------------------------------ #
    def unavailable_reason(self) -> Optional[str]:
        if self._session is None:
            return _t("the 'requests' package is missing.")
        if not self.url or not self.user:
            return (_t("no server configured (set the Subsonic URL and user in Settings, "
                    "or SPT_SUBSONIC_URL / SPT_SUBSONIC_USER)."))
        if not self._password:
            return (_t("no password (save it in Settings to store it in the system keyring, or export {}).", PASSWORD_ENV))
        return None

    @property
    def capabilities(self) -> Capabilities:
        return self._playback_caps(Capabilities(can_podcasts=False, can_import_playlists=False,
                                                can_artist_top_tracks=True, can_related_artists=True,
                                                can_radio=True, can_download=self.offline is not None,
                                                can_browse_server=True,
                                                playlist_visibility=False, playlist_description=False))

    # ------------------------------------------------------------------ #
    # HTTP
    # ------------------------------------------------------------------ #
    def auth_params(self) -> List[Tuple[str, str]]:
        salt = self._salt()
        token = hashlib.md5(((self._password or "") + salt).encode("utf-8")).hexdigest()
        return [("u", self.user), ("t", token), ("s", salt), ("v", API_VERSION),
                ("c", CLIENT_NAME), ("f", "json")]

    def _call(self, endpoint: str, params=None, *, post: bool = False) -> dict:
        """GET one endpoint and return its ``subsonic-response`` body. ``post``:
        the same parameters as a form (a whole playlist's song ids do not fit in
        a URL; Navidrome and OpenSubsonic servers take POST)."""
        if self.unavailable_reason():
            raise SubsonicError(self.unavailable_reason())
        extra = list(params.items()) if isinstance(params, dict) else list(params or [])
        query = self.auth_params() + [(k, v) for k, v in extra if v is not None]
        try:
            if post:
                r = self._session.post(f"{self.url}/rest/{endpoint}", data=query, timeout=30)
            else:
                r = self._session.get(f"{self.url}/rest/{endpoint}", params=query, timeout=15)
            r.raise_for_status()
            body = r.json()
        except SubsonicError:
            raise
        except Exception as exc:
            # Never log the query string: it carries the token and salt.
            raise SubsonicError(_t("Subsonic request '{}' failed: {}", endpoint, type(exc).__name__)) from None
        # A body that is not a JSON object (a proxy page, a list) is a
        # SubsonicError too, not an AttributeError (C18c).
        if body is None:
            body = {}
        data = (body.get("subsonic-response") or {}) if isinstance(body, dict) else None
        if not isinstance(data, dict):
            raise SubsonicError(_t("Subsonic request '{}' failed: {}", endpoint, "bad response"))
        if data.get("status") != "ok":
            err = data.get("error") or {}
            raise SubsonicError(_t("Subsonic error {}: {}", err.get('code', '?'), err.get('message', 'unknown error')))
        return data

    # A paged view asks for page after page of ONE server answer (getStarred2,
    # getAlbum, getArtist return the whole thing): pages after the first reuse
    # the answer the first page fetched, for this long. Without it, opening
    # 3000 Liked Songs downloaded the whole starred list 60 times (~48 MB).
    PAGED_SNAPSHOT_TTL = 60.0

    def _call_paged(self, endpoint: str, params=None, offset: int = 0) -> dict:
        """``_call`` for the pages of a list the server sends whole. Offset 0
        (open / Ctrl+R) always asks the server and keeps the answer; a later
        offset reuses it while fresh, so every page comes from one snapshot."""
        key = (endpoint, repr(sorted((params or {}).items()) if isinstance(params, dict) else params))
        now = self._now()
        with self._lock:
            snaps = self.__dict__.setdefault("_paged_snaps", {})
            hit = snaps.get(key)
        if int(offset or 0) > 0 and hit and now - hit[0] < self.PAGED_SNAPSHOT_TTL:
            return hit[1]
        data = self._call(endpoint, params)
        with self._lock:
            snaps = self.__dict__.setdefault("_paged_snaps", {})
            snaps.pop(key, None)
            snaps[key] = (now, data)
            while len(snaps) > 8:                  # bounded: the oldest answers go
                snaps.pop(next(iter(snaps)))
        return data

    def _forget_paged(self, endpoint: str) -> None:
        """Drop the snapshots of ``endpoint`` (after a star / unstar changed it)."""
        with self._lock:
            snaps = self.__dict__.get("_paged_snaps") or {}
            for k in [k for k in snaps if k[0] == endpoint]:
                snaps.pop(k, None)

    def close(self) -> None:
        super().close()
        if self._own_session and self._session is not None:
            try:
                self._session.close()
            except Exception:
                logger.debug("closing the Subsonic session failed", exc_info=True)

    def _normalize_track_id(self, any_id: Optional[str]) -> Optional[str]:
        """The server's id, untouched: Subsonic ids are opaque and may hold ``:`` or ``/``. Only our
        own ``subsonic:<kind>:`` prefix goes."""
        s = str(any_id or "").strip()
        parts = s.split(":", 2)
        if len(parts) == 3 and parts[0] == self.name and parts[1] in ("track", "album", "artist", "playlist"):
            s = parts[2]
        return s or None

    def ping(self) -> bool:
        try:
            self._call("ping")
            return True
        except SubsonicError:
            logger.exception("Subsonic ping failed")
            return False

    # ------------------------------------------------------------------ #
    # Mapping to the Spotify-shaped dicts the UI renders
    # ------------------------------------------------------------------ #
    @staticmethod
    def _uri(kind: str, item_id) -> str:
        return f"subsonic:{kind}:{item_id}"

    def _map_song(self, s: dict) -> dict:
        sid = str(s.get("id"))
        artist_id = s.get("artistId")
        t = {
            "id": sid,
            "uri": self._uri("track", sid),
            "type": "track",
            "name": s.get("title") or "(no title)",
            "artists": [{"name": s.get("artist") or "", "id": artist_id,
                         "uri": self._uri("artist", artist_id) if artist_id else None}],
            "album": {"name": s.get("album") or "", "id": s.get("albumId"),
                      "uri": self._uri("album", s.get("albumId")) if s.get("albumId") else None,
                      "images": []},
            "duration_ms": int(s.get("duration") or 0) * 1000,
            "track_number": s.get("track"),
            "_suffix": s.get("suffix"),
            "_starred": bool(s.get("starred")),
            # The id the server gives for the cover (not always the song's).
            "coverArt": s.get("coverArt"),
            # Extra sort keys for Library > Server Library.
            "_year": s.get("year"), "_genre": s.get("genre") or "",
            "_created": s.get("created") or "",
        }
        return self._remember(t)

    def _map_album(self, a: dict) -> dict:
        aid = str(a.get("id"))
        return {"id": aid, "uri": self._uri("album", aid), "type": "album",
                "name": a.get("name") or a.get("title") or "(no title)",
                "artists": [{"name": a.get("artist") or "", "id": a.get("artistId")}],
                "total_tracks": a.get("songCount"),
                "release_date": str(a.get("year") or ""), "images": []}

    def _map_artist(self, a: dict) -> dict:
        aid = str(a.get("id"))
        return {"id": aid, "uri": self._uri("artist", aid), "type": "artist",
                "name": a.get("name") or "(no name)", "genres": [], "images": []}

    def _map_playlist(self, p: dict) -> dict:
        pid = str(p.get("id"))
        n = p.get("songCount") or 0
        return {"id": pid, "uri": self._uri("playlist", pid), "type": "playlist",
                "name": p.get("name") or "(no name)",
                "owner": {"id": p.get("owner"), "display_name": p.get("owner") or ""},
                "description": p.get("comment") or "",
                "public": bool(p.get("public")),
                "tracks": {"total": n}, "items": {"total": n}, "images": []}

    # ------------------------------------------------------------------ #
    # Search and catalogue
    # ------------------------------------------------------------------ #
    def search(self, query: str, kind: str = "track", limit: int = 10, offset: int = 0) -> dict:
        limit, offset = int(limit or 10), int(offset or 0)
        if kind == "playlist":
            q = (query or "").strip().lower()
            items = [p for p in self._all_playlists() if q in (p.get("name") or "").lower()]
            return make_page(items, offset=offset, limit=limit)
        counts = {"songCount": 0, "albumCount": 0, "artistCount": 0}
        key = {"track": "songCount", "album": "albumCount", "artist": "artistCount"}.get(kind)
        if key is None:
            return make_page([])
        counts[key] = limit
        off_key = key.replace("Count", "Offset")
        data = self._call("search3", {"query": query or "", **counts, off_key: offset})
        res = data.get("searchResult3") or {}
        if kind == "track":
            items = [self._map_song(s) for s in res.get("song") or []]
        elif kind == "album":
            items = [self._map_album(a) for a in res.get("album") or []]
        else:
            items = [self._map_artist(a) for a in res.get("artist") or []]
        more = len(items) >= limit
        return {"items": items, "total": offset + len(items) + (1 if more else 0),
                "offset": offset, "limit": limit, "next": "more" if more else None}

    SERVER_PAGE = 500

    def server_songs(self, on_progress=None, should_stop=None) -> List[dict]:
        """All songs on the server: ``search3`` with an empty query is the
        OpenSubsonic way to list everything (Navidrome pages it with
        ``songOffset``). Stops on an empty page, or on a page that adds nothing
        new (servers that ignore the offset); not on a short one, as some servers
        cap the page size."""
        out: List[dict] = []
        seen = set()
        offset = 0
        while True:
            if should_stop is not None and should_stop():
                break
            data = self._call("search3", {"query": "", "songCount": self.SERVER_PAGE,
                                          "songOffset": offset, "artistCount": 0, "albumCount": 0})
            page = (data.get("searchResult3") or {}).get("song") or []
            if not page:
                break
            fresh = 0
            # Keep the whole listing in the look-up table: playing it sends every
            # uri back, and evicted ones cost one getSong each (F3A-2).
            self._fit_known(len(out) + len(page))
            for s in page:
                sid = str(s.get("id"))
                if sid in seen:
                    continue
                seen.add(sid)
                out.append(self._map_song(s))
                fresh += 1
            if on_progress is not None:
                on_progress(len(out))
            # Stop on an empty page or nothing new, not on a short one: some
            # Subsonic servers cap the page size below SERVER_PAGE.
            if not page or not fresh:
                break
            offset += len(page)
        return out

    _ALBUM_LIST_TYPE = {"albums_name": "alphabeticalByName",
                        "albums_artist": "alphabeticalByArtist",
                        "albums_new": "newest"}

    def server_browse(self, kind: str, should_stop=None) -> List[dict]:
        if kind == "artists":
            data = self._call("getArtists").get("artists") or {}
            out = []
            for idx in data.get("index") or []:
                for a in idx.get("artist") or []:
                    m = self._map_artist(a)
                    m["_albums"] = a.get("albumCount")
                    out.append(m)
            return out
        if kind == "genres":
            gs = (self._call("getGenres").get("genres") or {}).get("genre") or []
            out = [{"name": g.get("value") or "", "songs": int(g.get("songCount") or 0),
                    "albums": int(g.get("albumCount") or 0)} for g in gs if g.get("value")]
            return sorted(out, key=lambda g: g["name"].casefold())
        typ = self._ALBUM_LIST_TYPE.get(kind)
        if typ is None:
            raise SubsonicError(_t("unknown server grouping {}", repr(kind)))
        out, seen, offset = [], set(), 0
        while True:
            if should_stop is not None and should_stop():
                break
            page = (self._call("getAlbumList2", {"type": typ, "size": self.SERVER_PAGE,
                                                 "offset": offset}).get("albumList2") or {}).get("album") or []
            fresh = 0
            for a in page:
                aid = str(a.get("id"))
                if aid in seen:
                    continue
                seen.add(aid)
                m = self._map_album(a)
                m["_songs"] = a.get("songCount")
                out.append(m)
                fresh += 1
            # Stop on an empty page or nothing new, not on a short one: some
            # Subsonic servers cap the page size below SERVER_PAGE.
            if not page or not fresh:
                break
            offset += len(page)
        return out

    def server_genre_songs(self, genre: str, should_stop=None) -> List[dict]:
        out, seen, offset = [], set(), 0
        while True:
            if should_stop is not None and should_stop():
                break
            page = (self._call("getSongsByGenre", {"genre": genre, "count": self.SERVER_PAGE,
                                                   "offset": offset}).get("songsByGenre") or {}).get("song") or []
            fresh = 0
            for s in page:
                sid = str(s.get("id"))
                if sid in seen:
                    continue
                seen.add(sid)
                out.append(self._map_song(s))
                fresh += 1
            # Stop on an empty page or nothing new, not on a short one: some
            # Subsonic servers cap the page size below SERVER_PAGE.
            if not page or not fresh:
                break
            offset += len(page)
        return out

    def track(self, track_id: str) -> dict:
        data = self._call("getSong", {"id": track_id})
        return self._map_song(data.get("song") or {}) if data.get("song") else {}

    fetch_track = track

    def album_tracks(self, album_id: str, limit: int = 50, offset: int = 0) -> dict:
        data = self._call_paged("getAlbum", {"id": album_id}, offset)
        songs = [self._map_song(s) for s in (data.get("album") or {}).get("song") or []]
        return make_page(songs, offset=offset, limit=limit)

    # OpenSubsonic `releaseTypes` values shown under "Singles" on the artist page.
    SINGLE_RELEASE_TYPES = ("single", "ep")

    @classmethod
    def _is_single(cls, a: dict) -> bool:
        types = a.get("releaseTypes") or []
        if isinstance(types, str):
            types = [types]
        return any(str(t).strip().lower() in cls.SINGLE_RELEASE_TYPES for t in types)

    def _split_releases(self, raw_albums) -> Tuple[List[dict], List[dict]]:
        """(albums, singles). Plain Subsonic has no release type, so without
        OpenSubsonic `releaseTypes` everything is an album."""
        albums, singles = [], []
        for a in raw_albums or []:
            if isinstance(a, dict):
                (singles if self._is_single(a) else albums).append(self._map_album(a))
        return albums, singles

    def artist_albums(self, artist_id: str, album_type: Optional[str] = None,
                      limit: int = 50, offset: int = 0) -> dict:
        data = self._call_paged("getArtist", {"id": artist_id}, offset)
        albums, singles = self._split_releases((data.get("artist") or {}).get("album"))
        # "album", "single" or both ("album,single", Spotify's include_groups).
        groups = {g.strip() for g in str(album_type or "album").split(",")}
        want = (albums if "album" in groups else []) + (singles if "single" in groups else [])
        return make_page(want, offset=offset, limit=limit)

    def _artist_name(self, artist_id: str, artist_name: Optional[str]) -> str:
        if artist_name:
            return artist_name
        data = self._call("getArtist", {"id": artist_id})
        return (data.get("artist") or {}).get("name") or ""

    def artist_top_tracks(self, artist_id, artist_name=None, limit=10):
        # getTopSongs (API 1.13) is by artist NAME; Navidrome fills it from Last.fm.
        name = self._artist_name(artist_id, artist_name)
        if not name:
            return []
        data = self._call("getTopSongs", {"artist": name, "count": int(limit or 10)})
        songs = (data.get("topSongs") or {}).get("song") or []
        return [self._map_song(x) for x in songs if isinstance(x, dict)]

    def related_artists(self, artist_id, artist_name=None, limit=20):
        data = self._call("getArtistInfo2", {"id": artist_id, "count": int(limit or 20)})
        sim = (data.get("artistInfo2") or {}).get("similarArtist") or []
        # Servers list similar artists that are not in the library without an id.
        return [self._map_artist(a) for a in sim if isinstance(a, dict) and a.get("id")]

    # ------------------------------------------------------------------ #
    # Radio: getSimilarSongs (song/album/artist id) and getSimilarSongs2
    # (artist id, ID3). Navidrome answers from Last.fm similar artists, so an
    # empty answer usually means no Last.fm key on the server.
    # ------------------------------------------------------------------ #
    RADIO_PLAYLIST_SEEDS = 3

    def _similar(self, endpoint: str, key: str, item_id: str, count: int) -> List[dict]:
        data = self._call(endpoint, {"id": item_id, "count": int(count)})
        songs = (data.get(key) or {}).get("song") or []
        return [self._map_song(x) for x in songs if isinstance(x, dict)]

    def radio(self, seed_kind, seed_id, *, seed=None, limit=50) -> dict:
        limit = int(limit or 50)
        notes: List[str] = []
        try:
            if seed_kind == "artist":
                tracks = self._similar("getSimilarSongs2", "similarSongs2", seed_id, limit)
            elif seed_kind == "track":
                tracks = self._similar("getSimilarSongs", "similarSongs", seed_id, limit)
                if tracks and not any(t["id"] == str(seed_id) for t in tracks):
                    # Start the radio with the seed itself, like YouTube Music.
                    try:
                        tracks = [self.track(seed_id)] + tracks
                    except SubsonicError:
                        pass
            elif seed_kind == "playlist":
                songs = self._playlist_songs(seed_id)
                if not songs:
                    raise ProviderUnsupported(_t("This playlist is empty: nothing to start a radio from."))
                seeds = songs[: self.RADIO_PLAYLIST_SEEDS]
                in_pl = {t.get("id") for t in songs}
                tracks, seen = [], set()
                per = max(10, limit // len(seeds))
                for sd in seeds:
                    for t in self._similar("getSimilarSongs", "similarSongs", sd["id"], per):
                        if t["id"] not in seen and t["id"] not in in_pl:
                            seen.add(t["id"]); tracks.append(t)
                notes.append(_t("Playlist radio: songs similar to its first {} tracks.", len(seeds)))
            else:
                raise ProviderUnsupported(_t("Radio starts from a track, an artist or a playlist."))
        except SubsonicError as exc:
            raise ProviderError(_t("Subsonic radio failed ({}).", exc)) from exc
        tracks = [t for t in tracks if t and t.get("id")]
        if not tracks:
            notes.append(_t("The server found no similar songs (Navidrome needs Last.fm for this)."))
        return {"tracks": tracks[:limit], "notes": notes}

    def artist_overview(self, artist_id, artist_name=None) -> dict:
        out = {"top_tracks": [], "albums": [], "singles": [], "related": [], "notes": []}
        try:
            data = self._call("getArtist", {"id": artist_id})
        except SubsonicError as exc:
            out["notes"].append(str(exc))
            return out
        art = data.get("artist") or {}
        out["albums"], out["singles"] = self._split_releases(art.get("album"))
        name = artist_name or art.get("name") or ""
        try:
            out["top_tracks"] = self.artist_top_tracks(artist_id, artist_name=name)
            if not out["top_tracks"]:
                out["notes"].append(_t("The server has no top songs for this artist "
                                    "(Navidrome takes them from Last.fm)."))
        except SubsonicError as exc:
            out["notes"].append(_t("Top songs not available from this server ({}).", exc))
        try:
            out["related"] = self.related_artists(artist_id, artist_name=name)
            if not out["related"]:
                out["notes"].append(_t("The server lists no similar artists in your library."))
        except SubsonicError as exc:
            out["notes"].append(_t("Similar artists not available from this server ({}).", exc))
        return out

    def playlist(self, playlist_id: str) -> dict:
        data = self._call("getPlaylist", {"id": playlist_id})
        return self._map_playlist(data.get("playlist") or {})

    # ------------------------------------------------------------------ #
    # Library and playlists
    # ------------------------------------------------------------------ #
    def invalidate_caches(self) -> None:
        """Forget the playlists and the starred set read so far (an import changed them on the server)."""
        with self._lock:
            self._playlists_cache = None
            self._starred = None
            self._star_gen += 1
            self._pl_pages = None
            self.__dict__.pop("_paged_snaps", None)

    def _all_playlists(self, force: bool = False) -> List[dict]:
        with self._lock:
            cached = self._playlists_cache
        if cached is not None and not force:
            return cached
        data = self._call("getPlaylists")
        items = [self._map_playlist(p)
                 for p in (data.get("playlists") or {}).get("playlist") or []]
        with self._lock:
            self._playlists_cache = items
        return items

    def user_playlists(self, limit=50, offset=0) -> dict:
        # offset 0 is a fresh load (startup / Ctrl+R): refetch.
        return make_page(self._all_playlists(force=(int(offset or 0) == 0)),
                         offset=offset, limit=limit)

    def _playlist_songs(self, playlist_id: str) -> List[dict]:
        data = self._call("getPlaylist", {"id": playlist_id})
        return [self._map_song(s) for s in (data.get("playlist") or {}).get("entry") or []]

    PLAYLIST_PAGES_TTL = 120.0

    def playlist_items(self, playlist_id, limit=100, offset=0, fields=None) -> dict:
        # getPlaylist has no paging: the whole list is fetched for the first page
        # and the next pages reuse it, instead of one full download per page,
        # which also skipped or repeated songs if it changed in between (P-14).
        songs = None
        if int(offset or 0) > 0:
            with self._lock:
                c = getattr(self, "_pl_pages", None)
            if c and c[0] == playlist_id and (self._now() - c[1]) < self.PLAYLIST_PAGES_TTL:
                songs = c[2]
        if songs is None:
            songs = self._playlist_songs(playlist_id)
            with self._lock:
                self._pl_pages = (playlist_id, self._now(), songs)
        # Subsonic getPlaylist (and Navidrome's native /api/playlist/{id}/tracks, checked 2026-11-26)
        # give no date for "added to the playlist": the file's date in the library stands in
        # (flagged, so the column is labelled "In library" and does not pass for the real one).
        entries = [{"added_at": t.get("_created") or "", "added_is_file_date": bool(t.get("_created")),
                    "item": t, "track": t} for t in songs]
        return make_page(entries, offset=offset, limit=limit)

    def _starred2(self) -> dict:
        return self._call("getStarred2").get("starred2") or {}

    def saved_tracks(self, limit=50, offset=0) -> dict:
        gen = self._star_gen
        data = self._call_paged("getStarred2", None, offset)
        songs = (data.get("starred2") or {}).get("song") or []
        with self._lock:
            # Once per answer of the server, not per page; and not from one asked for before a star.
            if self._starred_src is not data and gen == self._star_gen:
                self._starred_src = data
                self._starred = (self._now(), {str(s.get("id")) for s in songs})
        page = make_page(songs, offset=offset, limit=limit)
        page["items"] = [{"added_at": s.get("starred") or "", "track": self._map_song(s)} for s in page["items"]]
        return page

    def saved_albums(self, limit=50, offset=0) -> dict:
        albums = (self._call_paged("getStarred2", None, offset).get("starred2") or {}).get("album") or []
        entries = [{"added_at": a.get("starred") or "", "album": self._map_album(a)} for a in albums]
        return make_page(entries, offset=offset, limit=limit)

    def _starred_ids(self) -> set:
        with self._lock:
            cached = self._starred
            gen = self._star_gen
        if cached and (self._now() - cached[0]) < self.STARRED_TTL:
            return cached[1]
        ids = {str(s.get("id")) for s in self._starred2().get("song") or []}
        with self._lock:
            if gen == self._star_gen:
                self._starred = (self._now(), ids)
            elif self._starred:
                ids = self._starred[1]        # starred while this answer was on its way: that is newer
        return ids

    def check_saved_tracks(self, ids: List[str], on_batch=None) -> List[Optional[bool]]:
        try:
            starred = self._starred_ids()
        except Exception:
            # Unknown, not "not saved": the heart toggle would star a liked song.
            logger.exception("Subsonic: getStarred2 failed")
            starred = None
        out = ([None] * len(ids or []) if starred is None
               else [str(i) in starred for i in (ids or [])])
        if on_batch is not None and out:
            try:
                on_batch(0, list(out))
            except Exception:
                logger.exception("check_saved_tracks: on_batch callback failed")
        return out

    # More ids than this in one call go as a form: a proxy cuts or refuses a URL of several KB.
    MAX_IDS_IN_URL = 50

    @classmethod
    def _long(cls, items) -> dict:
        return {"post": True} if len(items) > cls.MAX_IDS_IN_URL else {}

    def _star(self, endpoint: str, ids: List[str], add: bool) -> bool:
        ids = [self._normalize_track_id(i) for i in ids or [] if i]
        if not ids:
            return False
        try:
            self._call(endpoint, [("id", i) for i in ids], **self._long(ids))
        except SubsonicError:
            logger.exception("Subsonic %s failed", endpoint)
            return False
        self._forget_paged("getStarred2")
        with self._lock:
            self._star_gen += 1
            if self._starred:
                ts, s = self._starred
                s = set(s) | set(ids) if add else set(s) - set(ids)
                self._starred = (ts, s)
        return True

    def save_tracks(self, ids: List[str]) -> bool:
        return self._star("star", ids, True)

    # Albums and artists are starred on the server too (albumId / artistId).
    _STAR_PARAM = {"album": "albumId", "artist": "artistId"}

    def saved_contains(self, kind: str, ids: List[str]) -> List[bool]:
        key = {"album": "album", "artist": "artist"}.get(kind)
        if not key:
            return [False] * len(ids or [])
        try:
            have = {str(x.get("id")) for x in self._starred2().get(key) or []}
        except SubsonicError:
            # Raised, not "all False": the caller treats it as unknown (a toggle
            # must not star an album the user meant to unstar).
            logger.exception("Subsonic getStarred2 failed")
            raise
        return [str(self._normalize_track_id(i)) in have for i in ids or []]

    def _star_kind(self, endpoint: str, kind: str, ids: List[str]) -> bool:
        param = self._STAR_PARAM.get(kind)
        ids = [self._normalize_track_id(i) for i in ids or [] if i]
        if not param or not ids:
            return False
        try:
            self._call(endpoint, [(param, i) for i in ids])
            self._forget_paged("getStarred2")
            return True
        except SubsonicError:
            logger.exception("Subsonic %s %s failed", endpoint, kind)
            return False

    def save_items(self, kind: str, ids: List[str]) -> bool:
        return self._star_kind("star", kind, ids)

    def remove_items(self, kind: str, ids: List[str]) -> bool:
        return self._star_kind("unstar", kind, ids)

    def followed_artists(self, limit: int = 50) -> dict:
        # A3: a failed getStarred2 propagates (SubsonicError): "unknown", so the
        # follow toggle changes nothing and Saved Artists shows an error, not "empty".
        arts = [self._map_artist(a) for a in self._starred2().get("artist") or []]
        return make_page(arts, offset=0, limit=limit)

    def remove_tracks(self, ids: List[str]) -> bool:
        return self._star("unstar", ids, False)

    def create_playlist(self, name: str, public: bool = True, collaborative: bool = False,
                        description: str = ""):
        self._last_create_error = None
        with self._lock:
            known = self._playlists_cache
        before = {p.get("id") for p in known or [] if p.get("name") == name}
        try:
            data = self._call("createPlaylist", {"name": name})
            with self._lock:
                self._playlists_cache = None
            pl = data.get("playlist")
            if pl:
                return self._map_playlist(pl)
            # Servers before API 1.14 answer with an empty body: look it up.
            # Not simply the first with that name: an older playlist with the
            # same name would get the songs (C18b). One we had not seen, else
            # an empty one, the newest (last listed) first.
            if known is None:
                # The list was never read: nothing says which ones are old, and only an
                # empty one can be the new one.
                before = {p.get("id") for p in self._all_playlists(force=True)
                          if (p.get("tracks") or {}).get("total")}
            same = [p for p in self._all_playlists(force=True) if p.get("name") == name]
            fresh = ([p for p in same if p.get("id") not in before]
                     or [p for p in same if not ((p.get("tracks") or {}).get("total"))])
            return fresh[-1] if fresh else {"name": name, "id": None}
        except SubsonicError as exc:
            self._last_create_error = str(exc)
            logger.exception("Subsonic createPlaylist failed")
            return None

    def playlist_writable(self, playlist: dict):
        """Subsonic / Navidrome: only the owner edits a playlist (another user's
        public one is listed too, read-only)."""
        owner = ((playlist or {}).get("owner") or {}).get("id") if isinstance(playlist, dict) else None
        if not owner or not self.user:
            return None
        return str(owner).casefold() == str(self.user).casefold()

    def add_items_to_playlist(self, playlist_id: str, uris: List[str]) -> bool:
        ids = [self._normalize_track_id(u) for u in uris or [] if u]
        if not ids:
            return False
        try:
            self._call("updatePlaylist", [("playlistId", playlist_id)] +
                       [("songIdToAdd", i) for i in ids], **self._long(ids))
            with self._lock:
                self._playlists_cache = None
                self._pl_pages = None
            return True
        except SubsonicError:
            logger.exception("Subsonic updatePlaylist (add) failed")
            return False

    def remove_playlist_positions(self, playlist_id: str, positions: List[int]) -> bool:
        try:
            self._call("updatePlaylist", [("playlistId", playlist_id)] +
                       # Highest first: a server applying them one by one would
                       # otherwise shift the later ones onto other songs (F3A-19).
                       [("songIndexToRemove", p) for p in sorted({int(x) for x in positions}, reverse=True)],
                       **self._long(positions))
            with self._lock:              # song counts changed (C18a)
                self._playlists_cache = None
                self._pl_pages = None
            return True
        except SubsonicError:
            logger.exception("Subsonic updatePlaylist (remove) failed")
            return False

    def can_move_playlist_items(self, playlist_id: str) -> bool:
        return bool(playlist_id)

    def move_playlist_item(self, playlist_id: str, pos: int, new_pos: int, track_id=None) -> bool:
        """Subsonic has no "move". Read the playlist, check the song at ``pos`` is the one the user
        saw, and rewrite only the tail from the lowest position touched, in ONE ``updatePlaylist``
        (remove those indexes, add them again in the new order; by POST, a long list does not fit
        in a URL). ``createPlaylist`` with ``playlistId`` replaced the whole list: a song another
        client added in between was lost, and on Navidrome the "missing" songs that ``getPlaylist``
        hides were deleted for good. Afterwards the order is read back and compared (another client
        deleting or reordering in the gap would make the indexes point at other songs)."""
        pos, new_pos = int(pos), int(new_pos)
        changed = ProviderError(_t("The playlist changed on the server: reload it (Ctrl+R)."))
        data = self._call("getPlaylist", {"id": playlist_id})
        raw = [e for e in ((data.get("playlist") or {}).get("entry") or []) if isinstance(e, dict)]
        ids = [str(e.get("id")) for e in raw]
        if not all(e.get("id") for e in raw):
            raise changed             # an entry without id would shift every position
        if not (0 <= pos < len(ids)) or not (0 <= new_pos < len(ids)):
            raise changed
        if track_id and ids[pos] != str(track_id):
            raise changed
        if pos == new_pos:
            return True
        new = list(ids)
        new.insert(new_pos, new.pop(pos))
        lo = min(pos, new_pos)
        # Highest index first, like remove_playlist_positions: right for servers that apply them one by one.
        self._call("updatePlaylist", [("playlistId", playlist_id)]
                   + [("songIndexToRemove", i) for i in range(len(ids) - 1, lo - 1, -1)]
                   + [("songIdToAdd", i) for i in new[lo:]], post=True)
        with self._lock:
            self._playlists_cache = None
            self._pl_pages = None
        after = self._call("getPlaylist", {"id": playlist_id})
        got = [str(e.get("id")) for e in ((after.get("playlist") or {}).get("entry") or []) if isinstance(e, dict)]
        if got[:len(new)] != new:
            raise changed
        return True

    def delete_playlist(self, playlist_id: str) -> bool:
        try:
            self._call("deletePlaylist", {"id": playlist_id})
            with self._lock:
                self._playlists_cache = None
                self._pl_pages = None
            return True
        except SubsonicError:
            logger.exception("Subsonic deletePlaylist failed")
            return False

    def playlist_edit_spec(self, playlist: dict) -> dict:
        """Name, comment (shown as description) and public: what
        ``updatePlaylist`` takes. No collaborative in Subsonic. Only the owner."""
        pl = playlist if isinstance(playlist, dict) else {}
        pid = str(pl.get("id") or "")
        full = next((p for p in self._all_playlists(force=True) if str(p.get("id")) == pid), None)
        if full is None:
            return {"editable": False, "fields": [], "values": {},
                    "reason": _t("The playlist is no longer on the server.")}
        if self.playlist_writable(full) is False:
            return {"editable": False, "fields": [], "values": {},
                    "reason": _t("This playlist is not yours (it belongs to {}): only its owner can edit it.",
                                 (full.get("owner") or {}).get("display_name") or "?")}
        return {"editable": True, "reason": "", "fields": ["name", "description", "public"],
                "values": {"name": full.get("name") or "", "description": full.get("description") or "",
                           "public": bool(full.get("public"))}}

    def update_playlist_details(self, playlist_id: str, changes: dict) -> bool:
        ch = changes or {}
        params: List[Tuple[str, str]] = [("playlistId", str(playlist_id))]
        if ch.get("name") is not None:
            params.append(("name", str(ch["name"])))
        if ch.get("description") is not None:
            params.append(("comment", str(ch["description"])))
        if ch.get("public") is not None:
            params.append(("public", "true" if ch["public"] else "false"))
        if len(params) == 1:
            return True
        try:
            self._call("updatePlaylist", params)
        finally:
            with self._lock:
                self._playlists_cache = None
                self._pl_pages = None
        return True

    # ------------------------------------------------------------------ #
    # Playback (mpv) and scrobbling
    # ------------------------------------------------------------------ #
    def stream_url(self, track: dict) -> str:
        params = self.auth_params() + [("id", str(track.get("id")))]
        return f"{self.url}/rest/stream?{urlencode(params)}"

    MAX_COVER_BYTES = 8 * 1024 * 1024

    def cover_art(self, track: dict, size: int = 800) -> Optional[bytes]:
        """Cover of a song from the server (getCoverArt takes the song id). None if it has none."""
        if self.unavailable_reason():
            return None
        cid = track.get("coverArt") or track.get("id")
        if not cid:
            return None
        r = None
        try:
            r = self._session.get(f"{self.url}/rest/getCoverArt",
                                  params=self.auth_params() + [("id", str(cid)), ("size", str(size))],
                                  timeout=20, stream=True)
            r.raise_for_status()
            if not (r.headers.get("content-type") or "").startswith("image/"):
                return None     # a Subsonic error comes back as XML/JSON with status 200
            buf = bytearray()
            for chunk in r.iter_content(65536):
                buf += chunk
                if len(buf) > self.MAX_COVER_BYTES:
                    logger.warning("Subsonic getCoverArt: image over %d bytes, dropped", self.MAX_COVER_BYTES)
                    return None
            return bytes(buf)
        except Exception as exc:
            logger.warning("Subsonic getCoverArt failed: %s", type(exc).__name__)   # never log the query
            return None
        finally:
            _close_quietly(r)

    _CT_EXT = {"audio/mpeg": ".mp3", "audio/flac": ".flac", "audio/x-flac": ".flac",
               "audio/ogg": ".ogg", "audio/opus": ".opus", "audio/mp4": ".m4a",
               "audio/aac": ".aac", "audio/x-m4a": ".m4a", "audio/wav": ".wav"}

    def _fetch_to(self, endpoint: str, track_id: str, dest_base: str, suffix: Optional[str]) -> str:
        if self.unavailable_reason():
            raise SubsonicError(self.unavailable_reason())
        query = self.auth_params() + [("id", str(track_id))]
        r = None
        try:
            r = self._session.get(f"{self.url}/rest/{endpoint}", params=query, timeout=60, stream=True)
            r.raise_for_status()
        except Exception as exc:
            _close_quietly(r)
            # Never log the query: it carries the token and salt.
            raise SubsonicError(_t("Subsonic '{}' failed: {}", endpoint, type(exc).__name__)) from None
        try:
            return self._write_response(r, endpoint, dest_base, suffix)
        finally:
            # A streamed answer left open holds a pooled connection (F3A-13).
            _close_quietly(r)

    def _write_response(self, r, endpoint: str, dest_base: str, suffix: Optional[str]) -> str:
        ctype = str((getattr(r, "headers", None) or {}).get("Content-Type") or "").split(";")[0].strip().lower()
        if ctype in ("application/json", "text/xml", "application/xml", "application/xhtml+xml") \
                or ctype.startswith("text/"):
            # An HTML page (a login proxy, an error page with 200) is no audio (P-7).
            # A Subsonic error answer (e.g. the user has no download permission).
            raise SubsonicError(_t("Subsonic '{}' refused the download", endpoint))
        # The suffix comes from the server: only a short alphanumeric one may reach a file name.
        suf = re.sub(r"[^a-z0-9]", "", str(suffix or "").lower())[:5]
        ext = ("." + suf) if suf else self._CT_EXT.get(ctype, ".audio")
        path, got = dest_base + ext, 0
        with open(path, "wb") as fh:
            it = getattr(r, "iter_content", None)
            if callable(it):
                for chunk in it(chunk_size=256 * 1024):
                    if chunk:
                        fh.write(chunk)
                        got += len(chunk)
            else:
                got = fh.write(r.content or b"")
        head = getattr(r, "headers", None) or {}
        size = str(head.get("Content-Length") or "")
        if size.isdigit() and got < int(size) and not head.get("Content-Encoding"):
            # Not every urllib3 says so by itself: half a song was kept as a good download.
            raise ConnectionError(f"connection closed: {got} of {size} bytes")
        return path

    def _download_file(self, track: dict, dest_base: str) -> str:
        """The original file (`download`); if the server refuses it (no
        download permission), the transcoded `stream` instead."""
        tid = track.get("id")
        try:
            return self._fetch_to("download", tid, dest_base, track.get("_suffix"))
        except SubsonicError as exc:
            logger.info("Subsonic download refused (%s); using stream", exc)
            return self._fetch_to("stream", tid, dest_base, None)

    def context_tracks(self, context_uri: str) -> List[dict]:
        parts = str(context_uri or "").split(":")
        if len(parts) < 3:
            return []
        kind, cid = parts[1], ":".join(parts[2:])
        if kind == "playlist":
            return self._playlist_songs(cid)
        if kind == "album":
            return self.album_tracks(cid, limit=None).get("items") or []
        return []

    def scrobble(self, track_id: str, *, submission: bool) -> bool:
        try:
            params = {"id": track_id, "submission": "true" if submission else "false"}
            if submission:
                params["time"] = int(time.time() * 1000)
            self._call("scrobble", params)
            return True
        except SubsonicError as exc:
            logger.warning("%s: the play could not be registered on the server (%s)", self.name, exc)
            return False

    def _scrobble_due(self) -> bool:
        if self._scrobble_done or not self._scrobble_id:
            return False
        dur = self._scrobble_dur_ms
        threshold = min(self.SCROBBLE_MIN_MS, dur // 2) if dur else self.SCROBBLE_MIN_MS
        return self._scrobble_max_ms >= max(1, threshold)

    def on_playback_state(self, track, position_ms, duration_ms, is_playing) -> None:
        # Several threads poll get_playback(): the decision is taken under a lock
        # (state updated BEFORE the network call) and the calls go out after it,
        # so a track change is not scrobbled twice (F3A-7).
        def _int(v, default=0):
            try:
                return int(v or 0)
            except (TypeError, ValueError, OverflowError):
                return default
        tid = (track or {}).get("id")
        sends = []          # (track id, submission, is the final "due" scrobble)
        lock = self.__dict__.setdefault("_scrobble_lock", threading.Lock())
        with lock:
            if tid != self._scrobble_id:
                # Track changed (or playback stopped): submit the previous one if it
                # was played enough, then announce the new one as "now playing".
                if self._scrobble_due():
                    sends.append((self._scrobble_id, True, False))
                self._scrobble_id = tid
                self._scrobble_max_ms = 0
                self._scrobble_dur_ms = _int(duration_ms)
                self._scrobble_done = False
                if tid:
                    sends.append((tid, False, False))
            elif tid and is_playing:
                # Paused, a position past half of the song (a session restored there, a seek) is no play.
                pos = _int(position_ms)
                if pos < 5000 and self._scrobble_max_ms >= 30000 and self._scrobble_max_ms - pos > 25000:
                    # The same song again (repeat one, twice in a row in the list): a new
                    # play, scrobbled again like any other (P-4).
                    if self._scrobble_due():
                        sends.append((tid, True, False))
                    self._scrobble_max_ms = 0
                    self._scrobble_done = False
                    sends.append((tid, False, False))
                self._scrobble_dur_ms = _int(duration_ms) or self._scrobble_dur_ms or 0
                self._scrobble_max_ms = max(self._scrobble_max_ms, pos)
                if self._scrobble_due() and time.monotonic() >= self._scrobble_retry_at:
                    self._scrobble_done = True      # claimed: no other thread sends it
                    sends.append((tid, True, True))
        for sid, submission, final in sends:
            ok = self.scrobble(sid, submission=submission)
            if final and not ok:
                with lock:
                    if self._scrobble_id == sid:
                        self._scrobble_done = False     # retried later, or when the song changes
                        self._scrobble_retry_at = time.monotonic() + self.SCROBBLE_RETRY_S
