"""Copy somebody else's playlist into a private one of the user's own, and keep it up to date.

Developer Policy III.9 only lets an app move the user's OWN data to another service, so a followed
playlist cannot be exported or sent to a server. It can be copied, inside Spotify, to a private,
non-collaborative playlist. The link is remembered (ids only) so new songs can be added later.
Syncing only adds: nothing the user put in the copy, or removed from it, is touched.
"""
from __future__ import annotations

import base64
import io
import json
import os
import threading
from typing import Dict, List, Optional

from .. import config
from ..config import logger
from ..i18n import t as _t
from ..library.local_library import atomic_write_json

LINKS_FILE = "playlist_links.json"
AUTO_KEY = "sync_copies_on_start"
FIELDS = "items(item(uri),track(uri)),next"      # only what is used: far smaller answers
MAX_COVER = 256 * 1024          # Spotify's limit for the base64 body
PLAYABLE = ("spotify:track:", "spotify:episode:")


def _path() -> str:
    return os.path.join(config.CACHE_DIR, LINKS_FILE)


def links() -> Dict[str, dict]:
    """``{source id: {"copy": id, "snapshot": str, "seen": [uris], "name": str}}``."""
    try:
        with open(_path(), encoding="utf-8") as fh:
            data = json.load(fh)
    except FileNotFoundError:
        return {}
    except ValueError:
        logger.warning("playlist copies: the links file is damaged; kept as .bad")
        os.replace(_path(), _path() + ".bad")
        return {}
    # Any other OSError goes up: an empty answer would be saved over the links.
    return {k: v for k, v in data.items() if isinstance(v, dict) and v.get("copy")} \
        if isinstance(data, dict) else {}


def _save(data: Dict[str, dict]) -> None:
    atomic_write_json(_path(), data)


def source_of(playlist_id: str) -> Optional[str]:
    """The source of the link ``playlist_id`` belongs to (as source or as copy)."""
    for src, link in links().items():
        if playlist_id in (src, link.get("copy")):
            return src
    return None


def is_own(provider, playlist_id: str) -> bool:
    owner = ((provider.playlist(playlist_id) or {}).get("owner") or {}).get("id")
    me = (provider.ensure().current_user() or {}).get("id")
    return bool(owner and me and owner == me)


def _uris(provider, playlist_id: str) -> List[str]:
    out, offset = [], 0
    while True:
        page = provider.playlist_items(playlist_id, limit=100, offset=offset, fields=FIELDS) or {}
        items = page.get("items") or []
        for it in items:
            t = (it or {}).get("item") or (it or {}).get("track") or {}
            uri = str(t.get("uri") or "")
            if uri.startswith(PLAYABLE):
                out.append(uri)
        offset += len(items)
        if not items or not page.get("next"):
            return out


def _jpeg_b64(data: bytes) -> str:
    from PIL import Image
    img = Image.open(io.BytesIO(data)).convert("RGB")
    img.thumbnail((640, 640))
    for quality in (90, 75, 60, 45):
        buf = io.BytesIO()
        img.save(buf, "JPEG", quality=quality)
        b64 = base64.b64encode(buf.getvalue()).decode("ascii")
        if len(b64) <= MAX_COVER:
            return b64
    return ""


def _copy_cover(provider, source: dict, copy_id: str, get=None) -> bool:
    """Best effort: a playlist without its picture is still the playlist."""
    url = next((i.get("url") for i in source.get("images") or [] if i and i.get("url")), "")
    if not url:
        return False
    try:
        if get is None:
            import requests
            get = requests.get
        r = get(url, timeout=15)
        r.raise_for_status()
        b64 = _jpeg_b64(r.content)
        if not b64:
            return False
        provider.ensure().playlist_upload_cover_image(copy_id, b64)
        return True
    except Exception:
        logger.warning("playlist copy: the cover could not be copied", exc_info=True)
        return False


def _copy(provider, source_id: str, *, get=None) -> dict:
    """Make the private copy. Returns ``{"id", "name", "count", "cover"}``; RuntimeError if it fails.
    A source already copied is synced instead (never a second copy)."""
    if source_id in links():
        raise RuntimeError("already copied")
    source = provider.playlist(source_id) or {}
    uris = _uris(provider, source_id)
    total = ((source.get("items") or source.get("tracks") or {}).get("total")) or 0
    if total and not uris:
        raise RuntimeError(_t("Spotify does not let apps read this playlist's songs."))
    name = source.get("name") or "Playlist"
    new = provider.create_playlist(name, public=False, collaborative=False)
    if not new or not new.get("id"):
        raise RuntimeError("Spotify did not create the playlist")
    data = links()
    # Linked before the songs: if adding stops halfway, the next sync finishes this copy.
    data[source_id] = {"copy": new["id"], "snapshot": "", "seen": [], "name": name}
    _save(data)
    if uris and not provider.add_items_to_playlist(new["id"], uris):
        raise RuntimeError("the copy was created, but not all its songs were added: sync it again")
    data[source_id].update(snapshot=source.get("snapshot_id") or "", seen=uris)
    _save(data)
    return {"id": new["id"], "name": name, "count": len(uris),
            "cover": _copy_cover(provider, source, new["id"], get=get)}


def _sync(provider, source_id: str, verify: bool) -> int:
    """Add to the copy what is new in the source since the last time. Returns how many."""
    data = links()
    link = data.get(source_id)
    if not link:
        return 0
    source = provider.playlist(source_id) or {}
    snapshot = source.get("snapshot_id") or ""
    unchanged = bool(snapshot) and snapshot == link.get("snapshot")
    if unchanged and not verify:
        return 0                            # at start: one request per unchanged copy
    if not _still_mine(provider, link["copy"]):
        del data[source_id]                 # deleted in Spotify: the next C makes a new one
        _save(data)
        raise RuntimeError(_t("That copy no longer exists; press the key again to make a new one."))
    if unchanged:
        return 0
    uris = _uris(provider, source_id)
    have = set(link.get("seen") or []) | set(_uris(provider, link["copy"]))
    new = [u for u in dict.fromkeys(uris) if u not in have]
    if new and not provider.add_items_to_playlist(link["copy"], new):
        raise RuntimeError("Spotify did not add all the new songs")
    link.update(snapshot=snapshot, seen=sorted(have | set(uris)))
    _save(data)
    return len(new)


def _still_mine(provider, copy_id: str) -> bool:
    """Deleting a playlist in Spotify only unfollows it, so look for it in the user's list."""
    offset = 0
    while True:
        page = provider.user_playlists(limit=50, offset=offset) or {}
        items = page.get("items") or []
        if any(p and p.get("id") == copy_id for p in items):
            return True
        offset += len(items)
        if not items or not page.get("next"):
            return False


# One at a time: the sync at start and the key C share the links file.
_LOCK = threading.RLock()


def copy(provider, source_id: str, *, get=None) -> dict:
    with _LOCK:
        return _copy(provider, source_id, get=get)


def sync(provider, source_id: str, *, verify: bool = True) -> int:
    with _LOCK:
        return _sync(provider, source_id, verify)


def sync_all(provider) -> int:
    """Every linked copy; one that fails (deleted, private now) does not stop the rest."""
    total = 0
    for source_id in list(links()):
        try:
            total += sync(provider, source_id, verify=False)
        except Exception:
            logger.warning("playlist copy: a sync failed", exc_info=True)
    return total
