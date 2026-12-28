"""Spotify Soloist, Spotify's own headless Connect player, as the local device.

spt-tui does not ship or redistribute it: the user gets it from Spotify (by hand, from the download
page, or letting the app fetch it from Spotify's own address) and uses their own Soloist API key.
Once running it is a normal Connect device, driven by the Web API like librespot. Its WebSocket API
is never turned on (it has no authentication).

First sign-in: the user picks the device once in a Spotify app on the same network. A build stops
working 90 days after its date (exit code 10).
"""
from __future__ import annotations

import datetime
import os
import platform
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import threading
import zipfile
import zlib
from typing import Optional

from ..config import logger
from ..i18n import t as _t
from .local_player import LocalPlayer, _cfg_str

DOWNLOAD_PAGE = "https://developer.spotify.com/documentation/soloist/reference/downloads-and-updates"
KEY_PAGE = "https://developer.spotify.com/dashboard"
_BUILDS = "https://soloist-builds.spotifycdn.com/soloist_release_"
LIFETIME_DAYS = 90
WARN_DAYS = 7
EXIT_EXPIRED = 10
MAX_ARCHIVE = 200 * 1024 * 1024


def exe_name() -> str:
    return "soloist.exe" if os.name == "nt" else "soloist"


def build_name(system: str = "", machine: str = "") -> str:
    """The archive's name for this computer, "" when Spotify has no build for it (Intel Macs...)."""
    system = system or sys.platform
    m = (machine or platform.machine()).lower()
    arm64, x86 = m in ("aarch64", "arm64"), m in ("x86_64", "amd64")
    if system.startswith("linux"):
        arch = "x86_64" if x86 else "arm64" if arm64 else "arm32" if m.startswith("armv7") else ""
        return f"{arch}.tar.gz" if arch else ""
    if system == "darwin":
        return "osx_arm64.tar.gz" if arm64 else ""
    if system.startswith("win"):
        return "windows_x86_64.zip" if x86 else ""
    return ""


def supported() -> bool:
    return bool(build_name())


def install_dir(cache_dir: str) -> str:
    return os.path.join(cache_dir, "soloist", "bin")


def install_archive(archive: str, cache_dir: str) -> str:
    """Take the ``soloist`` program out of a downloaded archive (only that file, so nothing in the
    archive can write anywhere else). Returns its path; ValueError if it is not a Soloist archive."""
    name, dest = exe_name(), install_dir(cache_dir)
    os.makedirs(dest, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=dest, prefix=".soloist-")
    try:
        with os.fdopen(fd, "wb") as out:
            if archive.lower().endswith(".zip"):
                with zipfile.ZipFile(archive) as z:
                    member = next((n for n in z.namelist() if os.path.basename(n) == name), None)
                    if member is None:
                        raise ValueError(_t("no soloist program in the archive"))
                    with z.open(member) as src:
                        shutil.copyfileobj(src, out)
            else:
                with tarfile.open(archive, "r:gz") as t:
                    member = next((m for m in t.getmembers()
                                   if m.isfile() and os.path.basename(m.name) == name), None)
                    if member is None:
                        raise ValueError(_t("no soloist program in the archive"))
                    shutil.copyfileobj(t.extractfile(member), out)
        os.chmod(tmp, 0o755)
        path = os.path.join(dest, name)
        try:
            os.replace(tmp, path)
        except PermissionError as exc:      # Windows: the program is running
            raise ValueError(_t("Soloist is running: stop the playback or close spt, then try again")) from exc
        return path
    except (tarfile.TarError, zipfile.BadZipFile, EOFError, zlib.error) as exc:
        raise ValueError(_t("the archive is damaged or unfinished")) from exc
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)


class Cancelled(Exception):
    """The card was closed while downloading: nothing is installed."""


def download(cache_dir: str, *, get=None, cancelled=None) -> str:
    """Fetch this computer's build from Spotify's own address and install it."""
    build = build_name()
    if not build:
        raise ValueError(_t("Spotify has no Soloist build for this computer"))
    if get is None:
        import requests
        get = requests.get
    suffix = ".zip" if build.endswith(".zip") else ".tar.gz"
    with tempfile.TemporaryDirectory() as d:
        path, size = os.path.join(d, "soloist" + suffix), 0
        with get(_BUILDS + build, stream=True, timeout=30) as r:
            r.raise_for_status()
            with open(path, "wb") as fh:
                for chunk in r.iter_content(1 << 16):
                    if cancelled is not None and cancelled():
                        raise Cancelled()
                    size += len(chunk)
                    if size > MAX_ARCHIVE:
                        raise ValueError(_t("the download is far bigger than Soloist"))
                    fh.write(chunk)
        if cancelled is not None and cancelled():
            raise Cancelled()
        return install_archive(path, cache_dir)


def find_archive(folder: str, since: float = 0.0) -> Optional[str]:
    """The newest Soloist archive for this computer in ``folder`` (the browser's Downloads),
    changed after ``since``."""
    build = build_name()
    if not build:
        return None
    stem, _, ext = ("soloist_release_" + build).partition(".")
    rx = re.compile(re.escape(stem) + r"( ?\(\d+\))?\." + re.escape(ext) + r"$")
    try:
        found = [os.path.join(folder, n) for n in os.listdir(folder) if rx.match(n)]
        found = [(os.path.getmtime(p), p) for p in found if os.path.getmtime(p) >= since]
    except OSError:
        return None
    return max(found)[1] if found else None


def build_date(version_text: str) -> Optional[datetime.date]:
    m = re.search(r"\((\d{8})\)", version_text or "")
    try:
        return datetime.datetime.strptime(m.group(1), "%Y%m%d").date() if m else None
    except ValueError:
        return None


def days_left(version_text: str, today: Optional[datetime.date] = None) -> Optional[int]:
    built = build_date(version_text)
    if built is None:
        return None
    return (built + datetime.timedelta(days=LIFETIME_DAYS) - (today or datetime.date.today())).days


class SoloistPlayer(LocalPlayer):
    kind = "soloist"

    def __init__(self, spotify, **kw):
        super().__init__(spotify, **kw)
        self._path_override = _cfg_str("soloist_path", "SPT_SOLOIST_PATH", None)
        self.data_dir = os.path.join(self._cache_dir, "soloist", "data")

    def binary_path(self) -> Optional[str]:
        for cand in (self._path_override, os.path.join(install_dir(self._cache_dir), exe_name())):
            if cand and os.path.isfile(cand):
                return cand
        return shutil.which("soloist")

    def version_text(self) -> str:
        binary = self.binary_path()
        if not binary:
            return ""
        try:
            return subprocess.run([binary, "--version"], capture_output=True, text=True, timeout=10).stdout.strip()
        except (OSError, subprocess.SubprocessError):
            logger.debug("soloist --version failed", exc_info=True)
            return ""

    def days_left(self) -> Optional[int]:
        return days_left(self.version_text())

    def has_key(self) -> bool:
        return os.path.isfile(self._key_mark())

    def _key_mark(self) -> str:
        return os.path.join(self.data_dir, ".spt-key-saved")

    def save_key(self, key: str) -> bool:
        """Hand the key to ``soloist setup-api-key`` through stdin (never on a command line, where
        any process could read it). spt-tui does not keep it: Soloist does, in its data folder."""
        binary, key = self.binary_path(), (key or "").strip()
        if not binary or not re.fullmatch(r"[!-~]{1,4096}", key):
            return False
        try:
            os.makedirs(self.data_dir, mode=0o700, exist_ok=True)
            done = subprocess.run([binary, "setup-api-key", "-D", self.data_dir], input=key + "\n",
                                  capture_output=True, text=True, timeout=30)
            if done.returncode != 0:
                logger.warning("soloist setup-api-key failed (%s)", done.returncode)
                return False
            open(self._key_mark(), "w").close()
            return True
        except (OSError, subprocess.SubprocessError):
            logger.exception("soloist: could not save the API key")
            return False

    def credentials_path(self) -> str:
        return os.path.join(self.data_dir, "credentials")

    def is_authenticated(self) -> bool:
        """Paired: a Spotify app picked the device once and Soloist stored the session."""
        try:
            return bool(os.listdir(self.credentials_path()))
        except OSError:
            return False

    def is_available(self) -> bool:
        from ..privacy import consent
        return self.is_installed() and consent.accepted(consent.SOLOIST)

    def _consented(self) -> bool:
        from ..privacy import consent
        if consent.accepted(consent.SOLOIST):
            return True
        self.last_error = str(consent.ConsentRequired(consent.SOLOIST))
        return False

    def _build_argv(self, binary: str, *, login: bool):
        return [binary, "--device-name", self._name, "--data-dir", self.data_dir,
                "--cache-dir", os.path.join(self._cache_dir, "soloist", "cache"), "--cache-size", "1024"]

    def authenticate(self) -> bool:
        """No browser: start it and wait for the user to pick the device in a Spotify app."""
        if not self.is_running():
            self.last_error = None              # not an error of an earlier run
            if not self._spawn(login=True):
                return False
            threading.Thread(target=self._drain, args=(self._proc,), daemon=True, name="spt-soloist-log").start()
        proc = self._proc
        if proc is None:
            return False                        # stopped meanwhile
        self._emit("pair", {"name": self._name})
        deadline = self._now() + self.OAUTH_WAIT_SECONDS
        while self._now() < deadline:
            if self.is_authenticated():
                self._emit("auth_ok", {})
                return True
            if self._proc is not proc:
                return False            # stopped on purpose (turned off, another player)
            if proc.poll() is not None:
                self._report_exit(proc.poll())
                return False
            self._sleep(0.5)
        self._emit("auth_timeout", {"url": ""})
        return True                     # still running and discoverable

    def start_and_activate(self):
        if self.is_available() and self.is_running() and not self.is_authenticated():
            if not self.authenticate():         # still waiting to be picked: say how again
                return None
        return super().start_and_activate()

    def _report_exit(self, code) -> None:
        if code == EXIT_EXPIRED:
            self.last_error = _t("This Soloist build has expired: install the new one (Devices › Soloist).")
        else:
            self.last_error = self.last_error or _t("Soloist stopped (code {}).", code)
        self._emit("auth_failed", {"reason": self.last_error})

    def _watch_cached_login(self, proc) -> None:
        def watch():
            for _ in range(int(self.CRED_WATCH_S / 0.2)):
                if proc is None or proc.poll() is not None:
                    break
                self._sleep(0.2)
            else:
                return
            if proc is not None and self._proc is proc:
                self._report_exit(proc.poll())
        threading.Thread(target=watch, name="spt-soloist-watch", daemon=True).start()


def chosen(cache_dir: str) -> str:
    """"soloist" or "librespot": what the user picked; else Soloist (the official one), except where
    there is no build or librespot was already signed in."""
    value = _cfg_str("local_player", "SPT_LOCAL_PLAYER_KIND", None)
    if value in ("soloist", "librespot"):
        return value
    if not supported() or os.path.isfile(os.path.join(cache_dir, "librespot", LocalPlayer.CREDENTIALS_FILE)):
        return "librespot"
    return "soloist"


def make_local_player(spotify, **kw) -> LocalPlayer:
    from .. import config
    cls = SoloistPlayer if chosen(kw.get("cache_dir") or config.CACHE_DIR) == "soloist" else LocalPlayer
    return cls(spotify, **kw)
