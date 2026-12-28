"""YouTube Music provider: anonymous ``ytmusicapi`` + ``mpv``/``yt-dlp`` audio.

No account and no credentials: search and *public* playlists come from
``ytmusicapi.YTMusic()`` without authentication, and audio is played by mpv,
which resolves ``https://music.youtube.com/watch?v=<id>`` through its yt-dlp
hook. There is no account, so likes (Liked Songs), saved albums, followed
artists, your own playlists and the play history live in the **local
library** (``local_library_ytmusic.json``, see :mod:`spt_tui.library.local_library`).
Public playlists are followed with ``f`` or **Import Playlists** (a
``music.youtube.com/playlist?list=...`` URL or id) and stored as
``ytmusic_playlists`` in ``spt_config.json``.

When something disappears upstream (a video removed or made private, an album
gone, a playlist turned private, no network) nothing saved is deleted: it is
marked unavailable, shown as such, and skipped with a notice when playing.

Optional dependencies: ``pip install "spt-tui[ytmusic]"`` for ytmusicapi
and yt-dlp, plus the ``mpv`` binary. Anything missing disables the provider
(or just its playback) with a clear message instead of a crash.
"""

from __future__ import annotations

import importlib.util
import os
import re
import shutil
import sys
import threading
from typing import Callable, Dict, List, Optional
from urllib.parse import parse_qs, urlparse

from .. import config
from ..config import logger
from ..library.local_library import LocalLibrary, atomic_write_json, shared_library
from .base import ProviderUnsupported, Capabilities, ProviderError, make_page
from .local_store import LocalLibraryMixin
from .mpv_backed import MpvBackedProvider
from ..i18n import t as _t

WATCH_URL = "https://music.youtube.com/watch?v={}"


def _import_ytmusicapi():
    try:
        import ytmusicapi  # type: ignore
        return ytmusicapi
    except Exception:
        return None


def parse_playlist_id(raw: str) -> Optional[str]:
    """Playlist id from a YouTube (Music) URL, a ``ytmusic:playlist:`` URI or a
    bare id."""
    s = (raw or "").strip()
    if not s:
        return None
    if s.startswith("ytmusic:playlist:"):
        return s.split(":", 2)[2] or None
    if "://" in s or s.startswith(("music.youtube.com", "www.youtube.com", "youtube.com")):
        q = parse_qs(urlparse(s if "://" in s else "https://" + s).query)
        return (q.get("list") or [None])[0]
    return s


TOPIC_SUFFIX = " - Topic"


def clean_artist_name(name: str) -> str:
    """YouTube's auto-generated artist channels are named "<Artist> - Topic"."""
    n = (name or "").strip()
    return n[: -len(TOPIC_SUFFIX)].strip() if n.endswith(TOPIC_SUFFIX) else n


def split_channel_upload(title: str, artists: List[dict], video_type: Optional[str]):
    """A user upload (``MUSIC_VIDEO_TYPE_UGC``) is attributed to the uploading
    channel, and its title usually carries the real artist:
    ``"JOJI - I Don't Feel Like ..."`` by channel ``2Restarted``. Return the
    cleaned ``(title, artists)``: the artist from the title, the channel
    dropped. Songs and official videos are left alone."""
    if video_type != "MUSIC_VIDEO_TYPE_UGC" or " - " not in (title or ""):
        return title, artists
    left, right = title.split(" - ", 1)
    left = left.strip().strip("[]() ").strip()   # "[ Joji ] - Song" -> "Joji"
    if not left or not right.strip():
        return title, artists
    return right.strip(), [{"name": left, "id": None, "uri": None}]



def _is_network_error(exc: BaseException) -> bool:
    """Timeouts, dropped connections, DNS: the item itself may be fine."""
    try:
        import requests
        if isinstance(exc, requests.exceptions.HTTPError):
            # The server answered: not a network error. (RequestException is
            # an OSError, so without this the line below said "network" for
            # every HTTP error, a 404 included; 429/5xx: _is_transient_http.)
            return False
        if isinstance(exc, requests.exceptions.RequestException):
            return True
    except ImportError:
        pass
    return isinstance(exc, (OSError, TimeoutError))

def _is_transient_http(exc: BaseException) -> bool:
    """A 429 / 5xx from YouTube (requests' HTTPError, or ytmusicapi's
    "Server returned HTTP 503: ..."): the server is busy, the item may be
    fine. It used to mark albums/playlists "unavailable" (C17b)."""
    code = getattr(getattr(exc, "response", None), "status_code", None)
    if not isinstance(code, int):
        m = re.search(r"\bHTTP (\d{3})\b", str(exc) or "")
        code = int(m.group(1)) if m else None
    return isinstance(code, int) and (code == 429 or 500 <= code <= 599)


def _says_nothing_of_item(exc: BaseException) -> bool:
    """400/403 from YouTube (anti-bot check, consent) or a parse error inside
    ytmusicapi after YouTube changed its format: the item may well exist."""
    if isinstance(exc, (KeyError, IndexError, TypeError, AttributeError)):
        return True
    code = getattr(getattr(exc, "response", None), "status_code", None)
    if not isinstance(code, int):
        m = re.search(r"\bHTTP (?:Error )?(\d{3})\b", str(exc) or "")
        code = int(m.group(1)) if m else None
    return code in (400, 401, 403)


# Tag caches of one session (C17a: they only grew; a cover is hundreds of KB).
TAG_CACHE_CAPS = {"_tag_covers": 32, "_tag_albums": 64, "_tag_itunes": 128}


def _tag_cache_put(owner, name: str, key, value) -> None:
    """Store in one of the tag caches, dropping the oldest entries over its cap."""
    cache = owner.__dict__.setdefault(name, {})
    cache.pop(key, None)
    cache[key] = value
    cap = TAG_CACHE_CAPS.get(name, 64)
    while len(cache) > cap:
        cache.pop(next(iter(cache)))


def _default_resolver():
    try:
        import importlib.util
        if importlib.util.find_spec("yt_dlp") is None:
            return None
        from ..playback.stream_cache import StreamResolver
        return StreamResolver()
    except Exception:
        logger.exception("ytmusic: stream resolver unavailable")
        return None


class YTMusicProvider(LocalLibraryMixin, MpvBackedProvider):
    name = "ytmusic"
    display_name = "YouTube Music"
    MPV_ARGS = ("--ytdl=yes", "--ytdl-format=bestaudio/best")

    def __init__(self, *, client=None, player=None, library: Optional[LocalLibrary] = None,
                 module_loader: Callable = _import_ytmusicapi,
                 which: Callable[[str], Optional[str]] = shutil.which,
                 stream_resolver="auto", offline="auto", downloader=None):
        super().__init__(player=player)
        # Offline copies: "auto" = the default store under CACHE_DIR/offline/ytmusic
        # (only if yt_dlp can be imported, or a downloader is injected); None disables.
        self._downloader = downloader
        if offline == "auto":
            offline = None
            if downloader is not None or importlib.util.find_spec("yt_dlp") is not None:
                # Shared: another YouTube Music instance (unified search, a
                # Send to Navidrome job) must not keep a second index (offline.shared_store).
                from ..library.offline import shared_store
                offline = shared_store(self.name, tag_files=True)
        self.offline = offline
        # Direct stream URLs resolved ahead so skipping is near-instant (see mpv_backed.py).
        # "auto": only with the real mpv player and the yt_dlp module; None disables it.
        if stream_resolver == "auto":
            stream_resolver = _default_resolver() if player is None else None
        self._resolver = stream_resolver
        self._which = which
        self._module = None
        self._client = client
        if client is None:
            self._module = module_loader()
        self._client_lock = threading.Lock()
        # Shared with any other instance of this provider (local_library.shared_library).
        self.library = library if library is not None else shared_library(self.name)
        self._albums_seen: dict = {}
        self._artists_seen: dict = {}

    # ------------------------------------------------------------------ #
    # Availability / capabilities
    # ------------------------------------------------------------------ #
    def unavailable_reason(self) -> Optional[str]:
        if self._client is None and self._module is None:
            if getattr(sys, "frozen", False):
                # The installer does not ship it (spt_tui/privacy/consent.py): Settings fetches it.
                return _t("ytmusicapi is not installed: Settings › Downloads & files › yt-dlp › "
                          "«Install or update yt-dlp and ytmusicapi now».")
            return _t("the optional 'ytmusicapi' package is not installed "
                      "(pip install \"spt-tui[ytmusic]\").")      # shown to the user (F3A-14)
        return None

    def playback_unavailable_reason(self) -> Optional[str]:
        reason = super().playback_unavailable_reason()
        if reason:
            return reason
        from ..privacy import consent
        if not consent.accepted(consent.YTMUSIC):
            return str(consent.ConsentRequired(consent.YTMUSIC))
        missing = self._streaming_unavailable_reason()
        if missing and not (self.offline is not None and self.offline.ids()):
            return missing
        return None

    def _streaming_unavailable_reason(self) -> Optional[str]:
        # The offline copies are plain files: mpv plays them without yt-dlp.
        if not self._which("yt-dlp"):
            return _t("yt-dlp was not found on PATH (pip install \"spt-tui[ytmusic]\" or install yt-dlp).")
        return None

    @property
    def capabilities(self) -> Capabilities:
        # Likes and playlists work through the local library (no account).
        return self._playback_caps(Capabilities(
            can_like=True, can_edit_playlists=True, can_podcasts=False, local_library=True,
            can_import_from_spotify=True, can_artist_top_tracks=True, can_related_artists=True,
            can_radio=True, can_download=self.offline is not None,
            playlist_visibility=False))

    def _yt(self):
        # Third-party tool: only after the user accepted its notice (spt_tui/privacy/consent.py).
        from ..privacy import consent
        if not consent.accepted(consent.YTMUSIC):
            raise ProviderError(str(consent.ConsentRequired(consent.YTMUSIC)))
        with self._client_lock:
            if self._client is None:
                if self._module is None:
                    raise ProviderError(self.unavailable_reason())
                self._client = self._module.YTMusic()
            return self._client

    # ------------------------------------------------------------------ #
    # Mapping
    # ------------------------------------------------------------------ #
    @staticmethod
    def _artists(raw) -> List[dict]:
        out = []
        for a in raw or []:
            if isinstance(a, dict) and a.get("name"):
                aid = a.get("id")
                out.append({"name": clean_artist_name(a["name"]), "id": aid,
                            "uri": f"ytmusic:artist:{aid}" if aid else None})
        return out

    def _map_song(self, s: dict, album: Optional[dict] = None) -> Optional[dict]:
        vid = (s or {}).get("videoId")
        if not vid:
            return None
        alb = s.get("album") or album or {}
        if isinstance(alb, str):
            # get_album() returns the track's album as a plain name string.
            alb = {"name": alb, "id": (album or {}).get("id")}
        dur = s.get("duration_seconds")
        if dur is None and isinstance(s.get("duration"), str):
            dur = 0
            for part in s["duration"].split(":"):
                try:
                    dur = dur * 60 + int(part)
                except ValueError:
                    dur = 0
                    break
        title, artists = split_channel_upload(s.get("title") or "(no title)",
                                              self._artists(s.get("artists")), s.get("videoType"))
        t = {"id": vid, "uri": f"ytmusic:track:{vid}", "type": "track",
             "name": title,
             "artists": artists,
             "album": {"name": (alb or {}).get("name") or (alb or {}).get("title") or "",
                       "id": (alb or {}).get("id") or (alb or {}).get("browseId"),
                       "images": self._track_images(s.get("thumbnails"))},
             "duration_ms": int(dur or 0) * 1000}
        if s.get("isAvailable") is False:
            t["_unavailable"] = _t("not available")
        return self._remember(t)

    def _map_album(self, a: dict, artist: Optional[dict] = None) -> dict:
        bid = a.get("browseId") or a.get("id")
        artists = self._artists(a.get("artists"))
        if not artists and artist:
            # get_artist()'s album/single lists carry no artist: it is the
            # artist whose page this is.
            artists = [artist]
        out = {"id": bid, "uri": f"ytmusic:album:{bid}", "type": "album",
               "name": a.get("title") or "(no title)", "artists": artists,
               "release_date": str(a.get("year") or ""), "images": []}
        if bid:
            self._albums_seen[bid] = out
        return out

    def _map_artist(self, a: dict) -> dict:
        aid = a.get("browseId") or a.get("channelId") or a.get("id")
        out = {"id": aid, "uri": f"ytmusic:artist:{aid}", "type": "artist",
               "name": clean_artist_name(a.get("artist") or a.get("title") or a.get("name") or "(no name)"),
               "genres": [], "images": []}
        if aid:
            self._artists_seen[aid] = out
        return out

    @staticmethod
    def _map_playlist(p: dict) -> dict:
        pid = p.get("playlistId") or p.get("id") or p.get("browseId")
        if isinstance(pid, str) and pid.startswith("VL"):
            pid = pid[2:]
        author = p.get("author")
        if isinstance(author, list):
            author = ", ".join(a.get("name", "") for a in author if isinstance(a, dict))
        elif isinstance(author, dict):
            author = author.get("name")
        n = p.get("trackCount") or p.get("itemCount") or 0
        try:
            n = int(str(n).split()[0].replace(",", ""))
        except (TypeError, ValueError, IndexError):        # " ": no word at all
            n = 0
        return {"id": pid, "uri": f"ytmusic:playlist:{pid}", "type": "playlist",
                "name": p.get("title") or p.get("name") or "(no name)",
                "owner": {"id": None, "display_name": author or ""},
                "tracks": {"total": n}, "items": {"total": n}, "images": []}

    # ------------------------------------------------------------------ #
    # Search and catalogue
    # ------------------------------------------------------------------ #
    _FILTERS = {"track": "songs", "album": "albums", "artist": "artists",
                "playlist": "community_playlists"}

    def search(self, query: str, kind: str = "track", limit: int = 10, offset: int = 0) -> dict:
        flt = self._FILTERS.get(kind)
        if not flt:
            return make_page([])
        limit, offset = int(limit or 10), int(offset or 0)
        try:
            raw = self._yt().search(query or "", filter=flt, limit=offset + limit + 1) or []      # +1: is there a next page?
        except ProviderError:
            raise
        except Exception as exc:
            raise ProviderError(_t("YouTube Music search failed: {}", type(exc).__name__)) from exc
        mapper = {"track": self._map_song, "album": self._map_album,
                  "artist": self._map_artist, "playlist": self._map_playlist}[kind]
        rows = [r for r in raw if isinstance(r, dict)]
        if kind == "track":
            # filter="songs" should only return songs; keep it strict anyway so
            # a video never shows up as a song.
            rows = [r for r in rows if r.get("resultType", "song") == "song"]
        items = [x for x in (mapper(r) for r in rows) if x]
        return make_page(items, offset=offset, limit=limit)

    def import_search(self, query: str, kind: str = "track", *, lax: bool = False) -> List[dict]:
        """Candidates for the Spotify import. Strict: the songs filter. Lax
        (second chance for tracks): no filter, keeping songs and videos.
        Errors propagate (the importer retries and never caches them).
        Track candidates carry ``_match_kind`` (song / official_video /
        upload) so a near-tie goes to the official song."""
        if kind == "track" and lax:
            raw = self._yt().search(query or "", limit=20) or []
            rows = [r for r in raw if isinstance(r, dict) and r.get("videoId")
                    and r.get("resultType") in ("song", "video")]
            return [x for x in (self._import_candidate(r) for r in rows) if x]
        flt = self._FILTERS.get(kind)
        if not flt:
            return []
        raw = self._yt().search(query or "", filter=flt, limit=10) or []
        rows = [r for r in raw if isinstance(r, dict)]
        if kind == "track":
            return [x for x in (self._import_candidate(r) for r in rows) if x]
        mapper = {"album": self._map_album, "artist": self._map_artist}[kind]
        return [x for x in (mapper(r) for r in rows) if x]

    def _import_candidate(self, r: dict) -> Optional[dict]:
        t = self._map_song(r)
        if not t:
            return None
        vtype = str(r.get("videoType") or "")
        if r.get("resultType", "song") == "song" or vtype == "MUSIC_VIDEO_TYPE_ATV":
            kind = "song"
        elif vtype in ("MUSIC_VIDEO_TYPE_UGC", "MUSIC_VIDEO_TYPE_PODCAST_EPISODE"):
            kind = "upload"
        else:
            kind = "official_video"
        # A copy: _map_song's dict is also the remembered one (_known).
        return dict(t, _match_kind=kind)

    def track(self, track_id: str) -> dict:
        try:
            data = self._yt().get_song(track_id) or {}
        except Exception:
            logger.exception("ytmusic get_song failed")
            return {}
        vd = data.get("videoDetails") or {}
        if not vd.get("videoId"):
            return {}
        return self._map_song({"videoId": vd.get("videoId"), "title": vd.get("title"),
                               "artists": [{"name": vd.get("author"), "id": vd.get("channelId")}],
                               "duration_seconds": int(vd.get("lengthSeconds") or 0)}) or {}

    def fetch_track(self, track_id: str) -> dict:
        return self.track(track_id)

    def _remote(self, what: str, uri: str, fn):
        """Call ytmusicapi; on failure mark ``uri`` unavailable (never delete)
        and raise a ProviderError the UI can show. Success clears the mark."""
        try:
            out = fn()
        except ProviderError:
            raise
        except Exception as exc:
            # no network / a busy server says nothing about the item, nor does
            # YouTube's bot check (400/403) or ytmusicapi failing to parse a
            # changed page (KeyError, IndexError...): marking those flagged every
            # album opened as "(unavailable)" (P-6).
            if not (_is_network_error(exc) or _is_transient_http(exc) or _says_nothing_of_item(exc)):
                self.library.mark_unavailable(uri, type(exc).__name__)
            raise ProviderError(_t("Could not load the YouTube Music {} (unavailable or no network): {}", _t(what),
                                     type(exc).__name__)) from exc   # _t(what): «álbum», not «album»
        self.library.clear_unavailable(uri)
        return out

    PAGED_SNAPSHOT_TTL = 60.0

    def _paged_remote(self, what: str, uri: str, fn, offset) -> dict:
        """``_remote`` for the pages of an answer that comes whole (get_album,
        get_artist): offset 0 asks YouTube Music and keeps the answer; a later
        page reuses it for PAGED_SNAPSHOT_TTL s instead of downloading it again
        (an album of 120 songs was 3 get_album calls). Bounded to 8 answers."""
        import time as _time
        snaps = self.__dict__.setdefault("_paged_snaps", {})
        hit = snaps.get(uri)
        if int(offset or 0) > 0 and hit and _time.monotonic() - hit[0] < self.PAGED_SNAPSHOT_TTL:
            return hit[1]
        data = self._remote(what, uri, fn)
        snaps.pop(uri, None)
        snaps[uri] = (_time.monotonic(), data)
        while len(snaps) > 8:
            snaps.pop(next(iter(snaps)), None)
        return data

    def album_tracks(self, album_id: str, limit: int = 50, offset: int = 0) -> dict:
        data = self._paged_remote("album", f"ytmusic:album:{album_id}",
                                  lambda: self._yt().get_album(album_id) or {}, offset)
        alb = {"name": data.get("title"), "id": album_id}
        songs = [x for x in (self._map_song(t, alb) for t in data.get("tracks") or []) if x]
        return make_page(songs, offset=offset, limit=limit)

    def artist_albums(self, artist_id: str, album_type: Optional[str] = None,
                      limit: int = 50, offset: int = 0) -> dict:
        data = self._paged_remote("artist", f"ytmusic:artist:{artist_id}",
                                  lambda: self._yt().get_artist(artist_id) or {}, offset)
        me = {"name": clean_artist_name(data.get("name") or ""), "id": artist_id,
              "uri": f"ytmusic:artist:{artist_id}"} if data.get("name") else None
        key = "singles" if album_type and "single" in str(album_type) else "albums"
        # The full list, as the artist page shows (P-3): get_artist alone has ~10.
        return make_page(self._artist_releases(data, key, me), offset=offset, limit=limit)

    def _artist_data(self, artist_id: str) -> dict:
        return self._remote("artist", f"ytmusic:artist:{artist_id}",
                            lambda: self._yt().get_artist(artist_id) or {})

    def _artist_releases(self, data: dict, key: str, me: Optional[dict]) -> List[dict]:
        """Albums or singles of an artist page. get_artist() only carries the
        first ~10; when the section has a browseId + params, get_artist_albums
        gives the full list (falls back to the short one on any error)."""
        sec = data.get(key) or {}
        res = sec.get("results") or []
        if sec.get("browseId") and sec.get("params"):
            try:
                full = self._yt().get_artist_albums(sec["browseId"], sec["params"], limit=None) or []
                if full:
                    res = full
            except Exception as exc:
                logger.debug("ytmusic get_artist_albums failed: %s", type(exc).__name__)
        return [self._map_album(a, artist=me) for a in res if isinstance(a, dict)]

    def _map_related(self, a: dict) -> Optional[dict]:
        aid = a.get("browseId") or a.get("channelId") or a.get("id")
        if not aid:
            return None
        out = self._map_artist(a)
        if a.get("subscribers"):
            out["_info"] = _t("{} subscribers", a['subscribers'])
        return out

    def artist_top_tracks(self, artist_id, artist_name=None, limit=10):
        data = self._artist_data(artist_id)
        songs = (data.get("songs") or {}).get("results") or []
        return [x for x in (self._map_song(s) for s in songs if isinstance(s, dict)) if x][:int(limit or 10)]

    def related_artists(self, artist_id, artist_name=None, limit=20):
        data = self._artist_data(artist_id)
        rel = (data.get("related") or {}).get("results") or []
        return [x for x in (self._map_related(a) for a in rel if isinstance(a, dict)) if x][:int(limit or 20)]

    def artist_overview(self, artist_id, artist_name=None) -> dict:
        """One get_artist() call for the whole page (the generic version
        would make one per section)."""
        out = {"top_tracks": [], "albums": [], "singles": [], "related": [], "notes": []}
        try:
            data = self._artist_data(artist_id)
        except ProviderError as exc:
            out["notes"].append(str(exc))
            return out
        me = {"name": clean_artist_name(data.get("name") or artist_name or ""), "id": artist_id,
              "uri": f"ytmusic:artist:{artist_id}"} if (data.get("name") or artist_name) else None
        songs = (data.get("songs") or {}).get("results") or []
        out["top_tracks"] = [x for x in (self._map_song(s) for s in songs if isinstance(s, dict)) if x]
        out["albums"] = self._artist_releases(data, "albums", me)
        out["singles"] = self._artist_releases(data, "singles", me)
        rel = (data.get("related") or {}).get("results") or []
        out["related"] = [x for x in (self._map_related(a) for a in rel if isinstance(a, dict)) if x]
        if not out["top_tracks"]:
            out["notes"].append(_t("YouTube Music lists no top songs for this artist."))
        if not out["related"]:
            out["notes"].append(_t("YouTube Music lists no related artists for this artist."))
        return out

    # ------------------------------------------------------------------ #
    # Radio (get_watch_playlist: YouTube Music's own "Start radio")
    # ------------------------------------------------------------------ #
    def _watch_tracks(self, **kw) -> List[dict]:
        try:
            data = self._yt().get_watch_playlist(**kw) or {}
        except ProviderError:
            raise
        except Exception as exc:
            raise ProviderError(_t("YouTube Music radio failed: {}", type(exc).__name__)) from exc
        out = []
        for t in data.get("tracks") or []:
            if not isinstance(t, dict):
                continue
            t = dict(t)
            # Watch-playlist entries carry the duration as "length" ("3:05").
            if t.get("duration") is None and t.get("length"):
                t["duration"] = t["length"]
            m = self._map_song(t)
            if m:
                out.append(m)
        return out

    def radio(self, seed_kind, seed_id, *, seed=None, limit=50) -> dict:
        limit = int(limit or 50)
        notes: List[str] = []
        if seed_kind == "track":
            tracks = self._watch_tracks(videoId=seed_id, radio=True, limit=limit)
        elif seed_kind == "playlist":
            pid = str(seed_id)
            if pid.startswith("VL"):
                pid = pid[2:]
            local = self.local_playlist_entries(pid)
            if local is not None:
                # A local playlist has no YouTube id: radio from its first song.
                first = next((e.get("item") or e.get("track") for e in local
                              if (e.get("item") or e.get("track") or {}).get("id")), None)
                if not first:
                    raise ProviderUnsupported(_t("This playlist is empty: nothing to start a radio from."))
                notes.append(_t("Local playlist: radio based on its first song."))
                tracks = self._watch_tracks(videoId=first["id"], radio=True, limit=limit)
            else:
                tracks = self._watch_tracks(playlistId=pid, radio=True, limit=limit)
        elif seed_kind == "artist":
            data = self._artist_data(seed_id)
            rid = data.get("radioId")
            if rid:
                tracks = self._watch_tracks(playlistId=rid, limit=limit)
            else:
                songs = (data.get("songs") or {}).get("results") or []
                vid = next((x.get("videoId") for x in songs if isinstance(x, dict) and x.get("videoId")), None)
                if not vid:
                    raise ProviderUnsupported(_t("YouTube Music has no radio for this artist."))
                notes.append(_t("No artist radio on YouTube Music: based on their top song."))
                tracks = self._watch_tracks(videoId=vid, radio=True, limit=limit)
        else:
            raise ProviderUnsupported(_t("Radio starts from a track, an artist or a playlist."))
        return {"tracks": tracks[:limit], "notes": notes}

    def _get_playlist(self, playlist_id: str) -> dict:
        return self._remote("playlist", f"ytmusic:playlist:{playlist_id}",
                            lambda: self._yt().get_playlist(playlist_id, limit=None) or {})

    def playlist(self, playlist_id: str) -> dict:
        pid = parse_playlist_id(self._pid(playlist_id))
        if not pid:
            raise ProviderError(_t("Not a YouTube Music playlist id or URL."))
        if self.library.is_local_playlist(pid):
            pl = self.library.playlist(pid)
            if pl is None:
                raise ProviderError(_t("That local playlist no longer exists."))
            return self._local_playlist_dict(pl)
        data = self._get_playlist(pid)
        return self._map_playlist({**data, "playlistId": data.get("id") or pid})

    # ------------------------------------------------------------------ #
    # Local library hooks
    # ------------------------------------------------------------------ #
    def _resolve_meta(self, kind: str, item_id: str) -> Optional[dict]:
        if kind == "track":
            return self._lookup(f"ytmusic:track:{item_id}")
        if kind == "album":
            if item_id in self._albums_seen:
                return self._albums_seen[item_id]
            data = self._yt().get_album(item_id) or {}
            return {"id": item_id, "uri": f"ytmusic:album:{item_id}", "type": "album",
                    "name": data.get("title") or item_id, "artists": self._artists(data.get("artists")),
                    "release_date": str(data.get("year") or "")}
        if kind == "artist":
            if item_id in self._artists_seen:
                return self._artists_seen[item_id]
            data = self._yt().get_artist(item_id) or {}
            return {"id": item_id, "uri": f"ytmusic:artist:{item_id}", "type": "artist",
                    "name": clean_artist_name(data.get("name") or item_id)}
        return None

    @staticmethod
    def _saved_entries() -> List[dict]:
        cfg = config.LOCAL_CFG if isinstance(config.LOCAL_CFG, dict) else {}
        out = []
        for e in cfg.get("ytmusic_playlists") or []:
            if isinstance(e, str) and e:
                out.append({"id": e, "name": e})
            elif isinstance(e, dict) and e.get("id"):
                out.append({"id": e["id"], "name": e.get("name") or e["id"]})
        return out

    def _remote_playlists(self) -> List[dict]:
        return [{"id": e["id"], "uri": f"ytmusic:playlist:{e['id']}", "type": "playlist",
                 "name": e["name"], "owner": {"display_name": ""},
                 "tracks": {"total": 0}, "items": {"total": 0}}
                for e in self._saved_entries()]

    def _remote_playlist_ids(self) -> List[str]:
        return [e["id"] for e in self._saved_entries()]

    def _store_entries(self, entries: List[dict]) -> bool:
        """False (and nothing changed) when the configuration could not be written."""
        if not isinstance(config.LOCAL_CFG, dict):
            config.LOCAL_CFG = {}
        before = config.LOCAL_CFG.get("ytmusic_playlists")
        config.LOCAL_CFG["ytmusic_playlists"] = entries
        if config.save_local_config(config.LOCAL_CFG) is False:
            config.LOCAL_CFG["ytmusic_playlists"] = before or []
            return False
        return True

    def _follow_remote(self, playlist_id: str) -> bool:
        pid = parse_playlist_id(playlist_id)
        if not pid or self.library.is_local_playlist(pid):
            return False
        try:
            name = self.playlist(pid).get("name") or pid
        except ProviderError:
            logger.exception("ytmusic: could not read playlist %s", pid)
            return False
        entries = [e for e in self._saved_entries() if e["id"] != pid]
        entries.append({"id": pid, "name": name})
        return self._store_entries(entries)

    def follow_playlist(self, playlist_id: str) -> bool:
        return self._follow_remote(playlist_id)

    def _unfollow_remote(self, playlist_id: str) -> bool:
        """Forget a followed playlist (only the local reference goes)."""
        pid = parse_playlist_id(playlist_id)
        entries = self._saved_entries()
        kept = [e for e in entries if e["id"] != pid]
        if len(kept) == len(entries):
            return False
        return self._store_entries(kept)

    def _playlist_songs(self, playlist_id: str) -> List[dict]:
        pid = self._pid(playlist_id)
        local = self.local_playlist_entries(pid)
        if local is not None:
            return [e["track"] for e in local]
        data = self._get_playlist(pid)
        return [x for x in (self._map_song(t) for t in data.get("tracks") or []) if x]

    PLAYLIST_PAGES_TTL = 120.0

    def playlist_items(self, playlist_id, limit=100, offset=0, fields=None) -> dict:
        local = self.local_playlist_entries(playlist_id)
        if local is not None:
            return make_page(local, offset=offset, limit=limit)
        # get_playlist has no paging: download once for the first page and reuse
        # it for the next ones (as Subsonic does, P-14) instead of one full
        # download per page (F3A-6).
        import time as _time
        songs = None
        if int(offset or 0) > 0:
            c = getattr(self, "_pl_pages", None)
            if c and c[0] == playlist_id and (_time.monotonic() - c[1]) < self.PLAYLIST_PAGES_TTL:
                songs = c[2]
        if songs is None:
            songs = self._playlist_songs(playlist_id)
            self._pl_pages = (playlist_id, _time.monotonic(), songs)
        entries = [{"added_at": "", "item": t, "track": t} for t in songs]
        return make_page(entries, offset=offset, limit=limit)

    # ------------------------------------------------------------------ #
    # Playback (mpv + yt-dlp)
    # ------------------------------------------------------------------ #
    def stream_url(self, track: dict) -> str:
        from ..youtube import ytdlp_opts
        ytdlp_opts.warn_once(self._notice)      # no JavaScript runtime / yt-dlp-ejs: say it once
        vid = str(track.get("id"))
        return WATCH_URL.format(self._standins().get(vid, vid))

    # ------------------------------------------------------------------ #
    # Stand-ins: a video that is gone, played from another one with the same song
    # ------------------------------------------------------------------ #
    # The song stays as it is in the library and the lists; only what is streamed changes. A stand-in
    # is kept on disk once it really played, and dropped if it fails too.
    STANDINS_FILE = "yt_standins.json"
    STANDINS_MAX = 2000
    _standin_map: Optional[dict] = None
    _standin_tried: Optional[set] = None

    def _standins(self) -> dict:
        with self._meta_lock:
            if self._standin_map is None:
                import json
                try:
                    with open(os.path.join(config.CACHE_DIR, self.STANDINS_FILE), encoding="utf-8") as fh:
                        d = json.load(fh)
                    self._standin_map = {str(k): v for k, v in d.items() if isinstance(v, str)} if isinstance(d, dict) else {}
                except (OSError, ValueError):
                    self._standin_map = {}
            return self._standin_map

    def _save_standins(self) -> None:
        m = self._standins()
        with self._meta_lock:
            while len(m) > self.STANDINS_MAX:
                m.pop(next(iter(m)))
            data = dict(m)
        try:
            atomic_write_json(os.path.join(config.CACHE_DIR, self.STANDINS_FILE), data)
        except Exception:
            logger.exception("ytmusic: could not save the stand-in videos")

    def find_standin(self, track: dict) -> Optional[str]:
        """The id of another video with the same song (title, artist, length and version alike, as
        strict as an import), or None. Asks YouTube Music."""
        from ..spotify.spotify_import import ACCEPT, build_query, score_candidate
        artists = [a.get("name") for a in track.get("artists") or [] if isinstance(a, dict) and a.get("name")]
        src = {"id": track.get("id"), "name": track.get("_plain_name") or track.get("name") or "", "artists": artists,
               "album": (track.get("album") or {}).get("name") or "", "duration_ms": int(track.get("duration_ms") or 0)}
        if not src["name"] or not artists:
            return None
        best, best_s = None, 0.0
        for cand in self.import_search(build_query(src)):
            if not cand.get("id") or cand["id"] == src["id"]:
                continue
            sc = score_candidate(src, cand)
            if sc > best_s:
                best, best_s = cand["id"], sc
        return best if best_s >= ACCEPT else None

    def on_track_started(self, track: dict) -> None:
        super().on_track_started(track)
        if self._standin_tried and str((track or {}).get("id")) in self._standins():
            with self._meta_lock:
                self._standin_tried.discard(str(track["id"]))
            self._save_standins()

    def on_track_error(self, track: dict, reason: str) -> None:
        super().on_track_error(track, reason)
        vid = str((track or {}).get("id") or "")
        if not vid:
            return
        m = self._standins()
        with self._meta_lock:
            tried = self._standin_tried = self._standin_tried if self._standin_tried is not None else set()
            failed_too = m.pop(vid, None) is not None
            # Several in a row: the connection or yt-dlp, not the videos.
            if vid in tried or failed_too or len(self._fail_streak) >= self.FAIL_STREAK_LIMIT:
                return
            tried.add(vid)
        threading.Thread(target=self._play_standin, args=(dict(track),), daemon=True, name="spt-standin").start()

    def _play_standin(self, track: dict) -> None:
        """Worker: look for a stand-in and queue the song again right after the one playing now."""
        vid, name = str(track["id"]), track.get("name") or ""
        try:
            new = self.find_standin(track)
            if not new:
                return
            with self._meta_lock:
                if len(self._fail_streak) >= self.FAIL_STREAK_LIMIT:
                    return
            self._standins()[vid] = new
            if self.library is not None and track.get("uri"):
                self.library.clear_unavailable(track["uri"])
            self.add_to_queue(self._remember(track)["uri"])
            self._notice(_t("«{}» is gone from YouTube: another video of the same song plays next.", name))
        except Exception:
            self._standins().pop(vid, None)
            logger.info("ytmusic: no stand-in for %s", vid, exc_info=True)

    def _download_file(self, track: dict, dest_base: str) -> str:
        """Best audio of the video through yt-dlp (no re-encode: usually Opus
        in .webm, ~137 kbps, the most YouTube gives without an account).
        Only after the user accepted the downloads notice (spt_tui/privacy/consent.py)."""
        from ..privacy import consent
        if not consent.accepted(consent.YOUTUBE_DOWNLOADS):
            raise ProviderError(str(consent.ConsentRequired(consent.YOUTUBE_DOWNLOADS)))
        vid = str(track.get("id"))
        url = WATCH_URL.format(self._standins().get(vid, vid))      # the video that plays
        if self._downloader is not None:
            return self._downloader(url, dest_base)
        import glob
        from ..youtube import ytdlp_opts, ytdlp_update
        # JavaScript runtime always (ytdlp_opts); browser cookies only on a retry after «sign in».
        opts = ytdlp_opts.python_opts({"quiet": True, "no_warnings": True, "noplaylist": True,
                                       "format": "bestaudio/best", "outtmpl": dest_base + ".%(ext)s",
                                       "retries": 2, "socket_timeout": 20, "cachedir": False, "noprogress": True})

        with ytdlp_update.using_ytdlp() as yt_dlp:
            def attempt(extra: dict) -> dict:
                with yt_dlp.YoutubeDL({**opts, **extra}) as ydl:
                    return ydl.extract_info(url, download=True) or {}
            info = ytdlp_opts.with_cookie_retry(attempt, "ytmusic download")
        extra = {"duration_ms": int(round(float(info.get("duration") or 0) * 1000))}
        for d in info.get("requested_downloads") or []:
            fp = d.get("filepath")
            if fp and os.path.isfile(fp):
                return fp, extra
        found = [f for f in glob.glob(glob.escape(dest_base) + ".*") if not f.endswith(".part")]
        if not found:
            raise ProviderError(_t("yt-dlp finished without writing a file."))
        return found[0], extra

    # ------------------------------------------------------------------ #
    # Tag data for downloads (year, track number, cover…)
    # ------------------------------------------------------------------ #
    @staticmethod
    def _norm_title(t) -> str:
        import re as _re
        return _re.sub(r"[^0-9a-z\u00c0-\uffff]+", "", str(t or "").lower())

    cover_art_is_fallback = True

    def cover_art(self, track: dict, size: int = 800) -> Optional[bytes]:
        """Cover of a song that carries no image: the local library keeps only names and ids,
        so it is asked for by video id. None: the song brings its own (or it is not a song)."""
        from ..ui.cover_art import cover_url
        uri = str(track.get("uri") or "")
        if cover_url(track) or not uri.startswith("ytmusic:track:"):
            return None
        vid = uri.rsplit(":", 1)[-1]
        data = self._yt().get_watch_playlist(vid, limit=1) or {}
        first = (data.get("tracks") or [{}])[0]
        url = self._cover_url(first.get("thumbnail")) if first.get("videoId") == vid else ""
        return self._fetch_cover(url) if url else None

    def _track_images(self, thumbs) -> list:
        """Album images of a track from its thumbnails (cover art view)."""
        url = self._cover_url(thumbs)
        return [{"url": url, "width": 1200, "height": 1200}] if url else []

    @staticmethod
    def _cover_url(thumbs) -> str:
        """Largest thumbnail, asked at 1200 px (googleusercontent resizes by suffix)."""
        import re as _re
        best = max((t for t in thumbs or [] if isinstance(t, dict) and t.get("url")),
                   key=lambda t: int(t.get("width") or 0), default=None)
        if not best:
            return ""
        url = best["url"]
        return _re.sub(r"=w\d+-h\d+", "=w1200-h1200", url) if "googleusercontent.com" in url else url

    @staticmethod
    def _fetch_cover(url: str) -> bytes:
        from ..ui.cover_art import fetch_limited
        return fetch_limited(url, timeout=20.0)

    ITUNES_SEARCH = "https://itunes.apple.com/search"
    ITUNES_PAUSE_S = 900.0          # after a 403 / 429 from Apple: stop asking this long

    def _itunes_get(self, url: str, params: dict):
        """GET to Apple's public iTunes API. After it refuses (403 / 429: rate
        limit) nothing is asked for a while: every call raises at once (a
        RequestException, so the copy is retried later), instead of hammering it."""
        import time as _time
        import requests
        until = float(self.__dict__.get("_itunes_paused_until", 0.0) or 0.0)
        if _time.monotonic() < until:
            raise requests.ConnectionError("iTunes lookups paused after a refusal")
        r = requests.get(url, params=params, timeout=10)
        if getattr(r, "status_code", 200) in (403, 429):
            self.__dict__["_itunes_paused_until"] = _time.monotonic() + self.ITUNES_PAUSE_S
            logger.info("iTunes refused (%s): no genre / disc lookups for %d min",
                        r.status_code, int(self.ITUNES_PAUSE_S // 60))
        r.raise_for_status()
        return r

    def _genre_for(self, track: dict) -> str:
        """Genre of a song. YouTube Music does not give one, so ask Apple's public
        iTunes Search API (no key; it is sent the artist and title). Only an exact
        title + artist match counts. Best effort: any failure or no match -> "";
        turn it off with ``tag_genre_lookup: false`` in the local config."""
        cfg = config.LOCAL_CFG if isinstance(config.LOCAL_CFG, dict) else {}
        if cfg.get("tag_genre_lookup") is False:
            return ""
        arts = [a.get("name", "") if isinstance(a, dict) else str(a) for a in track.get("artists") or []]
        title = track.get("name") or ""
        if not title:
            return ""
        key = (self._norm_title(arts[0] if arts else ""), self._norm_title(title))
        cache = self.__dict__.setdefault("_tag_genres", {})
        if key in cache:
            return cache[key]
        genre = ""
        import requests
        try:
            r = self._itunes_get(self.ITUNES_SEARCH,
                             params={"term": f"{arts[0] if arts else ''} {title}".strip(),
                                     "media": "music", "entity": "song", "limit": 15})
            r.raise_for_status()
            want_t = self._norm_title(title)
            want_a = {self._norm_title(a) for a in arts if a}
            main_a = self._norm_title(arts[0]) if arts else ""
            by_artist: Dict[str, int] = {}
            results = (r.json() or {}).get("results") or []
            _tag_cache_put(self, "_tag_itunes", key, results)     # albums / discs (_disc_info)
            for it in results:
                g = str(it.get("primaryGenreName") or "").strip()
                got = self._norm_title(it.get("artistName"))
                if g and main_a and got == main_a:
                    by_artist[g] = by_artist.get(g, 0) + 1
                if self._norm_title(it.get("trackName")) != want_t:
                    continue
                # A result without artistName ("" is in every name) is no match (P-8).
                if want_a and (not got or not any(a and (a in got or got in a) for a in want_a)):
                    continue
                if g:
                    genre = g
                    break
            if not genre and by_artist:
                # The song itself is not in the results (iTunes often misses it): the genre
                # the same artist (exact name) has most there, if it shows at least twice.
                g, n = max(by_artist.items(), key=lambda kv: kv[1])
                if n >= 2:
                    genre = g
        except requests.exceptions.JSONDecodeError:
            # A 200 that is not JSON (maintenance page, captive portal) is no network
            # error: retrying it every session changes nothing (P-9).
            logger.debug("genre lookup for %r: the answer is not JSON", title)
            return ""
        except requests.RequestException:
            # Network trouble: let _tag_info fail so the copy stays at tag level 1 and the next
            # session retries (swallowing it marked the copy as fully tagged, without a genre).
            logger.debug("genre lookup failed for %r (network)", title)
            raise
        except Exception:
            logger.debug("genre lookup failed for %r", title, exc_info=True)
            return ""
        cache[key] = genre
        return genre

    ITUNES_LOOKUP = "https://itunes.apple.com/lookup"

    @classmethod
    def _norm_album(cls, t) -> str:
        """Album title for comparing catalogues: without "(Remastered 2009)",
        "[Deluxe]"… and punctuation."""
        import re as _re
        return cls._norm_title(_re.sub(r"\s*[\(\[][^\)\]]*[\)\]]", "", str(t or "")))

    def _itunes_discs(self, collection_id) -> List[int]:
        """Songs per disc of an iTunes album ([] if unknown). Cached."""
        cache = self.__dict__.setdefault("_tag_discs", {})
        if collection_id in cache:
            return cache[collection_id]
        r = self._itunes_get(self.ITUNES_LOOKUP,
                         params={"id": collection_id, "entity": "song", "limit": 200})
        r.raise_for_status()
        per: Dict[int, int] = {}
        for it in (r.json() or {}).get("results") or []:
            if it.get("wrapperType") == "track" and it.get("kind") == "song":
                d = int(it.get("discNumber") or 1)
                per[d] = per.get(d, 0) + 1
        sizes = [per.get(d, 0) for d in range(1, max(per) + 1)] if per else []
        if 0 in sizes:
            sizes = []                                  # a disc with nothing listed: do not guess
        # (The album's own trackCount can count songs it does not list, e.g. 29 for 28:
        # what is compared with YouTube Music is the songs listed.)
        cache[collection_id] = sizes
        return sizes

    def _disc_info(self, track: dict, album: dict, flat_no) -> dict:
        """Disc number of a song of a multi-disc album. YouTube Music numbers
        those albums straight through (1-30) and has no disc field, so the album
        is looked up in Apple's catalogue: the songs found for the genre (same
        artist, same title without "(Remastered…)", album of the same name) give
        its editions; one is accepted when it has exactly as many songs as
        YouTube Music's, and song n of the flat list becomes disc d, track n'
        (``disc_no``, ``disc_total``, ``track_no``, ``track_total`` per disc).
        No edition with that count: the disc and place of that very song (exact
        title) in another edition, without its number of discs. Nothing from the songs: an album search. Single-disc albums, no
        match or any failure -> {} (the flat numbers stay). Best effort, cached."""
        cfg = config.LOCAL_CFG if isinstance(config.LOCAL_CFG, dict) else {}
        if cfg.get("tag_genre_lookup") is False:
            return {}
        total = int(album.get("trackCount") or 0)
        want = self._norm_album(album.get("title"))
        try:
            flat = int(flat_no or 0)
        except (TypeError, ValueError):
            flat = 0
        if total < 2 or not want or not (0 < flat <= total):
            return {}

        def same_album(name: str) -> bool:
            got = self._norm_album(name)
            return bool(got) and (got == want or got.startswith(want) or want.startswith(got))

        def mapped(sizes: List[int]) -> dict:
            if len(sizes) < 2 or sum(sizes) != total:
                return {}
            n = flat
            for d, size in enumerate(sizes, 1):
                if n <= size:
                    return {"disc_no": d, "disc_total": len(sizes), "track_no": n, "track_total": size}
                n -= size
            return {}

        who0 = (album.get("artists") or [{}])[0]
        who0 = who0.get("name", "") if isinstance(who0, dict) else str(who0)
        # The album's artist is part of the key: "Greatest Hits" with 20 songs by
        # two artists is two albums (P-2).
        akey = (self._norm_title(who0), want, total)
        amap = self.__dict__.setdefault("_tag_disc_map", {})
        if amap.get(akey):
            return mapped(amap[akey])               # this album was matched already: same numbering
        import requests
        try:
            arts = [a.get("name", "") if isinstance(a, dict) else str(a) for a in track.get("artists") or []]
            main_a = self._norm_title(arts[0]) if arts else ""
            title = track.get("name") or ""
            key = (main_a, self._norm_title(title))
            want_t = self._norm_album(title)
            songs = [it for it in (self.__dict__.get("_tag_itunes") or {}).get(key) or []
                     if isinstance(it, dict) and it.get("collectionId")
                     and self._norm_album(it.get("trackName")) == want_t
                     and (not main_a or main_a in self._norm_title(it.get("artistName")))
                     and same_album(it.get("collectionName") or "")]
            if songs and all(int(it.get("discCount") or 1) <= 1 for it in songs):
                return {}                               # every edition found has one disc
            tried = []
            for it in songs:
                cid = it["collectionId"]
                if int(it.get("discCount") or 1) <= 1 or cid in tried or len(tried) >= 3:
                    continue
                tried.append(cid)
                sizes = self._itunes_discs(cid)
                got = mapped(sizes)
                if got:
                    amap[akey] = sizes
                    return got
            # Last resort: no edition maps the whole flat list onto discs. The disc of ONE
            # song taken from another edition would leave the album half with a disc and half
            # without (Navidrome splits it into "Disc 0" / "Disc 1": Joji, "Piss In The Wind"),
            # so no song of the album gets a disc and the flat numbers stay.
            if songs:
                return {}
            found = self.__dict__.setdefault("_tag_album_ids", {})
            if akey not in found:
                who = (album.get("artists") or [{}])[0]
                who = who.get("name", "") if isinstance(who, dict) else str(who)
                r = self._itunes_get(self.ITUNES_SEARCH,
                                 params={"term": f"{who} {album.get('title') or ''}".strip(),
                                         "media": "music", "entity": "album", "limit": 15})
                r.raise_for_status()
                found[akey] = next((x.get("collectionId") for x in (r.json() or {}).get("results") or []
                                    if int(x.get("trackCount") or 0) == total
                                    and same_album(x.get("collectionName") or "")), None)
            sizes = self._itunes_discs(found[akey]) if found[akey] else []
            got = mapped(sizes)
            if got:
                amap[akey] = sizes
            return got
        except requests.exceptions.JSONDecodeError:
            logger.debug("disc lookup for %r: the answer is not JSON", track.get("name"))
            return {}                               # P-9: not a network error
        except requests.RequestException:
            raise                                   # network / refused: _tag_info retries later
        except Exception:
            logger.debug("disc lookup failed for %r", track.get("name"), exc_info=True)
            return {}

    def _album_for_tags(self, album_id: str) -> dict:
        cache = self.__dict__.setdefault("_tag_albums", {})
        if album_id in cache:
            return cache[album_id]
        data = self._yt().get_album(album_id) or {}
        _tag_cache_put(self, "_tag_albums", album_id, data)
        return data

    def _tag_info(self, track: dict) -> dict:
        """Everything YouTube Music knows that goes into the file's tags:
        album id/year (from the watch panel if the stored track has no album
        id), track number/total, album artists, explicit flag, release type
        and the cover. Raises on network errors; {} if the track has no album."""
        import requests
        vid = track.get("id")
        alb = track.get("album") if isinstance(track.get("album"), dict) else {}
        album_id, year = alb.get("id"), None
        yt = self._yt()
        if not album_id:
            w = (yt.get_watch_playlist(vid, limit=1) or {}).get("tracks") or []
            first = w[0] if w else {}
            if first.get("videoId") == vid:
                album_id = (first.get("album") or {}).get("id")
                year = first.get("year")
        # Genre and disc come from Apple's catalogue: if it cannot be reached or
        # refuses (rate limit), the copy is still tagged with everything YouTube Music
        # gives, and marked to be retried (it used to drop the album data and cover too).
        incomplete = False
        try:
            genre = self._genre_for(track)
        except requests.RequestException:
            genre, incomplete = "", True
        out = {"comment": f"YouTube Music {vid}", "genre": genre}
        if incomplete:
            out["_incomplete"] = True
        if not album_id:
            return out
        data = self._album_for_tags(album_id)
        if not data:
            return out
        out.update({"album": data.get("title"), "year": data.get("year") or year,
                    "track_total": data.get("trackCount"),
                    "album_artists": [a.get("name") for a in data.get("artists") or [] if isinstance(a, dict)],
                    "release_type": data.get("type")})
        # The album lists the video/OMV ids, not always the audio id we have:
        # match by id, else by title (and duration when both are known).
        songs = [x for x in data.get("tracks") or [] if isinstance(x, dict)]
        want, dur = self._norm_title(track.get("name")), int(track.get("duration_ms") or 0) // 1000
        match = next((x for x in songs if x.get("videoId") == vid), None)
        if match is None:
            same = [x for x in songs if self._norm_title(x.get("title")) == want]
            if len(same) > 1 and dur:
                same = [x for x in same if abs(int(x.get("duration_seconds") or 0) - dur) <= 3]
            match = same[0] if len(same) == 1 else None
        if match is not None:
            out["track_no"] = match.get("trackNumber")
            if match.get("isExplicit") is not None:
                out["explicit"] = bool(match["isExplicit"])
        if out.get("track_no"):
            try:
                out.update(self._disc_info(track, data, out["track_no"]))
            except requests.RequestException:
                out["_incomplete"] = True
        url = self._cover_url(data.get("thumbnails"))
        if url:
            out["cover_url"] = url
            cache = self.__dict__.setdefault("_tag_covers", {})
            if url in cache:
                cover = cache[url]
            else:
                cover = self._fetch_cover(url)            # raises: retried next session
                _tag_cache_put(self, "_tag_covers", url, cover)
            if cover:
                out["cover"] = cover
        return {k: v for k, v in out.items() if v not in (None, "", [])}

    def context_tracks(self, context_uri: str) -> List[dict]:
        parts = str(context_uri or "").split(":", 2)
        if len(parts) < 3:
            return []
        kind, cid = parts[1], parts[2]
        if kind == "playlist":
            return self._playlist_songs(cid)
        if kind == "album":
            return self.album_tracks(cid, limit=None).get("items") or []
        return []
