"""Delete from the Navidrome server the old copy of a song replaced in the
review card (2026-11-26).

When a doubtful song is answered with another candidate (or «None») in the
review card, the copy an earlier Send to Navidrome / Import put on the server
stays there. This offers to delete it, with these guarantees:

* **off by default**: ``spt_config.json`` → ``"navidrome_offer_delete": true``
  turns the offer on (``offer_enabled``); without it nothing is ever asked;
* **only what this app uploaded**: the song's own record in
  ``navidrome_uploads.json`` (``ytmusic:<video id>`` → ``path``) for the
  configured WebDAV server; never found by name, never a file that was
  already there before the upload (``found_there``), never a path another
  record uses, never a video another Spotify song still uses;
* **one audio file**: ``WebDAVClient.safe_file_rel`` (relative, no "..", an
  audio extension, never a folder) checked here and again in ``delete``;
* **never automatic**: the card lists the files and «No, keep them» has the
  focus; only «Yes, delete» (or y/s) deletes;
* **logged**: every attempt goes to ``CACHE_DIR/navidrome_deleted.json``
  (when, server, key, path, size, the song, result). There is no undo on the
  server (Navidrome has no bin): the log says what to send again.

Navidrome itself drops the song at its next scan (and from its playlists);
the next Send to Navidrome / Import uploads the song chosen in the card.

The network part is ``WebDAVClient.delete`` only; tests use a fake client.
"""
from __future__ import annotations

import json
import os
import time
from typing import Callable, Dict, Iterable, List, Optional, Tuple

from . import uploader
from ..config import logger
from ..i18n import t as _t

OFFER_KEY = "navidrome_offer_delete"        # spt_config.json; default False (safe)
LOG_FILE = "navidrome_deleted.json"
# Records without the "sent" mark (uploads made before 2026-11-27, when it was
# added) still count as the app's own: the import wrote them at a path it chose
# (or checked them there). False = only records marked "sent".
ALLOW_UNMARKED = True


def offer_enabled(cfg) -> bool:
    return bool(isinstance(cfg, dict) and cfg.get(OFFER_KEY) is True)


def log_path() -> str:
    from .. import config
    return os.path.join(config.CACHE_DIR, LOG_FILE)


def deletable(registry, key: str) -> Optional[str]:
    """The remote path of ``key`` if this app uploaded it, else None."""
    e = registry.get(key)
    if not e:
        return None
    path = str(e.get("path") or "")
    if not path or e.get("found_there"):
        return None
    if not e.get("sent") and not ALLOW_UNMARKED:
        return None
    if not uploader.WebDAVClient.safe_file_rel(path):
        return None
    # B04 (2026-11-27): another record claims that file. Every record is
    # checked (paths() keeps only the last key of a shared path), ignoring
    # case (one file on a case-insensitive server).
    if registry.paths().get(path) != key or key_sharing_path(registry, key, path):
        return None
    return path


def key_sharing_path(registry, key: str, path: str) -> Optional[str]:
    """Another registry key whose path is ``path`` (case-insensitive), or None."""
    want = path.casefold()
    for k, p in registry.path_owners():
        if k != key and p.casefold() == want:
            return k
    return None


def candidates(registry, old_ids: Iterable[str],
               in_use: Optional[Callable[[str], bool]] = None) -> List[Tuple[str, str]]:
    """``[(registry key, remote path)]`` that may be offered for deletion."""
    out: List[Tuple[str, str]] = []
    seen = set()
    for vid in old_ids or []:
        vid = str(vid or "")
        if not vid or vid in seen:
            continue
        seen.add(vid)
        if in_use is not None:
            try:
                if in_use(vid):
                    continue
            except Exception:
                continue
        key = "ytmusic:" + vid
        path = deletable(registry, key)
        if path:
            out.append((key, path))
    return out


def read_log(path: Optional[str] = None) -> List[dict]:
    try:
        with open(path or log_path(), "r", encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, list) else []
    except FileNotFoundError:
        return []
    except Exception:
        logger.exception("navidrome delete log unreadable")
        return []


def _append_log(records: List[dict], path: Optional[str] = None) -> None:
    from ..library.local_library import atomic_write_json
    if not records:
        return
    p = path or log_path()
    try:
        atomic_write_json(p, read_log(p) + records, indent=1)
    except Exception:
        logger.exception("could not write the navidrome delete log")


def delete_copies(client, registry, keys: Iterable[str], *, log: Optional[str] = None,
                  now: Callable[[], float] = time.time) -> Dict[str, int]:
    """Delete each key's file (checked again with ``deletable``), forget its
    record, log every attempt. Stops at a fatal error (credentials,
    unreachable). Returns ``{"deleted", "absent", "failed", "skipped"}``."""
    out = {"deleted": 0, "absent": 0, "failed": 0, "skipped": 0}
    records: List[dict] = []
    fatal = False
    for key in keys or []:
        path = None if fatal else deletable(registry, key)
        if not path:
            out["skipped"] += 1
            continue
        e = registry.get(key) or {}
        rec = {"at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now())), "server": registry.server,
               "key": key, "path": path, "size": e.get("size"), "src": e.get("src"), "server_id": e.get("server_id")}
        try:
            res = client.delete(path)
            registry.forget(key)
            out["deleted" if res == "deleted" else "absent"] += 1
            rec["result"] = res
        except uploader.UploadError as exc:
            out["failed"] += 1
            rec["result"] = "failed: " + str(exc)
            fatal = bool(getattr(exc, "fatal", False))
        except Exception as exc:          # a bug must not lose the log of what was done
            out["failed"] += 1
            rec["result"] = "failed: " + type(exc).__name__
            logger.exception("navidrome delete failed")
        records.append(rec)
    registry.save()
    _append_log(records, log)
    return out


def summary_text(res: Dict[str, int]) -> str:
    return _t("{} deleted from the server, {} were already gone, {} failed. Log: {}",
              res.get("deleted", 0), res.get("absent", 0), res.get("failed", 0), log_path())
