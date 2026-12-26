"""The Spanish catalog is complete and well formed: every text the code hands
to ``t()`` has a translation, placeholders and markup survive it, and the
interface really comes up in Spanish. Fake provider, no network.

Run standalone:  python tests/test_i18n_catalog.py
"""
import _isolate  # noqa: F401
import ast, os, re, sys, asyncio
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from spt_tui import config, i18n
from spt_tui.app import SptPy
from textual.widgets import Static

RESULTS = []
def check(name, cond, detail=""):
    RESULTS.append((name, bool(cond), detail))
    print(("PASS" if cond else "FAIL"), "-", name, (("  :: " + detail) if detail and not cond else ""))


def _template(node):
    """The catalog key of a string literal / f-string, as i18n documents it."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.JoinedStr):
        return "".join(v.value if isinstance(v, ast.Constant) else "{}" for v in node.values)
    return None


def translated_literals():
    """(file, line, key) for every literal first argument of t() / _t() in spt_tui."""
    out = []
    pkg = os.path.join(ROOT, "spt_tui")
    for folder, _dirs, files in os.walk(pkg):
        for name in files:
            if not name.endswith(".py") or name.startswith("i18n"):
                continue
            path = os.path.join(folder, name)
            with open(path, encoding="utf-8") as fh:
                tree = ast.parse(fh.read())
            for node in ast.walk(tree):
                if not (isinstance(node, ast.Call) and node.args):
                    continue
                fn = node.func
                if not (isinstance(fn, ast.Name) and fn.id in ("t", "_t")):
                    continue
                key = _template(node.args[0])
                if key is not None:
                    out.append((os.path.relpath(path, ROOT), node.lineno, key))
    return out


# Texts that read the same in Spanish (no catalog line needed).
SAME = {"", "Playlist", "Radio"}


def test_catalog():
    es = i18n.ES
    lits = translated_literals()
    check("the code hands literals to t() in many places", len(lits) > 600, str(len(lits)))
    missing = sorted({f"{f}:{ln} {k!r}" for f, ln, k in lits if k not in es and k not in SAME})
    check("every literal given to t() has a Spanish translation", not missing, "; ".join(missing[:5]))

    bad = []
    for k, v in es.items():
        n = k.count("{}")
        if n:
            try:
                v.format(*["x"] * n)
            except (IndexError, KeyError, ValueError):
                bad.append(k)
                continue
            if v.count("{}") + sum(v.count("{%d}" % i) for i in range(n)) != n:
                bad.append(k)
    check("translations keep their placeholders and can be formatted", not bad, repr(bad[:3]))

    tags = ("[b]", "[/b]", "[dim]", "[/dim]", "[i]", "[/i]", "[/]")
    bad = [k for k, v in es.items() if any(k.count(tag) != v.count(tag) for tag in tags)]
    check("translations keep the markup tags", not bad, repr(bad[:3]))

    bad = [k for k, v in es.items()
           if (k[:1].isspace(), k[-1:].isspace()) != (v[:1].isspace(), v[-1:].isspace())]
    check("leading / trailing spaces survive (texts are glued together)", not bad, repr(bad[:3]))

    check("no empty translation", all(v.strip() or not k.strip() for k, v in es.items()))


def test_runtime():
    check("English: t() returns the text untouched", i18n.language() == "en"
          and i18n.t("[b]Playlist deleted:[/b] {}", "X") == "[b]Playlist deleted:[/b] X")
    i18n.set_language("es")
    try:
        check("a notice with arguments", i18n.t("[b]Playlist deleted:[/b] {}", "X") == "[b]Playlist borrada:[/b] X")
        check("a text with literal braces is matched once formatted",
              i18n.t("[b]Lyrics offset:[/b] +0.25 s  [dim]([ ] ±0.25 s · { } ±1 s · L save)[/dim]")
              == "[b]Desfase de la letra:[/b] +0.25 s  [dim]([ ] ±0.25 s · { } ±1 s · L guardar)[/dim]")
        from spt_tui.library import playlist_sort
        check("sort label", playlist_sort.label("title", False) == "orden: Título ↑", str(playlist_sort.label("title", False)))
        from spt_tui.providers import base
        msg = base.Provider.unsupported_message(type("P", (), {"display_name": "X"})(), "can_seek")
        check("a provider message built from a module-level label", "no disponible con X" in msg and "Seeking" not in msg, msg)
        from spt_tui.spotify import spotify_import as si
        text, placeholder = si.import_playlists_text("local", False)
        check("Import Playlists help", text.startswith("[b]Importar una playlist[/b]") and "Pulsa Enter." in text
              and "archivo" in text and placeholder.startswith("Enlace"), text[:80])
    finally:
        i18n.set_language("en")


class Fake:
    name = "fake"
    def has_cached_token(self): return True
    def user_playlists(self, limit=50, offset=0): return {"items": [], "next": None, "total": 0}
    def get_playback(self): return {}
    def recently_played(self, limit=50): return {"items": []}
    def ensure(self): return self
    def fmt_duration(self, ms): return "0:00"


class TApp(SptPy):
    def __init__(self):
        super().__init__()
        self.spotify = Fake()


def _text(app, selector):
    return str(app.query_one(selector, Static).render())


async def body():
    config.LOCAL_CFG = {}
    i18n.set_language("en")
    app = TApp()
    async with app.run_test(size=(140, 40)) as pilot:
        await pilot.pause()
        try:
            check("English frame", _text(app, "#section_lib .title") == "Library" and _text(app, "#search_title") == "Search")
            app._set_language("es")
            await pilot.pause(); await pilot.pause()
            check("switching repaints the fixed frame texts",
                  _text(app, "#section_lib .title") == "Biblioteca" and _text(app, "#search_title") == "Buscar"
                  and "Ayuda" in _text(app, "#help_box") and app.search_input.placeholder.startswith("Escribe"),
                  _text(app, "#section_lib .title"))
            app._notify("[b]Filter cleared.[/b]")
            await pilot.pause()
            line = str(getattr(app, "_notify_text", "") or "")
            shown = line or " ".join(str(w.render()) for w in app.query(Static))
            check("a notice comes out in Spanish", "Filtro quitado." in shown, shown[-120:])
            table = app._create_table_with_full_width(["♥", "Title", "Artist", "Album", "Duration"],
                                                      ["saved", "title", "artist", "album", "dur"])
            labels = [str(c.label) for c in table.columns.values()]
            check("table headers are translated", "Título" in labels and "Artista" in labels and "Title" not in labels, repr(labels))
            app._set_language("en")
            await pilot.pause(); await pilot.pause()
            check("and back to English", _text(app, "#section_lib .title") == "Library")
        finally:
            i18n.set_language("en")


if __name__ == "__main__":
    test_catalog()
    test_runtime()
    asyncio.run(body())
    passed = sum(1 for _, ok, _ in RESULTS if ok)
    print(f"\n==== SUMMARY (Spanish catalog) ====\n{passed}/{len(RESULTS)} checks passed")
    sys.exit(0 if passed == len(RESULTS) else 1)
