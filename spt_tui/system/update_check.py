"""New spt-tui versions: ask GitHub at startup, at most once a day.

* Source: the GitHub releases of naarvent/spt-tui (the app is not on PyPI).
  Channel ``stable`` = ``releases/latest`` (never a pre-release); ``pre`` = the
  newest of the last releases, pre-releases included.
* The answer is cached for 24 h in ``update_check.json`` (data folder), so a
  day of restarts asks once; offline, the last answer is used and, without
  one, nothing is said (silence: no error, no notice).
* Short timeout (4 s) on a worker thread: startup never waits for it.
* Settings: ``update_check`` (bool, default on), ``update_channel``
  (``stable`` / ``pre``) and ``update_ignored`` (the version the user said
  "don't ask again" for; a newer one asks again). ``SPT_UPDATE_CHECK=off``
  turns it off for a session (the test runner sets it).
* How to update depends on how it was installed (``detect_install``): pipx,
  pip in a virtual environment / user site, a git checkout (``pip -e``), or the
  Windows installer (PyInstaller build). Only pipx and pip are run by the app;
  a git checkout may hold local work, so it only gets the command, and the
  installer gets the release page.

No secrets are involved; the request carries only a generic User-Agent.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.request
from dataclasses import dataclass
from typing import Callable, Optional

from .. import config
from ..config import logger
from ..i18n import t as _t

REPO = "naarvent/spt-tui"
API_BASE = f"https://api.github.com/repos/{REPO}"
API_LATEST = f"{API_BASE}/releases/latest"
API_RELEASES = f"{API_BASE}/releases?per_page=10"
# Tests / manual simulations only: SPT_UPDATE_API=http://127.0.0.1:8765/repos/x/y
# points the check at a local server that imitates the GitHub releases API.
# Plain http is accepted only for loopback hosts; anything else must be https.
API_ENV = "SPT_UPDATE_API"
RELEASES_PAGE = f"https://github.com/{REPO}/releases"
GIT_URL = f"https://github.com/{REPO}.git"
PIPX_NAME = "spt-tui"
CHECK_TTL = 24 * 3600
TIMEOUT = 4.0
CHANNELS = ("stable", "pre")
_UA = {"User-Agent": "spt-tui-update-check", "Accept": "application/vnd.github+json"}


# ---------------------------------------------------------------- versions
_PRE_RANK = {"dev": -1, "a": 0, "alpha": 0, "b": 1, "beta": 1, "pre": 1, "rc": 2, "c": 2}
_VER_RE = re.compile(r"^\s*v?(\d+(?:\.\d+)*)(?:[-._]?([a-zA-Z]+)[-._]?(\d*))?")


def parse_version(v: str) -> tuple:
    """'v1.2.3' / '1.2' / '1.3.0rc1' / '1.3.0-beta.2' -> comparable tuple;
    a release sorts after its own pre-releases. Junk -> ()."""
    m = _VER_RE.match(str(v or ""))
    if not m:
        return ()
    nums = [int(p) for p in m.group(1).split(".")][:4]
    nums += [0] * (3 - len(nums))
    tag = (m.group(2) or "").lower()
    if not tag:
        return (*nums, 3, 0)
    rank = _PRE_RANK.get(tag)
    if rank is None:                       # "1.2.3+local", "1.2.3post1": the release itself
        return (*nums, 3, 0)
    return (*nums, rank, int(m.group(3) or 0))


def is_newer(latest: str, current: str) -> bool:
    a, b = parse_version(latest), parse_version(current)
    return bool(a) and bool(b) and a > b


def current_version() -> str:
    from .. import __version__
    return __version__


# ---------------------------------------------------------------- settings
def _cfg() -> dict:
    return config.LOCAL_CFG if isinstance(config.LOCAL_CFG, dict) else {}


def enabled(cfg: Optional[dict] = None, env: Optional[dict] = None) -> bool:
    env = os.environ if env is None else env
    if (env.get("SPT_UPDATE_CHECK") or "").strip().lower() in ("0", "off", "false", "no"):
        return False
    return (_cfg() if cfg is None else cfg).get("update_check", True) is not False


def channel(cfg: Optional[dict] = None) -> str:
    c = str((_cfg() if cfg is None else cfg).get("update_channel") or "stable").lower()
    return c if c in CHANNELS else "stable"


def ignored(cfg: Optional[dict] = None) -> str:
    return str((_cfg() if cfg is None else cfg).get("update_ignored") or "")


def _save(**values) -> bool:
    cfg = config.LOCAL_CFG if isinstance(config.LOCAL_CFG, dict) else {}
    config.LOCAL_CFG = cfg
    cfg.update(values)
    return bool(config.save_local_config(cfg))


def ignore_version(version: str) -> bool:
    """"Don't ask again for this version": persisted in spt_config.json."""
    return _save(update_ignored=str(version or ""))


# ---------------------------------------------------------------- network
@dataclass
class Release:
    version: str          # without the leading "v"
    url: str              # the release page
    prerelease: bool = False


def api_base(env: Optional[dict] = None) -> str:
    """The releases API root: GitHub, or ``SPT_UPDATE_API`` when it is a valid
    https URL (or http on 127.0.0.1 / localhost / ::1)."""
    raw = ((os.environ if env is None else env).get(API_ENV) or "").strip().rstrip("/")
    if raw:
        from urllib.parse import urlparse
        u = urlparse(raw)
        host = (u.hostname or "").lower()
        if (u.scheme == "https" and host) or (u.scheme == "http" and host in ("127.0.0.1", "localhost", "::1")):
            return raw
        logger.warning("update check: %s ignored (needs https, or http on localhost)", API_ENV)
    return API_BASE


def api_urls(env: Optional[dict] = None) -> tuple:
    """(latest, releases list) URLs for the current API root."""
    base = api_base(env)
    return f"{base}/releases/latest", f"{base}/releases?per_page=10"


def _http_get(url: str, timeout: float = TIMEOUT) -> bytes:
    req = urllib.request.Request(url, headers=_UA)
    with urllib.request.urlopen(req, timeout=timeout) as r:      # nosec - fixed https URL
        return r.read(512 * 1024)


def _release(obj) -> Optional[Release]:
    if not isinstance(obj, dict) or obj.get("draft"):
        return None
    tag = str(obj.get("tag_name") or "").strip()
    if not parse_version(tag):
        return None
    url = str(obj.get("html_url") or "")
    if not url.startswith("https://github.com/"):
        url = RELEASES_PAGE
    return Release(tag.lstrip("vV"), url, bool(obj.get("prerelease")))


def fetch_latest(chan: str = "stable", fetch: Callable[[str], bytes] = _http_get) -> Optional[Release]:
    """The newest release of ``chan``; None on any problem (offline, rate
    limit, odd answer): the caller stays silent."""
    latest_url, list_url = api_urls()
    try:
        if chan == "pre":
            data = json.loads(fetch(list_url))
            rels = [r for r in (_release(o) for o in (data if isinstance(data, list) else [])) if r]
            return max(rels, key=lambda r: parse_version(r.version)) if rels else None
        return _release(json.loads(fetch(latest_url)))
    except Exception as exc:          # noqa: BLE001 - silence is the contract
        logger.info("update check: no answer (%s)", type(exc).__name__)
        return None


def _cache_file() -> str:
    return os.path.join(config.CACHE_DIR, "update_check.json")


def cached_latest(chan: str = "stable", *, force: bool = False,
                  fetch: Callable[[str], bytes] = _http_get,
                  now: Callable[[], float] = time.time) -> Optional[Release]:
    """Latest release, asked at most once per CHECK_TTL per channel."""
    path = _cache_file()
    data: dict = {}
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except Exception:
        data = {}
    if not isinstance(data, dict):
        data = {}
    entry = data.get(chan) if isinstance(data.get(chan), dict) else {}
    base = api_base()
    if entry and str(entry.get("api") or API_BASE) != base:
        entry = {}                      # an answer from another API root (a simulation) does not count
    try:
        at = float(entry.get("at") or 0)
    except (TypeError, ValueError):
        at = 0.0
    if not force and entry.get("version") and 0 <= now() - at < CHECK_TTL:
        return Release(str(entry["version"]), str(entry.get("url") or RELEASES_PAGE),
                       bool(entry.get("prerelease")))
    rel = fetch_latest(chan, fetch)
    if rel is None:
        if entry.get("version"):
            return Release(str(entry["version"]), str(entry.get("url") or RELEASES_PAGE),
                           bool(entry.get("prerelease")))
        return None
    data[chan] = {"at": now(), "version": rel.version, "url": rel.url, "prerelease": rel.prerelease}
    if base != API_BASE:
        data[chan]["api"] = base
    try:
        from ..library.local_library import atomic_write_json
        atomic_write_json(path, data)
    except Exception:
        logger.debug("update check: cache not written", exc_info=True)
    return rel


def check(*, cfg: Optional[dict] = None, env: Optional[dict] = None, current: Optional[str] = None,
          fetch: Callable[[str], bytes] = _http_get, now: Callable[[], float] = time.time,
          force: bool = False) -> Optional[Release]:
    """The release to offer, or None (off, nothing newer, ignored, offline)."""
    cfg = _cfg() if cfg is None else cfg
    if not force and not enabled(cfg, env):
        return None
    rel = cached_latest(channel(cfg), force=force, fetch=fetch, now=now)
    cur = current or current_version()
    if rel is None or not is_newer(rel.version, cur):
        return None
    if not force and ignored(cfg) and parse_version(ignored(cfg)) >= parse_version(rel.version):
        return None
    return rel


# ---------------------------------------------------------------- what's new
# ``update_seen_version`` in spt_config.json: the last version whose notes
# were shown (or the version of a fresh install, which shows nothing). Only
# the installed version's notes are shown, even after skipping several.
SEEN_KEY = "update_seen_version"


def fetch_notes(version: str, fetch: Callable[[str], bytes] = _http_get) -> Optional[str]:
    """The ``body`` (markdown) of release ``v<version>``; None on any problem
    (offline, no such release, empty body)."""
    from urllib.parse import quote
    url = f"{api_base()}/releases/tags/v{quote(str(version).lstrip('vV'), safe='')}"
    try:
        obj = json.loads(fetch(url))
    except Exception as exc:          # noqa: BLE001 - silence is the contract
        logger.info("what's new: no answer (%s)", type(exc).__name__)
        return None
    if not isinstance(obj, dict) or obj.get("draft"):
        return None
    body = str(obj.get("body") or "").strip()
    return body or None


def whats_new(*, cfg: Optional[dict] = None, env: Optional[dict] = None, current: Optional[str] = None,
              fetch: Callable[[str], bytes] = _http_get) -> Optional[str]:
    """The notes to show once for the installed version, or None. A fresh
    install (no ``update_seen_version``) only records the version. Off with
    the update check. Not marked seen here: the caller calls ``mark_seen``
    once the notes are on screen, so a failed fetch tries again next start."""
    cfg = _cfg() if cfg is None else cfg
    if not enabled(cfg, env):
        return None
    cur = current or current_version()
    seen = str(cfg.get(SEEN_KEY) or "")
    if not seen:
        # A fresh install only records the version; a settings file that was
        # already there (an update from 1.0.1) gets the notes.
        from .. import config
        if getattr(config, "_FRESH_INSTALL", True):
            mark_seen(cur)
            return None
    elif not is_newer(cur, seen):
        return None
    return fetch_notes(cur, fetch)


def mark_seen(version: str) -> bool:
    return _save(**{SEEN_KEY: str(version or "")})


# ---------------------------------------------------------------- install kind
@dataclass
class Install:
    kind: str           # frozen | pipx | git | venv | pip | unknown
    command: str        # what to run in a terminal ("" = download from the page)
    can_run: bool       # the app may run ``argv`` itself
    argv: tuple = ()


def _package_root() -> str:
    # realpath, not abspath: an editable install made through a symlinked
    # folder (e.g. ~/Documents/spt-tui -> Programas/spt-tui) would
    # otherwise propose ``git -C <the symlink>``.
    return os.path.dirname(os.path.dirname(os.path.dirname(os.path.realpath(__file__))))


def is_pipx_venv(prefix: str) -> bool:
    """True for a pipx environment. The path is not enough: with PIPX_HOME it can be anywhere, but pipx
    always leaves its metadata file in it."""
    return ("/pipx/venvs/" in prefix.replace("\\", "/").lower()
            or os.path.isfile(os.path.join(prefix, "pipx_metadata.json")))


def detect_install(*, frozen: Optional[bool] = None, prefix: Optional[str] = None,
                   root: Optional[str] = None, which: Callable[[str], Optional[str]] = shutil.which,
                   isdir: Callable[[str], bool] = os.path.isdir, tag: str = "") -> Install:
    frozen = bool(getattr(sys, "frozen", False)) if frozen is None else frozen
    prefix = (sys.prefix if prefix is None else prefix)
    root = _package_root() if root is None else root
    if frozen:
        return Install("frozen", "", False)
    if isdir(os.path.join(root, ".git")):
        # A source checkout (pip install -e .): may hold local changes, so the
        # app never pulls by itself.
        q = _quote(root)
        return Install("git", f"git -C {q} pull && {_py()} -m pip install -e {q}", False)
    if is_pipx_venv(prefix):
        p = prefix.replace("\\", "/").rstrip("/")
        pipx = which("pipx") or _home_pipx()
        # The venv's own name: installs made before the rename are called «spotify-tui».
        _, inside, rest = p.lower().partition("/pipx/venvs/")
        name = (rest.split("/", 1)[0] if inside else os.path.basename(p)) or PIPX_NAME
        # `pipx install --global`: only `sudo pipx upgrade --global` reaches it, which the app cannot run.
        shared = (os.environ.get("PIPX_GLOBAL_HOME") or "/opt/pipx").replace("\\", "/").rstrip("/").lower()
        if p.lower().startswith(shared + "/venvs/"):
            return Install("pipx", f"sudo pipx upgrade --global {name}", False)
        argv = (pipx, "upgrade", name) if pipx else ()
        return Install("pipx", f"pipx upgrade {name}", bool(argv), argv)
    spec = f"spt-tui @ git+{GIT_URL}" + (f"@v{tag}" if tag else "")
    argv = (sys.executable, "-m", "pip", "install", "--upgrade", spec)
    cmd = f'{_py()} -m pip install --upgrade "{spec}"'
    if sys.prefix != getattr(sys, "base_prefix", sys.prefix):
        return Install("venv", cmd, True, argv)
    return Install("pip", cmd.replace("install --upgrade", "install --user --upgrade"), True,
                   argv[:4] + ("--user",) + argv[4:])


def _py() -> str:
    exe = sys.executable or "python"
    if os.path.isabs(exe):
        # Resolve the folder, not the file: a venv's python is itself a symlink
        # to the system interpreter, which must not replace it.
        exe = os.path.join(os.path.realpath(os.path.dirname(exe)), os.path.basename(exe))
    return _quote(exe)


def _quote(path: str) -> str:
    """Double quotes when the path has a space or a shell character (works in
    bash, fish, PowerShell and cmd; a folder name with an apostrophe needs it too)."""
    return f'"{path}"' if any(c in path for c in " '&;()$`!*?[]{}<>|#~") else path


def _home_pipx() -> Optional[str]:
    cand = os.path.join(os.path.expanduser("~"), ".local", "bin", "pipx")
    return cand if os.path.isfile(cand) and os.access(cand, os.X_OK) else None


@dataclass
class Outcome:
    ok: bool
    message: str


def version_on_disk() -> str:
    """The version of the files now in this install (the running one was read at start); "" if unknown."""
    try:
        with open(os.path.join(_package_root(), "spt_tui", "__init__.py"), encoding="utf-8") as f:
            m = re.search(r"""^__version__\s*=\s*["']([^"']+)""", f.read(), re.M)
        return m.group(1) if m else ""
    except OSError:
        return ""


def run_update(inst: Install, *, run: Callable = subprocess.run, timeout: float = 600,
               wanted: str = "", on_disk: Callable[[], str] = version_on_disk) -> Outcome:
    """Run the update for pipx / pip installs (a worker thread calls this). With ``wanted``, the files
    are looked at afterwards: pipx also answers 0 when it changed nothing."""
    if not inst.can_run or not inst.argv:
        return Outcome(False, _t("Update from a terminal with: {}", inst.command or RELEASES_PAGE))
    try:
        proc = run(list(inst.argv), capture_output=True, text=True, timeout=timeout,
                   stdin=subprocess.DEVNULL)
    except Exception as exc:          # noqa: BLE001
        return Outcome(False, _t("The update could not start ({}). Run: {}", type(exc).__name__, inst.command))
    if getattr(proc, "returncode", 1) == 0:
        got = on_disk() if wanted else ""
        if got and is_newer(wanted, got):
            return Outcome(False, _t("The update finished, but version {} is still installed. Run: {}", got,
                                     f'pipx uninstall {inst.argv[-1]} && pipx install "spt-tui[ytmusic,subsonic] @ git+{GIT_URL}"'
                                     if inst.kind == "pipx" else inst.command))
        return Outcome(True, _t("Updated. Restart spt to use the new version."))
    tail = ((getattr(proc, "stderr", "") or getattr(proc, "stdout", "") or "").strip().splitlines() or [""])[-1]
    return Outcome(False, _t("The update failed: {}. Run: {}", config.redact(tail)[:200], inst.command))
