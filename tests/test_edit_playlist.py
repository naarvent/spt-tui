"""Edit playlist (Shift+D, 2026-11-26): the New Playlist card with the current
values, only the fields the provider keeps, only for your own playlists.

  * providers (fakes, no network): local library (name + description; a
    followed one is refused), Subsonic (name / comment / public via
    updatePlaylist; another user's is refused), Spotify (fresh read, owner
    check, playlist_change_details; collaborative forces private; refused
    write -> readable error);
  * the card: prefilled, only the provider's fields, nothing changed -> error,
    returns only what changed, collaborative -> private, fits at 70x20, ES;
  * the app: D on a sidebar playlist opens it; Save calls the provider and
    the sidebar shows the new name without leaving; someone else's playlist
    -> clear warning and no card; a provider error is shown.

Run standalone:  python tests/test_edit_playlist.py
"""
import _isolate  # noqa: F401  (private data dir; before any spt_tui import)
import os, sys, asyncio, time, tempfile, traceback

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from spt_tui import config, i18n
from spt_tui.app import SptPy
from spt_tui.app.playlist_dialogs import EditPlaylistScreen
from spt_tui.library.local_library import LocalLibrary
from spt_tui.providers.base import ProviderError
from spt_tui.providers.spotify import SpotifyProvider
from spt_tui.providers.subsonic import SubsonicProvider
from spt_tui.providers.ytmusic import YTMusicProvider

RESULTS = []


def check(name, cond, detail=""):
    RESULTS.append((name, bool(cond), detail))
    print(("PASS" if cond else "FAIL"), "-", name, (("  :: " + detail) if detail and not cond else ""))


# --------------------------------------------------------------- providers -- #
class FakePlayer:
    available = True
    def unavailable_reason(self): return None


def test_local():
    tmp = tempfile.mkdtemp(prefix="spt_edit_pl_")
    lib = LocalLibrary("ytmusic", path=os.path.join(tmp, "lib.json"))
    p = YTMusicProvider(client=object(), player=FakePlayer(), stream_resolver=None, library=lib)
    pl = lib.create_playlist("Old", "first")
    spec = p.playlist_edit_spec({"id": pl["id"], "name": "Old"})
    check("local: editable, name + description only", spec["editable"] and spec["fields"] == ["name", "description"],
          repr(spec))
    check("local: current values", spec["values"] == {"name": "Old", "description": "first"}, repr(spec["values"]))
    p.update_playlist_details(pl["id"], {"name": "New", "description": "second"})
    got = lib.playlist(pl["id"])
    check("local: saved", got["name"] == "New" and got["description"] == "second", repr(got))
    spec = p.playlist_edit_spec({"id": "RDCLAK5uy_followed", "name": "Theirs"})
    check("local: a followed playlist is not yours", not spec["editable"] and "not yours" in spec["reason"],
          repr(spec))
    try:
        p.update_playlist_details("RDCLAK5uy_followed", {"name": "x"})
        check("local: writing a followed one raises", False)
    except ProviderError:
        check("local: writing a followed one raises", True)


def test_subsonic():
    p = SubsonicProvider(url="http://nas:4533", user="me", password="pw", player=FakePlayer())
    calls = []
    lists = [{"id": "1", "name": "Mine", "owner": "me", "comment": "c", "public": False, "songCount": 2},
             {"id": "2", "name": "Theirs", "owner": "bob", "public": True, "songCount": 1}]

    def call(endpoint, params=None, **k):
        calls.append((endpoint, params))
        if endpoint == "getPlaylists":
            return {"playlists": {"playlist": lists}}
        return {}
    p._call = call
    spec = p.playlist_edit_spec({"id": "1"})
    check("subsonic: own one: name, description, public (no collaborative)",
          spec["editable"] and spec["fields"] == ["name", "description", "public"], repr(spec))
    check("subsonic: current values", spec["values"] == {"name": "Mine", "description": "c", "public": False},
          repr(spec["values"]))
    spec = p.playlist_edit_spec({"id": "2"})
    check("subsonic: another user's is refused, naming the owner", not spec["editable"] and "bob" in spec["reason"],
          repr(spec))
    p.update_playlist_details("1", {"name": "Renamed", "public": True})
    ep, params = calls[-1]
    check("subsonic: updatePlaylist with name and public=true",
          ep == "updatePlaylist" and ("name", "Renamed") in params and ("public", "true") in params
          and ("playlistId", "1") in params, repr(calls[-1]))


class SpInner:
    def __init__(self, owner="me", fail=None):
        self.owner, self.fail, self.changed = owner, fail, []

    def playlist(self, pid, fields=None):
        return {"id": pid, "name": "Gym", "description": "Rock &amp; roll &#x27;80s", "public": True,
                "collaborative": False, "owner": {"id": self.owner, "display_name": self.owner}}

    def current_user(self): return {"id": "me", "product": "premium"}

    def playlist_change_details(self, pid, **kw):
        if self.fail:
            raise self.fail
        self.changed.append((pid, kw))


def test_spotify():
    inner = SpInner()
    p = SpotifyProvider(); p.sp = inner
    spec = p.playlist_edit_spec({"id": "pl1"})
    check("spotify: own one: the four fields", spec["editable"]
          and spec["fields"] == ["name", "description", "public", "collaborative"], repr(spec))
    check("spotify: the description is unescaped", spec["values"]["description"] == "Rock & roll '80s",
          repr(spec["values"]))
    p.update_playlist_details("pl1", {"collaborative": True})
    check("spotify: collaborative forces private",
          inner.changed[-1] == ("pl1", {"collaborative": True, "public": False}), repr(inner.changed))
    p2 = SpotifyProvider(); p2.sp = SpInner(owner="someone")
    spec = p2.playlist_edit_spec({"id": "pl1"})
    check("spotify: someone else's is refused", not spec["editable"] and "someone" in spec["reason"], repr(spec))

    class E403(Exception):
        http_status = 403
    p3 = SpotifyProvider(); p3.sp = SpInner(fail=E403("Forbidden"))
    try:
        p3.update_playlist_details("pl1", {"name": "x"})
        check("spotify: a refused write raises a readable error", False)
    except ProviderError as exc:
        check("spotify: a refused write raises a readable error", "owner" in str(exc), str(exc))


# --------------------------------------------------------------------- app -- #
class Fake:
    def __init__(self, editable=True, fail=None):
        self.editable, self.fail = editable, fail
        self.saved = []
        self.names = {"pl1": "Gym Mix"}

    def has_cached_token(self): return True

    def user_playlists(self, limit=50, offset=0):
        return {"items": [{"id": k, "name": v, "uri": "spotify:playlist:" + k, "type": "playlist",
                           "owner": {"id": "me"}, "tracks": {"total": 4}} for k, v in self.names.items()],
                "next": None}

    def playlist_edit_spec(self, pl):
        if not self.editable:
            return {"editable": False, "reason": "This playlist is not yours (it belongs to bob).", "fields": [],
                    "values": {}}
        return {"editable": True, "reason": "", "fields": ["name", "description", "public", "collaborative"],
                "values": {"name": self.names["pl1"], "description": "d", "public": True, "collaborative": False}}

    def update_playlist_details(self, pid, changes):
        if self.fail:
            raise ProviderError(self.fail)
        self.saved.append((pid, dict(changes)))
        if "name" in changes:
            self.names[pid] = changes["name"]
        return True

    def devices(self): return []
    def get_playback(self): return {}
    def ensure(self): return self
    def check_saved_tracks(self, ids, on_batch=None): return [False] * len(ids)
    def current_user(self): return {"id": "me"}


class TApp(SptPy):
    def __init__(self, fake):
        super().__init__()
        self.spotify = fake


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


def status(app):
    try:
        return str(app.status_line.render())
    except Exception:
        return ""


async def open_edit(app, pilot):
    await poll(pilot, lambda: len(app.pl_list.children) > 0)
    app.pl_list.focus()
    app.pl_list.index = 0
    await pilot.pause()
    await pilot.press("ctrl+e")
    return await poll(pilot, lambda: _isolate.showing(app, EditPlaylistScreen))


async def test_app(size):
    config.LOCAL_CFG = {}
    fake = Fake()
    app = TApp(fake)
    async with app.run_test(size=size) as pilot:
        await pilot.pause()
        pause_intervals(app)
        ok = await open_edit(app, pilot)
        check(f"{size}: D on a sidebar playlist opens the Edit card", ok, type(app.screen).__name__)
        if not ok:
            return
        scr = app.screen
        card = scr.query_one(".card")
        check(f"{size}: title and Save button", "Edit playlist" in str(card.border_title)
              and "Save" in str(scr.query_one("#cp_create").label), str(card.border_title))
        check(f"{size}: prefilled", scr.name_input.value == "Gym Mix" and scr.desc_input.value == "d")
        check(f"{size}: current visibility marked", "●" in str(scr.query_one("#cp_vis_public").label))
        ok_fit = all(w.region.right <= size[0] and w.region.bottom <= size[1] and w.region.width > 0
                     for w in (scr.query_one("#cp_create"), scr.query_one("#cp_cancel"), scr.name_input))
        check(f"{size}: fits (buttons and name on screen)", ok_fit)
        await pilot.press("enter", "enter")      # name -> description -> save, nothing changed
        await pilot.pause()
        err = str(scr.query_one(".card-error").render())
        check(f"{size}: nothing changed: the card stays with an error",
              isinstance(app.screen, EditPlaylistScreen) and "Nothing has changed" in err, err)
        scr.name_input.value = "Leg Day"
        scr.name_input.focus()
        await pilot.press("enter", "enter")
        ok = await poll(pilot, lambda: fake.saved)
        check(f"{size}: Save sends only what changed", fake.saved == [("pl1", {"name": "Leg Day"})], repr(fake.saved))
        ok = await poll(pilot, lambda: any("Leg Day" in str(li.data.get("name")) for li in app.pl_list.children))
        check(f"{size}: the sidebar shows the new name without leaving", ok)
        ok = await poll(pilot, lambda: "Playlist saved" in status(app))
        check(f"{size}: and says so", ok, status(app))

        # Collaborative -> private, both sent.
        fake.saved.clear()
        await open_edit(app, pilot)
        scr = app.screen
        scr.query_one("#cp_col_yes").press()
        await pilot.pause()
        check(f"{size}: collaborative unmarks public", "●" in str(scr.query_one("#cp_vis_private").label))
        scr.query_one("#cp_create").press()
        await poll(pilot, lambda: fake.saved)
        check(f"{size}: collaborative saved as private",
              fake.saved == [("pl1", {"public": False, "collaborative": True})], repr(fake.saved))

        # A provider error is visible.
        fake.fail = "Spotify refused it"
        await open_edit(app, pilot)
        app.screen.name_input.value = "Other"
        app.screen.query_one("#cp_create").press()
        ok = await poll(pilot, lambda: "Could not save" in status(app) and "refused" in status(app))
        check(f"{size}: provider error shown", ok, status(app))

        # Not yours: warning, no card.
        fake.fail, fake.editable = None, False
        app.pl_list.focus(); await pilot.pause()
        await pilot.press("ctrl+e")
        ok = await poll(pilot, lambda: "cannot be edited" in status(app))
        check(f"{size}: someone else's: clear warning", ok and "not yours" in status(app), status(app))
        check(f"{size}: …and no card", not isinstance(app.screen, EditPlaylistScreen))


async def test_card_only_fields():
    """Subsonic-like (no collaborative) and local (no visibility) cards; ES."""
    config.LOCAL_CFG = {}
    app = TApp(Fake())
    async with app.run_test(size=(70, 20)) as pilot:
        await pilot.pause()
        pause_intervals(app)
        got = []
        app.push_screen(EditPlaylistScreen("on Navidrome", ["name", "description", "public"],
                                           {"name": "A", "description": "", "public": False}), got.append)
        await pilot.pause()
        scr = app.screen
        check("subsonic card: public row, no collaborative row",
              bool(scr.query("#cp_vis_public")) and not scr.query("#cp_col_yes"))
        scr.query_one("#cp_vis_public").press(); await pilot.pause()
        scr.query_one("#cp_create").press(); await pilot.pause()
        check("subsonic card: returns public only", got == [{"public": True}], repr(got))
        got.clear()
        app.push_screen(EditPlaylistScreen("in the local library", ["name", "description"],
                                           {"name": "A", "description": "x"}), got.append)
        await pilot.pause()
        scr = app.screen
        check("local card: no visibility rows", not scr.query("#cp_vis_public") and scr.desc_input is not None)
        scr.desc_input.value = "y"
        scr.query_one("#cp_create").press(); await pilot.pause()
        check("local card: returns the description", got == [{"description": "y"}], repr(got))
    try:
        i18n.set_language("es")
        app = TApp(Fake())
        async with app.run_test(size=(70, 20)) as pilot:
            await pilot.pause()
            pause_intervals(app)
            app.push_screen(EditPlaylistScreen("en Spotify", ["name", "description", "public", "collaborative"],
                                               {"name": "A"}))
            await pilot.pause()
            scr = app.screen
            check("es: title and button translated", "Editar playlist" in str(scr.query_one(".card").border_title)
                  and "Guardar" in str(scr.query_one("#cp_create").label))
            check("es: keys line translated", "guardar" in str(scr.query_one(".card-keys").render()))
    finally:
        i18n.set_language("en")


def main():
    for fn in (test_local, test_subsonic, test_spotify):
        try:
            fn()
        except Exception:
            traceback.print_exc()
            check(fn.__name__ + " raised", False)
    for fn, args in ((test_app, ((140, 40),)), (test_app, ((70, 20),)), (test_card_only_fields, ())):
        try:
            asyncio.run(fn(*args))
        except Exception:
            traceback.print_exc()
            check(fn.__name__ + " raised", False)
    okc = sum(1 for _, c, _ in RESULTS if c)
    print(f"{okc}/{len(RESULTS)} checks passed")
    sys.exit(0 if okc == len(RESULTS) else 1)


if __name__ == "__main__":
    main()
