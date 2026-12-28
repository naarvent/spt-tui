"""Import from Spotify with a slow account (teofu, 2026-12-28: "Enter did nothing, a tiny window opened and
closed"): the first card survives a second Enter, a "reading" card shows at once, repeated keys do not close
it nor keep the choice from opening, Esc drops the answer, and an error closes it.

Run standalone:  python tests/test_import_reading_card.py
"""
import _isolate  # noqa: F401  (private data dir; before any spt_tui import)
import asyncio
import os
import sys
import threading
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from spt_tui.app import SptPy
from spt_tui.app.mpris_view import MprisMixin
from spt_tui.app.playlist_dialogs import ImportSpotifyScreen, ReadingScreen
from spt_tui.app.spotify_import_view import ImportMethodScreen
from spt_tui.playback.local_player import LocalPlayer
from spt_tui.spotify import spotify_import as si

MprisMixin._mpris_start = lambda self: None
LocalPlayer.start = lambda self, *a, **k: None
# No sign-in card from the start-up check: on a slow runner it arrives after the test cleared the screens.
SptPy._open_spotify_setup = lambda self, *a, **k: False
RESULTS = []
SUMMARY = {"liked": 3, "albums": 1, "artists": 0, "playlists": [{"id": "x", "name": "[Rock] mix", "total": 2}]}


def check(name, cond, detail=""):
    RESULTS.append(bool(cond))
    print(("PASS" if cond else "FAIL"), "-", name, f"  :: {detail}" if detail and not cond else "")


async def until(pilot, cond, seconds=6.0):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if cond():
            return True
        await pilot.pause(0.02)
    return False


async def main():
    gate = threading.Event()
    fail = []

    class Slow:
        def __init__(self, reader):
            pass

        def summary(self):
            gate.wait(20)
            if fail:
                raise RuntimeError("no network")
            return SUMMARY
    si.SpotifySource = Slow
    si.spotify_credentials_configured = lambda: True
    si.spotify_token_cached = lambda: True
    app = SptPy()
    app._spotify_import_supported = lambda: True
    app._spotify_reader_factory = lambda: None
    started = []
    app._start_spotify_import = lambda keys, **k: started.append(keys)
    async with app.run_test(size=(100, 32)) as pilot:
        await pilot.pause()
        while len(app.screen_stack) > 1:
            app.pop_screen()
            await pilot.pause()

        def name():
            return type(app.screen).__name__

        app.action_import_spotify_menu()
        app.action_import_spotify_menu()
        await pilot.pause()
        check("asked twice: one card", len(app.screen_stack) == 2 and name() == "ImportMethodScreen", name())
        app.screen._opened_at = time.monotonic()
        await pilot.press("enter")
        await pilot.pause()
        check("the second Enter of a double press does not choose", isinstance(app.screen, ImportMethodScreen), name())
        app.screen._opened_at -= 1
        await pilot.press("enter")
        await pilot.pause()
        check("the reading card shows at once", isinstance(app.screen, ReadingScreen), name())
        await pilot.press("enter", "enter", "space", "down")
        await pilot.pause()
        check("more keys do not close it", isinstance(app.screen, ReadingScreen), name())
        gate.set()
        ok = await until(pilot, lambda: isinstance(app.screen, ImportSpotifyScreen))
        check("then the choice, although keys were pressed", ok and len(app.screen_stack) == 2, name())
        app.screen.dismiss(None)
        await pilot.pause()

        gate.clear()
        app.action_import_from_spotify()
        await pilot.pause()
        await pilot.press("escape")
        await pilot.pause()
        check("Esc closes it", len(app.screen_stack) == 1 and not app._import_reading, name())
        gate.set()
        await pilot.pause(0.3)
        check("and its late answer opens nothing", len(app.screen_stack) == 1, name())

        fail.append(1)
        app.action_import_from_spotify()
        ok = await until(pilot, lambda: "no network" in str(getattr(app, "_status_markup", "")))
        check("an error closes it and says why", ok and len(app.screen_stack) == 1, f"{name()} {app._status_markup}")
        fail.clear()

        gate.clear()
        app._navidrome_spotify({}, False)
        await pilot.pause()
        check("Send to Navidrome from Spotify: the same card", isinstance(app.screen, ReadingScreen), name())
        await pilot.press("enter")
        gate.set()
        ok = await until(pilot, lambda: isinstance(app.screen, ImportSpotifyScreen))
        check("then its choice", ok, name())

        app.screen.dismiss(None)
        await pilot.pause()

        # Opening an item can block for longer than the guard against its second event.
        opened = []

        def slow_open(item):
            opened.append(item)
            time.sleep(0.9)
        app._open_library_item = slow_open
        app.level = app.LVL_SECTION_CONTENT
        app.section_idx = app.section_order.index("lib")
        app.lib_list.index = 1
        app.lib_list.focus()
        await pilot.pause()
        await pilot.press("enter")
        await pilot.pause(0.2)
        check("one Enter opens a slow item once", len(opened) == 1, str(opened))
    print(f"{sum(RESULTS)}/{len(RESULTS)} checks passed")
    return all(RESULTS)


if __name__ == "__main__":
    sys.exit(0 if asyncio.run(main()) else 1)
