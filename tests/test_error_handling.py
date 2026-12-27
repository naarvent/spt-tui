"""What happens to the errors the app swallows: a missing widget is silent, anything else that
is caught only so the app keeps running is in the log at the default level, once per place."""
import _isolate  # noqa: F401  (first: isolates the config and data folders)
import asyncio
import logging
import sys
from types import SimpleNamespace

from textual.app import ScreenStackError
from textual.css.query import NoMatches

from spt_tui import config
from spt_tui.app import SptPy
from spt_tui.app.navigation import NavigationMixin
from spt_tui.app.now_bar import NowBarMixin
from spt_tui.app.search_feedback import SearchFeedbackMixin
from spt_tui.app.setup_screen import SpotifySetupScreen

results = []


def check(name, cond, detail=""):
    results.append((name, bool(cond)))
    print(("PASS" if cond else "FAIL") + " - " + name + ("" if cond else f"   :: {detail}"))


def raising(exc):
    def query_one(*a, **k):
        raise exc("gone")
    return query_one


def test_missing_widgets():
    calls = (
        ("help highlight", lambda h: NavigationMixin._update_section_highlight(h, "help")),
        ("search subtitle", lambda h: SearchFeedbackMixin._search_subtitle(h, "x")),
        ("search pulse", lambda h: SearchFeedbackMixin._apply_search_pulse(h, True)),
        ("setup status", lambda h: SpotifySetupScreen._set_status(h, "x")),
        ("setup error", lambda h: SpotifySetupScreen._set_error(h, "x")),
        ("progress bar width", lambda h: NowBarMixin._np_full_bar_width(h)),
    )
    # ScreenStackError: App.query_one while the app is closing (timers can still fire)
    for exc in (NoMatches, ScreenStackError):
        for name, call in calls:
            host = SimpleNamespace(query_one=raising(exc), size=SimpleNamespace(width=100))
            try:
                call(host)
                ok, why = True, ""
            except Exception as e:
                ok, why = False, repr(e)
            check(f"{name}: a {exc.__name__} is not an error", ok, why)


class Keep(logging.Handler):
    def __init__(self):
        super().__init__()
        self.lines = []
        self.setFormatter(config._formatter)          # the real one: it redacts

    def emit(self, record):
        self.lines.append(self.format(record))


def swallow(message):
    try:
        raise ValueError(message)
    except Exception:
        config.warn_ignored()


def test_warn_ignored():
    keep = Keep()
    config.logger.addHandler(keep)
    try:
        check("the default level is INFO, where debug lines are lost", config.logger.level == logging.INFO)
        for _ in range(3):
            swallow("http://host/rest/ping?u=me&t=abc123&s=salt99")
        check("one line however often the same place fails", len(keep.lines) == 1, len(keep.lines))
        text = keep.lines[0] if keep.lines else ""
        check("...with the level, the place and the traceback",
              "[WARNING]" in text and "swallow" in text and "Traceback" in text, text)
        check("...and no secrets", "abc123" not in text and "salt99" not in text, text)
        try:
            raise KeyError("other")
        except Exception:
            config.warn_ignored()
        check("another place is reported on its own", len(keep.lines) == 2, len(keep.lines))
    finally:
        config.logger.removeHandler(keep)


async def test_normal_use_is_quiet():
    """Conditions that happen all the time must not fill the log."""
    class Prov:
        name, display_name = "ytmusic", "YouTube Music"

        def has_cached_token(self): return True
        def user_playlists(self, limit=50, offset=0): return {"items": [], "next": None, "total": 0}
        def get_playback(self): return {}
        def recently_played(self, limit=50): return {"items": []}
        def ensure(self): return self

    class TApp(SptPy):
        def __init__(self):
            super().__init__()
            self.spotify = Prov()

    keep = Keep()
    app = TApp()
    async with app.run_test(size=(120, 36)) as pilot:
        await pilot.pause()
        config.logger.addHandler(keep)
        try:
            app._go_to_menu()                 # nothing pending to delete
            await pilot.pause()
            app._go_to_menu()
            host = SimpleNamespace(lyrics_box=None, query_one=raising(NoMatches), size=SimpleNamespace(width=100))
            width = NowBarMixin._lyrics_panel_width(host)
        finally:
            config.logger.removeHandler(keep)
    noisy = [x for x in keep.lines if "ignored exception" in x]
    check("going back to the menu and an unmounted lyrics panel log no warning", not noisy, noisy[:1])
    check("...and the panel width still has a fallback", width == 56, width)


test_missing_widgets()
asyncio.run(test_normal_use_is_quiet())
test_warn_ignored()
print(f"{sum(ok for _, ok in results)}/{len(results)} checks passed")
sys.exit(0 if all(ok for _, ok in results) else 1)
