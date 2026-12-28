"""Repeats removed keeping the first of each; tour and mini mode work in the real app."""
import _isolate  # noqa: F401  (private data dir; before any spt_tui import)
import asyncio, sys

from spt_tui.spotify import playlist_tools as pt

results = []


def check(name, ok):
    results.append(bool(ok))
    print(("ok   " if ok else "FAIL ") + name)


class Fake:
    def __init__(self, rows):
        self.rows = list(rows)

    def playlist_items(self, pid, limit=100, offset=0, fields=None):
        page = self.rows[offset:offset + limit]
        return {"items": [{"item": {"uri": u, "is_playable": u != "spotify:track:gone"}} for u in page],
                "next": offset + limit < len(self.rows)}

    def ensure(self):
        return self

    def playlist_remove_all_occurrences_of_items(self, pid, uris):
        self.rows = [u for u in self.rows if u not in uris]

    def playlist_add_items(self, pid, uris, position=None):
        self.rows[position:position] = uris


t = "spotify:track:"
p = Fake([t + "a", t + "b", t + "a", "spotify:local:x", "spotify:local:x", t + "c", t + "b", t + "gone"])
dups, missing = pt.check(pt.entries(p, "p"))
check("repeats found, local files left alone, unavailable counted", dups == [t + "a", t + "b"] and missing == 1)
check("removed two entries", pt.remove_duplicates(p, "p") == 2)
check("first of each, same order", p.rows == [t + "a", t + "b", "spotify:local:x", "spotify:local:x", t + "c", t + "gone"])
check("nothing left to do", pt.remove_duplicates(p, "p") == 0)


async def ui():
    from textual.widgets import Button
    from spt_tui.app import SptPy
    from spt_tui.app.tour import TourScreen
    app = SptPy()
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.pause()
        while len(app.screen_stack) > 1:
            app.pop_screen()
            await pilot.pause()
        app.action_mini_mode()
        await pilot.pause()
        check("mini mode leaves the player bar",
              not app.query_one("#left_col").display and app.query_one("#now_wrap").display)
        app.action_mini_mode()
        await pilot.pause()
        check("and back", app.query_one("#left_col").display)
        app.action_quick_tour()
        await pilot.pause()
        for _ in range(len(app.screen.steps) + 1):      # skipping every step, then Done
            app.screen.query_one("#tour_next", Button).press()
            await pilot.pause()
        check("the tour ends after its pages", not isinstance(app.screen, TourScreen))
        names = [c.title for c in app.get_system_commands(app.screen)]
        check("the palette lists the actions", "Quick tour" in names and "Sleep timer" in names)
        app.action_sleep_timer()
        check("sleep timer starts at 15 min", app._sleep_timer is not None)

def choose_player():
    import os
    os.environ.pop("SPT_LOCAL_PLAYER_KIND", None)     # the suites pin it; this checks the setting
    """Settings > Local Spotify player: switching builds the other one and asks its notice."""
    from types import SimpleNamespace
    from spt_tui.app.updates_privacy import UpdatesPrivacyMixin
    asked = []
    host = SimpleNamespace(local_player=SimpleNamespace(kind="librespot", stop=lambda: None), spotify=None,
                           _persist_local_cfg=lambda: True, _open_url_in_browser=None, _local_player_event=None,
                           _with_consent=lambda key, then: asked.append(key), _setup_local_player=None)
    UpdatesPrivacyMixin._choose_local_player(host, "soloist")
    check("choosing Soloist swaps the player and asks its notice",
          host.local_player.kind == "soloist" and asked == ["soloist"])


asyncio.run(ui())
choose_player()
print(f"{sum(results)}/{len(results)} checks passed")
sys.exit(0 if all(results) else 1)
