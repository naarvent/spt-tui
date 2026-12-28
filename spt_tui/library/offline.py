"""Offline copies of tracks (YouTube Music and Subsonic), with a size cap.

Where: ``<CACHE_DIR>/offline/<provider>/`` (``CACHE_DIR`` is ``platform_support.data_dir``:
e.g. ``~/.local/share/spt-tui/offline/ytmusic/`` and ``…/offline/subsonic/``), one audio
file per track plus ``index.json``:

    {"version": 1, "tracks": {"<track id>": {"file": "<name>", "size": <bytes>,
                                             "added": <ts>, "used": <ts>,
                                             "track": {minimal track dict}}}}

Downloads are written to ``.partial/`` first and moved in only when complete,
so an interrupted download never looks like a finished one.

Cap: ``offline_max_bytes`` in ``spt_config.json`` (Settings > Offline
downloads, "1 GB" by default, 50 MB – 64 GB). When a new file would go over
it, the least recently used copies (``used`` = last played or added) are
deleted first. A single file bigger than the whole cap is refused.

Nothing here touches the network: the provider downloads (``_download_file``)
and hands the finished file to :meth:`OfflineStore.add`.
"""
from __future__ import annotations

import hashlib
import os
import re
import shutil
import subprocess
import threading
import time
import uuid
from typing import Callable, Dict, List, Optional, Tuple

from . import audio_tags
from .. import config
from ..config import logger
from .local_library import atomic_write_json, minimal_track
from ..i18n import t as _t

OFFLINE_DEFAULT_BYTES = 1024 * 1024 * 1024                 # 1 GB
OFFLINE_MIN_BYTES = 50 * 1024 * 1024                       # 50 MB
OFFLINE_MAX_BYTES_LIMIT = 64 * 1024 * 1024 * 1024          # 64 GB
CONFIG_KEY = "offline_max_bytes"
_SAFE_RE = re.compile(r"[^A-Za-z0-9_.-]")


def probe_duration_ms(path: str, *, timeout: float = 10.0) -> int:
    """Duration of a local audio file in ms via ffprobe (0 if unknown, no
    ffprobe or any error). Reads the container header only: fast, no network."""
    exe = shutil.which("ffprobe")
    if not exe or not path or not os.path.isfile(path):
        return 0
    try:
        out = subprocess.run([exe, "-v", "error", "-show_entries", "format=duration",
                              "-of", "default=noprint_wrappers=1:nokey=1", path],
                             capture_output=True, text=True, timeout=timeout, check=False)
        val = float((out.stdout or "").strip().splitlines()[0])
        return int(round(val * 1000)) if val > 0 else 0
    except Exception:
        return 0


def parse_clock(text) -> int:
    """'3:05' / '1:02:03' -> ms (0 if not a clock)."""
    try:
        secs = 0
        for part in str(text or "").strip().split(":"):
            secs = secs * 60 + int(part)
        return secs * 1000 if ":" in str(text or "") else 0
    except ValueError:
        return 0


TAG_LEVEL = 4     # 4 = with the disc number of multi-disc albums (3 = album data and genre, 2 = no genre yet: each retagged once); 1 = only the basics (lookup failed): retried later


def _info_to_store(info: Optional[dict]) -> dict:
    """The part of the provider's data worth keeping in the index (no bytes)."""
    return {k: v for k, v in (info or {}).items() if k not in ("cover", "cover_mime", "_incomplete")}


def _level_for(info: Optional[dict]) -> int:
    """Tag level a copy reaches with this data: 1 = no album data (lookup failed);
    one below TAG_LEVEL = album data but an optional lookup (genre / disc) failed,
    so it is retried later; TAG_LEVEL = everything."""
    if info is None:
        return 1
    return TAG_LEVEL - 1 if info.get("_incomplete") else TAG_LEVEL


class OfflineError(RuntimeError):
    """A download could not be stored (safe to show)."""


def offline_root(provider_name: str) -> str:
    return os.path.join(config.CACHE_DIR, "offline", provider_name)


_SHARED_STORES: Dict[str, "OfflineStore"] = {}
_SHARED_LOCK = threading.Lock()


def shared_store(provider_name: str, *, tag_files: bool = False) -> "OfflineStore":
    """The process-wide store of ``provider_name``'s default folder.

    Every store keeps its index in memory and writes it whole on save, so two
    instances on the same folder overwrite each other's changes. Two provider
    instances of one name can live together (the active one, the copy the
    unified search makes, the one a Send to Navidrome job keeps while the user
    switches provider): they must share ONE store. Keyed by the folder, so a
    different CACHE_DIR (tests) gets a store of its own."""
    root = os.path.abspath(offline_root(provider_name))
    with _SHARED_LOCK:
        st = _SHARED_STORES.get(root)
        if st is None or st.tag_files != bool(tag_files):
            st = _SHARED_STORES[root] = OfflineStore(provider_name, tag_files=tag_files)
        return st


def configured_limit() -> int:
    """The cap from spt_config.json, clamped to the allowed range."""
    cfg = config.LOCAL_CFG if isinstance(config.LOCAL_CFG, dict) else {}
    try:
        n = int(cfg.get(CONFIG_KEY) or OFFLINE_DEFAULT_BYTES)
    except (TypeError, ValueError, OverflowError):      # Infinity in the JSON (F3B-10)
        n = OFFLINE_DEFAULT_BYTES
    return max(OFFLINE_MIN_BYTES, min(OFFLINE_MAX_BYTES_LIMIT, n))


def safe_name(track_id: str) -> str:
    """A file-system safe, collision-free stem for a track id."""
    s = str(track_id or "")
    clean = _SAFE_RE.sub("_", s)[:80] or "track"
    if clean != s:
        clean += "-" + hashlib.sha1(s.encode("utf-8")).hexdigest()[:8]
    return clean


class OfflineStore:
    def __init__(self, provider_name: str, *, root: Optional[str] = None,
                 max_bytes: Optional[int] = None, now: Callable[[], float] = time.time,
                 tag_files: bool = False):
        self.provider = provider_name
        self.tag_files = bool(tag_files)      # write title/artist/album into new files
        self.root = root or offline_root(provider_name)
        self._fixed_limit = max_bytes
        self._now = now
        self._lock = threading.RLock()
        self._backfill_lock = threading.Lock()     # one tag backfill at a time (see backfill_tags)
        self._index: Optional[Dict[str, dict]] = None

    # -- index ----------------------------------------------------------- #
    @property
    def index_path(self) -> str:
        return os.path.join(self.root, "index.json")

    @property
    def partial_dir(self) -> str:
        return os.path.join(self.root, ".partial")

    @property
    def limit(self) -> int:
        return int(self._fixed_limit) if self._fixed_limit else configured_limit()

    def _load(self) -> Dict[str, dict]:
        if self._index is not None:
            return self._index
        data = {}
        try:
            import json
            with open(self.index_path, "r", encoding="utf-8") as fh:
                raw = json.load(fh)
            if raw is None:
                raw = {}
            data = raw.get("tracks", {}) if isinstance(raw, dict) else None
            if not isinstance(data, dict):
                # Valid JSON of another shape (a list, "tracks" not an object):
                # as broken as unreadable JSON, not "empty" (F3B-2).
                raise ValueError("offline index of an unexpected shape")
        except FileNotFoundError:
            data = {}
        except Exception:
            logger.exception("offline index unreadable; starting empty")
            data = {}
            # Keep the broken file: the next save rewrites the index empty and
            # the copies on disk would be lost track of for good (D13).
            try:
                shutil.copyfile(self.index_path, self.index_path + ".bad")
                logger.warning("offline index kept as %s.bad", self.index_path)
            except OSError:
                logger.debug("could not keep the unreadable offline index", exc_info=True)
            # ...and rebuild it from the copies in the folder, so they still
            # count for the size cap, get pruned and play offline (D13).
            data = self._rebuild_from_files()
            self._index = data
            if data:
                logger.warning("offline index rebuilt from %d file(s) in %s", len(data), self.root)
                try:
                    self._save()
                except Exception:
                    logger.exception("offline index save failed after rebuilding it")
        clean = {k: self._clean_entry(v) for k, v in data.items() if isinstance(v, dict) and v.get("file")}
        self._index = {k: v for k, v in clean.items() if v["file"]}
        return self._index

    @staticmethod
    def _clean_entry(e: dict) -> dict:
        """One index entry with numbers that are numbers (an index edited by hand
        or written by another version: "size": "12MB" broke the cap, prune and
        add, F3B-9) and a bare file name (never a path out of the folder, F3B-11)."""
        e = dict(e)
        for k in ("size", "used", "added"):
            if k in e:
                try:
                    v = float(e[k])
                    e[k] = v if v == v and abs(v) != float("inf") else 0
                except (TypeError, ValueError):
                    e[k] = 0
        if "size" in e:
            e["size"] = int(e["size"])
        e["file"] = os.path.basename(str(e.get("file") or ""))
        return e

    def _rebuild_from_files(self) -> Dict[str, dict]:
        """An index made from the audio files in ``root`` (D13). The id is the
        file stem (``safe_name`` keeps a safe id as it is; a hashed one cannot
        be reversed and is kept only for the cap, see ``add``). Title, artist
        and album come from the file's tags when it has them (then it is not
        re-tagged); otherwise the stem is the title and the tag backfill runs."""
        out: Dict[str, dict] = {}
        try:
            names = sorted(os.listdir(self.root))
        except OSError:
            return out
        for name in names:
            path = os.path.join(self.root, name)
            stem, ext = os.path.splitext(name)
            if (name.startswith(".") or not ext or ext in (".json", ".bad", ".tmp", ".part")
                    or name.startswith("index.json") or not os.path.isfile(path)):
                continue
            try:
                st = os.stat(path)
            except OSError:
                continue
            if st.st_size <= 0:
                continue
            tags = {}
            try:
                import mutagen  # optional; also used to write the tags
                f = mutagen.File(path, easy=True)
                if f is not None and f.tags:
                    tags = {k: (f.tags.get(k) or [""])[0] for k in ("title", "artist", "album")}
            except Exception:
                logger.debug("offline rebuild: no tags for %s", name, exc_info=True)
            track = {"id": stem, "name": tags.get("title") or stem,
                     "artists": [{"name": tags["artist"]}] if tags.get("artist") else [],
                     "album": {"name": tags.get("album") or ""}}
            e = {"file": name, "size": int(st.st_size), "added": float(st.st_mtime),
                 "used": float(st.st_mtime), "track": minimal_track(track)}
            if tags.get("title"):
                e["tagged"] = TAG_LEVEL
            out[stem] = e
        return out

    def _save(self) -> None:
        os.makedirs(self.root, exist_ok=True)
        atomic_write_json(self.index_path, {"version": 1, "tracks": self._load()})

    def _file(self, entry: dict) -> str:
        return os.path.join(self.root, os.path.basename(str(entry.get("file") or "")))

    # -- queries --------------------------------------------------------- #
    def path_for(self, track_id) -> Optional[str]:
        """The local file of ``track_id`` if it is really there (a file deleted
        by hand drops its index entry)."""
        if not track_id:
            return None
        with self._lock:
            e = self._load().get(str(track_id))
            if not e:
                return None
            p = self._file(e)
            if os.path.isfile(p):
                return p
            self._load().pop(str(track_id), None)
            try:
                self._save()
            except Exception:
                logger.exception("offline index save failed")
            return None

    def has(self, track_id) -> bool:
        if not track_id:
            return False
        with self._lock:
            return str(track_id) in self._load()

    def ids(self) -> List[str]:
        with self._lock:
            return list(self._load().keys())

    def track(self, track_id) -> Optional[dict]:
        """Stored metadata of one copy (None if there is none)."""
        with self._lock:
            e = self._load().get(str(track_id or ""))
            return dict(e.get("track") or {"id": str(track_id)}) if e else None

    def tracks(self) -> List[dict]:
        """Stored tracks, most recently used first (for an offline listing)."""
        with self._lock:
            items = sorted(self._load().items(), key=lambda kv: -float(kv[1].get("used") or 0))
            return [dict(v.get("track") or {"id": k}) for k, v in items]

    def entries(self) -> List[dict]:
        """Every copy with its bookkeeping, newest download first:
        ``{"track", "added" (ts), "used" (ts), "size" (bytes)}``."""
        with self._lock:
            items = sorted(self._load().items(), key=lambda kv: -float(kv[1].get("added") or 0))
            return [{"track": dict(v.get("track") or {"id": k}), "added": float(v.get("added") or 0),
                     "used": float(v.get("used") or 0), "size": int(v.get("size") or 0)} for k, v in items]

    def total_bytes(self) -> int:
        with self._lock:
            return sum(int(e.get("size") or 0) for e in self._load().values())

    # -- changes --------------------------------------------------------- #
    def touch(self, track_id) -> None:
        with self._lock:
            e = self._load().get(str(track_id))
            if e is None:
                return
            e["used"] = self._now()
            try:
                self._save()
            except Exception:
                logger.debug("offline index touch failed")

    PARTIAL_STALE_S = 6 * 3600

    def new_partial(self, track_id) -> str:
        """Base path (no extension) for a download in progress. Its own for every download: two of the
        same track at once (an import and the user) shared it, and the one that failed deleted the
        other's half-written file."""
        os.makedirs(self.partial_dir, exist_ok=True)
        if not getattr(self, "_partials_swept", False):
            self._partials_swept = True
            self.clear_stale_partials()
        return os.path.join(self.partial_dir, f"{safe_name(track_id)}~{uuid.uuid4().hex[:8]}")

    def clear_stale_partials(self, max_age_s: Optional[float] = None) -> int:
        """Delete leftovers in ``.partial/`` older than ``max_age_s`` (a download
        killed with the app, a failed move): they are outside the cap and stayed
        for ever (L2-3). Recent ones are kept: another running copy of the app
        may be writing them. Returns how many were removed. Never raises."""
        age = self.PARTIAL_STALE_S if max_age_s is None else float(max_age_s)
        n = 0
        try:
            names = os.listdir(self.partial_dir)
        except OSError:
            names = []
        now = time.time()
        # Also the retag work copies (.tagwork/) of a backfill killed half-way (F3B-11).
        try:
            work = [os.path.join(".tagwork", x) for x in os.listdir(os.path.join(self.root, ".tagwork"))]
        except OSError:
            work = []
        for name in names + work:
            path = (os.path.join(self.root, name) if name.startswith(".tagwork")
                    else os.path.join(self.partial_dir, name))
            try:
                if os.path.isfile(path) and now - os.path.getmtime(path) > age:
                    os.remove(path)
                    n += 1
            except OSError:
                continue
        if n:
            logger.info("offline: removed %d stale partial download(s)", n)
        return n

    def clear_unindexed(self, max_age_s: Optional[float] = None) -> int:
        """Delete files in the store's folder that no entry names (nothing can play, send or
        delete them). Only for a store that is all the app's own, like the import's temporary one.
        Recent ones are kept, as with partials. Returns how many were removed. Never raises."""
        age = self.PARTIAL_STALE_S if max_age_s is None else float(max_age_s)
        n, now = 0, time.time()
        with self._lock:
            known = {e.get("file") for e in self._load().values()}
            try:
                names = os.listdir(self.root)
            except OSError:
                return 0
            for name in names:
                path = os.path.join(self.root, name)
                ext = os.path.splitext(name)[1]
                if (name in known or name.startswith((".", "index.json")) or not ext
                        or ext in (".json", ".bad", ".tmp")):
                    continue
                try:
                    if os.path.isfile(path) and now - os.path.getmtime(path) > age:
                        os.remove(path)
                        n += 1
                except OSError:
                    continue
        if n:
            logger.info("offline: removed %d file(s) outside the index", n)
        return n

    def add(self, track: dict, src_path: str, info: Optional[dict] = None) -> str:
        """Move a finished download in, record it and prune to the cap.
        Returns the stored path. Raises OfflineError if the file is missing
        or bigger than the whole cap (it is deleted then)."""
        tid = str((track or {}).get("id") or "")
        if not tid:
            raise OfflineError(_t("track without id"))
        if not src_path or not os.path.isfile(src_path):
            raise OfflineError(_t("the download produced no file"))
        level = 0
        if self.tag_files:
            new_path, tagged = audio_tags.write_tags_ex(src_path, track, info)
            if new_path:
                src_path = new_path          # a .webm becomes .opus
                if tagged:                   # remuxed but untagged stays at level 0: retried later
                    level = _level_for(info)
        size = os.path.getsize(src_path)
        if size <= 0:
            os.remove(src_path)
            raise OfflineError(_t("the download is empty"))
        if size > self.limit:
            os.remove(src_path)
            raise OfflineError(_t("the file ({}) is bigger than the offline limit ({})", config.format_size(size), config.format_size(self.limit)))
        ext = os.path.splitext(src_path)[1][:8] or ".audio"
        name = safe_name(tid) + ext
        with self._lock:
            os.makedirs(self.root, exist_ok=True)
            old = self._load().get(tid)
            if old and old.get("file") != name:
                self._unlink(old)
            # An entry rebuilt from the folder (D13) may hold this same file
            # under its stem as id: drop it, the file is about to be replaced.
            for k in [k for k, e in self._load().items() if k != tid and e.get("file") == name]:
                self._load().pop(k, None)
            dest = os.path.join(self.root, name)
            shutil.move(src_path, dest)
            now = self._now()
            self._load()[tid] = {"file": name, "size": size, "added": now, "used": now,
                                 "track": minimal_track(track)}
            if level:
                self._load()[tid]["tagged"] = level
            if info:
                self._load()[tid]["info"] = _info_to_store(info)
            removed = self.prune(keep=tid)
            self._save()
        if removed:
            logger.info("offline: pruned %d old copies to stay under %s", len(removed),
                        config.format_size(self.limit))
        return dest

    def _unlink(self, entry: dict) -> None:
        try:
            os.remove(self._file(entry))
        except FileNotFoundError:
            pass
        except Exception:
            logger.exception("offline: could not delete %s", entry.get("file"))

    def remove(self, track_id) -> bool:
        with self._lock:
            e = self._load().pop(str(track_id), None)
            if e is None:
                return False
            self._unlink(e)
            self._save()
            return True

    def link_from(self, other: "OfflineStore", other_id, *, as_id, track: dict) -> bool:
        """Make ``other``'s copy of ``other_id`` an offline copy of THIS store too, under
        ``as_id`` with ``track`` as its metadata (2026-11-26: a song Send to Navidrome kept in
        YouTube Music's Downloaded becomes a download of the Subsonic provider, by its
        Navidrome id, so it shows in Downloaded and plays without network with Subsonic active).

        A hard link: no second copy on disk; deleting either entry later only removes that
        name, the other keeps the file. Where a hard link is not possible (another file system)
        it is copied. Only when it fits under this store's cap without pruning anything, and
        never over a copy this store already has. False = nothing done."""
        aid, oid = str(as_id or ""), str(other_id or "")
        if not aid or not oid or other is self or not isinstance(track, dict):
            return False
        with other._lock:
            e = other._load().get(oid)
            src = other._file(e) if e else ""
        if not e or not os.path.isfile(src):
            return False
        try:
            size = os.path.getsize(src)
        except OSError:
            return False
        ext = os.path.splitext(str(e.get("file") or ""))[1][:8] or ".audio"
        name = safe_name(aid) + ext
        with self._lock:
            idx = self._load()
            if aid in idx and self.path_for(aid):
                return False
            if sum(int(v.get("size") or 0) for k, v in idx.items() if k != aid) + size > self.limit:
                return False
            os.makedirs(self.root, exist_ok=True)
            dest = os.path.join(self.root, name)
            try:
                if os.path.exists(dest):
                    os.remove(dest)
                try:
                    os.link(src, dest)
                except OSError:
                    shutil.copyfile(src, dest)
            except OSError:
                logger.exception("offline: could not link %s into %s", src, self.root)
                return False
            now = self._now()
            idx[aid] = {"file": name, "size": size, "added": now, "used": now,
                        "track": dict(minimal_track(dict(track, id=aid))), "linked_from": f"{other.provider}:{oid}"}
            if e.get("tagged"):
                idx[aid]["tagged"] = e["tagged"]
            self._save()
        return True

    def adopt(self, other: "OfflineStore", track_id, *, uploaded: Optional[str] = None) -> bool:
        """Move ``track_id``'s copy from ``other`` (Send to Navidrome's temporary
        store) into this one (YouTube Music's Downloaded), with its tags, info and,
        when given, where it was uploaded (so `u` does not send it again).

        Only when it fits under this store's cap WITHOUT pruning: a kept import
        copy must never push the user's own downloads out. Also not when this
        store has its own copy already. False = nothing moved (it stays in
        ``other``)."""
        tid = str(track_id or "")
        if not tid or other is self:
            return False
        with other._lock:
            e = other._load().get(tid)
            src = other._file(e) if e else ""
        if not e or not os.path.isfile(src):
            return False
        try:
            size = int(e.get("size") or 0) or os.path.getsize(src)
        except OSError:
            return False
        ext = os.path.splitext(str(e.get("file") or ""))[1][:8] or ".audio"
        name = safe_name(tid) + ext
        with self._lock:
            idx = self._load()
            if tid in idx and self.path_for(tid):
                return False
            if sum(int(v.get("size") or 0) for k, v in idx.items() if k != tid) + size > self.limit:
                return False
            os.makedirs(self.root, exist_ok=True)
            dest = os.path.join(self.root, name)
            try:
                shutil.move(src, dest)
            except OSError:
                logger.exception("offline: could not move %s into %s", src, self.root)
                return False
            now = self._now()
            new = dict(e, file=name, size=size, used=now)
            new.setdefault("added", now)
            if uploaded:
                new["uploaded"] = {"path": uploaded, "at": now}
            idx[tid] = new
            self._save()
        with other._lock:
            other._load().pop(tid, None)
            other._save()
        return True

    def prune(self, keep: Optional[str] = None, limit: Optional[int] = None) -> List[str]:
        """Delete least-recently-used copies until the total fits ``limit``
        (default: the cap). ``keep`` is never deleted. Returns removed ids."""
        cap = self.limit if limit is None else int(limit)
        removed = []
        with self._lock:
            idx = self._load()
            total = sum(int(e.get("size") or 0) for e in idx.values())
            for tid, e in sorted(idx.items(), key=lambda kv: float(kv[1].get("used") or 0)):
                if total <= cap:
                    break
                if tid == keep:
                    continue
                self._unlink(e)
                total -= int(e.get("size") or 0)
                removed.append(tid)
            for tid in removed:
                idx.pop(tid, None)
            if removed and limit is not None:
                self._save()
        return removed

    def missing_durations(self) -> List[str]:
        with self._lock:
            return [k for k, e in self._load().items()
                    if not int(((e.get("track") or {}).get("duration_ms")) or 0)]

    def set_duration(self, track_id, duration_ms: int, *, save: bool = True) -> bool:
        with self._lock:
            e = self._load().get(str(track_id))
            if not e or not duration_ms:
                return False
            e.setdefault("track", {"id": str(track_id)})["duration_ms"] = int(duration_ms)
            if save:
                self._save()
            return True

    def backfill_durations(self, probe: Callable[[str], int] = None,
                           should_stop: Callable[[], bool] = None) -> int:
        """Fill ``duration_ms`` of copies stored without it by probing their
        file (no re-download). Saves the index once at the end (same format).
        Returns how many entries got a duration."""
        probe = probe or probe_duration_ms
        done = 0
        for tid in self.missing_durations():
            if should_stop is not None and should_stop():
                break
            path = self.path_for(tid)
            ms = probe(path) if path else 0
            if ms and self.set_duration(tid, ms, save=False):
                done += 1
        if done:
            with self._lock:
                self._save()
        return done

    def untagged(self) -> List[str]:
        with self._lock:
            return [k for k, e in self._load().items() if int(e.get("tagged") or 0) < TAG_LEVEL
                    # tagged .mp4 copies from before they were turned into .m4a
                    or (self.tag_files and str(e.get("file") or "").lower().endswith(".mp4"))]

    def backfill_tags(self, info_fn: Callable[[dict], Optional[dict]] = None,
                      should_stop: Callable[[], bool] = None,
                      progress: Callable[[int, int], None] = None,
                      in_use: Callable[[], set] = None) -> int:
        """Tag (and remux ``.webm`` -> ``.opus``) the copies stored without
        tags, without re-downloading. Only when ``tag_files`` is on.
        ``info_fn(track)`` may fetch the album data (network); if it raises,
        the basics are written and the copy stays at level 1 so the next
        session retries. ``in_use()`` gives the paths the player has queued: those
        copies are left for a later run (remuxing deletes the ``.webm`` mpv would
        still open; on Windows a file in use cannot even be replaced). Saves the
        index once at the end.
        Returns how many files were tagged."""
        if not self.tag_files:
            return 0
        done = 0
        # One backfill at a time: opening Downloaded and pressing `u` both start one, and
        # two of them on the same copy raced (one remuxed .webm -> .opus and deleted the
        # original while the other saw the file missing and dropped the index entry).
        with self._backfill_lock:
            todo = self.untagged()
            def busy_now() -> set:
                # Asked again before every file, not once: a run lasts minutes
                # and a song queued meanwhile must not be remuxed under mpv (D14).
                if in_use is None:
                    return set()
                try:
                    return {os.path.normcase(os.path.abspath(p)) for p in (in_use() or ()) if p}
                except Exception:
                    logger.debug("offline: could not read the player's queue", exc_info=True)
                    return set()
            for n, tid in enumerate(todo, 1):
                if should_stop is not None and should_stop():
                    break
                if progress is not None:
                    progress(n, len(todo))
                with self._lock:
                    e = self._load().get(tid)
                    meta = dict(e.get("track") or {}) if e else {}
                if not meta:
                    continue
                info, level = None, TAG_LEVEL
                if info_fn is not None:                  # network: outside the store lock
                    try:
                        info = info_fn(meta) or {}
                        level = _level_for(info)
                    except Exception:
                        logger.debug("offline: album lookup failed for %s", tid, exc_info=True)
                        info, level = {}, 1
                # Remux and tag a private copy OUTSIDE the store lock (ffmpeg can take a while and
                # every has()/path_for() from the UI waits on that lock), then swap it in as one
                # short step: path_for() forgets an entry whose file is missing, so nobody may
                # look between the rename and the index update.
                with self._lock:
                    path = self.path_for(tid)
                    e = self._load().get(tid)
                    if not path or e is None:
                        continue
                    orig_name = e.get("file")
                if os.path.normcase(os.path.abspath(path)) in busy_now():
                    logger.debug("offline: %s is queued in the player; tagged later", tid)
                    continue
                work_dir = os.path.join(self.root, ".tagwork")
                work_copy = os.path.join(work_dir, os.path.basename(path))
                try:
                    os.makedirs(work_dir, exist_ok=True)
                    shutil.copy2(path, work_copy)
                except OSError:
                    logger.debug("offline: could not copy %s for tagging", tid, exc_info=True)
                    continue
                ok = False
                try:
                    new_work, tagged = audio_tags.write_tags_ex(work_copy, meta, info)
                    if not new_work:
                        continue
                    with self._lock:
                        e = self._load().get(tid)
                        if e is None or e.get("file") != orig_name:
                            continue            # removed or replaced meanwhile: drop our copy
                        dest = os.path.join(self.root, os.path.basename(new_work))
                        shutil.move(new_work, dest)
                        if orig_name != os.path.basename(dest):
                            try:
                                os.remove(os.path.join(self.root, orig_name))
                            except OSError:
                                pass
                        e["file"] = os.path.basename(dest)
                        e["size"] = os.path.getsize(dest)
                        if tagged:
                            e["tagged"] = level
                            if info:
                                e["info"] = _info_to_store(info)
                        ok = bool(tagged)
                        if orig_name != e["file"]:
                            self._save()        # the old file is gone: the index must say so now
                finally:
                    for f in (work_copy, os.path.join(work_dir, os.path.splitext(os.path.basename(work_copy))[0] + ".opus"),
                              os.path.join(work_dir, os.path.splitext(os.path.basename(work_copy))[0] + ".m4a")):
                        try:
                            os.remove(f)
                        except OSError:
                            pass
                if ok:
                    with self._lock:
                        done += 1
                        if done % 10 == 0:
                            self._save()        # keep progress if the app is closed half way
        if done:
            with self._lock:
                self._save()
        return done

    # -- upload bookkeeping (see uploader.py) ----------------------------- #
    def not_uploaded(self) -> List[str]:
        """Ids of copies not sent to a Navidrome yet, oldest download first."""
        with self._lock:
            items = sorted(self._load().items(), key=lambda kv: float(kv[1].get("added") or 0))
            return [k for k, e in items if not e.get("uploaded")]

    READY_EXT = (".opus", ".ogg", ".m4a", ".mp3", ".flac")      # what Navidrome can read

    def ready_for_upload(self, track_id) -> bool:
        """A copy a server can read: not a bare ``.webm``, and (where this store
        tags) already tagged. Uploading anything else would put an invisible file
        on the server and mark it done."""
        with self._lock:
            e = self._load().get(str(track_id))
            if not e:
                return False
            if os.path.splitext(str(e.get("file") or ""))[1].lower() not in self.READY_EXT:
                return False
            return not self.tag_files or int(e.get("tagged") or 0) >= 1

    def entry_info(self, track_id) -> Optional[dict]:
        """``{"track", "info", "uploaded"}`` of one copy (None if unknown)."""
        with self._lock:
            e = self._load().get(str(track_id))
            if not e:
                return None
            return {"track": dict(e.get("track") or {"id": str(track_id)}),
                    "info": dict(e.get("info") or {}), "uploaded": e.get("uploaded")}

    def mark_uploaded(self, track_id, remote_path: str) -> None:
        """Remember where a copy went (call ``save()`` afterwards)."""
        with self._lock:
            e = self._load().get(str(track_id))
            if e is not None:
                e["uploaded"] = {"path": remote_path, "at": self._now()}

    def uploaded_items(self) -> List[Tuple[str, str]]:
        """``[(track id, remote path)]`` of the copies marked as sent (B19)."""
        with self._lock:
            return [(tid, str(e["uploaded"]["path"])) for tid, e in self._load().items()
                    if isinstance(e.get("uploaded"), dict) and e["uploaded"].get("path")]

    def unmark_uploaded(self, track_id) -> None:
        """B19: the server no longer has it: pending again (call ``save()`` afterwards)."""
        with self._lock:
            e = self._load().get(str(track_id))
            if e is not None:
                e.pop("uploaded", None)

    def uploaded_paths(self) -> dict:
        """``{remote path: track id}`` of what was already sent (to avoid two tracks sharing a path)."""
        with self._lock:
            return {str(e["uploaded"]["path"]): tid for tid, e in self._load().items()
                    if isinstance(e.get("uploaded"), dict) and e["uploaded"].get("path")}

    def save(self) -> None:
        with self._lock:
            self._save()
