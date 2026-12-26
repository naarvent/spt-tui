"""Which browsers and profiles are on this computer, for «YouTube cookies from» (2026-12-03).

yt-dlp's ``cookiesfrombrowser`` takes an *engine* (``firefox``, ``chrome``, ``brave``…) and an
optional profile. Given a bare engine it only looks in that browser's own folders: ``firefox``
never finds Zen, LibreWolf, Floorp or Waterfox (same engine, other folders), and a Chromium
browser installed with Flatpak lives somewhere else too. Given a *path* as the profile, yt-dlp
reads that profile wherever it is (``yt_dlp.cookies._extract_firefox_cookies`` /
``_extract_chrome_cookies``: ``_is_path(profile)`` -> search there; for Chromium the parent
folder must hold ``Local State``, which is how Chromium lays its profiles out).

So this module lists the profiles it can see and the app saves the engine and the profile's
path. It only looks at file and folder names (``cookies.sqlite``, ``Cookies``,
``Network/Cookies``) and reads the small text files that name the profiles (``profiles.ini``,
``installs.ini``, Chromium's ``Local State`` -> ``profile.info_cache``). It never opens a cookie
database. ``home`` and ``system`` can be passed in so tests run on a fake tree.

Linux paths were tried on a real machine; the macOS and Windows ones follow each browser's
documented default folders but were not tried there.
"""
from __future__ import annotations

import configparser
import json
import os
import sys
from dataclasses import dataclass
from typing import Dict, Iterable, List, Optional, Tuple

from ..config import logger


@dataclass(frozen=True)
class BrowserProfile:
    browser: str        # shown name: "Zen", "Google Chrome"
    name: str           # profile name: "Default (release)", "Default", "Work"
    engine: str         # yt-dlp's browser name: "firefox", "chrome", "brave"…
    path: str           # absolute profile folder (Safari: the cookies file)
    default: bool = False

    @property
    def label(self) -> str:
        return f"{self.browser} — {self.name}"


# --------------------------------------------------------------------------- #
# Where each browser keeps its profiles (relative to the home folder)
# --------------------------------------------------------------------------- #
# Firefox family: (shown name, roots). Each root holds profiles.ini and the profile folders.
_FIREFOX_LINUX: Tuple[Tuple[str, Tuple[str, ...]], ...] = (
    ("Firefox", (".mozilla/firefox", ".config/mozilla/firefox",
                 ".var/app/org.mozilla.firefox/.mozilla/firefox",
                 ".var/app/org.mozilla.firefox/config/mozilla/firefox",
                 "snap/firefox/common/.mozilla/firefox")),
    ("Zen", (".config/zen", ".zen",
             ".var/app/app.zen_browser.zen/.zen", ".var/app/app.zen_browser.zen/config/zen")),
    ("LibreWolf", (".librewolf", ".config/librewolf/librewolf",
                   ".var/app/io.gitlab.librewolf-community/.librewolf")),
    ("Floorp", (".floorp", ".var/app/one.ablaze.floorp/.floorp")),
    ("Waterfox", (".waterfox", ".var/app/net.waterfox.waterfox/.waterfox")),
)
_FIREFOX_MAC = (
    ("Firefox", ("Library/Application Support/Firefox",)),
    ("Zen", ("Library/Application Support/zen",)),
    ("LibreWolf", ("Library/Application Support/librewolf",)),
    ("Floorp", ("Library/Application Support/Floorp",)),
    ("Waterfox", ("Library/Application Support/Waterfox",)),
)
_FIREFOX_WIN = (
    ("Firefox", ("AppData/Roaming/Mozilla/Firefox",)),
    ("Zen", ("AppData/Roaming/zen",)),
    ("LibreWolf", ("AppData/Roaming/librewolf",)),
    ("Floorp", ("AppData/Roaming/Floorp",)),
    ("Waterfox", ("AppData/Roaming/Waterfox",)),
)

# Chromium family: (shown name, yt-dlp engine, user-data folders). Opera keeps one profile
# in the folder itself (yt-dlp: «opera does not support profiles»).
_CHROMIUM_LINUX: Tuple[Tuple[str, str, Tuple[str, ...]], ...] = (
    ("Google Chrome", "chrome", (".config/google-chrome", ".var/app/com.google.Chrome/config/google-chrome")),
    ("Chromium", "chromium", (".config/chromium", ".var/app/org.chromium.Chromium/config/chromium",
                              "snap/chromium/common/chromium")),
    ("Brave", "brave", (".config/BraveSoftware/Brave-Browser",
                        ".var/app/com.brave.Browser/config/BraveSoftware/Brave-Browser")),
    ("Microsoft Edge", "edge", (".config/microsoft-edge", ".var/app/com.microsoft.Edge/config/microsoft-edge")),
    ("Vivaldi", "vivaldi", (".config/vivaldi", ".var/app/com.vivaldi.Vivaldi/config/vivaldi")),
    ("Opera", "opera", (".config/opera", ".var/app/com.opera.Opera/config/opera")),
    ("Whale", "whale", (".config/naver-whale",)),
)
_CHROMIUM_MAC = (
    ("Google Chrome", "chrome", ("Library/Application Support/Google/Chrome",)),
    ("Chromium", "chromium", ("Library/Application Support/Chromium",)),
    ("Brave", "brave", ("Library/Application Support/BraveSoftware/Brave-Browser",)),
    ("Microsoft Edge", "edge", ("Library/Application Support/Microsoft Edge",)),
    ("Vivaldi", "vivaldi", ("Library/Application Support/Vivaldi",)),
    ("Opera", "opera", ("Library/Application Support/com.operasoftware.Opera",)),
    ("Whale", "whale", ("Library/Application Support/Naver/Whale",)),
)
_CHROMIUM_WIN = (
    ("Google Chrome", "chrome", ("AppData/Local/Google/Chrome/User Data",)),
    ("Chromium", "chromium", ("AppData/Local/Chromium/User Data",)),
    ("Brave", "brave", ("AppData/Local/BraveSoftware/Brave-Browser/User Data",)),
    ("Microsoft Edge", "edge", ("AppData/Local/Microsoft/Edge/User Data",)),
    ("Vivaldi", "vivaldi", ("AppData/Local/Vivaldi/User Data",)),
    ("Opera", "opera", ("AppData/Roaming/Opera Software/Opera Stable",)),
    ("Whale", "whale", ("AppData/Local/Naver/Naver Whale/User Data",)),
)
_SAFARI_MAC = ("Library/Containers/com.apple.Safari/Data/Library/Cookies/Cookies.binarycookies",
               "Library/Cookies/Cookies.binarycookies")


def _platform(system: Optional[str]) -> str:
    s = (system or sys.platform).lower()
    if s.startswith("win") or s == "cygwin":
        return "win"
    if s == "darwin" or s == "mac":
        return "mac"
    return "linux"


# --------------------------------------------------------------------------- #
# Firefox family
# --------------------------------------------------------------------------- #
def _read_ini(path: str) -> Optional[configparser.RawConfigParser]:
    if not os.path.isfile(path):
        return None
    cp = configparser.RawConfigParser(strict=False)
    cp.optionxform = str  # type: ignore[assignment,method-assign]  # keep «Path», «Default»
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            cp.read_file(fh)
    except (OSError, configparser.Error):
        logger.debug("browser profiles: an ini file could not be read", exc_info=True)
        return None
    return cp


def _has_firefox_cookies(folder: str) -> bool:
    return os.path.isfile(os.path.join(folder, "cookies.sqlite"))


def _firefox_root(browser: str, root: str) -> List[BrowserProfile]:
    """The profiles of one Firefox-like root: those in profiles.ini, then any other folder with a
    cookies.sqlite (an old profile no longer listed). Without cookies.sqlite: left out."""
    if not os.path.isdir(root):
        return []
    listed: Dict[str, str] = {}          # real path -> name
    defaults_install: List[str] = []
    defaults_flag: List[str] = []
    for ini in ("profiles.ini", "installs.ini"):
        cp = _read_ini(os.path.join(root, ini))
        if cp is None:
            continue
        for sec in cp.sections():
            get = cp[sec].get
            if sec.startswith("Install") or ini == "installs.ini":
                d = get("Default")
                if d:
                    defaults_install.append(os.path.realpath(os.path.join(root, d)))
                continue
            if not sec.startswith("Profile"):
                continue
            rel = get("Path")
            if not rel:
                continue
            is_rel = (get("IsRelative") or "1").strip() != "0"
            p = os.path.realpath(os.path.join(root, rel) if is_rel else rel)
            listed.setdefault(p, (get("Name") or os.path.basename(rel)).strip())
            if (get("Default") or "").strip() == "1":
                defaults_flag.append(p)
    # The install's own profile (installs.ini / [Install…]) is the one the browser opens; the
    # older Default=1 only counts when there is none.
    defaults = set(defaults_install or defaults_flag)
    out: List[BrowserProfile] = []
    for p, name in listed.items():
        if _has_firefox_cookies(p):
            out.append(BrowserProfile(browser, name, "firefox", p, p in defaults))
    # Folders with a cookie database that profiles.ini does not list (macOS/Windows keep them
    # under Profiles/).
    for base in (root, os.path.join(root, "Profiles")):
        try:
            entries = sorted(os.listdir(base))
        except OSError:
            continue
        for e in entries:
            p = os.path.realpath(os.path.join(base, e))
            if p in listed or not os.path.isdir(p) or not _has_firefox_cookies(p):
                continue
            listed[p] = e
            short = e.split(".", 1)
            name = short[1] if len(short) == 2 and short[1] else e
            if any(o.name == name for o in out) or any(o != e and o.split(".", 1)[-1] == name for o in listed.values()):
                name = f"{name} ({short[0]})"     # same name as another profile: add its folder id
            out.append(BrowserProfile(browser, name, "firefox", p, p in defaults))
    return out


# --------------------------------------------------------------------------- #
# Chromium family
# --------------------------------------------------------------------------- #
def _has_chromium_cookies(folder: str) -> bool:
    return (os.path.isfile(os.path.join(folder, "Network", "Cookies"))
            or os.path.isfile(os.path.join(folder, "Cookies")))


def _local_state_profiles(user_data: str) -> Tuple[Dict[str, str], Optional[str]]:
    """``profile.info_cache`` names and ``profile.last_used`` from Local State (nothing else of
    that file is looked at)."""
    path = os.path.join(user_data, "Local State")
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            data = json.load(fh)
    except (OSError, ValueError):
        return {}, None
    prof = data.get("profile") if isinstance(data, dict) else None
    if not isinstance(prof, dict):
        return {}, None
    names: Dict[str, str] = {}
    cache = prof.get("info_cache")
    if isinstance(cache, dict):
        for d, info in cache.items():
            if isinstance(info, dict) and isinstance(info.get("name"), str) and info["name"].strip():
                names[d] = info["name"].strip()
    last = prof.get("last_used")
    return names, (last if isinstance(last, str) else None)


def _chromium_root(browser: str, engine: str, user_data: str) -> List[BrowserProfile]:
    if not os.path.isdir(user_data):
        return []
    if engine == "opera":           # one profile: the folder itself (yt-dlp's rule)
        if any(_has_chromium_cookies(p) for p in (user_data, os.path.join(user_data, "Default"))):
            return [BrowserProfile(browser, "Default", engine, os.path.realpath(user_data), True)]
        return []
    names, last = _local_state_profiles(user_data)
    default_dir = last if last else "Default"
    out: List[BrowserProfile] = []
    try:
        entries = sorted(os.listdir(user_data))
    except OSError:
        return []
    for e in entries:
        if e != "Default" and not e.startswith("Profile "):
            continue                # «System Profile», «Guest Profile», caches…
        p = os.path.join(user_data, e)
        if not os.path.isdir(p) or not _has_chromium_cookies(p):
            continue
        name = names.get(e) or e
        if name != e and e != "Default":
            name = f"{name} ({e})"
        out.append(BrowserProfile(browser, name, engine, os.path.realpath(p), e == default_dir))
    return out


# --------------------------------------------------------------------------- #
# All of them
# --------------------------------------------------------------------------- #
def _sorted_by_browser(found: Iterable[BrowserProfile]) -> List[BrowserProfile]:
    """Browsers in the order they were found; inside each, the default profile first, then by name."""
    order: List[str] = []
    groups: Dict[str, List[BrowserProfile]] = {}
    for p in found:
        if p.browser not in groups:
            order.append(p.browser)
            groups[p.browser] = []
        groups[p.browser].append(p)
    out: List[BrowserProfile] = []
    for b in order:
        out.extend(sorted(groups[b], key=lambda p: (not p.default, p.name.lower())))
    return out


def detect(home: Optional[str] = None, system: Optional[str] = None) -> List[BrowserProfile]:
    """Every browser profile with a cookie store under ``home`` (default: the user's home folder).
    Firefox-like browsers first, then the Chromium ones, then Safari. Never raises."""
    home = os.path.abspath(os.path.expanduser(home or "~"))
    plat = _platform(system)
    ff = {"win": _FIREFOX_WIN, "mac": _FIREFOX_MAC}.get(plat, _FIREFOX_LINUX)
    ch = {"win": _CHROMIUM_WIN, "mac": _CHROMIUM_MAC}.get(plat, _CHROMIUM_LINUX)
    found: List[BrowserProfile] = []
    seen = set()

    def add(items: Iterable[BrowserProfile]) -> None:
        for it in items:
            if it.path not in seen:
                seen.add(it.path)
                found.append(it)
    try:
        for browser, roots in ff:
            for r in roots:
                add(_firefox_root(browser, os.path.join(home, r)))
        for browser, engine, roots in ch:
            for r in roots:
                add(_chromium_root(browser, engine, os.path.join(home, r)))
        if plat == "mac":
            for rel in _SAFARI_MAC:
                f = os.path.join(home, rel)
                if os.path.isfile(f):
                    add([BrowserProfile("Safari", "Default", "safari", os.path.realpath(f), True)])
                    break
    except Exception:
        logger.debug("browser profiles: detection stopped early", exc_info=True)
    return _sorted_by_browser(found)


def profile_exists(engine: str, path: str) -> bool:
    """The saved profile is still there (only names are checked; nothing is opened)."""
    if not path:
        return False
    if engine == "safari":
        return os.path.isfile(path)
    if engine == "firefox":
        return _has_firefox_cookies(path)
    if engine == "opera":
        return _has_chromium_cookies(path) or _has_chromium_cookies(os.path.join(path, "Default"))
    # yt-dlp reads a Chromium profile only when its parent folder holds ``Local State``.
    parent = os.path.dirname(os.path.normpath(path))
    return _has_chromium_cookies(path) and os.path.isfile(os.path.join(parent, "Local State"))
