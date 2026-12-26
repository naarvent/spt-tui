"""Open a URL in the user's browser — one helper for everything that needs it
(librespot's first-time authorisation, Spotify's
OAuth link).

Order: the configured ``open_command`` / ``SPT_OPEN_COMMAND`` if it is on PATH,
started detached; when none is set, the platform's own (``abrir`` — which hands
the URL to the compositor — or ``xdg-open`` on Linux, ``open`` on macOS, none on
Windows: see platform_support); otherwise Python's ``webbrowser`` as a last resort. Failure raises
``OpenURLError`` with a message the status line can show — never silent.

Programs are looked up in PATH and in the usual folders (``~/.local/bin``,
``/usr/bin``…: platform_support.which_ext) and started by absolute path with
those folders on the child's PATH, so a minimal PATH (a launcher, a service)
still opens the browser (D-3). On Linux with no graphical session (no DISPLAY /
WAYLAND_DISPLAY: SSH, a console) and no ``open_command`` set, nothing is
started: ``webbrowser`` would pick a text browser that takes over this terminal.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import webbrowser
from typing import Callable, List, Optional

from .. import config
from ..config import logger
from ..i18n import t as _t
from . import platform_support as plat


class OpenURLError(RuntimeError):
    pass


def _outside_path(name: str) -> bool:
    """``name`` is not on the current PATH (only in the usual folders)."""
    try:
        return shutil.which(name) is None
    except Exception:
        return True


def _cfg_str(key: str, env: str, default):
    v = os.getenv(env)
    if v is not None and v.strip():
        return v.strip()
    cfg = config.LOCAL_CFG if isinstance(config.LOCAL_CFG, dict) else {}
    val = cfg.get(key)
    return val if isinstance(val, str) and val else default


def opener_command() -> List[str]:
    # Windows: backslashes and quoted paths with spaces survive (split_command);
    # unbalanced quotes are a bad setting, not a crash (F3B-21).
    text = _cfg_str("open_command", "SPT_OPEN_COMMAND", None)
    if text is None:
        return plat.default_open_command()
    try:
        return plat.split_command(text)
    except ValueError:
        logger.warning("open_command has unbalanced quotes; using the browser")
        return []


def _child_env() -> dict:
    env = dict(os.environ)
    plat.ensure_standard_path(env)
    return env


def open_url(url: str, *, opener: Optional[List[str]] = None,
             which: Callable[[str], Optional[str]] = plat.which_ext,
             spawn: Callable = subprocess.Popen,
             fallback: Optional[Callable[[str], bool]] = webbrowser.open,
             graphical: Optional[bool] = None) -> str:
    """Open ``url``; returns how ("abrir", "browser"…). Raises OpenURLError."""
    # The URL can come from a server or a tag (a track link): only web links go
    # to the opener, and never one that the program would read as an option.
    u = str(url or "").strip()
    if u.startswith("-") or not u.lower().startswith(("https://", "http://")):
        raise OpenURLError(_t("Not a web link: {}", u[:80]))
    url = u
    if graphical is None:
        # A command the user set is trusted (it may send the link elsewhere);
        # the guess is only for the platform's own opener / webbrowser.
        explicit = opener is not None or _cfg_str("open_command", "SPT_OPEN_COMMAND", None) is not None
        graphical = True if explicit else plat.has_graphical_session()
    if not graphical:
        raise OpenURLError(_t("Could not open the browser: this session has no graphical display "
                              "(DISPLAY / WAYLAND_DISPLAY are not set, e.g. over SSH). "
                              "Open the link by hand on a computer with a browser."))
    cmd = list(opener) if opener is not None else opener_command()
    exe = which(cmd[0]) if cmd else None
    if cmd and exe:
        # By absolute path when the lookup found it outside PATH (D-3), with
        # those folders on the child's PATH ("#!/usr/bin/env bash" needs them).
        outside = isinstance(exe, str) and os.path.isabs(exe) and not os.path.isabs(cmd[0]) \
            and _outside_path(cmd[0])
        argv = ([exe] if outside else [cmd[0]]) + cmd[1:]
        try:
            # Detached: the opener must neither block us nor die with us.
            kw = dict(stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                      stderr=subprocess.DEVNULL, start_new_session=True)
            if outside:
                kw["env"] = _child_env()
            spawn(argv + [url], **kw)
            return cmd[0]
        except Exception as exc:
            first = _t("'{}' failed ({})", cmd[0], type(exc).__name__)
    elif cmd:
        first = _t("'{}' not found (set open_command / SPT_OPEN_COMMAND)", cmd[0])
    elif plat.is_windows() or plat.is_macos():
        first = _t("no program to open links is set (open_command / SPT_OPEN_COMMAND)")
    else:
        first = _t("no program to open links is set and none was found (abrir, xdg-open, gio, "
                   "your default browser's .desktop file); install xdg-utils or set open_command / "
                   "SPT_OPEN_COMMAND, e.g. zen-browser")
    if fallback is not None:
        try:
            if fallback(url):
                return "browser"
        except Exception:
            pass
    raise OpenURLError(_t("Could not open the browser: {}, and no fallback browser worked.", first))
