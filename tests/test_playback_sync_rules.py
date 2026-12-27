"""The rules of the playback poll: back-off while offline, answers that arrive too late or
must not be believed, and what is remembered of the last real one."""
import _isolate  # noqa: F401  (first: isolates the config and data folders)
import sys
import time

from spt_tui.app import playback as PB

CLOCK = [1000.0]
PB._mono = lambda: CLOCK[0]
results = []


def check(name, cond, detail=""):
    results.append((name, bool(cond)))
    print(("PASS" if cond else "FAIL") + " - " + name + ("" if cond else f"   :: {detail}"))


class Prov:
    net_fails = 0

    def __init__(self):
        self.answers, self.history = [], []

    def get_playback(self):
        return self.answers.pop(0) if self.answers else {}

    def recently_played(self, limit=1):
        return {"items": self.history}


class Host(PB.PlaybackMixin):
    def __init__(self):
        self.spotify = Prov()
        self.said, self.polls = [], 0
        self._now_internal_track_id = None
        self._now_internal_is_playing = False
        self._now_internal_pos_ms = self._now_internal_dur_ms = 0
        self._now_internal_last_wall_ms = 0.0
        self.answer = ({"id": "a"}, 1000, 2000, True)
        self.during = lambda: None

    def fetch(self):
        self.polls += 1
        self.during()
        return self.answer

    def _notify_from_thread(self, message, **kw):
        self.said.append(message)

    def _show_provider_notices(self, prov): pass
    def _session_save(self, prov=None): pass
    def _scrobble_tick(self, *a): pass
    def _refresh_playing_highlight(self): pass
    def _update_now_bar(self): pass
    def call_from_thread(self, fn, *a, **k): fn(*a, **k)


def sync(host):
    """One forced poll, waited for."""
    host._sync_playback(force=True)
    end = time.time() + 3
    lock = getattr(host, "_sync_worker_lock", None)
    while lock is not None and lock.locked() and time.time() < end:
        time.sleep(0.005)


def test_backoff():
    h = Host()
    delays = []
    for fails in range(1, 7):
        h.spotify.net_fails = fails
        h._sync_backoff(h.spotify)
        delays.append(h._sync_skip_until - CLOCK[0])
    check("the wait doubles up to 30 s", delays == [3.0, 6.0, 12.0, 24.0, 30.0, 30.0], delays)
    check("...and is announced once", len(h.said) == 1, h.said)
    h._get_current_or_last_track = h.fetch
    sync(h)
    check("no poll while waiting, not even a forced one", h.polls == 0)
    h.spotify.net_fails = 0
    h._sync_backoff(h.spotify)
    h._sync_backoff(h.spotify)
    check("back online: the wait is gone and it is said once", h._sync_skip_until == 0.0 and len(h.said) == 2, h.said)


def test_late_answers():
    h = Host(); h._get_current_or_last_track = h.fetch
    sync(h)
    check("a normal answer is applied", h._now_internal_track_id == "a" and h._now_internal_pos_ms == 1000)

    h = Host(); h._get_current_or_last_track = h.fetch
    h.during = lambda: h._run_playback_call(lambda: None, resync_after=None)
    sync(h)
    check("a call that changes nothing on screen keeps the answer", h._now_internal_track_id == "a")

    h = Host(); h._get_current_or_last_track = h.fetch
    h.during = lambda: h._latest_call("seek", lambda: None, resync_after=None)
    sync(h)
    check("...the same for a latest-wins call", h._now_internal_track_id == "a")

    h = Host(); h._get_current_or_last_track = h.fetch
    h.during = lambda: h._latest_call("seek", lambda: None, resync_after=0.0)
    sync(h)
    check("an answer asked before the user's seek is dropped", h._now_internal_track_id is None,
          h._now_internal_track_id)
    CLOCK[0] += 1
    h.during = lambda: None
    sync(h)
    check("...and the next poll is applied", h._now_internal_track_id == "a")

    h = Host(); h._get_current_or_last_track = h.fetch
    h.during = lambda: setattr(h, "spotify", Prov())
    sync(h)
    check("the answer of a provider switched away is dropped", h._now_internal_track_id is None)


def test_memory():
    h = Host()
    h.spotify.history = [{"track": {"id": "old", "duration_ms": 500}}]
    item, pos, dur, playing = h._get_current_or_last_track()
    check("nothing playing: the last played song, stopped", (item["id"], pos, dur, playing) == ("old", 0, 500, False))
    h.spotify.history = []
    item, *_ = h._get_current_or_last_track()
    check("...asked once: the next empty answer reuses it", item["id"] == "old")
    h.spotify = Prov()
    h._bar_last_track = None
    item, *_ = h._get_current_or_last_track()
    check("another provider does not inherit it", item is None, item)


test_backoff()
test_late_answers()
test_memory()
print(f"{sum(ok for _, ok in results)}/{len(results)} checks passed")
sys.exit(0 if all(ok for _, ok in results) else 1)
