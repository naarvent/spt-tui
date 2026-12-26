"""Unified search: "* query" asks every usable provider for songs at once.

Pinned: the prefix (and the search_all setting) select it, "/TRK" and plain
queries do not; the active provider's songs come first, every row says its
source; a failing provider is named in the title and the rest still show;
other providers are created once and reused; Enter on a song of the active
provider plays it normally, on one of another provider switches to that provider
and then plays the song there.

Run standalone:  python tests/test_unified_search.py
"""
import _isolate  # noqa: F401  (private data dir; before any spt_tui import)
import os, sys, asyncio, traceback
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_playback_sync as S
from spt_tui import config, providers
from textual.widgets import DataTable

RESULTS = []
def check(name, cond, detail=""):
    RESULTS.append((name, bool(cond), detail))
    print(("PASS" if cond else "FAIL"), "-", name, (("  :: " + detail) if detail and not cond else ""))


def T(prefix, n):
    return {"id": f"{prefix}{n}", "uri": f"{prefix}:track:{n}", "name": f"{prefix.upper()} song {n}",
            "artists": [{"name": "Band"}], "album": {"name": "LP"}, "duration_ms": 180000, "type": "track"}


class Active(S.FakeSpotify):
    name = "local"; display_name = "Local files"
    def __init__(self): self.played = []
    def search(self, q, kind="track", limit=10, **kw): return {"tracks": {"items": [T("sp", 1), T("sp", 2)]}}
    def start_playback(self, **kw): self.played.append(kw)


class Other(S.FakeSpotify):
    name = "ytmusic"; display_name = "YouTube Music"
    def __init__(self): self.played = []; self.closed = False
    def search(self, q, kind="track", limit=10, **kw): return {"items": [T("yt", 1)]}
    def start_playback(self, **kw): self.played.append(kw)
    def close(self): self.closed = True


class Broken:
    name = "subsonic"; display_name = "Navidrome"
    def search(self, *a, **k): raise RuntimeError("down")
    def close(self): pass


class TApp(S.TApp):
    switched = None
    def switch_provider(self, name):
        TApp.switched = name
        self.spotify = CREATED["ytmusic"]          # what the real switch would install
        self._reload_after_switch(None)


class SpotifyActive(Active):
    name = "spotify"; display_name = "Spotify"


CREATED = {}
def fake_create(name):
    CREATED[name] = {"ytmusic": Other, "subsonic": Broken}[name]()   # "spotify" must never be created here
    return CREATED[name]


async def body():
    providers.PROVIDER_NAMES = ("spotify", "local", "ytmusic", "subsonic")
    providers.provider_status = lambda n, **k: {"name": n, "usable": True, "issues": []}
    providers.create_named = fake_create
    config.LOCAL_CFG = {}
    app = TApp(Active())
    async with app.run_test(size=(160, 44)) as pilot:
        await S.pump(pilot); S.pause_bg_intervals(app)
        check("'*' selects it", app._unified_query("* daft punk") == "daft punk")
        check("plain / '/TRK' queries do not", app._unified_query("daft punk") is None and app._unified_query("/TRK x") is None)
        config.LOCAL_CFG = {"search_all": True}
        check("search_all setting: every search", app._unified_query("daft punk") == "daft punk"
              and app._unified_query("/TRK x") is None)
        config.LOCAL_CFG = {}

        app._dispatch_search("* daft")
        await S.poll(lambda: getattr(app.query_one("#right"), "border_title", "").startswith("Everywhere"), timeout=6)
        await S.pump(pilot)
        table = app.query_one("#search_table", DataTable)
        rows = table._model_rows
        check("active provider's songs first, then the others",
              [r["source"] for r in rows] == ["Local files", "Local files", "YouTube Music"], str([r["source"] for r in rows]))
        title = str(app.query_one("#right").border_title)
        check("a failing provider is named, the rest shown", "Navidrome" in title and len(rows) == 3, title)
        first = dict(CREATED)
        app._dispatch_search("* again")
        await S.pump(pilot, 30)
        check("other providers reused (created once)", CREATED == first)

        table = app.query_one("#search_table", DataTable)
        app._play_row(0, table); await S.pump(pilot, 10)
        check("Enter on an active-provider song plays it normally", TApp.switched is None)
        app._last_play_row = None
        app._play_row(2, table); await S.pump(pilot, 10)
        await S.poll(lambda: CREATED["ytmusic"].played, timeout=3)
        check("Enter on another provider's song switches to it", TApp.switched == "ytmusic")
        check("…and plays it there", CREATED["ytmusic"].played and CREATED["ytmusic"].played[0].get("uris") == ["yt:track:1"],
              str(CREATED["ytmusic"].played))
        check("Spotify is never created for the mixed search (Developer Policy III.5)", "spotify" not in CREATED)

    # Spotify active: its songs are not mixed with the others'; the title says why (2026-12-02).
    TApp.switched = None
    app2 = TApp(SpotifyActive())
    async with app2.run_test(size=(160, 44)) as pilot:
        await S.pump(pilot); S.pause_bg_intervals(app2)
        app2._dispatch_search("* daft")
        await S.poll(lambda: getattr(app2.query_one("#right"), "border_title", "").startswith("Everywhere"), timeout=6)
        await S.pump(pilot)
        rows = app2.query_one("#search_table", DataTable)._model_rows
        title = str(app2.query_one("#right").border_title)
        check("Spotify active: no Spotify song in the mixed list",
              rows and all(r["source"] != "Spotify" for r in rows), str([r["source"] for r in rows]))
        check("…and the title says Spotify is searched on its own", "Spotify is searched on its own" in title, title)


def main():
    try:
        asyncio.run(body())
    except Exception:
        check("unified search test (crashed)", False, traceback.format_exc(limit=8))
    ok = sum(1 for _, c, _ in RESULTS if c)
    print(f"\n{ok}/{len(RESULTS)} checks passed")
    return 0 if ok == len(RESULTS) else 1


if __name__ == "__main__":
    sys.exit(main())
