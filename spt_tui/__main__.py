"""Entry point: ``python -m spt_tui`` (and the ``spt`` / ``spt-tui`` commands)."""

from __future__ import annotations

import argparse
import os
import sys

from . import __version__
from .i18n import t as _t

PROVIDERS = ("spotify", "ytmusic", "subsonic", "jellyfin", "local")
LOG_LEVELS = ("debug", "info", "warning", "error")


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="spt", description=_t("Terminal music client (Spotify, YouTube Music, Subsonic, Jellyfin, local files)."))
    p.epilog = "commands: spt now [--waybar] | next | prev | toggle | doctor | theme import FILE | backup [DIR]"
    p.add_argument("-V", "--version", action="store_true", help="print the version and exit")
    p.add_argument("-p", "--provider", choices=PROVIDERS,
                   help="music source for this run (overrides the saved one)")
    p.add_argument("--log-level", choices=LOG_LEVELS, help="log verbosity for this run (default: info)")
    p.add_argument("--paths", action="store_true",
                   help="print where the config, log and data live, and exit")
    return p


def main() -> None:
    # Answer --version/-V before importing the app or touching config/logging,
    # so the frozen `spt.exe --version` used as a CI smoke test stays cheap and
    # side-effect free.
    argv = sys.argv[1:]
    if any(a in ("--version", "-V") for a in argv):
        print(f"spt-tui {__version__}")
        return
    from .cli import run_command, split_global_options
    before, rest = split_global_options(argv)
    if rest:
        opts = build_parser().parse_args(before)      # `spt -p spotify backup`
        if opts.provider:
            os.environ["SPT_PROVIDER"] = opts.provider
        if opts.log_level:
            os.environ["SPT_LOG_LEVEL"] = opts.log_level.upper()
        sys.exit(run_command(rest))
    args = build_parser().parse_args(argv)
    # SPT_PROVIDER is read when the provider is chosen (later): the env var is enough.
    if args.provider:
        os.environ["SPT_PROVIDER"] = args.provider
    if args.log_level:
        os.environ["SPT_LOG_LEVEL"] = args.log_level.upper()

    from . import config
    # The log level, on the other hand, was fixed when spt_tui.config was imported
    # (importing the package already does it), so the env var alone did nothing.
    if args.log_level:
        config.set_log_level(args.log_level)
    if args.paths:
        print(f"config  {config.CONFIG_PATH}")
        print(f"log     {config.LOG_PATH}")
        print(f"data    {config.CACHE_DIR}")
        return
    # Textual repaints at most TEXTUAL_FPS times a second (60), read once when
    # it is imported: raise it when the visualizer is set higher (or uncapped).
    try:
        from .ui import visualizer as _viz
        _raw = config.LOCAL_CFG.get("visualizer_fps") if isinstance(config.LOCAL_CFG, dict) else None
        if _raw is not None and not os.environ.get("TEXTUAL_FPS"):
            _want = _viz.screen_fps(_raw)
            if _want > _viz.TEXTUAL_DEFAULT_FPS:
                os.environ["TEXTUAL_FPS"] = str(_want)
    except Exception:
        config.logger.debug("TEXTUAL_FPS not raised", exc_info=True)
    # A minimal environment (a launcher, a service, `env -i`) left out ~/.local/bin
    # and /usr/bin on the first start on a user's PC: no browser, no secret-tool,
    # client secret in clear text (D-3). Children need them too.
    try:
        from .system import platform_support as _plat
        _added = _plat.ensure_standard_path()
        if _added:
            config.logger.info("PATH was missing %s; added at the end", os.pathsep.join(_added))
        if _plat.ensure_session_bus():
            config.logger.info("DBUS_SESSION_BUS_ADDRESS was not set; using the session bus socket")
        if not _plat.has_graphical_session():
            config.logger.info("no graphical session (DISPLAY / WAYLAND_DISPLAY unset): links are not opened")
    except Exception:
        config.logger.debug("environment check failed", exc_info=True)
    from .app import SptPy
    config.logger.info("Running app; log in: %s", config.LOG_PATH)
    app = SptPy()
    install_exit_signals(app)
    app.run()


def install_exit_signals(app, *, signal_mod=None, timer=None) -> bool:
    """SIGTERM (``kill``) and SIGHUP (the terminal window closed) end the app
    the normal way, so on_unmount and atexit stop mpv, librespot and cava. With
    Python's default handlers the process died at once and mpv kept playing,
    orphaned (F3A-1). PR_SET_PDEATHSIG is no help for mpv: it is started from
    worker threads, and the kernel sends that signal when the THREAD that
    started the child ends, not the process.

    First signal: ``app.exit()`` (a clean teardown; the terminal is restored).
    If the app has not gone 5 s later, or on a second signal: SystemExit, which
    still runs atexit. POSIX only; returns False where nothing was installed
    (Windows: closing the console kills the process tree differently)."""
    import signal as _signal_default
    sig = signal_mod or _signal_default
    if os.name != "posix" or not all(hasattr(sig, n) for n in ("SIGTERM", "SIGHUP")):
        return False
    if timer is None:
        import threading

        def timer(secs, fn):
            t = threading.Timer(secs, fn)
            t.daemon = True
            t.start()
            return t
    state = {"hit": False}

    def handler(signum, _frame):
        if state["hit"]:
            raise SystemExit(128 + int(signum))
        state["hit"] = True
        try:
            from . import config
            config.logger.info("signal %s: closing", int(signum))
        except Exception:
            pass
        try:
            app.exit()
        except Exception:
            raise SystemExit(128 + int(signum))
        # A loop that never gets to the exit: send it again, which now raises.
        timer(5.0, lambda: os.kill(os.getpid(), int(signum)))

    try:
        for name in ("SIGTERM", "SIGHUP"):
            sig.signal(getattr(sig, name), handler)
    except (ValueError, OSError):           # not the main thread (embedded use)
        return False
    return True


if __name__ == "__main__":
    main()
