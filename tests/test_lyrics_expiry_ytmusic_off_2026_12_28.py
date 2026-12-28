"""Lyrics saved from Spicy Lyrics keep its 30-day limit; turning YouTube Music off empties mpv.

Run standalone:  python tests/test_lyrics_expiry_ytmusic_off_2026_12_28.py
"""
import _isolate  # noqa: F401  (private data dir; before any spt_tui import)
import os, sys, tempfile, threading, time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from spt_tui.lyrics import spicy_lyrics as sl
from spt_tui.providers.mpv_backed import MpvBackedProvider

RESULTS = []


def check(name, cond, detail=""):
    RESULTS.append((name, bool(cond), detail))
    print(("PASS" if cond else "FAIL"), "-", name, (("  :: " + str(detail)) if detail and not cond else ""))


d = tempfile.mkdtemp()


def put(name, text):
    with open(os.path.join(d, name), "w", encoding="utf-8") as fh:
        fh.write(text)


def read(name):
    try:
        with open(os.path.join(d, name), encoding="utf-8") as fh:
            return fh.read()
    except OSError:
        return None


day = 86400
now = time.time()
put("old.lrc", "spicy"); put("old.lrc.bak", "mine"); sl.note_saved(d, "old.lrc", now - 31 * day)
put("new.lrc", "spicy"); sl.note_saved(d, "new.lrc", now - 29 * day)
put("edited.lrc", "spicy"); sl.note_saved(d, "edited.lrc", now - 31 * day); put("edited.lrc", "my own")
put("aside.lrc", "spicy"); put("aside.ttml.bak", "my ttml"); sl.note_saved(d, "aside.lrc", now - 31 * day)
put("user.lrc", "mine")
check("an edited copy is not counted as Spicy data", sl.saved_since(d, "edited.lrc") is None)
check("only the expired copies go", sl.expire_saved(d) == 2)
check("the user's file comes back", read("old.lrc") == "mine", read("old.lrc"))
check("a .ttml set aside comes back", read("aside.ttml") == "my ttml" and read("aside.lrc") is None)
check("a recent copy stays", read("new.lrc") == "spicy")
check("an edited copy stays", read("edited.lrc") == "my own")
check("the user's own file stays", read("user.lrc") == "mine")


class Player:
    def __init__(self): self.sent = []
    def is_running(self): return True
    def command(self, *a): self.sent.append(a)


prov = MpvBackedProvider.__new__(MpvBackedProvider)
prov._player, prov._resolver, prov._crossfader = Player(), None, None
prov._meta_lock = threading.RLock()
prov._pending, prov._window_pending = {"tracks": [1]}, ["u"]
prov._order, prov._queued_ids, prov._playing_queued = ["u"], ["q"], ["p"]
prov.stop_all()
check("mpv is told to stop and clear", prov._player.sent == [("stop",)], prov._player.sent)
check("nothing is left to resume or queue", prov._pending is None and not (prov._order or prov._queued_ids))

from spt_tui.app.track_edit import TrackEditMixin


class Edit(TrackEditMixin):
    log = []
    def _clear_status_line(self): self.log.append("clear")
    def _notify(self, msg, **kw): self.log.append("notify")


e = Edit()
e._pending_remove_track = {"uri": "x"}
e._cancel_remove_track()
check("the question is cleared before «cancelled»", e.log == ["clear", "notify"], e.log)

failed = [r for r in RESULTS if not r[1]]
print("\n%d/%d checks passed" % (len(RESULTS) - len(failed), len(RESULTS)))
sys.exit(1 if failed else 0)
