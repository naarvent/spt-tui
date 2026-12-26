"""Things that answered nothing, or something wrong, when used by hand (2026-12-22)."""
import _isolate  # noqa: F401  (first: isolates the config and data folders)
import asyncio
import sys

from spt_tui.app.playback import playback_reason
from spt_tui.app.server_library import entry_label
from spt_tui.providers.mpv_backed import MpvBackedProvider
from spt_tui.app import SptPy

results = []


def check(name, cond, detail=""):
    results.append((name, bool(cond)))
    print(("PASS" if cond else "FAIL") + " - " + name + ("" if cond else f"   :: {detail}"))


class Player:
    entries = []

    def playlist_entries(self):
        return self.entries


class Prov:
    name = "ytmusic"
    display_name = "YouTube Music"

    def has_cached_token(self): return True
    def user_playlists(self, limit=50, offset=0): return {"items": [], "next": None, "total": 0}
    def get_playback(self): return {}
    def recently_played(self, limit=50): return {"items": []}
    def ensure(self): return self


class TApp(SptPy):
    def __init__(self, prov):
        super().__init__()
        self.spotify = prov


def mpv(entries, repeat="off", up=True, pending=None):
    p = MpvBackedProvider.__new__(MpvBackedProvider)
    p._repeat, p._player = repeat, Player()
    p._player.entries = entries
    p._pending_idle = lambda: pending
    p._mpv_up = lambda: up
    return p


def test_has_next():
    a, b = {"filename": "a", "current": True}, {"filename": "b"}
    check("a song after this one: there is a next", mpv([a, b]).has_next() is True)
    check("the last song: no next", mpv([b, a]).has_next() is False)
    check("the last song, repeating the list: next goes round", mpv([b, a], "context").has_next() is True)
    check("repeating ONE song still lets you skip to the next", mpv([a, b], "track").has_next() is True)
    pend = {"index": 1, "tracks": [1, 2]}
    check("a session to resume, on its last song: no next", mpv([], pending=pend).has_next() is False)


def test_reasons():
    e = Exception("http status: 403, code: -1 - https://x:\n Player command failed: Restriction violated, reason: UNKNOWN")
    check("a 403 of Spotify is said in words", "http" not in playback_reason(e) and "403" not in playback_reason(e),
          playback_reason(e))
    check("no active device: says where to choose one", "Devices" in playback_reason(Exception("No active device found")))
    check("an empty error still says something", playback_reason(ValueError()) == "ValueError")


def test_labels():
    class P:
        name = "local"
    check("local files have no server", "Server" not in entry_label(P()), entry_label(P()))
    P.name = "subsonic"
    check("Navidrome keeps Server Library", entry_label(P()) == "Server Library")


async def test_keys():
    app = TApp(Prov())
    async with app.run_test(size=(120, 36)) as pilot:
        await pilot.pause()
        said, calls = [], []
        app._notify = lambda m, **kw: said.append(m)
        app._notify_from_thread = lambda m, **kw: said.append(m)
        app._playback_allowed = lambda cap: True
        app._cap = lambda name: True
        app._run_playback_call = lambda fn, resync_after=None: fn()
        app._now_internal_track_id = None
        app._bar_last_track = None
        prov = app.spotify
        prov.next = lambda: calls.append("next")
        prov.has_next = lambda: False
        app.action_next(); app.action_play_pause(); app.action_prev_logic()
        check("N, Space and P with nothing playing say so", len(said) == 3 and not calls
              and all("Nothing is playing" in m for m in said), f"{said} {calls}")
        said.clear(); app._now_internal_track_id = "t1"
        app.action_next()
        check("N on the last song says there are no more", said == ["[b]No more songs in the queue.[/b]"], str(said))
        said.clear(); prov.has_next = lambda: True
        app.action_next()
        check("N with songs left skips without a word", calls == ["next"] and not said, f"{calls} {said}")

        prov.name = "local"
        check("a path that is not there: «not found», not «playlist no longer exists»",
              app._import_not_found("/no/such.m3u8") and "/no/such.m3u8" in said[-1], str(said))
        check("a link is still looked up", not app._import_not_found("https://music.youtube.com/playlist?list=PL1"))

        app._now_internal_track_id = None
        app._now_item = None
        app.action_toggle_lyrics()
        await pilot.pause(0.3)
        check("lyrics with nothing playing: says it, looks nothing up",
              "Nothing is playing" in (getattr(app, "_lyrics_empty_text", "") or ""),
              repr(getattr(app, "_lyrics_empty_text", None)))


if __name__ == "__main__":
    test_has_next(); test_reasons(); test_labels()
    asyncio.run(test_keys())
    bad = [n for n, ok in results if not ok]
    print("\n==== SUMMARY (silent keys) ====")
    print(f"{len(results) - len(bad)}/{len(results)} checks passed")
    sys.exit(1 if bad else 0)
