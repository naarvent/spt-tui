"""Write tags and cover art into downloaded audio files (for Navidrome & co).

YouTube gives bare ``.webm`` (Opus) / ``.m4a`` streams with no tags. Players
and servers such as Navidrome read tags from the file, and TagLib (what
Navidrome uses) does not read WebM, so:

* ``.webm`` is remuxed (``ffmpeg -c copy``, no re-encode, lossless) into an
  Ogg Opus ``.opus`` file;
* ``.opus`` / ``.ogg`` get Vorbis comments + a ``METADATA_BLOCK_PICTURE`` cover;
* ``.m4a`` / ``.mp4`` get iTunes atoms + ``covr``.

Tags come from an ``info`` dict (see :func:`merge_info`); multiple artists are
written as separate values (not one string with commas), which Navidrome
understands. ffmpeg cannot embed a cover in Ogg, hence ``mutagen``.

Nothing here raises: a failure returns ``None`` and leaves the file as it was.
"""
from __future__ import annotations

import base64
import os
import shutil
import subprocess
from typing import List, Optional, Tuple

from ..config import logger

# "?" is NOT here: it is a real album (XXXTENTACION's "?"); no provider uses it as a placeholder.
UNKNOWN_ALBUMS = ("-", "unknown", "unknown album")


def available() -> bool:
    try:
        import mutagen  # noqa: F401
        return True
    except ImportError:
        return False


def _names(raw) -> List[str]:
    out = []
    for a in raw or []:
        n = a.get("name") if isinstance(a, dict) else a
        n = str(n or "").strip()         # a dict without "name" wrote "None" in the tags (F3B-7)
        if n and n not in out:
            out.append(n)
    return out


def merge_info(track: dict, extra: Optional[dict] = None) -> dict:
    """What gets written: the track's own fields, overridden by whatever the
    provider found (``extra``): ``album``, ``album_artists``, ``year``, ``genre``,
    ``track_no``, ``track_total``, ``disc_no``, ``disc_total``, ``explicit``, ``release_type``, ``cover``
    (bytes) / ``cover_mime``, ``comment``. Unknown values are left out."""
    t, x = track or {}, extra or {}
    alb = t.get("album")
    album = str(x.get("album") or (alb.get("name") if isinstance(alb, dict) else alb) or "").strip()
    if album.lower() in UNKNOWN_ALBUMS:
        album = ""
    artists = _names(x.get("artists") or t.get("artists"))
    album_artists = _names(x.get("album_artists")) or artists[:1]
    info = {"title": str(x.get("title") or t.get("name") or "").strip(),
            "artists": artists, "album": album, "album_artists": album_artists}
    year = str(x.get("year") or "").strip()
    if year[:4].isdigit():
        info["year"] = year[:4]
    for k in ("track_no", "track_total", "disc_no", "disc_total"):
        try:
            if int(x.get(k) or 0) > 0:
                info[k] = int(x[k])
        except (TypeError, ValueError):
            pass
    if x.get("explicit") is not None:
        info["explicit"] = bool(x["explicit"])
    if str(x.get("genre") or "").strip():
        info["genre"] = str(x["genre"]).strip()
    if x.get("release_type"):
        info["release_type"] = str(x["release_type"]).strip().lower()
    if x.get("comment"):
        info["comment"] = str(x["comment"])
    if x.get("cover"):
        info["cover"] = bytes(x["cover"])
        info["cover_mime"] = x.get("cover_mime") or sniff_mime(info["cover"])
    return {k: v for k, v in info.items() if v not in ("", [], None)}


def sniff_mime(data: bytes) -> str:
    return "image/png" if data[:8] == b"\x89PNG\r\n\x1a\n" else "image/jpeg"


def remux_to_opus(path: str, *, timeout: float = 120.0, ext: str = ".opus",
                  container: str = "ogg") -> Optional[str]:
    """``x.webm`` -> ``x.opus`` (same audio, Ogg container), or with ``ext`` / ``container`` the
    audio of an ``.mp4`` with video -> ``.m4a``. The original is removed only after the new file
    is complete. None on any failure."""
    exe = shutil.which("ffmpeg")
    if not exe:
        return None
    dest = os.path.splitext(path)[0] + ext
    tmp = dest + ".remux"
    try:
        r = subprocess.run([exe, "-v", "error", "-y", "-i", path, "-map", "0:a:0", "-map_metadata", "-1",
                            "-c", "copy", "-f", container, tmp],
                           capture_output=True, text=True, timeout=timeout, check=False)
        if r.returncode != 0 or not os.path.isfile(tmp) or os.path.getsize(tmp) <= 0:
            logger.info("audio_tags: remux of %s failed: %s", os.path.basename(path), (r.stderr or "").strip()[:200])
            return None
        os.replace(tmp, dest)
        if os.path.abspath(dest) != os.path.abspath(path):
            os.remove(path)
        return dest
    except Exception:
        logger.exception("audio_tags: remux failed for %s", path)
        return None
    finally:
        try:
            if os.path.exists(tmp):
                os.remove(tmp)
        except OSError:
            pass


def _write_ogg(path: str, info: dict, cls) -> None:
    from mutagen.flac import Picture
    f = cls(path)
    f.delete()
    f = cls(path)
    t = f.tags if f.tags is not None else None
    if t is None:
        f.add_tags()
        t = f.tags
    def put(k, v):
        if v not in (None, "", []):
            t[k] = v if isinstance(v, list) else [str(v)]
    put("title", info.get("title"))
    put("artist", info.get("artists"))
    put("albumartist", info.get("album_artists"))
    put("album", info.get("album"))
    put("date", info.get("year"))
    put("genre", info.get("genre"))
    if info.get("track_no"):
        put("tracknumber", str(info["track_no"]))
    if info.get("track_total"):
        put("tracktotal", str(info["track_total"]))
    if info.get("disc_no"):
        put("discnumber", str(info["disc_no"]))
    if info.get("disc_total"):
        put("disctotal", str(info["disc_total"]))
    if info.get("explicit") is not None:
        put("itunesadvisory", "1" if info["explicit"] else "0")
    put("releasetype", info.get("release_type"))
    put("comment", info.get("comment"))
    if info.get("cover"):
        pic = Picture()
        pic.type, pic.mime, pic.desc, pic.data = 3, info["cover_mime"], "Cover", info["cover"]
        t["metadata_block_picture"] = [base64.b64encode(pic.write()).decode("ascii")]
    f.save()


def _write_mp4(path: str, info: dict) -> None:
    from mutagen.mp4 import MP4, MP4Cover, MP4FreeForm
    f = MP4(path)
    f.delete()
    f = MP4(path)
    if f.tags is None:
        f.add_tags()
    t = f.tags
    if info.get("title"): t["\xa9nam"] = [info["title"]]
    if info.get("artists"): t["\xa9ART"] = list(info["artists"])
    if info.get("album_artists"): t["aART"] = list(info["album_artists"])
    if info.get("album"): t["\xa9alb"] = [info["album"]]
    if info.get("year"): t["\xa9day"] = [info["year"]]
    if info.get("genre"): t["\xa9gen"] = [info["genre"]]
    if info.get("track_no"):
        t["trkn"] = [(info["track_no"], info.get("track_total") or 0)]
    if info.get("disc_no"):
        t["disk"] = [(info["disc_no"], info.get("disc_total") or 0)]
    if info.get("explicit") is not None:
        t["rtng"] = [1 if info["explicit"] else 0]
    if info.get("release_type"):
        t["----:com.apple.iTunes:RELEASETYPE"] = [MP4FreeForm(info["release_type"].encode("utf-8"))]
    if info.get("comment"): t["\xa9cmt"] = [info["comment"]]
    if info.get("cover"):
        fmt = MP4Cover.FORMAT_PNG if info["cover_mime"] == "image/png" else MP4Cover.FORMAT_JPEG
        t["covr"] = [MP4Cover(info["cover"], imageformat=fmt)]
    f.save()


def missing_tool(path: str) -> Optional[str]:
    """The program or package without which no file like ``path`` can be tagged here, or None."""
    if not available():
        return "mutagen"
    if os.path.splitext(path or "")[1].lower() in (".webm", ".mp4") and not shutil.which("ffmpeg"):
        return "ffmpeg"
    return None


def write_tags(path: str, track: dict, extra: Optional[dict] = None) -> Optional[str]:
    """Tag ``path`` in place (a ``.webm`` is first remuxed to ``.opus``).
    Returns the file's final path (which differs from ``path`` after a remux)
    or None if nothing could be written (no mutagen/ffmpeg, unsupported type,
    nothing to write, any error). Never raises. See :func:`write_tags_ex` to
    tell "remuxed but not tagged" from "tagged"."""
    return write_tags_ex(path, track, extra)[0]


def write_tags_ex(path: str, track: dict, extra: Optional[dict] = None) -> Tuple[Optional[str], bool]:
    """Like :func:`write_tags` but returns ``(final_path, tagged)``. ``tagged`` is False when the
    file was remuxed to ``.opus`` and writing the tags then failed: the file is playable but must
    not count as tagged (it would never be retried and would reach the server without metadata)."""
    if not path or not os.path.isfile(path) or not available():
        return None, False
    info = merge_info(track, extra)
    if not info:
        return None, False
    ext = os.path.splitext(path)[1].lower()
    work = path
    try:
        if ext == ".webm":
            work = remux_to_opus(path)
            if not work:
                return None, False
            ext = ".opus"
        elif ext == ".mp4":                 # a video: no server takes it, keep the audio alone
            work = remux_to_opus(path, ext=".m4a", container="mp4")
            if not work:
                return None, False
            ext = ".m4a"
        if ext in (".opus",):
            from mutagen.oggopus import OggOpus
            _write_ogg(work, info, OggOpus)
        elif ext == ".ogg":
            from mutagen.oggvorbis import OggVorbis
            _write_ogg(work, info, OggVorbis)
        elif ext in (".m4a", ".mp4"):
            _write_mp4(work, info)
        else:
            return None, False
        return work, True
    except Exception:
        logger.exception("audio_tags: could not tag %s", work)
        # A remuxed copy without tags is still a valid file: keep it, but say it is untagged.
        return (work if work != path and os.path.isfile(work) else None), False
