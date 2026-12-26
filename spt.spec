# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller build for SPT-TUI.

onedir (a folder, not onefile): faster startup, no per-launch unpack, and it
gives a natural place for librespot.exe to sit beside spt.exe — which is where
`LocalPlayer.binary_path()` looks first in a frozen build.

Build locally:   pyinstaller spt.spec
Output:          dist/spt/spt.exe  (+ its dependencies)

The release workflow copies librespot.exe, mpv.exe and yt-dlp.exe into dist/spt/
before packaging (run_spt.py puts that folder on PATH for the frozen app).
"""

import sys

from PyInstaller.utils.hooks import collect_all, collect_submodules

datas = []
binaries = []
hiddenimports = []

# Textual ships CSS/theme resources and pyfiglet ships .flf fonts as package
# data; a naive freeze drops them and the UI (or the welcome banner) breaks at
# runtime. collect_all pulls their data files, binaries and submodules.
#
# keyring picks its backend (Windows Credential Locker) through package entry
# points, which need the package metadata bundled.
#
# NOT frozen in (2026-12-02): ytmusicapi and yt_dlp. They are third-party tools
# whose use may break YouTube's terms; the user installs them (Settings fetches
# them from their own upstream into the data folder) after accepting a notice in
# the app (spt_tui/privacy/consent.py). `excludes` below keeps them out even when the
# build env has them installed.
import importlib.util

# keyring is a core dependency on Windows and macOS only (pyproject markers);
# on Linux it comes with the subsonic extra, so a Linux build without it is
# still valid (secret-tool / the private file are used instead).
_required = ["textual", "pyfiglet"]
if sys.platform.startswith("win") or sys.platform == "darwin" or importlib.util.find_spec("keyring"):
    _required.append("keyring")
for _pkg in _required:
    _d, _b, _h = collect_all(_pkg)
    datas += _d
    binaries += _b
    hiddenimports += _h
# textual-image picks its renderer (kitty / sixel / half blocks) and the
# terminal probe (_posix / _win32 / _tmux) at import time.
hiddenimports += collect_submodules("textual_image", filter=lambda n: ".demo" not in n)

# Windows media controls (spt_tui/integrations/smtc_server.py): pywinrt is a namespace package
# whose pieces are native extensions imported lazily; collect them all.
if sys.platform.startswith("win"):
    _d, _b, _h = collect_all("winrt")
    datas += _d
    binaries += _b
    hiddenimports += _h
    hiddenimports += ["spt_tui.integrations.smtc_server"]

# keyring backends, per OS (the entry points are bundled by collect_all, but the
# backend modules are imported by name).
if sys.platform.startswith("win"):
    hiddenimports += ["keyring.backends.Windows", "win32ctypes.pywin32.win32cred",
                      "win32ctypes.pywin32.pywintypes"]
elif sys.platform == "darwin":
    hiddenimports += ["keyring.backends.macOS"]
elif "keyring" in _required:
    hiddenimports += ["keyring.backends.SecretService", "keyring.backends.kwallet"]
# Linux media keys (spt_tui/integrations/mpris_server.py): jeepney, imported inside functions.
if sys.platform.startswith("linux") and importlib.util.find_spec("jeepney"):
    hiddenimports += collect_submodules("jeepney")
# Our own package plus libraries imported indirectly.
hiddenimports += ["spt_tui", "spt_tui.app", "spotipy", "rich", "requests"]
# Providers are imported by name at runtime (spt_tui.providers.provider_class),
# so the analyser cannot see them.
hiddenimports += ["spt_tui.providers.spotify", "spt_tui.providers.subsonic",
                  "spt_tui.providers.ytmusic", "spt_tui.providers.local_files"]
# Modules only imported inside functions (update check at start, Settings >
# Updates & privacy, the update card, "delete my data"). PyInstaller does see
# function-level imports, but they are listed so a refactor to a lazy
# importlib call cannot silently drop them; and every spt_tui module is
# collected anyway (a missing one only shows up when that screen is opened).
hiddenimports += ["spt_tui.system.update_check", "spt_tui.privacy.privacy",
                  "spt_tui.app.update_screen", "spt_tui.app.updates_privacy",
                  "spt_tui.system.platform_support", "spt_tui.system.terminal_caps",
                  "spt_tui.app.card_style", "spt_tui.app.card_nav",
                  "spt_tui.app.multi_add", "spt_tui.youtube.ytdlp_update",
                  "spt_tui.privacy.secret_store", "spt_tui.i18n_es"]
hiddenimports += collect_submodules(
    "spt_tui", filter=lambda name: not name.endswith(("smtc_server", "macos_nowplaying"))
    or (name.endswith("smtc_server") and sys.platform.startswith("win"))
    or (name.endswith("macos_nowplaying") and sys.platform == "darwin"))

# macOS (only if someone builds there; the release workflow builds Windows):
# Now Playing runs as a `python -m` helper, which a frozen build cannot start
# (macos_nowplaying returns False there and the app goes on without it), so
# pyobjc is not needed in the bundle.

a = Analysis(
    # A launcher, not spt_tui/__main__.py directly: PyInstaller runs the entry
    # as top-level __main__ with no parent package, which would break that
    # module's relative imports. run_spt.py imports the package normally.
    ["run_spt.py"],
    pathex=[],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["tkinter", "test", "unittest", "yt_dlp", "ytmusicapi"],
    noarchive=False,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="spt",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=True,          # the TUI needs a console window
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="spt",
)
