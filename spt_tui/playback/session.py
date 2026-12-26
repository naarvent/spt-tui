"""Resume where you left off (providers that play through mpv).

On exit — and every few seconds while something plays, so a crash loses little —
the queue, the track and the position are written to
``<data>/session_<provider>.json``. On the next start the provider gets that
snapshot back as a *pending* session: the Now Playing bar shows the track,
paused at its position, and nothing is loaded (no mpv, no network) until Play.

Settings > Playback > "Resume on start" (``resume_session``, on by default).
"""

from __future__ import annotations

import json
import math
import os
from typing import Optional

from .. import config
from ..config import logger

VERSION = 1
MAX_TRACKS = 1000
# Not worth resuming a track that had barely started.
MIN_POSITION_MS = 5000
_TRACK_KEYS = ("id", "uri", "type", "name", "artists", "album", "duration_ms", "explicit")


def enabled(cfg: Optional[dict] = None) -> bool:
    if cfg is None:
        cfg = config.LOCAL_CFG if isinstance(config.LOCAL_CFG, dict) else {}
    return cfg.get("resume_session", True) is not False


def path_for(provider_name: str) -> str:
    safe = "".join(c for c in str(provider_name or "") if c.isalnum() or c in "-_") or "provider"
    return os.path.join(config.CACHE_DIR, f"session_{safe}.json")


def slim_track(track: dict) -> dict:
    """What is needed to list and play the track again, nothing else."""
    out = {k: track[k] for k in _TRACK_KEYS if k in track and track[k] is not None}
    alb = out.get("album")
    if isinstance(alb, dict):
        out["album"] = {k: alb[k] for k in ("id", "name", "uri", "images") if alb.get(k)}
    arts = out.get("artists")
    if isinstance(arts, list):
        out["artists"] = [{k: a[k] for k in ("id", "name", "uri") if a.get(k)}
                          for a in arts if isinstance(a, dict)]
    return out


def make_snapshot(tracks: list, index: int, position_ms: int, *, repeat: str = "off",
                  name: str = "") -> Optional[dict]:
    """A snapshot, cut to MAX_TRACKS around the current track. None if empty."""
    raw = list(tracks or [])
    ok = [isinstance(t, dict) and bool(t.get("uri")) for t in raw]
    tracks = [t for t, good in zip(raw, ok) if good]
    if not tracks:
        return None
    # The index is of the list given: tracks dropped before it move it (L2-2);
    # a current track without uri resumes the next one that has one.
    i = max(0, int(index or 0))
    index = sum(1 for good in ok[:i] if good)
    index = max(0, min(index, len(tracks) - 1))
    if len(tracks) > MAX_TRACKS:
        lo = max(0, min(index - MAX_TRACKS // 10, len(tracks) - MAX_TRACKS))
        tracks, index = tracks[lo:lo + MAX_TRACKS], index - lo
    return {"version": VERSION, "tracks": [slim_track(t) for t in tracks], "index": index,
            "position_ms": max(0, int(position_ms or 0)),
            "repeat": repeat if repeat in ("off", "context", "track") else "off",
            "name": str(name or "")}


def valid(snap) -> bool:
    try:
        return (isinstance(snap, dict) and snap.get("version") == VERSION
                and isinstance(snap.get("tracks"), list) and snap["tracks"]
                and all(isinstance(t, dict) and t.get("uri") for t in snap["tracks"])
                and isinstance(snap.get("index"), int) and not isinstance(snap.get("index"), bool)
                and 0 <= snap["index"] < len(snap["tracks"])
                # A hand-edited text position broke the resume with ValueError.
                and (snap.get("position_ms") is None
                     or (isinstance(snap.get("position_ms"), (int, float))
                         and not isinstance(snap.get("position_ms"), bool)
                         and math.isfinite(snap["position_ms"]))))
    except (TypeError, ValueError):
        return False


def save(provider_name: str, snap: Optional[dict]) -> None:
    """Write the snapshot; ``None`` removes the file (nothing to resume)."""
    path = path_for(provider_name)
    try:
        if snap is None:
            if os.path.exists(path):
                os.remove(path)
            return
        from ..library.local_library import atomic_write_json
        atomic_write_json(path, snap)
    except OSError:
        logger.exception("could not save the session for %s", provider_name)


def load(provider_name: str) -> Optional[dict]:
    path = path_for(provider_name)
    try:
        with open(path, "r", encoding="utf-8") as f:
            snap = json.load(f)
    except FileNotFoundError:
        return None
    except (OSError, ValueError):
        logger.warning("session file %s unreadable; ignored", path)
        return None
    return snap if valid(snap) else None
