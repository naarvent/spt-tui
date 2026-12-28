"""Options before a command, and a seek while the song is still loading.

Run standalone:  python tests/test_cli_seek_2026_12_28.py
"""
import _isolate  # noqa: F401  (private data dir; before any spt_tui import)
import os, sys, time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from spt_tui.cli import split_global_options
from spt_tui.players.mpv import MpvError
from spt_tui.providers.mpv_backed import MpvBackedProvider

RESULTS = []


def check(name, cond, detail=""):
    RESULTS.append((name, bool(cond), detail))
    print(("PASS" if cond else "FAIL"), "-", name, (("  :: " + str(detail)) if detail and not cond else ""))


check("options before the command", split_global_options(["-p", "spotify", "backup", "d"]) == (["-p", "spotify"], ["backup", "d"]))
check("a command alone", split_global_options(["now", "--waybar"]) == ([], ["now", "--waybar"]))
check("no command: all for the app", split_global_options(["-p", "local"]) == (["-p", "local"], []))
check("a provider value is not a command", split_global_options(["--log-level", "debug"])[1] == [])


class Player:
    def __init__(self, fails): self.fails, self.done, self.path = fails, [], "a"
    def get(self, name, default=None): return self.path
    def seek(self, s):
        if self.fails:
            self.fails -= 1
            raise MpvError("seek: error running command")
        self.done.append(s)


def provider(fails):
    p = MpvBackedProvider.__new__(MpvBackedProvider)
    p._player, p._pending, p.name = Player(fails), None, "t"
    p._mpv_up = lambda: True
    return p


p = provider(2)
p.seek_ms(5000)
end = time.time() + 5
while not p._player.done and time.time() < end:
    time.sleep(0.05)
check("a seek while loading is applied later", p._player.done == [5.0], p._player.done)
p = provider(99)
p._seek_gen = 1
p._player.path = "b"
p._seek_when_loaded(1, "a", 3.0, tries=3, pause=0)
check("another song: dropped", p._player.done == [] and p._player.fails == 99)

failed = [r for r in RESULTS if not r[1]]
print("\n%d/%d checks passed" % (len(RESULTS) - len(failed), len(RESULTS)))
sys.exit(1 if failed else 0)
