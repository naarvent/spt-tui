"""Resume where you left off: spt_tui/playback/session.py, the pending session of the
mpv-backed providers and the app's save / restore.

Run standalone:  python tests/test_session.py
"""
import _isolate  # noqa: F401
import os, sys, json, asyncio
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from spt_tui import config
from spt_tui.playback import session
from spt_tui.providers.base import Capabilities, ProviderError
from spt_tui.providers.mpv_backed import MpvBackedProvider

RESULTS = []
def check(name, cond, detail=""):
    RESULTS.append((name, bool(cond), detail))
    print(("PASS" if cond else "FAIL"), "-", name, (("  :: " + detail) if detail and not cond else ""))


def tr(i, ms=200000):
    return {"id": f"t{i}", "uri": f"x:track:t{i}", "type": "track", "name": f"Song {i}",
            "artists": [{"name": "Art", "id": "a1", "junk": 1}], "album": {"name": "Alb", "id": "al", "junk": 2},
            "duration_ms": ms, "junk": "dropped"}


class FakePlayer:
    """Just enough of MpvPlayer: a playlist, a position, pause."""
    def __init__(self):
        self.entries, self.cur, self.paused, self.pos, self.running = [], None, True, 0.0, False
        self.calls, self._volume, self.loop, self._next_id = [], 70, "off", 1
        self.load_ok = True
    def unavailable_reason(self): return None
    def is_running(self): return self.running
    def close(self): self.running = False
    def load(self, urls, start=0, paused=False):
        self.calls.append(("load", list(urls), start, paused))
        self.running = True
        self.entries = []
        for u in urls:
            self.entries.append({"filename": u, "id": self._next_id}); self._next_id += 1
        self.cur, self.paused, self.pos = start, paused, 0.0
    def wait_loaded(self, timeout=20.0):
        self.calls.append(("wait",)); return self.load_ok
    def playlist_entries(self):
        return [dict(e, current=(i == self.cur)) for i, e in enumerate(self.entries)]
    def get(self, prop, default=None):
        if prop == "time-pos": return self.pos
        if prop == "path": return self.entries[self.cur]["filename"] if self.cur is not None else None
        return default
    def state(self):
        idle = self.cur is None
        return {"running": self.running, "idle": idle, "paused": self.paused, "position": self.pos,
                "duration": 200.0 if not idle else 0.0, "index": -1 if idle else self.cur, "volume": 70}
    def seek(self, s): self.calls.append(("seek", s)); self.pos = s
    def resume(self): self.calls.append(("resume",)); self.paused = False
    def pause(self): self.paused = True
    def next(self): self.cur = min(self.cur + 1, len(self.entries) - 1)
    def prev(self): self.cur = max(self.cur - 1, 0)
    def set_loop(self, state): self.loop = state
    def take_errors(self): return []
    def append(self, url): self.calls.append(("append", url))
    def insert_at(self, url, index): return None
    def remove_ids(self, ids): return 0


class Prov(MpvBackedProvider):
    name = "fakempv"; display_name = "FakeMpv"
    def __init__(self):
        super().__init__(player=FakePlayer())
        self.fetched = []
    @property
    def capabilities(self): return Capabilities()
    def stream_url(self, track): return "http://s/" + track["id"]
    def fetch_track(self, tid): self.fetched.append(tid); return {}
    def _normalize_track_id(self, uri): return str(uri).split(":")[-1]


def test_module():
    check("on by default", session.enabled({}) and not session.enabled({"resume_session": False}))
    check("no tracks -> no snapshot", session.make_snapshot([], 0, 0) is None)
    snap = session.make_snapshot([tr(i) for i in range(3)], 1, 42000, repeat="context", name="Mix")
    check("snapshot shape", session.valid(snap) and snap["index"] == 1 and snap["position_ms"] == 42000
          and snap["repeat"] == "context" and snap["name"] == "Mix")
    t = snap["tracks"][0]
    check("tracks are slimmed", "junk" not in t and "junk" not in t["album"] and "junk" not in t["artists"][0]
          and t["artists"][0]["name"] == "Art" and t["duration_ms"] == 200000)
    big = session.make_snapshot([tr(i) for i in range(2500)], 2000, 0)
    check("long queues are cut around the current track", len(big["tracks"]) == session.MAX_TRACKS
          and big["tracks"][big["index"]]["id"] == "t2000")
    check("index clamped", session.make_snapshot([tr(1)], 9, 0)["index"] == 0)
    session.save("p:ro/v", snap)
    check("file name is safe", os.path.basename(session.path_for("p:ro/v")) == "session_prov.json")
    check("round trip", session.load("p:ro/v") == snap)
    session.save("p:ro/v", None)
    check("None removes the file", session.load("p:ro/v") is None and not os.path.exists(session.path_for("p:ro/v")))
    for bad, label in (({"version": 99, "tracks": [tr(1)], "index": 0}, "other version"),
                       ({"version": 1, "tracks": [], "index": 0}, "no tracks"),
                       ({"version": 1, "tracks": [{"name": "x"}], "index": 0}, "track without uri"),
                       ({"version": 1, "tracks": [tr(1)], "index": 5}, "index out of range"),
                       ([1, 2], "not a dict")):
        check(f"invalid: {label}", not session.valid(bad))
    open(session.path_for("broken"), "w").write("{nope")
    check("unreadable file ignored", session.load("broken") is None)


def test_provider():
    p = Prov(); pl = p._player
    check("nothing loaded -> no snapshot", p.session_snapshot() is None)
    for i in range(4): p._remember(tr(i))
    p.start_playback(uris=[f"x:track:t{i}" for i in range(4)], offset=None)
    pl.cur, pl.pos = 2, 61.5
    p.repeat("context")
    snap = p.session_snapshot()
    check("snapshot of what plays", snap and [t["id"] for t in snap["tracks"]] == ["t0", "t1", "t2", "t3"]
          and snap["index"] == 2 and snap["position_ms"] == 61500 and snap["repeat"] == "context", str(snap)[:200])

    # A new process: nothing known, nothing loaded.
    q = Prov(); ql = q._player
    check("restore accepted", q.restore_session(json.loads(json.dumps(snap))) is True)
    check("nothing is loaded by restoring", ql.calls == [] and not ql.running)
    pb = q.get_playback()
    check("bar shows the track, paused, at its position", pb.get("item", {}).get("id") == "t2"
          and pb["is_playing"] is False and pb["progress_ms"] == 61500 and pb["repeat_state"] == "context", str(pb)[:200])
    qu = q.queue()
    check("queue lists what follows", qu["currently_playing"]["id"] == "t2" and [t["id"] for t in qu["queue"]] == ["t3"])
    check("an unstarted session is kept on save", q.session_snapshot()["index"] == 2)
    q.seek_ms(90000)
    check("seek before playing moves the resume point", q.get_playback()["progress_ms"] == 90000 and ql.calls == [])
    q.add_to_queue("x:track:t0")
    check("queueing before playing goes right after the track", [t["id"] for t in q.queue()["queue"]] == ["t0", "t3"])
    q.resume()
    check("Play loads the whole queue paused, at the track", ql.calls[0][0] == "load" and ql.calls[0][2] == 2
          and ql.calls[0][3] is True and len(ql.calls[0][1]) == 5, str(ql.calls[:1]))
    check("then seeks and plays", ("seek", 90.0) in ql.calls and ql.calls[-1] == ("resume",) and not ql.paused, str(ql.calls))
    check("repeat restored in mpv", ql.loop == "context")
    check("no metadata request was needed", q.fetched == [])
    check("the session is no longer pending", q._pending is None and q.get_playback().get("item", {}).get("id") == "t2")

    r = Prov(); rl = r._player
    early = dict(snap, position_ms=2000)
    r.restore_session(json.loads(json.dumps(early))); r.resume()
    check("a track that had barely started restarts from 0 (no paused load)", rl.calls[0][3] is False
          and not [c for c in rl.calls if c[0] == "seek"])

    r = Prov(); rl = r._player
    r.restore_session(json.loads(json.dumps(snap))); r.next()
    check("Next on a pending session plays the following track from 0",
          rl.calls[0][2] == 3 and not [c for c in rl.calls if c[0] == "seek"], str(rl.calls))
    r = Prov(); rl = r._player
    r.restore_session(json.loads(json.dumps(snap))); r.play_queue_position(0)
    check("picking a row of the queue view", rl.calls[0][2] == 3)
    r = Prov(); rl = r._player
    r.restore_session(json.loads(json.dumps(snap)))
    try:
        r.play_queue_position(7); ok = False
    except ProviderError:
        ok = True
    check("row that is not there -> ProviderError, session kept", ok and r._pending is not None)
    r._remember(tr(9)); r.start_playback(uris=["x:track:t9"])
    check("playing something else drops the pending session", r._pending is None and len(rl.calls[0][1]) == 1)
    check("…and get_playback is the new track", r.get_playback()["item"]["id"] == "t9")

    r = Prov(); rl = r._player
    rl.load_ok = False
    r.restore_session(json.loads(json.dumps(snap))); r.resume()
    check("if the file never opens, no seek but still unpaused", not [c for c in rl.calls if c[0] == "seek"]
          and rl.calls[-1] == ("resume",))
    check("invalid snapshot refused", Prov().restore_session({"tracks": []}) is False)
    busy = Prov(); busy._remember(tr(1)); busy.start_playback(uris=["x:track:t1"])
    check("not restored over something already loaded", busy.restore_session(json.loads(json.dumps(snap))) is False)


async def test_app():
    from spt_tui.app import SptPy
    snap = session.make_snapshot([tr(i) for i in range(3)], 1, 30000, name="My mix")
    snap["source"] = "Playlist"
    session.save("fakempv", snap)
    prov = Prov()
    prov.has_cached_token = lambda: True
    prov.user_playlists = lambda limit=50, offset=0: {"items": [], "next": None, "total": 0}
    prov.devices = lambda: []
    prov.ensure = lambda: prov

    class TApp(SptPy):
        def __init__(self):
            super().__init__(); self.spotify = prov

    config.LOCAL_CFG = {}
    app = TApp()
    async with app.run_test(size=(120, 36)) as pilot:
        await pilot.pause()
        check("app start hands the session to the provider", prov._pending is not None)
        check("queue context name restored", (getattr(app, "_play_context", None) or {}).get("name") == "My mix")
        for _ in range(100):
            if getattr(app, "_now_internal_track_id", None) == "t1": break
            await asyncio.sleep(0.05)
        check("Now Playing shows the paused track", app._now_internal_track_id == "t1"
              and app._now_internal_is_playing is False and app._now_internal_pos_ms == 30000,
              f"{getattr(app, '_now_internal_track_id', None)} {getattr(app, '_now_internal_pos_ms', None)}")
        prov.resume(); prov._player.pos = 77.0
        app._session_save(force=True)
        saved = session.load("fakempv")
        check("saved while playing (position follows)", saved and saved["position_ms"] == 77000 and saved["name"] == "My mix")
        before = os.path.getmtime(session.path_for("fakempv"))
        app._session_saved_at = 0; app._session_save()
        check("unchanged state is not rewritten", os.path.getmtime(session.path_for("fakempv")) == before)
        prov._player.cur = None                     # queue finished
        app._session_save(force=True)
        check("an empty player keeps the last session file", session.load("fakempv") is not None)
        config.LOCAL_CFG = {"resume_session": False}
        prov._player.cur = 0; prov._player.pos = 5.0
        app._session_save(force=True)
        check("setting off: nothing written", session.load("fakempv")["position_ms"] == 77000)
        check("setting off: nothing restored", app._session_restore() is False)
        config.LOCAL_CFG = {}
    last = session.load("fakempv")
    check("saved on exit", last and last["index"] == 0 and last["position_ms"] == 5000, str(last)[:120])


def main():
    test_module(); test_provider(); asyncio.run(test_app())
    passed = sum(1 for _, ok, _ in RESULTS if ok)
    print(f"\n{passed}/{len(RESULTS)} checks passed")
    sys.exit(0 if passed == len(RESULTS) else 1)

if __name__ == "__main__":
    main()
