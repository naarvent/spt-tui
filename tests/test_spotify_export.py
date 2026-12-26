"""Import from Spotify's own «Download your data» export (2026-12-02, spt_tui/spotify/spotify_export.py).

Works for any account (Free too), with no Spotify developer app and no Spotify API: a file the
user downloaded from Spotify. Checked:
  * the ZIP, the folder it unpacks to and a single JSON of it are recognised (and nothing else);
  * YourLibrary.json -> Liked Songs, saved albums, followed artists (Spotify ids kept from the URIs);
  * Playlist*.json -> playlists with their songs (episodes / local files skipped and counted);
  * broken or unrelated files are refused with a plain reason;
  * typing its path in Library › Import Playlists (YouTube Music) opens the Import-from-Spotify
    card for the export, and importing a playlist from it works end to end (no Spotify client made).

Run standalone:  python tests/test_spotify_export.py
"""
import _isolate  # noqa: F401  (private data dir; before any spt_tui import)
import os, sys, json, asyncio, tempfile, zipfile, traceback

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from spt_tui import config
from spt_tui.spotify import spotify_export as se

RESULTS = []


def check(name, cond, detail=""):
    RESULTS.append((name, bool(cond), detail))
    print(("PASS" if cond else "FAIL"), "-", name, (("  :: " + detail) if detail and not cond else ""))


LIB = {"tracks": [
    {"artist": "Queen", "album": "A Night At The Opera", "track": "Bohemian Rhapsody - Remastered 2011",
     "uri": "spotify:track:4u7EnebtmKWzUH433cf5Qv"},
    {"artist": "Daft Punk", "album": "Random Access Memories", "track": "Get Lucky (feat. Pharrell Williams)",
     "uri": "spotify:track:2Foc5Q5nqNiosCNqttzHof"}],
    "albums": [{"artist": "Joji", "album": "Nectar", "uri": "spotify:album:5EzDhyNZuO7kuaABHwbBKX"}],
    "shows": [], "episodes": [], "bannedTracks": [],
    "artists": [{"name": "Joji", "uri": "spotify:artist:3MZsBdqDrRTJihTHQrO6Dq"}],
    "other": []}
PL1 = {"playlists": [
    {"name": "Mix de prueba", "lastModifiedDate": "2026-11-01", "items": [
        {"track": {"trackName": "Bohemian Rhapsody - Remastered 2011", "artistName": "Queen",
                   "albumName": "A Night At The Opera", "trackUri": "spotify:track:4u7EnebtmKWzUH433cf5Qv"},
         "episode": None, "localTrack": None, "addedDate": "2026-01-01"},
        {"track": None, "episode": {"episodeName": "Pod", "showName": "Show"}, "localTrack": None},
        {"track": {"trackName": "Get Lucky (feat. Pharrell Williams)", "artistName": "Daft Punk",
                   "albumName": "Random Access Memories", "trackUri": "spotify:track:2Foc5Q5nqNiosCNqttzHof"}}],
     "description": None, "numberOfFollowers": 0},
    {"name": "Mix de prueba", "items": []}]}


def write_export(root):
    d = os.path.join(root, "Spotify Account Data")
    os.makedirs(d)
    for name, data in (("YourLibrary.json", LIB), ("Playlist1.json", PL1), ("Userdata.json", {"username": "x"})):
        with open(os.path.join(d, name), "w", encoding="utf-8") as fh:
            json.dump(data, fh)
    z = os.path.join(root, "my_spotify_data.zip")
    with zipfile.ZipFile(z, "w") as zf:
        for f in os.listdir(d):
            zf.write(os.path.join(d, f), arcname=f"Spotify Account Data/{f}")
    return d, z


def test_reader():
    tmp = tempfile.mkdtemp(prefix="spexp_")
    folder, z = write_export(tmp)
    for label, path in (("ZIP", z), ("folder", tmp), ("YourLibrary.json", os.path.join(folder, "YourLibrary.json"))):
        check(f"recognised: {label}", se.looks_like_export(path), path)
        src = se.ExportSource.from_path(path)
        s = src.summary()
        check(f"{label}: 2 liked, 1 album, 1 artist, 2 playlists",
              (s["liked"], s["albums"], s["artists"], len(s["playlists"])) == (2, 1, 1, 2), repr(s))
    src = se.ExportSource.from_path(z)
    liked = src.liked_tracks()
    check("liked songs keep the Spotify id and shape (name, artists, album, no length)",
          liked[0] == {"id": "4u7EnebtmKWzUH433cf5Qv", "name": "Bohemian Rhapsody - Remastered 2011",
                       "artists": ["Queen"], "album": "A Night At The Opera", "duration_ms": 0}, repr(liked[0]))
    check("albums and artists with their ids", src.saved_albums()[0]["id"] == "5EzDhyNZuO7kuaABHwbBKX"
          and src.followed_artists() == [{"id": "3MZsBdqDrRTJihTHQrO6Dq", "name": "Joji"}])
    pls = src.playlists()
    check("two playlists with the same name get different, stable ids",
          pls[0]["id"] != pls[1]["id"] and se.ExportSource.from_path(folder).playlists()[0]["id"] == pls[0]["id"])
    check("playlist songs in order, the podcast episode skipped and counted",
          [t["name"] for t in src.playlist_tracks(pls[0]["id"])] == ["Bohemian Rhapsody - Remastered 2011",
                                                                     "Get Lucky (feat. Pharrell Williams)"]
          and src.skipped == 1 and pls[0]["total"] == 2)
    other = os.path.join(tmp, "notes.json")
    with open(other, "w") as fh:
        fh.write("{}")
    check("an unrelated JSON is not taken for the export", not se.looks_like_export(other))
    check("a missing path is not either", not se.looks_like_export(os.path.join(tmp, "nope.zip")))
    check("a Spotify link is not either", not se.looks_like_export("https://open.spotify.com/playlist/x"))
    bad = os.path.join(tmp, "bad")
    os.makedirs(bad)
    with open(os.path.join(bad, "YourLibrary.json"), "w") as fh:
        fh.write("{not json")
    try:
        se.ExportSource.from_path(bad); ok = False
    except se.ExportError as e:
        ok = "not readable JSON" in str(e)
    check("broken JSON: refused with a plain reason", ok)
    empty = os.path.join(tmp, "empty")
    os.makedirs(empty)
    with open(os.path.join(empty, "YourLibrary.json"), "w") as fh:
        json.dump({"tracks": [], "albums": [], "artists": []}, fh)
    try:
        se.ExportSource.from_path(empty); ok = False
    except se.ExportError as e:
        ok = "no songs" in str(e)
    check("an empty export says so", ok)


async def test_ui():
    import test_spotify_import as base
    from spt_tui.app import SptPy
    from spt_tui.app.playlist_dialogs import ImportSpotifyScreen
    from spt_tui.spotify import spotify_import as si

    class TApp(SptPy):
        def __init__(self, prov):
            super().__init__(); self.spotify = prov

    async def poll(fn, timeout=8.0):
        loop = asyncio.get_event_loop(); end = loop.time() + timeout
        while loop.time() < end:
            try:
                if fn():
                    return True
            except Exception:
                pass
            await asyncio.sleep(0.03)
        return False

    def status(app):
        try:
            return str(app.status_line.render())
        except Exception:
            return ""
    tmp = tempfile.mkdtemp(prefix="spexp_ui_")
    _folder, z = write_export(tmp)
    made = []
    orig_reader = si.default_spotify_reader
    si.default_spotify_reader = lambda: made.append(1) or (_ for _ in ()).throw(AssertionError("no Spotify API"))
    try:
        with base.env():
            prov, _yt = base.make()
            app = TApp(prov)
            app._import_matcher_factory = lambda p: base.matcher(p)
            async with app.run_test(size=(140, 45)) as pilot:
                await pilot.pause()
                app._open_import_playlists(); await pilot.pause()
                app.screen.link_input.value = z
                await pilot.press("enter")
                ok = await poll(lambda: _isolate.showing(app, ImportSpotifyScreen))
                check("the export's path opens the Import-from-Spotify card", ok, status(app))
                if ok:
                    card = app.screen.query_one(".card")
                    check("…titled for the data export, «your own data only» below",
                          "data export" in str(card.border_title) and "own data" in str(card.border_subtitle),
                          f"{card.border_title} / {card.border_subtitle}")
                    opts = [str(app.screen.selection.get_option_at_index(i).prompt)
                            for i in range(app.screen.selection.option_count)]
                    check("…with the export's counts and playlists",
                          any("Liked Songs (2)" in o for o in opts) and any("Mix de prueba" in o for o in opts), repr(opts))
                    key = next(k for k in app._import_playlists if app._import_playlists[k]["name"] == "Mix de prueba")
                    app.screen.dismiss([key])
                    done = await poll(lambda: not getattr(app, "_import_running", False)
                                      and "Import finished" in status(app), timeout=10)
                    check("importing a playlist of the export works end to end", done, status(app))
                    pls = [p for p in prov.user_playlists()["items"] if p.get("_local")]
                    check("…as a local playlist with its name", [p["name"] for p in pls] == ["Mix de prueba"], repr(pls))
            check("no Spotify API client was made for any of it", not made)
    finally:
        si.default_spotify_reader = orig_reader


def main():
    try:
        test_reader()
    except Exception:
        check("test_reader (crashed)", False, traceback.format_exc(limit=6))
    try:
        asyncio.run(test_ui())
    except Exception:
        check("test_ui (crashed)", False, traceback.format_exc(limit=8))
    ok = sum(1 for _, c, _ in RESULTS if c)
    print(f"\n{ok}/{len(RESULTS)} checks passed")
    for n, c, d in RESULTS:
        if not c:
            print("  FAIL:", n, "::", d)
    sys.exit(0 if ok == len(RESULTS) else 1)


if __name__ == "__main__":
    main()
