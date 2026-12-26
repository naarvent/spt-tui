"""Keys: one table (spt_tui/ui/keymap.py) for the bindings, the Help view, the
user's keybindings.json and the in-app editor.

Run standalone:  python tests/test_keymap.py
"""
import _isolate  # noqa: F401  (private data dir; before any spt_tui import)
import os, sys, json, asyncio, tempfile
os.environ.setdefault("SPT_CONSENT", "ytmusic,youtube_downloads,librespot,youtube_to_server")   # third-party tools as if accepted (spt_tui/privacy/consent.py)
os.environ.setdefault("SPT_SPICY_LYRICS", "off")
os.environ.setdefault("SPT_LOCAL_PLAYER", "0")
os.environ.setdefault("SPT_OPEN_COMMAND", "true")
os.environ.setdefault("SPT_TUI_CACHE_DIR", tempfile.mkdtemp(prefix="spt_keymap_"))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from textual.widgets import Static, Input, OptionList
from spt_tui import config
from spt_tui.ui import keymap as K
from spt_tui.app import SptPy
from spt_tui.app.keys_screen import KeysScreen

RESULTS = []
def check(name, cond, detail=""):
    RESULTS.append((name, bool(cond), detail))
    print(("PASS" if cond else "FAIL"), "-", name, (("  :: " + detail) if detail and not cond else ""))


def test_table():
    actions = [k.action for k in K.KEYS]
    check("actions are unique", len(actions) == len(set(actions)))
    missing = [a for a in actions if not callable(getattr(SptPy, "action_" + a, None))]
    check("every action exists on the app", not missing, str(missing))
    seen, dup = {}, []
    for kd in K.KEYS:
        for key in K.split_keys(kd.keys):
            nk = K.normalize_key(key)
            if nk in seen: dup.append((nk, seen[nk], kd.action))
            seen[nk] = kd.action
    check("no default key is used twice", not dup, str(dup))
    check("sections known", all(k.section in K.SECTIONS for k in K.KEYS))
    check("display: modifiers", K.display_key("ctrl+shift+p") == "Ctrl+Shift+P")
    check("display: symbols", K.display_key("question_mark") == "?" and K.display_key("less_than_sign") == "<")
    check("display: capital is Shift", K.display_key("R") == "Shift+R" and K.display_key("r") == "R")
    check("display: plus", K.display_key("+") == "+" and K.display_key("ctrl++") == "Ctrl++")
    check("display: several", K.display_keys("?,f1") == "? / F1" and K.display_keys("") == "—")
    check("normalize: char and name are the same key", K.normalize_key("?") == K.normalize_key("question_mark"))
    check("normalize: modifier order and case", K.normalize_key("Shift+CTRL+P") == "ctrl+shift+p")
    check("normalize: plus", K.normalize_key("+") == "plus" and K.normalize_key("ctrl++") == "ctrl+plus")


def test_overrides():
    km = K.Keymap({"next": "x, n", "toggle_mute": "", "help": ["h"], "bogus": "q", "quit": "z",
                   "play_pause": "enter", "prev_logic": "x", "_comment": "ignored"})
    check("override applied", km.keys_for("next") == "x,n")
    check("empty unbinds", km.keys_for("toggle_mute") == "" and not km.is_default("toggle_mute"))
    check("list form", km.keys_for("help") == "h")
    check("unknown action reported", any("bogus" in p for p in km.problems))
    check("fixed action refused", any("quit" in p for p in km.problems) and km.keys_for("quit") == "ctrl+q")
    check("reserved key refused, default kept", km.keys_for("play_pause") == "space"
          and any("reserved" in p for p in km.problems))
    check("clash: first keeps the key, the other keeps its default",
          km.keys_for("prev_logic") == "p" and any("already" in p for p in km.problems), km.keys_for("prev_logic"))
    check("_comment keys are not actions", not any("_comment" in p for p in km.problems))
    km2 = K.Keymap({"toggle_lyrics": "n"})
    check("a default key given away leaves its old action", km2.keys_for("next") == "" and km2.keys_for("toggle_lyrics") == "n")
    check("owner_of", km2.owner_of("n") == "toggle_lyrics" and km2.owner_of("N") is None)
    check("set refuses a taken key with the owner's name", "Play/Pause" in (km2.set("next", "space") or ""))
    check("set refuses reserved", "reserved" in (km2.set("next", "escape") or ""))
    check("set refuses fixed", km2.set("quit", "z") is not None)
    check("set ok", km2.set("next", "ctrl+n") is None and km2.keys_for("next") == "ctrl+n")
    km2.reset("next")
    check("reset one", km2.is_default("next") and not km2.is_default("toggle_lyrics"))
    km2.reset()
    check("reset all", km2.overrides == {} and km2.keys_for("next") == "n")


def test_file():
    d = tempfile.mkdtemp(prefix="km_"); path = os.path.join(d, "keybindings.json")
    check("missing file = defaults", K.Keymap.load(path).overrides == {})
    km = K.Keymap(); km.set("next", "x"); km.save(path)
    check("saved as action: keys", json.load(open(path)) == {"next": "x"})
    check("loaded back", K.Keymap.load(path).keys_for("next") == "x")
    km.reset(); km.save(path)
    check("no overrides -> no file", not os.path.exists(path))
    open(path, "w").write("{nope")
    bad = K.Keymap.load(path)
    check("broken file: defaults + a message", bad.overrides == {} and bad.problems)
    open(path, "w").write("[1]")
    check("wrong shape: defaults + a message", K.Keymap.load(path).problems)


def test_help_text():
    txt = K.help_markup(K.Keymap({"next": "x"}), log_path="/tmp/l.log", keys_file="/tmp/k.json")
    check("every section present", all(s.upper() in txt for s in K.SECTIONS))
    check("shows the user's key", "X " in txt and "Next track" in txt)
    check("changed keys are marked", "•" in txt.split("Next track")[1].split("\n")[0])
    check("files listed", "/tmp/l.log" in txt and "/tmp/k.json" in txt)
    f = K.help_markup(K.Keymap(), "shuffle")
    check("filter by word", "Shuffle on / off" in f and "Next track" not in f)
    f = K.help_markup(K.Keymap(), "ctrl+s")
    check("filter by key", "Shuffle" in f)
    check("no match says so", "Nothing matches" in K.help_markup(K.Keymap(), "zzzzzz"))
    from rich.text import Text
    plain = Text.from_markup(K.help_markup(K.Keymap(), "0.25").replace("$", "")).plain
    check("bracket keys survive the markup", "[ " in plain and "] " in plain, plain[:200])


class Fake:
    name = "fake"
    def has_cached_token(self): return True
    def user_playlists(self, limit=50, offset=0): return {"items": [], "next": None, "total": 0}
    def devices(self): return []
    def get_playback(self): return {}
    def ensure(self): return self


class TApp(SptPy):
    def __init__(self):
        super().__init__(); self.spotify = Fake(); self.hits = []
    def action_next(self): self.hits.append("next")
    def action_toggle_mute(self): self.hits.append("mute")
    def action_toggle_lyrics(self): self.hits.append("lyrics")


def pause_intervals(app):
    for a in ("_now_sync_interval", "_now_tick_interval", "_now_interval"):
        t = getattr(app, a, None)
        if t is not None:
            try: t.pause()
            except Exception: pass


async def poll(fn, timeout=5.0):
    loop = asyncio.get_event_loop(); end = loop.time() + timeout
    while loop.time() < end:
        try: v = fn()
        except Exception: v = None
        if v: return v
        await asyncio.sleep(0.02)
    try: return fn()
    except Exception: return None


async def test_app():
    path = K.file_path()
    json.dump({"next": "x", "toggle_mute": "", "bogus": "1"}, open(path, "w"))
    app = TApp()
    async with app.run_test(size=(130, 40)) as pilot:
        await pilot.pause(); pause_intervals(app)
        await pilot.press("x"); await pilot.press("n"); await pilot.press("m"); await pilot.pause()
        check("file applied at start: new key works, old and unbound do not", app.hits == ["next"], str(app.hits))
        check("problem shown", "bogus" in str(app.status_line.render()))

        app.action_help(); await pilot.pause(); await pilot.pause()
        txt = str(app.query_one("#help_text", Static).render())
        check("Help shows the real keys", "X " in txt and "Mute / unmute" in txt)
        await pilot.press("slash"); await pilot.pause()
        check("/ in Help opens its filter", app.focused is app.help_filter and app.help_filter.display)
        for ch in "shuffle": await pilot.press(ch)
        await pilot.pause()
        txt = str(app.query_one("#help_text", Static).render())
        check("typing filters the rows", "Shuffle" in txt and "Next track" not in txt)
        check("typing in the filter runs no action", app.hits == ["next"], str(app.hits))
        await pilot.press("enter"); await pilot.pause()
        check("Enter keeps the filter and returns to the text", app.focused is app.help_scroll and app.help_filter.value == "shuffle")
        await pilot.press("escape"); await pilot.pause()
        check("Esc clears the filter first", app._help_on and not app.help_filter.display
              and "Next track" in str(app.query_one("#help_text", Static).render()))
        await pilot.press("escape"); await pilot.pause()
        check("second Esc closes Help", not app.query("#help_scroll"))

        app.action_edit_keys()
        scr = await poll(lambda: app.screen if _isolate.showing(app, KeysScreen) else None)
        check("key editor opens", scr is not None)
        await poll(lambda: scr.query_one("#keys_list", OptionList).option_count > 5)
        ol = scr.query_one("#keys_list", OptionList)
        ids = [ol.get_option_at_index(i).id for i in range(ol.option_count)]
        check("fixed keys are not offered", "quit" not in ids and "open" not in ids and "next" in ids)
        ol.highlighted = ids.index("toggle_lyrics"); await pilot.pause()
        await pilot.press("enter"); await pilot.pause()
        check("Enter asks for a key", scr._capturing == "toggle_lyrics")
        await pilot.press("space"); await pilot.pause()
        check("taken key refused with the owner", "Play/Pause" in str(scr.query_one("#keys_status", Static).render())
              and app.keymap.is_default("toggle_lyrics"))
        await pilot.press("enter"); await pilot.press("z"); await pilot.pause()
        check("new key saved", json.load(open(path)).get("toggle_lyrics") == "z", str(json.load(open(path))))
        check("list shows it", "Z " in str(ol.get_option_at_index(ids.index("toggle_lyrics")).prompt))
        await pilot.press("enter"); await pilot.press("escape"); await pilot.pause()
        check("Esc while capturing only cancels", isinstance(app.screen, KeysScreen) and scr._capturing is None)
        ol.highlighted = ids.index("toggle_mute"); await pilot.pause()
        await pilot.press("backspace"); await pilot.pause()
        check("Backspace restores the default", app.keymap.is_default("toggle_mute") and app.keymap.keys_for("toggle_mute") == "m")
        await pilot.press("escape")
        await poll(lambda: not isinstance(app.screen, KeysScreen))
        app.hits.clear()
        await pilot.press("z"); await pilot.press("l"); await pilot.press("m"); await pilot.pause()
        check("the running app uses the edited keys", app.hits == ["lyrics", "mute"], str(app.hits))


def main():
    test_table(); test_overrides(); test_file(); test_help_text()
    asyncio.run(test_app())
    passed = sum(1 for _, ok, _ in RESULTS if ok)
    print(f"\n{passed}/{len(RESULTS)} checks passed")
    sys.exit(0 if passed == len(RESULTS) else 1)

if __name__ == "__main__":
    main()
