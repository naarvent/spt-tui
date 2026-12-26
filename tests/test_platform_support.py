"""Fase 5 (macOS / Windows): spt_tui/system/platform_support.py and the places that use it.

No real macOS or Windows here: every helper takes the platform (sys.platform
style) and the environment / ``which`` as arguments, and the callers are run
with those helpers patched. Nothing touches the real keyring, browser or D-Bus.

Run standalone:  python tests/test_platform_support.py
"""
import _isolate  # noqa: F401  (private data dir; before any spt_tui import)
import os, sys, tempfile, subprocess, traceback

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from spt_tui.system import platform_support as plat

RESULTS = []
def check(name, cond, detail=""):
    RESULTS.append((name, bool(cond), detail))
    print(("PASS" if cond else "FAIL"), "-", name, (("  :: " + detail) if detail and not cond else ""))

HOME = os.path.expanduser("~")


def test_system():
    check("linux", plat.system("linux") == "linux" and plat.is_linux("linux"))
    check("macos", plat.system("darwin") == "macos" and plat.is_macos("darwin"))
    check("windows", plat.system("win32") == "windows" and plat.is_windows("win32") and plat.is_windows("cygwin"))
    check("other (freebsd)", plat.system("freebsd14") == "other")
    check("default is this machine", plat.system() == plat.system(sys.platform))


def test_split_command():
    check("posix split", plat.split_command("my-open --new-tab", "linux") == ["my-open", "--new-tab"])
    got = plat.split_command(r'"C:\Program Files\Fx\firefox.exe" -new-tab', "win32")
    check("windows: quoted path with spaces, quotes removed, backslashes kept",
          got == [r"C:\Program Files\Fx\firefox.exe", "-new-tab"], repr(got))
    got = plat.split_command(r"C:\tools\open.exe", "win32")
    check("windows: bare path keeps backslashes", got == [r"C:\tools\open.exe"], repr(got))
    try:
        plat.split_command('"unbalanced', "linux")
        check("unbalanced quotes raise ValueError", False)
    except ValueError:
        check("unbalanced quotes raise ValueError", True)


def test_default_open_command():
    which_all = lambda n: "/usr/bin/" + n
    check("macos -> open", plat.default_open_command("darwin", which_all) == ["open"])
    check("windows -> [] (webbrowser / os.startfile)", plat.default_open_command("win32", which_all) == [])
    check("linux with abrir -> abrir", plat.default_open_command("linux", which_all) == ["abrir"])
    only_xdg = lambda n: "/usr/bin/xdg-open" if n == "xdg-open" else None
    check("linux without abrir -> xdg-open", plat.default_open_command("linux", only_xdg) == ["xdg-open"])
    check("linux with nothing -> []", plat.default_open_command("linux", lambda n: None) == [])


def test_opener_uses_platform_default():
    from spt_tui.system import opener
    saved_env = os.environ.pop("SPT_OPEN_COMMAND", None)
    saved_def = plat.default_open_command
    try:
        plat.default_open_command = lambda *a, **k: ["open"]
        check("no setting -> the platform's opener", opener.opener_command() == ["open"])
        os.environ["SPT_OPEN_COMMAND"] = "custom --x"
        check("setting wins over the platform", opener.opener_command() == ["custom", "--x"])
        del os.environ["SPT_OPEN_COMMAND"]
        plat.default_open_command = lambda *a, **k: []
        seen = []
        how = opener.open_url("https://x.test/", which=lambda n: None, spawn=lambda *a, **k: seen.append(a),
                              fallback=lambda u: True, graphical=True)
        check("no opener (Windows) -> webbrowser fallback, nothing spawned", how == "browser" and not seen)
        try:
            opener.open_url("https://x.test/", which=lambda n: None, fallback=lambda u: False, graphical=True)
            check("no opener and no browser -> OpenURLError", False)
        except opener.OpenURLError as exc:
            check("no opener and no browser -> clear OpenURLError", "no program to open links" in str(exc)
                  and "''" not in str(exc), str(exc))
    finally:
        plat.default_open_command = saved_def
        if saved_env is not None:
            os.environ["SPT_OPEN_COMMAND"] = saved_env


def test_pid_alive():
    check("own pid alive", plat.pid_alive(os.getpid()) is True)
    p = subprocess.Popen([sys.executable, "-c", "pass"]); p.wait()
    check("reaped child is dead", plat.pid_alive(p.pid) is False)
    check("bad pid -> None", plat.pid_alive(0) is None and plat.pid_alive("x") is None)
    calls = []
    saved = os.kill
    os.kill = lambda *a: calls.append(a)
    try:
        r = plat.pid_alive(os.getpid(), "win32")
    finally:
        os.kill = saved
    check("simulated Windows: never os.kill (it would terminate the process)", calls == [] and (r is None or os.name == "nt"),
          repr((calls, r)))


def test_sweep_orphans():
    from spt_tui.players import mpv
    d = tempfile.mkdtemp(prefix="spt-sweep-")
    p = subprocess.Popen([sys.executable, "-c", "pass"]); p.wait()
    dead = os.path.join(d, f"spt-tui-mpv-{p.pid}-abc.sock")
    alive_name = os.path.join(d, f"spt-tui-mpv-{os.getppid()}-abc.sock")
    for f in (dead, alive_name):
        open(f, "w").close()
    saved_win, saved_kill = plat.is_windows, os.kill
    calls = []
    try:
        plat.is_windows = lambda *a: True
        os.kill = lambda *a: calls.append(a)
        mpv._sweep_orphan_sockets(d)
        check("simulated Windows: sweep does nothing and never os.kill",
              calls == [] and os.path.exists(dead), repr(calls))
    finally:
        plat.is_windows, os.kill = saved_win, saved_kill
    if os.name == "nt":
        return                              # Windows uses named pipes: nothing to sweep
    mpv._sweep_orphan_sockets(d)
    check("POSIX: socket of a dead spt removed", not os.path.exists(dead))
    check("POSIX: socket of a live pid kept", os.path.exists(alive_name))


def test_config_home():
    check("windows -> %APPDATA%", plat.config_home("win32", {"APPDATA": r"C:\Users\u\AppData\Roaming"})
          == r"C:\Users\u\AppData\Roaming")
    check("windows without APPDATA -> ~/AppData/Roaming",
          plat.config_home("win32", {}) == os.path.join(HOME, "AppData", "Roaming"))
    check("linux XDG_CONFIG_HOME", plat.config_home("linux", {"XDG_CONFIG_HOME": "/x/cfg"}) == "/x/cfg")
    check("relative XDG_CONFIG_HOME ignored", plat.config_home("linux", {"XDG_CONFIG_HOME": "rel"})
          == os.path.join(HOME, ".config"))
    check("macos -> ~/.config", plat.config_home("darwin", {}) == os.path.join(HOME, ".config"))
    check("cava config path", plat.cava_user_config("linux", {"XDG_CONFIG_HOME": "/x"})
          == os.path.join("/x", "cava", "config"))


def test_music_dir():
    cfg = tempfile.mkdtemp(prefix="spt-xdg-")
    music = tempfile.mkdtemp(prefix="spt-musica-")
    with open(os.path.join(cfg, "user-dirs.dirs"), "w", encoding="utf-8") as fh:
        fh.write('# comment\nXDG_DESKTOP_DIR="$HOME/Escritorio"\nXDG_MUSIC_DIR="%s"\n' % music)
    env = {"XDG_CONFIG_HOME": cfg}
    check("linux: XDG music folder when it exists", plat.default_music_dir("linux", env) == music)
    check("macos ignores user-dirs", plat.default_music_dir("darwin", env) == os.path.join(HOME, "Music"))
    check("windows -> ~/Music", plat.default_music_dir("win32", env) == os.path.join(HOME, "Music"))
    with open(os.path.join(cfg, "user-dirs.dirs"), "w", encoding="utf-8") as fh:
        fh.write('XDG_MUSIC_DIR="$HOME/no-such-folder-spt"\n')
    check("missing XDG folder -> ~/Music", plat.default_music_dir("linux", env) == os.path.join(HOME, "Music"))
    with open(os.path.join(cfg, "user-dirs.dirs"), "w", encoding="utf-8") as fh:
        fh.write('XDG_MUSIC_DIR="$HOME/"\n')
    check("'$HOME/' (disabled) -> ~/Music", plat.default_music_dir("linux", env) == os.path.join(HOME, "Music"))
    check("no user-dirs file -> ~/Music",
          plat.default_music_dir("linux", {"XDG_CONFIG_HOME": "/nonexistent-spt"}) == os.path.join(HOME, "Music"))


def test_media_controls_and_mpris_view():
    check("windows -> smtc", plat.media_controls("win32") == "smtc")
    check("linux -> mpris", plat.media_controls("linux") == "mpris")
    check("macos -> nowplaying", plat.media_controls("darwin") == "nowplaying")
    check("unknown (aix) -> mpris attempt (D-Bus may exist)", plat.media_controls("aix") == "mpris")

    from spt_tui.app.mpris_view import MprisMixin
    from spt_tui.integrations import mpris_server

    class App(MprisMixin):
        def _mpris_command(self, *a): pass

    started = []

    class FakeServer:
        def __init__(self, cb): pass
        def start(self, **kw):
            started.append(kw); return True
        def stop(self): pass

    saved = (plat.media_controls, mpris_server.MprisServer, os.environ.get("SPT_MPRIS"))
    try:
        os.environ["SPT_MPRIS"] = "on"
        mpris_server.MprisServer = FakeServer
        plat.media_controls = lambda *a: None
        app = App(); app._mpris_start()
        check("macOS: no media server, no error", getattr(app, "_mpris", None) is None and not started)
        plat.media_controls = lambda *a: "mpris"
        app = App(); app._mpris_start()
        check("Linux: the MPRIS server starts", isinstance(getattr(app, "_mpris", None), FakeServer)
              and started == [{}], repr(started))
    finally:
        plat.media_controls, mpris_server.MprisServer = saved[0], saved[1]
        if saved[2] is None:
            os.environ.pop("SPT_MPRIS", None)
        else:
            os.environ["SPT_MPRIS"] = saved[2]


def test_keyring_hint():
    yes = lambda n: "/usr/bin/" + n
    no = lambda n: None
    h = plat.keyring_store_hint("acc", "linux", yes)
    check("linux with secret-tool", h.startswith("secret-tool store") and "username acc" in h, h)
    for p in ("linux", "darwin", "win32"):
        h = plat.keyring_store_hint("acc", p, no if p == "linux" else yes)
        check(f"{p}: keyring CLI of this same Python", "-m keyring set spt-tui acc" in h
              and sys.executable in h and "secret-tool" not in h, h)
    sys.frozen = True
    try:
        check("frozen build: no command", plat.keyring_store_hint("acc", "win32", yes) == "")
        from spt_tui.lyrics import spicy_lyrics as sl
        real = plat.keyring_store_hint
        plat.keyring_store_hint = lambda acc: real(acc, "win32", yes)     # the Windows installer build
        try:
            h = sl.key_hint()
        finally:
            plat.keyring_store_hint = real
        check("spicy hint without a command still names the env var", sl.KEY_ENV in h and "keyring" not in h, h)
    finally:
        del sys.frozen


def test_ytdlp_package_managers():
    from spt_tui.youtube import ytdlp_update as yu
    cases = {
        "/opt/homebrew/cellar/yt-dlp/2025.1/bin/yt-dlp": "brew upgrade yt-dlp",
        "/home/linuxbrew/.linuxbrew/bin/yt-dlp": "brew upgrade yt-dlp",
        "c:/users/u/scoop/apps/yt-dlp/current/yt-dlp.exe": "scoop update yt-dlp",
        "c:/users/u/appdata/local/microsoft/winget/packages/yt-dlp/yt-dlp.exe": "winget upgrade yt-dlp",
        "c:/programdata/chocolatey/bin/yt-dlp.exe": "choco upgrade yt-dlp",
    }
    for path, want in cases.items():
        check(f"package manager: {want}", yu.package_manager_hint(path) == want, repr(yu.package_manager_hint(path)))
    check("/usr/bin -> system package manager", "package manager" in (yu.package_manager_hint("/usr/bin/yt-dlp") or ""))
    check("/usr/local/bin (manual copy) -> None", yu.package_manager_hint("/usr/local/bin/yt-dlp") is None)
    check("pipx -> None", yu.package_manager_hint("/home/u/.local/share/pipx/venvs/yt-dlp/bin/yt-dlp") is None)

    saved = (yu.shutil.which, yu.os.path.realpath)
    ran = []
    try:
        yu.shutil.which = lambda n: "/opt/homebrew/bin/yt-dlp" if n == "yt-dlp" else None
        yu.os.path.realpath = lambda p: ("/opt/homebrew/Cellar/yt-dlp/1/bin/yt-dlp" if "homebrew" in str(p)
                                         else saved[1](p))
        warn = yu._update_separate_cli(lambda *a, **k: ran.append(a))
        check("brew copy: nothing run, the brew command is shown",
              not ran and warn and "brew upgrade yt-dlp" in warn, repr((ran, warn)))
    finally:
        yu.shutil.which, yu.os.path.realpath = saved


def test_dependencies():
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    try:
        import tomllib
    except ImportError:
        check("pyproject readable (tomllib, Python 3.11+)", True)
        return
    with open(os.path.join(root, "pyproject.toml"), "rb") as fh:
        deps = tomllib.load(fh)["project"]["dependencies"]
    check("keyring core on macOS and Windows",
          any(d.startswith("keyring") and "darwin" in d and "win32" in d for d in deps), repr(deps))
    check("jeepney only on Linux", any(d.startswith("jeepney") and "linux" in d for d in deps))
    check("winrt only on Windows", all("win32" in d for d in deps if d.startswith("winrt")))
    check("PyObjC (MediaPlayer + Cocoa) only on macOS",
          all(any(d.startswith(n) and "sys_platform == 'darwin'" in d and "win32" not in d for d in deps)
              for n in ("pyobjc-framework-MediaPlayer", "pyobjc-framework-Cocoa")), repr(deps))
    with open(os.path.join(root, "requirements.txt"), encoding="utf-8") as fh:
        req = fh.read()
    check("requirements.txt mirrors the keyring marker", "keyring>=24; sys_platform == 'darwin'" in req)


def test_i18n():
    from spt_tui.i18n_es import ES
    for msg in ("no program to open links is set (open_command / SPT_OPEN_COMMAND)",
                "the yt-dlp program is managed by the system; update it with: {}",
                "your system's package manager (e.g. sudo pacman -Syu yt-dlp / sudo apt upgrade yt-dlp)",
                "Set {} to your key. Free key: developers.spicylyrics.org. Without it lyrics come from LRCLIB.",
                "Option keys need the terminal to send Option as Meta ({}). Cmd keys never reach the app.",
                "[b]The visualizer needs cava[/b] (not found on PATH). Install it, e.g. [b]{}[/b], and press v again.",
                "[b]Visualizer on macOS:[/b] cava listens to the microphone, not to what plays. To see the music: {}",
                "Add your key to the keyring: {}  (it asks for the key), or set {}. Free key: "
                "developers.spicylyrics.org. Without it lyrics come from LRCLIB."):
        check("es: " + msg[:40], msg in ES and ES[msg].count("{}") == msg.count("{}"))


def test_data_dirs():
    lib = os.path.join(HOME, "Library", "Application Support", "spt-tui")
    check("SPT_TUI_CACHE_DIR wins", plat.data_dir("darwin", {"SPT_TUI_CACHE_DIR": "/x"}) == "/x")
    # New installs go to the system's standard folder (the old ~/Documents folder is gone, 2026-12-03).
    xdg = os.path.join(HOME, ".local", "share", "spt-tui")
    check("linux new install -> ~/.local/share/spt-tui",
          plat.data_dir("linux", {}, isdir=lambda p: False) == xdg)
    check("linux: $XDG_DATA_HOME when absolute, ignored when relative",
          plat.data_dir("linux", {"XDG_DATA_HOME": "/xdg"}, isdir=lambda p: False) == os.path.join("/xdg", "spt-tui")
          and plat.data_dir("linux", {"XDG_DATA_HOME": "rel"}, isdir=lambda p: False) == xdg)
    check("windows new install -> %LOCALAPPDATA%\\spt-tui (not Documents / OneDrive)",
          plat.data_dir("win32", {"LOCALAPPDATA": r"C:\Users\a\AppData\Local"}, isdir=lambda p: False)
          == os.path.join(r"C:\Users\a\AppData\Local", "spt-tui"))
    check("windows without LOCALAPPDATA -> ~/AppData/Local/spt-tui",
          plat.data_dir("win32", {}, isdir=lambda p: False) == os.path.join(HOME, "AppData", "Local", "spt-tui"))
    import tempfile as _tf
    from unittest import mock as _mock
    with _tf.TemporaryDirectory() as home:
        with _mock.patch.dict(os.environ, {"HOME": home}):
            # 2026-12-03: the old folder under ~/Documents is no longer looked at at all.
            old_docs = os.path.join(home, "Documents", "old-name", "Spotify_TUI")
            os.makedirs(old_docs)
            open(os.path.join(old_docs, "spt_config.json"), "w").close()
            check("a data folder under ~/Documents is not used (standard folder only)",
                  plat.data_dir("linux", {}) == plat.standard_data_dir("linux", {}), plat.data_dir("linux", {}))
    # 2026-12-02: renamed to spt-tui; a standard folder under the old name keeps working.
    with _tf.TemporaryDirectory() as home:
        with _mock.patch.dict(os.environ, {"HOME": home}):
            std, prev = plat.standard_data_dir("linux", {}), plat.previous_standard_data_dir("linux", {})
            check("new standard folder is spt-tui, the previous one spotify-tui",
                  std.endswith(os.path.join("share", "spt-tui")) and prev.endswith(os.path.join("share", "spotify-tui")))
            check("nothing anywhere -> the new name", plat.data_dir("linux", {}) == std)
            os.makedirs(prev)
            open(os.path.join(prev, "spt_config.json"), "w").close()
            check("only the old-name folder has data -> it is used (nothing moved)", plat.data_dir("linux", {}) == prev)
            os.makedirs(std)
            open(os.path.join(std, "spt_config.json"), "w").close()
            check("both with data -> the new name", plat.data_dir("linux", {}) == std)
            check("windows previous name", plat.previous_standard_data_dir("win32", {"LOCALAPPDATA": r"C:\L"})
                  .endswith("Spotify-TUI"))
    old_lib = os.path.join(HOME, "Library", "Application Support", "Spotify-TUI")
    check("macOS log of an old-name Library install -> ~/Library/Logs/Spotify-TUI",
          plat.log_dir(old_lib, "darwin") == os.path.join(HOME, "Library", "Logs", "Spotify-TUI"))
    check("macOS new install -> ~/Library/Application Support/spt-tui",
          plat.data_dir("darwin", {}, isdir=lambda p: False) == lib)
    def denied(p): raise PermissionError("TCC")
    check("macOS never looks into Documents (TCC) -> Library, no crash", plat.data_dir("darwin", {}, isdir=denied) == lib)
    check("macOS log of a Library install -> ~/Library/Logs/spt-tui",
          plat.log_dir(lib, "darwin") == os.path.join(HOME, "Library", "Logs", "spt-tui"))
    other = os.path.join(HOME, "spt-data")
    check("macOS log of a custom data folder (SPT_TUI_CACHE_DIR) stays with the data", plat.log_dir(other, "darwin") == other)
    check("linux log with the data", plat.log_dir(other, "linux") == other)
    from spt_tui import config
    check("config uses SPT_TUI_CACHE_DIR in the tests", config.CACHE_DIR == os.environ.get("SPT_TUI_CACHE_DIR")
          and config.LOG_DIR == config.CACHE_DIR)


def test_hints_and_keys():
    check("install hint macOS", plat.install_hint("cava", "darwin") == "brew install cava")
    check("install hint Windows (mpv)", plat.install_hint("mpv", "win32") == "scoop install mpv")
    check("install hint Windows (cava)", "karlstav/cava/releases" in plat.install_hint("cava", "win32"))
    check("install hint Linux", "pacman -S cava" in plat.install_hint("cava", "linux"))
    check("Option label on macOS", plat.modifier_label("alt", "darwin") == "Option"
          and plat.modifier_label("ctrl", "darwin") == "Ctrl")
    check("Alt label elsewhere", plat.modifier_label("alt", "linux") == "Alt")
    check("option hint only on macOS", "Use Option as Meta key" in plat.option_key_hint("darwin")
          and plat.option_key_hint("linux") == "" and plat.option_key_hint("win32") == "")
    check("cava audio hint only on macOS", "BlackHole" in plat.cava_audio_hint("darwin")
          and plat.cava_audio_hint("linux") == "")
    from spt_tui.ui import keymap
    saved = plat.is_macos
    try:
        plat.is_macos = lambda *a: True
        check("display_key on macOS: Option+X", keymap.display_key("alt+x") == "Option+X", keymap.display_key("alt+x"))
        check("display_key on macOS: Ctrl unchanged", keymap.display_key("ctrl+shift+p") == "Ctrl+Shift+P")
    finally:
        plat.is_macos = saved
    try:
        plat.is_macos = lambda *a: False
        check("display_key on Linux: Alt+X", keymap.display_key("alt+x") == "Alt+X")
    finally:
        plat.is_macos = saved


def test_mpris_view_nowplaying():
    from spt_tui.app.mpris_view import MprisMixin
    from spt_tui.integrations import macos_nowplaying

    class App(MprisMixin):
        def _mpris_command(self, *a): pass

    calls = []

    class FakeNP:
        def __init__(self, cb): pass
        def start(self, **kw):
            calls.append(kw); return True
        def stop(self): calls.append("stop")

    saved = (plat.media_controls, macos_nowplaying.NowPlayingServer, os.environ.get("SPT_MPRIS"))
    try:
        os.environ["SPT_MPRIS"] = "on"
        plat.media_controls = lambda *a: "nowplaying"
        macos_nowplaying.NowPlayingServer = FakeNP
        app = App(); app._mpris_start()
        check("macOS: the Now Playing server starts without waiting", isinstance(app._mpris, FakeNP)
              and calls == [{"wait": 0}], repr(calls))
        app._mpris_stop()
        check("and stops with the app", calls[-1] == "stop" and app._mpris is None)
    finally:
        plat.media_controls, macos_nowplaying.NowPlayingServer = saved[0], saved[1]
        if saved[2] is None:
            os.environ.pop("SPT_MPRIS", None)
        else:
            os.environ["SPT_MPRIS"] = saved[2]


def test_mpv_media_keys():
    from spt_tui.players.mpv import MpvPlayer
    p = MpvPlayer(binary="/x/mpv", socket_path="/tmp/spt-test.sock", extra_args=["--input-media-keys=yes"],
                  register_atexit=False)
    saved = (plat.is_macos, plat.is_windows)
    try:
        for name, mac, win in (("macOS", True, False), ("Windows", False, True)):
            plat.is_macos, plat.is_windows = (lambda *a, v=mac: v), (lambda *a, v=win: v)
            a = p._argv("/x/mpv")
            check(f"{name}: mpv leaves the media keys to the app (user extra args still win)",
                  "--input-media-keys=no" in a
                  and a.index("--input-media-keys=no") < a.index("--input-media-keys=yes"), repr(a))
        plat.is_macos, plat.is_windows = (lambda *a: False), (lambda *a: False)
        check("Linux: mpv argv unchanged", "--input-media-keys=no" not in p._argv("/x/mpv"))
    finally:
        plat.is_macos, plat.is_windows = saved


def test_clean_path_input():
    c, sp = plat.clean_path_input, plat.split_path_list
    want = "/x/someone's projects"
    for label, typed in (("plain", want), ("shell-quoted", "'/x/someone'\\''s projects'"),
                         ("escaped", "/x/someone\\'s\\ projects"), ("double-quoted", '"' + want + '"'),
                         ("naively single-quoted", "'" + want + "'"),
                         ("file URL", "file:///x/someone%27s%20projects")):
        check(f"clean_path_input linux: {label}", c(typed, "linux") == want, repr(c(typed, "linux")))
    check("clean_path_input macOS: shell-quoted", c("'/x/someone'\\''s projects'", "darwin") == want)
    check("clean_path_input: empty", c("  ", "linux") == "" and sp("", "linux") == [])
    check("windows: backslashes are separators, never escapes",
          c(r"C:\Users\me\someone's projects", "win32") == r"C:\Users\me\someone's projects")
    check("windows: outer quotes go", c('"C:\\a b\\someone\'s"', "win32") == "C:\\a b\\someone's")
    check("split linux: two folders", sp("/a:/b's c", "linux") == ["/a", "/b's c"])
    check("split windows: ';' (a drive's ':' is not a separator)", sp(r"C:\a;D:\b's", "win32") == [r"C:\a", r"D:\b's"])
    check("split: a file:// URL is one folder", sp("file:///x/someone%27s%20projects", "linux") == [want])


ALL = [test_clean_path_input, test_system, test_split_command, test_default_open_command, test_opener_uses_platform_default,
       test_pid_alive, test_sweep_orphans, test_config_home, test_music_dir,
       test_media_controls_and_mpris_view, test_keyring_hint, test_ytdlp_package_managers,
       test_dependencies, test_i18n, test_data_dirs, test_hints_and_keys, test_mpris_view_nowplaying,
       test_mpv_media_keys]


def main():
    for fn in ALL:
        try:
            fn()
        except Exception:
            check(fn.__name__ + " (crashed)", False, traceback.format_exc())
    passed = sum(1 for _, ok, _ in RESULTS if ok)
    print("\n==== SUMMARY (platform_support) ====")
    print(f"{passed}/{len(RESULTS)} checks passed")
    for name, ok, detail in RESULTS:
        if not ok:
            print("  FAIL:", name)
    return passed == len(RESULTS)


if __name__ == "__main__":
    sys.exit(0 if main() else 1)
