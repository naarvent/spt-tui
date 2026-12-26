"""Import from the data Spotify gives you: "Download your data" (Account › Privacy).

Spotify sends every user, Free or Premium, a ZIP with JSON files: ``YourLibrary.json`` (liked
songs, saved albums, followed artists) and ``Playlist1.json``, ``Playlist2.json``… (the
playlists with their songs). Reading that file uses no Spotify API at all, so it needs no
developer app (which since February 2026 only Premium accounts can create) and Spotify's
Developer Policy does not apply to it: it is the user's own data, on their own disk.

:class:`ExportSource` has the shape ``SpotifyImporter`` expects from a source (the same as
``SpotifySource``), so Import from Spotify works unchanged. The export has no song lengths;
matching then leans on title, artists and album (``score_candidate`` gives a neutral length
score, no automatic penalty).

Exportify's files (https://exportify.app: a CSV per playlist, or all of them in a ZIP) are read here too,
as the same kind of source: see ``spt_tui/spotify/exportify.py``.

Accepted: the ZIP itself, the folder it unpacks to (any depth: ``Spotify Account Data/``), or
one of its JSON files (``YourLibrary.json`` / ``Playlist*.json``; their siblings are read too).
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import zipfile
from typing import Dict, List, Optional

from ..i18n import t as _t

LIBRARY_FILE = "YourLibrary.json"
_PLAYLIST_RE = re.compile(r"^Playlist\d*\.json$", re.I)
MAX_JSON_BYTES = 200 * 1024 * 1024        # a file bigger than this is not Spotify's export
MAX_TOTAL_BYTES = 400 * 1024 * 1024       # all its files together
MAX_DEPTH = 4                             # folders below the one given


class ExportError(RuntimeError):
    """Not a Spotify data export, or unreadable."""


def _expand(path: str) -> str:
    return os.path.abspath(os.path.expanduser((path or "").strip().strip('"').strip("'")))


def _relevant(name: str) -> bool:
    base = os.path.basename(name)
    return base == LIBRARY_FILE or bool(_PLAYLIST_RE.match(base))


def _relevant_in_zip(name: str) -> bool:
    """In a ZIP, CSV files too (Exportify's). Not in a folder: ~/Downloads is full of other CSVs."""
    return _relevant(name) or (name.lower().endswith(".csv") and not name.startswith("__MACOSX/"))


def is_exportify_csv(data: bytes) -> bool:
    """The start of a CSV with Spotify's track or album URIs in it."""
    head = data.decode("utf-8-sig", "replace").splitlines()[:20]
    return len(head) > 1 and any(re.match(r'"?spotify:(track|album|episode|local):', line) for line in head[1:])


# How Exportify calls Liked Songs (its file name is the playlist's, lower case, spaces as "_").
_LIKED_NAMES = {"liked", "liked_songs", "canciones_que_te_gustan", "tus_me_gusta"}


def _too_big(name: str) -> ExportError:
    return ExportError(_t("{} is too big to be Spotify's export.", os.path.basename(name)))


def _walk(folder: str):
    """``(path, name)`` of the export's files in ``folder``, at most MAX_DEPTH folders down."""
    for root, dirs, files in os.walk(folder):
        dirs.sort()
        if os.path.relpath(root, folder).count(os.sep) >= MAX_DEPTH - 1 and root != folder:
            dirs[:] = []            # not deeper HERE; the folders next to this one still count
        for f in sorted(files):
            if _relevant(f):
                yield os.path.join(root, f), f


def _read_files(path: str) -> Dict[str, bytes]:
    """``{name inside the export: bytes}`` of its library / playlist files. The names keep their folder:
    two exports unpacked side by side both have a ``Playlist1.json``. An identical copy is read once."""
    out: Dict[str, bytes] = {}
    seen = set()
    total = 0

    def add(name: str, size: int, read) -> None:
        nonlocal total
        if size > MAX_JSON_BYTES or total + size > MAX_TOTAL_BYTES:
            raise _too_big(name)
        data = read()
        total += len(data)
        if len(data) > MAX_JSON_BYTES or total > MAX_TOTAL_BYTES:
            raise _too_big(name)          # a size that was not true
        digest = hashlib.sha256(data).digest()
        if digest not in seen:
            seen.add(digest)
            out[name] = data

    p = _expand(path)
    if os.path.isfile(p) and zipfile.is_zipfile(p):
        with zipfile.ZipFile(p) as zf:
            for info in zf.infolist():
                if not info.is_dir() and _relevant_in_zip(info.filename):
                    with zf.open(info) as fh:
                        add(info.filename, info.file_size, lambda fh=fh: fh.read(MAX_JSON_BYTES + 1))
        return out
    if os.path.isfile(p):
        if not _relevant(p):
            raise ExportError(_t("Not a file of Spotify's data export: {}", os.path.basename(p)))
        p = os.path.dirname(p)
    if not os.path.isdir(p):
        raise ExportError(_t("Not found: {}", path))
    for fp, _name in _walk(p):
        with open(fp, "rb") as fh:
            add(os.path.relpath(fp, p), os.path.getsize(fp), lambda fh=fh: fh.read(MAX_JSON_BYTES + 1))
    return out


def looks_like_export(raw: str) -> bool:
    """A path (ZIP, folder or JSON) that holds Spotify's data export, by the names of its files only
    (the import box asks this on the UI thread). Never raises."""
    try:
        p = _expand(raw)
        if not raw or not os.path.exists(p):
            return False
        if os.path.isfile(p):
            if zipfile.is_zipfile(p):
                with zipfile.ZipFile(p) as zf:
                    return any(_relevant_in_zip(n) for n in zf.namelist())
            return _relevant(p)
        return next(_walk(p), None) is not None
    except Exception:
        return False


def _uri_id(uri: str) -> str:
    parts = str(uri or "").split(":")
    return parts[-1] if len(parts) == 3 and parts[0] == "spotify" else ""


def _synthetic(*parts: str) -> str:
    return "x" + hashlib.sha1("\x1f".join(p or "" for p in parts).encode("utf-8")).hexdigest()[:21]


def _track(name: str, artist: str, album: str, uri: str) -> Optional[dict]:
    if not name:
        return None
    return {"id": _uri_id(uri) or _synthetic(name, artist, album), "name": name,
            "artists": [artist] if artist else [], "album": album or "", "duration_ms": 0}


class ExportSource:
    """What can be imported from a Spotify data export (``SpotifySource``'s shape)."""

    def __init__(self, files: Dict[str, bytes]):
        self._liked: List[dict] = []
        self._albums: List[dict] = []
        self._artists: List[dict] = []
        self._playlists: List[dict] = []
        self._pl_tracks: Dict[str, List[dict]] = {}
        self._pl_seen: Dict[str, int] = {}
        self.skipped = 0          # podcast episodes, local files, audiobooks
        def base(n: str) -> str:
            return os.path.basename(n.replace("\\", "/"))

        for name in sorted(n for n in files if base(n) == LIBRARY_FILE):
            self._read_library(self._json(files[name], LIBRARY_FILE))
        for name in sorted(n for n in files if n.lower().endswith(".csv")):
            self._read_csv(base(name), files[name])
        for name in sorted((n for n in files if base(n) != LIBRARY_FILE and not n.lower().endswith(".csv")),
                           key=lambda n: (os.path.dirname(n), int(re.sub(r"\D", "", base(n)) or 0))):
            self._read_playlists(self._json(files[name], name))
        if not (self._liked or self._albums or self._artists or self._playlists):
            raise ExportError(_t("Spotify's data export has no songs, albums, artists or playlists here."))

    @classmethod
    def from_path(cls, path: str) -> "ExportSource":
        files = _read_files(path)
        if not files:
            raise ExportError(_t("No {} or Playlist*.json there: is it Spotify's «Download your data» export?",
                                 LIBRARY_FILE))
        return cls(files)

    @classmethod
    def from_csv(cls, paths: List[str]) -> "ExportSource":
        """Exportify's CSV files, saved one by one."""
        files = {}
        for p in paths:
            if os.path.getsize(p) > MAX_JSON_BYTES:
                raise _too_big(p)
            with open(p, "rb") as fh:
                files[os.path.basename(p)] = fh.read()
        return cls(files)

    def _read_csv(self, name: str, data: bytes) -> None:
        """One playlist of Exportify (or Liked Songs, or the saved albums)."""
        import csv
        import io
        from ..library.playlist_io import PlaylistFileError, _read_csv
        text = data.decode("utf-8-sig", "replace")
        # "my_mix (1).csv": the browser's copy number is not part of the name.
        stem = re.sub(r" \(\d+\)$", "", os.path.splitext(name)[0])
        if stem == "saved_albums":
            for r in list(csv.reader(io.StringIO(text)))[1:]:
                if len(r) > 3 and r[0].startswith("spotify:album:"):
                    self._albums.append({"id": _uri_id(r[0]), "name": r[1],
                                         "artists": [a.strip() for a in re.split(r"(?<!\\), ", r[3]) if a.strip()]})
            return
        try:
            _name, rows = _read_csv(text, stem)
        except PlaylistFileError:
            return                          # some other CSV in the ZIP
        tracks = [{"id": _uri_id(str(t.get("uri") or "")) or _synthetic(t["name"], *t["artists"][:1], t["album"]),
                   "name": t["name"], "artists": list(t["artists"]), "album": t["album"],
                   "duration_ms": int(t.get("duration_ms") or 0)} for t in rows]
        if stem in _LIKED_NAMES:
            self._liked.extend(tracks)
            return
        title = stem.replace("_", " ").strip() or name
        title = title[:1].upper() + title[1:]
        # The id comes from the file's name, so importing it again refreshes the same playlist.
        pid = "csv-" + _synthetic(stem)[1:]
        if pid in self._pl_tracks:
            pid = "csv-" + _synthetic(name)[1:]
        self._pl_tracks[pid] = tracks
        self._playlists.append({"id": pid, "name": title, "total": len(tracks), "snapshot": ""})

    @staticmethod
    def _json(data: bytes, name: str):
        try:
            return json.loads(data.decode("utf-8-sig"))
        except (ValueError, UnicodeDecodeError) as exc:
            raise ExportError(_t("{} is not readable JSON ({}).", name, type(exc).__name__)) from None

    def _read_library(self, d) -> None:
        if not isinstance(d, dict):
            return
        # Several exports in one folder: what is in two of them counts once.
        have = {x["id"] for x in self._liked + self._albums + self._artists}
        for t in d.get("tracks") or []:
            if isinstance(t, dict):
                tr = _track(str(t.get("track") or ""), str(t.get("artist") or ""), str(t.get("album") or ""),
                            str(t.get("uri") or ""))
                if tr and tr["id"] not in have:
                    self._liked.append(tr)
        for a in d.get("albums") or []:
            if isinstance(a, dict) and a.get("album"):
                aid = _uri_id(a.get("uri")) or _synthetic(a.get("album"), a.get("artist"))
                if aid not in have:
                    self._albums.append({"id": aid, "name": str(a["album"]), "artists": [str(a.get("artist") or "")]})
        for a in d.get("artists") or []:
            if isinstance(a, dict) and a.get("name"):
                aid = _uri_id(a.get("uri")) or _synthetic(a.get("name"))
                if aid not in have:
                    self._artists.append({"id": aid, "name": str(a["name"])})

    def _read_playlists(self, d) -> None:
        if not isinstance(d, dict):
            return
        seen = self._pl_seen  # across all PlaylistN.json files
        for pl in d.get("playlists") or []:
            if not isinstance(pl, dict):
                continue
            name = str(pl.get("name") or _t("(no name)"))
            n = seen[name] = seen.get(name, 0) + 1
            pid = "export-" + _synthetic(name, str(n))[1:]
            tracks = []
            for it in pl.get("items") or []:
                t = (it or {}).get("track") if isinstance(it, dict) else None
                tr = _track(str(t.get("trackName") or ""), str(t.get("artistName") or ""),
                            str(t.get("albumName") or ""), str(t.get("trackUri") or "")) if isinstance(t, dict) else None
                if tr:
                    tracks.append(tr)
                else:
                    self.skipped += 1
            self._pl_tracks[pid] = tracks
            self._playlists.append({"id": pid, "name": name, "total": len(tracks), "snapshot": ""})

    # --- the part of SpotifySource the importer uses ------------------------ #
    def playlists(self) -> List[dict]:
        return list(self._playlists)

    def playlist_tracks(self, pid: str) -> List[dict]:
        return list(self._pl_tracks.get(pid, []))

    def liked_tracks(self) -> List[dict]:
        return list(self._liked)

    def saved_albums(self) -> List[dict]:
        return list(self._albums)

    def followed_artists(self) -> List[dict]:
        return list(self._artists)

    def summary(self) -> dict:
        return {"liked": len(self._liked), "albums": len(self._albums), "artists": len(self._artists),
                "playlists": self.playlists()}
