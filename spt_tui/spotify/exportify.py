"""Import from Spotify in a minute with Exportify: open its page, wait for its file in Downloads.

Exportify (https://exportify.app, MIT, by watsonbox) is a web page, not part of spt-tui: the user signs
in to Spotify there and it saves their playlists as CSV files (one, or all in a ZIP). This module only
opens the page (the app does it, after the notice in ``spt_tui/privacy/consent.py``) and reads the file
the browser saved. Nothing is asked of Spotify from here, so it needs no developer app nor Premium.

:class:`DownloadWatcher` looks at one folder and only at files that appear after it started. Spotify's own
«Download your data» ZIP is taken too, if that is what arrives.
"""
from __future__ import annotations

import os
import re
import sys
import time
import zipfile
from typing import Callable, Dict, List, Optional, Tuple

URL = "https://exportify.app/"
WAIT_S = 15 * 60.0          # how long to wait for the file
POLL_S = 1.0
QUIET_ZIP, QUIET_CSV = 2, 10
_PARTIAL = (".crdownload", ".part", ".partial", ".download", ".opdownload", ".tmp")


def downloads_dir() -> Optional[str]:
    """The browser's usual download folder: the system's setting, else ~/Downloads."""
    home = os.path.expanduser("~")
    if sys.platform == "win32":
        try:
            import winreg
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER,     # type: ignore[attr-defined,unused-ignore]
                                r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders") as k:
                raw = winreg.QueryValueEx(k, "{374DE290-123F-4565-9164-39C4925E467B}")[0]  # type: ignore[attr-defined,unused-ignore]
            d = os.path.expandvars(str(raw))
            if os.path.isdir(d):
                return d
        except OSError:
            pass
    elif sys.platform != "darwin":
        d = os.environ.get("XDG_DOWNLOAD_DIR") or ""
        if not d:
            conf = os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.join(home, ".config"), "user-dirs.dirs")
            try:
                with open(conf, encoding="utf-8") as fh:
                    m = re.search(r'^\s*XDG_DOWNLOAD_DIR="([^"]*)"', fh.read(), re.M)
                d = m.group(1) if m else ""
            except (OSError, UnicodeDecodeError):
                d = ""
        d = re.sub(r"^\$HOME(?=/|$)", lambda _m: home, d)
        # "$HOME" itself means "no such folder" to xdg-user-dirs.
        if d and os.path.isdir(d) and os.path.realpath(d) != os.path.realpath(home):
            return d
    for name in ("Downloads", "Descargas"):
        d = os.path.join(home, name)
        if os.path.isdir(d):
            return d
    return None


def usable(path: str) -> bool:
    """A finished file with playlists of Spotify: Exportify's CSV / ZIP or Spotify's own export."""
    from .spotify_export import is_exportify_csv, looks_like_export
    if path.lower().endswith(".zip"):
        return zipfile.is_zipfile(path) and looks_like_export(path)
    try:
        with open(path, "rb") as fh:
            return is_exportify_csv(fh.read(64 * 1024))
    except OSError:
        return False


class DownloadWatcher:
    """Finished exports that appear in ``folder`` from now on. ``poll()`` every second or so."""

    def __init__(self, folder: str, *, check: Callable[[str], bool] = usable):
        self.folder = folder
        self._check = check
        self._before = self._list()
        self._last: Dict[str, Tuple[int, int]] = {}
        self._bad: Dict[str, Tuple[int, int]] = {}

    def _list(self) -> Dict[str, Tuple[int, int]]:
        out = {}
        try:
            with os.scandir(self.folder) as it:
                for e in it:
                    if e.name.lower().endswith((".csv", ".zip")) and not e.name.startswith("."):
                        try:
                            st = e.stat()
                        except OSError:
                            continue
                        out[e.path] = (st.st_size, st.st_mtime_ns)
        except OSError:
            pass
        return out

    def _downloading(self, path: str) -> bool:
        return any(os.path.exists(path + ext) for ext in _PARTIAL)

    def poll(self) -> List[str]:
        """The new files that are complete (same size as the last time, no partial twin) and usable."""
        now = self._list()
        ready = []
        for path, stamp in now.items():
            if self._before.get(path) == stamp or self._bad.get(path) == stamp:
                continue
            if stamp[0] == 0 or self._last.get(path) != stamp or self._downloading(path):
                continue
            if self._check(path):
                ready.append(path)
            else:
                self._bad[path] = stamp         # some other CSV / ZIP: not looked at again
        self._last = now
        return sorted(ready, key=lambda p: now[p][1])

    def wait(self, stop: Callable[[], bool], *, timeout: float = WAIT_S,
             sleep: Callable[[float], None] = time.sleep, now: Callable[[], float] = time.monotonic) -> List[str]:
        """Block until something arrives (or ``stop()`` / the time is up: an empty list). Playlists saved
        one by one land together: it waits until no new one came for ``QUIET_CSV`` polls (a ZIP has them all)."""
        end = now() + timeout
        got: List[str] = []
        quiet = 0
        while not stop() and now() < end:
            files = self.poll()
            quiet = quiet + 1 if files == got else 0
            got = files
            if got and quiet >= (QUIET_ZIP if any(f.lower().endswith(".zip") for f in got) else QUIET_CSV):
                return got
            sleep(POLL_S)
        return []
