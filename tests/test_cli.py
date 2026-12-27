"""spt now / theme: no app, no sign-in."""
import _isolate  # noqa: F401  (private data dir; before any spt_tui import)
import contextlib, io, json, os, sys, tempfile, types

from spt_tui import cli
from spt_tui.ui import theming

results = []


def check(name, ok):
    results.append(bool(ok))
    print(("ok   " if ok else "FAIL ") + name)


def run_with(out, code=0):
    return lambda *a, **k: types.SimpleNamespace(stdout=out, returncode=code)


def capture(*a, **k):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = cli.now(*a, **k)
    return rc, buf.getvalue().strip()


rc, out = capture(True, run=run_with("Playing\tA & B\t<Song>\n"))
check("waybar: JSON with escaped markup", json.loads(out) == {"text": "A &amp; B - &lt;Song&gt;",
                                                             "tooltip": "A &amp; B - &lt;Song&gt;", "class": "playing"})
rc, out = capture(True, run=run_with("", 1))
check("waybar: nothing playing hides the module", rc == 0 and json.loads(out)["text"] == "")
rc, out = capture(False, run=run_with("Paused\tA\tS\n"))
check("now: paused song", out == "⏸ A - S")

with tempfile.TemporaryDirectory() as d:
    path = os.path.join(d, "t.json")
    json.dump({"primary": "#112233", "nope": "#000000", "accent": "red"}, open(path, "w"))
    check("only known keys with #rrggbb are kept", theming.import_custom(path) == 1)
    check("the theme uses them", theming.build_theme("x").primary == "#112233")
    theming.clear_custom()
    check("reset goes back", theming.build_theme("x").primary != "#112233")
here = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "themes")
check("the shipped themes are complete", all(len(theming._valid(json.load(open(os.path.join(here, f))))) == 13
                                             for f in os.listdir(here)))

print(f"{sum(results)}/{len(results)} checks passed")
sys.exit(0 if all(results) else 1)
