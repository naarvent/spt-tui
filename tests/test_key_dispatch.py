"""The global key router (app/key_dispatch.py): what each context does with a key, and WHICH
handler wins when two of them could take it. A fake host records the calls, so the order of the
handlers is pinned without depending on the layout of the real screen."""
import _isolate  # noqa: F401  (first: isolates the config and data folders)
import asyncio
import sys
import time

from textual.app import App
from textual.widgets import Button, DataTable, Input, ListView

from spt_tui.app.key_dispatch import KeyDispatchMixin

results = []


def check(name, cond, detail=""):
    results.append((name, bool(cond)))
    print(("PASS" if cond else "FAIL") + " - " + name + ("" if cond else f"   :: {detail}"))


class Node:
    """A focusable thing with an id and a parent; focusing it moves host.focused."""

    def __init__(self, host, ident="", parent=None, children=()):
        self.host, self.id, self.parent = host, ident, parent
        self.children = list(children)

    def focus(self):
        self.host.log.append(f"focus:{self.id}")
        self.host.focused = self


class Ev:
    def __init__(self, key, log):
        self.key, self.log, self.stopped = key, log, False

    def stop(self):
        self.stopped = True

    def prevent_default(self):
        self.log.append("prevent")


class Host(KeyDispatchMixin):
    LVL_SECTIONS, LVL_SECTION_CONTENT, LVL_VIEW = 0, 1, 2

    def __init__(self):
        self.log = []
        self.screen_stack = [1]
        self.level = self.LVL_SECTIONS
        self.section_order, self.section_idx = ["search", "library", "playlists"], 1
        self.focused = None
        self._right_view = None
        self._help_focused = False
        self.in_right, self.form_fields, self.form_inputs = set(), [], set()
        self.right_view_takes_focus = False
        self.view_arrow_takes = None
        self.left_col = Node(self, "left_col")
        self.right = Node(self, "right")
        self.right_panel = Node(self, "right_panel", self.right)
        self.search_input = Input()
        self.search_input.focus = lambda: self._focus_search()
        self.settings_nav = Node(self, "settings_nav")

    def _focus_search(self):
        self.log.append("focus:search")
        self.focused = self.search_input

    def query_one(self, selector):
        if selector == "#left_col":
            return self.left_col
        return self.lists[selector[1:]]

    def _view_arrow(self, focused, key):
        if self.view_arrow_takes is None:
            return KeyDispatchMixin._view_arrow(self, focused, key)
        self.log.append(f"view_arrow:{key}")
        return self.view_arrow_takes

    def _in_right_panel(self, widget):
        return widget in self.in_right

    def _right_form_fields(self):
        return self.form_fields

    def _is_form_input(self, widget):
        return widget in self.form_inputs

    def _focus_adjacent_form_field(self, widget, step):
        self.log.append(f"adjacent:{step}")
        return widget in self.form_fields

    def _cycle_tab(self, step):
        self.log.append(f"cycle:{step}")

    def _focus_right_view(self):
        self.log.append("focus_right_view")
        return self.right_view_takes_focus

    def _focus_help_box(self):
        self.log.append("help_box")

    def _focus_section_by_idx(self, idx):
        self.log.append(f"section:{idx}")

    def _update_section_highlight(self, which):
        self.log.append("highlight")

    def action_open(self):
        self.log.append("open")


def press(host, key):
    host.log.clear()
    ev = Ev(key, host.log)
    host.on_key(ev)
    return host.log, ev.stopped


def field(host, cls=Input, right=True):
    w = cls()
    w.focus = lambda: (host.log.append(f"focus:{w.name}"), setattr(host, "focused", w))
    if right:
        host.in_right.add(w)
    return w


def form(host, *names, cls=Input):
    out = []
    for n in names:
        w = field(host, cls)
        w._name = n
        out.append(w)
    host.form_fields = out
    return out


def typed(host):
    return host.search_input.value


def test_modal_and_search_capture():
    h = Host(); h.screen_stack = [1, 2]; h._search_capture_next = True
    log, stopped = press(h, "enter")
    check("a modal screen wins over everything", log == [] and not stopped and h._search_capture_next, log)

    h = Host(); h._search_capture_next, h._search_capture_at = True, time.monotonic()
    log, stopped = press(h, "j")
    check("the key after / goes to Search, not to j/k navigation",
          typed(h) == "j" and stopped and log == ["focus:search"], (typed(h), log))
    check("...and the capture is over", h._search_capture_next is False)

    h = Host(); h._search_capture_next, h._search_capture_at = True, time.monotonic()
    log, _ = press(h, "tab")
    check("a named key after / focuses Search and is still handled (Tab cycles)",
          log == ["focus:search", "prevent", "cycle:1"], log)

    h = Host(); h._search_capture_next, h._search_capture_at = True, time.monotonic()
    log, stopped = press(h, "enter")
    check("...Enter then stays with the Search input: nothing is opened", log == ["focus:search"] and not stopped, log)

    h = Host(); h._search_capture_next, h._search_capture_at = True, time.monotonic() - 5
    log, stopped = press(h, "j")
    check("a stale capture is dropped and the key works as usual", typed(h) == "" and stopped and log == [], log)


def test_tab():
    h = Host(); a, b = form(h, "a", "b"); h.focused = a
    log, stopped = press(h, "tab")
    check("Tab in a form: next field, not the next stop", log == ["prevent", "focus:b"] and stopped, log)
    log, _ = press(h, "tab")
    check("Tab on the last field leaves the form", log == ["prevent", "cycle:1"], log)
    h.focused = a
    log, _ = press(h, "shift+tab")
    check("Shift+Tab on the first field goes back", log == ["prevent", "cycle:-1"], log)
    h = Host(); t = field(h, DataTable); h.form_fields = [t, field(h)]; h.focused = t
    log, _ = press(h, "tab")
    check("Tab on a table of the right panel cycles the stops", log == ["prevent", "cycle:1"], log)
    h = Host(); h.focused = field(h, Input, right=False)
    log, stopped = press(h, "tab")
    check("Tab in an Input outside the panel is left to the Input", log == [] and not stopped, log)


def test_arrows_in_views():
    h = Host(); a, b = form(h, "a", "b", cls=Button); h.focused = a
    log, stopped = press(h, "down")
    check("Down on a form button walks the form (beats the sidebar)", log == ["adjacent:1", "prevent"] and stopped, log)
    h = Host(); h.focused = field(h, Button)          # not a field of the form
    log, stopped = press(h, "down")
    check("...with nowhere to go it falls to the sections rule", log == ["adjacent:1"] and stopped, log)

    for key in ("left", "right"):
        h = Host(); h.view_arrow_takes = True; h._help_focused = True; h.level = h.LVL_VIEW
        log, stopped = press(h, key)
        check(f"the open view takes {key} before Help and the sidebar",
              log == [f"view_arrow:{key}", "prevent"] and stopped, log)

    h = Host(); h._stats_focused = lambda w: True; h._stats_step_period = lambda s: h.log.append(f"period:{s}")
    h._settings_open = lambda: h.log.append("settings?") or True
    h.focused = Node(h, "x")
    log, _ = press(h, "left")
    check("_view_arrow: Listening Stats before Settings", log == ["period:-1", "prevent"], log)

    h = Host(); h._stats_focused = lambda w: False; h._settings_open = lambda: True
    h._settings_back_to_nav = lambda: h.log.append("to_nav") or True
    pages = Node(h, "pages"); h.settings_nav.parent = pages
    h.focused = Node(h, "f", pages)
    log, _ = press(h, "left")
    check("_view_arrow: Left on a Settings field goes to the category list", log == ["to_nav", "prevent"], log)


def test_right_and_help():
    h = Host(); h.level = h.LVL_VIEW; inp = field(h); h.focused = inp; h.form_inputs.add(inp)
    log, stopped = press(h, "right")
    check("Right inside the open view never steals the focus", log == [] and stopped, log)
    h = Host(); h.level = h.LVL_VIEW; h.focused = Node(h, "pl_list")
    log, stopped = press(h, "right")
    check("...but brings it back when it was clicked away", log == ["focus_right_view"] and stopped, log)

    h = Host(); h.section_idx = 0; h.right_view_takes_focus = True
    log, stopped = press(h, "right")
    check("Right on the Search section goes to Help, not to the open view", log == ["help_box"] and stopped, log)

    h = Host(); h.right_view_takes_focus = True
    log, stopped = press(h, "right")
    check("Right on Library jumps into the open view", log == ["focus_right_view"] and stopped, log)

    h = Host(); h._help_focused = True; h._right_view = ("settings",); h.right_view_takes_focus = True
    log, stopped = press(h, "right")
    check("Right on Help with a view open goes back into it",
          log == ["focus_right_view", "highlight"] and stopped and not h._help_focused, log)

    h = Host(); h._help_focused = True; h.focused = Node(h, "x", h.right)
    log, stopped = press(h, "left")
    check("Left on Help goes to Search, before the generic Left", log == ["section:0"] and stopped, log)


def test_form_inputs():
    h = Host(); a, b = form(h, "a", "b"); h.focused = b; h.form_inputs.add(b); h._right_view = ("settings",)
    log, stopped = press(h, "up")
    check("Up in a form input: the generic field walk wins over the Settings walk",
          log == ["adjacent:-1"] and stopped, log)

    h = Host(); a, b = form(h, "a", "b"); h.focused = a; h._right_view = ("settings",)
    log, stopped = press(h, "down")
    check("Down in a Settings input goes to the next one", log == ["focus:b"] and stopped, log)
    h.focused = b
    log, stopped = press(h, "down")
    check("...and stops at the last one", log == [] and stopped, log)
    h.focused = a
    log, stopped = press(h, "up")
    check("...and at the first one", log == [] and stopped, log)
    h.focused = field(h)
    log, stopped = press(h, "up")
    check("a Settings input outside the form swallows Up", log == [] and stopped, log)
    for key in ("enter", "left", "right"):
        h = Host(); a, = form(h, "a"); h.focused = a; h._right_view = ("settings",)
        h.level = h.LVL_SECTION_CONTENT
        h.right_panel.children = [Node(h, "first")]      # the panel rule must not get there
        log, stopped = press(h, key)
        expect = ["focus_right_view"] if key == "right" else []
        check(f"{key} in a Settings input goes no further", log == expect and not stopped, (log, stopped))


def test_between_panels():
    h = Host(); h.focused = Node(h, "cell", h.right); h.level = h.LVL_VIEW
    log, stopped = press(h, "left")
    check("Left from the right panel goes to the left column",
          log == ["focus:left_col"] and stopped and h.level == h.LVL_SECTIONS, log)
    check("...remembering where it was", h._last_right_focus[0] == "widget")

    h = Host(); lv = Node(h, "lib_list", h.left_col); h.focused = lv; lv.index = 3
    press(h, "left")
    check("Left on a list remembers the list and row", h._last_right_focus == ("listview", "lib_list", 3))

    h = Host(); h.level = h.LVL_VIEW + 1          # no level rule applies: the panel rules do
    target = Node(h, "table"); h._last_right_focus = ("widget", target)
    h.focused = Node(h, "x", h.left_col)
    log, stopped = press(h, "right")
    check("Right from the left column restores the remembered widget", log == ["focus:table"] and stopped, log)

    h = Host(); h.level = 3; h._right_view = ("settings",); first = Node(h, "first")
    h.right_panel.children = [first]; h._last_right_focus = ("widget", Node(h, "table"))
    h.focused = Node(h, "x", h.left_col)
    log, _ = press(h, "right")
    check("...but with Settings open its first field wins", log == ["focus:first"], log)

    h = Host(); h.level = 3; lv = Node(h, "rows"); h.lists = {"rows": lv}
    h._last_right_focus = ("listview", "rows", 2); h.focused = Node(h, "x", h.left_col)
    log, _ = press(h, "right")
    check("Right restores a remembered list row", log == ["focus:rows"] and lv.index == 2, log)

    h = Host(); h.level = 3; h.focused = Node(h, "cell", h.right)
    log, stopped = press(h, "right")
    check("Right from inside the panel goes to the left column", log == ["focus:left_col"] and stopped, log)

    h = Host(); lst = ListView(); lst._id = "pl_list"; h.level = 3; h.focused = lst
    log, _ = press(h, "right")
    check("Right on a sidebar list: the panel rule wins over opening the row", log == ["focus:left_col"], log)

    h = Host(); h.level = 3; h.right_panel.children = [Node(h, "first")]; h.focused = Node(h, "elsewhere")
    log, _ = press(h, "right")
    check("Right from anywhere else focuses the panel", log == ["focus:first"], log)


def test_overlaps():
    """Contexts where two handlers would both take the key: the earlier one wins."""
    h = Host(); h.view_arrow_takes = True; h.level = h.LVL_VIEW; h._right_view = ("stats",)
    log, _ = press(h, "right")
    check("the open view takes Right before the view-level rule", log == ["view_arrow:right", "prevent"], log)

    h = Host(); h.view_arrow_takes = True; h._help_focused = True; h._right_view = ("stats",)
    h.right_view_takes_focus = True
    log, _ = press(h, "right")
    check("...and before the way back from Help", log == ["view_arrow:right", "prevent"], log)

    h = Host(); h._help_focused = True; h._right_view = ("stats",); h.right_view_takes_focus = True
    h.level = 3; h.focused = Node(h, "x", h.left_col); h.right_panel.children = [Node(h, "first")]
    log, _ = press(h, "right")
    check("Right from Help wins over the panel rule", log == ["focus_right_view", "highlight"], log)

    h = Host(); a, = form(h, "a"); h.focused = a; h._right_view = ("settings",)
    log, _ = press(h, "tab")
    check("Tab wins over the Settings input rule", log == ["prevent", "cycle:1"], log)

    h = Host(); h.focused = field(h, Input)
    h.focused._id = "right"; h.level = h.LVL_VIEW
    log, stopped = press(h, "left")
    check("Left in a panel Input (not Settings) leaves before the Input guard",
          log == ["focus:left_col"] and stopped, log)


def test_enter_escape_sections():
    h = Host(); h.focused = Node(h, "x")
    log, stopped = press(h, "enter")
    check("Enter opens", log == ["open"] and stopped and h._enter_key_at > 0, log)
    h = Host(); h.focused = field(h, Input, right=False)
    log, stopped = press(h, "enter")
    check("Enter in an Input is the Input's", log == [] and not stopped, log)
    h = Host()
    log, stopped = press(h, "escape")
    check("Escape is left to the app binding", log == [] and not stopped, log)
    for key in ("up", "down", "j", "k"):
        h = Host()
        check(f"{key} is swallowed at the sections level", press(h, key) == ([], True))
        h.level = h.LVL_VIEW
        check(f"...and not inside a view ({key})", press(h, key) == ([], False))


async def main():
    async with App().run_test():                   # widgets need an app to exist
        for t in (test_modal_and_search_capture, test_tab, test_arrows_in_views, test_right_and_help,
                  test_form_inputs, test_between_panels, test_overlaps, test_enter_escape_sections):
            t()


asyncio.run(main())
print(f"{sum(ok for _, ok in results)}/{len(results)} checks passed")
sys.exit(0 if all(ok for _, ok in results) else 1)
