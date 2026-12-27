"""Local files provider: a folder of music on disk, played with mpv.

No account and no network. The folders come from ``music_dirs`` in
``spt_config.json`` (Settings > Local files) or ``SPT_MUSIC_DIR`` (several,
separated by the OS path separator); the default is ``~/Music``.

The first use walks the folders and reads the tags with ``mutagen`` (when it is
installed; otherwise the names come from ``Artist/Album/NN Title.ext``). The
result is kept in ``local_index.json`` keyed by path + size + mtime, so later
starts only read the files that changed.

Likes, saved albums/artists and playlists live in the on-disk local library
(``LocalLibraryMixin``), like YouTube Music.
"""

from __future__ import annotations

import hashlib
import os
import re
import threading
import time
from typing import Callable, Dict, List, Optional

from .. import config
from ..config import logger
from ..library.local_library import LocalLibrary, atomic_write_json, shared_library
from .base import Capabilities, ProviderError, make_page
from .local_store import LocalLibraryMixin
from .mpv_backed import MpvBackedProvider
from ..i18n import t as _t

AUDIO_EXTS = (".mp3", ".flac", ".ogg", ".opus", ".m4a", ".aac", ".wav", ".wma", ".aiff",
              ".aif", ".ape", ".wv", ".mka", ".webm", ".mpc", ".alac")
INDEX_VERSION = 1
# A leading track number needs a separator ("3 - x", "03.x") or a leading zero
# ("03 x"): "99 Luftballons" / "21 Guns" / "7 rings" are titles (F3A-11).
_TRACK_NO = re.compile(r"^\s*(?:(\d{1,3})\s*[-._]+|(0\d{1,2})\s+)\s*(.+)$")


def music_dirs() -> List[str]:
    """The configured music folders (env > config > the system's music folder), expanded."""
    env = os.getenv("SPT_MUSIC_DIR")
    if env and env.strip():
        raw = [p for p in env.split(os.pathsep) if p.strip()]
    else:
        cfg = config.LOCAL_CFG if isinstance(config.LOCAL_CFG, dict) else {}
        raw = cfg.get("music_dirs") or cfg.get("music_dir") or []
        if isinstance(raw, str):
            raw = [raw]
        raw = [p for p in raw if isinstance(p, str) and p.strip()]
        if not raw:
            # ~/Music; on Linux the XDG music folder (~/Música…) when it exists.
            from ..system import platform_support as plat
            raw = [plat.default_music_dir()]
    out = []
    for p in raw:
        full = os.path.abspath(os.path.expanduser(p.strip()))
        if full not in out:
            out.append(full)
    return out


def _hid(*parts: str) -> str:
    return hashlib.sha1("\x1f".join(parts).encode("utf-8", "surrogatepass")).hexdigest()[:16]


def _first(value) -> str:
    if isinstance(value, (list, tuple)):
        value = value[0] if value else ""
    return str(value or "").strip()


def _int(value) -> Optional[int]:
    m = re.match(r"\s*(\d+)", _first(value))
    return int(m.group(1)) if m else None


def read_tags(path: str, root: str = "") -> dict:
    """``{title, artist, albumartist, album, year, track, disc, genre, duration}``
    from the file's tags; missing values fall back to the path, never above ``root`` (the music
    folder): a loose file in ~/Music was "by" the user's own name."""
    info: Dict[str, object] = {}
    try:
        import mutagen
        f = mutagen.File(path, easy=True)
    except Exception:
        f = None
    if f is not None:
        tags = f.tags or {}

        def tag(key):
            try:
                return _first(tags.get(key))
            except Exception:
                return ""
        info = {"title": tag("title"), "artist": tag("artist"), "albumartist": tag("albumartist"),
                "album": tag("album"), "genre": tag("genre"),
                "year": _int(tag("date") or tag("originaldate") or tag("year")),
                "track": _int(tag("tracknumber")), "disc": _int(tag("discnumber")),
                "duration": float(getattr(getattr(f, "info", None), "length", 0.0) or 0.0)}
    stem = os.path.splitext(os.path.basename(path))[0]
    parent = os.path.basename(os.path.dirname(path))
    grand = os.path.basename(os.path.dirname(os.path.dirname(path)))
    if root:
        base = os.path.normpath(root)
        folder = os.path.normpath(os.path.dirname(path))
        if folder == base:
            parent = grand = ""
        elif os.path.dirname(folder) == base:
            grand = ""
    if not info.get("title"):
        m = _TRACK_NO.match(stem)
        if m:
            info.setdefault("track", None)
            info["track"] = info.get("track") or int(m.group(1) or m.group(2))
            stem = m.group(3)
        if " - " in stem and not info.get("artist"):
            left, right = stem.split(" - ", 1)
            info["artist"], stem = left.strip(), right.strip()
        info["title"] = stem
    if not info.get("album"):
        info["album"] = parent
    if not info.get("artist"):
        info["artist"] = info.get("albumartist") or grand or "Unknown artist"
    return info


class LocalFilesProvider(LocalLibraryMixin, MpvBackedProvider):
    name = "local"
    display_name = "Local files"
    MPV_ARGS = ("--ytdl=no",)

    def __init__(self, *, player=None, library: Optional[LocalLibrary] = None,
                 dirs: Optional[List[str]] = None, index_path: Optional[str] = None,
                 tag_reader: Callable[[str], dict] = read_tags):
        super().__init__(player=player)
        self._dirs = list(dirs) if dirs is not None else music_dirs()
        self._index_path = index_path or os.path.join(config.CACHE_DIR, "local_index.json")
        self._read_tags = tag_reader
        # Shared with any other instance of this provider (local_library.shared_library).
        self.library = library if library is not None else shared_library(self.name)
        self.offline = None
        self._scan_lock = threading.Lock()
        self._scanned = False
        self._root_devs: Dict[str, int] = {}    # music folder -> its file system when it was last read
        self._tracks: Dict[str, dict] = {}      # track id -> track
        self._albums: Dict[str, dict] = {}      # album id -> album (+ "_tracks": [ids])
        self._artists: Dict[str, dict] = {}     # artist id -> artist (+ "_albums": [ids])

    # ------------------------------------------------------------------ #
    # Availability / capabilities
    # ------------------------------------------------------------------ #
    def unavailable_reason(self) -> Optional[str]:
        if not any(os.path.isdir(d) for d in self._dirs):
            return _t("no music folder found ({}). Set one in Settings > Local files or SPT_MUSIC_DIR.",
                      ", ".join(self._dirs))
        return None

    @property
    def capabilities(self) -> Capabilities:
        return self._playback_caps(Capabilities(
            can_like=True, can_edit_playlists=True, can_podcasts=False, local_library=True,
            can_import_playlists=True, can_import_from_spotify=True, can_browse_server=True,
            can_download=False, playlist_visibility=False))

    # ------------------------------------------------------------------ #
    # Index
    # ------------------------------------------------------------------ #
    def _load_cache(self) -> Dict[str, dict]:
        try:
            import json
            with open(self._index_path, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict) and data.get("version") == INDEX_VERSION:
                files = data.get("files")
                if not isinstance(files, dict):
                    return {}
                roots = data.get("roots")
                if isinstance(roots, dict):
                    self._root_devs = {k: v for k, v in roots.items() if isinstance(v, int)}
                # An entry edited or cut by hand must not stop the whole scan (P-13).
                return {k: v for k, v in files.items() if isinstance(k, str) and isinstance(v, dict)}
        except (OSError, ValueError):
            pass
        return {}

    def rescan(self, on_progress=None, should_stop=None) -> int:
        """Walk the folders again (only changed files are re-read). Returns the
        number of tracks."""
        with self._scan_lock:
            if self._scan(on_progress, should_stop):
                self._scanned = True
            return len(self._tracks)

    def _ensure_index(self) -> None:
        if self._scanned:
            return
        with self._scan_lock:
            if not self._scanned:
                self._scan(None, None)
                self._scanned = True

    def _scan(self, on_progress, should_stop) -> bool:
        """Read the folders and build the library. Returns False if it was
        cancelled: then the library stays as it was and the index only gains
        the tags read so far (C8: a cancelled scan used to rewrite the index
        and the library with the part it had walked)."""
        cache = self._load_cache()
        files: Dict[str, dict] = {}
        dirty = False
        stopped = False
        seen_dirs = set()        # a symlink loop walked the same tree again and again (C8)
        for root_dir in self._dirs:
            if stopped:
                break
            if not self._root_present(root_dir):
                # An external disk / NAS not mounted (or an empty autofs mount point):
                # keep what the index had there instead of dropping it, so the
                # library does not empty itself and the tags are not all read
                # again when it comes back (L2-9). Roots no longer configured are
                # not walked here, so their entries still go.
                pre = (os.path.join(root_dir, ""), os.path.join(os.path.abspath(root_dir), ""))
                kept = {k: v for k, v in cache.items() if k.startswith(pre)}
                if kept:
                    logger.info("local: %s is not available; keeping its %d indexed files", root_dir, len(kept))
                files.update(kept)
                continue
            dev = self._root_dev(root_dir)
            if dev is not None and self._root_devs.get(root_dir) != dev:
                self._root_devs[root_dir] = dev
                dirty = True
            for base, dirnames, names in os.walk(root_dir, followlinks=True):
                if should_stop is not None and should_stop():
                    stopped = True
                    break
                real = os.path.realpath(base)
                if real in seen_dirs:
                    dirnames[:] = []
                    continue
                seen_dirs.add(real)
                dirnames[:] = sorted(d for d in dirnames if not d.startswith("."))
                for fname in sorted(names):
                    if not fname.lower().endswith(AUDIO_EXTS) or fname.startswith("."):
                        continue
                    path = os.path.join(base, fname)
                    try:
                        st = os.stat(path)
                    except OSError:
                        continue
                    old = cache.get(path)
                    if old and old.get("size") == st.st_size and \
                            old.get("mtime_ns", st.st_mtime_ns) == st.st_mtime_ns and \
                            old.get("mtime") == int(st.st_mtime):
                        if "mtime_ns" not in old:       # an index from before 1.2: no need to read the tags again
                            old = {**old, "mtime_ns": st.st_mtime_ns}
                            dirty = True
                        files[path] = old
                    else:
                        try:
                            info = read_tags(path, root_dir) if self._read_tags is read_tags else self._read_tags(path)
                        except Exception:
                            logger.exception("local: reading tags of %s failed", path)
                            info = {"title": os.path.splitext(fname)[0]}
                        files[path] = {"size": st.st_size, "mtime": int(st.st_mtime),
                                       "mtime_ns": st.st_mtime_ns, **info}
                        dirty = True
                    if on_progress is not None and len(files) % 50 == 0:
                        on_progress(len(files))
        if stopped:
            if dirty:            # keep the tags already read; forget nothing
                try:
                    atomic_write_json(self._index_path, {"version": INDEX_VERSION, "roots": self._root_devs,
                                                         "files": {**cache, **files}})
                except Exception:
                    logger.exception("local: could not save the index")
            logger.info("local: scan cancelled; library left as it was")
            return False
        if dirty or len(files) != len(cache):
            try:
                atomic_write_json(self._index_path, {"version": INDEX_VERSION, "roots": self._root_devs,
                                                     "files": files})
            except Exception:
                logger.exception("local: could not save the index")
        self._build(files)
        logger.info("local: %d tracks, %d albums, %d artists indexed",
                    len(self._tracks), len(self._albums), len(self._artists))
        return True

    @staticmethod
    def _root_dev(root_dir: str) -> Optional[int]:
        try:
            return int(os.stat(root_dir).st_dev)
        except OSError:
            return None

    def _root_present(self, root_dir: str) -> bool:
        """The folder is there to be read. An empty one may be the mount point of a disk that is not
        plugged in; but on the same file system as when it had music, it was really emptied."""
        try:
            if not os.path.isdir(root_dir):
                return False
            if os.listdir(root_dir):
                return True
        except OSError:
            return False
        dev = self._root_dev(root_dir)
        return dev is not None and self._root_devs.get(root_dir) == dev

    @staticmethod
    def _compilations(files: Dict[str, dict]) -> set:
        """(folder, album) pairs that are one album by several artists with no
        album artist tag: grouped as one "Various Artists" album (P-12)."""
        seen: Dict[tuple, set] = {}
        tagged = set()
        for path, info in files.items():
            album = str(info.get("album") or "")
            if not album:
                continue
            key = (os.path.dirname(path), album.casefold())
            if info.get("albumartist"):
                tagged.add(key)
            seen.setdefault(key, set()).add(str(info.get("artist") or "").casefold())
        return {k for k, arts in seen.items() if len(arts) > 1 and k not in tagged}

    @staticmethod
    def _duration_ms(info: dict) -> int:
        try:
            v = float(info.get("duration") or 0.0)
            return int(v * 1000) if v == v and v not in (float("inf"), float("-inf")) and v > 0 else 0
        except (TypeError, ValueError, OverflowError):
            return 0      # NaN or text in the index: one song without length, not an empty library (L2-8)

    def _build(self, files: Dict[str, dict]) -> None:
        tracks, albums, artists = {}, {}, {}
        various = self._compilations(files)
        for path, info in files.items():
            artist_name = str(info.get("artist") or "Unknown artist")
            album_artist = str(info.get("albumartist") or artist_name)
            album_name = str(info.get("album") or "")
            if album_name and (os.path.dirname(path), album_name.casefold()) in various:
                album_artist = "Various Artists"
            aid = _hid("artist", artist_name.casefold())
            aaid = _hid("artist", album_artist.casefold())
            alid = _hid("album", album_artist.casefold(), album_name.casefold())
            tid = _hid("track", path)
            for i, n in ((aid, artist_name), (aaid, album_artist)):
                if i not in artists:
                    artists[i] = {"id": i, "uri": f"local:artist:{i}", "type": "artist",
                                  "name": n, "genres": [], "images": [], "_albums": []}
            year = info.get("year")
            if alid not in albums:
                albums[alid] = {"id": alid, "uri": f"local:album:{alid}", "type": "album",
                                "name": album_name or "(no album)",
                                "artists": [{"name": album_artist, "id": aaid,
                                             "uri": f"local:artist:{aaid}"}],
                                "release_date": str(year or ""), "images": [], "album_type": "album",
                                "_tracks": [], "_mtime": 0}
                artists[aaid]["_albums"].append(alid)
            alb = albums[alid]
            alb["_mtime"] = max(alb["_mtime"], int(info.get("mtime") or 0))
            if year and not alb["release_date"]:
                alb["release_date"] = str(year)
            t = {"id": tid, "uri": f"local:track:{tid}", "type": "track",
                 "name": str(info.get("title") or os.path.basename(path)),
                 "artists": [{"name": artist_name, "id": aid, "uri": f"local:artist:{aid}"}],
                 "album": {"name": alb["name"], "id": alid, "uri": alb["uri"], "images": []},
                 "duration_ms": self._duration_ms(info),
                 "track_number": info.get("track"), "disc_number": info.get("disc") or 1,
                 "_path": path, "_year": year, "_genre": str(info.get("genre") or ""),
                 "_album_artist": album_artist,     # Upload to Navidrome: Artist/ folder
                 # ISO date like Subsonic's "created" (Server Library slices it)
                 "_created": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(int(info.get("mtime") or 0)))
                 if info.get("mtime") else ""}
            tracks[tid] = t
            alb["_tracks"].append(tid)
        for alb in albums.values():
            alb["_tracks"].sort(key=lambda i: (tracks[i].get("disc_number") or 1,
                                               tracks[i].get("track_number") or 9999,
                                               tracks[i]["name"].casefold()))
            alb["total_tracks"] = len(alb["_tracks"])
        # Tracks first: a reader going album -> track ids never finds an id the
        # new track table lacks (the albums refer to the tracks); the readers
        # also skip ids that are missing (L2-10).
        self._tracks = tracks
        self._albums = albums
        self._artists = artists
        self._by_real = None
        for t in tracks.values():
            self._remember(t)

    # ------------------------------------------------------------------ #
    # Catalogue
    # ------------------------------------------------------------------ #
    @staticmethod
    def _matches(query: str, *fields: str) -> bool:
        hay = " ".join(f for f in fields if f).casefold()
        return all(tok in hay for tok in query.casefold().split())

    def search(self, query: str, kind: str = "track", limit: int = 10, offset: int = 0) -> dict:
        self._ensure_index()
        q = (query or "").strip()
        if not q or kind not in ("track", "album", "artist"):
            return make_page([])
        if kind == "track":
            items = [t for t in self._tracks.values()
                     if self._matches(q, t["name"], t["artists"][0]["name"], t["album"]["name"])]
            # Title hits first, then the rest in album order.
            items.sort(key=lambda t: (q.casefold() not in t["name"].casefold(),
                                      t["artists"][0]["name"].casefold(), t["album"]["name"].casefold(),
                                      t.get("track_number") or 9999))
        elif kind == "album":
            items = sorted((a for a in self._albums.values()
                            if self._matches(q, a["name"], a["artists"][0]["name"])),
                           key=lambda a: a["name"].casefold())
        else:
            items = sorted((a for a in self._artists.values() if self._matches(q, a["name"])),
                           key=lambda a: a["name"].casefold())
        return make_page(items, offset=int(offset or 0), limit=int(limit or 10))

    def import_search(self, query: str, kind: str = "track", *, lax: bool = False) -> List[dict]:
        """Candidates for the importer (Spotify / another provider -> local files)."""
        return self.search(query, kind, limit=10 if not lax else 25).get("items") or []

    def track(self, track_id: str) -> dict:
        self._ensure_index()
        tid = self._normalize_track_id(track_id)
        t = self._tracks.get(tid or "")
        if t is None:
            raise ProviderError(_t("That file is no longer in the music folder."))
        return t

    def fetch_track(self, track_id: str) -> dict:
        return self.track(track_id)

    def track_by_path(self, path: str) -> Optional[dict]:
        """The indexed track for a file path (playlist files point at paths)."""
        self._ensure_index()
        from .local_files import _hid as hid
        p = os.path.abspath(os.path.expanduser(path))
        t = self._tracks.get(hid("track", p))
        if t is not None:
            return t
        # The index keeps the path it walked (a symlinked music folder): a playlist
        # file may name the real path instead (P-5). Ids stay as they are.
        by_real = getattr(self, "_by_real", None)
        if by_real is None:
            tracks = self._tracks
            by_real = {}
            for tid, tr in list(tracks.items()):
                try:
                    by_real[os.path.normcase(os.path.realpath(tr.get("_path") or ""))] = tid
                except (OSError, ValueError):
                    continue
            self._by_real = by_real
        tid = by_real.get(os.path.normcase(os.path.realpath(p)))
        return self._tracks.get(tid) if tid else None

    def album_tracks(self, album_id: str, limit: int = 50, offset: int = 0) -> dict:
        self._ensure_index()
        alb = self._albums.get(self._normalize_track_id(album_id) or "")
        tracks = self._tracks
        items = [tracks[i] for i in (alb or {}).get("_tracks", []) if i in tracks]
        return make_page(items, offset=int(offset or 0), limit=limit)

    def artist_albums(self, artist_id: str, album_type: Optional[str] = None,
                      limit: int = 50, offset: int = 0) -> dict:
        self._ensure_index()
        if album_type and "album" not in str(album_type):
            return make_page([])
        art = self._artists.get(self._normalize_track_id(artist_id) or "")
        albums = self._albums
        items = sorted((albums[i] for i in (art or {}).get("_albums", []) if i in albums),
                       key=lambda a: (a.get("release_date") or "", a["name"].casefold()), reverse=True)
        return make_page(items, offset=int(offset or 0), limit=limit)

    def artist_top_tracks(self, artist_id, artist_name=None, limit=10):
        """Not a popularity chart (there is none on disk): the artist's tracks."""
        self._ensure_index()
        aid = self._normalize_track_id(artist_id)
        items = [t for t in self._tracks.values() if t["artists"][0]["id"] == aid]
        return items[: int(limit or 10)]

    def playlist(self, playlist_id: str) -> dict:
        pid = self._pid(playlist_id)
        pl = self.library.playlist(pid) if self.library.is_local_playlist(pid) else None
        if pl is None:
            raise ProviderError(_t("That local playlist no longer exists."))
        return self._local_playlist_dict(pl)

    def playlist_items(self, playlist_id, limit=100, offset=0, fields=None) -> dict:
        page = self.local_playlist_page(playlist_id, limit, offset)
        return page if page is not None else make_page([], offset=offset, limit=limit)

    def _flag(self, item: dict) -> dict:
        # The library keeps a minimal copy of each track; show the indexed one
        # (file path, length, track number) when the file is still there.
        self._ensure_index()
        full = self._tracks.get((item or {}).get("id") or "")
        return super()._flag({**item, **full} if full else item)

    def _resolve_meta(self, kind: str, item_id: str) -> Optional[dict]:
        self._ensure_index()
        return {"track": self._tracks, "album": self._albums,
                "artist": self._artists}.get(kind, {}).get(item_id)

    # ------------------------------------------------------------------ #
    # Library > Server Library (the whole folder)
    # ------------------------------------------------------------------ #
    def server_songs(self, on_progress=None, should_stop=None) -> List[dict]:
        self.rescan(on_progress, should_stop)
        return sorted(self._tracks.values(),
                      key=lambda t: (t["artists"][0]["name"].casefold(), t["album"]["name"].casefold(),
                                     t.get("disc_number") or 1, t.get("track_number") or 9999))

    def upload_tracks(self, should_stop=None) -> List[dict]:
        """Every file of the music folders (``_path`` + tags), for Library >
        Send to Navidrome (uploader.LocalUploadSource). Rescans first (only
        changed files are read again). The files are only read."""
        return self.server_songs(should_stop=should_stop)

    def server_browse(self, kind: str, should_stop=None) -> List[dict]:
        self._ensure_index()
        if kind == "artists":
            out = []
            for a in sorted(self._artists.values(), key=lambda a: a["name"].casefold()):
                out.append({**a, "_albums": len(a["_albums"])})
            return out
        if kind == "genres":
            counts: Dict[str, List[int]] = {}
            albums_by_genre: Dict[str, set] = {}
            for t in self._tracks.values():
                g = t.get("_genre") or ""
                if not g:
                    continue
                counts.setdefault(g, [0])[0] += 1
                albums_by_genre.setdefault(g, set()).add(t["album"]["id"])
            return sorted(({"name": g, "songs": c[0], "albums": len(albums_by_genre[g])}
                           for g, c in counts.items()), key=lambda g: g["name"].casefold())
        albums = list(self._albums.values())
        if kind == "albums_new":
            albums.sort(key=lambda a: a["_mtime"], reverse=True)
        elif kind == "albums_artist":
            albums.sort(key=lambda a: (a["artists"][0]["name"].casefold(), a["name"].casefold()))
        else:
            albums.sort(key=lambda a: a["name"].casefold())
        return albums

    def server_genre_songs(self, genre: str, should_stop=None) -> List[dict]:
        self._ensure_index()
        return [t for t in self._tracks.values() if (t.get("_genre") or "") == genre]

    # ------------------------------------------------------------------ #
    # Playback
    # ------------------------------------------------------------------ #
    def stream_url(self, track: dict) -> str:
        path = track.get("_path")
        if not path:
            # A resumed session keeps only slim tracks (no "_path"): the index may not
            # be built yet at that point, so build it before looking the song up.
            self._ensure_index()
            known = self._tracks.get(track.get("id") or "")
            path = (known or {}).get("_path")
        if not path or not os.path.exists(path):
            raise ProviderError(_t("The file is gone: rescan the music folder."))
        return path

    def context_tracks(self, context_uri: str) -> List[dict]:
        self._ensure_index()
        parts = str(context_uri or "").split(":", 2)
        if len(parts) < 3:
            return []
        kind, cid = parts[1], parts[2]
        if kind == "playlist":
            return [e["track"] for e in self.local_playlist_entries(cid) or []]
        if kind == "album":
            return self.album_tracks(cid, limit=None).get("items") or []
        if kind == "artist":
            return [t for t in self._tracks.values() if t["artists"][0]["id"] == cid]
        return []
