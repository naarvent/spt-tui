"""Multi-Add (Ctrl+L) and Save to playlist (F), 2026-11-24.

Pure parts: the rows a list offers (only songs; a "/" filter shows fewer), the
marks with undo, which playlists can take songs (Spotify: yours or
collaborative; Subsonic: yours; local library: the local ones).

Real key presses through Textual's pilot, over a playlist table:
  * Ctrl+L opens the Multi-Add screen over the list, on the same song;
  * Enter marks and moves down, Shift+↓ marks a range, u undoes, a all / none,
    i inverts, the counter follows;
  * Esc with marks asks first; a second Esc cancels and the list is still there;
  * F goes to the picker, which lists only the playlists that take songs and
    says how many it left out; Esc there goes back to the marks; Enter adds the
    marked songs in list order and says so;
  * F outside Multi-Add saves the song that is playing (or, with nothing loaded,
    the highlighted one), and the picker names it;
  * the service refusing (403) is explained.

Run standalone:  python tests/test_multi_add.py
"""
import _isolate  # noqa: F401  (private data dir; before any spt_tui import)
import os, sys, asyncio, time, traceback

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from spt_tui import config
from spt_tui.app import SptPy
from spt_tui.app.multi_add import (MarkSet, MultiAddScreen, PlaylistPickScreen, rows_from_table,
                                   split_writable)

RESULTS = []


def check(name, cond, detail=""):
    RESULTS.append((name, bool(cond), detail))
    print(("PASS" if cond else "FAIL"), "-", name, (("  :: " + detail) if detail and not cond else ""))


ROWS = [{"_pos": i, "id": f"t{i}", "uri": f"spotify:track:t{i}", "title": f"Song {i}", "artist": "A",
         "album": "L", "dur": "1:00"} for i in range(5)]
PLAYLISTS = [
    {"id": "pl1", "name": "Mine", "uri": "spotify:playlist:pl1", "type": "playlist",
     "owner": {"id": "me"}, "tracks": {"total": 5}},
    {"id": "pl2", "name": "Theirs", "uri": "spotify:playlist:pl2", "type": "playlist",
     "owner": {"id": "other"}, "tracks": {"total": 9}},
    {"id": "pl3", "name": "Shared", "uri": "spotify:playlist:pl3", "type": "playlist",
     "owner": {"id": "other"}, "collaborative": True, "tracks": {"total": 2}},
]


class Fake:
    def __init__(self):
        self.added = []
        self.fail = None
        self.last_add_skipped = 0

    def has_cached_token(self): return True
    def user_playlists(self, limit=50, offset=0): return {"items": [dict(p) for p in PLAYLISTS], "next": None}
    def devices(self): return []
    def get_playback(self): return {}
    def ensure(self): return self
    def check_saved_tracks(self, ids, on_batch=None): return [False] * len(ids)
    def current_user(self): return {"id": "me"}
    def _normalize_track_id(self, x): return str(x).rsplit(":", 1)[-1]

    def playlist_writable(self, pl):
        if pl.get("collaborative"):
            return True
        return (pl.get("owner") or {}).get("id") == "me"

    def add_items_to_playlist(self, pid, uris):
        if self.fail:
            raise RuntimeError(self.fail)
        self.added.append((pid, list(uris)))
        return True


class TApp(SptPy):
    def __init__(self):
        super().__init__()
        self.spotify = Fake()


def pause_intervals(app):
    for a in ("_now_sync_interval", "_now_tick_interval", "_now_interval", "_queue_interval", "_devices_interval"):
        t = getattr(app, a, None)
        if t is not None:
            try:
                t.pause()
            except Exception:
                pass


async def poll(pilot, fn, timeout=4.0):
    end = time.time() + timeout
    while time.time() < end:
        await pilot.pause()
        try:
            if fn():
                return True
        except Exception:
            pass
        await asyncio.sleep(0.03)
    return False


async def open_table(app, pilot, cursor=1):
    app._new_view_token("playlist", "pl1")
    t = app._render_tracks_table("[b]Mine[/b]", [dict(r) for r in ROWS], [False] * len(ROWS),
                                 context_uri="spotify:playlist:pl1", context_uris=[r["uri"] for r in ROWS])
    await pilot.pause(); await pilot.pause()
    t.focus(); t.move_cursor(row=cursor); await pilot.pause()
    app.playlists_cache = [dict(p) for p in PLAYLISTS]
    return t


def status(app):
    try:
        return str(app.status_line.render())
    except Exception:
        return ""


# --------------------------------------------------------------------------- pure
def test_pure():
    class T:
        _model_rows = [{"type": "track", "uri": "u0", "title": "a"}, {"type": "album", "uri": "al", "title": "x"},
                       {"type": "episode", "uri": "e2", "title": "c"}, {"type": "track", "title": "no uri"}]
        row_to_uri, row_to_id, row_to_type = {}, {}, {}
        _filter_rows = None
    rows = rows_from_table(T())
    check("rows: only songs and episodes with a uri", [r["uri"] for r in rows] == ["u0", "e2"], repr(rows))
    T._filter_rows = [2]
    check("rows: a '/' filter limits them to what is shown", [r["uri"] for r in rows_from_table(T())] == ["e2"])

    m = MarkSet(5)
    m.toggle(1); m.mark([2, 3])
    check("marks: toggle + range", m.ordered() == [1, 2, 3])
    m.undo()
    check("marks: undo the range", m.ordered() == [1])
    m.all_or_none()
    check("marks: all", m.ordered() == [0, 1, 2, 3, 4])
    m.all_or_none()
    check("marks: all again = none", m.ordered() == [])
    m.toggle(0); m.invert()
    check("marks: invert", m.ordered() == [1, 2, 3, 4])
    check("marks: mark() of already marked rows is not an undo step", not m.mark([1, 2]))
    while m.undo():
        pass
    check("marks: undo back to the start", m.ordered() == [])
    check("marks: out-of-range ignored", MarkSet(2, [5, 1]).ordered() == [1])

    offered, hidden = split_writable(Fake(), PLAYLISTS)
    check("writable: own + collaborative offered, the other's hidden",
          [p["id"] for p in offered] == ["pl1", "pl3"] and hidden == 1, f"{[p['id'] for p in offered]} {hidden}")
    offered, hidden = split_writable(object(), PLAYLISTS)
    check("writable: a provider that cannot tell offers everything", len(offered) == 3 and hidden == 0)


def test_providers_writable():
    from spt_tui.providers.spotify import SpotifyProvider
    sp = SpotifyProvider.__new__(SpotifyProvider)
    check("spotify: unknown account -> None (offered)", sp.playlist_writable({"owner": {"id": "x"}}) is None)
    sp._user_id = "me"
    check("spotify: own -> True", sp.playlist_writable({"owner": {"id": "me"}}) is True)
    check("spotify: other's -> False", sp.playlist_writable({"owner": {"id": "x"}}) is False)
    check("spotify: collaborative -> True", sp.playlist_writable({"owner": {"id": "x"}, "collaborative": True}))
    from spt_tui.providers.subsonic import SubsonicProvider
    ss = SubsonicProvider.__new__(SubsonicProvider)
    ss.user = "Teo"
    check("subsonic: owner (any case) -> True", ss.playlist_writable({"owner": {"id": "teo"}}) is True)
    check("subsonic: another user -> False", ss.playlist_writable({"owner": {"id": "ana"}}) is False)
    check("subsonic: no owner -> None", ss.playlist_writable({}) is None)
    from spt_tui.providers.local_store import LocalLibraryMixin

    class Lib:
        def is_local_playlist(self, pid): return pid == "local1"

    class P(LocalLibraryMixin):
        def __init__(self): self.library = Lib()
        def _pid(self, x): return x
    p = P()
    check("local library: local playlist -> True", p.playlist_writable({"id": "local1"}) is True)
    check("local library: followed public one -> False", p.playlist_writable({"id": "PLxyz"}) is False)
    check("local library: _local flag -> True", p.playlist_writable({"id": "z", "_local": True}) is True)


# --------------------------------------------------------------------------- pilot
async def test_multi_add_flow():
    config.LOCAL_CFG = {}
    app = TApp()
    async with app.run_test(size=(140, 36)) as pilot:
        await pilot.pause(); pause_intervals(app)
        t = await open_table(app, pilot, cursor=1)
        view_before = getattr(app, "_right_view", None)
        await pilot.press("ctrl+l")
        ok = await poll(pilot, lambda: _isolate.showing(app, MultiAddScreen))
        check("Ctrl+L opens the Multi-Add screen", ok, type(app.screen).__name__)
        if not ok:
            return
        scr = app.screen
        mt = scr.query_one("#ma_table")
        check("…on the song that was highlighted", mt.cursor_row == 1, str(mt.cursor_row))
        # Pending UI 2026-11-24: one clean frame (the card's), no nested border around the list.
        bt = mt.styles.border_top[0]
        check("Multi-Add list has no border of its own (focused)", bt in ("", "none", "hidden"), repr(bt))
        await pilot.pause()
        check("Multi-Add: columns fit the width, no horizontal scrollbar",
              mt.virtual_size.width <= mt.size.width and not mt.show_horizontal_scrollbar,
              f"virtual={mt.virtual_size.width} size={mt.size.width}")
        await pilot.press("enter"); await pilot.pause()
        check("Enter marks and moves down", scr.marks.ordered() == [1] and mt.cursor_row == 2,
              f"{scr.marks.ordered()} cur={mt.cursor_row}")
        await pilot.press("shift+down"); await pilot.pause()
        check("Shift+↓ marks a range", scr.marks.ordered() == [1, 2, 3], repr(scr.marks.ordered()))
        cnt = str(scr.query_one("#ma_count").render())
        check("counter: 3 of 5", "3" in cnt and "5" in cnt, cnt)
        await pilot.press("u"); await pilot.pause()
        check("u undoes the range", scr.marks.ordered() == [1], repr(scr.marks.ordered()))
        await pilot.press("a"); await pilot.pause()
        check("a marks all", scr.marks.ordered() == [0, 1, 2, 3, 4])
        await pilot.press("a"); await pilot.pause()
        check("a again: none", scr.marks.ordered() == [])
        await pilot.press("x"); await pilot.pause()
        await pilot.press("i"); await pilot.pause()
        check("x marks, i inverts", len(scr.marks.ordered()) == 4, repr(scr.marks.ordered()))
        cell = mt.get_row_at(0)[0]
        check("marked rows show ●", str(cell) in ("●", "·"), repr(str(cell)))
        # Esc with marks: asks first.
        await pilot.press("escape"); await pilot.pause()
        check("first Esc with marks only warns", isinstance(app.screen, MultiAddScreen)
              and "Esc" in str(scr.query_one("#ma_count").render()))
        await pilot.press("escape"); await pilot.pause(); await pilot.pause()
        check("second Esc cancels", not isinstance(app.screen, MultiAddScreen), type(app.screen).__name__)
        check("…and the list is still there", getattr(app, "_right_view", None) == view_before
              and app.focused is t, f"{getattr(app, '_right_view', None)} focus={app.focused}")
        check("…nothing was added", app.spotify.added == [])

        # Mark two songs, F: the picker lists only writable playlists.
        await pilot.press("ctrl+l"); await poll(pilot, lambda: _isolate.showing(app, MultiAddScreen))
        scr = app.screen
        await pilot.press("down", "x", "down", "down", "x"); await pilot.pause()
        check("marked songs 3 and 5... (index 2, 4)", scr.marks.ordered() == [2, 4], repr(scr.marks.ordered()))
        await pilot.press("F")
        ok = await poll(pilot, lambda: _isolate.showing(app, PlaylistPickScreen))
        check("F goes to the playlist picker", ok, type(app.screen).__name__)
        if not ok:
            return
        pick = app.screen
        names = [str(o.prompt) for o in pick.query_one("#pp_options").options]
        check("picker: own and collaborative playlists only", len(names) == 2 and "Mine" in names[0]
              and "Shared" in names[1], repr(names))
        note = str(pick.query_one("#pp_note").render())
        check("picker: says one playlist was left out", "1" in note, note)
        await pilot.press("escape")
        ok = await poll(pilot, lambda: _isolate.showing(app, MultiAddScreen))
        check("Esc in the picker goes back to the marks", ok and app.screen.marks.ordered() == [2, 4],
              type(app.screen).__name__)
        await pilot.press("F")
        await poll(pilot, lambda: _isolate.showing(app, PlaylistPickScreen))
        await pilot.press("enter")
        ok = await poll(pilot, lambda: app.spotify.added)
        check("Enter adds the marked songs in list order",
              app.spotify.added == [("pl1", ["spotify:track:t2", "spotify:track:t4"])], repr(app.spotify.added))
        await poll(pilot, lambda: "Added" in status(app))
        check("the result is on the status line", "Added 2 songs to" in status(app), status(app))
        check("back on the list", app.screen is app.screen_stack[0])


async def test_save_to_playlist():
    config.LOCAL_CFG = {}
    app = TApp()
    async with app.run_test(size=(140, 36)) as pilot:
        await pilot.pause(); pause_intervals(app)
        await open_table(app, pilot, cursor=3)
        # Nothing loaded: F saves the highlighted song.
        app._bar_last_track = None
        await pilot.press("F")
        ok = await poll(pilot, lambda: _isolate.showing(app, PlaylistPickScreen))
        check("F with nothing playing opens the picker", ok, type(app.screen).__name__)
        if ok:
            sub = str(app.screen.query_one("#pp_sub").render())
            check("…naming the highlighted song", "highlighted" in sub and "Song 3" in sub, sub)
            await pilot.press("enter")
            await poll(pilot, lambda: app.spotify.added)
            check("…and saves it", app.spotify.added == [("pl1", ["spotify:track:t3"])], repr(app.spotify.added))
            await poll(pilot, lambda: "Saved" in status(app))
            check("…saying so", "Saved" in status(app) and "Mine" in status(app), status(app))
        # A song playing wins over the highlighted row.
        app.spotify.added.clear()
        app._bar_last_track = {"id": "np", "uri": "spotify:track:np", "type": "track", "name": "Now Song",
                               "artists": [{"name": "Band"}]}
        await pilot.press("F")
        ok = await poll(pilot, lambda: _isolate.showing(app, PlaylistPickScreen))
        if ok:
            sub = str(app.screen.query_one("#pp_sub").render())
            check("F names the song that is playing", "current song" in sub and "Now Song" in sub and "Band" in sub, sub)
            await pilot.press("down", "enter")
            await poll(pilot, lambda: app.spotify.added)
            check("…and saves it to the chosen playlist",
                  app.spotify.added == [("pl3", ["spotify:track:np"])], repr(app.spotify.added))
        # The service refuses: explained.
        app.spotify.fail = "http status: 403, Forbidden"
        await pilot.press("F")
        if await poll(pilot, lambda: _isolate.showing(app, PlaylistPickScreen)):
            await pilot.press("enter")
            await poll(pilot, lambda: "Not added" in status(app))
            check("a 403 is explained", "your own" in status(app), status(app))
        # Esc in the picker (not from Multi-Add) just cancels.
        app.spotify.fail = None
        await pilot.press("F")
        if await poll(pilot, lambda: _isolate.showing(app, PlaylistPickScreen)):
            await pilot.press("F", "ctrl+l"); await pilot.pause(); await pilot.pause()
            check("F / Ctrl+L inside the picker do not stack another window", len(app.screen_stack) == 2,
                  str(len(app.screen_stack)))
            await pilot.press("escape"); await pilot.pause(); await pilot.pause()
            check("Esc in the picker cancels", not isinstance(app.screen, PlaylistPickScreen))


def main():
    for fn in (test_pure, test_providers_writable):
        try:
            fn()
        except Exception:
            traceback.print_exc()
            check(fn.__name__ + " raised", False)
    for fn in (test_multi_add_flow, test_save_to_playlist):
        try:
            asyncio.run(fn())
        except Exception:
            traceback.print_exc()
            check(fn.__name__ + " raised", False)
    okc = sum(1 for _, c, _ in RESULTS if c)
    print(f"{okc}/{len(RESULTS)} checks passed")
    sys.exit(0 if okc == len(RESULTS) else 1)


if __name__ == "__main__":
    main()
