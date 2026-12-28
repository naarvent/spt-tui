"""The few Subsonic calls Upload to Navidrome needs, independent of the active provider.

Imports into Navidrome (navidrome_import.py) run while YouTube Music is the
active provider, so they cannot use :class:`~spt_tui.providers.subsonic.SubsonicProvider`
(that one also owns an mpv player, caches and scrobbling). This is a small
client over the same API with the same token + salt login:

* ``startScan`` / ``getScanStatus`` (and :meth:`NavidromeAPI.wait_scan`),
* ``search3`` + :meth:`NavidromeAPI.find_song` (scored like Import from Spotify),
* ``createPlaylist`` / ``getPlaylist`` / ``updatePlaylist``,
* ``star`` (Liked songs, saved albums, followed artists).

The password is never logged: a failed request only says the endpoint and the
exception's type (the URL carries the token and salt).
"""
from __future__ import annotations

import hashlib
import re
import secrets
import time
from typing import Callable, Dict, List, Optional

from ..config import logger
from ..i18n import t as _t

API_VERSION = "1.16.1"
CLIENT_NAME = "spt-tui"


class NavidromeError(RuntimeError):
    """A Subsonic call failed (the text is safe to show). ``code``: the server's, when it answered."""
    code = None


_VID_RE = re.compile(r"YouTube Music ([A-Za-z0-9_-]{6,})")


def comment_vid(comment) -> str:
    """The YouTube Music video id our uploads write in the comment tag
    (``"YouTube Music <id>"``, providers/ytmusic.py ``_tag_info``), or ""."""
    m = _VID_RE.search(str(comment or ""))
    return m.group(1) if m else ""


def _int(v) -> int:
    try:
        return int(v or 0)
    except (TypeError, ValueError):
        return 0


def server_track(s: dict) -> dict:
    """A ``search3`` song as the Spotify-shaped dict ``score_candidate`` reads.
    Artists: OpenSubsonic's ``artists`` list when the server gives it; Navidrome's
    plain ``artist`` joins several with " • " ("Madvillain • Madlib • MF Doom"),
    which scored as ONE unknown artist and missed every song with guests."""
    arts = [a.get("name") for a in s.get("artists") or [] if isinstance(a, dict) and a.get("name")]
    if not arts:
        arts = [x.strip() for x in str(s.get("artist") or "").split(" • ") if x.strip()] or [""]
    sid = str(s.get("id") or "")
    return {"id": sid, "uri": f"subsonic:track:{sid}" if sid else "", "type": "track",
            "name": s.get("title") or "", "track_number": s.get("track"),
            "artists": [{"name": a} for a in arts],
            "album": {"name": s.get("album") or "", "id": s.get("albumId")},
            "duration_ms": _int(s.get("duration")) * 1000,
            "_path": s.get("path") or "", "_album_id": s.get("albumId"), "_artist_id": s.get("artistId"),
            "_vid": comment_vid(s.get("comment"))}


def _path_tail(path: str) -> str:
    """``Album/NN - Title.ext`` of a path: Navidrome reports its own folder for the
    artist (all the artists joined), so only the last two parts can be compared."""
    parts = [p for p in str(path or "").replace("\\", "/").split("/") if p]
    return "/".join(parts[-2:]).casefold()


class NavidromeAPI:
    def __init__(self, url: str, user: str, password: str, *, session=None, timeout: float = 20.0,
                 sleep: Callable[[float], None] = time.sleep, now: Callable[[], float] = time.monotonic):
        self.url = (url or "").rstrip("/")
        self.user = user or ""
        self._password = password or ""
        if session is None:
            import requests
            session = requests.Session()
        self.session = session
        self.timeout = timeout
        self._sleep = sleep
        self._now = now
        self._jwt: Optional[str] = None
        # B19: every song id the last song_index saw (also the ones without our comment), and
        # whether it listed the whole library (an index cut at INDEX_MAX proves nothing missing).
        self.last_index_ids: Optional[set] = None
        self.last_index_complete = False

    def _auth(self) -> list:
        salt = secrets.token_hex(6)
        token = hashlib.md5((self._password + salt).encode("utf-8")).hexdigest()
        return [("u", self.user), ("t", token), ("s", salt), ("v", API_VERSION), ("c", CLIENT_NAME), ("f", "json")]

    def call(self, endpoint: str, params=None) -> dict:
        extra = list(params.items()) if isinstance(params, dict) else list(params or [])
        try:
            r = self.session.get(f"{self.url}/rest/{endpoint}", params=self._auth() + extra, timeout=self.timeout)
            body = r.json()
        except Exception as exc:
            logger.debug("Navidrome %s failed: %s", endpoint, type(exc).__name__)
            raise NavidromeError(_t("Navidrome request '{}' failed: {}", endpoint, type(exc).__name__)) from None
        data = (body or {}).get("subsonic-response") if isinstance(body, dict) else None
        if not isinstance(data, dict):
            raise NavidromeError(_t("Navidrome request '{}' failed: {}", endpoint, "bad response"))
        if data.get("status") != "ok":
            err = data.get("error") or {}
            failure = NavidromeError(_t("Navidrome error {}: {}", err.get("code", "?"), err.get("message", "?")))
            failure.code = err.get("code", "?")
            raise failure
        return data

    # -- scanning ------------------------------------------------------- #
    def start_scan(self) -> bool:
        try:
            self.call("startScan")
            return True
        except NavidromeError:
            return False

    def scanning(self) -> Optional[bool]:
        """True while the server scans, False when idle, None if it cannot say."""
        try:
            st = self.call("getScanStatus").get("scanStatus") or {}
        except NavidromeError:
            return None
        return bool(st.get("scanning"))

    MAX_SILENT_POLLS = 3

    def wait_scan(self, *, should_stop: Callable[[], bool] = lambda: False, timeout: float = 900.0,
                  poll: float = 3.0, first_wait: float = 2.0) -> bool:
        """Wait until the scan that was just asked for ends. True when it ended
        (or the server does not report), False on timeout or stop."""
        self._sleep(first_wait)
        end = self._now() + timeout
        silent = 0
        while self._now() < end:
            if should_stop():
                return False
            state = self.scanning()
            if state is None:
                # One lost answer (a busy NAS) is not the end of the scan: the new songs would be
                # looked for too soon and left out of the playlists.
                silent += 1
                if silent >= self.MAX_SILENT_POLLS:
                    return True
            elif not state:
                return True
            else:
                silent = 0
            self._sleep(poll)
        return False

    # -- finding songs -------------------------------------------------- #
    def search_songs(self, query: str, count: int = 20) -> List[dict]:
        data = self.call("search3", {"query": query or "", "songCount": count, "albumCount": 0, "artistCount": 0})
        return [server_track(s) for s in ((data.get("searchResult3") or {}).get("song") or []) if isinstance(s, dict)]

    INDEX_PAGE = 500
    INDEX_MAX = 100000

    def song_index(self) -> Dict[str, dict]:
        """``{YouTube Music video id: server song}`` of the WHOLE library, from the
        comment our uploads carry (``search3`` with an empty query lists every song,
        a few hundred per request: ~1 s for 500 songs). One sweep replaces one
        search per song, and finds a song whatever its title or artists became.
        Empty when the server does not list with an empty query. Raises
        NavidromeError when the server fails."""
        out: Dict[str, dict] = {}
        ids: set = set()
        self.last_index_ids, self.last_index_complete = None, False
        off = 0
        complete = False
        while off < self.INDEX_MAX:
            data = self.call("search3", {"query": "", "songCount": self.INDEX_PAGE, "songOffset": off,
                                         "albumCount": 0, "artistCount": 0})
            page = [s for s in ((data.get("searchResult3") or {}).get("song") or []) if isinstance(s, dict)]
            before = len(ids)
            for s in page:
                c = server_track(s)
                if c["id"]:
                    ids.add(str(c["id"]))
                if c["_vid"] and c["id"]:
                    out.setdefault(c["_vid"], c)
            if not page:
                complete = True          # only an EMPTY page proves the end: a server may cap a page below INDEX_PAGE
                break
            if len(ids) == before:
                break                    # nothing new (a server that ignores songOffset): not the whole library
            off += len(page)
        self.last_index_ids, self.last_index_complete = ids, complete
        return out

    def find_song(self, src: dict, rel: str = "", vid: str = "") -> Optional[dict]:
        """The server's copy of ``src`` (``{"name", "artists": [names], "album",
        "duration_ms"}``), or None. In this order: the same YouTube Music video id
        in the comment (exact), the same ``Album/NN - Title.ext`` as the path we
        uploaded to, else the best ``score_candidate`` at or above ACCEPT (case,
        «feat.», «Remastered» and accents do not count; several artists do)."""
        from ..spotify.spotify_import import ACCEPT, clean_title_for_query, score_candidate
        title = clean_title_for_query(src.get("name") or "") or (src.get("name") or "")
        artist = (src.get("artists") or [""])[0] or ""
        seen: Dict[str, dict] = {}
        for q in (f"{title} {artist}".strip(), title):
            if not q:
                continue
            for c in self.search_songs(q):
                seen.setdefault(c["id"], c)
            if seen:
                break
        if vid:
            for c in seen.values():
                if c.get("_vid") == vid:
                    return c
        if rel:
            tail = _path_tail(rel)
            for c in seen.values():
                if c.get("_path") == rel or (tail and _path_tail(c.get("_path") or "") == tail):
                    return c
        best, best_s = None, 0.0
        for c in seen.values():
            # Another video id (the same song matched to another YouTube upload) still counts if it scores.
            s = score_candidate(src, c)
            if s > best_s:
                best, best_s = c, s
        return best if best is not None and best_s >= ACCEPT else None

    def find_artist(self, name: str) -> Optional[str]:
        from ..spotify.spotify_import import normalize_artist
        data = self.call("search3", {"query": name or "", "songCount": 0, "albumCount": 0, "artistCount": 10})
        want = normalize_artist(name)
        for a in (data.get("searchResult3") or {}).get("artist") or []:
            if isinstance(a, dict) and normalize_artist(a.get("name") or "") == want and a.get("id"):
                return str(a["id"])
        return None

    # -- playlists and stars -------------------------------------------- #
    NATIVE_PAGE = 1000

    def _native_get(self, path: str, params: dict):
        """GET on Navidrome's own API (``/api/...``, the web UI's), logging in once
        with the same user and password. Returns ``(json, headers)``; raises
        NavidromeError on anything else (another Subsonic server, refused login...)."""
        for attempt in (0, 1):
            try:
                if not self._jwt:
                    r = self.session.post(f"{self.url}/auth/login", timeout=self.timeout,
                                          json={"username": self.user, "password": self._password})
                    if r.status_code != 200:
                        raise NavidromeError(f"login {r.status_code}")
                    self._jwt = str((r.json() or {}).get("token") or "") or None
                    if not self._jwt:
                        raise NavidromeError("login without token")
                r = self.session.get(f"{self.url}{path}", params=params, timeout=self.timeout,
                                     headers={"x-nd-authorization": "Bearer " + self._jwt})
            except NavidromeError:
                raise
            except Exception as exc:
                raise NavidromeError(f"native API: {type(exc).__name__}") from None
            if r.status_code == 401 and attempt == 0:
                self._jwt = None             # expired token: log in again once
                continue
            if r.status_code != 200:
                raise NavidromeError(f"native API {r.status_code}")
            # Navidrome sends a fresh token on every answer.
            fresh = (getattr(r, "headers", None) or {}).get("x-nd-authorization") or ""
            if fresh.startswith("Bearer "):
                self._jwt = fresh[len("Bearer "):] or self._jwt
            try:
                return r.json(), (getattr(r, "headers", None) or {})
            except Exception:
                raise NavidromeError("native API: bad response") from None
        raise NavidromeError("native API: login refused")

    def _native_playlist_ids(self, playlist_id: str) -> List[str]:
        """B19 (2026-12-02): the songs of a playlist INCLUDING the «missing» ones
        (file gone from the library). Subsonic's getPlaylist hides those, though
        Navidrome keeps them and shows them again, same id, once the file is back:
        an import that trusted getPlaylist added each of them a second time."""
        out: List[str] = []
        start = 0
        while True:
            rows, headers = self._native_get(f"/api/playlist/{playlist_id}/tracks",
                                             {"_start": start, "_end": start + self.NATIVE_PAGE})
            if not isinstance(rows, list):
                raise NavidromeError("native API: bad response")
            out += [str(t.get("mediaFileId")) for t in rows if isinstance(t, dict) and t.get("mediaFileId")]
            try:
                total = int(headers.get("X-Total-Count") or headers.get("x-total-count") or 0)
            except (TypeError, ValueError):
                total = 0
            start += self.NATIVE_PAGE
            if len(rows) < self.NATIVE_PAGE or (total and start >= total):
                return out

    def playlist_song_ids(self, playlist_id: str) -> Optional[List[str]]:
        """The songs of a playlist (the missing ones too, when the server is
        Navidrome), or None when it no longer exists."""
        try:
            return self._native_playlist_ids(playlist_id)
        except NavidromeError as exc:
            logger.debug("Navidrome playlist %s: no native list (%s), using Subsonic", playlist_id, exc)
        try:
            data = self.call("getPlaylist", {"id": playlist_id})
        except NavidromeError as exc:
            if getattr(exc, "code", None) is None:
                raise               # no answer from the server: not the same as "deleted" (would duplicate it)
            return None
        pl = data.get("playlist")
        if not isinstance(pl, dict):
            return None
        return [str(e.get("id")) for e in pl.get("entry") or [] if isinstance(e, dict) and e.get("id")]

    def find_playlists(self, name: str) -> List[str]:
        """Ids of OUR server playlists called exactly ``name`` (listing order kept). Raises
        NavidromeError when they cannot be listed: "none" would create a second copy of the playlist.
        getPlaylists also lists other users' public playlists: those are skipped (they cannot be
        written to, and an import must never adopt someone else's playlist)."""
        pls = (self.call("getPlaylists").get("playlists") or {}).get("playlist") or []
        me = (self.user or "").lower()
        return [str(p["id"]) for p in pls if isinstance(p, dict) and p.get("id") and p.get("name") == name
                and not (me and p.get("owner") and str(p["owner"]).lower() != me)]

    def create_playlist(self, name: str, song_ids: List[str]) -> Optional[str]:
        # B11 (2026-11-27): the first BATCH songs create it, the rest go with
        # updatePlaylist (one GET with thousands of ids is refused by proxies).
        song_ids = list(song_ids or [])
        first, rest = song_ids[:self.BATCH], song_ids[self.BATCH:]
        data = self.call("createPlaylist", [("name", name)] + [("songId", i) for i in first])
        pl = data.get("playlist")
        pid: Optional[str] = str(pl["id"]) if isinstance(pl, dict) and pl.get("id") else None
        if pid is None:
            # Servers before API 1.14 answer with an empty body: the newest with that name.
            try:
                pls = (self.call("getPlaylists").get("playlists") or {}).get("playlist") or []
            except NavidromeError:
                return None
            same = [p for p in pls if isinstance(p, dict) and p.get("name") == name and p.get("id")]
            pid = str(same[-1]["id"]) if same else None
        if pid and rest:
            self.add_to_playlist(pid, rest)
        return pid

    BATCH = 200          # songs per updatePlaylist / star request (URL length)

    def add_to_playlist(self, playlist_id: str, song_ids: List[str]) -> None:
        for i in range(0, len(song_ids), self.BATCH):
            self.call("updatePlaylist", [("playlistId", playlist_id)]
                      + [("songIdToAdd", s) for s in song_ids[i:i + self.BATCH]])

    def star(self, *, songs: List[str] = (), albums: List[str] = (), artists: List[str] = ()) -> None:
        items = [("id", s) for s in songs] + [("albumId", a) for a in albums] + [("artistId", a) for a in artists]
        for i in range(0, len(items), self.BATCH):
            self.call("star", items[i:i + self.BATCH])


def probe_server(url: str, *, session=None, timeout: float = 6.0) -> tuple:
    """Does ``url`` answer like a Subsonic / Navidrome server? Needs no password: a real server
    answers ``/rest/ping`` with a JSON ``subsonic-response`` (status ok, or failed for the missing
    login). Returns ``(kind, detail)``, kind one of ``"navidrome"``, ``"subsonic"`` (answers, not
    Navidrome), ``"other"`` (answers, but not Subsonic: a WebDAV / web server, the wrong port) and
    ``"unreachable"``. Never raises."""
    url = (url or "").strip().rstrip("/")
    if not url:
        return "other", "empty"
    try:
        if session is None:
            import requests
            session = requests
        r = session.get(url + "/rest/ping", params={"u": "spt", "p": "x", "v": API_VERSION, "c": CLIENT_NAME, "f": "json"},
                        timeout=timeout)
        try:
            data = (r.json() or {}).get("subsonic-response")
        except Exception:
            data = None
        if not isinstance(data, dict):
            return "other", f"HTTP {getattr(r, 'status_code', '?')}"
        return ("navidrome" if str(data.get("type") or "").lower() == "navidrome" else "subsonic"), str(data.get("serverVersion") or "")
    except Exception as exc:
        return "unreachable", type(exc).__name__
