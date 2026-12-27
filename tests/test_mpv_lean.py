"""mpv starts without its window scripts, and still starts if it does not know one (2026-12-27).

An unknown option is fatal for mpv. The real checks need ``mpv`` installed (skipped without it);
they play nothing.

Run standalone:  python tests/test_mpv_lean.py
"""
import _isolate  # noqa: F401  (private data dir; before any spt_tui import)
import os, sys, shutil, tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from spt_tui.players.mpv import MpvError, MpvPlayer

RESULTS = []


def check(name, cond, detail=""):
    RESULTS.append((name, bool(cond), detail))
    print(("PASS" if cond else "FAIL"), "-", name, (("  :: " + detail) if detail and not cond else ""))


def real(tag, extra_options, extra_args=()):
    with tempfile.TemporaryDirectory() as tmp:
        player = MpvPlayer(extra_args=["--ao=null", "--no-config", *extra_args],
                           socket_path=os.path.join(tmp, "s"))
        player.LEAN_OPTIONS = MpvPlayer.LEAN_OPTIONS + extra_options
        try:
            player.start()
            check(f"{tag}: mpv is running", player.is_running())
        except MpvError as exc:
            check(f"{tag}: mpv is running", False, str(exc))
        finally:
            player.close()
        return player


def main():
    argv = MpvPlayer(socket_path="/nowhere")._argv("mpv")
    check("the window scripts are off", "--osc=no" in argv)
    check("the user's scripts and auto profiles are not touched",
          not any(a.startswith(("--load-scripts", "--load-auto-profiles")) for a in argv))
    check("the user's extra arguments come after, so they win",
          MpvPlayer(extra_args=["--osc=yes"], socket_path="/nowhere")._argv("mpv")[-1] == "--osc=yes")
    if os.name == "posix" and shutil.which("mpv"):
        ok = real("this mpv", ())
        unknown = real("an mpv without one of the options", ("--load-something-new=no",))
        check("the second one started without them",
              not unknown._lean and "--osc=no" not in unknown._argv("mpv"))
        print("  this mpv accepts all the options:", ok._lean)
    failed = [r for r in RESULTS if not r[1]]
    print(f"\n{len(RESULTS) - len(failed)}/{len(RESULTS)} checks passed")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
