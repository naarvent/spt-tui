"""What the app keeps on this computer, and deleting it (Settings > Privacy).

Everything lives in the data folder (``config.CACHE_DIR``) and the log folder
(``config.LOG_DIR``). Groups the user can delete:

* ``caches``  — covers, the Spicy Lyrics cache (never the .lrc / .ttml saved in
  ``lyrics/``: those are the user's), playlist caches, radio / import match caches,
  the local-files index and the version checks. Rebuilt on demand.
* ``history`` — the listening history (Listening Stats), the saved sessions
  (resume queue/position) and the scrobbles not sent yet.
* ``logs``    — the log file and its rotated copies.
* ``signin``  — the Spotify token, librespot's cached login and the private
  secrets file (``secrets.json``, only used without a keyring, with its
  ``.bad`` copy and leftover temporaries). Passwords and
  keys stored in the system keyring stay there: remove them from each account's
  Settings page or with the keyring tool (``secret-tool clear service spt-tui``).

Never touched here: ``spt_config.json`` (settings), ``keybindings.json``, your
local library (``local_library_*.json``), offline downloads (``offline/``),
exported playlists (``exports/``) and downloaded tools (``tools/``).

What leaves the computer (only when the feature is on):
Spotify / YouTube Music / Subsonic receive what any client of theirs sends;
ListenBrainz and Last.fm receive each scrobbled song (title, artist(s), album,
duration, time; ListenBrainz also the service and the song's link); Discord
(local IPC to the Discord app, which shows it to others) gets title, artist,
album and cover URL; lyrics are asked to LRCLIB (and Spicy Lyrics, if set) with
title, artist and album; the update check asks GitHub for the newest release
(no data of yours).
"""

from __future__ import annotations

import glob
import os
import shutil
from typing import Dict, Iterable, List, Tuple

from .. import config
from ..config import logger

GROUPS = ("caches", "history", "logs", "signin")

_PATTERNS: Dict[str, Tuple[str, ...]] = {
    # Only the Spicy Lyrics cache of <data>/lyrics: the .lrc / .ttml next to it are the
    # user's own synced lyrics (L, or files put there by hand), not a cache.
    "caches": ("covers", os.path.join("lyrics", "spicy_cache"), "lyrics_cache.json", "playlists_cache.json", "playlists_cache_*.json",
               "radio_match_cache.json", "import_match_cache.json", "import_match_cache_*.json", "import_report.json", "navidrome_unfinished.json",
               "local_index.json", "ytdlp_check.json", "update_check.json"),
    "history": ("history.jsonl", "history.jsonl.*", "session_*.json", "scrobble_queue*.json",
                # Recently Played, and the migration's copy of the old library (it holds it too).
                "recent_played_*.json*", "playlist_links.json", "local_library_*.json.pre-recent.bak"),
    "signin": (".cache_spotify_token", "librespot", "secrets.json",
               # The unreadable copy SecretStore set aside and an interrupted write: passwords too.
               "secrets.json.bad", ".secrets.*.tmp",
               os.path.join("soloist", "data")),
}


# What «Disconnect Spotify» deletes besides caches and history: never other services' secrets.
_PATTERNS["spotify"] = (".cache_spotify_token", "librespot", os.path.join("soloist", "data"), "playlist_links.json")


def _log_paths() -> List[str]:
    base = getattr(config, "LOG_PATH", "")
    return sorted(glob.glob(glob.escape(base) + "*")) if base else []


def paths(group: str, root: str = "") -> List[str]:
    """Existing files / folders of ``group`` (absolute paths)."""
    if group == "logs":
        return _log_paths()
    root = root or config.CACHE_DIR
    out: List[str] = []
    for pat in _PATTERNS.get(group, ()):
        out += glob.glob(os.path.join(glob.escape(root), pat))
    real_root = os.path.realpath(root)
    # Only inside the data folder, never through a link pointing elsewhere.
    return sorted(p for p in set(out)
                  if os.path.realpath(p).startswith(real_root + os.sep) and not os.path.islink(p))


def _size(p: str) -> int:
    try:
        if os.path.isdir(p):
            return sum(os.path.getsize(os.path.join(d, f)) for d, _s, fs in os.walk(p) for f in fs)
        return os.path.getsize(p)
    except OSError:
        return 0


def inventory(root: str = "") -> Dict[str, Tuple[int, int]]:
    """``{group: (number of entries, bytes)}``."""
    out = {}
    for g in GROUPS:
        ps = paths(g, root)
        out[g] = (len(ps), sum(_size(p) for p in ps))
    return out


def clear(groups: Iterable[str], root: str = "") -> Tuple[int, List[str]]:
    """Delete the groups; ``(entries removed, errors)``. The current log file is
    emptied rather than removed (the app keeps writing to it)."""
    removed, errors = 0, []
    groups = list(groups)
    for g in groups:
        if g not in GROUPS and g != "spotify":
            continue
        for p in paths(g, root):
            try:
                if g == "logs" and os.path.abspath(p) == os.path.abspath(config.LOG_PATH):
                    with open(p, "w", encoding="utf-8"):
                        pass
                elif os.path.isdir(p):
                    shutil.rmtree(p)
                else:
                    os.remove(p)
                removed += 1
            except OSError as exc:
                errors.append(f"{os.path.basename(p)}: {exc.strerror or exc}")
                logger.warning("privacy: could not delete %s (%s)", os.path.basename(p), exc)
    if "history" in groups:
        from ..library.local_library import forget_recent
        errors += forget_recent(root or config.CACHE_DIR)
    if removed:
        logger.info("privacy: deleted %d entries of %s", removed, ",".join(groups))
    return removed, errors
