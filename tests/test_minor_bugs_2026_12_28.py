"""The minor bugs left by the 1.3 sweeps: unknown playlist owner, remembered misses, the Downloaded
list after a delete, the stand-in video when downloading, Soloist's cancel, unindexed temporary files.

Run standalone:  python tests/test_minor_bugs_2026_12_28.py
"""
import _isolate  # noqa: F401  (private data dir; before any spt_tui import)
import os, sys, tempfile, time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from spt_tui.spotify import spotify_link, spotify_import
from spt_tui.library.offline import OfflineStore
from spt_tui.playback import soloist
from spt_tui.app.offline import OfflineMixin
from spt_tui.providers.ytmusic import YTMusicProvider

RESULTS = []


def check(name, cond, detail=""):
    RESULTS.append((name, bool(cond), detail))
    print(("PASS" if cond else "FAIL"), "-", name, (("  :: " + str(detail)) if detail and not cond else ""))


class Sp:
    def current_user(self): return {"id": "me"}
    def current_user_playlists(self, limit=50, offset=0):
        items = [{"id": "A", "name": "mine", "owner": {"id": "me"}}, {"id": "B", "name": "nobody's"}]
        return {"items": items[offset:offset + limit], "next": None}


src = spotify_import.SpotifySource(Sp())
check("a playlist with no owner is not taken as the user's", [p["id"] for p in src.playlists()] == ["A"])
try:
    spotify_link.LinkSource(Sp())._refuse_not_own({"name": "x"}); refused = False
except spotify_link.NotOwnedError:
    refused = True
check("a link with no owner is refused when signed in", refused)

found = []
matcher = spotify_import.TrackMatcher.__new__(spotify_import.TrackMatcher)
matcher.cache = {"albums": {"1": {"status": "not_found", "item": None}}, "artists": {}}
matcher._search = lambda q, kind, lax=False: list(found)
album = {"id": "1", "name": "Blue", "artists": ["Ana"]}
check("a missed album is searched again", matcher.match_named("album", album)["status"] == "not_found")
found.append({"name": "Blue", "artists": [{"name": "Ana"}]})
check("…and found once the catalogue has it", matcher.match_named("album", album)["status"] == "matched")


class App(OfflineMixin):
    _right_view = ("downloaded", "", 1, None)
    def __init__(self):
        self.reopened = []
        self.spotify = type("P", (), {"remove_download": lambda s, i: True})()
    def _require_cap(self, c): return True
    def _focused_track(self): return {"id": "v", "name": "n"}
    def _is_offline(self, t): return True
    def _notify(self, *a, **k): pass
    def _repaint_offline_marks(self, ids=None): pass
    def _open_downloaded_table(self, push_stack=True): self.reopened.append(push_stack)


app = App()
app.action_toggle_offline()
check("deleting inside Downloaded redraws the list", app.reopened == [False], app.reopened)

from spt_tui.privacy import consent
os.environ["SPT_CONSENT"] = consent.YOUTUBE_DOWNLOADS
urls = []
yt = YTMusicProvider.__new__(YTMusicProvider)
yt._standins = lambda: {"old": "new"}
yt._downloader = lambda url, base: urls.append(url) or base
yt._download_file({"id": "old"}, "x")
check("downloading a replaced video fetches the stand-in", urls and urls[0].endswith("v=new"), urls)


class Reply:
    def __enter__(self): return self
    def __exit__(self, *a): return False
    def raise_for_status(self): pass
    def iter_content(self, n): return [b"x"]


cache = tempfile.mkdtemp()
try:
    soloist.download(cache, get=lambda *a, **k: Reply(), cancelled=lambda: True); stopped = False
except soloist.Cancelled:
    stopped = True
except ValueError:
    stopped = not soloist.build_name()      # no build for this computer
check("a cancelled Soloist download installs nothing",
      stopped and not os.path.exists(os.path.join(soloist.install_dir(cache), soloist.exe_name())))

store = OfflineStore("sweeptest", root=tempfile.mkdtemp())
os.makedirs(store.root, exist_ok=True)
src_file = os.path.join(tempfile.mkdtemp(), "s.m4a")
open(src_file, "w").write("x")
old = store.add({"id": "old", "name": "old"}, src_file)          # in the index
fresh = os.path.join(store.root, "fresh.m4a")
open(fresh, "w").write("x")
open(os.path.join(store.root, "lost.m4a"), "w").write("x")
past = time.time() - store.PARTIAL_STALE_S - 60
for p in (old, os.path.join(store.root, "lost.m4a")):
    os.utime(p, (past, past))
store.clear_unindexed()
check("an old file no entry names goes; indexed and recent ones stay",
      os.path.exists(old) and os.path.exists(fresh) and not os.path.exists(os.path.join(store.root, "lost.m4a")))

ok = sum(c for _, c, _ in RESULTS)
for n, c, d in RESULTS:
    if not c:
        print("FAIL:", n, "::", d)
print(f"{ok}/{len(RESULTS)} checks passed")
sys.exit(0 if ok == len(RESULTS) else 1)
