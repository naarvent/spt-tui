"""macOS Now Playing (spt_tui/integrations/macos_nowplaying.py) without a Mac.

PyObjC is replaced by fakes (tests/fixtures/fake_pyobjc: MediaPlayer, AppKit,
Foundation with the PyObjC method spelling). Covered:
* what the app sends (messages_for: song, play/pause, seeks, clear);
* the helper: NSApplication policy, the 7 remote commands, handlers that emit a
  JSON line and return MPRemoteCommandHandlerStatusSuccess, the Now Playing
  dictionary and playback state, covers, the run loop ending on EOF;
* the server: off on Linux / without PyObjC, commands dispatched, garbage ignored;
* END TO END: a real helper process (python -m spt_tui.integrations.macos_nowplaying) with the
  fakes on its PYTHONPATH, driven through real pipes by NowPlayingServer.
What it cannot show: that real macOS routes media keys to this helper.

Run standalone:  python tests/test_macos_nowplaying.py
"""
import _isolate  # noqa: F401  (private data dir; before any spt_tui import)
import io, json, os, subprocess, sys, threading, time, traceback
from types import SimpleNamespace

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FAKES = os.path.join(ROOT, "tests", "fixtures", "fake_pyobjc")
sys.path.insert(0, ROOT)

from spt_tui.integrations import macos_nowplaying as np

RESULTS = []
def check(name, cond, detail=""):
    RESULTS.append((name, bool(cond), detail))
    print(("PASS" if cond else "FAIL"), "-", name, (("  :: " + detail) if detail and not cond else ""))


def fakes():
    sys.path.insert(0, FAKES)
    try:
        import MediaPlayer, AppKit, Foundation
    finally:
        sys.path.remove(FAKES)
    MediaPlayer.LOG.clear(); MediaPlayer.HANDLERS.clear(); AppKit.LOG.clear()
    MediaPlayer.MPRemoteCommandCenter._shared = None
    MediaPlayer.MPNowPlayingInfoCenter._default = None
    Foundation.NSRunLoop.fired = True          # in-process tests press nothing by themselves
    return SimpleNamespace(AppKit=AppKit, Foundation=Foundation, MP=MediaPlayer)


TRACK = {"id": "t1", "name": "Song", "artists": [{"name": "A"}, {"name": "B"}],
         "album": {"name": "Alb", "images": [{"url": "https://i.test/c.jpg"}]}}


def test_messages_for():
    sent = {}
    st = {"track": TRACK, "pos_ms": 1000, "dur_ms": 200000, "playing": True, "can_seek": True}
    m = np.messages_for(st, sent, 0.0)
    check("new song -> meta + state", [x["op"] for x in m] == ["meta", "state"], repr(m))
    check("meta fields", m[0]["title"] == "Song" and m[0]["artist"] == "A, B" and m[0]["album"] == "Alb"
          and m[0]["duration"] == 200.0 and m[0]["cover"] == "https://i.test/c.jpg", repr(m[0]))
    check("state fields", m[1] == {"op": "state", "playing": True, "position": 1.0, "can_seek": True}, repr(m[1]))
    st2 = dict(st, pos_ms=2000)
    check("time passing while playing -> nothing", np.messages_for(st2, sent, 1.0) == [])
    st3 = dict(st, pos_ms=60000)
    m = np.messages_for(st3, sent, 1.5)
    check("seek jump -> state only", [x["op"] for x in m] == ["state"] and m[0]["position"] == 60.0, repr(m))
    m = np.messages_for(dict(st3, playing=False), sent, 1.6)
    check("pause -> state playing False", len(m) == 1 and m[0]["playing"] is False, repr(m))
    check("paused and still -> nothing", np.messages_for(dict(st3, playing=False), sent, 30.0) == [])
    m = np.messages_for(dict(st3, playing=False, can_seek=False), sent, 31.0)
    check("can_seek change -> state", len(m) == 1 and m[0]["can_seek"] is False, repr(m))
    t2 = dict(TRACK, id="t2", name="Other")
    m = np.messages_for(dict(st, track=t2, pos_ms=0), sent, 32.0)
    check("next song -> meta + state", [x["op"] for x in m] == ["meta", "state"], repr(m))
    m = np.messages_for(dict(st, track=None), sent, 33.0)
    check("nothing playing -> clear once", m == [{"op": "clear"}] and np.messages_for(dict(st, track=None), sent, 34.0) == [])
    bad = {"track": {"name": "x", "artists": [None, "s"], "album": "notadict"}, "pos_ms": None, "dur_ms": None,
           "playing": True}
    m = np.messages_for(bad, {}, 0.0)
    check("broken track data does not raise", m and m[0]["artist"] == "" and m[0]["album"] == "", repr(m))


def test_helper_setup_and_handlers():
    ns = fakes()
    out = io.StringIO()
    h = np.Helper(ns, out)
    h.setup()
    check("NSApplication activation policy Prohibited (2)", ("policy", 2) in ns.AppKit.LOG, repr(ns.AppKit.LOG))
    names = set(ns.MP.HANDLERS)
    check("7 remote commands registered", names == {"play", "pause", "playpause", "next", "previous", "stop",
                                                    "position"}, repr(names))
    check("all of them enabled", all(("enabled", n, True) in ns.MP.LOG for n in names))
    r = ns.MP.HANDLERS["next"](object())
    check("handler returns MPRemoteCommandHandlerStatusSuccess", r == 0)
    r = ns.MP.HANDLERS["position"](ns.MP._Event(42.25))
    lines = [json.loads(x) for x in out.getvalue().splitlines()]
    check("handlers emit JSON lines", lines == [{"cmd": "next"}, {"cmd": "seek", "ms": 42250}] and r == 0, repr(lines))

    class Bad:
        def positionTime(self): raise RuntimeError("x")
    check("a failing handler returns CommandFailed (200), no exception",
          ns.MP.HANDLERS["position"](Bad()) == 200)


def test_helper_apply():
    ns = fakes()
    covers = []
    h = np.Helper(ns, io.StringIO(), fetch=lambda u: covers.append(u) or b"IMGDATA")
    h.setup()
    c = ns.MP.MPNowPlayingInfoCenter.defaultCenter()
    h.apply({"op": "meta", "title": "Song", "artist": "A", "album": "Alb", "duration": 200.0,
             "cover": "https://i.test/c.jpg"})
    check("meta -> Now Playing dictionary", c.info.get("title") == "Song" and c.info.get("artist") == "A"
          and c.info.get("albumTitle") == "Alb" and c.info.get("playbackDuration") == 200.0
          and c.info.get("MPNowPlayingInfoPropertyMediaType") == 1, repr(c.info))
    h.apply({"op": "state", "playing": True, "position": 12.0, "can_seek": False})
    check("state -> elapsed, rate 1.0, playbackState Playing",
          c.info.get("MPNowPlayingInfoPropertyElapsedPlaybackTime") == 12.0
          and c.info.get("MPNowPlayingInfoPropertyPlaybackRate") == 1.0 and c.state == 1, repr((c.info, c.state)))
    check("can_seek False disables changePlaybackPosition", ("enabled", "position", False) in ns.MP.LOG)
    h.apply({"op": "state", "playing": False, "position": 13.0})
    check("pause -> rate 0.0, Paused", c.info.get("MPNowPlayingInfoPropertyPlaybackRate") == 0.0 and c.state == 2)
    deadline = time.time() + 2
    while h.inbox.empty() and time.time() < deadline:
        time.sleep(0.01)
    msg = h.inbox.get_nowait()
    check("cover downloaded off the main thread", covers == ["https://i.test/c.jpg"] and msg["op"] == "cover")
    h.apply(msg)
    art = c.info.get("artwork")
    check("cover -> MPMediaItemArtwork with an NSImage", art is not None and art.image is not None, repr(c.info))
    check("song data kept with the artwork", c.info.get("title") == "Song")
    h.apply({"op": "cover", "url": "https://old.test/x.jpg", "data": b"IMG"})
    check("a stale cover (other song) is ignored", c.info.get("artwork") is art)
    h.apply({"op": "meta", "title": "S2", "artist": "", "album": "", "duration": 1.0, "cover": ""})
    h.apply({"op": "cover", "url": "", "data": b"nope"})
    check("bad image data -> no artwork, no error", "artwork" not in c.info)
    h.apply({"op": "clear"})
    check("clear -> info None, Stopped", c.info is None and c.state == 3)


def test_helper_run_and_main():
    ns = fakes()
    out = io.StringIO()
    stdin = io.StringIO('{"op":"meta","title":"T","artist":"","album":"","duration":5,"cover":""}\n'
                        'garbage\n[1,2]\n{"op":"evil"}\n{"op":"state","playing":true,"position":1}\n')
    h = np.Helper(ns, out)
    h.setup()
    done = threading.Event()
    threading.Thread(target=lambda: (h.run(stdin, tick=0.01), done.set()), daemon=True).start()
    check("run ends when stdin closes", done.wait(3.0))
    c = ns.MP.MPNowPlayingInfoCenter.defaultCenter()
    seen = [e for e in ns.MP.LOG if e[0] == "info" and e[1] and e[1].get("title") == "T"]
    check("messages applied in order; garbage and unknown ops ignored", seen and c.state == 3 and c.info is None,
          repr(ns.MP.LOG[-4:]))
    r, w = os.pipe()
    rf = os.fdopen(r, "r")
    ns.Foundation.TICKS.clear()
    threading.Timer(0.2, lambda: os.close(w)).start()       # the app "exits" after 0.2 s
    h2 = np.Helper(ns, io.StringIO())
    t0 = time.time()
    h2.run(rf, tick=0.01)
    check("the Cocoa run loop is pumped while waiting, and it stops on EOF",
          len(ns.Foundation.TICKS) >= 3 and time.time() - t0 < 2.0, repr(len(ns.Foundation.TICKS)))

    out = io.StringIO()
    rc = np.helper_main(io.StringIO(""), out, load=lambda: (_ for _ in ()).throw(ImportError("No module named 'MediaPlayer'")))
    msg = json.loads(out.getvalue().splitlines()[0])
    check("no PyObjC in the helper -> error line and exit 1", rc == 1 and "MediaPlayer" in msg.get("error", ""), repr(msg))
    out = io.StringIO()
    ns = fakes()
    rc = np.helper_main(io.StringIO(""), out, load=lambda: ns)
    check("helper_main says ready, exits 0 on EOF", rc == 0 and json.loads(out.getvalue().splitlines()[0]) == {"ready": True})


class FakeProc:
    def __init__(self, lines):
        self.stdout = iter(lines)
        self.stdin = io.StringIO()
        self.waited = False
    def wait(self, timeout=None):
        self.waited = True
        return 0
    def terminate(self): pass


def test_server():
    srv = np.NowPlayingServer(lambda *a: None)
    if sys.platform != "darwin":
        check("not macOS -> start() False, nothing spawned", srv.start() is False and srv.proc is None)
    saved = np.sys.platform
    try:
        np.sys.platform = "darwin"
        srv = np.NowPlayingServer(lambda *a: None, available=lambda: False)
        check("macOS without PyObjC -> off, no error", srv.start() is False and srv.proc is None)
        srv = np.NowPlayingServer(lambda *a: None, available=lambda: True)
        np.sys.frozen = True
        try:
            check("frozen build -> off", srv.start() is False)
        finally:
            del np.sys.frozen
    finally:
        np.sys.platform = saved

    got = []
    proc = FakeProc(['{"ready": true}\n', '{"cmd": "playpause"}\n', 'junk\n', '{"cmd": "rm -rf"}\n',
                     '{"cmd": "seek", "ms": "1500.7"}\n', '{"cmd": "seek", "ms": -5}\n', '{"cmd": "seek", "ms": "x"}\n',
                     '{"error": "apply meta: boom"}\n', '{"cmd": "next"}\n'])
    srv = np.NowPlayingServer(lambda *a: got.append(a), spawn=lambda: proc)
    check("start with a spawner", srv.start(wait=0) is True)
    deadline = time.time() + 2
    while srv.running and time.time() < deadline:
        time.sleep(0.01)
    check("commands dispatched; unknown and malformed ignored",
          got == [("playpause",), ("seek", 1500), ("seek", 0), ("next",)], repr(got))
    check("helper error kept for the log", srv.error == "apply meta: boom")
    check("reader end -> not running", srv.running is False)

    proc = FakeProc([])
    proc.stdout = iter(lambda: time.sleep(0.05) or "", "x")       # never ends on its own
    srv = np.NowPlayingServer(lambda *a: None, spawn=lambda: proc)
    srv.start()
    srv.update(TRACK, 1000, 200000, True, shuffle=True, repeat="track", volume=0.5)
    deadline = time.time() + 2
    while "meta" not in proc.stdin.getvalue() and time.time() < deadline:
        time.sleep(0.01)
    sent = [json.loads(x) for x in proc.stdin.getvalue().splitlines()]
    check("update -> JSON lines to the helper", [m["op"] for m in sent] == ["meta", "state"], repr(sent))
    srv.stop()
    check("stop closes the pipe and waits", proc.stdin.closed and proc.waited)
    srv.update(TRACK, 1, 2, True)
    check("update after stop is harmless", True)


def test_end_to_end_real_process():
    """The real helper process, with the fake PyObjC first on its PYTHONPATH."""
    got = []
    ev = threading.Event()

    def on_cmd(*a):
        got.append(a)
        if len(got) >= 2:
            ev.set()

    def spawn():
        env = dict(os.environ)
        env["PYTHONPATH"] = os.pathsep.join([FAKES, ROOT])
        return subprocess.Popen([sys.executable, "-m", "spt_tui.integrations.macos_nowplaying"], stdin=subprocess.PIPE,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, bufsize=1, env=env,
                                cwd=ROOT)
    srv = np.NowPlayingServer(on_cmd, spawn=spawn)
    check("e2e: helper process starts", srv.start())
    srv.update(dict(TRACK, album={"name": "Alb"}), 1000, 200000, True)
    ok = ev.wait(10.0)
    check("e2e: a 'media key' press in the helper reaches the app (playpause, seek 12.5 s)",
          ok and got == [("playpause",), ("seek", 12500)], repr(got))
    p = srv.proc
    srv.stop()
    check("e2e: helper exits when the app closes its stdin", p.poll() is not None,
          (p.stderr.read() if p.poll() is not None else "still running")[-400:])
    check("e2e: no helper error", srv.error is None, str(srv.error))


ALL = [test_messages_for, test_helper_setup_and_handlers, test_helper_apply, test_helper_run_and_main,
       test_server, test_end_to_end_real_process]


def main():
    for fn in ALL:
        try:
            fn()
        except Exception:
            check(fn.__name__ + " (crashed)", False, traceback.format_exc())
    passed = sum(1 for _, ok, _ in RESULTS if ok)
    print("\n==== SUMMARY (macos_nowplaying) ====")
    print(f"{passed}/{len(RESULTS)} checks passed")
    for name, ok, detail in RESULTS:
        if not ok:
            print("  FAIL:", name)
    return passed == len(RESULTS)


if __name__ == "__main__":
    sys.exit(0 if main() else 1)
