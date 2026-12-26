"""Options every yt-dlp call of spt-tui shares: the JavaScript runtime and, only when the
user turned it on, browser cookies as a retry (2026-12-03).

**JavaScript runtime.** Since late 2025 YouTube only hands out working audio URLs after a
JavaScript challenge, which yt-dlp solves with an external runtime (deno, node, bun or
QuickJS) plus its ``yt-dlp-ejs`` package. yt-dlp enables only deno by default: with node alone
on the PATH it reports «No supported JavaScript runtime» and many songs fail with a bare
«HTTP Error 403». ``js_runtime()`` finds the first runtime on the PATH, and the three ways the
app runs yt-dlp get it from here: ``python_opts`` (the module: downloads, stream resolver),
``mpv_args`` (mpv's own yt-dlp) and ``cli_args`` (a yt-dlp command). ``missing_text`` says
what is missing; ``warn_once`` logs it (and tells the UI) once per run.

**Browser cookies** (``youtube_cookies`` in spt_config.json, off by default, behind the
``youtube_cookies`` notice of ``spt_tui/privacy/consent.py``). Age-restricted or sign-in-only songs only
download with a signed-in session. Cookies are never sent on a first attempt: ``with_cookie_retry``
runs the call plainly and, only when it failed asking to sign in (age gate / login required),
once more with ``cookiesfrombrowser`` or ``cookiefile``. The app never reads, copies or stores
the cookies itself (yt-dlp reads them at that moment); only the browser engine plus the path of
the chosen profile (picked from ``spt_tui/youtube/browser_profiles.py``), or the path of the user's
cookies.txt, is saved, and none of it is logged. The profile goes to yt-dlp as a *path*: a bare
``firefox`` only finds ~/.mozilla, never Zen, LibreWolf or a Flatpak browser. A profile or file
that disappeared means no cookies (never another profile).
"""
from __future__ import annotations

import importlib.util
import os
import shutil
import sys
import threading
from typing import Any, Callable, Dict, List, Optional, TypeVar

from .. import config
from ..config import logger
from ..i18n import t as _t

T = TypeVar("T")

# yt-dlp's runtime key -> its program name. Order = preference (deno is yt-dlp's own default).
RUNTIMES = (("deno", "deno"), ("node", "node"), ("bun", "bun"), ("quickjs", "qjs"))
EJS_MODULE = "yt_dlp_ejs"

# yt_dlp.cookies.SUPPORTED_BROWSERS (2026.10.26); kept here so Settings does not import yt-dlp.
BROWSERS = ("brave", "chrome", "chromium", "edge", "firefox", "opera", "safari", "vivaldi", "whale")
CFG_KEY = "youtube_cookies"

_warned = threading.Event()


# --------------------------------------------------------------------------- #
# JavaScript runtime
# --------------------------------------------------------------------------- #
def js_runtime(which: Callable[[str], Optional[str]] = shutil.which) -> Optional[str]:
    """yt-dlp's key of the first JavaScript runtime on the PATH (``"deno"``, ``"node"``…) or None."""
    for key, exe in RUNTIMES:
        try:
            if which(exe):
                return key
        except Exception:
            continue
    return None


def has_ejs() -> bool:
    """``yt-dlp-ejs`` (the challenge solver scripts yt-dlp runs in the runtime) can be imported."""
    try:
        return importlib.util.find_spec(EJS_MODULE) is not None
    except (ImportError, ValueError):
        return False


def ready() -> bool:
    return js_runtime() is not None and has_ejs()


def missing_text() -> Optional[str]:
    """What yt-dlp lacks to pass YouTube's JavaScript challenge, or None when nothing does."""
    rt, ejs = js_runtime(), has_ejs()
    if rt and ejs:
        return None
    if not rt and not ejs:
        return _t("yt-dlp has no JavaScript runtime and no yt-dlp-ejs: many YouTube songs will fail with "
                  "«HTTP Error 403». Install deno or Node.js (node) and the yt-dlp-ejs package.")
    if not rt:
        return _t("yt-dlp has no JavaScript runtime (deno, node, bun or qjs on the PATH): many YouTube songs "
                  "will fail with «HTTP Error 403». Install deno or Node.js.")
    return _t("yt-dlp-ejs is not installed: many YouTube songs will fail with «HTTP Error 403». Install it "
              "in Settings (<) › Downloads & files › yt-dlp › «Install or update…», or by hand next to yt-dlp (pip install yt-dlp-ejs).")


def warn_once(notice: Optional[Callable[[str], None]] = None) -> None:
    """Log (and hand to ``notice``, e.g. a provider's UI notices) what is missing, once per run."""
    if _warned.is_set():
        return
    msg = missing_text()
    if not msg:
        return
    _warned.set()
    logger.warning("yt-dlp: %s", msg)
    if notice is not None:
        try:
            notice(msg)
        except Exception:
            logger.debug("yt-dlp: runtime notice not shown", exc_info=True)


def python_opts(opts: Dict[str, Any]) -> Dict[str, Any]:
    """``opts`` for ``yt_dlp.YoutubeDL`` plus the runtime found (a new dict)."""
    out = dict(opts)
    rt = js_runtime()
    if rt:
        out["js_runtimes"] = {rt: {}}
    else:
        warn_once()
    return out


def cli_args() -> List[str]:
    """``["--js-runtimes", "<rt>"]`` for a yt-dlp command, or ``[]``."""
    rt = js_runtime()
    return ["--js-runtimes", rt] if rt else []


def mpv_args() -> List[str]:
    """The same for the yt-dlp mpv runs (``--ytdl-raw-options-append``: it adds to, not replaces,
    the ``no-playlist`` raw option set by the player)."""
    rt = js_runtime()
    return [f"--ytdl-raw-options-append=js-runtimes={rt}"] if rt else []


# --------------------------------------------------------------------------- #
# Browser cookies (opt-in, retry only)
# --------------------------------------------------------------------------- #
def cookie_settings() -> Dict[str, Any]:
    cfg = config.LOCAL_CFG if isinstance(config.LOCAL_CFG, dict) else {}
    raw = cfg.get(CFG_KEY)
    return dict(raw) if isinstance(raw, dict) else {}


def cookies_enabled() -> bool:
    """The setting is on *and* its notice is accepted."""
    from ..privacy import consent
    return bool(cookie_settings().get("enabled")) and consent.accepted(consent.YOUTUBE_COOKIES)


def cookie_source() -> Optional[Dict[str, Any]]:
    """What is set: ``{"browser": engine, "profile": path or None, "label": shown name}``,
    ``{"file": path}``, or None (nothing usable chosen).

    Settings saved before 2026-12-03 (a bare browser name, or a cookies.txt path) still work:
    ``{"browser": "firefox"}`` gives ``profile`` None, i.e. the profile yt-dlp picks itself."""
    s = cookie_settings()
    f = s.get("file")
    if isinstance(f, str) and f.strip():
        return {"file": os.path.expanduser(f.strip())}
    b = s.get("browser")
    if isinstance(b, str) and b.strip().lower() in BROWSERS:
        raw_p, raw_l = s.get("profile"), s.get("label")
        prof = os.path.expanduser(raw_p.strip()) if isinstance(raw_p, str) and raw_p.strip() else None
        label = raw_l.strip() if isinstance(raw_l, str) and raw_l.strip() else None
        return {"browser": b.strip().lower(), "profile": prof, "label": label}
    return None


def source_label(src: Optional[Dict[str, Any]]) -> str:
    """A short, readable name of a source for Settings and the warning card (no long paths)."""
    if not src:
        return _t("none chosen")
    if "file" in src:
        return _t("the cookies.txt file «{}»", os.path.basename(src["file"]) or src["file"])
    if src.get("label"):
        return str(src["label"])
    if not src.get("profile"):
        return _t("{} (the profile yt-dlp picks)", str(src["browser"]).capitalize())
    return _t("{} (profile «{}»)", str(src["browser"]).capitalize(), os.path.basename(str(src["profile"]).rstrip("/\\")))


def source_problem(src: Optional[Dict[str, Any]] = None) -> Optional[str]:
    """Why the chosen source cannot be used (file or profile gone), or None."""
    from . import browser_profiles
    src = cookie_source() if src is None else src
    if not src:
        return None
    if "file" in src:
        return None if os.path.isfile(src["file"]) else _t("the cookies.txt file set in Settings no longer exists")
    if src.get("profile") and not browser_profiles.profile_exists(src["browser"], src["profile"]):
        return _t("the browser profile {} no longer exists (or has no cookies)", source_label(src))
    return None


def same_source(a: Optional[Dict[str, Any]], b: Optional[Dict[str, Any]]) -> bool:
    def key(s):
        if not s:
            return None
        if "file" in s:
            return ("file", os.path.abspath(s["file"]))
        p = s.get("profile")
        return ("browser", s.get("browser"), os.path.realpath(p) if p else None)
    return key(a) == key(b)


_KNOWN_DESKTOPS = ("kde", "gnome", "cinnamon", "deepin", "mate", "xfce", "pantheon", "unity", "budgie", "lxqt", "ukui")
_CHROMIUM = ("chrome", "chromium", "brave", "edge", "opera", "vivaldi", "whale")


def _keyring_for(browser: Any) -> Optional[str]:
    """Which keyring yt-dlp should ask for a Chromium-family browser's cookie key (2026-12-06).
    yt-dlp picks it from the desktop name; on one it does not know (Hyprland, sway, niri...) it falls
    back to «basictext» and then cannot decrypt Chrome's v11 cookies (0 cookies). When the desktop is not
    a known one and the Secret Service client is installed, ask for the Secret Service (gnome-keyring,
    KeePassXC...) explicitly. Anything else: None, yt-dlp decides as before."""
    if not sys.platform.startswith("linux") or str(browser or "").lower() not in _CHROMIUM:
        return None
    desktop = (os.environ.get("XDG_CURRENT_DESKTOP", "") + ":" + os.environ.get("DESKTOP_SESSION", "")).lower()
    if any(d in desktop for d in _KNOWN_DESKTOPS):
        return None
    if importlib.util.find_spec("secretstorage") is None:
        return None
    try:                                   # no Secret Service running: let yt-dlp decide as before
        import secretstorage
        conn = secretstorage.dbus_init()
        try:
            if not secretstorage.check_service_availability(conn):
                return None
        finally:
            conn.close()
    except Exception:
        return None
    return "GNOMEKEYRING"


def cookie_opts() -> Optional[Dict[str, Any]]:
    """yt-dlp options that use the chosen cookies, or None when off / not accepted / nothing chosen
    / the chosen file or profile is gone (then no cookies at all: never another profile)."""
    if not cookies_enabled():
        return None
    src = cookie_source()
    if not src:
        return None
    if source_problem(src):
        # No path and no profile name in the log (only what kind of thing went missing).
        what = "cookies file" if "file" in src else "browser profile"
        logger.warning("yt-dlp: the %s chosen in Settings no longer exists; cookies not used", what)
        return None
    if "file" in src:
        return {"cookiefile": src["file"]}
    # The profile as a *path*: yt-dlp then reads that folder, wherever it is (Zen, LibreWolf,
    # Flatpak…), instead of searching only the engine's default folders.
    return {"cookiesfrombrowser": (src["browser"], src.get("profile"), _keyring_for(src["browser"]), None)}


def wants_cookies(exc: BaseException) -> bool:
    """The failure asked to sign in (age gate, login required); not a bot check: an account
    cookie there only puts the account at risk."""
    from .download_reasons import reason_of
    try:
        code = reason_of(exc)[0]
    except Exception:
        return False
    return code in ("age", "login")


def with_cookie_retry(attempt: Callable[[Dict[str, Any]], T], what: str = "yt-dlp") -> T:
    """``attempt({})``; if it fails asking to sign in and the cookies are on, ``attempt(cookie opts)``
    once more. The first error is raised when there is no retry."""
    try:
        return attempt({})
    except Exception as exc:
        if not wants_cookies(exc):
            raise
        extra = cookie_opts()
        if not extra:
            raise
        logger.info("%s: YouTube asked to sign in; one more try with the cookies chosen in Settings", what)
        try:
            return attempt(extra)
        except Exception as exc2:
            from .download_reasons import clean_detail, reason_of
            if reason_of(exc2)[0] == "cookies":
                # Do not lose why it was needed: the cookies were the problem, YouTube still wanted a sign-in.
                exc2.reason = "cookies"  # type: ignore[attr-defined]
                exc2.detail = clean_detail(_t("{} (YouTube asked to sign in first: {})", clean_detail(exc2), clean_detail(exc)))  # type: ignore[attr-defined]
            raise


def set_cookie_settings(*, enabled: Optional[bool] = None, browser: Optional[str] = None,
                        file: Optional[str] = None, profile: Optional[str] = None,
                        label: Optional[str] = None) -> bool:
    """Save the setting. ``browser`` (with its ``profile`` path and shown ``label``) or ``file``:
    a new source replaces the other one ("" clears). Only names and paths are saved, never a
    cookie. True if it reached spt_config.json."""
    if not isinstance(config.LOCAL_CFG, dict):
        config.LOCAL_CFG = {}
    s = cookie_settings()
    if enabled is not None:
        s["enabled"] = bool(enabled)
    if browser is not None:
        for k in ("file", "browser", "profile", "label"):
            s.pop(k, None)
        if browser:
            s["browser"] = browser
            if profile:
                s["profile"] = profile
            if label:
                s["label"] = label
    if file is not None:
        for k in ("file", "browser", "profile", "label"):
            s.pop(k, None)
        if file:
            s["file"] = file
    config.LOCAL_CFG[CFG_KEY] = s
    return bool(config.save_local_config(config.LOCAL_CFG))
