"""Download queue: no song stuck at the end, no double download (A11).

The worker decided to leave inside the lock but only cleared nothing: while it
still reported (offline_usage, a UI call that waits for the UI), a song queued
by `o` saw the old thread "alive", started none, and stayed queued ("·" in the
column) until `o` was pressed again. `o` on the song being downloaded also
queued it a second time.

Deterministic: the fake provider blocks on events.

Run standalone:  python tests/test_offline_queue_race.py
"""
import _isolate  # noqa: F401  (private data dir; before any spt_tui import)
import os, sys, time, threading
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from spt_tui.app.offline import OfflineMixin

RESULTS = []
def check(name, cond, detail=""):
    RESULTS.append((name, bool(cond), detail))
    print(("PASS" if cond else "FAIL"), "-", name, (("  :: " + detail) if detail and not cond else ""))


class Prov:
    def __init__(self):
        self.got = []
        self.dl_gate = threading.Event(); self.dl_gate.set()
        self.in_dl = threading.Event()
        self.usage_gate = threading.Event(); self.usage_gate.set()
        self.in_usage = threading.Event()
    def download_track(self, t):
        self.in_dl.set()
        self.dl_gate.wait(3.0)
        self.got.append(t["id"])
    def offline_usage(self):
        self.in_usage.set()
        self.usage_gate.wait(3.0)
        return None


class Host(OfflineMixin):
    def __init__(self, prov):
        self.spotify = prov; self.notes = []
    def call_from_thread(self, fn, *a): return fn(*a)
    def _notify(self, msg, **k): self.notes.append(msg)
    def _repaint_offline_marks(self): pass


def wait(cond, timeout=3.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if cond():
            return True
        time.sleep(0.01)
    return False


def main():
    p = Prov(); h = Host(p)
    p.usage_gate.clear()
    h._enqueue_downloads([{"id": "T1", "name": "one"}])
    p.in_usage.wait(2.0)                      # worker left the loop, still reporting
    h._enqueue_downloads([{"id": "T2", "name": "two"}])
    ok = wait(lambda: "T2" in p.got)
    p.usage_gate.set()
    check("a song queued while the worker was finishing is downloaded", ok, str(p.got))

    p = Prov(); h = Host(p)
    p.dl_gate.clear()
    h._enqueue_downloads([{"id": "T1", "name": "one"}])
    p.in_dl.wait(2.0)                         # T1 is downloading now
    h._enqueue_downloads([{"id": "T1", "name": "one"}])
    p.dl_gate.set()
    wait(lambda: h._dl_thread is None or not h._dl_thread.is_alive())
    time.sleep(0.05)
    check("o on the song being downloaded does not queue it again", p.got == ["T1"], str(p.got))

    okc = sum(1 for _, c, _ in RESULTS if c)
    print(f"{okc}/{len(RESULTS)} checks passed")
    sys.exit(0 if okc == len(RESULTS) else 1)


if __name__ == "__main__":
    main()
