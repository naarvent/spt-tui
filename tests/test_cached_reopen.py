"""A cached view reopens at once, without flashing "Loading…" or "(refreshing…)" (2026-12-27).

Both still show when the load is really slow. Offline: a fake provider, Textual Pilot.

Run standalone:  python tests/test_cached_reopen.py
"""
import _isolate  # noqa: F401  (private data dir; before any spt_tui import)
import os, sys, asyncio, threading, traceback

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from textual.widgets import DataTable
from spt_tui import config
from spt_tui.app import SptPy

RESULTS = []


def check(name, cond, detail=""):
    RESULTS.append((name, bool(cond), detail))
    print(("PASS" if cond else "FAIL"), "-", name, (("  :: " + detail) if detail and not cond else ""))


def song(i):
    return {"id": f"t{i}", "uri": f"spotify:track:t{i}", "type": "track", "name": f"Song {i}", "duration_ms": 1000,
            "artists": [{"name": "A"}], "album": {"name": "B"}}


class Fake:
    def __init__(self):
        self.gate = threading.Event()
        self.gate.set()

    def has_cached_token(self): return True
    def user_playlists(self, limit=50, offset=0): return {"items": [], "next": None}
    def devices(self): return []
    def get_playback(self): return {}
    def ensure(self): return self
    def fmt_duration(self, ms): return "0:01"

    def playlist_items(self, pid, limit=100, offset=0, fields=None):
        self.gate.wait(10)
        return {"items": [{"track": song(i)} for i in range(3)], "total": 3, "next": None}

    def saved_tracks(self, limit=50, offset=0):
        self.gate.wait(10)
        return {"items": [{"track": song(i)} for i in range(3)], "total": 3, "next": None}

    def check_saved_tracks(self, ids, on_batch=None):
        return [False] * len(ids)


class TApp(SptPy):
    def __init__(self):
        super().__init__()
        self.spotify = Fake()


async def settle(pilot, n=6):
    for _ in range(n):
        await pilot.pause()
        await asyncio.sleep(0.02)


async def run():
    config.save_local_config = lambda cfg: None
    config.LOCAL_CFG = {}
    app = TApp()
    async with app.run_test(size=(160, 40)) as pilot:
        await settle(pilot)
        said = []
        right = app.right_panel
        real_update = right.update

        def update(content="", *a, **k):
            said.append(str(content))
            return real_update(content, *a, **k)
        right.update = update

        def rows():
            return sum(t.row_count for t in right.query(DataTable))

        def title():
            tables = list(right.query("#tracks_table"))
            return str(right.border_title or "") + " ".join(str(t.border_title or "") for t in tables)

        opens = (("playlist", lambda: app._open_playlist_table({"id": "p", "name": "P", "uri": "spotify:playlist:p"})),
                 ("liked songs", app._open_liked_table))
        for tag, open_view in opens:
            app.spotify.gate.clear()
            said.clear()
            open_view()
            await settle(pilot)
            check(f"{tag}: a slow first load says Loading", any("Loading" in s for s in said) and not rows(), repr(said))
            app.spotify.gate.set()
            await settle(pilot, 15)
            check(f"{tag}: then the rows", rows() == 3, f"{rows()} rows")

            app._open_library_item("Recently Played")
            await settle(pilot)
            said.clear()
            open_view()
            await settle(pilot, 3)
            check(f"{tag}: cached, the rows are there at once", rows() == 3, f"{rows()} rows")
            await settle(pilot, 20)
            check(f"{tag}: cached, no Loading line", not any("Loading" in s for s in said), repr(said))
            check(f"{tag}: a quick check says nothing", "refreshing" not in title(), title())

            app.spotify.gate.clear()
            app._pl_force_reload = tag == "playlist"
            open_view()
            await settle(pilot, 30)
            check(f"{tag}: a slow check says refreshing", "refreshing" in title() and rows() == 3, title())
            app.spotify.gate.set()
            await settle(pilot, 15)
            check(f"{tag}: and stops saying it", "refreshing" not in title(), title())
        app.exit()


def main():
    try:
        asyncio.run(run())
    except Exception as exc:
        traceback.print_exc()
        check("ran", False, repr(exc))
    failed = [r for r in RESULTS if not r[1]]
    print(f"\n{len(RESULTS) - len(failed)}/{len(RESULTS)} checks passed")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
