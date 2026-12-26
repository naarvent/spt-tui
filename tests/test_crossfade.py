"""Crossfade (spt_tui/playback/crossfade.py) with fake mpv players and a fake clock.

Pinned: nothing happens with crossfade off, a paused player, a short song,
repeat-one / nothing next, or far from the end; near the end the tail opens the
SAME song at the right position, the main player moves to the next entry, the
volumes ramp (main up, tail down) and end at the user's volume, the tail is
closed; once per song; a tail that does not open in time -> normal transition
(the main player is left alone).

Run standalone:  python tests/test_crossfade.py
"""
import _isolate  # noqa: F401  (private data dir; before any spt_tui import)
import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from spt_tui.playback import crossfade as C

RESULTS = []
def check(name, cond, detail=""):
    RESULTS.append((name, bool(cond), detail))
    print(("PASS" if cond else "FAIL"), "-", name, (("  :: " + detail) if detail and not cond else ""))

CLOCK = [0.0]
def sleep(s): CLOCK[0] += s
def mono(): return CLOCK[0]


class Main:
    def __init__(self, pos=0.0, dur=200.0, paused=False):
        self._volume = 60; self.pos = pos; self.dur = dur; self.paused = paused
        self.path = "song-a"; self.volumes = []; self.nexted = 0
    def is_running(self): return True
    def state(self):
        return {"running": True, "idle": False, "paused": self.paused, "position": self.pos, "duration": self.dur}
    def get(self, p): return self.path if p == "path" else None
    def set(self, p, v):
        if p == "volume": self.volumes.append(v)
    def next(self): self.nexted += 1; self.path = "song-b"; self.pos = 0.0


class Tail:
    def __init__(self, opens=True):
        self.opens = opens; self.loaded = None; self.seeked = None; self.volumes = []; self.closed = False
        self.unpaused = False
    def set_volume(self, v): self.volumes.append(v)
    def load(self, urls, paused=False): self.loaded = (list(urls), paused)
    def state(self):
        return {"running": True, "idle": not self.opens, "duration": 200.0 if self.opens else 0}
    def seek(self, s): self.seeked = s
    def set(self, p, v):
        if p == "volume": self.volumes.append(v)
        if p == "pause" and v is False: self.unpaused = True
    def close(self): self.closed = True


def make(main, secs=6, has_next=True, tail=None):
    tails = []
    def mk():
        t = tail or Tail(); tails.append(t); return t
    cf = C.Crossfader(main, seconds=lambda: secs, has_next=lambda: has_next, make_tail=mk, sleep=sleep, mono=mono)
    return cf, tails


def main():
    check("clamp", (C.clamp_seconds(-3), C.clamp_seconds(5), C.clamp_seconds(50), C.clamp_seconds("x")) == (0, 5, 12, 0))

    m = Main(pos=196.0); cf, tails = make(m, secs=0); cf.tick()
    check("off: nothing", not tails and m.nexted == 0)
    m = Main(pos=196.0, paused=True); cf, tails = make(m); cf.tick()
    check("paused: nothing", not tails)
    m = Main(pos=8.0, dur=12.0); cf, tails = make(m); cf.tick()
    check("short song: nothing", not tails)
    m = Main(pos=196.0); cf, tails = make(m, has_next=False); cf.tick()
    check("nothing next / repeat-one: nothing", not tails and m.nexted == 0)
    m = Main(pos=100.0); cf, tails = make(m); w = cf.tick()
    check("far from the end: waits", not tails and w > 0)

    m = Main(pos=195.0); cf, tails = make(m, secs=6); cf.tick()
    t = tails[0] if tails else None
    check("tail opens the same song, paused first", t and t.loaded == (["song-a"], True), str(t and t.loaded))
    check("tail seeks to where the main was", t and t.seeked is not None and 195.0 <= t.seeked < 196.0, str(t and t.seeked))
    check("tail starts playing", t and t.unpaused)
    check("main moves to the next song", m.nexted == 1)
    check("main ramps up to the user's volume", m.volumes and m.volumes[0] == 0 and m.volumes[-1] == 60
          and m.volumes == sorted(m.volumes), str(m.volumes[:5]) + "…" + str(m.volumes[-3:]))
    tv = [v for v in t.volumes[1:]]
    check("tail ramps down to 0", tv and tv[-1] == 0 and tv == sorted(tv, reverse=True), str(tv[:4]))
    check("tail closed, one crossfade done", t.closed and cf.done == 1 and not cf.fading)
    m.path = "song-a"; m.pos = 196.0; cf.tick()
    check("once per song", len(tails) == 1)

    m = Main(pos=195.0); cf, tails = make(m, tail=Tail(opens=False)); cf.tick()
    check("tail too slow: normal transition", tails and tails[0].closed and m.nexted == 0
          and (not m.volumes or m.volumes[-1] == 60), str(m.volumes))

    okc = sum(1 for _, c, _ in RESULTS if c)
    print(f"{okc}/{len(RESULTS)} checks passed")
    sys.exit(0 if okc == len(RESULTS) else 1)


if __name__ == "__main__":
    main()
