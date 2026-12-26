"""1.2: no lyrics while Spotify plays, yt-dlp's release signature, stream availability, stand-in videos."""
import _isolate  # noqa: F401
import asyncio
import json
import os
import sys
import threading
import types

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from spt_tui import config  # noqa: E402
from spt_tui.app import SptPy as SpotifyTUI  # noqa: E402
from spt_tui.playback import stream_cache  # noqa: E402
from spt_tui.providers import ytmusic  # noqa: E402
from spt_tui.youtube.ytdlp_signature import verify  # noqa: E402

R = []


def check(name, cond, detail=""):
    R.append(bool(cond))
    print(("PASS" if cond else "FAIL"), "-", name, f"  :: {detail}" if detail and not cond else "")


# --- signature (a real release's files)
D = os.path.join(ROOT, "tests", "data")
sums = open(os.path.join(D, "ytdlp-SHA2-256SUMS"), "rb").read()
sig = open(os.path.join(D, "ytdlp-SHA2-256SUMS.sig"), "rb").read()
check("a real yt-dlp signature is accepted", verify(sums, sig))
check("one changed byte in the checksums is refused", not verify(sums.replace(b"0", b"1", 1), sig))
bad = bytearray(sig); bad[-1] ^= 1
check("a changed signature is refused", not verify(sums, bytes(bad)))
check("rubbish is refused, not a crash", not any(verify(sums, x) for x in (b"", b"\x89", b"-----BEGIN PGP", sig[:40], sig + b"x", b"\xff" * 600)))

# --- available_at
slept = []
def wait(at): stream_cache._wait_available({"available_at": at}, now=lambda: 1000.0, sleep=slept.append)
wait(None); wait("x"); wait(990)
check("a stream already available is not waited for", slept == [])
wait(1010)
check("one that starts in 10 s is waited for", slept == [10.5], slept)
try:
    wait(5000); ok = False
except RuntimeError:
    ok = True
check("a wait of an hour is an error, not a frozen worker", ok and len(slept) == 1)


# --- stand-ins
class Lib:
    def __init__(self): self.marks = set()
    def clear_unavailable(self, u): self.marks.discard(u)
    def mark_unavailable(self, u, r): self.marks.add(u)
    def record_played(self, t): pass


def yt(cands):
    p = ytmusic.YTMusicProvider.__new__(ytmusic.YTMusicProvider)
    p._meta_lock, p._fail_streak, p.library, p._notices, p._known = threading.RLock(), [], Lib(), [], {}
    p.offline = None; p.queued = []; p.searches = 0
    def search(q, kind="track", lax=False): p.searches += 1; return cands
    p.import_search = search
    p.add_to_queue = p.queued.append
    return p


def song(i, name="Blue Sky", artist="Band", ms=200000):
    return {"id": i, "uri": f"ytmusic:track:{i}", "name": name, "artists": [{"name": artist}], "album": {"name": "A"}, "duration_ms": ms}


def settle():
    for t in list(threading.enumerate()):
        if t.name == "spt-standin": t.join(5)


path = os.path.join(config.CACHE_DIR, ytmusic.YTMusicProvider.STANDINS_FILE)
p = yt([song("dead"), song("cover", artist="Other"), song("live", name="Blue Sky (Live)", ms=320000), song("good")])
p.on_track_error(song("dead"), "x"); settle()
check("a dead video: the same song from another one plays next", p.queued == ["ytmusic:track:dead"] and p._standins() == {"dead": "good"}, p._standins())
check("…its watch URL is the other one's", p.stream_url(song("dead")).endswith("good"))
check("…the song is not left marked unavailable", not p.library.marks and any("gone from YouTube" in n for n in p._notices), p._notices)
check("…nothing is kept until it plays", not os.path.exists(path))
p.on_track_started(song("dead"))
check("…then it is", json.load(open(path)) == {"dead": "good"} and yt([])._standins() == {"dead": "good"})
p.on_track_error(song("dead"), "x"); settle()
check("a stand-in that fails too is dropped, no loop", p._standins() == {} and p.searches == 1 and p.library.marks, p.searches)
p = yt([song("cover", artist="Other")]); os.remove(path)
p.on_track_error(song("z"), "x"); settle()
check("nothing alike: the song stays marked", p.queued == [] and p.library.marks == {"ytmusic:track:z"})
p = yt([song("good")])
for i in range(6): p.on_track_error(song(f"d{i}"), "x")
settle()
check("everything failing at once is no reason to look for videos", p.searches <= 2, p.searches)


# --- lyrics
class Fake:
    name, display_name = "spotify", "Spotify"
    def __getattr__(self, n): raise AttributeError(n)


async def lyrics():
    app = SpotifyTUI()
    fetched = []
    app._fetch_synced_lyrics = lambda **k: (fetched.append(k), ([(0, "la la la")], "found"))[1]
    app._find_local_lyrics = lambda *a: fetched.append("local")
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.pause(0.3)
        real = app.spotify
        def text(): return str(app.lyrics_box.render())
        app._bar_last_track = {"id": "t1", "uri": "x:track:t1", "name": "Song", "artists": [{"name": "A"}], "duration_ms": 1000}
        for name, blocked in (("spotify", True), ("ytmusic", False), ("subsonic", False), ("local", False)):
            app.spotify = types.SimpleNamespace(name=name, display_name=name)
            fetched.clear()
            app._open_lyrics_view()
            for _ in range(20):
                await pilot.pause(0.1)
                if blocked or fetched: break
            await pilot.pause(0.5)
            if blocked:
                check("Spotify: a notice that names Spotify, in the lyrics view", "Spotify's doing" in text() or "cosa de Spotify" in text(), text()[-300:])
                app._start_lyrics_load(force=True); await pilot.pause(0.5)
                check("Spotify: nothing is asked for, not even on Ctrl+R", fetched == [], fetched)
            else:
                check(f"{name}: lyrics as always", bool(fetched) and "la la la" in text() and "doing" not in text(), (fetched, text()[-200:]))
            app._leave_lyrics_mode()
        app.spotify = real
asyncio.run(lyrics())

print(f"{sum(R)}/{len(R)} checks passed")
sys.exit(0 if all(R) else 1)
