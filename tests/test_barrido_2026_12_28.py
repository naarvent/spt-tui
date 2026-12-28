"""Bug sweep of 2026-12-28: views opened over one still loading, the palette, mini mode, the hidden sidebar.

Run standalone:  python tests/test_barrido_2026_12_28.py
"""
import _isolate  # noqa: F401  (private data dir; before any spt_tui import)
import asyncio
import os
import sys
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from textual.command import CommandPalette
from spt_tui import i18n
from spt_tui.app import SptPy
from spt_tui.app.keys_screen import KeysScreen
from spt_tui.playback.local_player import LocalPlayer
from spt_tui.app.mpris_view import MprisMixin

MprisMixin._mpris_start = lambda self: None
LocalPlayer.start = lambda self, *a, **k: None
# No sign-in card from the start-up check: on a slow runner it arrives in the middle of the test.
SptPy._open_spotify_setup = lambda self, *a, **k: False
RESULTS = []


def check(name, cond, detail=""):
    RESULTS.append(bool(cond))
    print(("PASS" if cond else "FAIL"), "-", name, f"  :: {detail}" if detail and not cond else "")


async def main():
    app = SptPy()
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.pause()
        while len(app.screen_stack) > 1:
            app.pop_screen()
            await pilot.pause()

        # A view asked for before these must not land on top of them.
        for name, opening in (("Help", app.action_help), ("Devices", app.action_manage_devices)):
            old = app._new_view_token("playlist", "x")
            opening()
            await pilot.pause()
            check(f"{name} retires the view that was loading", not app._is_current_view("playlist", "x", old))
            app.action_escape_to_menu()
            await pilot.pause()

        # ? after leaving Help for another view opens Help (it closed that view).
        app.action_help()
        await pilot.pause()
        app.action_prompt_settings()
        await pilot.pause()
        check("Help is over once another view replaced it", not app._help_on)
        app.action_escape_to_menu()
        await pilot.pause()

        # The palette: only the app's own entries, and never over a card.
        titles = [c.title for c in app.get_system_commands(app.screen)]
        check("no Textual theme entry", "Theme" not in titles, str(titles[:6]))
        app.action_command_palette()
        await pilot.pause()
        check("the palette opens", isinstance(app.screen, CommandPalette))
        await pilot.press("escape")
        await pilot.pause()
        app.action_quick_tour()
        await pilot.pause()
        depth = len(app.screen_stack)
        app.action_command_palette()
        await pilot.pause()
        check("not over a card", len(app.screen_stack) == depth)
        app.pop_screen()
        app.action_edit_keys()
        await pilot.pause()
        if isinstance(app.screen, KeysScreen):
            app.action_command_palette()
            await pilot.pause()
            check("nor over the key editor", isinstance(app.screen, KeysScreen))
            app.pop_screen()
        await pilot.pause()

        # Mini mode: Esc and opening a view bring the rest back.
        left = app.query_one("#left_col")
        app.action_mini_mode()
        await pilot.pause()
        check("mini mode hides the lists", not left.display)
        app.action_escape_to_menu()
        await pilot.pause()
        check("Esc leaves mini mode", left.display and not app._mini)
        app.action_mini_mode()
        app.action_help()
        await pilot.pause()
        check("opening a view leaves mini mode", app.query_one("#right").display and not app._mini)
        app.action_escape_to_menu()
        await pilot.pause()

        # Going to a list of the hidden sidebar shows it.
        app.action_toggle_sidebar()
        await pilot.pause()
        check("sidebar hidden", not left.display)
        app.pl_list.focus()
        await pilot.pause()
        check("going to its list shows it", left.display)

        # The sleep timer stops the bar at once.
        calls = []
        app.spotify = SimpleNamespace(name="fake", pause=lambda: calls.append(1))
        app._now_internal_is_playing = True
        app._sleep_now()
        for _ in range(20):
            await pilot.pause(0.05)
            if not app._now_internal_is_playing:
                break
        check("the sleep timer pauses and the bar says so", calls and not app._now_internal_is_playing)

        i18n.set_language("es")
        app.action_edit_keys()
        await pilot.pause()
        app.pop_screen()
    from spt_tui.app.settings_view import SettingsMixin
    host = SimpleNamespace(_settings_field=lambda label, w, text: [text])
    field = next(x for x in SettingsMixin._local_files_settings_widgets(host) if isinstance(x, str))
    check("Local files says found / not found in Spanish", "encontrada" in field, field)
    i18n.set_language("en")
    print(f"{sum(RESULTS)}/{len(RESULTS)} checks passed")
    return all(RESULTS)


if __name__ == "__main__":
    sys.exit(0 if asyncio.run(main()) else 1)
