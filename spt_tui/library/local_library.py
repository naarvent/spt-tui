"""Local library: likes, saved albums/artists, playlists and history stored on
disk for providers that have no account (YouTube Music) or lack a feature.

One JSON file per provider, next to ``spt_config.json``
(``local_library_<provider>.json``), so YouTube Music and Subsonic data never
mix with each other or with Spotify. Every entry keeps a **minimal copy of its
metadata** (id, uri, name, artists, album, duration) so the library can be
shown without the network.

Rules (they matter when things disappear upstream):

* nothing is ever deleted because of a network error or "not available":
  the entry is only *marked* unavailable (``mark_unavailable``) and shown as
  such; a later successful load clears the mark;
* only an explicit user action (unlike, remove from playlist, delete) removes
  an entry, and it is removed from this local store only;
* writes are atomic (unique temp file in the same directory + ``os.replace``)
  and serialised by a lock, so concurrent saves cannot corrupt the file;
* a corrupt file is kept aside as ``*.corrupt-<time>`` instead of being lost.

Recently played lives in its own small file (``recent_played_<provider>.json``,
P4 2026-11-26): every track start used to rewrite the whole library (2.5 MB
with 3000 likes). A library written by an older version still has its
``recent`` list inside; the first load moves it out safely (copy of the old
file as ``*.pre-recent.bak``, the history file written before the library is
rewritten without it, both atomically).
"""

from __future__ import annotations

import glob
import json
import os
import shutil
import tempfile
import threading
import time
import uuid
import weakref
from typing import Callable, List, Optional

from .. import config
from ..config import logger
from ..i18n import t as _t

LOCAL_PLAYLIST_PREFIX = "local:"
RECENT_MAX = 50
LIBRARY_VERSION = 2           # 2 = "recent" in its own file (P4)
UNAVAILABLE_TTL = 24 * 3600   # a "unavailable" mark only hides a track for a day
KINDS = ("tracks", "albums", "artists")


def atomic_write_json(path: str, data, *, indent: Optional[int] = None) -> None:
    """Write ``data`` to ``path`` atomically with a unique temp file, so two
    concurrent writers can never rename each other's half-written file."""
    d = os.path.dirname(os.path.abspath(path))
    os.makedirs(d, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=os.path.basename(path) + ".", suffix=".tmp", dir=d)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            # dumps() + one write, not dump(f): dump() streams through the pure-Python
            # encoder (chunk by chunk), ~6x slower; a 15 MB library took 440 ms instead
            # of 76 ms, on every track start (record_played rewrites the file).
            text = json.dumps(data, ensure_ascii=False, indent=indent)
            try:
                text.encode("utf-8")
            except UnicodeEncodeError:
                # A file name that is not UTF-8 (surrogates): escaped, it is read back the same.
                text = json.dumps(data, ensure_ascii=True, indent=indent)
            f.write(text)
            # On disk before the rename: after a power cut the file must be the
            # old one or the new one, never empty (F3B-15).
            f.flush()
            os.fsync(f.fileno())
        config.replace_file(tmp, path)
    except Exception:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def keep_bad_copy(path: str) -> None:
    """``path`` cannot be read and will be started again: what it had stays in ``<path>.bad``."""
    try:
        shutil.copy2(path, path + ".bad")
    except OSError:
        logger.warning("could not keep a copy of %s", os.path.basename(path))


# --------------------------------------------------------------------------- #
# Minimal metadata copies
# --------------------------------------------------------------------------- #
def _artists_min(raw) -> List[dict]:
    out = []
    for a in raw or []:
        if isinstance(a, dict) and a.get("name"):
            out.append({"name": a.get("name"), "id": a.get("id"), "uri": a.get("uri")})
    return out


def minimal_track(t: dict) -> dict:
    alb = t.get("album") if isinstance(t.get("album"), dict) else {"name": t.get("album") or ""}
    out = {"id": t.get("id"), "uri": t.get("uri"), "type": "track",
           "name": t.get("name") or "(no title)", "artists": _artists_min(t.get("artists")),
           "album": {"name": (alb or {}).get("name") or "", "id": (alb or {}).get("id")},
           "duration_ms": int(t.get("duration_ms") or 0)}
    if t.get("import_status"):
        # Set by the Spotify import for doubtful matches, so they can be found.
        out["import_status"] = t["import_status"]
    return out


def minimal_album(a: dict) -> dict:
    return {"id": a.get("id"), "uri": a.get("uri"), "type": "album",
            "name": a.get("name") or "(no title)", "artists": _artists_min(a.get("artists")),
            "release_date": a.get("release_date") or "", "total_tracks": a.get("total_tracks")}


def minimal_artist(a: dict) -> dict:
    return {"id": a.get("id"), "uri": a.get("uri"), "type": "artist",
            "name": a.get("name") or "(no name)"}


MINIMAL = {"tracks": minimal_track, "albums": minimal_album, "artists": minimal_artist}


_OPEN: "weakref.WeakSet[LocalLibrary]" = weakref.WeakSet()


def forget_recent(root: str) -> List[str]:
    """Privacy > history: drop Recently Played from the libraries already loaded
    (their next save would write it back) and from a library file not migrated
    yet. Returns the errors."""
    errors: List[str] = []
    for lib in list(_OPEN):
        with lib._lock:
            if lib._data is not None:
                lib._data["recent"] = []
                if getattr(lib, "_recent_inline", False):
                    lib._save()
    for p in glob.glob(os.path.join(glob.escape(root), "local_library_*.json")):
        try:
            with open(p, "r", encoding="utf-8") as f:
                doc = json.load(f)
            if isinstance(doc, dict) and doc.pop("recent", None):
                atomic_write_json(p, doc, indent=1)
        except ValueError:
            logger.warning("privacy: %s is not valid JSON; left as it is", os.path.basename(p))
        except Exception as exc:
            logger.warning("privacy: history left inside %s (%s)", os.path.basename(p), exc)
            errors.append(f"{os.path.basename(p)}: {exc}")
    return errors


class LocalLibrary:
    def __init__(self, provider: str, *, path: Optional[str] = None,
                 now: Callable[[], float] = time.time):
        self.provider = provider
        self._path = path
        self._now = now
        self._lock = threading.RLock()
        self._data: Optional[dict] = None
        _OPEN.add(self)

    # ------------------------------------------------------------------ #
    # Persistence
    # ------------------------------------------------------------------ #
    @property
    def path(self) -> str:
        # Resolved lazily: tests (and SPT_TUI_CACHE_DIR) move config.CACHE_DIR.
        return self._path or os.path.join(config.CACHE_DIR, f"local_library_{self.provider}.json")

    @property
    def recent_path(self) -> str:
        """Recently played, apart from the library (P4)."""
        if self._path:
            root, ext = os.path.splitext(self._path)
            return f"{root}.recent{ext or '.json'}"
        return os.path.join(config.CACHE_DIR, f"recent_played_{self.provider}.json")

    @staticmethod
    def _empty() -> dict:
        return {"version": LIBRARY_VERSION, "tracks": [], "albums": [], "artists": [],
                "playlists": [], "recent": [], "unavailable": {}, "unavailable_at": {}}

    def _load_recent_file(self) -> Optional[list]:
        """The separate history, or None when there is none (or it is unreadable:
        then it is kept aside and the library's own copy, if any, is used)."""
        p = self.recent_path
        if not os.path.exists(p):
            return None
        try:
            with open(p, "r", encoding="utf-8") as f:
                raw = json.load(f)
            lst = raw.get("recent") if isinstance(raw, dict) else raw
            if not isinstance(lst, list):
                raise ValueError("not a list")
            return [e for e in lst if isinstance(e, dict)][:RECENT_MAX]
        except Exception:
            logger.exception("recently played %s is unreadable; keeping it aside", p)
            try:
                os.replace(p, f"{p}.corrupt-{int(self._now())}")
            except OSError:
                logger.exception("could not move the corrupt history aside")
            return None

    def _load(self) -> dict:
        if self._data is not None:
            return self._data
        data = self._empty()
        p = self.path
        legacy_recent: Optional[list] = None
        if os.path.exists(p):
            try:
                with open(p, "r", encoding="utf-8") as f:
                    raw = json.load(f)
                if not isinstance(raw, dict):
                    raise ValueError("not an object")
                for k, v in self._empty().items():
                    if k == "version":
                        continue
                    if isinstance(raw.get(k), type(v)):
                        data[k] = raw[k]
                        if isinstance(v, list):
                            # Only object entries: one "oops" made items() / add()
                            # raise and the whole library stopped working (F3B-13).
                            data[k] = [e for e in raw[k] if isinstance(e, dict)]
                if "recent" in raw:
                    legacy_recent = data["recent"]
            except Exception as exc:
                logger.exception("local library %s is unreadable; keeping it aside", p)
                try:
                    if isinstance(exc, OSError):
                        raise exc       # locked, no permission, a disk error: the file itself may be fine
                    os.replace(p, f"{p}.corrupt-{int(self._now())}")
                except OSError:
                    # Still there and not read: saving now would replace it with an empty library.
                    self._unread = True
                    logger.error("the local library stays as it is on disk; nothing is saved over it")
        separate = self._load_recent_file()
        data["recent"] = separate if separate is not None else (legacy_recent or [])
        self._data = data
        if legacy_recent is not None:
            self._migrate_recent(separate is None)
        return data

    def _migrate_recent(self, write_history: bool) -> None:
        """Take the ``recent`` list out of an old library file. Order matters
        for a crash at any point: (1) copy of the old file, (2) history file,
        (3) library without it. Until (3) the old file still holds everything;
        after (2) the history file wins on the next load."""
        p = self.path
        bak = f"{p}.pre-recent.bak"
        try:
            if not os.path.exists(bak):
                shutil.copy2(p, bak)
            if write_history:
                atomic_write_json(self.recent_path, {"version": 1, "recent": self._data["recent"]}, indent=1)
        except Exception:
            # Nothing rewritten: the library keeps its history inside and the
            # next start tries again.
            logger.exception("could not move recently played out of %s", p)
            self._recent_inline = True
            return
        logger.info("recently played moved out of %s into %s", p, self.recent_path)
        self._save()

    def _library_doc(self) -> dict:
        d = self._load()
        if getattr(self, "_recent_inline", False):
            return d       # migration failed: keep the old layout, lose nothing
        out = {k: v for k, v in d.items() if k != "recent"}
        out["version"] = LIBRARY_VERSION
        return out

    _unread = False              # the file is there but could not be read: never written over
    save_failed = False          # the last save did not reach the disk (callers that must know ask)

    def _save(self) -> None:
        if self._unread:
            self.save_failed = True
            logger.warning("local library not saved: the file on disk could not be read at start")
            return
        try:
            atomic_write_json(self.path, self._library_doc(), indent=1)
            self.save_failed = False
        except Exception:
            self.save_failed = True
            logger.exception("could not save the local library")

    def _save_recent(self) -> None:
        if getattr(self, "_recent_inline", False):
            self._save()
            return
        try:
            atomic_write_json(self.recent_path, {"version": 1, "recent": self._load()["recent"]}, indent=1)
        except Exception:
            logger.exception("could not save recently played")

    # ------------------------------------------------------------------ #
    # Likes / saved albums / followed artists
    # ------------------------------------------------------------------ #
    def contains(self, kind: str, ids: List[str]) -> List[bool]:
        with self._lock:
            have = {e.get("id") for e in self._load()[kind]}
        return [i in have for i in ids or []]

    def add(self, kind: str, items: List[dict]) -> int:
        """Add (newest first); already-saved ids are left where they are."""
        n = 0
        with self._lock:
            lst = self._load()[kind]
            have = {e.get("id") for e in lst}
            for it in items or []:
                if not it or not it.get("id") or it["id"] in have:
                    continue
                entry = MINIMAL[kind](it)
                entry["added_at"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(self._now()))
                lst.insert(0, entry)
                have.add(it["id"])
                n += 1
            if n:
                self._save()
        return n

    def remove(self, kind: str, ids: List[str]) -> int:
        ids = set(ids or [])
        with self._lock:
            lst = self._load()[kind]
            kept = [e for e in lst if e.get("id") not in ids]
            n = len(lst) - len(kept)
            if n:
                self._load()[kind] = kept
                self._save()
        return n

    def items(self, kind: str) -> List[dict]:
        with self._lock:
            return [dict(e) for e in self._load()[kind]]

    # ------------------------------------------------------------------ #
    # Local playlists
    # ------------------------------------------------------------------ #
    @staticmethod
    def is_local_playlist(pid: str) -> bool:
        return isinstance(pid, str) and pid.startswith(LOCAL_PLAYLIST_PREFIX)

    def playlists(self) -> List[dict]:
        with self._lock:
            return [dict(p, tracks=list(p.get("tracks") or [])) for p in self._load()["playlists"]]

    def playlist(self, pid: str) -> Optional[dict]:
        return next((p for p in self.playlists() if p.get("id") == pid), None)

    def create_playlist(self, name: str, description: str = "") -> dict:
        pl = {"id": f"{LOCAL_PLAYLIST_PREFIX}{uuid.uuid4()}", "name": name or _t("New playlist"),
              "description": description or "", "tracks": [],
              "created_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(self._now()))}
        with self._lock:
            self._load()["playlists"].append(pl)
            self._save()
        return dict(pl)

    def _find(self, pid: str) -> Optional[dict]:
        return next((p for p in self._load()["playlists"] if p.get("id") == pid), None)

    def rename_playlist(self, pid: str, name: str) -> bool:
        if not name:
            return False
        with self._lock:
            pl = self._find(pid)
            if pl is None:
                return False
            pl["name"] = name
            self._save()
        return True

    def update_playlist(self, pid: str, name: Optional[str] = None, description: Optional[str] = None) -> bool:
        """Edit playlist (Shift+D): new name and / or description (None = keep)."""
        if name is not None and not name.strip():
            return False
        with self._lock:
            pl = self._find(pid)
            if pl is None:
                return False
            if name is not None:
                pl["name"] = name.strip()
            if description is not None:
                pl["description"] = description.strip()
            self._save()
        return True

    def delete_playlist(self, pid: str) -> bool:
        with self._lock:
            lst = self._load()["playlists"]
            kept = [p for p in lst if p.get("id") != pid]
            if len(kept) == len(lst):
                return False
            self._load()["playlists"] = kept
            self._save()
        return True

    def add_tracks(self, pid: str, tracks: List[dict]) -> int:
        with self._lock:
            pl = self._find(pid)
            if pl is None:
                return 0
            added = [minimal_track(t) for t in tracks or [] if t and t.get("id")]
            stamp = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(self._now()))
            for t in added:
                t["added_at"] = stamp
            pl.setdefault("tracks", []).extend(added)
            if added:
                self._save()
        return len(added)

    def set_tracks(self, pid: str, tracks: List[dict]) -> bool:
        """Replace a local playlist's tracks (used when re-importing it)."""
        with self._lock:
            pl = self._find(pid)
            if pl is None:
                return False
            stamp = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(self._now()))
            pl["tracks"] = [dict(minimal_track(t), added_at=stamp) for t in tracks or [] if t and t.get("id")]
            self._save()
        return True

    def move_track(self, pid: str, pos: int, new_pos: int, track_id: Optional[str] = None) -> bool:
        """Move one song of a local playlist (§4.13). False when the playlist or
        the positions do not match (``track_id``: the song expected at ``pos``)."""
        with self._lock:
            pl = self._find(pid)
            if pl is None:
                return False
            tracks = pl.setdefault("tracks", [])
            if not (0 <= pos < len(tracks)) or not (0 <= new_pos < len(tracks)):
                return False
            if track_id and tracks[pos].get("id") != track_id:
                return False
            tracks.insert(new_pos, tracks.pop(pos))
            self._save()
        return True

    def remove_positions(self, pid: str, positions: List[int]) -> int:
        drop = {int(p) for p in positions or []}
        with self._lock:
            pl = self._find(pid)
            if pl is None:
                return 0
            tracks = pl.get("tracks") or []
            kept = [t for i, t in enumerate(tracks) if i not in drop]
            n = len(tracks) - len(kept)
            if n:
                pl["tracks"] = kept
                self._save()
        return n

    def replace_track(self, old_id: str, new: Optional[dict], *, only_doubtful: bool = True,
                      playlists: Optional[set] = None, liked: bool = True) -> int:
        """Swap the song ``old_id`` for ``new`` (None removes it) in Liked
        Songs and the local playlists, in place (same position, same
        ``added_at``). ``only_doubtful``: only the copies an import marked
        "(? check match)" (a song liked or added by hand stays). ``playlists``:
        only those playlist ids (None = all). If ``new`` is already in Liked
        Songs, the old copy is just removed there. Returns the entries changed
        (review of doubtful matches, re-checked imports; 2026-11-26)."""
        if not old_id:
            return 0

        def hit(e: dict) -> bool:
            return e.get("id") == old_id and (not only_doubtful or e.get("import_status") == "doubtful")

        def swapped(e: dict) -> dict:
            out = minimal_track(new or {})
            if e.get("added_at"):
                out["added_at"] = e["added_at"]
            return out

        n = 0
        with self._lock:
            d = self._load()
            liked_list = d["tracks"] if liked else []      # liked=False: Liked Songs stays as it is
            have = {e.get("id") for e in liked_list if not hit(e)}
            kept: List[dict] = []
            for e in liked_list:
                if not hit(e):
                    kept.append(e)
                    continue
                n += 1
                if new and new.get("id") and new["id"] not in have:
                    kept.append(swapped(e))
                    have.add(new["id"])
            if liked:
                d["tracks"] = kept
            for p in d["playlists"]:
                if playlists is not None and p.get("id") not in playlists:
                    continue
                out: List[dict] = []
                for e in p.get("tracks") or []:
                    if hit(e):
                        n += 1
                        if new and new.get("id"):
                            out.append(swapped(e))
                    else:
                        out.append(e)
                p["tracks"] = out
            if n:
                self._save()
        return n

    def find_track(self, track_id: str) -> Optional[dict]:
        """Stored metadata for a track id (liked, in a playlist or in the
        history), so a saved track can be resolved without the network."""
        if not track_id:
            return None
        with self._lock:
            d = self._load()
            for t in d["tracks"]:
                if t.get("id") == track_id:
                    return dict(t)
            for p in d["playlists"]:
                for t in p.get("tracks") or []:
                    if t.get("id") == track_id:
                        return dict(t)
            for e in d["recent"]:
                t = e.get("track") or {}
                if t.get("id") == track_id:
                    return dict(t)
        return None

    # ------------------------------------------------------------------ #
    # Recently played (local history)
    # ------------------------------------------------------------------ #
    def record_played(self, track: dict) -> None:
        if not track or not track.get("id"):
            return
        with self._lock:
            rec = self._load()["recent"]
            if rec and (rec[0].get("track") or {}).get("id") == track["id"]:
                return
            rec.insert(0, {"track": minimal_track(track),
                           "played_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(self._now()))})
            del rec[RECENT_MAX:]
            self._save_recent()     # the small file only, not the whole library (P4)

    def recent(self, limit: int = RECENT_MAX) -> List[dict]:
        with self._lock:
            return [dict(e) for e in self._load()["recent"][:max(0, int(limit or 0))]]

    # ------------------------------------------------------------------ #
    # Availability marks (never deletion)
    # ------------------------------------------------------------------ #
    def mark_unavailable(self, uri: str, reason: str = "unavailable") -> None:
        if not uri:
            return
        with self._lock:
            data = self._load()
            data["unavailable"][uri] = reason
            data["unavailable_at"][uri] = self._now()
            self._save()

    def clear_unavailable(self, uri: str) -> None:
        with self._lock:
            data = self._load()
            if uri in data["unavailable"] or uri in data["unavailable_at"]:
                data["unavailable"].pop(uri, None)
                data["unavailable_at"].pop(uri, None)
                self._save()

    def unavailable_reason(self, uri: str) -> Optional[str]:
        with self._lock:
            return self._load()["unavailable"].get(uri)

    def unavailable_recent(self, uri: str, ttl: float = UNAVAILABLE_TTL) -> Optional[str]:
        """The mark's reason only while it is *fresh* (set within ``ttl`` seconds).
        Marks without a date (written by older versions) count as stale: a failure
        that may have been a hiccup must not hide a track forever."""
        with self._lock:
            data = self._load()
            reason = data["unavailable"].get(uri)
            at = data["unavailable_at"].get(uri)
            if not reason or not isinstance(at, (int, float)):
                return None
            return reason if (self._now() - at) < ttl else None


_SHARED_LIBS: dict = {}
_SHARED_LIBS_LOCK = threading.Lock()


def shared_library(provider: str) -> "LocalLibrary":
    """The process-wide library of ``provider`` (its default file).

    A library keeps its data in memory and writes it whole, so two instances
    on one file overwrite each other. Two provider instances of one name can
    live together (the active one, the unified search's copy, the one a Send
    to Navidrome job keeps across a provider switch): they share this one.
    Keyed by the file, so another CACHE_DIR (tests) gets its own."""
    key = os.path.abspath(os.path.join(config.CACHE_DIR, f"local_library_{provider}.json"))
    with _SHARED_LIBS_LOCK:
        lib = _SHARED_LIBS.get(key)
        if lib is None:
            lib = _SHARED_LIBS[key] = LocalLibrary(provider)
        return lib
