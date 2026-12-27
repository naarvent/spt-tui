"""Devices: the local player's permanent row, its setup card, and the quick confirmation of a device change."""
import asyncio
import os
import sys
import threading
import time
import types

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _isolate  # noqa: E402,F401

os.environ["SPT_CONSENT"] = "spotify_terms"     # only the player's own notice is under test
from textual.widgets import Button, Static  # noqa: E402

from spt_tui.app import SptPy  # noqa: E402
from spt_tui.app.consent_card import ConsentScreen  # noqa: E402
from spt_tui.app.device_select import DeviceSelectMixin  # noqa: E402
from spt_tui.app.local_player_setup import LocalPlayerSetupScreen, player_state  # noqa: E402
from spt_tui.playback.local_player import LOCAL_START_SENTINEL  # noqa: E402
from spt_tui.privacy import consent  # noqa: E402
from spt_tui.providers.base import Capabilities  # noqa: E402

RESULTS = []


def check(name, cond, detail=""):
    RESULTS.append((name, bool(cond), detail))
    print(("PASS" if cond else "FAIL"), "-", name, (("  :: " + detail) if detail and not cond else ""))


class LP:
    device_name = "spt-tui Local"
    last_error = None
    _enabled = True

    def __init__(self): self.path, self.signed, self.running, self.started, self.stopped = None, False, False, 0, 0
    def binary_path(self): return self.path
    def is_installed(self): return bool(self.path)
    def is_available(self): return self.is_installed() and consent.accepted(consent.LIBRESPOT)
    def is_authenticated(self): return self.signed
    def is_running(self): return self.running
    def maybe_autostart(self): pass
    def stop(self): self.stopped += 1; self.running = False

    def start_and_activate(self):
        self.started += 1; self.signed = self.running = True
        return "LOCAL1"


class Fake:
    name = "spotify"
    display_name = "Spotify"

    def __init__(self):
        self.capabilities = Capabilities(can_podcasts=False, can_list_devices=True)
        self.offline = None

    def has_cached_token(self): return True
    def user_playlists(self, limit=50, offset=0): return {"items": [], "next": None, "total": 0}
    def recently_played(self, limit=50): return {"items": []}
    def ensure(self): return self
    def fmt_duration(self, ms): return "0:00"
    def devices(self): return []
    def get_playback(self): return {}


class TApp(SptPy):
    def __init__(self):
        super().__init__()
        self.spotify = Fake()


async def wait(pilot, cond, timeout=15.0):
    end = time.time() + timeout
    while time.time() < end:
        await pilot.pause()
        try:
            if cond():
                return True
        except Exception:
            pass
        await asyncio.sleep(0.03)
    return False


async def opened(pilot, app, screen, button):
    """The card is on screen and already has its buttons (a slow machine shows it empty first)."""
    return await wait(pilot, lambda: _isolate.showing(app, screen) and bool(app.screen.query(button)), 15.0)


def rows(app):
    return [r["title"] for r in app.query_one("#devices_table")._model_rows]


async def test_app():
    app = TApp()
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.pause()
        lp = app.local_player = LP()
        app.spotify.devices = lambda: [{"id": "PHONE", "name": "Phone", "type": "Smartphone", "is_active": True}]
        app.spotify.get_playback = lambda: {"device": {"id": "LOCAL1"}, "is_playing": True}
        app.action_manage_devices()
        ok = await wait(pilot, lambda: len(rows(app)) == 2)
        check("Devices has the local player without librespot installed or accepted",
              ok and "spt-tui Local" in rows(app)[0] and "(set up)" in rows(app)[0])

        table = app.query_one("#devices_table"); table.focus(); table.move_cursor(row=0); await pilot.pause()
        await pilot.press("enter")
        ok = await opened(pilot, app, ConsentScreen, "#cs_accept")
        check("Enter: the notice comes first", ok and player_state(lp) == "off")
        app.screen.query_one("#cs_accept", Button).press()
        ok = await opened(pilot, app, LocalPlayerSetupScreen, "#lp_later")
        card = app.screen
        check("accepted: straight to the setup card, nothing started", ok and lp.started == 0)
        text = str(card.query_one("#lp_program", Static).render())
        check("it gives the install command", "librespot" in text and card.command in text, text)
        await wait(pilot, lambda: not card.query_one("#lp_start", Button).display)      # painted once
        check("no start button without the program", card.query_one("#lp_start", Button).disabled
              and card.query_one("#lp_copy", Button).display)
        lp.path = "/usr/bin/librespot"
        ok = await wait(pilot, lambda: not card.query_one("#lp_start", Button).disabled)
        check("installed meanwhile: the card notices and offers the sign-in", ok
              and "/usr/bin/librespot" in str(card.query_one("#lp_program", Static).render())
              and not card.query_one("#lp_copy", Button).display)

        await pilot.press("escape")
        await wait(pilot, lambda: not isinstance(app.screen, LocalPlayerSetupScreen))
        check("later: still in Devices, nothing started, still accepted", lp.started == 0
              and bool(app.query("#devices_table")) and consent.accepted(consent.LIBRESPOT))
        app._last_device_select = None
        app._select_device(LOCAL_START_SENTINEL)
        ok = await opened(pilot, app, LocalPlayerSetupScreen, "#lp_later")
        check("choosing it again comes back to the card, without the notice", ok)
        app.screen.query_one("#lp_start", Button).press()
        ok = await wait(pilot, lambda: lp.started == 1)
        check("«Sign in and start» starts it", ok)
        ok = await wait(pilot, lambda: "Playing on" in str(app.status_line.render()))
        check("and says when Spotify confirms it", ok, str(app.status_line.render()))

        lp.running = False
        app._last_device_select = None
        app._select_device(LOCAL_START_SENTINEL)
        ok = await wait(pilot, lambda: lp.started == 2)
        check("set up once: starts with no card", ok and not isinstance(app.screen, LocalPlayerSetupScreen))

        lp.signed = False
        app._setup_local_player()
        await opened(pilot, app, LocalPlayerSetupScreen, "#lp_later")
        app.screen.query_one("#lp_off", Button).press()
        ok = await wait(pilot, lambda: lp.stopped >= 1)
        check("«Turn off» revokes it and stops the program", ok and not consent.accepted(consent.LIBRESPOT))

        app._third_party_select(consent.LIBRESPOT)
        await opened(pilot, app, ConsentScreen, "#cs_accept")
        app.screen.query_one("#cs_accept", Button).press()
        ok = await opened(pilot, app, LocalPlayerSetupScreen, "#lp_later")
        check("turned on from Settings: offers the setup (or later)", ok)
        await pilot.press("escape")
        await wait(pilot, lambda: not isinstance(app.screen, LocalPlayerSetupScreen))

        app.spotify.devices = lambda: (_ for _ in ()).throw(RuntimeError("offline"))
        app._go_to_menu(); await pilot.pause()
        app.action_manage_devices()
        ok = await wait(pilot, lambda: len(rows(app)) == 1)
        check("Spotify does not answer: the local player's row is still there", ok)


def test_confirm():
    """Spotify still answers with the old state right after a transfer: keep asking for a moment."""
    answers = [{}, {"device": {"id": "OLD"}, "is_playing": True}, {"device": {"id": "D"}, "is_playing": True}]
    said, synced = [], []

    class App(DeviceSelectMixin):
        _DEVICE_CONFIRM_WAITS_S = (0.01,) * 6
        def _notify(self, msg, **k): said.append(msg)
        def call_from_thread(self, fn, *a, **k): fn(*a, **k)
        def _refresh_devices_table(self): said.append("list")
        def _sync_playback(self, force=False): synced.append(force)
    app = App()
    app.spotify = types.SimpleNamespace(get_playback=lambda: answers.pop(0))
    app._confirm_device("D", "Phone")
    check("asks until the device is confirmed, then syncs", not answers and synced == [True], repr(answers))
    check("the list is refreshed and the result said", said == ["list", "Playing on [b]Phone[/b]"], repr(said))

    app.spotify = types.SimpleNamespace(get_playback=lambda: {}, rate_limit_left=lambda: 30)
    said.clear()
    app._confirm_device("D", "Phone")
    check("rate-limited: no more requests, and it says it is not confirmed", "not confirmed" in said[-1], repr(said))

    calls = []
    app.spotify = types.SimpleNamespace(get_playback=lambda: calls.append(1) or {})
    app._DEVICE_CONFIRM_WAITS_S = (0.15,) * 6
    said.clear()
    th = threading.Thread(target=app._confirm_device, args=("D", "Phone")); th.start()
    time.sleep(0.05); app._device_confirm_seq += 1; th.join(3)
    check("another device chosen meanwhile: the first one stops quietly", not said and not calls, repr((said, calls)))


if __name__ == "__main__":
    test_confirm()
    asyncio.run(test_app())
    okc = sum(1 for _, c, _ in RESULTS if c)
    print(f"{okc}/{len(RESULTS)} checks passed")
    sys.exit(0 if okc == len(RESULTS) else 1)
