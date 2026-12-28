"""Radio for a provider that has none of its own (Spotify: ``/recommendations``
is retired for development-mode apps).

YouTube Music builds the radio — anonymously, with ``ytmusicapi``, exactly like
the ``ytmusic`` provider does — and every track of it is then looked up in the
target provider by search, so what is listed and played are the target's own
tracks. No key, no account beyond the one the provider already has.

    seed (title + artist)  ->  YouTube Music song  ->  its radio (watch playlist)
                           ->  search each track in the target  ->  matched tracks

Matches are cached on disk (``radio_match_cache.json``): the same songs come up
again and again in radios, and each one costs a search.

Every outside touch point (the YouTube client, the target's search, the cache
path) is injectable, so the tests use no network.
"""

from __future__ import annotations

import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Callable, Dict, List, Optional

from .. import config
from ..config import logger
from ..providers.base import ProviderError, ProviderUnsupported
from .spotify_import import ACCEPT, SOURCE_DATA_DAYS, clean_title_for_query, score_candidate
from ..i18n import t as _t

CACHE_FILE = "radio_match_cache.json"
CACHE_MAX = 5000
EMPTY_MISS_TTL_S = 7 * 24 * 3600   # an empty search is tried again after this (F3C-12)
# A radio track is accepted a little below the import threshold: here a miss
# only drops one suggestion, it never puts a wrong song in the user's library.
RADIO_ACCEPT = min(ACCEPT, 0.72)
SEARCH_WORKERS = 4


def _import_ytmusicapi():
    try:
        import ytmusicapi  # type: ignore
        return ytmusicapi
    except Exception:
        return None


def unavailable_reason(module_loader: Callable = _import_ytmusicapi) -> Optional[str]:
    if module_loader() is None:
        return _t("This radio needs YouTube Music's tools (ytmusicapi), which spt-tui does not include: "
                  "pip install \"spt-tui[ytmusic]\" (or, in the Windows app, Settings › yt-dlp › Install).")
    return None


def _clock_ms(text) -> int:
    try:
        parts = [int(p) for p in str(text or "").split(":")]
    except ValueError:
        return 0
    ms = 0
    for p in parts:
        ms = ms * 60 + p
    return ms * 1000


def yt_summary(t: dict) -> Optional[dict]:
    """A watch-playlist / search entry as the ``src`` shape score_candidate reads."""
    if not isinstance(t, dict) or not t.get("videoId") or not t.get("title"):
        return None
    artists = [a.get("name") for a in (t.get("artists") or []) if isinstance(a, dict) and a.get("name")]
    alb = t.get("album")
    dur = t.get("duration_seconds")
    ms = int(dur) * 1000 if isinstance(dur, (int, float)) and dur else _clock_ms(t.get("length") or t.get("duration"))
    return {"id": t["videoId"], "name": t["title"], "artists": artists, "duration_ms": ms,
            "album": alb.get("name") if isinstance(alb, dict) else (alb if isinstance(alb, str) else "")}


def _seed_summary(track: dict) -> dict:
    alb = track.get("album")
    return {"id": track.get("id"), "name": track.get("name") or "",
            "artists": [a.get("name") for a in (track.get("artists") or [])
                        if isinstance(a, dict) and a.get("name")],
            "duration_ms": int(track.get("duration_ms") or 0),
            "album": alb.get("name") if isinstance(alb, dict) else ""}


def _as_candidate(summary: dict) -> dict:
    """A YouTube summary in the Spotify-shaped form score_candidate takes as ``cand``."""
    return {"name": summary.get("name"), "duration_ms": summary.get("duration_ms"),
            "artists": [{"name": a} for a in summary.get("artists") or []],
            "album": {"name": summary.get("album") or ""}}


class YTRadioBridge:
    def __init__(self, search: Callable[[str, int], List[dict]], *, client=None,
                 module_loader: Callable = _import_ytmusicapi, cache_path: Optional[str] = None,
                 workers: int = SEARCH_WORKERS):
        """``search(query, limit)`` returns the target provider's Spotify-shaped tracks."""
        self._search = search
        self._client = client
        self._module_loader = module_loader
        self._client_lock = threading.Lock()
        self._cache_path = cache_path or os.path.join(config.CACHE_DIR, CACHE_FILE)
        self._cache: Optional[Dict[str, Optional[dict]]] = None
        self._cache_lock = threading.Lock()
        self._workers = max(1, int(workers))
        self.last_missed = 0          # songs of the last match_all not found in the target

    # ------------------------------------------------------------------ #
    def _yt(self):
        with self._client_lock:
            if self._client is None:
                mod = self._module_loader()
                if mod is None:
                    raise ProviderUnsupported(unavailable_reason(self._module_loader))
                self._client = mod.YTMusic()
            return self._client

    def _call(self, what: str, fn):
        try:
            return fn()
        except (ProviderError, ProviderUnsupported):
            raise
        except Exception as exc:
            logger.warning("radio bridge: %s failed (%s)", what, type(exc).__name__)
            raise ProviderError(_t("YouTube Music {} failed ({}). Check your connection and try again.", _t(what),
                                     type(exc).__name__)) from exc

    # -- cache ----------------------------------------------------------- #
    def _load_cache(self) -> Dict[str, Optional[dict]]:
        with self._cache_lock:
            if self._cache is None:
                import json
                try:
                    with open(self._cache_path, "r", encoding="utf-8") as f:
                        d = json.load(f)
                    self._cache = d if isinstance(d, dict) else {}
                except FileNotFoundError:
                    self._cache = {}
                except Exception:
                    logger.exception("radio match cache unreadable; starting a new one")
                    self._cache = {}
                # The songs found are Spotify's data: kept SOURCE_DATA_DAYS, like the import's.
                now = time.time()
                for k, hit in list(self._cache.items()):
                    at = hit.get("_at") if isinstance(hit, dict) else None
                    if isinstance(hit, dict) and "_miss_at" not in hit and not isinstance(at, (int, float)):
                        hit["_at"] = int(now)          # from before the date was kept
                    elif isinstance(at, (int, float)) and now - at > SOURCE_DATA_DAYS * 86400:
                        del self._cache[k]
            return self._cache

    def _save_cache(self) -> None:
        from ..library.local_library import atomic_write_json
        with self._cache_lock:
            if self._cache is None:
                return
            if len(self._cache) > CACHE_MAX:      # oldest entries first (dicts keep order)
                for k in list(self._cache)[:len(self._cache) - CACHE_MAX]:
                    self._cache.pop(k, None)
            try:
                atomic_write_json(self._cache_path, self._cache)
            except Exception:
                logger.exception("could not save the radio match cache")

    # -- YouTube side ---------------------------------------------------- #
    def find_seed_video(self, seed: dict) -> Optional[str]:
        """The YouTube Music song that is ``seed`` (a Spotify-shaped track), or None."""
        src = _seed_summary(seed)
        if not src["name"]:
            return None
        q = f"{clean_title_for_query(src['name'])} {(src['artists'] or [''])[0]}".strip()
        res = self._call("search", lambda: self._yt().search(q, filter="songs", limit=5)) or []
        best, best_s = None, 0.0
        for r in res:
            s = yt_summary(r)
            if not s:
                continue
            sc = score_candidate(src, _as_candidate(s))
            if sc > best_s:
                best, best_s = s, sc
        # Lenient: a radio from a near miss (a live version...) is still a fine radio.
        return best["id"] if best is not None and best_s >= 0.5 else None

    def find_artist_radio(self, name: str) -> Optional[dict]:
        """``{"playlistId": ...}`` or ``{"videoId": ...}`` to start an artist radio from."""
        res = self._call("search", lambda: self._yt().search(name, filter="artists", limit=3)) or []
        bid = next((r.get("browseId") for r in res if isinstance(r, dict) and r.get("browseId")), None)
        if not bid:
            return None
        data = self._call(_t("artist lookup"), lambda: self._yt().get_artist(bid)) or {}
        if data.get("radioId"):
            return {"playlistId": data["radioId"]}
        songs = (data.get("songs") or {}).get("results") or []
        vid = next((x.get("videoId") for x in songs if isinstance(x, dict) and x.get("videoId")), None)
        return {"videoId": vid, "radio": True} if vid else None

    def watch_tracks(self, limit: int, **kw) -> List[dict]:
        data = self._call("radio", lambda: self._yt().get_watch_playlist(limit=limit, **kw)) or {}
        out = []
        for t in data.get("tracks") or []:
            s = yt_summary(t)
            if s:
                out.append(s)
        return out

    # -- target side ----------------------------------------------------- #
    def _match_one(self, src: dict) -> Optional[dict]:
        cache = self._load_cache()
        with self._cache_lock:
            if src["id"] in cache:
                hit = cache[src["id"]]
                if not (isinstance(hit, dict) and "_miss_at" in hit):
                    return hit
                try:
                    fresh = time.time() - float(hit["_miss_at"]) < EMPTY_MISS_TTL_S
                except (TypeError, ValueError):
                    fresh = False
                if fresh:
                    return None
        q = f"{clean_title_for_query(src['name'])} {(src['artists'] or [''])[0]}".strip()
        cands = [c for c in (self._search(q, 5) or []) if isinstance(c, dict) and c.get("uri")]
        best, best_s = None, 0.0
        for c in cands:
            sc = score_candidate(src, c)
            if sc > best_s:
                best, best_s = c, sc
        hit = best if best is not None and best_s >= RADIO_ACCEPT else None
        with self._cache_lock:
            # An empty answer may be a passing failure (a 429 turned into []):
            # remembered for a while, not as "not found" for good (F3C-12).
            if hit is not None:
                cache[src["id"]] = {**hit, "_at": int(time.time())}
            else:
                cache[src["id"]] = None if cands else {"_miss_at": time.time()}
        return hit

    def match_all(self, sources: List[dict], *, limit: int, on_progress=None, should_stop=None) -> List[dict]:
        """Target tracks for ``sources`` in the radio's order, without duplicates.
        A search that fails drops that one track; if every search fails the
        error is raised (no network, signed out...)."""
        results: List[Optional[dict]] = [None] * len(sources)
        errors: List[Exception] = []
        limited = threading.Event()       # a 429: the searches still waiting would only extend it
        done = [0]
        lock = threading.Lock()

        def job(i: int, src: dict) -> None:
            if limited.is_set() or (should_stop is not None and should_stop()):
                return
            try:
                results[i] = self._match_one(src)
            except Exception as exc:
                if getattr(exc, "http_status", None) == 429 or getattr(exc.__cause__, "http_status", None) == 429:
                    limited.set()
                with lock:
                    errors.append(exc)
                logger.warning("radio bridge: matching %r failed (%s)", src.get("name"), type(exc).__name__)
            finally:
                with lock:
                    done[0] += 1
                    n = done[0]
                if on_progress is not None:
                    try:
                        on_progress(n, len(sources))
                    except Exception:
                        logger.debug("radio progress callback failed", exc_info=True)

        with ThreadPoolExecutor(max_workers=self._workers, thread_name_prefix="spt-radio") as pool:
            for i, src in enumerate(sources):
                pool.submit(job, i, src)
        self._save_cache()
        out, seen = [], set()
        for t in results:
            if t and t.get("uri") not in seen:
                seen.add(t["uri"])
                out.append(t)
        # Not found, as opposed to repeated or left out by ``limit`` (what the note counts).
        self.last_missed = sum(1 for t in results if not t)
        if not out and errors and (limited.is_set() or len(errors) >= len(sources)):
            if isinstance(errors[0], ProviderError):
                raise errors[0]
            raise ProviderError(_t("The search for the radio's tracks failed ({}).", type(errors[0]).__name__))
        return out[:limit]

    # -- the whole thing ------------------------------------------------- #
    def radio(self, seed_kind: str, seed: dict, *, limit: int = 50, on_progress=None,
              should_stop=None) -> dict:
        """``seed``: a Spotify-shaped track (``track``) or ``{"name": ...}`` (``artist``)."""
        limit = max(1, int(limit or 50))
        notes: List[str] = []
        if seed_kind == "track":
            vid = self.find_seed_video(seed or {})
            if not vid:
                raise ProviderUnsupported(_t("YouTube Music does not know this song, so there is "
                                          "nothing to build a radio from."))
            sources = self.watch_tracks(limit + 10, videoId=vid, radio=True)
        elif seed_kind == "artist":
            name = (seed or {}).get("name") or ""
            start = self.find_artist_radio(name) if name else None
            if not start:
                raise ProviderUnsupported(_t("YouTube Music has no radio for this artist."))
            sources = self.watch_tracks(limit + 10, **start)
        else:
            raise ProviderUnsupported(_t("Radio starts from a track, an artist or a playlist."))
        if not sources:
            raise ProviderError(_t("YouTube Music returned an empty radio. Try again."))
        tracks = self.match_all(sources, limit=limit, on_progress=on_progress, should_stop=should_stop)
        missed = self.last_missed
        notes.append(_t("Suggestions by YouTube Music, played from this provider")
                     + (_t(" ({} not found here).", missed) if missed > 0 else "."))
        return {"tracks": tracks, "notes": notes}
