"""The hands-on tour: every step is done with the real keys (the user's own ones too), it never
reaches the music source, and it fits in the smallest window.

Run standalone:  python tests/test_tour.py
"""
import _isolate  # noqa: F401  (private data dir; before any spt_tui import)
import asyncio
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from textual.app import App
from spt_tui import i18n
from spt_tui.app.tour import STEPS, TourScreen
from spt_tui.ui import keymap as km

RESULTS = []


def check(name, cond, detail=""):
    RESULTS.append(bool(cond))
    print(("PASS" if cond else "FAIL"), "-", name, f"  :: {detail}" if detail and not cond else "")


class Host(App):
    """No provider at all: anything the tour asked of one would raise."""
    keymap = km.Keymap()


async def walk(keymap, keys_by_step, size, lang):
    i18n.set_language(lang)
    app = Host()
    app.keymap = keymap
    async with app.run_test(size=size) as pilot:
        scr = TourScreen()
        await app.push_screen(scr)
        await pilot.pause()
        label = f"{size[0]}x{size[1]} {lang}"
        check(f"{label}: practice focused", app.focused is scr.practice)
        body = scr.query_one(".card-body").region

        def visible(when):
            for w in ("#tour_text", "#tour_practice", "#tour_next"):
                r = scr.query_one(w).region
                check(f"{label}: {w} in view {when}", r.height > 0 and body.contains_region(r), f"{r} in {body}")
        for step in list(scr.steps):
            body = scr.query_one(".card-body").region
            visible(step.id)
            before = scr.page
            for key in keys_by_step[step.id]:
                await pilot.press(key)
            await pilot.pause()
            check(f"{label}: step {step.id} done with its keys", scr.page == before + 1, f"page {scr.page}")
        body = scr.query_one(".card-body").region
        visible("at the end")
        check(f"{label}: the end offers Done", app.focused is scr.query_one("#tour_next"))
        await pilot.press("enter")
        await pilot.pause()
        check(f"{label}: closed", app.screen is not scr)
    i18n.set_language("en")


KEYS = {"open": ["down", "up", "enter"], "play": ["down", "enter"], "pause": ["space"], "next": ["n"],
        "like": ["f"], "queue": ["c"], "search": ["slash", *"rain", "enter"], "back": ["escape"],
        "save": ["F", "down", "enter"]}


async def main():
    await walk(km.Keymap(), KEYS, (100, 32), "en")
    await walk(km.Keymap(), KEYS, (70, 20), "es")
    # Remapped keys are the ones it teaches; an action without a key loses its step.
    mine = km.Keymap({"next": "x", "queue_track": ""})
    await walk(mine, dict(KEYS, next=["x"]), (100, 32), "en")

    app = Host()
    async with app.run_test(size=(100, 32)) as pilot:
        scr = TourScreen()
        await app.push_screen(scr)
        await pilot.press("n", "down", "enter")
        check("a key or a list that is not the step's does not advance", scr.page == 0)
        for _ in STEPS:
            scr._skip_step()
        check("every step can be skipped", scr.page == len(STEPS) and scr.practice.playing is not None)
        scr2 = TourScreen()
        await app.push_screen(scr2)
        await pilot.press("escape")
        await pilot.pause()
        check("Esc on the first list closes it", app.screen is not scr2)
    print(f"{sum(RESULTS)}/{len(RESULTS)} checks passed")
    return all(RESULTS)


if __name__ == "__main__":
    sys.exit(0 if asyncio.run(main()) else 1)
