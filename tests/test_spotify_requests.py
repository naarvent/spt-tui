"""Fewer Spotify Web API calls (rate limiting, 2026-11-23).

  * playback poll: every 5 s playing / 15 s paused for a remote provider,
    right away after a call that changed the playback and when the song ends;
    local providers (no rate_limit_left) keep polling on every tick;
  * after a 429 the background polls stand still (Retry-After, >= 10 s,
    doubling) and a successful call clears the strikes;
  * spotipy retries a 429 once, not three times in a row;
  * the playlists are not reloaded on every Esc / Help while they are fresh.

Run standalone:  python tests/test_spotify_requests.py
"""
import _isolate  # noqa: F401  (private data dir; before any spt_tui import)
import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from spt_tui.app import playback as PB
from spt_tui.app.library import LibraryMixin
from spt_tui.providers import spotify as SP

RESULTS = []
def check(name, cond, detail=""):
    RESULTS.append((name, bool(cond), detail))
    print(("PASS" if cond else "FAIL"), "-", name, (("  :: " + detail) if detail and not cond else ""))

CLOCK = [1000.0]
PB._mono = lambda: CLOCK[0]


class Remote:
    limited = 0.0
    changed = 0.0
    def rate_limit_left(self): return self.limited
    def state_changed_at(self): return self.changed


class Host(PB.PlaybackMixin):
    def __init__(self, prov):
        self.spotify = prov
        self._now_internal_is_playing = False
        self._now_internal_dur_ms = 200000
        self._pos = 0
    def _cached_pos_ms(self): return self._pos
    def polled(self):
        self._sync_last_mono = CLOCK[0]; self._sync_last_prov = self.spotify


def at(dt):
    CLOCK[0] += dt


def main():
    r = Remote(); h = Host(r)
    check("first poll is always due", h._sync_due())
    h.polled()
    at(2); check("idle: not again after 2 s", not h._sync_due())
    at(12); check("idle: not before 15 s", not h._sync_due())
    at(1.1); check("idle: due after 15 s", h._sync_due())
    h.polled(); h._now_internal_is_playing = True
    at(3); check("playing: not after 3 s", not h._sync_due())
    at(2.1); check("playing: due after 5 s", h._sync_due())
    h.polled(); h._pos = 199500
    at(1.2); check("song ending: due right away", h._sync_due())
    h.polled(); h._pos = 1000; h._now_internal_is_playing = False
    r.changed = CLOCK[0] + 0.1; at(0.5)
    check("after a play/skip/seek: due right away", h._sync_due())
    h.polled(); r.limited = 30.0; at(60)
    check("rate-limited: never due", not h._sync_due())
    r.limited = 0.0
    check("cooldown over: due again", h._sync_due())
    class Local: pass
    hl = Host(Local()); hl.polled(); at(0.1)
    check("local provider: every tick", hl._sync_due())

    # 429 cooldown
    class E(Exception):
        http_status = 429
        def __init__(self, retry=None): self.headers = {"Retry-After": str(retry)} if retry is not None else {}
    SP._COOLDOWN.update(until=0.0, strikes=0)
    w1 = SP.note_rate_limited(E()); w2 = SP.note_rate_limited(E()); w3 = SP.note_rate_limited(E(120))
    check("cooldown grows: 10, 20, Retry-After 120", (w1, w2, w3) == (10, 20, 120), str((w1, w2, w3)))
    check("rate_limit_left counts down", 100 < SP.rate_limit_left() <= 120.01, str(SP.rate_limit_left()))

    class Fake:
        def __init__(self): self.n = 0
        def current_playback(self):
            self.n += 1
            if self.n == 1: raise E(3)
            return {}
        def next_track(self): return None
    SP._COOLDOWN.update(until=0.0, strikes=0)
    px = SP._SpotifyProxy(Fake())
    try:
        px.current_playback(); raised = False
    except E:
        raised = True
    check("a 429 through the proxy starts the cooldown", raised and SP.rate_limit_left() > 0)
    px.current_playback()
    check("a good call clears the strikes", SP._COOLDOWN["strikes"] == 0)
    before = SP.state_changed_at()
    import time; time.sleep(0.01)
    px.next_track()
    check("a mutating call is noted", SP.state_changed_at() > before)
    px.current_playback()
    check("a read is not", SP.state_changed_at() > before and SP.state_changed_at() <= time.monotonic())
    check("spotipy retries a 429 only once", SP.SPOTIPY_KW.get("status_retries") == 1)
    SP._COOLDOWN.update(until=0.0, strikes=0)

    # the badge on the Now Playing line
    class RL:
        v = 0.0
        def rate_limit_left(self): return self.v
    hb = Host(RL())
    check("no badge without a cooldown", hb._rate_limit_badge() == ("", ""))
    hb.spotify.v = 17.4
    plain, mk = hb._rate_limit_badge()
    check("badge counts the seconds", "17 s" in plain and "$warning" in mk, plain)
    hb.spotify = object()
    check("no badge for a local provider", hb._rate_limit_badge() == ("", ""))

    # playlists freshness
    class L(LibraryMixin):
        def __init__(self): self.loads = 0; self.playlists_cache = []
        def _load_playlists(self, force=False):
            self.loads += 1; self.playlists_cache = [{"id": 1}]; self._playlists_loaded_mono = time.monotonic()
    lib = L()
    lib._load_playlists_if_stale(); lib._load_playlists_if_stale(); lib._load_playlists_if_stale()
    check("fresh list: one load for three menu visits", lib.loads == 1, str(lib.loads))
    lib._playlists_loaded_mono -= 400
    lib._load_playlists_if_stale()
    check("stale list: reloaded", lib.loads == 2, str(lib.loads))

    okc = sum(1 for _, c, _ in RESULTS if c)
    print(f"{okc}/{len(RESULTS)} checks passed")
    sys.exit(0 if okc == len(RESULTS) else 1)


if __name__ == "__main__":
    main()
