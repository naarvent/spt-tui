"""Import playlists (YouTube Music, Spotify) straight into a Navidrome.

For every song of what was chosen, a YouTube Music track is needed (Spotify
songs are matched on YouTube Music first with the same ``TrackMatcher`` as
Import from Spotify: Spotify's own audio is DRM-protected and never
downloaded). Then, per song, the first of these that applies:

1. it is in the upload registry already (this computer sent it before): skip;
2. the user already downloaded it (YouTube Music's Downloaded, same video id):
   THAT copy is uploaded (never downloaded again, never deleted);
3. an earlier import downloaded and kept it (temporary store): that copy;
4. Navidrome already has it: first the library index (``song_index``: the video
   id our uploads write in the comment tag, one sweep per job), else
   ``find_song`` (another video of the same song: title / artists / duration);
5. otherwise it is downloaded with the provider's own yt-dlp download and
   tags (``download_track_to``) into a separate temporary store
   (``navidrome-staging``), uploaded over WebDAV, checked (same size on the
   server) and then, with «Delete temporary» on, that copy is deleted; with it
   off, it is moved into YouTube Music's Downloaded (``OfflineStore.adopt``,
   only if it fits under the cap without pruning the user's downloads).

At the end Navidrome rescans (``startScan``, waiting for it to finish), each
song is looked up on the server and: a playlist is created (a later import of
the same playlist only adds what is missing), Liked songs are starred, saved
albums are uploaded and starred, followed artists are starred when the server
has them (their whole discography is NOT downloaded).

Runs in a worker thread; ``cancel`` (an Event) stops it between songs; the
registry makes the next run resume where it stopped.

Progressive import (§4.6, 2026-11-26; Settings > Upload to Navidrome, default
every 50 uploaded songs, 0 = off): while a list is being sent, every N new
uploads Navidrome rescans and the songs that already arrived go into their
playlist / get their star (``_progressive_flush``); the end of the job does it
for the rest as always (a playlist only ever gets what it lacks). Never two scans
less than ``PROGRESSIVE_MIN_GAP_S`` apart: the server is a small NAS.

Parallel downloads (P6, 2026-11-26; Settings > Upload to Navidrome, default 2,
1..4): only the yt-dlp *downloads* of the next songs of the same list run
ahead in daemon threads (``_Prefetcher``); every check, upload, registry write
and playlist step stays in this thread and in list order. A song is only
fetched ahead when nothing cheap says it is not needed (registry, Downloaded,
temporary store, server index); the server search of step 4 still runs before
its upload. A rate limit / bot check / network error drops the job to one
download at a time. On stop (Ctrl+X) the queued downloads are dropped, the
running ones are waited for (as the single download always was) and copies
fetched ahead but never used are deleted.
"""
from __future__ import annotations

import os
import threading
import time
from typing import Callable, Dict, List, Optional

from ..youtube import download_reasons
from ..library import audio_tags
from ..lyrics import lyrics_embed
from . import uploader
from ..config import logger
from ..i18n import t as _t
from .navidrome import NavidromeError

STAGING_NAME = "navidrome-staging"
DELETE_TEMP_KEY = "navidrome_delete_temp"      # spt_config.json; default True
SUFFIX_KEY = "navidrome_suffix_same_name"      # spt_config.json; default False
PARALLEL_KEY = "import_parallel_downloads"     # spt_config.json; default 2 (P6)
PARALLEL_DEFAULT = 2
PARALLEL_MAX = 4
DEGRADE_REASONS = ("rate_limit", "bot_check", "network")
PROGRESSIVE_KEY = "import_progressive_every"   # spt_config.json; songs uploaded between scans (0 = off)
PROGRESSIVE_DEFAULT = 50
PROGRESSIVE_CHOICES = (0, 25, 50, 100)
PROGRESSIVE_MIN_GAP_S = 180.0                  # never two scans closer than this (the NAS is small)
MAX_NAME_SUFFIX = 50                           # « (2)» … « (50)», then the plain name again


NEEDS_TOOL = "{} is not installed: without it the downloaded songs cannot be tagged for the server."


def delete_temp_enabled(cfg) -> bool:
    v = (cfg or {}).get(DELETE_TEMP_KEY) if isinstance(cfg, dict) else None
    return True if v is None else bool(v)


def parallel_downloads(cfg) -> int:
    """Settings: downloads at once in an import (1 = one after another, as before)."""
    v = (cfg or {}).get(PARALLEL_KEY) if isinstance(cfg, dict) else None
    try:
        n = int(v) if v is not None and not isinstance(v, bool) else PARALLEL_DEFAULT
    except (TypeError, ValueError):
        n = PARALLEL_DEFAULT
    return max(1, min(PARALLEL_MAX, n))


class _Prefetcher:
    """Downloads the next songs of one list ahead (see the module docstring).
    ``schedule`` / ``take`` / ``close`` are called from the job thread only."""

    def __init__(self, job: "NavidromeImporter", workers: int):
        self.job = job
        self.workers = max(1, int(workers))
        self.cv = threading.Condition()
        self.queue: List[dict] = []
        self.slots: Dict[str, dict] = {}      # video id -> {"done": Event, "path", "exc", "used"}
        self.closed = False
        self.threads: List[threading.Thread] = []

    def schedule(self, track: dict) -> None:
        tid = str(track.get("id") or "")
        with self.cv:
            if self.closed or tid in self.slots:
                return
            self.slots[tid] = {"done": threading.Event(), "path": None, "exc": None,
                               "used": False, "track": track}
            self.queue.append(track)
            if len(self.threads) < self.workers:
                t = threading.Thread(target=self._loop, name="import-prefetch", daemon=True)
                self.threads.append(t)
                t.start()
            self.cv.notify()

    def scheduled(self, tid: str) -> bool:
        with self.cv:
            return tid in self.slots

    def drop_queued(self) -> None:
        """Queued downloads not started yet: forgotten (the job downloads them itself)."""
        with self.cv:
            for tr in self.queue:
                self.slots.pop(str(tr.get("id") or ""), None)
            self.queue.clear()

    def take(self, tid: str) -> Optional[dict]:
        """The slot of ``tid`` once its download finished (None: not scheduled)."""
        with self.cv:
            slot = self.slots.get(tid)
        if slot is None:
            return None
        # B12 (2026-11-27): in steps; a slot dropped from the queue meanwhile
        # (``drop_queued`` from a download thread) is never filled: None, the
        # job downloads it itself (it used to wait here for ever).
        while not slot["done"].wait(0.5):
            with self.cv:
                if self.slots.get(tid) is not slot:
                    return None
        slot["used"] = True
        return slot

    def _loop(self) -> None:
        while True:
            with self.cv:
                while not self.queue and not self.closed:
                    self.cv.wait(0.5)
                if not self.queue:
                    return
                track = self.queue.pop(0)
                slot = self.slots.get(str(track.get("id") or ""))
            if slot is None:
                continue
            t0 = time.monotonic()
            try:
                slot["path"] = self.job.prov.download_track_to(self.job.staging, track)
            except BaseException as exc:      # handed to the job thread, raised there
                slot["exc"] = exc
                try:
                    code = download_reasons.reason_of(exc)[0]
                except Exception:
                    code = "other"
                if code in DEGRADE_REASONS:
                    self.job._degrade(code)
            finally:
                self.job._add_timing("download + tags (yt-dlp)", time.monotonic() - t0)
                slot["done"].set()

    def close(self) -> None:
        """End of the list (or a stop): drop the queue, wait for the running
        downloads (never half a file). Copies fetched ahead but unused are deleted
        only with «Delete temporary» on; off, they stay in the temporary store and
        the next import uploads them without downloading again."""
        self.drop_queued()
        with self.cv:
            self.closed = True
            self.cv.notify_all()
            threads = list(self.threads)
        for t in threads:
            t.join()
        if not self.job.delete_temp:
            return
        for tid, slot in list(self.slots.items()):
            if not slot["used"] and slot["path"]:
                try:
                    self.job.staging.remove(tid)
                except Exception:
                    logger.debug("prefetched copy %s not removed", tid, exc_info=True)


def progressive_every(cfg) -> int:
    """Settings: make the playlists / stars every N uploaded songs while importing (§4.6);
    0 = only at the end, as before."""
    v = (cfg or {}).get(PROGRESSIVE_KEY) if isinstance(cfg, dict) else None
    if v is None or isinstance(v, bool):
        return PROGRESSIVE_DEFAULT
    try:
        n = int(v)
    except (TypeError, ValueError):
        return PROGRESSIVE_DEFAULT
    return 0 if n <= 0 else max(10, n)


def suffix_same_name_enabled(cfg) -> bool:
    """Settings > Upload to Navidrome: a second playlist from ANOTHER source with a name that is
    already taken gets « (2)», « (3)»… (off by default: the same name, as in Spotify)."""
    v = (cfg or {}).get(SUFFIX_KEY) if isinstance(cfg, dict) else None
    return v is True


def suffixed(name: str, n: int) -> str:
    return name if n < 2 else f"{name} ({n})"


def staging_store():
    """The temporary store imports download into. No LRU prune of its own
    (fixed cap at the maximum): a copy only leaves it once it is on the server."""
    from ..library.offline import OFFLINE_MAX_BYTES_LIMIT, OfflineStore
    return OfflineStore(STAGING_NAME, tag_files=True, max_bytes=OFFLINE_MAX_BYTES_LIMIT)


class ImportCancelled(Exception):
    pass


def _names(track: dict) -> List[str]:
    return [a.get("name") for a in (track.get("artists") or []) if isinstance(a, dict) and a.get("name")]


def _album_name(track: dict) -> str:
    alb = track.get("album")
    return str((alb.get("name") if isinstance(alb, dict) else alb) or "")


def source_of(track: dict, info: Optional[dict] = None) -> dict:
    """What the server's copy should look like (the tags written to the file)."""
    info = info or {}
    return {"name": info.get("title") or track.get("name") or "", "artists": _names(track),
            "album": info.get("album") or _album_name(track),
            "duration_ms": int(track.get("duration_ms") or 0)}


_RETRY_KEYS = ("id", "uri", "type", "name", "_plain_name", "artists", "album", "duration_ms",
               "track_number", "disc_number", "is_explicit")


def compact_track(track: dict) -> dict:
    """The small part of a track that a retry needs (no cover images, no big payloads)."""
    out = {k: track[k] for k in _RETRY_KEYS if k in track}
    alb = out.get("album")
    if isinstance(alb, dict):
        out["album"] = {k: v for k, v in alb.items() if k != "images"}
    return out


def retry_items(report: Optional[dict]) -> List[dict]:
    """The entries of a report that have songs to retry: ``[{"kind", "name", "retry_key",
    "tracks": [compact tracks]}]``. Songs without their data (an older report) are not retryable."""
    out = []
    for it in (report or {}).get("items") or []:
        if not isinstance(it, dict) or it.get("kind") not in ("playlist", "liked", "albums"):
            continue
        fails = [f for f in it.get("failures") or []
                 if isinstance(f, dict) and isinstance(f.get("track"), dict) and f["track"].get("id")]
        if fails:
            # «failures» (the report's own records) goes along so a retry that stops can keep the
            # songs it never reached with their original reason (NavidromeImporter._keep_unreached).
            out.append({"kind": it["kind"], "name": it.get("name") or "", "retry_key": it.get("retry_key"),
                        "tracks": [f["track"] for f in fails], "failures": fails})
    return out


def count_retryable(report: Optional[dict]) -> int:
    """Songs a retry would send, each counted ONCE (the same song failing in three playlists is
    one song to retry: the retry sends it once and the other lists find it on the server)."""
    return len({str(t.get("id")) for i in retry_items(report) for t in i["tracks"]})


def _dedupe(ids: List[str]) -> List[str]:
    seen, out = set(), []
    for i in ids:
        if i and i not in seen:
            seen.add(i)
            out.append(i)
    return out


def _section_label(entry: dict, default: Optional[str] = None) -> str:
    from ..spotify.spotify_import import section_label      # lazy, like the matcher itself
    return section_label(entry, default)


class NavidromeImporter:
    """Progress messages are plain text (the UI escapes them: song names may hold "[").
    ``selection`` items: ``{"kind": "yt_playlist", "id", "name"}``,
    ``{"kind": "yt_liked"}``, ``{"kind": "yt_albums"}``, ``{"kind": "yt_artists"}``
    (YouTube Music's local library); ``{"kind": "playlist", "id", "name"}``,
    ``{"kind": "liked"}``, ``{"kind": "albums"}``, ``{"kind": "artists"}``
    (Spotify, through ``source``)."""

    MAX_CONSECUTIVE_ERRORS = 5

    def __init__(self, prov, dav, registry: uploader.UploadRegistry, *, api=None, staging=None,
                 delete_temp: bool = True, source=None, matcher=None, suffix_same_name: bool = False,
                 progress: Callable[[str], None] = lambda m: None,
                 cancel: Optional[threading.Event] = None, scan_timeout: float = 900.0,
                 server_store=None, parallel: int = 1, progressive_every: int = 0):
        self.prov = prov
        self.progressive_every = max(0, int(progressive_every or 0))
        self._sent_at_flush = 0
        self._sent_at_scan = 0
        # None = no scan yet. Not 0.0: time.monotonic() counts from boot, so «now - 0» is small
        # on a computer switched on a short while ago and the first progressive step was skipped.
        self._last_scan_at: Optional[float] = None
        self._starred_now: set = set()       # stars already sent by a progressive step
        self._run_playlists: Dict[str, str] = {}   # name -> server id, for lists without a source key
        self.parallel = max(1, min(PARALLEL_MAX, int(parallel or 1)))
        self._pf: Optional[_Prefetcher] = None
        self._server_hits: Dict[str, Optional[dict]] = {}   # step 4 answers asked ahead (P6)
        self._timing_lock = threading.Lock()
        # The Subsonic provider's Downloaded for this server (providers/subsonic.offline_store_for):
        # with «Delete temporary» off, the copies kept in YouTube Music's Downloaded are linked
        # there too, by their Navidrome id (_link_into_server_store).
        self.server_store = server_store
        self.dav = dav
        self.registry = registry
        self.api = api
        self.staging = staging if staging is not None else staging_store()
        self.delete_temp = bool(delete_temp)
        self.suffix_same_name = bool(suffix_same_name)
        self.source = source
        self._matcher = matcher
        self.progress = progress
        self.cancel = cancel or threading.Event()
        self.scan_timeout = scan_timeout
        self.summary: Dict[str, int] = {"uploaded": 0, "from_downloads": 0, "downloaded": 0,
                                        "deleted_temp": 0, "kept_in_downloads": 0, "kept_temp": 0,
                                        "already": 0, "on_server": 0,
                                        "not_matched": 0, "failed": 0, "not_ready": 0,
                                        "missing_on_server": 0}
        self.items: List[dict] = []
        self._failed_dl: Dict[str, BaseException] = {}   # video id -> why its download failed in THIS run
        self.summary["fail_reasons"] = {}                # reason code -> songs (see download_reasons)
        self._claimed: set = set()        # server playlist ids used by this run (never reused for a second source)
        self._retry_src: Dict[int, dict] = {}   # id(entry) of a retried list -> {video id: its old failure record}
        self.timings: Dict[str, float] = {}      # seconds per phase, in the report
        self.cancelled = False
        self.aborted: Optional[str] = None
        self.scanned: Optional[bool] = None
        self._errors_in_row = 0
        self._backfilled = False
        self._sent_now = 0
        self._index: Optional[Dict[str, dict]] = None    # video id -> server song (NavidromeAPI.song_index)
        # B19: the index listed the WHOLE library (only then can it prove a song is gone), and
        # every song id it saw; keys _send already handled in this run (never re-checked).
        self._index_ok = False
        self._index_ids: Optional[set] = None
        self._touched: set = set()
        self._scan_done = False

    # -- helpers --------------------------------------------------------- #
    @property
    def matcher(self):
        if self._matcher is None:
            from ..spotify.spotify_import import TrackMatcher
            self._matcher = TrackMatcher(self.prov)
        return self._matcher

    def _timed(self, phase: str):
        """``with self._timed("matching"):`` adds the seconds spent there to ``timings[phase]`` (in the report)."""
        import contextlib

        @contextlib.contextmanager
        def cm():
            t0 = time.monotonic()
            try:
                yield
            finally:
                self._add_timing(phase, time.monotonic() - t0)
        return cm()

    def _add_timing(self, phase: str, secs: float) -> None:
        # Prefetch threads add their download time too (summed, not wall clock).
        with self._timing_lock:
            self.timings[phase] = round(self.timings.get(phase, 0.0) + secs, 1)

    def _degrade(self, code: str) -> None:
        """Rate limit / bot check / network trouble: one download at a time from now on."""
        if self.parallel > 1:
            logger.info("Navidrome import: %s, back to one download at a time", code)
            self.parallel = 1
            self.summary["parallel_degraded"] = code
        pf = self._pf
        if pf is not None:
            pf.drop_queued()

    def _prefetchable(self, track: dict) -> bool:
        """Nothing cheap (no request) says this song needs no download."""
        tid = str(track.get("id") or "")
        if not tid or tid in self._failed_dl or self.registry.done("ytmusic:" + tid):
            return False
        st = getattr(self.prov, "offline", None)
        try:
            if st is not None and st.has(tid):
                return False
            if self.staging.has(tid):
                return False
        except Exception:
            return False
        # Step 4 asked here (same request as in _send, made once: kept for it), so a song the
        # server already has under another video is never downloaded ahead.
        hit = self._on_server(track)
        self._server_hits[tid] = hit
        return not hit

    def _prefetch_from(self, tracks: List[dict], i: int) -> None:
        """Songs i .. i+parallel-1 (0-based) of the list: start their downloads."""
        pf = self._pf
        if pf is None or self.parallel <= 1 or self.cancel.is_set():
            return
        for t in tracks[i:i + self.parallel]:
            tid = str(t.get("id") or "")
            if tid and not pf.scheduled(tid) and self._prefetchable(t):
                pf.schedule(t)

    _finishing = False
    STOP_SCAN_TIMEOUT = 120.0     # seconds waiting for the scan once the job was stopped

    def _check_cancel(self) -> None:
        if self.cancel.is_set() and not self._finishing:
            raise ImportCancelled()

    def _entry(self, kind: str, name: str) -> dict:
        e = {"kind": kind, "name": name, "songs": 0, "sent": 0, "not_matched": [], "failed": [],
             "missing_on_server": [], "result": ""}
        self.items.append(e)
        return e

    @staticmethod
    def _page_items(page, key: Optional[str] = None) -> List[dict]:
        out = []
        for it in (page or {}).get("items") or []:
            if not isinstance(it, dict):
                continue
            v = it.get(key) if key else it
            if key and not isinstance(v, dict):
                v = it.get("item") if key == "track" else None
            if isinstance(v, dict):
                out.append(v)
        return out

    # -- reading what to import ----------------------------------------- #
    def _match(self, label: str, srcs: List[dict], entry: dict) -> List[dict]:
        from ..spotify import spotify_import as si  # lazy, like the matcher itself
        out = []
        for i, src in enumerate(srcs, 1):
            self._check_cancel()
            self.progress(_t("Matching '{}' on YouTube Music {}/{}…", _section_label(entry, label), i, len(srcs)))
            try:
                with self._timed("matching (cached ones are instant)"):
                    res = self.matcher.match_track(src)
                self._errors_in_row = 0
            except ConnectionError as exc:
                self._network_error(exc)
                entry["failed"].append(src.get("name") or "?")
                continue
            if res.get("status") == "not_found" or not res.get("track"):
                self.summary["not_matched"] += 1
                entry["not_matched"].append(src.get("name") or "?")
                if si.offered_only(res):
                    # Only discarded candidates (S2): asked in the review card.
                    self.summary["to_review"] = self.summary.get("to_review", 0) + 1
                continue
            if res.get("status") == "doubtful" and not res.get("user"):
                # S7: the review card opens at the end, as after Import from Spotify.
                self.summary["doubtful"] = self.summary.get("doubtful", 0) + 1
            out.append(dict(res["track"]))
        self.matcher.save()
        return out

    def _network_error(self, exc) -> None:
        self._errors_in_row += 1
        if self._errors_in_row >= self.MAX_CONSECUTIVE_ERRORS:
            self.aborted = _t("network problem ({}); run the import again to resume", exc)
            raise ImportCancelled()

    def _album_songs(self, album_ids: List[str], entry: dict) -> List[dict]:
        out = []
        for n, aid in enumerate(album_ids, 1):
            self._check_cancel()
            self.progress(_t("Reading album {}/{}…", n, len(album_ids)))
            try:
                out += self._page_items(self.prov.album_tracks(aid, limit=None))
            except Exception as exc:
                logger.warning("Navidrome import: album %s unreadable: %s", aid, type(exc).__name__)
                entry["failed"].append(aid)
        return out

    def _collect(self, sel: dict):
        """``(entry, tracks, artist names, playlist source key or None)``."""
        k = sel.get("kind")
        name = sel.get("name") or ""
        if k == "yt_playlist":
            pid = str(sel.get("id") or "")
            if not name:
                try:
                    name = (self.prov.playlist(pid) or {}).get("name") or pid
                except Exception:
                    name = pid
            entry = self._entry("playlist", name)
            self.progress(_t("Reading '{}'…", name))
            return entry, self._page_items(self.prov.playlist_items(pid, limit=None), "track"), [], "ytmusic:pl:" + pid
        if k == "yt_liked":
            entry = self._entry("liked", _t("Liked Songs"))
            return entry, self._page_items(self.prov.saved_tracks(limit=None), "track"), [], None
        if k == "yt_albums":
            entry = self._entry("albums", _t("Saved Albums"))
            ids = [a.get("id") for a in self._page_items(self.prov.saved_albums(limit=None), "album") if a.get("id")]
            return entry, self._album_songs(ids, entry), [], None
        if k == "yt_artists":
            entry = self._entry("artists", _t("Followed Artists"))
            return entry, [], [a.get("name") for a in self._page_items(self.prov.followed_artists(limit=None))
                               if a.get("name")], None
        if self.source is None:
            raise RuntimeError(_t("Spotify is not readable right now."))
        if k == "playlist":
            name = name or _t("Spotify playlist")
            entry = self._entry("playlist", name)
            self.progress(_t("Reading '{}' from Spotify…", name))
            srcs = self._spotify_playlist(sel)
            return entry, self._match(name, srcs, entry), [], "spotify:pl:" + str(sel["id"])
        if k == "liked":
            entry = self._entry("liked", _t("Liked Songs"))
            self.progress(_t("Reading Liked Songs from Spotify…"))
            return entry, self._match(_t("Liked Songs"), self.source.liked_tracks(), entry), [], None
        if k == "albums":
            entry = self._entry("albums", _t("Saved Albums"))
            self.progress(_t("Reading {} from Spotify…", _t("Saved Albums")))
            ids = []
            for src in self.source.saved_albums():
                self._check_cancel()
                try:
                    res = self.matcher.match_named("album", src)
                    self._errors_in_row = 0
                except ConnectionError as exc:
                    self._network_error(exc)
                    entry["failed"].append(src.get("name") or "?")
                    continue
                if res.get("status") == "not_found" or not res.get("item"):
                    self.summary["not_matched"] += 1
                    entry["not_matched"].append(src.get("name") or "?")
                    continue
                ids.append(res["item"].get("id"))
            self.matcher.save()
            return entry, self._album_songs([i for i in ids if i], entry), [], None
        if k == "artists":
            entry = self._entry("artists", _t("Followed Artists"))
            self.progress(_t("Reading {} from Spotify…", _t("Followed Artists")))
            return entry, [], [a.get("name") for a in self.source.followed_artists() if a.get("name")], None
        raise RuntimeError(_t("Nothing to import for '{}'.", str(k)))

    SNAPSHOTS_KEY = "spotify_playlists"      # in the matcher's cache file (import_match_cache.json)

    def _spotify_playlist(self, sel: dict) -> List[dict]:
        """The songs of a Spotify playlist; not read again while its ``snapshot_id``
        (Spotify changes it on every edit) is the one read last time. A link
        (no snapshot) is always read."""
        pid, snap = str(sel.get("id") or ""), str(sel.get("snapshot") or "")
        cache = getattr(self.matcher, "cache", None)
        store = cache.setdefault(self.SNAPSHOTS_KEY, {}) if isinstance(cache, dict) else None
        old = store.get(pid) if store is not None and snap else None
        if isinstance(old, dict) and old.get("snapshot") == snap and isinstance(old.get("tracks"), list):
            self.timings.setdefault("reading Spotify", 0.0)
            return [dict(t) for t in old["tracks"] if isinstance(t, dict)]
        with self._timed("reading Spotify"):
            srcs = self.source.playlist_tracks(pid)
        if store is not None and snap:
            store[pid] = {"snapshot": snap, "tracks": srcs, "at": int(time.time())}
        return srcs

    # -- one song -------------------------------------------------------- #
    def _put(self, key: str, path: str, meta: dict) -> str:
        """Upload ``path`` (if the server does not have it with the same size)
        and check it arrived whole. Returns the remote path."""
        track, info = meta.get("track") or {}, meta.get("info") or {}
        rel = uploader.remote_path(track, info, os.path.basename(path))
        taken = self.registry.paths()
        if {k.casefold(): v for k, v in taken.items()}.get(rel.casefold(), key) != key:
            stem, ext = os.path.splitext(rel)
            rel = f"{stem} [{uploader.clean_part(key.split(':', 1)[-1], 'x')[:24]}]{ext}"
        with self._timed("upload (WebDAV)"):
            rel = uploader.free_name(self.dav, rel, path, track, lyrics_embed.with_lyrics,
                                     (self.registry.get(key) or {}).get("path") == rel, key.split(":", 1)[-1])
            sent, size = uploader.put_checked(self.dav, rel, path, track, lyrics_embed.with_lyrics)
        if sent:
            self.summary["uploaded"] += 1
            self._sent_now += 1
        else:
            self.summary["already"] += 1
        self.registry.mark(key, path=rel, size=size, src=source_of(track, info), sent=bool(sent))
        return rel

    def _send(self, track: dict, entry: dict) -> None:
        tid = str(track.get("id") or "")
        if not tid:
            return
        key = "ytmusic:" + tid
        recheck = False
        if self.registry.done(key):
            if key in self._touched or not self._gone_from_server(key, tid):
                self.summary["already"] += 1
                return
            recheck = True          # B19: registered, but its file is gone from the server
        self._touched.add(key)
        st = getattr(self.prov, "offline", None)
        # 2. The user's own download: upload that file, never delete it.
        if st is not None and st.has(tid):
            meta = st.entry_info(tid) or {}
            up = meta.get("uploaded")
            if isinstance(up, dict) and up.get("path") and not recheck and not self._dav_lost(str(up["path"])):
                # B05 (2026-11-27): sent=False (found there): «Upload downloads» marks alike what it
                # sent and what was already on the server, and not per server, so this record must
                # never let the review card offer to delete that file (navidrome_delete).
                self.registry.mark(key, path=up["path"], src=source_of(meta.get("track") or track, meta.get("info")),
                                   sent=False)
                self.summary["already"] += 1
                return
            if not st.ready_for_upload(tid) and not self._backfilled:
                self._backfilled = True
                backfill = getattr(self.prov, "offline_backfill", None)
                if callable(backfill):
                    self.progress(_t("Preparing your downloads (tags and cover) before uploading…"))
                    try:
                        backfill(should_stop=self.cancel.is_set)
                    except Exception:
                        logger.exception("Navidrome import: backfill failed")
            if not st.ready_for_upload(tid):
                self.summary["not_ready"] += 1
                entry["failed"].append(track.get("name") or tid)
                return
            path = st.path_for(tid)
            if path:
                rel = self._put(key, path, st.entry_info(tid) or meta)
                st.mark_uploaded(tid, rel)
                st.save()
                self.summary["from_downloads"] += 1
                entry["sent"] += 1
                return
        pf = self._pf
        ahead = pf is not None and pf.scheduled(tid)     # being / been downloaded ahead by THIS run (P6)
        # 3. A copy an earlier import downloaded and kept (temporary store): upload it, no download.
        if not ahead and self.staging.has(tid) and self.staging.ready_for_upload(tid):
            path = self.staging.path_for(tid)
            if path:
                rel = self._put(key, path, self.staging.entry_info(tid) or {"track": track})
                entry["sent"] += 1
                self._after_temp_upload(tid, rel)
                return
        # 4. Already on the server (uploaded from elsewhere, or the same song under another video): no download.
        found = self._server_hits.pop(tid) if tid in self._server_hits else self._on_server(track)
        if found:
            self.registry.mark(key, server_id=found["id"], album_id=found.get("_album_id") or "",
                               src=source_of(track))
            self.summary["on_server"] += 1
            if ahead:
                # Fetched ahead for nothing: the server has it. Not uploaded, not kept.
                slot = pf.take(tid) if pf is not None else None
                if slot is not None and slot.get("path"):
                    try:
                        self.staging.remove(tid)
                    except Exception:
                        logger.debug("unneeded prefetched copy %s not removed", tid, exc_info=True)
            return
        # 5. Download into the temporary store, upload, check, delete (or keep in Downloaded).
        if tid in self._failed_dl:
            # The same song in another list: do not download (and fail) it all over again. Flagged so
            # it does not count towards MAX_FAILS_IN_A_ROW: no new attempt was made (8 songs that had
            # failed in an earlier list stopped the whole job with «check the connection»).
            self._repeat_fail = True
            raise self._failed_dl[tid]
        try:
            slot = pf.take(tid) if ahead and pf is not None else None
            if slot is not None:
                if slot.get("exc") is not None:
                    raise slot["exc"]
                path = slot["path"]
            else:
                with self._timed("download + tags (yt-dlp)"):
                    path = self.prov.download_track_to(self.staging, track)
        except Exception as exc:
            if not isinstance(exc, (uploader.UploadError, ImportCancelled)):
                self._failed_dl[tid] = exc
            raise
        self.summary["downloaded"] += 1
        if not self.staging.ready_for_upload(tid):
            try:
                self.staging.backfill_tags(info_fn=getattr(self.prov, "_tag_info", None),
                                           should_stop=self.cancel.is_set)
            except Exception:
                logger.exception("Navidrome import: tagging the temporary copy failed")
        if not self.staging.ready_for_upload(tid):
            # Kept in the temporary store: the next run retries the tags, not the download.
            self.summary["not_ready"] += 1
            tool = audio_tags.missing_tool(self.staging.path_for(tid) or path)
            if tool:
                # Every other song would be downloaded for nothing too: stop and say what to install.
                raise uploader.UploadError(_t(NEEDS_TOOL, tool), fatal=True)
            self._record_failure(entry, track, "tags", "the tags could not be written; the next run retries them")
            return
        path = self.staging.path_for(tid) or path
        rel = self._put(key, path, self.staging.entry_info(tid) or {"track": track})
        entry["sent"] += 1
        self._after_temp_upload(tid, rel)

    def _after_temp_upload(self, tid: str, rel: str) -> None:
        """A copy of the temporary store is on the server whole. «Delete temporary»
        on: delete it. Off: move it into YouTube Music's Downloaded (visible there,
        playable offline, never sent again by `u`); if that store is full it stays
        in the temporary store (the user's own downloads are never pruned for it)."""
        if self.delete_temp:
            if self.staging.remove(tid):
                self.summary["deleted_temp"] += 1
            return
        user = getattr(self.prov, "offline", None)
        moved = False
        if user is not None and callable(getattr(user, "adopt", None)):
            try:
                if user.has(tid) and user.path_for(tid):
                    # Downloaded has its own copy, so this one could never move there: it stayed for ever.
                    self.staging.remove(tid)
                    self.summary["kept_in_downloads"] += 1
                    return
                moved = bool(user.adopt(self.staging, tid, uploaded=rel))
            except Exception:
                logger.exception("Navidrome import: keeping %s in Downloaded failed", tid)
        self.summary["kept_in_downloads" if moved else "kept_temp"] += 1

    def _tidy_staging(self) -> None:
        """End of a job: copies left in the temporary store by EARLIER runs that the
        server already has (registry) follow the current choice: deleted, or moved
        into Downloaded. Anything not confirmed on the server is left alone.

        A copy left by a failed import whose song reached the server another way (uploaded from
        another computer, to another WebDAV address) is not in the registry: the server's index,
        by video id, says so. It used to stay for ever when no list of this job had the song."""
        if self.delete_temp:        # files a crash or a failed move left outside the index
            sweep = getattr(self.staging, "clear_unindexed", None)
            if callable(sweep):
                sweep()
        try:
            ids = list(self.staging.ids())
        except Exception:
            return
        index: Dict[str, dict] = self._index or {}
        if (self._index is None and not self.cancelled and not self.aborted
                and any(not self.registry.done("ytmusic:" + str(i)) for i in ids)):
            index = self._server_index()          # not after a stop: the user (or a dead network) is waiting
        for tid in ids:
            key = "ytmusic:" + str(tid)
            e = self.registry.get(key) or {}
            if not self.registry.done(key):
                hit = index.get(str(tid))
                if not hit or not hit.get("id"):
                    continue
                self.registry.mark(key, server_id=hit["id"], album_id=hit.get("_album_id") or "")
            try:
                self._after_temp_upload(str(tid), e.get("path") or "")
            except Exception:
                logger.exception("Navidrome import: tidying the temporary copy %s failed", tid)

    def _link_into_server_store(self) -> int:
        """«Delete temporary» off: every song of YouTube Music's Downloaded that the server has
        (registry ``server_id`` + the library index) becomes also an offline copy of the Subsonic
        provider, by its Navidrome id (``OfflineStore.link_from``: a hard link, no second copy):
        with Subsonic active it shows in Library > Downloaded and plays without network. Deleting
        it there only removes that link (the YouTube Music copy, the registry and the server stay)."""
        st, user = self.server_store, getattr(self.prov, "offline", None)
        if self.delete_temp or st is None or user is None or self.api is None:
            return 0
        try:
            ids = list(user.ids())
        except Exception:
            return 0
        n = 0
        idx = None
        for vid in ids:
            e = self.registry.get("ytmusic:" + str(vid)) or {}
            sid = e.get("server_id")
            if not sid:
                continue
            try:
                if st.has(sid):
                    continue
                if idx is None:
                    idx = self._server_index()
                hit = idx.get(str(vid))
                if not hit or str(hit.get("id")) != str(sid):
                    continue
                if st.link_from(user, vid, as_id=sid, track=hit):
                    n += 1
            except Exception:
                logger.exception("Navidrome import: linking %s into the Subsonic downloads failed", vid)
        if n:
            self.summary["in_server_downloads"] = self.summary.get("in_server_downloads", 0) + n
        return n

    # -- what the server has ---------------------------------------------- #
    def _server_index(self, refresh: bool = False) -> Dict[str, dict]:
        """``{video id: server song}`` from the comment of our uploads: one sweep of
        the library per job (and again after the scan) instead of one search per
        song. {} without a Subsonic server or when the server cannot list."""
        if self.api is None:
            return {}
        if self._index is None or refresh:
            fn = getattr(self.api, "song_index", None)
            try:
                with self._timed("server index"):
                    idx = fn() if callable(fn) else {}
                self._index = dict(idx or {})
                self._index_ok = callable(fn) and bool(getattr(self.api, "last_index_complete", False))
                ids = getattr(self.api, "last_index_ids", None)
                self._index_ids = set(ids) if self._index_ok and ids is not None else None
            except NavidromeError as exc:
                logger.info("Navidrome import: no library index (%s)", exc)
                if self._index is None:
                    self._index = {}
        return self._index

    def _dav_lost(self, rel: str) -> bool:
        """B19: True only when the WebDAV server answers that ``rel`` is not there
        (a download's old «uploaded» mark must not win over the server)."""
        try:
            return not self.dav.exists(rel)
        except Exception:
            logger.debug("Navidrome import: could not check %s on the server", rel, exc_info=True)
            return False

    def _gone_from_server(self, key: str, tid: str) -> bool:
        """B19 (2026-12-02): True when a song the registry gives as sent is no longer
        on the server (its file went to the NAS bin: Navidrome keeps it as «missing»,
        which the Subsonic API never lists). Asked only when the index listed the
        whole library; then the WebDAV file has the last word, so a song that is not
        scanned yet, or not ours, is never sent twice. Any doubt: not gone."""
        if self.api is None:
            return False
        idx = self._server_index()
        if not self._index_ok or tid in idx:
            return False
        e = self.registry.get(key) or {}
        sid = str(e.get("server_id") or "")
        if sid and (self._index_ids is None or sid in self._index_ids):
            return False
        path = str(e.get("path") or "")
        if path:
            try:
                if self.dav.exists(path):
                    return False
            except Exception:
                logger.debug("Navidrome import: could not check %s on the server", path, exc_info=True)
                return False
        elif not sid:
            return False
        logger.info("Navidrome import: %s is no longer on the server; sending it again", key)
        return True

    def _on_server(self, track: dict) -> Optional[dict]:
        if self.api is None:
            return None
        tid = str(track.get("id") or "")
        hit = self._server_index().get(tid)
        if hit:
            return hit
        try:
            with self._timed("search on the server"):
                return self.api.find_song(source_of(track), vid=tid)
        except NavidromeError:
            return None

    def _fill_server_ids(self) -> int:
        """Right after a scan: the server id of every song of the registry that has
        none yet, from the index (no request per song). Saved, so later runs never
        search them again."""
        idx = self._server_index()
        n = 0
        for key in self.registry.without_server_id():
            if not key.startswith("ytmusic:"):
                continue
            hit = idx.get(key.split(":", 1)[1])
            if hit and hit.get("id"):
                self.registry.mark(key, server_id=hit["id"], album_id=hit.get("_album_id") or "")
                n += 1
        if n:
            self.registry.save()
        return n

    MAX_FAILS_IN_A_ROW = 8
    MAX_FAILURES_LISTED = 1000       # per list in the report (a 5000-song import must not make a 5 MB report)

    def _record_failure(self, entry: dict, track: dict, code: str, detail: str = "") -> None:
        """One failed song: its name in ``failed`` (as always) and, bounded, ``failures`` with the
        video id and the reason; the counts per reason go to ``summary['fail_reasons']``."""
        name = track.get("name") or "?"
        entry["failed"].append(name)
        counts = self.summary.setdefault("fail_reasons", {})
        counts[code] = counts.get(code, 0) + 1
        lst = entry.setdefault("failures", [])
        if len(lst) < self.MAX_FAILURES_LISTED:
            lst.append({"title": name, "video_id": str(track.get("id") or ""), "reason": code,
                        "detail": download_reasons.clean_detail(detail), "track": compact_track(track)})
        else:
            entry["failures_truncated"] = True

    # -- progressive import (§4.6) --------------------------------------- #
    def _maybe_progressive(self, entry: dict, tracks: List[dict], i: int) -> None:
        if not self.progressive_every or self.api is None or self.cancel.is_set():
            return
        if entry.get("kind") not in ("playlist", "liked", "albums"):
            return
        if self._sent_now - self._sent_at_flush < self.progressive_every:
            return
        if self._last_scan_at is not None and time.monotonic() - self._last_scan_at < PROGRESSIVE_MIN_GAP_S:
            return
        try:
            self._progressive_flush(entry, tracks[:i])
        except ImportCancelled:
            raise
        except Exception:
            # Never stops the import: the end of the job makes the playlist anyway.
            logger.warning("Navidrome import: progressive step failed", exc_info=True)

    def _progressive_flush(self, entry: dict, done: List[dict]) -> None:
        """Scan once and put what already arrived into the playlist / stars."""
        sent = self._sent_now
        self.progress(_t("Navidrome: adding the songs that arrived to «{}»…", entry["name"]))
        with self._timed("Navidrome scan"):
            ok = self.api.start_scan()
            if ok:
                self.api.wait_scan(should_stop=self.cancel.is_set, timeout=self.scan_timeout)
        self._last_scan_at = time.monotonic()
        self._sent_at_flush = sent
        if not ok:
            return
        self._sent_at_scan = sent
        self._server_index(refresh=True)
        self._fill_server_ids()
        scratch = {"name": entry["name"], "missing_on_server": []}
        missing = self.summary["missing_on_server"]
        with self._timed("playlists and stars"):
            songs, albums = self._server_ids(done, scratch)
        self.summary["missing_on_server"] = missing       # counted once, at the end
        try:
            if entry["kind"] == "playlist" and songs:
                self._playlist(entry["name"], entry.get("retry_key"), songs)
            elif entry["kind"] == "liked":
                todo = [x for x in songs if ("s", x) not in self._starred_now]
                if todo and self.api.star(songs=todo) is not False:
                    self._starred_now.update(("s", x) for x in todo)
            elif entry["kind"] == "albums":
                todo_al = [x for x in albums if ("a", x) not in self._starred_now]
                if todo_al and self.api.star(albums=todo_al) is not False:
                    self._starred_now.update(("a", x) for x in todo_al)
        except NavidromeError as exc:
            logger.info("Navidrome import: progressive playlist/stars failed: %s", exc)
        entry["progressive_steps"] = entry.get("progressive_steps", 0) + 1
        self.registry.save()

    def _send_all(self, tracks: List[dict], entry: dict) -> None:
        n = len(tracks)
        self._pf = _Prefetcher(self, self.parallel) if self.parallel > 1 else None
        try:
            self._send_all_from(tracks, entry, n)
        finally:
            pf, self._pf = self._pf, None
            if pf is not None:
                pf.close()
            self._server_hits.clear()
            self.registry.save()

    def _keep_unreached(self, entry: dict, tracks: List[dict], start: int) -> None:
        """A RETRY that stops: the songs of this list from ``start`` on that got no new outcome
        keep their old failure record (``not_reached``), so the next retry still has them."""
        src = self._retry_src.get(id(entry))
        if src is None:
            return
        seen = {str(f.get("video_id")) for f in entry.get("failures") or []}
        lst = entry.setdefault("failures", [])
        for t in tracks[start:]:
            vid = str(t.get("id") or "")
            if not vid or vid in seen:
                continue
            seen.add(vid)
            old = dict(src.get(vid) or {"title": t.get("name") or "?", "video_id": vid, "reason": "other",
                                        "detail": "", "track": compact_track(t)})
            old["not_reached"] = True
            lst.append(old)
            entry["not_reached"] = entry.get("not_reached", 0) + 1

    def _stop_if_all_fail(self, entry: dict, tracks: List[dict], i: int, exc: BaseException) -> None:
        """Everything failing one after another is not the songs: the network, YouTube, yt-dlp or a
        server that refuses every upload (it used to download and lose hundreds, one by one)."""
        self._fail_run = getattr(self, "_fail_run", 0) + 1
        if self._fail_run >= self.MAX_FAILS_IN_A_ROW:
            self.aborted = _t("{} songs in a row failed (last: {}). Check the connection and try again: "
                              "what already arrived stays.", self._fail_run, str(exc)[:120] or type(exc).__name__)
            self._keep_unreached(entry, tracks, i)
            raise ImportCancelled()

    def _send_all_from(self, tracks: List[dict], entry: dict, n: int) -> None:
        for i, t in enumerate(tracks, 1):
            try:
                self._check_cancel()
            except ImportCancelled:
                self._keep_unreached(entry, tracks, i - 1)
                raise
            self.progress(_t("{} {}/{}: {}", _section_label(entry), i, n, t.get("name") or ""))
            self._repeat_fail = False
            try:
                self._prefetch_from(tracks, i - 1)
            except Exception:
                logger.debug("prefetch scheduling failed", exc_info=True)
            try:
                self._send(t, entry)
                self._errors_in_row = 0
                self._fail_run = 0
                self._maybe_progressive(entry, tracks, i)
            except uploader.UploadError as exc:
                self._record_failure(entry, t, "upload", download_reasons.clean_detail(str(exc)))
                self.summary["failed"] += 1
                if getattr(exc, "fatal", False):
                    self.aborted = str(exc)
                    self._keep_unreached(entry, tracks, i)
                    raise ImportCancelled()
                self._stop_if_all_fail(entry, tracks, i, exc)
            except ImportCancelled:
                self._keep_unreached(entry, tracks, i - 1)
                raise
            except Exception as exc:
                code, detail = download_reasons.reason_of(exc)
                logger.warning("Navidrome import: %r failed [%s]: %s: %s", t.get("name"), code, type(exc).__name__, detail)
                if code in DEGRADE_REASONS:
                    self._degrade(code)
                self._record_failure(entry, t, code, detail)
                self.summary["failed"] += 1
                if not getattr(self, "_repeat_fail", False):
                    self._stop_if_all_fail(entry, tracks, i, exc)
            finally:
                if i % 10 == 0:
                    self.registry.save()

    # -- on the server --------------------------------------------------- #
    def _server_ids(self, tracks: List[dict], entry: dict):
        """``(song ids, album ids)`` on the server, in the playlist's order."""
        songs, albums = [], []
        for t in tracks:
            key = "ytmusic:" + str(t.get("id") or "")
            e = self.registry.get(key)
            if not e:
                continue
            hit = self._server_index().get(str(t.get("id") or ""))
            if hit and hit.get("id") and hit["id"] != e.get("server_id"):
                # The index is the server now: a missing or stale id is corrected.
                self.registry.mark(key, server_id=hit["id"], album_id=hit.get("_album_id") or "")
                e = self.registry.get(key) or e
            sid = e.get("server_id")
            if not sid:
                try:
                    found = self.api.find_song(e.get("src") or source_of(t), e.get("path") or "",
                                               vid=str(t.get("id") or ""))
                except NavidromeError:
                    found = None
                if found:
                    sid = found["id"]
                    self.registry.mark(key, server_id=sid, album_id=found.get("_album_id") or "")
                    e = self.registry.get(key) or e
            if sid:
                songs.append(str(sid))
                if e.get("album_id"):
                    albums.append(str(e["album_id"]))
            else:
                self.summary["missing_on_server"] += 1
                entry["missing_on_server"].append(t.get("name") or "?")
        return _dedupe(songs), _dedupe(albums)

    def _finish(self, groups) -> None:
        if self.api is None:
            for entry, _t2, _a, _k in groups:
                entry["result"] = _t("uploaded; set the Subsonic server in Settings to create playlists and stars")
            return
        if self._sent_now > self._sent_at_scan and not self._scan_done:
            self.progress(_t("Navidrome is scanning the new songs…"))
            with self._timed("Navidrome scan"):
                self.scanned = self.api.start_scan()
                if self.scanned:
                    # After a stop the user is waiting for «Stopping…» to end: a shorter wait
                    # (what is not scanned yet is found by the next run).
                    self.api.wait_scan(should_stop=lambda: self.cancel.is_set() and not self._finishing,
                                       timeout=(min(self.scan_timeout, self.STOP_SCAN_TIMEOUT) if self._finishing
                                                else self.scan_timeout))
            self._scan_done = True      # a stop during the steps below does not scan (and wait) twice
            self._server_index(refresh=True)
            self._check_cancel()
        self._fill_server_ids()
        for entry, tracks, artists, pl_key in groups:
            self._check_cancel()
            self.progress(_t("Navidrome: {}…", _section_label(entry)))
            try:
                if entry["kind"] == "artists":
                    ids = []
                    for name in artists:
                        try:
                            aid = self.api.find_artist(name)
                        except NavidromeError:
                            aid = None
                        if aid:
                            ids.append(aid)
                        else:
                            entry["missing_on_server"].append(name)
                    if ids:
                        self.api.star(artists=ids)
                    entry["songs"] = len(artists)
                    entry["result"] = _t("{} of {} artists starred", len(ids), len(artists))
                    continue
                with self._timed("playlists and stars"):
                    songs, albums = self._server_ids(tracks, entry)
                entry["songs"] = len(tracks)
                if entry["kind"] == "playlist":
                    entry["result"] = self._playlist(entry["name"], pl_key, songs)
                elif entry["kind"] == "liked":
                    todo = [x for x in songs if ("s", x) not in self._starred_now]
                    if todo:
                        self.api.star(songs=todo)
                    entry["result"] = _t("{} songs starred", len(songs))
                elif entry["kind"] == "albums":
                    todo_al = [x for x in albums if ("a", x) not in self._starred_now]
                    if todo_al:
                        self.api.star(albums=todo_al)
                    entry["albums"] = len(albums)          # the report's «songs» counts the songs OF these albums
                    entry["result"] = _t("{} albums starred ({} songs)", len(albums), len(tracks))
            except NavidromeError as exc:
                entry["result"] = str(exc)
                self.summary["failed"] += 1
            finally:
                self.registry.save()

    def _playlist(self, name: str, pl_key: Optional[str], songs: List[str]) -> str:
        # A list without a source key (a link): the playlist this run already made, so a
        # progressive step and the end do not create two (§4.6).
        pid = self.registry.playlist(pl_key) if pl_key else self._run_playlists.get(name)
        have = self.api.playlist_song_ids(pid) if pid else None
        adopted = False
        new_name = name
        if have is None and songs:
            # Not known (registry lost / first import of a playlist that is already on the server /
            # the registered one was deleted): reuse a server playlist with the same name instead of
            # creating a second one. Ones already tied to another source playlist, or used earlier in
            # this run, are skipped, so two different playlists that share a name are never merged.
            # With «suffix» on, a name whose playlists all belong to other sources moves on to
            # « (2)», « (3)»… (reused the same way, so a re-import finds its own « (2)» again).
            taken = self.registry.playlist_ids() | self._claimed
            for n in range(1, (MAX_NAME_SUFFIX if self.suffix_same_name else 1) + 1):
                cand_name = suffixed(name, n)
                cands = self.api.find_playlists(cand_name)
                for cand in cands:
                    if cand in taken:
                        continue
                    have = self.api.playlist_song_ids(cand)
                    if have is not None:
                        pid, adopted = cand, True
                        break
                if have is not None or not cands:
                    new_name = cand_name
                    break
        if have is None:
            if not songs:
                return _t("no song found on the server yet; run the import again after the scan")
            pid = self.api.create_playlist(new_name, songs)
            if pid and pl_key:
                self.registry.set_playlist(pl_key, pid)
            if pid and not pl_key:
                self._run_playlists[name] = str(pid)
            if pid:
                self._claimed.add(str(pid))
            if not pid:
                return _t("the server did not create the playlist")
            if new_name != name:
                return _t("playlist created as «{}» with {} songs", new_name, len(songs))
            return _t("playlist created with {} songs", len(songs))
        self._claimed.add(str(pid))
        new = [s for s in songs if s not in set(have)]
        if new:
            self.api.add_to_playlist(pid, new)
        if not pl_key and pid:
            self._run_playlists[name] = str(pid)
        if adopted and pl_key:
            # Only once the server took the songs: a playlist we cannot write to must not stay
            # tied to this source for every later run.
            self.registry.set_playlist(pl_key, pid)
        if adopted:
            return _t("playlist already on the server, reused: {} songs added", len(new))
        return _t("playlist updated: {} songs added", len(new))

    # -- the job ---------------------------------------------------------- #
    def run(self, selection: List[dict], retry: Optional[List[dict]] = None) -> dict:
        """Import ``selection``; or, with ``retry`` (``retry_items`` of the last report), send ONLY
        those songs again: nothing is read from Spotify / YouTube Music, the video index and the
        upload registry skip what is already on the server, and the playlists are updated through
        the same reuse as always (no new duplicates)."""
        groups = []
        started = 0
        retry = list(retry or [])
        r_started = 0
        try:
            for it in retry:
                self._check_cancel()
                r_started += 1
                entry = self._entry(it["kind"], it["name"])
                entry["songs"] = len(it["tracks"])
                entry["retry_key"] = it.get("retry_key")
                self._retry_src[id(entry)] = {str(f.get("video_id") or (f.get("track") or {}).get("id")): f
                                              for f in it.get("failures") or [] if isinstance(f, dict)}
                groups.append((entry, it["tracks"], [], it.get("retry_key")))
                self._send_all(it["tracks"], entry)
            for sel in selection:
                self._check_cancel()
                started += 1
                n_items = len(self.items)
                try:
                    entry, tracks, artists, pl_key = self._collect(sel)
                except ImportCancelled:
                    raise
                except Exception as exc:
                    logger.warning("Navidrome import: %s failed: %s: %s", sel.get("kind"), type(exc).__name__, str(exc)[:200])
                    entry = (self.items[-1] if len(self.items) > n_items
                             else self._entry(str(sel.get("kind")), sel.get("name") or str(sel.get("kind"))))
                    entry["result"] = _t("could not read it: {}", type(exc).__name__)
                    self.summary["failed"] += 1
                    continue
                entry["songs"] = len(tracks) or len(artists)
                # Added BEFORE sending: if the job stops half-way (lost connection, too many failures)
                # the playlist is still made with the songs that did arrive.
                entry["retry_key"] = pl_key
                groups.append((entry, tracks, artists, pl_key))
                self._send_all(tracks, entry)
            self._finish(groups)
        except ImportCancelled:
            self.cancelled = not self.aborted
            for it in retry[r_started:]:          # retried lists never reached: their songs stay to retry
                e = self._entry(it["kind"], it["name"])
                e["songs"] = len(it["tracks"])
                e["retry_key"] = it.get("retry_key")
                e["result"] = _t("not started (the job stopped before it)")
                self._retry_src[id(e)] = {str(f.get("video_id") or (f.get("track") or {}).get("id")): f
                                          for f in it.get("failures") or [] if isinstance(f, dict)}
                self._keep_unreached(e, it["tracks"], 0)
            for sel in selection[started:]:       # never reached: say so, do not let them vanish from the report
                e = self._entry(str(sel.get("kind")), sel.get("name") or str(sel.get("id") or sel.get("kind")))
                e["result"] = _t("not started (the job stopped before it)")
            if groups and self.api is not None:
                # Stopped (by an error or by the user): what is on the server is not lost, so the
                # playlists / stars of what arrived are still made (best effort, a stop does not
                # interrupt this last step).
                self._finishing = True
                try:
                    self._finish(groups)
                except Exception:
                    logger.warning("Navidrome import: the playlists could not be made after the stop", exc_info=True)
        finally:
            self._tidy_staging()
            self._link_into_server_store()
            self.registry.save()
            if self._matcher is not None:
                try:
                    self._matcher.save()
                except Exception:
                    logger.debug("matcher save failed", exc_info=True)
        return self.result()

    def result(self) -> dict:
        return {"summary": dict(self.summary), "timings": dict(self.timings), "cancelled": self.cancelled, "aborted": self.aborted,
                "scanned": self.scanned, "items": self.items}
