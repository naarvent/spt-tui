"""ListenBrainz scrobbling (spt_tui/integrations/scrobble.py). No network: fake HTTP session.

Run standalone:  python tests/test_scrobble.py
"""
import _isolate  # noqa: F401
import os, sys, json, tempfile
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from spt_tui.integrations import scrobble as S

RESULTS = []
def check(name, cond, detail=""):
    RESULTS.append((name, bool(cond), detail))
    print(("PASS" if cond else "FAIL"), "-", name, (("  :: " + detail) if detail and not cond else ""))


def tr(i=1, ms=200000, artists=("Alpha",), album="Alb"):
    return {"id": f"t{i}", "uri": f"ytmusic:track:t{i}", "name": f"Song {i}", "duration_ms": ms,
            "artists": [{"name": a} for a in artists], "album": {"name": album}}


class Resp:
    def __init__(self, code=200, data=None): self.status_code = code; self._d = data or {}; self.content = b"x"
    def json(self): return self._d

class FakeHTTP:
    def __init__(self): self.posts = []; self.gets = []; self.mode = "ok"
    def post(self, url, headers=None, json=None, timeout=None):
        if self.mode == "down": raise ConnectionError("x")
        self.posts.append((url, headers, json))
        return Resp({"ok": 200, "401": 401, "500": 500}[self.mode], {"error": "Invalid token"})
    def get(self, url, headers=None, timeout=None):
        self.gets.append(url)
        if self.mode == "down": raise ConnectionError("x")
        return Resp(200, {"valid": self.mode == "ok", "user_name": "teo", "message": "Token invalid."})


class Clock:
    def __init__(self): self.t = 1_700_000_000.0
    def time(self): return self.t
    def tick(self, s): self.t += s


def make(http=None, token="TOK"):
    http = http or FakeHTTP(); clk = Clock(); errs = []
    d = tempfile.mkdtemp(prefix="scr_")
    s = S.Scrobbler(client_factory=lambda: S.ListenBrainzClient(token, session=http) if token else None,
                    queue_path=os.path.join(d, "q.json"), now=clk.time, mono=clk.time, threaded=False,
                    on_error=errs.append)
    return s, http, clk, errs


def play(s, clk, track, seconds, step=1.5, provider="ytmusic", start_pos=0):
    pos = start_pos
    n = int(seconds / step)
    for _ in range(n):
        s.update(provider, track, int(pos * 1000), track["duration_ms"], True)
        clk.tick(step); pos += step
    return pos


def listens(http): return [p[2] for p in http.posts if p[2]["listen_type"] != "playing_now"]
def nows(http): return [p[2] for p in http.posts if p[2]["listen_type"] == "playing_now"]


def test_rules():
    check("half of a short track", S.due_ms(200000) == 100000)
    check("four minutes cap", S.due_ms(20 * 60 * 1000) == 240000)
    check("under 30 s never counts", S.due_ms(20000) is None)
    check("unknown length: four minutes", S.due_ms(0) == 240000)
    m = S.track_metadata(tr(1, artists=("A", "B")), "ytmusic")
    check("metadata", m["artist_name"] == "A, B" and m["track_name"] == "Song 1" and m["release_name"] == "Alb"
          and m["additional_info"]["artist_names"] == ["A", "B"] and m["additional_info"]["duration_ms"] == 200000
          and m["additional_info"]["music_service"] == "music.youtube.com"
          and m["additional_info"]["origin_url"].endswith("watch?v=t1"), str(m))
    check("no artist -> not scrobblable", S.track_metadata({"name": "x", "artists": []}) is None)
    check("no title -> not scrobblable", S.track_metadata({"artists": [{"name": "a"}]}) is None)
    check("local files carry no service", "music_service" not in S.track_metadata(tr(), "local")["additional_info"])


def test_settings():
    os.environ.pop("SPT_SCROBBLE", None)
    check("on by default", S.enabled({}) is True and S.enabled({"scrobble": False}) is False)
    old = os.environ.get("SPT_SCROBBLE"); os.environ["SPT_SCROBBLE"] = "off"
    check("SPT_SCROBBLE=off wins", S.enabled({"scrobble": True}) is False)
    os.environ["SPT_SCROBBLE"] = "off"
    check("default providers", S.providers_enabled({}) == ("ytmusic", "local"))
    check("configured providers", S.providers_enabled({"scrobble_providers": ["Spotify", " local "]}) == ("spotify", "local"))
    class Store:
        def __init__(self): self.d = {}
        def get(self, a): return self.d.get(a)
        def set(self, a, v): self.d[a] = v; return "keyring"
    st = Store()
    check("no token", S.resolve_token(st, env={}) == (None, None))
    check("store", S.store_token("  abc ", st) == "keyring" and st.d == {"listenbrainz": "abc"})
    check("empty not stored", S.store_token("  ", st) is None)
    check("keyring", S.resolve_token(st, env={}) == ("abc", "keyring"))
    check("env wins", S.resolve_token(st, env={S.TOKEN_ENV: "E"}) == ("E", "env"))


def test_listen():
    s, http, clk, _ = make()
    t = tr(1)
    play(s, clk, t, 3)
    check("now playing sent once at the start", len(nows(http)) == 1 and not listens(http))
    check("authorised with the token", http.posts[0][1]["Authorization"] == "Token TOK"
          and http.posts[0][0].endswith("/1/submit-listens"))
    play(s, clk, t, 90, start_pos=3)
    check("not yet before half", not listens(http))
    play(s, clk, t, 12, start_pos=93)
    L = listens(http)
    check("listen sent after half the track", len(L) == 1 and L[0]["listen_type"] == "single"
          and L[0]["payload"][0]["listened_at"] == 1_700_000_000, str(L)[:200])
    play(s, clk, t, 60, start_pos=105)
    check("…and only once", len(listens(http)) == 1 and s.sent == 1)

    s, http, clk, _ = make()
    t = tr(2)
    s.update("ytmusic", t, 0, t["duration_ms"], True); clk.tick(1.5)
    for pos in (150, 160, 170, 180, 190):          # seeking around, 7.5 s of real play
        s.update("ytmusic", t, pos * 1000, t["duration_ms"], True); clk.tick(1.5)
    check("seeking to the end is not a listen", not listens(http))

    s, http, clk, _ = make()
    t = tr(2)
    play(s, clk, t, 200, step=30.0, provider="spotify")    # Spotify polled every 30 s
    check("slow poll (30 s): the song still counts as a listen", len(listens(http)) == 1, str(s._played_s))
    s, http, clk, _ = make()
    t = tr(2)
    s.update("ytmusic", t, 0, t["duration_ms"], True); clk.tick(30)
    s.update("ytmusic", t, 170000, t["duration_ms"], True)      # a 170 s jump in 30 s: a seek
    check("a seek during a slow poll counts only the capped wall time", s._played_s <= S.MAX_TICK_S, str(s._played_s))

    s, http, clk, _ = make()
    t = tr(3)
    play(s, clk, t, 60)
    for _ in range(100):                            # paused for 150 s
        s.update("ytmusic", t, 60000, t["duration_ms"], False); clk.tick(1.5)
    check("paused time does not count", not listens(http))
    play(s, clk, t, 45, start_pos=60)
    check("…it counts again after resuming", len(listens(http)) == 1)

    s, http, clk, _ = make()
    t = tr(4)
    play(s, clk, t, 30); clk.tick(3600)             # laptop suspended
    play(s, clk, t, 30, start_pos=30)
    check("a long gap between polls is capped", not listens(http))

    s, http, clk, _ = make()
    s.update("ytmusic", tr(5), 30000, 200000, False)
    check("a track only shown (paused at start) is not announced", not http.posts)
    play(s, clk, tr(6, ms=20000), 20)
    check("a 20 s track is announced but never a listen", len(nows(http)) == 1 and not listens(http))
    play(s, clk, {"id": "x", "uri": "u", "name": "", "artists": [], "duration_ms": 200000}, 150)
    check("a track without title/artist sends nothing", len(http.posts) == 1)

    s, http, clk, _ = make()
    t = tr(7, ms=100000)
    play(s, clk, t, 99)
    play(s, clk, t, 60, start_pos=0)                # repeat-one: same track again
    check("the same track on repeat is a second listen", len(listens(http)) == 2, str(len(listens(http))))
    a, b = tr(8), tr(9)
    s2, http2, clk2, _ = make()
    play(s2, clk2, a, 110); play(s2, clk2, b, 110)
    check("two tracks, two listens, two now-playing", len(listens(http2)) == 2 and len(nows(http2)) == 2)


def test_offline_queue():
    s, http, clk, errs = make()
    http.mode = "down"
    play(s, clk, tr(1), 110); play(s, clk, tr(2), 110)
    check("offline: listens are kept on disk", s.queued() == 2 and s.sent == 0 and not errs)
    http.mode = "500"
    play(s, clk, tr(3), 110)
    check("server error: kept too", s.queued() == 3)
    http.mode = "ok"
    play(s, clk, tr(4), 110)
    L = listens(http)
    last = [x for x in L if len(x["payload"]) == 4]
    check("back online: everything goes in one import batch", last and last[-1]["listen_type"] == "import"
          and s.queued() == 0 and s.sent == 4, f"{s.queued()} {s.sent}")
    times = [p["listened_at"] for p in last[-1]["payload"]]
    check("with their original times, in order", times == sorted(times) and len(set(times)) == 4)

    s, http, clk, errs = make()
    http.mode = "401"
    play(s, clk, tr(1), 110)
    check("refused token: reported once, listen kept, scrobbling paused", len(errs) == 1 and s._dead and "401" in errs[0])
    n = len(http.posts)
    play(s, clk, tr(2), 110)
    check("no more requests until the token changes", len(http.posts) == n)
    http.mode = "ok"; s.reset_client()
    play(s, clk, tr(3), 110)
    check("new token: it works again", s.sent >= 1 and not s._dead)

    s, http, clk, errs = make(token=None)
    play(s, clk, tr(1), 150)
    check("no token: nothing sent, nothing queued, no error", not http.posts and s.queued() == 0 and not errs)

    s, http, clk, _ = make()
    open(s._queue_path, "w").write("{broken")
    play(s, clk, tr(1), 110)
    check("a broken queue file does not stop a listen", s.sent == 1)
    json.dump([{"listened_at": 1, "track_metadata": {"artist_name": "a", "track_name": "b"}}], open(s._queue_path, "w"))
    s.flush()
    check("flush sends what is waiting", s.sent == 2 and s.queued() == 0)


def test_client():
    http = FakeHTTP(); c = S.ListenBrainzClient("TOK", session=http)
    check("valid token -> user name", c.validate() == (True, "teo"))
    http.mode = "401"
    check("invalid token -> reason", c.validate() == (False, "Token invalid."))
    http.mode = "down"
    ok, why = c.validate()
    check("unreachable -> readable reason", ok is False and "ConnectionError" in why)


class PickyHTTP(FakeHTTP):
    """ListenBrainz that answers 400 to any request carrying track 'Song 2'."""
    def post(self, url, headers=None, json=None, timeout=None):
        self.posts.append((url, headers, json))
        names = [p["track_metadata"]["track_name"] for p in (json or {}).get("payload", [])]
        if "Song 2" in names:
            return Resp(400, {"error": "bad listen"})
        if self.mode == "401":
            return Resp(401, {"error": "Invalid token"})
        return Resp(200, {})


def test_bad_listen_does_not_block():
    """One malformed listen (400) used to pause all scrobbling and, kept at the
    head of the queue, block every later listen for ever."""
    s, http, clk, errs = make(http=PickyHTTP())
    q = [{"listened_at": 100 + i, "track_metadata": {"artist_name": "a", "track_name": f"Song {i}"}}
         for i in (1, 2, 3)]
    json.dump(q, open(s._queue_path, "w"))
    s.flush()
    check("400 on one listen: scrobbling is not paused", not s._dead and not errs, f"errs={errs}")
    check("400 on one listen: the others are sent", s.sent == 2, f"sent={s.sent}")
    check("400 on one listen: the bad one is dropped, queue empty", s.queued() == 0, f"q={s.queued()}")
    play(s, clk, tr(5), 110)
    check("later listens keep going", s.sent == 3, f"sent={s.sent}")

    s, http, clk, errs = make(http=PickyHTTP())
    http.mode = "401"
    json.dump(q, open(s._queue_path, "w"))
    s.flush()
    check("401 still pauses scrobbling and keeps the listens", s._dead and s.queued() == 3,
          f"dead={s._dead} q={s.queued()}")


def test_lastfm_invalid_parameters_is_dropped():
    from spt_tui.integrations import lastfm as L
    class H:
        def __init__(self): self.calls = []
        def post(self, url, data=None, headers=None, timeout=None):
            self.calls.append(dict(data))
            if any(v == "Song 2" for k, v in data.items() if k.startswith("track")):
                return Resp(200, {"error": 6, "message": "Invalid parameters"})
            return Resp(200, {"scrobbles": {}})
    h = H(); d = tempfile.mkdtemp(prefix="scr_"); errs = []
    s = S.Scrobbler(client_factory=lambda: L.LastfmClient("K", "S", "SK", session=h),
                    queue_path=os.path.join(d, "q.json"), threaded=False, on_error=errs.append,
                    label="lastfm")
    q = [{"listened_at": 100 + i, "track_metadata": {"artist_name": "a", "track_name": f"Song {i}"}}
         for i in (1, 2, 3)]
    json.dump(q, open(s._queue_path, "w"))
    s.flush()
    check("Last.fm error 6: the queue is not stuck", s.queued() == 0, f"q={s.queued()}")
    check("Last.fm error 6: the good listens are sent", s.sent == 2 and not s._dead and not errs,
          f"sent={s.sent} dead={s._dead} errs={errs}")


def main():
    test_rules(); test_settings(); test_listen(); test_offline_queue(); test_client()
    test_bad_listen_does_not_block(); test_lastfm_invalid_parameters_is_dropped()
    passed = sum(1 for _, ok, _ in RESULTS if ok)
    print(f"\n{passed}/{len(RESULTS)} checks passed")
    sys.exit(0 if passed == len(RESULTS) else 1)

if __name__ == "__main__":
    main()
