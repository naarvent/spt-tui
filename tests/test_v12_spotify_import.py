"""1.2: quick import with Exportify, only the user's own playlists, songs added by hand kept, refresh at start."""
import _isolate  # noqa: F401
import asyncio
import io
import os
import sys
import tempfile
import threading
import time
import types
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from spt_tui import config  # noqa: E402
from spt_tui.library import playlist_io as pio  # noqa: E402
from spt_tui.library.local_library import LocalLibrary  # noqa: E402
from spt_tui.spotify import exportify, spotify_export as se, spotify_import as si, spotify_link as sl  # noqa: E402

R = []


def check(name, cond, detail=""):
    R.append(bool(cond))
    print(("PASS" if cond else "FAIL"), "-", name, f"  :: {detail}" if detail and not cond else "")


EN = ('"Track URI","Track Name","Artist URI(s)","Artist Name(s)","Album URI","Album Name","Album Artist URI(s)",'
      '"Album Artist Name(s)","Album Release Date","Album Image URL","Disc Number","Track Number","Track Duration (ms)"')
ES = ('"URI de la canción","Nombre de la canción","URI(s) del artista","Nombre(s) del artista","URI del álbum",'
      '"Nombre del álbum","URI(s) del artista del álbum","Artista(s) del álbum","Fecha","Imagen","Disco","Pista","Duración (ms)"')


def row(i, name="Song", artists="Ann, Bob"):
    return (f'"spotify:track:{i:022d}","{name} {i}","spotify:artist:{1:022d}, spotify:artist:{2:022d}","{artists}",'
            f'"spotify:album:{3:022d}","Disc","spotify:artist:{1:022d}","Ann","2020","http://x","1","1","201000"')


def doc(head, *rows): return ("\n".join((head,) + rows) + "\n").encode()


# --- reading
for lang, head in (("English", EN), ("Spanish", ES)):
    _n, tr = pio._read_csv(doc(head, row(1), row(2)).decode(), "x")
    check(f"Exportify with a {lang} header", len(tr) == 2 and tr[0]["name"] == "Song 1" and tr[0]["artists"][0] == "Ann"
          and tr[0]["album"] == "Disc" and tr[0]["duration_ms"] == 201000, tr[:1])
_n, tr = pio._read_csv("Title,Artist,Album,Duration\nA,B,C,200\n", "x")
check("other CSV files are read as before", tr == [{"name": "A", "artists": ["B"], "album": "C", "duration_ms": 200000}], tr)
d = tempfile.mkdtemp()
z = os.path.join(d, "spotify_playlists.zip")
albums = ('"Album URI","Album Name","Album Artist URI(s)","Album Artist Name(s)"', f'"spotify:album:{9:022d}","Big","spotify:artist:{1:022d}","Ann"')
with zipfile.ZipFile(z, "w") as zf:
    zf.writestr("my_mix.csv", doc(EN, row(1), row(2))); zf.writestr("liked_songs.csv", doc(EN, row(5)))
    zf.writestr("my_mix (1).csv", doc(EN, row(7))); zf.writestr("saved_albums.csv", doc(*albums)); zf.writestr("notes.csv", b"a,b\n1,2\n")
check("its ZIP is recognised", se.looks_like_export(z) and exportify.usable(z))
s = se.ExportSource.from_path(z).summary()
check("ZIP: two playlists, liked songs and albums", (s["liked"], s["albums"], sorted((p["name"], p["total"]) for p in s["playlists"]))
      == (1, 1, [("My mix", 1), ("My mix", 2)]), s)
check("ZIP: ids are the same the next time, and different from each other",
      [p["id"] for p in se.ExportSource.from_path(z).playlists()] == [p["id"] for p in s["playlists"]] and len({p["id"] for p in s["playlists"]}) == 2)

# --- watching Downloads
w_dir = tempfile.mkdtemp()
def put(name, data): open(os.path.join(w_dir, name), "wb").write(data)
put("old.csv", doc(EN, row(1)))
w = exportify.DownloadWatcher(w_dir)
put("bank.csv", b"date,amount\n1,2\n"); put("one.csv", doc(EN, row(1))); put("two.csv", doc(EN, row(2))); put("two.csv.part", b"x")
first = w.poll()
got = [os.path.basename(f) for f in w.poll()]
check("a file counts once it stops growing", first == [] and got == ["one.csv"], (first, got))
os.remove(os.path.join(w_dir, "two.csv.part"))
got = sorted(os.path.basename(f) for f in w.poll())
check("not an older file, nor another CSV, nor one still downloading", got == ["one.csv", "two.csv"], got)
check("wait() ends with what arrived", len(w.wait(lambda: False, sleep=lambda s: None)) == 2)
t = [0.0]
def tick(s): t[0] += s
late = tempfile.mkdtemp(); w3 = exportify.DownloadWatcher(late); n3 = [0]
def slow(s):
    n3[0] += 1
    if n3[0] in (1, 8): open(os.path.join(late, f"p{n3[0]}.csv"), "wb").write(doc(EN, row(1)))
check("playlists exported one by one, some seconds apart, come together", len(w3.wait(lambda: n3[0] > 60, sleep=slow)) == 2)
check("wait() gives up in the end", exportify.DownloadWatcher(w_dir).wait(lambda: False, timeout=30, sleep=tick, now=lambda: t[0]) == [] and t[0] >= 30)
check("wait() stops when told", exportify.DownloadWatcher(w_dir).wait(lambda: True, sleep=tick) == [])
if sys.platform.startswith("linux"):
    home, conf = tempfile.mkdtemp(), tempfile.mkdtemp()
    os.mkdir(os.path.join(home, "Bajadas")); os.mkdir(os.path.join(home, "Downloads"))
    old = {k: os.environ.get(k) for k in ("HOME", "XDG_CONFIG_HOME", "XDG_DOWNLOAD_DIR")}
    os.environ.update(HOME=home, XDG_CONFIG_HOME=conf); os.environ.pop("XDG_DOWNLOAD_DIR", None)
    try:
        a = exportify.downloads_dir()
        open(os.path.join(conf, "user-dirs.dirs"), "w").write('XDG_DOWNLOAD_DIR="$HOME/Bajadas"\n'); b = exportify.downloads_dir()
        open(os.path.join(conf, "user-dirs.dirs"), "w").write('XDG_DOWNLOAD_DIR="$HOME/"\n'); c = exportify.downloads_dir()
    finally:
        for k, v in old.items(): os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)
    check("the Downloads folder: the system's, else ~/Downloads, never the home itself",
          [os.path.basename(x or "") for x in (a, b, c)] == ["Downloads", "Bajadas", "Downloads"], (a, b, c))


# --- importer
class Sp:
    def __init__(self, tracks): self.t, self.snap = tracks, "s1"
    def current_user(self): return {"id": "me"}
    def current_user_playlists(self, limit=50, offset=0):
        mk = lambda i, o, **k: {"id": i, "name": i, "owner": {"id": o}, "snapshot_id": self.snap, "tracks": {"total": 1}, **k}
        return {"items": [mk("P", "me"), mk("X", "other"), mk("C", "other", collaborative=True), mk("N", "me")], "next": None}
    def playlist_items(self, pid, limit=100, offset=0):
        return {"items": [{"track": {"id": f"sp{i}", "name": f"n{i}", "artists": [{"name": "a"}]}} for i in self.t], "next": None}


class Match:
    """Everything matches: Spotify's spN is ytN."""
    def __init__(self): self.cache = {k: {} for k in si.TrackMatcher.SECTIONS}
    def match_track(self, src, **k):
        if src["id"] in getattr(self, "down", ()): raise ConnectionError("x")
        n = src["id"][2:]
        return {"status": "matched", "track": {"id": f"yt{n}", "uri": f"ytmusic:track:yt{n}", "name": src["name"], "artists": [{"name": "a"}]}}
    def save(self, **k): pass


lib = LocalLibrary("t", path=os.path.join(tempfile.mkdtemp(), "l.json"))
prov = types.SimpleNamespace(name="ytmusic", library=lib)
sp, mt = Sp([1, 2, 3]), Match()
src = si.SpotifySource(sp)
check("followed and collaborative playlists of other people are left out", [p["id"] for p in src.playlists()] == ["P", "N"] and src.not_own == 2)


def run(sync=False, sel=None):
    sel = sel or [{"kind": "playlist", "id": "P", "name": "P", "snapshot": sp.snap}]
    si.SpotifyImporter(si.SpotifySource(sp), prov, matcher=mt, sync=sync, report_path=os.path.join(d, "r.json")).run(sel)
    return [t["id"] for t in lib.playlist(mt.cache["playlists"]["P"])["tracks"]]


check("first import", run() == ["yt1", "yt2", "yt3"])
pid = mt.cache["playlists"]["P"]
hand = {"id": "ytH", "uri": "ytmusic:track:ytH", "name": "mine", "artists": [{"name": "a"}]}
lib.add_tracks(pid, [hand]); lib.set_tracks(pid, [t for t in lib.playlist(pid)["tracks"] if t["id"] != "yt2"])
changed = lambda: [p["id"] for p in si.changed_playlists(si.SpotifySource(sp), mt, lib)]  # noqa: E731
check("nothing changed in Spotify: nothing to refresh", changed() == [])
sp.t, sp.snap = [3, 1, 2, 4], "s2"
check("changed: only the imported one, still in the library", changed() == ["P"])
check("refresh: new song and order in, added by hand kept, taken out stays out", run(sync=True) == ["yt3", "yt1", "yt4", "ytH"])
check("…and it is up to date again", changed() == [])
sp.t, sp.snap = [4], "s3"
check("removed in Spotify goes too", run(sync=True) == ["yt4", "ytH"])
sp.t = [2, 4]
check("an import by hand brings back what was taken out", run() == ["yt2", "yt4", "ytH"])
sp.t, sp.snap, mt.down = [2, 5], "s4", ("sp5",)
check("a song that could not be checked: nothing is dropped, and it stays pending", run(sync=True) == ["yt2", "yt4", "ytH"] and changed() == ["P"])
mt.down, sp.snap = (), "s5"; mt.cache["synced"].clear(); sp.t = [2, 5]
check("copy of an older version: the refresh at start drops nothing", run(sync=True) == ["yt2", "yt5", "yt4", "ytH"], lib.playlist(pid)["tracks"])
mt.cache["synced"].clear()
check("…and an import by hand replaces it, as always", run() == ["yt2", "yt5"])
lib.delete_playlist(pid) if hasattr(lib, "delete_playlist") else lib.remove_playlist(pid)
check("a copy the user deleted is not brought back", changed() == [])


# --- links
class L(Sp):
    def __init__(self, owner, me="me"): super().__init__([1]); self.owner, self.me = owner, me
    def playlist(self, pid): return {"id": pid, "name": "x", "owner": {"id": self.owner}, "tracks": {"total": 1}}
    def current_user(self):
        if self.me is None: raise RuntimeError("no user")
        return {"id": self.me}
def link(*a):
    try:
        return sl.LinkSource(L(*a)).load("0" * 22)["read"]
    except sl.NotOwnedError:
        return "refused"
check("links: own yes, somebody else's no", (link("me"), link("other")) == (1, "refused"), (link("me"), link("other")))


# --- the app
async def ui():
    from textual.widgets import OptionList
    from spt_tui.app import SptPy
    from spt_tui.app import spotify_import_view as v
    from spt_tui.providers.base import Capabilities
    from spt_tui.privacy import consent

    class Prov:
        name, display_name = "ytmusic", "YouTube Music"
        capabilities = Capabilities(can_import_from_spotify=True, local_library=True)
        library = LocalLibrary("u", path=os.path.join(tempfile.mkdtemp(), "l.json"))
        def user_playlists(self, limit=50, offset=0): return {"items": [], "next": None, "total": 0}
        def get_playback(self): return {}
        def recently_played(self, limit=50): return {"items": []}
        def ensure(self): return self
        def has_cached_token(self): return True

    async def until(fn, s=8.0):
        end = time.monotonic() + s
        while time.monotonic() < end:
            if fn(): return True
            await asyncio.sleep(0.05)
        return False
    dl = tempfile.mkdtemp(); exportify.downloads_dir = lambda: dl; exportify.POLL_S = 0.05
    app = SptPy(); app.spotify = Prov(); opened = []
    app._open_url_in_browser = lambda u: opened.append(u) or True
    app._import_matcher_factory = lambda p: Match()
    consent.accepted = lambda k: k in ok_keys
    ok_keys = {consent.YTMUSIC}
    async with app.run_test(size=(120, 45)) as pilot:
        await pilot.pause(0.3)
        names = [(getattr(li, "data", {}) or {}).get("name") for li in app.lib_list.children]
        check("the Library entry is there without any Spotify app", v.IMPORT_ENTRY in names, names)
        app.action_import_spotify_menu(); await pilot.pause(0.3)
        ol = app.screen.query_one("#method_options", OptionList)
        ids = [ol.get_option_at_index(i).id for i in range(ol.option_count)]
        check("three ways; without an app, the quick one first", ids == ["exportify", "app", "export"], ids)
        await pilot.press("enter"); await pilot.pause(0.3)
        check("its notice first: nothing opened", type(app.screen).__name__ == "ConsentScreen" and opened == [], type(app.screen).__name__)
        await pilot.press("escape"); await pilot.pause(0.2)
        check("not accepted: nothing opened", opened == [])
        ok_keys.add(consent.EXPORTIFY)
        app.action_import_spotify_menu(); await pilot.pause(0.3)
        await pilot.press("enter"); await pilot.pause(0.3)
        check("accepted: the page opens", opened == [exportify.URL], opened)
        with open(z, "rb") as a, open(os.path.join(dl, "spotify_playlists.zip"), "wb") as b: b.write(a.read())
        ok = await until(lambda: type(app.screen).__name__ == "ImportSpotifyScreen")
        check("the file is found by itself and the choice shows", ok, type(app.screen).__name__)
        if ok:
            keys = [app.import_selection.get_option_at_index(i).value for i in range(app.import_selection.option_count)]
            app.import_selection.select(next(k for k in keys if k.startswith("pl:")))
            app._import_start_button.press()
            check("…and it is imported", await until(lambda: any(p["name"] == "My mix" for p in Prov.library.playlists())), Prov.library.playlists())
            await until(lambda: not app._import_running)
        # refresh at start
        started = []
        app._start_spotify_import = lambda keys, **k: started.append(k)
        mt2 = Match(); lp = Prov.library.create_playlist("P", ""); mt2.cache["playlists"]["P"] = lp["id"]
        app._import_matcher_factory = lambda p: mt2
        app._spotify_reader_factory = lambda: Sp([1])
        si.spotify_credentials_configured = lambda: True; si.spotify_token_cached = lambda: True
        def go():
            th = threading.Thread(target=app._sync_spotify_playlists); th.start(); return th
        config.LOCAL_CFG.pop(v.SYNC_KEY, None); th = go(); await until(lambda: not th.is_alive())
        check("refresh at start: off unless asked for", started == [])
        config.LOCAL_CFG[v.SYNC_KEY] = True; th = go(); await until(lambda: not th.is_alive() and started)
        check("on: only what changed, as a refresh", len(started) == 1 and started[0]["sync"] and [x["id"] for x in started[0]["selection"]] == ["P"], started)
        app._exportify_stop.set()
asyncio.run(ui())
_ = io

print(f"{sum(R)}/{len(R)} checks passed")
sys.exit(0 if all(R) else 1)
