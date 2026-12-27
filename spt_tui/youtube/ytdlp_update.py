"""Keep yt-dlp current without touching app code.

yt-dlp breaks whenever YouTube changes and is fixed upstream within days, so the
app only has to be able to *update the tool*. It is used in two ways: the CLI
(mpv spawns ``yt-dlp`` for every track) and the ``yt_dlp`` module (imported lazily by
``stream_cache`` and the YouTube Music downloader). Both are refreshed here and the
new version is used by the next track, with no restart: nothing keeps ``yt_dlp``
imported between calls, and mpv starts a new yt-dlp process per file.

How it is updated depends on how the user installed the app:

* ``frozen``  – the Windows installer. ``Program Files`` is not writable, so the newest
  ``yt-dlp.exe`` (and the zipapp with the module) go to ``<data>/tools`` and win over the
  bundled copies (PATH / sys.path, see ``apply_user_tools``).
* ``pipx``    – ``pip install -U yt-dlp`` inside the app's own pipx venv, plus
  ``pipx upgrade yt-dlp`` for a separate ``pipx install yt-dlp`` CLI.
* ``venv`` / ``pip`` – ``pip install -U yt-dlp`` with the interpreter running the app.

Network and process calls are injectable so the tests never touch the network.
"""
from __future__ import annotations

import contextlib
import hashlib
import importlib
import importlib.metadata
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import threading
import time
import urllib.request
from dataclasses import dataclass
from typing import Callable, Optional

from .. import config
from ..config import logger
from ..i18n import t as _t
from ..system.update_check import is_pipx_venv

PYPI_URL = "https://pypi.org/pypi/yt-dlp/json"
GITHUB_LATEST = "https://api.github.com/repos/yt-dlp/yt-dlp/releases/latest"
GITHUB_ASSET = "https://github.com/yt-dlp/yt-dlp/releases/download/{tag}/{name}"
# The Windows installer ships neither yt-dlp nor ytmusicapi (2026-12-02, spt_tui/privacy/consent.py): once the
# user turns YouTube Music on, Settings downloads them from their own upstream (yt-dlp's GitHub
# releases, ytmusicapi's wheel on PyPI), checked against the published SHA-256, into <data>/tools.
PYPI_JSON = "https://pypi.org/pypi/{name}/json"
PY_TOOLS = ("ytmusicapi",)
# Installed and updated together with yt-dlp (pip / pipx): yt-dlp-ejs holds the scripts yt-dlp runs in a
# JavaScript runtime (deno / node / bun / qjs) to pass YouTube's challenge; without it many songs end in
# «HTTP Error 403» (2026-12-03, spt_tui/youtube/ytdlp_opts.py). The official yt-dlp.exe and zipapp bundle it.
PIP_PACKAGES = ("yt-dlp", "yt-dlp-ejs")
CHECK_TTL = 24 * 3600
_UA = {"User-Agent": "spt-tui-yt-dlp-updater"}


def tools_dir() -> str:
    return os.path.join(config.CACHE_DIR, "tools")


def _check_file() -> str:
    return os.path.join(config.CACHE_DIR, "ytdlp_check.json")


# ---------------------------------------------------------------- versions
def parse_version(v: str) -> tuple:
    """'2026.10.26' / '2026.10.26.123456' -> comparable tuple; junk -> ()."""
    try:
        return tuple(int(p) for p in str(v).strip().split("."))
    except ValueError:
        return ()


def is_newer(latest: str, current: str) -> bool:
    a, b = parse_version(latest), parse_version(current)
    return bool(a) and bool(b) and a > b


def module_version() -> Optional[str]:
    """Version of the yt_dlp module this process would use (loaded one first)."""
    mod = None if _reload_pending else sys.modules.get("yt_dlp.version")   # a pending reload: the loaded one is old
    if mod is not None and getattr(mod, "__version__", None):
        return str(mod.__version__)
    try:
        return importlib.metadata.version("yt-dlp")
    except Exception:
        pass
    try:
        from yt_dlp import version as v   # noqa: WPS433 (lazy on purpose)
        return str(v.__version__)
    except Exception:
        return None


def cli_version(run: Callable = subprocess.run) -> Optional[str]:
    exe = shutil.which("yt-dlp")
    if not exe:
        return None
    try:
        out = run([exe, "--version"], capture_output=True, text=True, timeout=15)
        return (out.stdout or "").strip() or None
    except Exception:
        return None


def installed_version(run: Callable = subprocess.run) -> Optional[str]:
    """What the user actually plays with: the CLI mpv spawns, else the module."""
    return cli_version(run) or module_version()


def _http_get(url: str, timeout: float = 15.0) -> bytes:
    req = urllib.request.Request(url, headers=_UA)
    with urllib.request.urlopen(req, timeout=timeout) as r:       # nosec - fixed https URLs
        return r.read()


def latest_version(fetch: Callable[[str], bytes] = _http_get) -> Optional[str]:
    try:
        return str(json.loads(fetch(PYPI_URL))["info"]["version"])
    except Exception:
        logger.info("yt-dlp: could not read the latest version", exc_info=True)
        return None


def cached_latest(force: bool = False, fetch: Callable[[str], bytes] = _http_get,
                  now: Callable[[], float] = time.time) -> Optional[str]:
    """Latest version, asked at most once a day (the last answer survives offline)."""
    path = _check_file()
    data = {}
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except Exception:
        pass
    if not isinstance(data, dict):
        data = {}                         # "null" / a list in the file (L4-15)
    try:
        at = float(data.get("at") or 0)
    except (TypeError, ValueError):
        at = 0.0
    fresh = 0 <= now() - at < CHECK_TTL      # a time in the future (clock was ahead) is not fresh
    if fresh and not force and data.get("latest"):
        return str(data["latest"])
    latest = latest_version(fetch)
    if latest:
        try:
            with open(path, "w", encoding="utf-8") as f:
                json.dump({"at": now(), "latest": latest}, f)
        except OSError:
            pass
        return latest
    return str(data["latest"]) if data.get("latest") else None


# ---------------------------------------------------------------- install kind
@dataclass
class Install:
    kind: str          # frozen | pipx | venv | pip | cli | none
    label: str

    @property
    def can_update(self) -> bool:
        return self.kind != "none"


def detect_install() -> Install:
    if getattr(sys, "frozen", False):
        return Install("frozen", _t("Windows installer (yt-dlp and ytmusicapi are downloaded into the app data "
                                    "folder, from their own sites, when you install them here)"))
    has_module = importlib.util.find_spec("yt_dlp") is not None
    if has_module:
        if is_pipx_venv(sys.prefix):
            return Install("pipx", "pipx")
        if sys.prefix != getattr(sys, "base_prefix", sys.prefix):
            return Install("venv", _t("pip (virtual environment)"))
        return Install("pip", "pip")
    if shutil.which("yt-dlp"):
        return Install("cli", _t("yt-dlp program on PATH"))
    return Install("none", _t("not installed"))


# ---------------------------------------------------------------- hot reload
def apply_user_tools() -> None:
    """Frozen build: put ``<data>/tools`` first so the newest yt-dlp wins over the bundled one.
    Safe to call repeatedly; a no-op elsewhere (pip / pipx manage their own copy)."""
    if not getattr(sys, "frozen", False):
        return
    d = tools_dir()
    if not os.path.isdir(d):
        return
    parts = os.environ.get("PATH", "").split(os.pathsep)
    if d not in parts:
        os.environ["PATH"] = os.pathsep.join([d] + parts)
    zipapp = os.path.join(d, "yt-dlp")
    if os.path.isfile(zipapp) and zipapp not in sys.path:
        sys.path.insert(0, zipapp)
    py = python_tools_dir()
    if os.path.isdir(py) and py not in sys.path:
        sys.path.insert(0, py)


def python_tools_dir() -> str:
    """Pure-Python packages the frozen build downloaded (ytmusicapi), unpacked."""
    return os.path.join(tools_dir(), "python")


def _install_wheel_frozen(name: str, fetch: Callable[[str], bytes]) -> str:
    """Download ``name``'s newest pure-Python wheel from PyPI, check its SHA-256 (PyPI's JSON)
    and unpack it into ``python_tools_dir()`` (the old copy is replaced only when the new one
    unpacked whole). Returns the version. Raises on any failure."""
    import io
    import zipfile
    meta = json.loads(_download(PYPI_JSON.format(name=name), fetch))
    version = str(meta["info"]["version"])
    wheels = [u for u in meta.get("urls") or [] if u.get("packagetype") == "bdist_wheel"
              and str(u.get("filename", "")).endswith("-py3-none-any.whl")]
    if not wheels:
        raise RuntimeError(_t("No pure-Python wheel of {} {} on PyPI.", name, version))
    w = wheels[0]
    want = str((w.get("digests") or {}).get("sha256") or "").lower()
    data = _download(w["url"], fetch)
    if not want or hashlib.sha256(data).hexdigest() != want:
        raise RuntimeError(_t("Checksum mismatch for {}; nothing was replaced.", w.get("filename") or name))
    dest = python_tools_dir()
    os.makedirs(dest, exist_ok=True)
    stage = os.path.join(dest, f".{name}.new")
    shutil.rmtree(stage, ignore_errors=True)
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        for member in zf.namelist():
            norm = os.path.normpath(member)
            if norm.startswith(("..", os.sep)) or os.path.isabs(norm):
                raise RuntimeError(f"unsafe path in the wheel: {member}")
        zf.extractall(stage)
    for old in os.listdir(dest):       # an older version's metadata must not stay next to the new one
        if old.startswith(f"{name}-") and old.endswith(".dist-info"):
            shutil.rmtree(os.path.join(dest, old), ignore_errors=True)
    for entry in os.listdir(stage):
        if entry == name or entry.startswith(f"{name}-") and entry.endswith(".dist-info"):
            target = os.path.join(dest, entry)
            backup = target + ".bak"
            shutil.rmtree(backup, ignore_errors=True)
            if os.path.isdir(target):
                os.replace(target, backup)          # keep the old copy until the new one is in place
            try:
                os.replace(os.path.join(stage, entry), target)
            except OSError:
                if os.path.isdir(backup) and not os.path.isdir(target):
                    os.replace(backup, target)
                raise
            shutil.rmtree(backup, ignore_errors=True)
    shutil.rmtree(stage, ignore_errors=True)
    for mod in [m for m in sys.modules if m == name or m.startswith(name + ".")]:
        sys.modules.pop(mod, None)
    importlib.invalidate_caches()
    return version


# yt_dlp is imported inside functions by threads that may run for minutes (the stream resolver,
# YouTube Music downloads). Dropping it from sys.modules under them mixed two versions (an old
# YoutubeDL creating errors with the new classes) and could break an import in progress, so
# readers hold ``using_ytdlp()`` and the reload waits for the last one.
_gate = threading.Lock()
_users = 0
_reload_pending = False
_updating = threading.Lock()                  # one update() at a time (two Enter presses = two pips)
_RELOAD_PREFIXES = ("yt_dlp", "yt_dlp_plugins", "yt_dlp_ejs")


def _forget_locked() -> None:
    global _reload_pending
    for name in [m for m in sys.modules if any(m == p or m.startswith(p + ".") for p in _RELOAD_PREFIXES)]:
        sys.modules.pop(name, None)
    importlib.invalidate_caches()
    apply_user_tools()
    _reload_pending = False


@contextlib.contextmanager
def using_ytdlp():
    """``with using_ytdlp() as yt_dlp:`` the module cannot be swapped while inside."""
    global _users
    with _gate:
        _users += 1
    try:
        import yt_dlp
        yield yt_dlp
    finally:
        with _gate:
            _users -= 1
            if _users == 0 and _reload_pending:
                _forget_locked()


def reload_ytdlp() -> bool:
    """Forget the imported module so the next ``import yt_dlp`` loads the new files, now or when the
    last ``using_ytdlp()`` user leaves. True if done now."""
    global _reload_pending
    with _gate:
        if _users:
            _reload_pending = True
            return False
        _forget_locked()
        return True


# ---------------------------------------------------------------- update
@dataclass
class Result:
    ok: bool
    message: str
    version: Optional[str] = None


def _run(cmd: list, run: Callable, timeout: float = 240):
    return run(cmd, capture_output=True, text=True, timeout=timeout)


def _tail(proc) -> str:
    text = ((proc.stderr or "") + (proc.stdout or "")).strip().splitlines()
    return text[-1][:200] if text else f"exit {proc.returncode}"


def _pipx_venv() -> str:
    """The pipx venv this app runs from (``.../pipx/venvs/<name>``)."""
    return os.path.basename(os.path.normpath(sys.prefix))


def _update_pipx(run: Callable) -> Result:
    """pipx venvs have no pip of their own (pipx shares one): ``python -m pip``
    failed with "No module named pip". ``pipx runpip <venv>`` is the way."""
    pipx = shutil.which("pipx")
    if not pipx:
        # Started from a desktop launcher, ~/.local/bin is often not on PATH (F4).
        cand = os.path.join(os.path.expanduser("~"), ".local", "bin", "pipx")
        pipx = cand if os.path.isfile(cand) and os.access(cand, os.X_OK) else None
    if pipx:
        proc = _run([pipx, "runpip", _pipx_venv(), "install", "--upgrade", *PIP_PACKAGES], run)
        if proc.returncode == 0:
            return Result(True, _t("yt-dlp updated with pipx."))
        return Result(False, _t("pipx failed: {}", _tail(proc)))
    if importlib.util.find_spec("pip") is not None:
        return _update_pip(run)            # an old pipx venv that has its own pip
    return Result(False, _t("pipx is not on PATH. Update yt-dlp from a terminal with: {}",
                            f"pipx runpip {_pipx_venv()} install --upgrade " + " ".join(PIP_PACKAGES)))


def _update_pip(run: Callable) -> Result:
    proc = _run([sys.executable, "-m", "pip", "install", "--upgrade", *PIP_PACKAGES], run)
    if proc.returncode != 0:
        blob = (proc.stderr or "") + (proc.stdout or "")
        if "No module named pip" in blob:
            return Result(False, _t("This Python has no pip. Install pip in it, or update yt-dlp the "
                                    "way the app was installed."))
        if "externally-managed" in blob:
            return Result(False, _t("This Python is managed by the system. Install the app with pipx "
                                 "or in a virtual environment to update yt-dlp from here."))
        return Result(False, _t("pip failed: {}", _tail(proc)))
    return Result(True, _t("yt-dlp updated with pip."))


def _update_separate_cli(run: Callable) -> Optional[str]:
    """A yt-dlp program that is not inside this Python (e.g. ``pipx install yt-dlp``):
    mpv uses it, so it has to be updated too. Returns a warning or None."""
    exe = shutil.which("yt-dlp")
    if not exe:
        return None
    real = os.path.realpath(exe).replace("\\", "/").lower()
    prefix = os.path.realpath(sys.prefix).replace("\\", "/").lower()
    try:
        # Inside this environment: a substring test made "/usr" match pacman's
        # /usr/bin/yt-dlp and ".venv" match ".venv2" (L4-15).
        inside = os.path.commonpath([real, prefix]) == prefix
    except ValueError:                    # another drive on Windows
        inside = False
    if inside:
        return None                       # same environment, pip already did it
    try:
        # Only a real pipx venv: ~/.local/bin/yt-dlp is also where yt-dlp's own instructions put a
        # manual copy, and ``pipx upgrade`` fails on it ("not installed") so ``-U`` was never tried.
        if "/pipx/" in real:
            pipx = shutil.which("pipx")
            if pipx:
                proc = _run([pipx, "upgrade", "yt-dlp"], run)
                if proc.returncode != 0:
                    return _t("pipx upgrade yt-dlp failed: {}", _tail(proc))
                proc = _run([pipx, "inject", "yt-dlp", "yt-dlp-ejs"], run)
                return None if proc.returncode == 0 else _t("pipx inject yt-dlp yt-dlp-ejs failed: {}", _tail(proc))
        managed = package_manager_hint(real)
        if managed:
            # `yt-dlp -U` refuses package-manager copies ("installed with a
            # package manager"): say which command does it instead.
            return _t("the yt-dlp program is managed by the system; update it with: {}", managed)
        proc = _run([exe, "-U"], run)
        return None if proc.returncode == 0 else _t("yt-dlp -U failed: {}", _tail(proc))
    except Exception as exc:
        return _t("could not update the yt-dlp program: {}", exc)


def package_manager_hint(real_path: str) -> Optional[str]:
    """The command that updates a yt-dlp program installed by a package manager
    (``real_path``: resolved, lowercase, forward slashes), or None."""
    p = (real_path or "").replace("\\", "/").lower()
    if "/cellar/" in p or "/homebrew/" in p or "/linuxbrew/" in p:
        return "brew upgrade yt-dlp"
    if "/scoop/" in p:
        return "scoop update yt-dlp"
    if "/winget/" in p or "/windowsapps/" in p:
        return "winget upgrade yt-dlp"
    if "/chocolatey/" in p:
        return "choco upgrade yt-dlp"
    if p.startswith(("/usr/bin/", "/bin/")):          # /usr/local: a manual copy, -U works
        return _t("your system's package manager (e.g. sudo pacman -Syu yt-dlp / sudo apt upgrade yt-dlp)")
    return None


def _download(url: str, fetch: Callable[[str], bytes], attempts: int = 4) -> bytes:
    last: Exception = RuntimeError("no attempt")
    for i in range(attempts):
        try:
            return fetch(url)
        except Exception as exc:          # GitHub answers 504 now and then
            last = exc
            time.sleep(min(2 * (i + 1), 8) if fetch is _http_get else 0)
    raise last


def _update_frozen(fetch: Callable[[str], bytes]) -> Result:
    if os.name != "nt":
        return Result(False, _t("Updating the bundled yt-dlp is only supported on Windows."))
    tag = json.loads(_download(GITHUB_LATEST, fetch))["tag_name"]
    raw_sums = _download(GITHUB_ASSET.format(tag=tag, name="SHA2-256SUMS"), fetch)
    from .ytdlp_signature import verify
    if not verify(raw_sums, _download(GITHUB_ASSET.format(tag=tag, name="SHA2-256SUMS.sig"), fetch)):
        return Result(False, _t("The signature of the yt-dlp download is not valid; nothing was replaced. "
                                "If it keeps happening, update spt-tui: yt-dlp may have changed its signing key."))
    sums = raw_sums.decode("utf-8", "replace")
    want = {}
    for line in sums.splitlines():
        parts = line.split()
        if len(parts) == 2:
            want[parts[1].lstrip("*")] = parts[0].lower()
    names = ("yt-dlp.exe", "yt-dlp")             # the program for mpv, the zipapp for the module
    # Download and verify BOTH before replacing either (D17): a missing
    # checksum line is a failure, not "nothing to compare", and a second file
    # that fails must not leave two different versions behind.
    got = {}
    for name in names:
        if name not in want:
            return Result(False, _t("No checksum for {}; nothing was replaced.", name))
        data = _download(GITHUB_ASSET.format(tag=tag, name=name), fetch)
        if hashlib.sha256(data).hexdigest() != want[name]:
            return Result(False, _t("Checksum mismatch for {}; nothing was replaced.", name))
        got[name] = data
    os.makedirs(tools_dir(), exist_ok=True)
    paths = [os.path.join(tools_dir(), name) for name in names]
    # The second replace can fail after the first worked (in use): keep a copy of
    # each old file so it is put back, never two versions side by side (L4-15).
    done = []
    try:
        for dest, name in zip(paths, names):        # inside: a full disk leaves no .new behind
            with open(dest + ".new", "wb") as f:
                f.write(got[name])
        for dest in paths:
            if os.path.isfile(dest):
                shutil.copy2(dest, dest + ".old")
        for dest in paths:
            os.replace(dest + ".new", dest)
            done.append(dest)
    except OSError as exc:
        for dest in reversed(done):
            try:
                if os.path.isfile(dest + ".old"):
                    os.replace(dest + ".old", dest)
            except OSError:
                logger.warning("yt-dlp: could not put back the old %s", os.path.basename(dest))
        if isinstance(exc, PermissionError):
            return Result(False, _t("yt-dlp is in use right now. Try again between two tracks."))
        return Result(False, _t("Update failed: {}", exc))
    finally:
        for dest in paths:
            for leftover in (dest + ".new", dest + ".old"):
                try:
                    os.remove(leftover)
                except OSError:
                    pass
    return Result(True, _t("yt-dlp {} downloaded.", tag), tag)


def _stale_cli(inst: Install, res: Result, run: Callable,
               fetch: Callable[[str], bytes]) -> Optional[str]:
    """After an update that said "ok": the yt-dlp program mpv spawns (the one on PATH) must
    report the new version. pip can update the module in this Python while an older program
    elsewhere on PATH (system package, a stale pipx, a manual copy) keeps playing every track;
    ``yt-dlp -U`` can also exit 0 without changing anything. Returns the failure text or None."""
    exe = shutil.which("yt-dlp")
    if not exe:
        return None                       # no program: mpv's ytdl_hook has nothing older to use
    if inst.kind in ("pipx", "venv", "pip"):
        target = module_version()
    elif inst.kind == "frozen":
        target = res.version
    else:                                 # cli: nothing local to compare with; ask PyPI
        target = cached_latest(force=True, fetch=fetch)
    cli = cli_version(run)
    if cli is None:
        return _t("yt-dlp was updated, but the yt-dlp program mpv uses ({}) does not run.", exe)
    if target and is_newer(target, cli):
        hint = package_manager_hint(os.path.realpath(exe)) or _t("update it or remove it")
        return _t("The yt-dlp program mpv uses ({}) is still {} (expected {}): {}.", exe, cli, target, hint)
    return None


def update(install: Optional[Install] = None, *, run: Callable = subprocess.run,
           fetch: Callable[[str], bytes] = _http_get) -> Result:
    """Update yt-dlp for this install and load it at once. Never raises."""
    if not _updating.acquire(blocking=False):
        return Result(False, _t("yt-dlp is already being updated."))
    try:
        return _update(install, run=run, fetch=fetch)
    finally:
        _updating.release()


def _update(install: Optional[Install], *, run: Callable, fetch: Callable[[str], bytes]) -> Result:
    inst = install or detect_install()
    try:
        if inst.kind == "frozen":
            res = _update_frozen(fetch)
            if res.ok:
                for name in PY_TOOLS:
                    try:
                        ver = _install_wheel_frozen(name, fetch)
                    except Exception as exc:
                        # yt-dlp is already replaced: load it, and say what did not work.
                        logger.warning("yt-dlp: %s could not be updated: %s", name, exc)
                        res = Result(True, f"{res.message} " + _t("({} could not be updated: {})", name, exc), res.version)
                        continue
                    res = Result(True, f"{res.message} " + _t("{} {} downloaded.", name, ver), res.version)
        elif inst.kind in ("pipx", "venv", "pip"):
            res = _update_pipx(run) if inst.kind == "pipx" else _update_pip(run)
            if res.ok:
                warn = _update_separate_cli(run)
                if warn:
                    res = Result(True, f"{res.message} ({warn})")
        elif inst.kind == "cli":
            warn = _update_separate_cli(run)
            res = Result(warn is None, _t("yt-dlp program updated.") if warn is None else warn)
        else:
            return Result(False, _t("yt-dlp is not installed (pip install \"spt-tui[ytmusic]\")."))
    except Exception as exc:
        logger.exception("yt-dlp update failed")
        return Result(False, _t("Update failed: {}", exc))
    if res.ok:
        reload_ytdlp()
        stale = _stale_cli(inst, res, run, fetch)
        if stale:
            return Result(False, stale, cli_version(run))
        res.version = installed_version(run) or res.version
        try:
            os.remove(_check_file())      # the cached "latest" is stale now
        except OSError:
            pass
    return res
