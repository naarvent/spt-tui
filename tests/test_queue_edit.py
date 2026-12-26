"""Editable queue (providers that own their queue, through mpv): move and remove
the upcoming songs; Spotify's API only adds, so it says so.

Uses the fake mpv of test_ytmusic_prefetch (ids, current entry, reorder,
playlist-remove). Checks the order mpv will really play, that the user's own
queued songs follow a move, the pending (not yet resumed) session, and the
bounds.

Run standalone:  python tests/test_queue_edit.py
"""
import _isolate  # noqa: F401  (private data dir; before any spt_tui import)
import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_ytmusic_prefetch as Y
from spt_tui.providers.base import Provider, ProviderUnsupported

RESULTS = []
def check(name, cond, detail=""):
    RESULTS.append((name, bool(cond), detail))
    print(("PASS" if cond else "FAIL"), "-", name, (("  :: " + detail) if detail and not cond else ""))


def upcoming(p):
    return [t["name"] for t in p.queue()["queue"]]


class FakeMpvQ(Y.FakeMpv):
    def insert_at(self, url, index):
        e = self._new(url); index = max(0, min(int(index), len(self.pl)))
        self.pl.insert(index, e)
        if index <= self.pos: self.pos += 1
        return e["id"]
    def remove_ids(self, ids):
        want = set(ids); n = 0
        for i in reversed(range(len(self.pl))):
            if self.pl[i]["id"] in want and i != self.pos:
                self.pl.pop(i); n += 1
                if i < self.pos: self.pos -= 1
        return n


def make():
    p, mpv, r, calls, tracks = Y.make(n=5, extractor=lambda u: u)
    p._player = FakeMpvQ(); mpv = p._player
    p._resolver = None
    return p, mpv, tracks


def main():
    with Y.env():
        p, mpv, tracks = make()
        Y.play(p, tracks, start=0)
        check("starts: T1..T4 ahead", upcoming(p) == ["T1", "T2", "T3", "T4"], str(upcoming(p)))
        new = p.queue_move(0, +1)
        check("move first down", upcoming(p) == ["T2", "T1", "T3", "T4"] and new == 1, str(upcoming(p)))
        new = p.queue_move(p.queue_move(3, -1), -1)
        check("move last up two steps", upcoming(p) == ["T2", "T4", "T1", "T3"] and new == 1, str(upcoming(p)))
        check("past the top: stays", p.queue_move(0, -1) == 0 and upcoming(p)[0] == "T2")
        check("past the end: stays", p.queue_move(3, +1) == 3 and upcoming(p)[-1] == "T3")
        p.queue_remove(1)
        check("remove", upcoming(p) == ["T2", "T1", "T3"], str(upcoming(p)))
        check("current song untouched", p.queue()["currently_playing"]["name"] == "T0")
        try:
            p.queue_remove(9); bad = False
        except Exception:
            bad = True
        check("remove out of range -> error", bad)
        mpv.next()
        check("plays the new order", p.queue()["currently_playing"]["name"] == "T2", str(p.queue()["currently_playing"]))

        # the user's queued songs follow the move
        p, mpv, tracks = make()
        Y.play(p, tracks[:3], start=0)
        extra = {"id": "q1", "uri": "ytmusic:track:q1", "name": "Q1", "duration_ms": 1000}
        extra2 = {"id": "q2", "uri": "ytmusic:track:q2", "name": "Q2", "duration_ms": 1000}
        p._remember(extra); p._remember(extra2)
        p.add_to_queue(extra["uri"]); p.add_to_queue(extra2["uri"])
        check("queued first", upcoming(p)[:2] == ["Q1", "Q2"], str(upcoming(p)))
        p.queue_move(0, +1)
        check("swap two queued songs", upcoming(p)[:2] == ["Q2", "Q1"], str(upcoming(p)))
        check("queued ids follow mpv's order", [q for q in p._queued_ids] ==
              [e["id"] for e in mpv.pl if e["id"] in p._queued_ids])

        # pending session (restored, not resumed yet)
        p, mpv, tracks = make()
        p._pending = {"tracks": [dict(t) for t in tracks], "index": 1, "position_ms": 0}
        p._pending_idle = lambda: p._pending
        p.queue_move(0, +1)
        check("pending session: move", [t["name"] for t in p._pending["tracks"]] == ["T0", "T1", "T3", "T2", "T4"],
              str([t["name"] for t in p._pending["tracks"]]))
        p.queue_remove(2)
        check("pending session: remove", [t["name"] for t in p._pending["tracks"]] == ["T0", "T1", "T3", "T2"])

    class Sp(Provider):
        name = "spotify"; display_name = "Spotify"
    sp = Sp()
    check("Spotify: cannot edit", sp.can_edit_queue is False)
    for fn in (lambda: sp.queue_move(0, 1), lambda: sp.queue_remove(0)):
        try:
            fn(); ok = False
        except ProviderUnsupported as exc:
            ok = "only add" in str(exc)
        check("Spotify: says why", ok)

    okc = sum(1 for _, c, _ in RESULTS if c)
    print(f"{okc}/{len(RESULTS)} checks passed")
    sys.exit(0 if okc == len(RESULTS) else 1)


if __name__ == "__main__":
    main()
