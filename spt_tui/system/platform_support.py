"""What differs between Linux, macOS and Windows, in one place.

Every helper takes the platform (``sys.platform`` style) and, where it reads the
environment or looks for programs, the environment / ``which`` as optional
arguments, so the tests can ask "what would happen on Windows / macOS" from a
Linux run. Nothing here raises: an unknown answer is a safe default.

What each system gets (the rest of the app asks these helpers):

* opening a URL: ``abrir`` or ``xdg-open`` on Linux, ``open`` on macOS, the
  ``webbrowser`` module (``os.startfile``) on Windows;
* system media controls: MPRIS over D-Bus on Linux, SMTC on Windows, Now
  Playing (MediaPlayer framework through PyObjC, in a helper process) on macOS;
* the data folder: ~/Documents/... on Linux/Windows, ~/Library/Application
  Support/spt-tui on macOS for new installs (data_dir / log_dir);
* the keyring: ``secret-tool`` or the ``keyring`` package on Linux, the
  ``keyring`` package (Keychain / Credential Manager) on macOS and Windows
  (a core dependency there since there is no ``secret-tool``);
* processes: ``pid_alive`` never sends a signal (``os.kill(pid, 0)`` kills on
  Windows);
* config folders (cava's): ``$XDG_CONFIG_HOME`` or ``~/.config``, ``%APPDATA%``
  on Windows;
* the default music folder: the XDG one on Linux (``~/Música`` in Spanish),
  ``~/Music`` elsewhere.
"""

from __future__ import annotations

import os
import re
import shlex
import shutil
import sys
from typing import Callable, List, Mapping, Optional

Which = Callable[[str], Optional[str]]


def system(platform: Optional[str] = None) -> str:
    """'linux', 'macos', 'windows' or 'other' (BSDs and the like: treated as Linux-ish)."""
    p = (platform if platform is not None else sys.platform) or ""
    if p.startswith("linux"):
        return "linux"
    if p == "darwin":
        return "macos"
    if p.startswith(("win", "cygwin", "msys")):
        return "windows"
    return "other"


def is_linux(platform: Optional[str] = None) -> bool:
    return system(platform) == "linux"


def is_macos(platform: Optional[str] = None) -> bool:
    return system(platform) == "macos"


def is_windows(platform: Optional[str] = None) -> bool:
    return system(platform) == "windows"


# --------------------------------------------------------------- typed paths
def clean_path_input(text: str, platform: Optional[str] = None) -> str:
    """A folder or file path as the user typed / pasted / dropped it, made usable.

    Terminals and file managers hand over paths in several shapes, and a folder
    with an apostrophe (``someone's music``) broke the naive handling:

    * ``'/x/someone'\\''s music'`` (shell-quoted, what ``ls``/copy-as-path give)
      and ``/x/someone\\'s\\ music`` (backslash-escaped): undone with shlex
      on Linux/macOS; on Windows backslashes are separators, never escapes;
    * ``"…"`` or ``'…'`` around the whole path: the outer quotes go;
    * ``file:///x/someone%27s%20music`` (drag and drop): URL-decoded.

    A plain path (``/x/someone's music``) is returned as it is (``~`` expanded).
    Never raises."""
    s = str(text or "").strip()
    if not s:
        return ""
    win = is_windows(platform)
    if not win and (s[0] in "'\"" or "\\" in s):
        try:
            toks = shlex.split(s)
        except ValueError:
            toks = []
        if len(toks) == 1:
            s = toks[0]
    if len(s) >= 2 and s[0] == s[-1] and s[0] in "'\"":
        s = s[1:-1]
    if s.lower().startswith("file://"):
        from urllib.parse import unquote, urlparse
        if win:
            from urllib.request import url2pathname
            s = url2pathname(urlparse(s).path)
        else:
            s = unquote(urlparse(s).path)
    return os.path.expanduser(s)


def split_path_list(text: str, platform: Optional[str] = None) -> List[str]:
    """Several folders in one field, separated by the platform's path separator
    (``:`` on Linux/macOS, ``;`` on Windows), each cleaned by clean_path_input.
    A single quoted / dropped path is one entry even if it holds the separator
    (``file:///…`` has a ``:``)."""
    s = str(text or "").strip()
    if not s:
        return []
    sep = ";" if is_windows(platform) else ":"
    one = clean_path_input(s, platform)
    if sep not in s or os.path.isdir(one) or s.lower().startswith("file://"):
        return [one] if one else []
    parts: List[str] = []
    for tok in s.split(sep):
        # Re-join a "file" scheme cut at its own ":" (file:///a:/b).
        if parts and parts[-1].strip().lower() in ("file", "'file", '"file') and tok.startswith("//"):
            parts[-1] = parts[-1] + sep + tok
        else:
            parts.append(tok)
    out = [clean_path_input(p, platform) for p in parts if p.strip()]
    return [p for p in out if p]


# --------------------------------------------------------------- commands
def split_command(text: str, platform: Optional[str] = None) -> List[str]:
    """Split a command line the user wrote (``open_command``…). On Windows
    ``posix=False`` keeps the backslashes of ``C:\\Program Files\\x.exe``, but it
    also kept the quotes around it, so ``"C:\\Program Files\\x.exe"`` was never
    found: they are removed here. Raises ValueError on unbalanced quotes."""
    if not is_windows(platform):
        return shlex.split(text)
    out = []
    for tok in shlex.split(text, posix=False):
        if len(tok) >= 2 and tok[0] == tok[-1] and tok[0] in ("'", '"'):
            tok = tok[1:-1]
        out.append(tok)
    return out


# ------------------------------------------------------- programs and session
def standard_bin_dirs(platform: Optional[str] = None, home: Optional[str] = None) -> List[str]:
    """Where programs usually live although a minimal PATH (a launcher, a
    service, ``env -i``, a desktop file) leaves them out. The first start on
    a user's PC did not find ``abrir`` (~/.local/bin), ``xdg-open`` nor
    ``secret-tool`` (/usr/bin): no browser and the client secret in clear
    text (D-3). Nothing on Windows (programs are found through the registry)."""
    sysname = system(platform)
    if sysname == "windows":
        return []
    h = home if home is not None else os.path.expanduser("~")
    dirs = [os.path.join(h, ".local", "bin")]
    if sysname == "macos":
        dirs += ["/opt/homebrew/bin", "/usr/local/bin", "/usr/bin", "/bin", "/opt/local/bin"]
    else:
        dirs += ["/usr/local/bin", "/usr/bin", "/bin", "/usr/local/sbin", "/usr/sbin", "/sbin",
                 "/snap/bin", os.path.join(h, ".local", "share", "flatpak", "exports", "bin"),
                 "/var/lib/flatpak/exports/bin"]
    return dirs


def which_ext(name: str, which: Optional[Callable[..., Optional[str]]] = None,
              platform: Optional[str] = None) -> Optional[str]:
    """``shutil.which`` that also looks in ``standard_bin_dirs`` (absolute path
    back, so it runs even with that minimal PATH)."""
    if which is None:
        which = shutil.which                # looked up now: a test may patch it
    try:
        hit = which(name)
    except Exception:
        hit = None
    if hit or os.path.isabs(name):
        return hit
    extra = os.pathsep.join(standard_bin_dirs(platform))
    if not extra:
        return None
    try:
        return which(name, path=extra)
    except TypeError:                       # an injected which without path=
        return None
    except Exception:
        return None


def ensure_standard_path(environ: Optional[dict] = None, platform: Optional[str] = None,
                         isdir: Callable[[str], bool] = os.path.isdir) -> List[str]:
    """Append to ``PATH`` the ``standard_bin_dirs`` that exist and are missing
    (at the end: what the user put first still wins). Children (mpv, yt-dlp,
    the opener, secret-tool, ``#!/usr/bin/env bash`` scripts) then work with a
    minimal PATH too. Returns the folders added (for the log)."""
    env = os.environ if environ is None else environ
    sep = os.pathsep
    cur = [d for d in (env.get("PATH") or "").split(sep) if d]
    norm = {os.path.normpath(d) for d in cur}
    added = [d for d in standard_bin_dirs(platform) if os.path.normpath(d) not in norm and isdir(d)]
    if added:
        env["PATH"] = sep.join(cur + added)
    return added


def ensure_session_bus(environ: Optional[dict] = None, platform: Optional[str] = None,
                       exists: Callable[[str], bool] = os.path.exists,
                       uid: Optional[int] = None) -> Optional[str]:
    """Linux: set ``DBUS_SESSION_BUS_ADDRESS`` from the usual socket
    ($XDG_RUNTIME_DIR/bus or /run/user/<uid>/bus) when a stripped environment
    lost it; the keyring (Secret Service) and MPRIS need it. Returns the
    address set, or None (already set, not Linux, no socket)."""
    env = os.environ if environ is None else environ
    if system(platform) not in ("linux", "other") or env.get("DBUS_SESSION_BUS_ADDRESS"):
        return None
    if uid is None:
        getuid = getattr(os, "getuid", None)
        uid = getuid() if callable(getuid) else None
    candidates = []
    if env.get("XDG_RUNTIME_DIR"):
        candidates.append(os.path.join(env["XDG_RUNTIME_DIR"], "bus"))
    if uid is not None:
        candidates.append(f"/run/user/{uid}/bus")
    for sock in candidates:
        if exists(sock):
            addr = f"unix:path={sock}"
            env["DBUS_SESSION_BUS_ADDRESS"] = addr
            return addr
    return None


def has_graphical_session(environ: Optional[Mapping[str, str]] = None,
                          platform: Optional[str] = None) -> bool:
    """Linux/BSD: a browser can only open with DISPLAY or WAYLAND_DISPLAY (an
    SSH or console session has neither). WSL hands links to Windows, so it
    counts as graphical. macOS / Windows: always True."""
    if system(platform) not in ("linux", "other"):
        return True
    env = os.environ if environ is None else environ
    if env.get("DISPLAY") or env.get("WAYLAND_DISPLAY") or env.get("WSL_DISTRO_NAME") or env.get("WSL_INTEROP"):
        return True
    # A compositor that can still be asked (abrir goes through hyprctl), or a
    # graphical login whose display variable got lost on the way.
    if env.get("HYPRLAND_INSTANCE_SIGNATURE") or (env.get("XDG_SESSION_TYPE") or "").lower() in ("wayland", "x11"):
        return True
    return False


# The default web browser through its .desktop file, for when neither abrir
# nor xdg-open is there (e.g. Zen Browser: zen.desktop, binary
# /opt/zen-browser-bin/zen-bin).
KNOWN_BROWSERS = ("zen-browser", "zen", "/opt/zen-browser-bin/zen-bin", "/opt/zen-browser/zen",
                  "firefox", "librewolf", "chromium", "google-chrome-stable", "google-chrome",
                  "brave", "brave-browser", "vivaldi-stable", "microsoft-edge-stable", "epiphany")


def _desktop_dirs(env: Mapping[str, str], home: str) -> List[str]:
    data_home = env.get("XDG_DATA_HOME") or os.path.join(home, ".local", "share")
    data_dirs = (env.get("XDG_DATA_DIRS") or "/usr/local/share:/usr/share").split(":")
    return [os.path.join(d, "applications") for d in [data_home] + [d for d in data_dirs if d]] + \
        ["/var/lib/flatpak/exports/share/applications",
         os.path.join(home, ".local", "share", "flatpak", "exports", "share", "applications")]


def default_browser_desktop(environ: Optional[Mapping[str, str]] = None, home: Optional[str] = None,
                            read: Optional[Callable[[str], str]] = None) -> Optional[str]:
    """The desktop id ("zen.desktop") set for https links in mimeapps.list
    (the file ``xdg-settings`` / ``xdg-mime`` write), else the first one that
    handles https in mimeinfo.cache; None when there is none."""
    env = os.environ if environ is None else environ
    h = home if home is not None else os.path.expanduser("~")

    def _read(path: str) -> str:
        with open(path, "r", encoding="utf-8", errors="replace") as fh:
            return fh.read(200_000)
    rd = read or _read
    cfg_home = env.get("XDG_CONFIG_HOME") or os.path.join(h, ".config")
    cfg_dirs = (env.get("XDG_CONFIG_DIRS") or "/etc/xdg").split(":")
    # The desktop-specific list first ("hyprland-mimeapps.list"), as xdg-mime does.
    desktops = [d.strip().lower() for d in (env.get("XDG_CURRENT_DESKTOP") or "").split(":") if d.strip()]
    names = [f"{d}-mimeapps.list" for d in desktops] + ["mimeapps.list"]
    dirs = [cfg_home] + [d for d in cfg_dirs if d] + _desktop_dirs(env, h)
    files = [(os.path.join(d, n), "[Default Applications]") for d in dirs for n in names]
    # No default set (a user's PC): xdg-mime then takes any app that says it
    # handles https, from the cache update-desktop-database writes.
    files += [(os.path.join(d, "mimeinfo.cache"), "[MIME Cache]") for d in _desktop_dirs(env, h)]
    for path, want in files:
        try:
            text = rd(path)
        except OSError:
            continue
        section = ""
        for line in text.splitlines():
            line = line.strip()
            if line.startswith("["):
                section = line
                continue
            if section != want or "=" not in line:
                continue
            key, _, val = line.partition("=")
            if key.strip() in ("x-scheme-handler/https", "x-scheme-handler/http"):
                first = next((v.strip() for v in val.split(";") if v.strip()), "")
                if first.endswith(".desktop"):
                    return first
    return None


def desktop_exec(desktop_id: str, environ: Optional[Mapping[str, str]] = None, home: Optional[str] = None,
                 read: Optional[Callable[[str], str]] = None) -> List[str]:
    """The program of a .desktop file's main Exec line, without its field
    codes (%u, %U…). [] when not found."""
    env = os.environ if environ is None else environ
    h = home if home is not None else os.path.expanduser("~")

    def _read(path: str) -> str:
        with open(path, "r", encoding="utf-8", errors="replace") as fh:
            return fh.read(200_000)
    rd = read or _read
    if not desktop_id or "/" in desktop_id or "\\" in desktop_id:
        return []
    for d in _desktop_dirs(env, h):
        try:
            text = rd(os.path.join(d, desktop_id))
        except OSError:
            continue
        section = ""
        for line in text.splitlines():
            line = line.strip()
            if line.startswith("["):
                section = line
                continue
            if section == "[Desktop Entry]" and line.startswith("Exec="):
                try:
                    parts = shlex.split(line[5:])
                except ValueError:
                    return []
                # Field codes (%u…) and flatpak's file-forwarding markers (@@u, @@) go.
                return [p for p in parts if not re.fullmatch(r"%[a-zA-Z]|@@[a-zA-Z]?", p)]
        return []
    return []


def default_open_command(platform: Optional[str] = None, which: Which = which_ext,
                         environ: Optional[Mapping[str, str]] = None,
                         read: Optional[Callable[[str], str]] = None) -> List[str]:
    """The program that opens a URL when the user set none; [] = use the
    ``webbrowser`` module (Windows: it calls ``os.startfile``, the right thing).

    Linux order: ``abrir`` (hands the URL to the compositor on desktops that have it),
    ``xdg-open``, ``gio open``, the default browser from mimeapps.list (its
    .desktop Exec, or ``gtk-launch <id>``), then a known browser binary. Each
    is looked up with ``which`` (by default also in the usual folders, so a
    minimal PATH still finds them)."""
    sysname = system(platform)
    if sysname == "macos":
        return ["open"]
    if sysname == "windows":
        return []
    for name in ("abrir", "xdg-open"):
        if which(name):
            return [name]
    if which("gio"):
        return ["gio", "open"]
    desk = None
    try:
        desk = default_browser_desktop(environ, read=read)
    except Exception:
        desk = None
    if desk:
        cmd = desktop_exec(desk, environ, read=read)
        if cmd and which(cmd[0]):
            return cmd
        if which("gtk-launch"):
            return ["gtk-launch", desk[:-len(".desktop")]]
    for name in KNOWN_BROWSERS:
        if which(name):
            return [name]
    return []


def pid_alive(pid: int, platform: Optional[str] = None) -> Optional[bool]:
    """True / False when known, None when it cannot be told. Never signals
    anything: on Windows ``os.kill(pid, 0)`` does not probe, it TERMINATES the
    process (TerminateProcess with exit code 0)."""
    try:
        pid = int(pid)
    except (TypeError, ValueError):
        return None
    if pid <= 0:
        return None
    if is_windows(platform):
        if not sys.platform.startswith("win"):
            return None                     # simulated Windows in a test: unknown
        try:
            import ctypes
            k32 = ctypes.windll.kernel32    # type: ignore[attr-defined]
            h = k32.OpenProcess(0x1000, False, pid)      # PROCESS_QUERY_LIMITED_INFORMATION
            if not h:
                return False
            try:
                code = ctypes.c_ulong()
                if not k32.GetExitCodeProcess(h, ctypes.byref(code)):
                    return None
                return code.value == 259                 # STILL_ACTIVE
            finally:
                k32.CloseHandle(h)
        except Exception:
            return None
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True                         # alive, owned by someone else
    except OSError:
        return None


# --------------------------------------------------------------- folders
def config_home(platform: Optional[str] = None, env: Optional[Mapping[str, str]] = None) -> str:
    """Where programs keep their config: ``%APPDATA%`` on Windows,
    ``$XDG_CONFIG_HOME`` (if absolute) or ``~/.config`` elsewhere (macOS
    command-line tools such as cava use ``~/.config`` too)."""
    env = os.environ if env is None else env
    home = os.path.expanduser("~")
    if is_windows(platform):
        v = env.get("APPDATA") or ""
        return v if v else os.path.join(home, "AppData", "Roaming")
    v = env.get("XDG_CONFIG_HOME") or ""
    if v and os.path.isabs(v):
        return v
    return os.path.join(home, ".config")


def cava_user_config(platform: Optional[str] = None, env: Optional[Mapping[str, str]] = None) -> str:
    return os.path.join(config_home(platform, env), "cava", "config")


_USER_DIR_LINE = re.compile(r'^\s*XDG_MUSIC_DIR\s*=\s*"(.*)"\s*$')


def default_music_dir(platform: Optional[str] = None, env: Optional[Mapping[str, str]] = None,
                      isdir: Callable[[str], bool] = os.path.isdir) -> str:
    """``~/Music``, except on Linux when ``user-dirs.dirs`` names another existing
    folder (a Spanish desktop has ``~/Música``). Never raises."""
    home = os.path.expanduser("~")
    fallback = os.path.join(home, "Music")
    if not is_linux(platform):
        return fallback
    try:
        path = os.path.join(config_home(platform, env), "user-dirs.dirs")
        with open(path, "r", encoding="utf-8", errors="replace") as fh:
            for line in fh:
                m = _USER_DIR_LINE.match(line)
                if not m:
                    continue
                v = m.group(1).replace("$HOME", home)
                v = os.path.expanduser(v)
                # "$HOME/" alone means "disabled" for xdg-user-dirs.
                if os.path.isabs(v) and os.path.normpath(v) != os.path.normpath(home) and isdir(v):
                    return v
    except OSError:
        pass
    return fallback


# The app is called spt-tui since 2026-12-02 (the old name used Spotify's trademark).
MAC_APP_NAME = "spt-tui"
LINUX_APP_NAME = "spt-tui"
WINDOWS_APP_NAME = "spt-tui"
# The standard folders of the 1.1 development builds, under the old name: still used when they
# hold data and the new one does not (nothing is moved automatically).
PREVIOUS_APP_NAMES = {"macos": "Spotify-TUI", "windows": "Spotify-TUI", "linux": "spotify-tui"}


def standard_data_dir(platform: Optional[str] = None, env: Optional[Mapping[str, str]] = None,
                      app_name: Optional[str] = None) -> str:
    """The system's own place for an app's data, for new installs:

    * Linux / BSD: ``$XDG_DATA_HOME/spt-tui`` (``~/.local/share/spt-tui`` when it is
      unset or not absolute, as the XDG Base Directory spec says).
    * Windows: ``%LOCALAPPDATA%\\spt-tui`` (not roamed and never under a OneDrive-redirected
      Documents; ``~\\AppData\\Local`` when the variable is missing).
    * macOS: ``~/Library/Application Support/spt-tui``.

    ``app_name`` replaces the folder name (``previous_standard_data_dir``).

    Sources: freedesktop.org "XDG Base Directory Specification"; Microsoft "KNOWNFOLDERID"
    (FOLDERID_LocalAppData); Apple "File System Programming Guide — macOS Library Directory Details"."""
    env = os.environ if env is None else env
    home = os.path.expanduser("~")
    sysname = system(platform)
    if sysname == "macos":
        return os.path.join(home, "Library", "Application Support", app_name or MAC_APP_NAME)
    if sysname == "windows":
        import ntpath
        base = env.get("LOCALAPPDATA") or ""
        if not ntpath.isabs(base):
            base = os.path.join(home, "AppData", "Local")
        return os.path.join(base, app_name or WINDOWS_APP_NAME)
    base = env.get("XDG_DATA_HOME") or ""
    if not os.path.isabs(base):
        base = os.path.join(home, ".local", "share")
    return os.path.join(base, app_name or LINUX_APP_NAME)


def previous_standard_data_dir(platform: Optional[str] = None, env: Optional[Mapping[str, str]] = None) -> str:
    """``standard_data_dir`` under the app's old name (``~/.local/share/spotify-tui``...)."""
    sysname = system(platform)
    return standard_data_dir(platform, env, PREVIOUS_APP_NAMES.get(sysname, PREVIOUS_APP_NAMES["linux"]))


def data_dir(platform: Optional[str] = None, env: Optional[Mapping[str, str]] = None,
             isdir: Callable[[str], bool] = os.path.isdir) -> str:
    """The app's data folder (token, config, caches, library, log).

    Order: ``SPT_TUI_CACHE_DIR`` > the system's standard folder (``standard_data_dir``) > the
    standard folder under the old name (``previous_standard_data_dir``) when only that one holds
    data. Nothing is moved automatically; to move it, quit spt and ``mv`` it yourself. If both
    exist, the one WITH data wins (``_has_data``), so a finished move is never undone by an empty
    leftover folder. ``isdir`` is kept for callers and tests that pass it.
    Sources: see ``standard_data_dir``."""
    env = os.environ if env is None else env
    v = env.get("SPT_TUI_CACHE_DIR") or ""
    if v:
        return v
    std = standard_data_dir(platform, env)
    prev = previous_standard_data_dir(platform, env)
    if prev != std and not _has_data(std) and _has_data(prev):
        return prev
    return std


_DATA_MARKERS = ("spt_config.json", ".cache_spotify_token")


def _has_data(folder: str) -> bool:
    """Whether ``folder`` holds this app's settings or sign-in (never raises)."""
    try:
        return any(os.path.exists(os.path.join(folder, m)) for m in _DATA_MARKERS)
    except OSError:
        return False


def log_dir(data: str, platform: Optional[str] = None) -> str:
    """Where the log goes: ``~/Library/Logs/spt-tui`` on macOS when the data
    folder is the Library one (Console.app shows that folder); else the data folder."""
    if is_macos(platform):
        home = os.path.expanduser("~")
        for name in (MAC_APP_NAME, PREVIOUS_APP_NAMES["macos"]):
            if os.path.normpath(data) == os.path.join(home, "Library", "Application Support", name):
                return os.path.join(home, "Library", "Logs", name)
    return data


def install_hint(program: str, platform: Optional[str] = None) -> str:
    """A typical install command for an external program (mpv, cava, ffmpeg,
    librespot, yt-dlp) on this system: Homebrew on macOS, Scoop on Windows."""
    sysname = system(platform)
    if sysname == "macos":
        return f"brew install {program}"
    if program == "librespot":
        # Neither Scoop nor Debian / Ubuntu / Fedora package it; --locked: without it the build breaks.
        if sysname != "windows":
            for tool, cmd in (("pacman", "sudo pacman -S librespot"), ("apk", "sudo apk add librespot"),
                              ("nix", "nix profile install nixpkgs#librespot")):
                if shutil.which(tool):
                    return cmd
        return "cargo install librespot --locked"
    if sysname == "windows":
        if program == "cava":
            return "the Windows build from github.com/karlstav/cava/releases"
        return f"scoop install {program}"
    return f"sudo pacman -S {program}  /  sudo apt install {program}"


def modifier_label(mod: str, platform: Optional[str] = None) -> str:
    """How a key modifier is called on this system: macOS keyboards say Option
    for Alt (Cmd never reaches a terminal program: the terminal keeps it)."""
    m = (mod or "").lower()
    if is_macos(platform) and m in ("alt", "meta"):
        return "Option"
    return m.capitalize()


def option_key_hint(platform: Optional[str] = None) -> str:
    """macOS: Option only works as Alt when the terminal sends it as Meta / Esc+
    (Terminal.app: Settings > Profiles > Keyboard > "Use Option as Meta key";
    iTerm2: Profiles > Keys > Left Option key: Esc+). "" elsewhere."""
    if not is_macos(platform):
        return ""
    return ("Terminal.app: Settings > Profiles > Keyboard > Use Option as Meta key; "
            "iTerm2: Profiles > Keys > Left Option key = Esc+")


def cava_audio_hint(platform: Optional[str] = None) -> str:
    """macOS has no loopback of what plays: cava (portaudio) listens to an input
    device, the microphone by default. A virtual device such as BlackHole fixes
    it. Sources: cava README (karlstav/cava, macOS: portaudio), BlackHole README
    (ExistentialAudio/BlackHole, Multi-Output Device). "" elsewhere."""
    if not is_macos(platform):
        return ""
    return ("brew install blackhole-2ch; in Audio MIDI Setup make a Multi-Output Device with your "
            "speakers + BlackHole 2ch and use it as output; then in ~/.config/cava/config set "
            "[input] method = portaudio and source = \"BlackHole 2ch\"")


# --------------------------------------------------------------- features
def media_controls(platform: Optional[str] = None) -> Optional[str]:
    """'mpris' (Linux, BSDs), 'smtc' (Windows), 'nowplaying' (macOS) or None."""
    sysname = system(platform)
    if sysname == "windows":
        return "smtc"
    if sysname == "macos":
        return "nowplaying"
    if sysname in ("linux", "other"):
        return "mpris"                      # BSDs have D-Bus too
    return None


def keyring_store_hint(account: str, platform: Optional[str] = None,
                       which: Which = shutil.which) -> str:
    """The command that stores a secret by hand for ``account`` (it asks for the
    value): ``secret-tool`` on Linux when installed, else the ``keyring``
    package's own command line run by this same Python (so it is the copy the
    app has: pipx / venv), which writes to the Keychain on macOS and the
    Credential Manager on Windows. "" when there is no such command (the
    Windows installer build has no Python to run it with)."""
    if is_linux(platform) and which("secret-tool"):
        return f"secret-tool store --label='SPT-TUI ({account})' service spt-tui username {account}"
    if getattr(sys, "frozen", False) or not sys.executable:
        return ""
    exe = sys.executable
    if " " in exe:
        exe = f'"{exe}"'
    return f"{exe} -m keyring set spt-tui {account}"
