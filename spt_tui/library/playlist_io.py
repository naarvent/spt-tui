"""Playlists in and out of the app: export to a file, import from a file, and
copy a playlist from one provider to another.

Formats written: ``.json`` (everything the app knows about each track, the one
to use between two copies of this app) and ``.m3u8`` (what other players read:
file paths for local files, web links for the streaming providers).

Formats read: that ``.json``, ``.m3u`` / ``.m3u8`` (``#EXTINF`` lines), ``.csv``
(Exportify and similar: a header with track / artist columns) and plain text
(one ``Artist - Title`` per line).

A track read from a file is a *description* (name, artists, album, length).
``resolve_tracks`` turns descriptions into the target provider's own tracks:
directly when the description already belongs to it, otherwise by search with
the same matcher as Import from Spotify.
"""

from __future__ import annotations

import csv
import io
import json
import os
import re
from typing import Callable, Dict, List, Optional, Tuple

from .. import __version__, config
from ..config import logger
from .local_library import atomic_write_json
from ..i18n import t as _t

FORMAT_ID = "spt-tui-playlist"
READABLE = (".json", ".m3u", ".m3u8", ".csv", ".txt")
_BAD_NAME = re.compile(r'[\\/:*?"<>|\x00-\x1f]+')
_WEB = {"ytmusic": "https://music.youtube.com/watch?v={id}",
        "spotify": "https://open.spotify.com/track/{id}"}


class PlaylistFileError(Exception):
    """The file cannot be read as a playlist (the message is for the user)."""


# --------------------------------------------------------------------------- #
# Descriptions
# --------------------------------------------------------------------------- #
def describe(track: dict, provider_name: str = "") -> Optional[dict]:
    """The portable description of a provider track."""
    if not isinstance(track, dict) or not (track.get("name") or track.get("uri")):
        return None
    alb = track.get("album") if isinstance(track.get("album"), dict) else {}
    out = {"name": str(track.get("name") or ""),
           "artists": [str(a.get("name")) for a in track.get("artists") or []
                       if isinstance(a, dict) and a.get("name")],
           "album": str(alb.get("name") or ""),
           "duration_ms": int(track.get("duration_ms") or 0),
           "id": track.get("id"), "uri": track.get("uri"), "provider": provider_name}
    if track.get("_path"):
        out["path"] = track["_path"]
    return out


def export_dir() -> str:
    cfg = config.LOCAL_CFG if isinstance(config.LOCAL_CFG, dict) else {}
    raw = os.getenv("SPT_EXPORT_DIR") or cfg.get("export_dir") or ""
    if raw:
        return os.path.abspath(os.path.expanduser(str(raw)))
    return os.path.join(config.CACHE_DIR, "exports")


# Names Windows will not create, whatever the extension (D11).
_RESERVED = {"con", "prn", "aux", "nul", *(f"com{i}" for i in range(1, 10)),
             *(f"lpt{i}" for i in range(1, 10))}


def safe_name(name: str) -> str:
    s = _BAD_NAME.sub(" ", str(name or "")).strip(" .")
    s = re.sub(r"\s+", " ", s)[:120]
    # Disks cap a name at 255 BYTES (120 CJK characters are 360), and "(2)", the extension and
    # the temporary suffix need room.
    s = s.encode("utf-8", "replace")[:180].decode("utf-8", "ignore").strip(" .") or "playlist"
    if s.split(".")[0].strip().lower() in _RESERVED:
        s = "_" + s
    return s


def _export_base(directory: str, name: str, provider_name: str, playlist_id: str = "") -> str:
    """Path (without extension) for this playlist. A file left there by the
    same playlist (same name and provider) is overwritten; one from another
    playlist whose name cleans to the same text ("A/B" and "A:B", or the same
    name in two providers) is kept and this one gets " (2)", " (3)"... (D11)."""
    stem = safe_name(name)
    for n in range(1, 1000):
        base = os.path.join(directory, stem if n == 1 else f"{stem} ({n})")
        if not os.path.exists(base + ".json") and not os.path.exists(base + ".m3u8"):
            return base
        try:
            with open(base + ".json", encoding="utf-8") as f:
                old = json.load(f)
            if (old.get("name") == name and old.get("provider") == provider_name
                    and (not playlist_id or old.get("id", playlist_id) == playlist_id)):
                return base
        except (OSError, ValueError, AttributeError):
            pass
    return os.path.join(directory, stem)


# --------------------------------------------------------------------------- #
# Export
# --------------------------------------------------------------------------- #
def _one_line(text) -> str:
    """A name / title / album on one M3U line: a newline in it would end the
    line and the rest be read back as a track location (A-1)."""
    return re.sub(r"[\r\n]+", " ", str(text or ""))


def m3u_text(name: str, tracks: List[dict]) -> str:
    lines = ["#EXTM3U", f"#PLAYLIST:{_one_line(name)}"]
    for t in tracks:
        secs = int(round((t.get("duration_ms") or 0) / 1000)) or -1
        artist = ", ".join(str(a) for a in (t.get("artists") or []))
        title = f"{artist} - {t.get('name')}" if artist else str(t.get("name") or "")
        lines.append(f"#EXTINF:{secs},{_one_line(title)}")
        if t.get("album"):
            lines.append(f"#EXTALB:{_one_line(t['album'])}")
        if t.get("path"):
            lines.append(_one_line(t["path"]))
        else:
            web = _WEB.get(str(t.get("provider") or ""))
            # Players need a location line; for the providers with no public
            # link the uri is kept (this app reads it back, others skip it).
            lines.append(web.format(id=t.get("id")) if web and t.get("id") else str(t.get("uri") or ""))
    return "\n".join(lines) + "\n"


def export_playlist(name: str, tracks: List[dict], provider_name: str, *,
                    directory: Optional[str] = None, playlist_id: str = "") -> Dict[str, str]:
    """Write ``<name>.json`` and ``<name>.m3u8``. Returns ``{"json": path, "m3u": path}``."""
    directory = directory or export_dir()
    os.makedirs(directory, exist_ok=True)
    described = [d for d in (describe(t, provider_name) for t in tracks) if d]
    base = _export_base(directory, name, provider_name, playlist_id)
    atomic_write_json(base + ".json", {"format": FORMAT_ID, "version": 1, "app": __version__,
                                       "name": name, "provider": provider_name,
                                       **({"id": playlist_id} if playlist_id else {}),
                                       "tracks": described}, indent=2)
    tmp = base + ".m3u8.tmp"
    # surrogateescape: a file name that is not UTF-8 goes out with its own bytes.
    with open(tmp, "w", encoding="utf-8", errors="surrogateescape") as f:
        f.write(m3u_text(name, described))
    config.replace_file(tmp, base + ".m3u8")
    return {"json": base + ".json", "m3u": base + ".m3u8", "count": len(described)}


# --------------------------------------------------------------------------- #
# Reading files
# --------------------------------------------------------------------------- #
def _split_title(text: str) -> Tuple[List[str], str]:
    text = text.strip()
    for sep in (" - ", " – ", " — "):
        if sep in text:
            artist, title = text.split(sep, 1)
            return [a.strip() for a in re.split(r"\s*[,;]\s*", artist) if a.strip()], title.strip()
    return [], text


def _from_location(loc: str) -> dict:
    out: dict = {}
    m = re.search(r"music\.youtube\.com/watch\?v=([\w-]{6,})", loc)
    if m:
        return {"id": m.group(1), "uri": f"ytmusic:track:{m.group(1)}", "provider": "ytmusic"}
    m = re.search(r"open\.spotify\.com/track/(\w+)", loc)
    if m:
        return {"id": m.group(1), "uri": f"spotify:track:{m.group(1)}", "provider": "spotify"}
    m = re.match(r"(\w+):track:(.+)$", loc)
    if m:
        return {"id": m.group(2), "uri": loc, "provider": m.group(1)}
    if loc.lower().startswith("file://"):
        # file:///home/u/x.mp3 is a local file, not a web link (F3B-14).
        from urllib.parse import urlparse
        from urllib.request import url2pathname
        u = urlparse(loc)
        out["path"] = url2pathname((("//" + u.netloc) if u.netloc and u.netloc != "localhost" else "") + u.path)
    elif "://" not in loc:
        p = loc
        if os.sep == "/" and "\\" in p and not re.match(r"^[A-Za-z]:", p):
            p = p.replace("\\", "/")         # a relative path from a Windows list (F3B-14)
        out["path"] = p
    return out


def _read_m3u(text: str, base_dir: str, fallback: str) -> Tuple[str, List[dict]]:
    name, tracks, pending = fallback, [], None
    for raw in text.splitlines():
        line = raw.strip().lstrip("﻿")
        if not line:
            continue
        if line.startswith("#PLAYLIST:"):
            name = line[10:].strip() or name
        elif line.startswith("#EXTINF:"):
            head, _, title = line[8:].partition(",")
            artists, tname = _split_title(title)
            try:
                secs = int(float(head.split()[0])) if head.strip() else 0
            except ValueError:
                secs = 0
            pending = {"name": tname, "artists": artists, "album": "",
                       "duration_ms": max(0, secs) * 1000}
        elif line.startswith("#EXTALB:") and pending is not None:
            pending["album"] = line[8:].strip()
        elif not line.startswith("#"):
            t = pending or {"artists": [], "album": "", "duration_ms": 0}
            t.update(_from_location(line))
            if t.get("path") and not os.path.isabs(t["path"]):
                t["path"] = os.path.normpath(os.path.join(base_dir, t["path"]))
            if not t.get("name"):
                # No #EXTINF: the file name is all there is.
                stem = os.path.splitext(re.split(r"[\\/]", line)[-1])[0]   # "\\" too: Windows lists
                # A track number, not a title: "03 - x", "3. x", "03 x"; never "99 Luftballons".
                t["artists"], t["name"] = _split_title(
                    re.sub(r"^(?:\d{1,3}\s*[-._]+\s*|0\d{1,2}\s+)(?=\S)", "", stem))
            tracks.append(t)
            pending = None
    return name, tracks


def _csv_artists(cell: str) -> List[str]:
    """Artists of one CSV cell. Exportify joins them with ", " and writes a
    comma inside a name as "\\," ("Earth\\, Wind & Fire"); other tools use ";".
    Splitting on every comma cut those names in two (D12)."""
    parts = cell.split(";") if ";" in cell else re.split(r"(?<!\\),", cell)
    return [a.replace("\\,", ",").strip() for a in parts if a.replace("\\,", ",").strip()]


def _clean_description(t: dict) -> dict:
    """One track of a .json edited by hand or written by another tool: a text
    duration ("3:05") aborted the whole copy, a text "artists" was split into
    letters (F3B-5)."""
    out = dict(t)
    try:
        d = float(out.get("duration_ms") or 0)
        out["duration_ms"] = int(d) if d == d and 0 <= d < 1e10 else 0
    except (TypeError, ValueError, OverflowError):
        out["duration_ms"] = 0
    arts = out.get("artists")
    if isinstance(arts, str):
        arts = [arts]
    elif not isinstance(arts, list):
        arts = []
    out["artists"] = [str(a.get("name") if isinstance(a, dict) else a).strip() for a in arts
                      if (a.get("name") if isinstance(a, dict) else a)]
    for k in ("name", "album"):
        if out.get(k) is not None and not isinstance(out[k], str):
            out[k] = str(out[k])
    return out


def _read_csv(text: str, fallback: str) -> Tuple[str, List[dict]]:
    # StringIO, not splitlines(): a quoted cell may hold a line break (D12).
    # Excel writes ";" (or a tab) where the comma is the decimal mark (Spanish, German...).
    first = next((ln for ln in text.splitlines() if ln.strip()), "")
    sep = max(",;\t", key=first.count)
    try:
        rows = list(csv.reader(io.StringIO(text), delimiter=sep))
    except csv.Error as exc:                      # a cell over 128 KB… (F3B-14)
        raise PlaylistFileError(_t("That .csv file could not be read: {}", str(exc))) from exc
    if not rows:
        return fallback, []
    head = [h.strip().lower().lstrip("﻿") for h in rows[0]]

    def col(*names, exact=False):
        for n in names:
            for i, h in enumerate(head):
                if h == n:
                    return i
        if exact:
            return None
        for n in names:
            for i, h in enumerate(head):
                if n in h:
                    return i
        return None
    by_uri = _columns_by_uri(rows[1:])
    if by_uri is not None:
        # Exportify writes its header in the language of the browser: its links say which column is which.
        c_uri, c_name, c_art, c_alb = by_uri
        c_dur = next((i for i, h in enumerate(head) if h.endswith("(ms)") or h == "duration_ms"), None)
        return fallback, _csv_tracks(rows[1:], c_name, c_art, c_alb, c_dur, c_uri)
    c_name = col("track name", "title", "track", "name", "song")
    c_art = col("artist name(s)", "artist names", "artist name", "artists", "artist")
    c_alb = col("album name", "album", exact=True)    # never "Album Artist Name(s)"
    c_dur = col("duration (ms)", "duration_ms", "track duration (ms)", "duration")
    c_uri = col("track uri", "spotify uri", "uri")
    if c_name is None or c_art is None:
        raise PlaylistFileError(_t("This CSV has no track/artist columns (expected a header such as "
                                "'Track Name' and 'Artist Name(s)')."))
    return fallback, _csv_tracks(rows[1:], c_name, c_art, c_alb, c_dur, c_uri)


def _columns_by_uri(rows: List[List[str]]) -> Optional[Tuple[int, int, int, Optional[int]]]:
    """``(uri, name, artists, album)`` columns of an Exportify file: each name follows its Spotify URI."""
    for r in rows[:50]:
        def after(kind: str) -> Optional[int]:
            i = next((i for i, c in enumerate(r) if c.strip().startswith(f"spotify:{kind}:")), None)
            return i if i is not None and i + 1 < len(r) else None
        t, a, al = after("track"), after("artist"), after("album")
        if t is not None and a is not None and t < a:
            return t, t + 1, a + 1, (al + 1 if al is not None else None)
    return None


def _csv_tracks(rows: List[List[str]], c_name, c_art, c_alb, c_dur, c_uri) -> List[dict]:
    tracks = []
    for r in rows:
        def cell(i):
            return r[i].strip() if i is not None and i < len(r) else ""
        if not cell(c_name):
            continue
        try:
            dur = int(float(cell(c_dur) or 0))
        except (ValueError, OverflowError):       # "inf" (F3B-14)
            dur = 0
        if dur and dur < 20000:           # seconds, not milliseconds
            dur *= 1000
        t = {"name": cell(c_name),
             "artists": _csv_artists(cell(c_art)),
             "album": cell(c_alb), "duration_ms": dur}
        t.update({k: v for k, v in _from_location(cell(c_uri)).items() if k != "path"} if cell(c_uri) else {})
        tracks.append(t)
    return tracks


def _decode(raw: bytes, ext: str) -> str:
    """The text of a playlist file. Not everything is UTF-8: Windows players and Excel write
    .m3u / .csv / .txt in the system's code page, and accents turned into "\ufffd" match nothing."""
    if raw[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return raw.decode("utf-16", "replace")
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        if ext == ".m3u8":            # UTF-8 by definition: only a path in it is not
            return raw.decode("utf-8-sig", "surrogateescape")
        return raw.decode("utf-8-sig", "replace") if ext == ".json" else raw.decode("cp1252", "replace")


def read_playlist_file(path: str) -> Tuple[str, List[dict]]:
    """``(playlist name, [track descriptions])``. Raises PlaylistFileError."""
    path = os.path.abspath(os.path.expanduser(path))
    ext = os.path.splitext(path)[1].lower()
    fallback = os.path.splitext(os.path.basename(path))[0]
    if ext not in READABLE:
        raise PlaylistFileError(_t("Not a playlist file: use .json, .m3u, .m3u8, .csv or .txt."))
    try:
        with open(path, "rb") as f:
            text = _decode(f.read(), ext).replace("\r\n", "\n").replace("\r", "\n")
    except OSError as exc:
        raise PlaylistFileError(_t("Could not read the file ({}).", exc.strerror or type(exc).__name__)) from exc
    if ext == ".json":
        try:
            data = json.loads(text)
        except ValueError as exc:
            raise PlaylistFileError(_t("That .json file is not valid JSON.")) from exc
        if not isinstance(data, dict) or not isinstance(data.get("tracks"), list):
            raise PlaylistFileError(_t("That .json file is not a playlist exported by SPT-TUI."))
        tracks = [_clean_description(t) for t in data["tracks"]
                  if isinstance(t, dict) and (t.get("name") or t.get("uri"))]
        name, out = str(data.get("name") or fallback), tracks
    elif ext in (".m3u", ".m3u8"):
        name, out = _read_m3u(text, os.path.dirname(path), fallback)
    elif ext == ".csv":
        name, out = _read_csv(text, fallback)
    else:
        out = []
        for line in text.splitlines():
            line = line.strip()
            if line and not line.startswith("#"):
                artists, title = _split_title(line)
                out.append({"name": title, "artists": artists, "album": "", "duration_ms": 0})
        name = fallback
    if not out:
        raise PlaylistFileError(_t("No tracks found in that file."))
    return name, out


# --------------------------------------------------------------------------- #
# Descriptions -> the target provider's tracks
# --------------------------------------------------------------------------- #
class _SearchAdapter:
    """Gives ``import_search`` to providers that only have ``search``."""

    def __init__(self, provider):
        self._p = provider
        self.name = getattr(provider, "name", "")

    def import_search(self, query: str, kind: str = "track", *, lax: bool = False) -> List[dict]:
        fn = getattr(self._p, "import_search", None)
        if callable(fn):
            return fn(query, kind, lax=lax)
        page = self._p.search(query, kind, limit=20 if lax else 10) or {}
        if "items" not in page and isinstance(page.get(kind + "s"), dict):
            page = page[kind + "s"]           # raw Spotify shape: {"tracks": {"items": [...]}}
        return [x for x in page.get("items") or [] if x]


def _direct(provider, d: dict) -> Optional[dict]:
    """The provider's own track for a description that already points at it."""
    name = getattr(provider, "name", "")
    if d.get("path") and name == "local":
        by_path = getattr(provider, "track_by_path", None)
        if callable(by_path):
            hit = by_path(d["path"])
            if hit:
                return hit
    if d.get("provider") == name and d.get("id"):
        try:
            fetch = getattr(provider, "fetch_track", None) or provider.track
            t = fetch(str(d["id"]))
            if isinstance(t, dict) and t.get("uri"):
                return t
        except Exception:
            logger.info("playlist import: %s no longer has %s", name, d.get("uri"))
    return None


MAX_OFFLINE_IN_A_ROW = 5


def resolve_tracks(provider, descriptions: List[dict], *, matcher=None,
                   on_progress: Optional[Callable[[int, int], None]] = None,
                   should_stop: Optional[Callable[[], bool]] = None) -> dict:
    """``{"tracks": [provider tracks], "matched", "doubtful", "not_found": [descriptions],
    "pairs": [{"desc", "track" (or None), "status"}]}`` with status ``ok`` / ``doubtful`` /
    ``not_found`` / ``duplicate`` (two different source songs matched to the same track:
    one of them is likely wrong). Doubtful matches are included (and listed) like Import
    from Spotify does."""
    from ..spotify.spotify_import import TrackMatcher
    if matcher is None:
        matcher = TrackMatcher(_SearchAdapter(provider), cache_path=os.path.join(
            config.CACHE_DIR, f"transfer_match_cache_{getattr(provider, 'name', 'x')}.json"))
    out, doubtful, missing, pairs = [], [], [], []
    total = len(descriptions)
    offline = 0
    for i, d in enumerate(descriptions, 1):
        if should_stop is not None and should_stop():
            break
        hit = _direct(provider, d)
        status = "ok"
        if hit is None and d.get("name"):
            src = {"id": d.get("uri") or f"{d.get('name')}|{'|'.join(d.get('artists') or [])}",
                   "name": d.get("name") or "", "artists": list(d.get("artists") or []),
                   "album": d.get("album") or "", "duration_ms": int(d.get("duration_ms") or 0)}
            try:
                res = matcher.match_track(src)
                offline = 0
            except ConnectionError:
                offline += 1
                if offline >= MAX_OFFLINE_IN_A_ROW:
                    # The network, not the songs: "not found" for all the rest would be false.
                    matcher.save()
                    raise
                res = {"status": "not_found", "track": None}
            if res.get("track"):
                hit = res["track"]
                if res.get("status") == "doubtful":
                    doubtful.append(d)
                    status = "doubtful"
        if hit is not None:
            out.append(hit)
        else:
            missing.append(d)
            status = "not_found"
        pairs.append({"desc": d, "track": hit, "status": status})
        if on_progress is not None:
            on_progress(i, total)
    try:
        matcher.save()
    except Exception:
        logger.debug("playlist import: match cache not saved", exc_info=True)
    mark_duplicates(pairs)
    return {"tracks": out, "matched": len(out), "doubtful": doubtful, "not_found": missing, "pairs": pairs}


def _src_key(d: dict) -> str:
    return (d.get("uri") or f"{(d.get('name') or '').lower()}|{'|'.join(a.lower() for a in d.get('artists') or [])}")


def mark_duplicates(pairs: List[dict]) -> None:
    """Status ``duplicate`` for every pair whose target track another, DIFFERENT source
    song also got (the same song twice in the source is not flagged)."""
    by_uri: dict = {}
    for p in pairs:
        t = p.get("track")
        if t and t.get("uri"):
            by_uri.setdefault(t["uri"], set()).add(_src_key(p["desc"]))
    for p in pairs:
        t = p.get("track")
        if t and t.get("uri") and len(by_uri.get(t["uri"], ())) > 1:
            p["status"] = "duplicate"


def tracks_from_pairs(pairs: List[dict]) -> List[dict]:
    """The tracks to put in the new playlist, in order (skipped / not found left out)."""
    return [p["track"] for p in pairs if p.get("track") and not p.get("skip")]


def create_playlist_from(provider, name: str, tracks: List[dict], *,
                         left_out: Optional[list] = None) -> Optional[str]:
    """Create ``name`` on ``provider`` with ``tracks``. Returns the playlist id. ``left_out`` gets
    the uris the provider refused (it answers False, it does not raise)."""
    pl = provider.create_playlist(name, public=False, description="")
    pid = (pl or {}).get("id") if isinstance(pl, dict) else pl
    if not pid:
        return None
    uris = [t.get("uri") for t in tracks if t.get("uri")]
    for off in range(0, len(uris), 100):
        block = uris[off:off + 100]
        if provider.add_items_to_playlist(pid, block) is False and left_out is not None:
            left_out.extend(block)
    return pid


FETCH_CAP = 200_000


def fetch_playlist_tracks(provider, kind: str, pid: Optional[str]) -> List[dict]:
    """Every track of a playlist (``kind`` "playlist") or of Liked Songs ("liked")."""
    out: List[dict] = []
    offset, step = 0, 100 if kind == "playlist" else 50
    while True:
        if kind == "playlist":
            page = provider.playlist_items(pid, limit=step, offset=offset) or {}
        else:
            page = provider.saved_tracks(limit=step, offset=offset) or {}
        items = page.get("items") or []
        for e in items:
            t = (e.get("track") or e.get("item")) if isinstance(e, dict) and ("track" in e or "item" in e) else e
            if isinstance(t, dict) and (t.get("type") or "track") == "track":
                out.append(t)
        offset += len(items)
        if not items or not page.get("next"):
            break
        if offset >= FETCH_CAP:          # only a guard against an endless ``next`` (D9)
            logger.warning("Playlist read stopped at %d tracks (safety cap)", offset)
            break
    return out
