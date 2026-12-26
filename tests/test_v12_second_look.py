"""Bugs found reading the code before 1.2.0 (2026-12-22)."""
import os
import sys
import tempfile
import threading
import types

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import _isolate  # noqa: E402,F401

from spt_tui.app.offline import OfflineMixin  # noqa: E402
from spt_tui.app.reorder import ReorderMixin  # noqa: E402
from spt_tui.app.unified_search import UnifiedSearchMixin  # noqa: E402
from spt_tui import config  # noqa: E402
from spt_tui.integrations.scrobble import Scrobbler  # noqa: E402
from spt_tui.library import playlist_io as pio  # noqa: E402
from spt_tui.library.local_library import LocalLibrary, keep_bad_copy  # noqa: E402
from spt_tui.players.mpv import MpvPlayer  # noqa: E402
from spt_tui.providers.local_files import read_tags  # noqa: E402
from spt_tui.providers.mpv_offline import MpvOfflineMixin  # noqa: E402

FAILS = []
N = [0]


def check(name, ok, detail=""):
    N[0] += 1
    if not ok:
        FAILS.append(name)
    print(("ok   " if ok else "FAIL ") + name + (f"  [{detail}]" if detail and not ok else ""))


def write(d, name, data):
    p = os.path.join(d, name)
    with open(p, "wb") as f:
        f.write(data)
    return p


def test_files(d):
    long = "日本の歌" * 40
    res = pio.export_playlist(long, [{"name": "x", "artists": [{"name": "a"}], "uri": "local:track:1"}], "local",
                              directory=d)
    check("a long Japanese name is exported", os.path.exists(res["json"]) and os.path.exists(res["m3u"]))
    check("a name is never empty or cut in half", pio.safe_name("ñ" * 200).strip("ñ") == "")
    bad = "/m/caf\udce9.mp3"
    res = pio.export_playlist("raw", [{"name": "x", "artists": [], "uri": "local:track:1", "_path": bad}], "local",
                              directory=d)
    check("a path that is not UTF-8 is exported and read back",
          pio.read_playlist_file(res["m3u"])[1][0].get("path") == bad)
    p = write(d, "win.m3u", "#EXTM3U\r\n#EXTINF:200,Rosalía - Canción\r\nMúsica\\Canción.mp3\r\n".encode("cp1252"))
    t = pio.read_playlist_file(p)[1][0]
    check("a Windows .m3u keeps its accents", t["name"] == "Canción" and t["artists"] == ["Rosalía"], repr(t))
    p = write(d, "excel.csv", "Track Name;Artist Name(s);Album Name\r\nCorazón;Rosalía;Álbum\r\n".encode("cp1252"))
    t = pio.read_playlist_file(p)[1][0]
    check("a CSV saved by a Spanish Excel (;)", t["name"] == "Corazón" and t["album"] == "Álbum", repr(t))
    p = write(d, "plain.m3u", b"99 Luftballons.mp3\n03 - Song.mp3\n07 Other.mp3\n")
    names = [t["name"] for t in pio.read_playlist_file(p)[1]]
    check("a number that is the title stays", names == ["99 Luftballons", "Song", "Other"], repr(names))


def test_copy():
    class Prov:
        def create_playlist(self, name, public, description): return {"id": "P"}
        def add_items_to_playlist(self, pid, uris): return "u:150" not in uris
    out = []
    pid = pio.create_playlist_from(Prov(), "x", [{"uri": f"u:{i}"} for i in range(250)], left_out=out)
    check("the songs the server refused are reported", pid == "P" and len(out) == 100, str(len(out)))

    class Down:
        name = "ytmusic"
        def import_search(self, *a, **k): raise ConnectionError("down")

    class M:
        calls = 0
        def match_track(self, src): M.calls += 1; raise ConnectionError("down")
        def save(self): pass
    try:
        pio.resolve_tracks(Down(), [{"name": str(i), "artists": []} for i in range(50)], matcher=M())
        raised = False
    except ConnectionError:
        raised = True
    check("no network is an error, not «not found»", raised and M.calls == pio.MAX_OFFLINE_IN_A_ROW, str(M.calls))


def test_reorder():
    class H(ReorderMixin):
        def _repaint_track_rows(self, t, idx): return True
    rows = [{"id": "a", "_pos": 0}, {"id": "b", "_pos": 3}, {"id": "c", "_pos": 4}]   # 1 and 2 are gone
    table = types.SimpleNamespace(_model_rows=rows, move_cursor=lambda row: None)
    h = H()
    check("positions count the entries without a row", h._playlist_pos(rows, 1) == 3)
    h._swap_playlist_rows(table, 0, 1)                   # a goes to 3; b to 2
    check("after moving down", [(r["id"], r["_pos"]) for r in rows] == [("b", 2), ("a", 3), ("c", 4)], str(rows))
    h._swap_playlist_rows(table, 1, 0)                   # and back up: a to 2, b to 3
    check("after moving up", [(r["id"], r["_pos"]) for r in rows] == [("a", 2), ("b", 3), ("c", 4)], str(rows))


def test_library(d):
    p = os.path.join(d, "lib")
    os.mkdir(p)                                          # reading it fails with an OSError, like a locked file
    lib = LocalLibrary("x", path=p)
    lib.add("tracks", [{"id": "1", "name": "n"}])
    check("a library that could not be read is not written over", os.path.isdir(p) and lib.save_failed)
    q = write(d, "reg.json", b"{broken")
    keep_bad_copy(q)
    check("the unreadable file is kept", os.path.exists(q + ".bad"))


def test_loose_file(d):
    m = os.path.join(d, "Music")
    os.makedirs(os.path.join(m, "Band", "Disc"))
    for rel in ("song.mp3", "Band/two.mp3", "Band/Disc/three.mp3"):
        write(m, rel, b"")
    a = read_tags(os.path.join(m, "song.mp3"), m)
    b = read_tags(os.path.join(m, "Band", "two.mp3"), m)
    c = read_tags(os.path.join(m, "Band", "Disc", "three.mp3"), m)
    check("a loose file is not by the parent folder", a["artist"] == "Unknown artist" and a["album"] == "", repr(a))
    check("Folder/song", b["album"] == "Band" and b["artist"] == "Unknown artist", repr(b))
    check("Artist/Album/song as always", (c["artist"], c["album"]) == ("Band", "Disc"), repr(c))


def test_scrobble():
    sent, clk = [], [0.0]
    client = types.SimpleNamespace(submit=lambda kind, payload: sent.append(kind))
    s = Scrobbler(client_factory=lambda: client, threaded=False, now=lambda: 1000 + clk[0], mono=lambda: clk[0],
                  queue_path=os.path.join(tempfile.mkdtemp(), "q.json"))
    song = {"uri": "u", "name": "n", "artists": [{"name": "a"}]}

    def play(frm, to):
        for sec in range(frm, to, 5):
            clk[0] += 5
            s.update("ytmusic", song, sec * 1000, 600_000, True)
    play(0, 270)
    s.update("ytmusic", None, 0, 0, False)               # one poll with no answer
    play(270, 600)
    check("one empty poll does not count the song twice", sent.count("single") == 1, str(sent))
    s.update("ytmusic", None, 0, 0, False)
    play(0, 270)
    check("played again from the start: another listen", sent.count("single") == 2, str(sent))


def test_search_with_spotify():
    class H(UnifiedSearchMixin):
        pass
    h, old = H(), config.LOCAL_CFG
    config.LOCAL_CFG = {"search_all": True}
    try:
        h.spotify = types.SimpleNamespace(name="spotify")
        check("Spotify active: a plain search searches Spotify", h._unified_query("abc") is None)
        check("* still searches everywhere else", h._unified_query("* abc") == "abc")
        h.spotify = types.SimpleNamespace(name="ytmusic")
        check("others: the setting works", h._unified_query("abc") == "abc")
    finally:
        config.LOCAL_CFG = old


def test_volume_ramp():
    p = MpvPlayer(register_atexit=False, initial_volume=70)
    p.is_running = lambda: True
    p.command_batch = lambda cmds: [(None, v) for v in (False, 1.0, 9.0, False, 0, 12)]
    check("the real volume is read", p.state()["volume"] == 12)
    p.ramping = True
    check("a crossfade does not move the volume shown", p.state()["volume"] == 70)


def test_downloads():
    row = {"id": "1", "uri": "ytmusic:track:1", "title": "See You Again (? check match)", "artist": "Tyler, The Creator"}
    t = OfflineMixin._track_from_row(row)

    class Prov(MpvOfflineMixin):
        _meta_lock = threading.Lock()
        library = None
        _known = {"ytmusic:track:1": {"name": "See You Again", "artists": [{"name": "Tyler, The Creator"}]}}
    got = Prov()._complete_for_offline(t)
    check("a download gets the real name and artist",
          got["name"] == "See You Again" and [a["name"] for a in got["artists"]] == ["Tyler, The Creator"], repr(got))
    check("the row flag is not stored", "_from_row" not in got)

    gate, started, done = threading.Event(), threading.Event(), []

    class P:
        def __init__(self, name): self.name = name
        def download_track(self, tr):
            if tr["id"] == "old":
                started.set(); gate.wait(5)
            done.append((self.name, tr["id"]))
        def offline_usage(self): return None

    class App(OfflineMixin):
        def _notify(self, *a, **k): pass
        def _repaint_offline_marks(self, ids=None): pass
        def call_from_thread(self, fn, *a): fn(*a)
    app = App()
    app.spotify = P("subsonic")
    app._enqueue_downloads([{"id": "old"}, {"id": "old2"}])
    started.wait(5)
    app.spotify = P("other")
    app._enqueue_downloads([{"id": "new"}])
    th = app._dl_thread
    gate.set()
    th.join(5)
    check("songs queued after a provider switch are downloaded by the new one",
          done == [("subsonic", "old"), ("other", "new")], repr(done))


def test_release_notes():
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    sys.path.insert(0, os.path.join(root, "scripts"))
    import release_notes
    from spt_tui import __version__
    with open(os.path.join(root, "CHANGELOG.md"), encoding="utf-8") as f:
        text = f.read()
    body = release_notes.notes(__version__, text)
    check("this version has its section in the changelog", len(body) > 100 and "\n## " not in body)
    check("a version without one gives nothing", release_notes.notes("99.0.0", text) == "")


def test_pipx_home(d):
    from spt_tui.system import update_check as uc
    venv = os.path.join(d, "tools", "venvs", "spt-tui")
    os.makedirs(venv)

    def kind():
        return uc.detect_install(frozen=False, prefix=venv, root=d, which=lambda n: "/usr/bin/pipx")
    check("a plain venv is not pipx", kind().kind != "pipx")
    write(venv, "pipx_metadata.json", b"{}")
    check("pipx with its own PIPX_HOME is pipx", kind().argv == ("/usr/bin/pipx", "upgrade", "spt-tui"), repr(kind()))


def main():
    with tempfile.TemporaryDirectory() as d:
        test_files(d)
        test_library(d)
        test_loose_file(d)
        test_pipx_home(d)
    test_copy(); test_reorder(); test_scrobble(); test_search_with_spotify(); test_volume_ramp()
    test_downloads(); test_release_notes()
    print(f"{N[0] - len(FAILS)}/{N[0]} checks passed")
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
