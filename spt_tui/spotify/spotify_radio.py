"""The Spotify radio when Spotify gives no recommendations, without other services' streams.

Spotify's Developer Policy (III.5) does not allow a Spotify app "integrated with streams or
content from another service", so the Spotify radio no longer asks YouTube Music for its songs
(2026-12-02). In this order (``SpotifyProvider.radio``):

1. Spotify's own ``/recommendations`` (apps that still have them);
2. :class:`LastfmRadio`, only when the user turned it on and accepted its notice
   (``consent.LASTFM_RADIO``) and has a Last.fm API key: Last.fm's *similar tracks* (metadata,
   with the user's own key), each one found again in Spotify by search and played from Spotify;
3. :class:`SpotifyOnlyRadio`: Spotify's own data only. Development-mode apps lost
   recommendations, related artists and artist top tracks, so it is built from what is left:
   the seed artists' albums and singles, Spotify's search for the artist and for their genres,
   and top tracks / related artists where the app still has them. Fewer surprises than a real
   radio, but nothing from another service.
"""
from __future__ import annotations

import random
from typing import Callable, Dict, List, Optional

from ..config import logger
from ..i18n import t as _t
from ..providers.base import ProviderError, ProviderUnsupported

ALBUMS_PER_ARTIST = 4        # albums / singles read per seed artist
TRACKS_PER_ALBUM = 20
GENRES_PER_ARTIST = 2
SEARCH_PAGE = 10             # development-mode apps get at most 10 search results per request
MAX_PER_ARTIST_SHARE = 0.5   # at most half of the radio from one artist


def _norm(s: str) -> str:
    from .spotify_import import normalize_title
    return normalize_title(s or "")


def _key(t: dict) -> tuple:
    first = ((t.get("artists") or [{}])[0] or {}).get("name", "")
    return (_norm(t.get("name") or ""), _norm(first))


def _artist_ids(t: dict) -> List[str]:
    return [a["id"] for a in (t.get("artists") or []) if isinstance(a, dict) and a.get("id")]


class SpotifyOnlyRadio:
    """A radio from Spotify's own data. ``provider`` is a ``SpotifyProvider``."""

    def __init__(self, provider, *, rng: Optional[random.Random] = None):
        self.p = provider
        self.rng = rng or random.Random()
        self._limited: Optional[Exception] = None     # the first 429: no more requests after it

    # -- sources ------------------------------------------------------------ #
    def _sp(self):
        return self.p.ensure()

    def _safe(self, what: str, fn, default):
        if self._limited is not None:
            return default
        try:
            return fn()
        except ProviderUnsupported:
            return default                  # retired for this app (top tracks, related artists)
        except Exception as exc:
            if getattr(exc, "http_status", None) == 429:
                self._limited = exc
            logger.info("spotify radio: %s failed (%s)", what, type(exc).__name__)
            return default

    def _albums_tracks(self, artist_id: str) -> List[dict]:
        sp = self._sp()
        page = self._safe("artist albums", lambda: sp.artist_albums(
            artist_id, include_groups="album,single", limit=20), {}) or {}
        albums = [a for a in page.get("items") or [] if isinstance(a, dict) and a.get("id")]
        if len(albums) > ALBUMS_PER_ARTIST:
            albums = albums[:2] + self.rng.sample(albums[2:], ALBUMS_PER_ARTIST - 2)
        out = []
        for alb in albums:
            items = (self._safe("album tracks", lambda a=alb: sp.album_tracks(a["id"], limit=TRACKS_PER_ALBUM), {})
                     or {}).get("items") or []
            for t in items:
                if isinstance(t, dict) and t.get("uri"):
                    t = dict(t)
                    # Simplified tracks have no album: the lists show it.
                    t.setdefault("album", {"id": alb.get("id"), "name": alb.get("name", ""),
                                           "images": alb.get("images") or []})
                    out.append(t)
        return out

    def _search(self, q: str, pages: int = 2, *, random_start: bool = False) -> List[dict]:
        sp = self._sp()
        out: List[dict] = []
        start = self.rng.randrange(0, 30) if random_start else 0
        for i in range(pages):
            res = self._safe("search", lambda o=start + i * SEARCH_PAGE: sp.search(
                q=q, type="track", limit=SEARCH_PAGE, offset=o), {}) or {}
            items = [t for t in ((res.get("tracks") or {}).get("items") or []) if isinstance(t, dict) and t.get("uri")]
            out += items
            if len(items) < SEARCH_PAGE:
                break
        return out

    def _artist(self, artist_id: str) -> dict:
        return self._safe("artist", lambda: self._sp().artist(artist_id), {}) or {}

    # -- the radio ---------------------------------------------------------- #
    def radio(self, seed_kind: str, seed: dict, *, limit: int = 50, on_progress=None) -> dict:
        """``seed``: a Spotify track (``track``) or artist (``artist``)."""
        limit = max(1, int(limit or 50))
        seed = seed if isinstance(seed, dict) else {}
        if seed_kind == "track":
            artist_ids = _artist_ids(seed)[:2]
            exclude = {seed.get("uri")}
        elif seed_kind == "artist":
            artist_ids = [seed.get("id")] if seed.get("id") else []
            exclude = set()
        else:
            raise ProviderUnsupported(_t("Radio starts from a track, an artist or a playlist."))
        if not artist_ids:
            raise ProviderUnsupported(_t("This song has no artist to build a radio from."))
        buckets: List[List[dict]] = []
        steps = len(artist_ids) * 3
        done = 0

        def tick() -> None:
            nonlocal done
            done += 1
            if on_progress is not None:
                try:
                    on_progress(min(done, steps), steps)
                except Exception:
                    logger.debug("radio progress callback failed", exc_info=True)
        for aid in artist_ids:
            art = self._artist(aid)
            name = art.get("name") or ""
            same = []
            same += self._safe("top tracks", lambda a=aid: self.p.artist_top_tracks(a, limit=10), []) or []
            same += self._albums_tracks(aid)
            self.rng.shuffle(same)
            buckets.append(same)
            tick()
            genre_tracks: List[dict] = []
            for g in (art.get("genres") or [])[:GENRES_PER_ARTIST]:
                genre_tracks += self._search(f'genre:"{g}"', pages=2, random_start=True)
            if name:
                genre_tracks += self._search(f'artist:"{name}"', pages=1)
            self.rng.shuffle(genre_tracks)
            buckets.append(genre_tracks)
            tick()
            related = self._safe("related artists", lambda a=aid: self.p.related_artists(a, limit=6), []) or []
            rel_tracks: List[dict] = []
            for r in related[:4]:
                rel_tracks += (self._safe("top tracks", lambda r=r: self.p.artist_top_tracks(r.get("id"), limit=5), [])
                               or [])
            buckets.append(rel_tracks)
            tick()
        tracks = self._mix(buckets, limit, exclude, main_artists=set(artist_ids))
        if not tracks:
            if self._limited is not None:
                if isinstance(self._limited, ProviderError):
                    raise self._limited
                raise ProviderError(_t("Spotify is limiting requests right now. Try again in a minute.")) \
                    from self._limited
            raise ProviderError(_t("Spotify returned nothing to build a radio from this seed."))
        # Short: it is shown on the status line next to «Radio ready: N songs».
        note = _t("From Spotify's own data: same artists, albums and genres.")
        return {"tracks": tracks, "notes": [note]}

    def _mix(self, buckets: List[List[dict]], limit: int, exclude: set, *, main_artists: set) -> List[dict]:
        """Round-robin over the sources; no duplicate (same id, or same title + first artist);
        at most MAX_PER_ARTIST_SHARE of the radio from one artist."""
        out: List[dict] = []
        seen_uri, seen_key = set(exclude), set()
        per_artist: Dict[str, int] = {}
        cap = max(3, int(limit * MAX_PER_ARTIST_SHARE))
        idx = [0] * len(buckets)
        while len(out) < limit and any(i < len(b) for i, b in zip(idx, buckets)):
            for bi, b in enumerate(buckets):
                while idx[bi] < len(b):
                    t = b[idx[bi]]
                    idx[bi] += 1
                    k = _key(t)
                    a = (_artist_ids(t) or [""])[0]
                    if t.get("uri") in seen_uri or k in seen_key or per_artist.get(a, 0) >= cap:
                        continue
                    seen_uri.add(t.get("uri"))
                    seen_key.add(k)
                    per_artist[a] = per_artist.get(a, 0) + 1
                    out.append(t)
                    break
                if len(out) >= limit:
                    break
        return _spread(out)


def _spread(tracks: List[dict]) -> List[dict]:
    """The same artist twice in a row only when nothing else is left (a radio, not an album)."""
    out = list(tracks)
    for i in range(1, len(out)):
        prev = (_artist_ids(out[i - 1]) or [""])[0]
        if (_artist_ids(out[i]) or [""])[0] != prev:
            continue
        for j in range(i + 1, len(out)):
            if (_artist_ids(out[j]) or [""])[0] != prev:
                out[i], out[j] = out[j], out[i]
                break
    return out


# --------------------------------------------------------------------------- #
# Last.fm (opt-in)
# --------------------------------------------------------------------------- #
def lastfm_api_key() -> Optional[str]:
    """The user's own Last.fm API key (keyring or SPT_LASTFM_KEY), or None. May touch the keyring."""
    try:
        from ..integrations import lastfm
        return lastfm.credentials().get("key") or None
    except Exception:
        logger.debug("no Last.fm key", exc_info=True)
        return None


class LastfmRadio:
    """Last.fm's similar tracks (with the user's key), found again in Spotify by search."""

    API_ROOT = "https://ws.audioscrobbler.com/2.0/"

    def __init__(self, search: Callable[[str, int], List[dict]], api_key: str, *, http=None,
                 bridge_factory=None):
        self._key = api_key
        self._http = http
        from .radio_bridge import YTRadioBridge
        # Only its Spotify-side matching (score + cache) is used: no YouTube Music call is made.
        self._bridge = (bridge_factory or YTRadioBridge)(search, module_loader=lambda: None)

    def _get(self, method: str, **params) -> dict:
        from .. import __version__
        http = self._http
        if http is None:
            import requests
            http = self._http = requests.Session()
        p = {"method": method, "api_key": self._key, "format": "json", "autocorrect": "1", **params}
        r = http.get(self.API_ROOT, params=p, timeout=10,
                     headers={"User-Agent": f"spt-tui/{__version__} (https://github.com/naarvent/spt-tui)"})
        data = r.json() if getattr(r, "content", b"") else {}
        if not isinstance(data, dict) or data.get("error"):
            why = data.get("message") if isinstance(data, dict) else None
            raise ProviderError(_t("Last.fm: {}", why or f"HTTP {getattr(r, 'status_code', '?')}"))
        return data

    @staticmethod
    def _rows(data: dict, outer: str, inner: str) -> List[dict]:
        """``data[outer][inner]`` as a list of dicts, whatever Last.fm sent (one item comes bare)."""
        box = data.get(outer)
        rows = box.get(inner) if isinstance(box, dict) else None
        if isinstance(rows, dict):
            rows = [rows]
        return [x for x in rows if isinstance(x, dict)] if isinstance(rows, list) else []

    @staticmethod
    def _src(name: str, artist: str, secs) -> dict:
        try:
            ms = int(float(secs or 0) * 1000)
        except (TypeError, ValueError):
            ms = 0
        return {"id": f"lfm:{_norm(artist)}|{_norm(name)}", "name": name, "artists": [artist],
                "album": "", "duration_ms": ms}

    def radio(self, seed_kind: str, seed: dict, *, limit: int = 50, on_progress=None) -> dict:
        limit = max(1, int(limit or 50))
        seed = seed if isinstance(seed, dict) else {}
        sources: List[dict] = []
        if seed_kind == "track":
            artist = ((seed.get("artists") or [{}])[0] or {}).get("name", "")
            data = self._get("track.getsimilar", track=seed.get("name") or "", artist=artist, limit=str(limit + 20))
            for t in self._rows(data, "similartracks", "track"):
                if t.get("name"):
                    by = t.get("artist")
                    by = by.get("name") if isinstance(by, dict) else by
                    sources.append(self._src(t["name"], str(by or ""), t.get("duration")))
        elif seed_kind == "artist":
            data = self._get("artist.getsimilar", artist=seed.get("name") or "", limit="15")
            for a in self._rows(data, "similarartists", "artist")[:12]:
                if not a.get("name"):
                    continue
                top = self._get("artist.gettoptracks", artist=a["name"], limit="4")
                for t in self._rows(top, "toptracks", "track")[:4]:
                    if t.get("name"):
                        sources.append(self._src(t["name"], a["name"], t.get("duration")))
        else:
            raise ProviderUnsupported(_t("Radio starts from a track, an artist or a playlist."))
        if not sources:
            raise ProviderUnsupported(_t("Last.fm has no similar songs for this seed."))
        tracks = self._bridge.match_all(sources, limit=limit, on_progress=on_progress)
        missed = self._bridge.last_missed
        note = (_t("Similar songs suggested by Last.fm, played from Spotify")
                + (_t(" ({} not found here).", missed) if missed > 0 else "."))
        return {"tracks": tracks, "notes": [note]}
