"""The key-hints bar does not keep every key it has ever drawn (2026-12-27).

Textual 8.2.8: ``Footer.compose`` binds each new key to ``Footer.compact`` and the bindings of
the keys it replaces are never dropped. The bar redraws on every change of focus or view, so a
session of browsing grew by about 60 MB a minute, with the bar hidden too.

Offline: a fake provider, Textual Pilot.

Run standalone:  python tests/test_footer_leak.py
"""
import _isolate  # noqa: F401  (private data dir; before any spt_tui import)
import os, sys, asyncio, gc, traceback

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from textual.widgets import Footer
from textual.widgets._footer import FooterKey
from spt_tui import config
from spt_tui.app import SptPy

RESULTS = []
REDRAWS = 40


def check(name, cond, detail=""):
    RESULTS.append((name, bool(cond), detail))
    print(("PASS" if cond else "FAIL"), "-", name, (("  :: " + detail) if detail and not cond else ""))


class Fake:
    def has_cached_token(self): return True
    def user_playlists(self, limit=50, offset=0): return {"items": [], "next": None}
    def devices(self): return []
    def get_playback(self): return {}
    def ensure(self): return self


class TApp(SptPy):
    def __init__(self):
        super().__init__()
        self.spotify = Fake()


def alive():
    gc.collect()
    return sum(isinstance(o, FooterKey) for o in gc.get_objects())


async def redraw(app, pilot):
    for _ in range(REDRAWS):
        app.screen.refresh_bindings()
        await pilot.pause()


async def one(shown):
    config.save_local_config = lambda cfg: None
    config.LOCAL_CFG = {"show_key_hints": shown}
    app = TApp()
    tag = "shown" if shown else "hidden"
    async with app.run_test(size=(160, 40)) as pilot:
        for _ in range(4):
            await pilot.pause(); await asyncio.sleep(0.05)
        bar = app.query_one(Footer)
        await redraw(app, pilot)
        first, keys = alive(), len(bar.query(FooterKey))
        await redraw(app, pilot)
        check(f"{tag}: {REDRAWS} more redraws keep no old keys", alive() <= first + keys,
              f"{first} -> {alive()} ({keys} on the bar)")
        check(f"{tag}: the bar has keys only when it is shown", bool(keys) is shown, f"{keys} keys")
        if not shown:
            app._apply_key_hints(True)
            for _ in range(3):
                await pilot.pause()
            check("hidden then shown: the keys are drawn", len(bar.query(FooterKey)) > 3,
                  f"{len(bar.query(FooterKey))} keys")
            app._apply_key_hints(False)
            for _ in range(3):
                await pilot.pause()
            check("hidden again: the keys are gone", not bar.query(FooterKey))
        app.exit()


def expected(app):
    """The actions the bar should list for what has the focus now."""
    return {b.action for (_, b, _, _) in app.screen.active_bindings.values() if b.show}


async def settings_show():
    """Hidden, the bar is not redrawn at all; shown from Settings it has the keys of the
    current context at once, with no further change of focus."""
    saved = {}
    config.save_local_config = lambda cfg: saved.update(cfg)
    config.LOCAL_CFG = {"show_key_hints": False}
    app = TApp()
    real, redraws = Footer.recompose, []

    async def counted(self):
        redraws.append(1)
        await real(self)
    Footer.recompose = counted
    try:
        async with app.run_test(size=(160, 40)) as pilot:
            for _ in range(4):
                await pilot.pause(); await asyncio.sleep(0.05)
            redraws.clear()
            await redraw(app, pilot)
            app.search_input.focus(); await pilot.pause()
            app.lib_list.focus(); await pilot.pause()
            check("hidden: never recomposed", not redraws, f"{len(redraws)} times")
            app.action_prompt_settings()
            for _ in range(6):
                await pilot.pause(); await asyncio.sleep(0.05)
            app.hints_select.highlighted = 0            # "Show"
            focused = app.focused
            app.hints_select.action_select()
            for _ in range(3):
                await pilot.pause()
            bar = app.query_one(Footer)
            drawn = {k.action for k in bar.query(FooterKey)}
            check("shown from Settings: the focus has not moved", app.focused is focused or focused is None,
                  f"{focused} -> {app.focused}")
            check("shown from Settings: the keys of this context are there",
                  bool(drawn) and drawn == expected(app), f"{sorted(drawn)} vs {sorted(expected(app))}")
            app.exit()
    finally:
        Footer.recompose = real


def main():
    try:
        asyncio.run(settings_show())
    except Exception as exc:
        traceback.print_exc()
        check("settings ran", False, repr(exc))
    for shown in (False, True):
        try:
            asyncio.run(one(shown))
        except Exception as exc:
            traceback.print_exc()
            check(f"shown={shown} ran", False, repr(exc))
    failed = [r for r in RESULTS if not r[1]]
    print(f"\n{len(RESULTS) - len(failed)}/{len(RESULTS)} checks passed")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
