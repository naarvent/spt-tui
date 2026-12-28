"""Lyrics inside the file: LRCLIB lookup + the ``LYRICS`` tag (Vorbis/Opus) or ``©lyr`` (MP4).

Used when sending to Navidrome: the lyrics are written into a TEMPORARY COPY of the file
(the user's own files, and the app's offline copies, are never changed) and that copy is
what gets uploaded. Synced lyrics go as LRC text (``[mm:ss.xx] line``), else plain text.
Best effort: any failure -> no lyrics, the song is still sent."""
from __future__ import annotations

import logging
import os
import re
import shutil
import tempfile
import time
from typing import Optional

logger = logging.getLogger(__name__)

UA = "spt-tui (terminal music player; https://github.com/naarvent/spt-tui)"
_BASE = "https://lrclib.net/api"


def _clean_title(title: str) -> str:
    t = re.sub(r"\s*[\(\[]\s*(feat|ft|featuring|with)\.?\s[^)\]]*[\)\]]", "", title or "", flags=re.I)
    t = re.sub(r"\s*-\s*(\d{0,4}\s*)?(re-?master(ed)?|live|mono|stereo|radio edit|single version|"
               r"album version|deluxe|bonus track)\b.*$", "", t, flags=re.I)
    return t.strip() or (title or "").strip()


# B10 (2026-11-27): a /search result counts only this close to the song's
# length (LRCLIB's /get allows 2 s): synced lyrics of a live / remix version
# would be out of time. 0 / unknown on either side: accepted.
SEARCH_MAX_DIFF_S = 5


def _same_length(cand_s, duration_s) -> bool:
    try:
        c = float(cand_s or 0)
    except (TypeError, ValueError):
        c = 0.0
    return not duration_s or not c or abs(c - float(duration_s)) <= SEARCH_MAX_DIFF_S


# LRCLIB not answering: each song of a long upload waited for the whole timeout. After
# DOWN_AFTER songs in a row it is left alone for DOWN_S seconds (they go up without lyrics).
DOWN_AFTER, DOWN_S = 3, 300.0
_silent = {"n": 0, "until": 0.0}


def fetch(title: str, artist: str, album: str = "", duration_s: int = 0, *, session=None,
          timeout: float = 8.0) -> Optional[str]:
    """Synced (LRC) lyrics from LRCLIB, else plain, else None (also on any error).
    ``SPT_LYRICS_EMBED=off`` (the test suites set it) never asks the real LRCLIB."""
    if session is None and os.environ.get("SPT_LYRICS_EMBED", "").strip().lower() in ("off", "0", "false", "no"):
        return None
    try:
        import requests
    except ImportError:
        return None
    get = (session or requests).get
    clean = _clean_title(title)
    if not clean or not artist or time.monotonic() < _silent["until"]:
        return None
    params = {"track_name": clean, "artist_name": artist}
    if album:
        params["album_name"] = album
    if duration_s:
        params["duration"] = int(duration_s)
    plain = None
    try:
        r = get(f"{_BASE}/get", params=params, timeout=timeout, headers={"User-Agent": UA})
        _silent["n"] = 0
        if r.status_code == 200:
            d = r.json() or {}
            if (d.get("syncedLyrics") or "").strip():
                return d["syncedLyrics"].strip()
            plain = (d.get("plainLyrics") or "").strip() or None
        if True:                                  # plain only (or nothing): /search may have a synced one
            r = get(f"{_BASE}/search", params={"track_name": clean, "artist_name": artist},
                    timeout=timeout, headers={"User-Agent": UA})
            if r.status_code == 200:
                cand = [x for x in (r.json() or []) if isinstance(x, dict)
                        and (x.get("syncedLyrics") or x.get("plainLyrics"))
                        and _same_length(x.get("duration"), duration_s)]
                cand.sort(key=lambda x: (0 if (x.get("syncedLyrics") or "").strip() else 1,
                                         abs(int(x.get("duration") or 0) - duration_s) if duration_s else 0))
                if cand:
                    best = cand[0]
                    got = ((best.get("syncedLyrics") or "").strip() or (best.get("plainLyrics") or "").strip())
                    return got if (best.get("syncedLyrics") or "").strip() or not plain else plain
    except (requests.ConnectionError, requests.Timeout):
        logger.debug("lyrics fetch failed for %r", title, exc_info=True)
        _silent["n"] += 1
        if _silent["n"] >= DOWN_AFTER:
            _silent.update(n=0, until=time.monotonic() + DOWN_S)
            logger.warning("LRCLIB does not answer: no lyrics are asked for during %d s", DOWN_S)
    except Exception:
        logger.debug("lyrics fetch failed for %r", title, exc_info=True)
    return plain          # a failed /search keeps the plain lyrics /get already gave


def has_lyrics(path: str) -> bool:
    try:
        ext = os.path.splitext(path)[1].lower()
        if ext in (".opus", ".ogg"):
            from mutagen import File
            f = File(path)
            return bool(f is not None and f.tags is not None and (f.tags.get("lyrics") or f.tags.get("unsyncedlyrics")))
        if ext in (".m4a", ".mp4"):
            from mutagen.mp4 import MP4
            return bool((MP4(path).tags or {}).get("\xa9lyr"))
    except Exception:
        logger.debug("has_lyrics failed", exc_info=True)
    return False


def write_lyrics(path: str, text: str) -> bool:
    """Write ``text`` as the file's lyrics, keeping its other tags. False if unsupported / failed."""
    try:
        ext = os.path.splitext(path)[1].lower()
        if ext in (".opus", ".ogg"):
            from mutagen import File
            f = File(path)
            if f is None or f.tags is None:
                return False
            f.tags["lyrics"] = [text]
            f.save()
            return True
        if ext in (".m4a", ".mp4"):
            from mutagen.mp4 import MP4
            f = MP4(path)
            if f.tags is None:
                f.add_tags()
            f.tags["\xa9lyr"] = [text]
            f.save()
            return True
    except Exception:
        logger.debug("write_lyrics failed", exc_info=True)
    return False


def with_lyrics(path: str, track: dict, *, fetcher=fetch) -> Optional[str]:
    """If ``path`` has no lyrics and some are found, return a temporary copy that has them
    (the caller uploads it and deletes it). None: nothing to add (already has them, not found,
    unsupported type or any failure) -> upload ``path`` as it is."""
    if not path or not os.path.isfile(path) or has_lyrics(path):
        return None
    artists = track.get("artists") or []
    first = artists[0] if artists else ""
    artist = first.get("name", "") if isinstance(first, dict) else str(first)
    alb = track.get("album")
    album = alb.get("name", "") if isinstance(alb, dict) else str(alb or "")
    text = fetcher(track.get("name") or "", artist, album, int(track.get("duration_ms") or 0) // 1000)
    if not text:
        return None
    tmp = None
    try:
        fd, tmp = tempfile.mkstemp(suffix=os.path.splitext(path)[1], prefix="spt-lyrics-")
        os.close(fd)
        shutil.copyfile(path, tmp)
        if write_lyrics(tmp, text):
            return tmp
    except Exception:
        logger.debug("with_lyrics failed", exc_info=True)
    if tmp and os.path.exists(tmp):
        try:
            os.remove(tmp)
        except OSError:
            pass
    return None
