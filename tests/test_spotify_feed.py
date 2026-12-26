"""librespot 0.8.0 refuses ``uris`` (403 Restriction violated): the list is played one by one,
each song inside its album and the next one queued near the end. Fakes only, no network.

Run standalone:  python tests/test_spotify_feed.py
"""
import _isolate  # noqa: F401  (private data dir; before any spt_tui import)
import os
import sys
import threading

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from spt_tui.providers.spotify import SpotifyProvider  # noqa: E402

RESULTS = []
def check(name, cond, detail=""):
    RESULTS.append((name, bool(cond), detail))
    print(("PASS" if cond else "FAIL"), "-", name, (("  :: " + str(detail)) if detail and not cond else ""))


class Refused(Exception):
    http_status = 403


class Device:
    """A librespot: refuses uris, keeps its queue when another context is played."""
    def __init__(self, refuses=True):
        self.refuses, self.cur, self.queue, self.plays, self.bad = refuses, None, [], [], 0

    def start_playback(self, device_id=None, context_uri=None, uris=None, offset=None, position_ms=None):
        if uris and self.refuses:
            self.bad += 1
            raise Refused("Player command failed: Restriction violated, reason: UNKNOWN")
        self.plays.append((context_uri, uris, offset, position_ms))
        self.cur = uris[0] if uris else offset["uri"]

    def track(self, sid):
        return {"album": {"uri": f"spotify:album:of-{sid}"}}

    def add_to_queue(self, uri, device_id=None):
        self.queue.append(uri)

    def next_track(self):
        self.cur = self.queue.pop(0) if self.queue else "spotify:track:album-goes-on"


def make(dev):
    p = SpotifyProvider.__new__(SpotifyProvider)
    p.ensure = lambda: dev
    p._dev_cache = p._vol_dev_cache = None
    p._active_device_id = lambda: "dev1"
    return p


def T(*names):
    return [f"spotify:track:{n}" for n in names]


def poll(p, dev, progress, dur=200000, playing=True):
    p.play_window_tick({"uri": dev.cur}, progress, dur, playing)
    for t in list(threading.enumerate()):
        if t.name == "spt-play-feed":
            t.join(5)


dev = Device(); p = make(dev)
p.start_playback(uris=T("a", "b", "c"), position_ms=5000)
check("refused list: the song plays inside its album",
      dev.plays == [("spotify:album:of-a", None, {"uri": "spotify:track:a"}, 5000)], dev.plays)
poll(p, dev, 6000)
check("nothing queued early", dev.queue == [] and p.feed_waiting(), dev.queue)
poll(p, dev, 190000, playing=False)
check("nothing queued while paused", dev.queue == [])
poll(p, dev, 180000); poll(p, dev, 185000)
check("the next one is queued once, near the end", dev.queue == T("b") and not p.feed_waiting(), dev.queue)
dev.next_track(); poll(p, dev, 1000)
check("the list follows the song that came next", p._feed["idx"] == 1 and p.feed_waiting())
p.next()
check("next: the next of the list, not of the album", dev.cur == "spotify:track:c", dev.cur)
p.prev()
check("previous: the one before in the list", dev.cur == "spotify:track:b", dev.cur)
p.start_playback(uris=T("x", "y"))
check("the second play does not try the refused way again", dev.bad == 1, dev.bad)

# picked something else with a song already queued: that one still plays, and the new list goes on
poll(p, dev, 190000)
p.start_playback(uris=T("m", "n"))
dev.next_track(); poll(p, dev, 1000)
check("a song left in the device's queue does not end the new list",
      dev.cur == "spotify:track:y" and p._feed is not None)
poll(p, dev, 190000); dev.next_track()
check("after it, the new list", dev.cur == "spotify:track:n", dev.cur)
poll(p, dev, 1000); poll(p, dev, 190000)
check("at the last song it stops following", p._feed is None and dev.queue == [])

dev = Device(); p = make(dev)
p.start_playback(uris=T("a", "b", "c"))
poll(p, dev, 190000)
p.next()
check("next with the next one already queued uses the device's queue", dev.cur == "spotify:track:b" and len(dev.plays) == 1)
poll(p, dev, 1000); poll(p, dev, 190000); p.prev()
check("previous with one queued keeps the order it will really have",
      p._feed["list"] == T("a", "c", "b") and p._feed["idx"] == 0 and p._feed["queued"] == 1, p._feed)

dev = Device(); p = make(dev)
p.start_playback(uris=T("d", "d", "e"))
poll(p, dev, 190000); dev.next_track(); poll(p, dev, 1000)
check("the same song twice in a row is told apart", p._feed["idx"] == 1, p._feed)
dev.cur = "spotify:track:phone"; poll(p, dev, 1000)
check("another song from another app ends it", p._feed is None)

dev = Device(); p = make(dev)
p.start_playback(uris=T(*[f"s{i}" for i in range(250)]))
check("a long list is followed whole", len(p._feed["list"]) == 250 and p._play_tail is None)
p._last_shuffle = True
poll(p, dev, 190000)
check("shuffle keeps every song", sorted(p._feed["list"]) == sorted(T(*[f"s{i}" for i in range(250)])))

dev = Device(refuses=False); p = make(dev)
p.start_playback(uris=T("a", "b"))
check("a device that takes lists gets the list", dev.plays[0][1] == T("a", "b") and p._feed is None)

# a song the user adds, repeat, several skips between two polls
dev = Device(); p = make(dev)
p.start_playback(uris=T("a", "b", "c"))
p.add_to_queue("spotify:track:mine")
check("a song the user queues comes first and is in the queue view",
      p.feed_upcoming() == T("mine", "b", "c"), p.feed_upcoming())
dev.next_track(); poll(p, dev, 1000)
check("and does not end the list", p._feed is not None and p.feed_upcoming() == T("b", "c"))
p.add_to_queue("spotify:track:m2"); p.add_to_queue("spotify:track:m3")
dev.next_track(); dev.next_track(); poll(p, dev, 1000)
check("skipped quickly past two queued songs", p.feed_upcoming() == T("b", "c"), p._feed)
p.next(); p.next()
p._last_repeat = "context"
p.next()
check("repeat list: the list starts again", dev.cur == "spotify:track:a", dev.cur)

# A device that fails to do something is not Spotify asking to slow down.
from spt_tui.providers import spotify as SP  # noqa: E402
from spotipy.exceptions import SpotifyException  # noqa: E402


class Fails:
    def __init__(self, reason): self.reason = reason
    def _go(self, *a, **k): raise SpotifyException(429, -1, "x", reason=self.reason)
    transfer_playback = current_playback = _go


def cooldown(reason, call):
    SP._COOLDOWN.update(until=0.0, strikes=0)
    try:
        getattr(SP._SpotifyProxy(Fails(reason)), call)("d")
    except SpotifyException:
        pass
    left = SP.rate_limit_left()
    SP._COOLDOWN.update(until=0.0, strikes=0)
    return left > 0


check("a device that fails a transfer (500) does not pause Spotify", not cooldown("too many 500 error responses", "transfer_playback"))
check("Spotify failing a read does", cooldown("too many 500 error responses", "current_playback"))
check("a real limit on a transfer does", cooldown("too many 429 error responses", "transfer_playback"))

bad = [r for r in RESULTS if not r[1]]
print(f"\n{len(RESULTS) - len(bad)}/{len(RESULTS)} checks passed")
sys.exit(1 if bad else 0)
