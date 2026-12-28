"""Doubtful songs without the Spotify song's data are not asked, but the app says how many."""
import _isolate  # noqa: F401  (private data dir; before any spt_tui import)
import asyncio
import json
import os
import sys

from textual.widgets import Button

from spt_tui import config
from spt_tui.app import SptPy, match_review as mr
from spt_tui.spotify import spotify_import as si

results = []


def check(name, cond, detail=""):
    results.append((name, bool(cond)))
    print(("PASS" if cond else "FAIL") + " - " + name + ("" if cond else f"   :: {detail}"))


def tr(cid, name, artist, secs):
    return {"id": cid, "uri": f"ytmusic:track:{cid}", "type": "track", "name": name,
            "artists": [{"name": artist, "id": None}], "duration_ms": secs * 1000, "kind": "song"}


class Fake:
    def __init__(self):
        self.searches = []

    def has_cached_token(self): return True
    def user_playlists(self, limit=50, offset=0): return {"items": [], "next": None}
    def devices(self): return []
    def get_playback(self): return {}
    def ensure(self): return self

    def import_search(self, query, kind="track", *, lax=False):
        self.searches.append(query)
        return []


class TApp(SptPy):
    def __init__(self):
        super().__init__()
        self.spotify = Fake()


def cache_path():
    return os.path.join(config.CACHE_DIR, si.CACHE_FILE)


async def settle(pilot, n=8):
    for _ in range(n):
        await pilot.pause()
        await asyncio.sleep(0.03)


def check_fits(screen, w, h):
    body, keys = screen.query_one(".card-body"), screen.query_one(".card-keys")
    check(f"{w}x{h}: the key hint is fully visible",
          keys.region.height >= 1 and keys.region.bottom <= body.region.bottom
          and body.virtual_size.height <= body.size.height, f"{keys.region} {body.region}")
    for b in screen.query(Button):
        r = b.region
        check(f"{w}x{h}: {b.id} on screen", r.height >= 1 and r.bottom <= h and r.right <= w, str(r))
    check(f"{w}x{h}: at least 3 list rows", screen.options.region.height >= 3, str(screen.options.region))


def write(*sids):
    bare = {"status": "doubtful", "score": 0.6, "track": tr("v", "Song", "A", 100)}
    full = dict(bare, src={"name": "Song", "artists": ["A"], "album": "", "duration_ms": 100000},
                alternatives=[{"score": 0.5, "track": tr("w", "Song", "A", 101)}])      # two options to list
    with open(cache_path(), "w", encoding="utf-8") as f:
        json.dump({"tracks": {s: (full if s.startswith("full") else bare) for s in sids}}, f)


async def main():
    app = TApp()
    async with app.run_test(size=(100, 36)) as pilot:
        await settle(pilot, 4)
        said = []
        app._notify = lambda m, **kw: said.append(m)

        write("bare1", "bare2")
        check("only unreviewable ones: the Library entry stays", mr.REVIEW_ENTRY in app._visible_library_items())
        app.action_review_matches()
        await settle(pilot)
        check("…opening it says how many and how to get them back, with no card",
              not isinstance(app.screen, mr.ReviewMatchesScreen) and said and "2" in said[-1]
              and "import again" in said[-1], said)

        write("full", "bare1")
        app.action_review_matches()
        await settle(pilot)
        scr = app.screen
        ok = isinstance(scr, mr.ReviewMatchesScreen)
        check("with one to ask: the card asks only that one", ok and len(scr.items) == 1, scr)
        note = str(scr.query_one(".card").border_subtitle) if ok else ""
        check("…and says in its frame how many are left out", note == "1 / 1 · 1 without data: import again", note)

    # "g" on a song (check match) still opens a card for an entry without data
    again = TApp()
    async with again.run_test(size=(100, 36)) as pilot:
        await settle(pilot, 4)
        write("bare1")
        matcher = si.TrackMatcher(None, cache_path=cache_path())
        again._open_review(matcher, [mr.review_item("bare1", matcher.cache["tracks"]["bare1"])], only_doubtful=False)
        await settle(pilot)
        await pilot.press("r")
        await settle(pilot, 4)
        status = str(again.screen.query_one("#rv_status").render())
        check("…where r says why it cannot search",
              status == "This song was imported by an older version: import it again to search."
              and not again.spotify.searches, status)

    write("full", "bare1")
    small = TApp()
    async with small.run_test(size=(70, 20)) as pilot:
        await settle(pilot, 4)
        small.action_review_matches()
        await settle(pilot)
        check_fits(small.screen, 70, 20)
        check("70x20: the note fits in the frame", len(str(small.screen.query_one(".card").border_subtitle)) < 55)


class Reader:
    """Spotify's GET /tracks/{id}: "gone" is no longer there."""
    def __init__(self): self.asked = []

    def track(self, sid):
        self.asked.append(sid)
        if sid == "gone":
            exc = RuntimeError("not found")
            exc.http_status = 404
            raise exc
        return {"id": sid, "name": "Song " + sid, "artists": [{"name": "A"}], "album": {"name": "LP"},
                "duration_ms": 100000}


async def recovered():
    # signed in to Spotify: the data is asked for by itself, song by song
    write("gone", "bare1")
    reader, app = Reader(), TApp()
    app._spotify_reader_factory = lambda: si.ReadOnlySpotify(reader)
    keep = si.spotify_credentials_configured, si.spotify_token_cached
    si.spotify_credentials_configured = si.spotify_token_cached = lambda: True
    try:
        async with app.run_test(size=(100, 36)) as pilot:
            await settle(pilot, 4)
            app.action_review_matches()
            for _ in range(40):
                await settle(pilot, 2)
                if isinstance(app.screen, mr.ReviewMatchesScreen):
                    break
            ok = isinstance(app.screen, mr.ReviewMatchesScreen)
            check("signed in: the missing data is read from Spotify and the song is asked",
                  ok and len(app.screen.items) == 1 and sorted(reader.asked) == ["bare1", "gone"], reader.asked)
    finally:
        si.spotify_credentials_configured, si.spotify_token_cached = keep
    cache = si.TrackMatcher(None, cache_path=cache_path()).cache
    check("…and saved; one Spotify no longer has stays counted",
          cache["tracks"]["bare1"]["src"]["name"] == "Song bare1" and si.unreviewable_doubtful(cache) == ["gone"])

    # the list the song came from is still kept (Send to Navidrome): nothing to ask
    write("bare1", "bare2")
    with open(cache_path(), encoding="utf-8") as f:
        d = json.load(f)
    d["spotify_playlists"] = {"p": {"snapshot": "s", "tracks": [
        {"id": "bare1", "name": "Song", "artists": ["A"], "album": "", "duration_ms": 100000}]}}
    with open(cache_path(), "w", encoding="utf-8") as f:
        json.dump(d, f)
    cache = si.TrackMatcher(None, cache_path=cache_path()).cache
    check("the data comes back from a list kept by Send to Navidrome",
          si.unreviewable_doubtful(cache) == ["bare2"] and cache["tracks"]["bare1"]["at"], cache["tracks"])

    # an entry with an empty name is filled when the song is imported again
    m = si.TrackMatcher(None, cache_path=cache_path())
    m.cache["tracks"]["bare2"]["src"] = {"name": ""}
    m.match_track({"id": "bare2", "name": "Song", "artists": ["A"], "duration_ms": 100000})
    check("importing again gives the data back", not si.unreviewable_doubtful(m.cache))


asyncio.run(main())
asyncio.run(recovered())
print(f"{sum(ok for _, ok in results)}/{len(results)} checks passed")
sys.exit(0 if all(ok for _, ok in results) else 1)
