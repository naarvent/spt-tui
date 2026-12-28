"""A long value in a text field scrolls; no scrollbar is painted over it."""
import asyncio
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _isolate  # noqa: F401,E402

from textual.app import App  # noqa: E402
from textual.widgets import Input  # noqa: E402

from spt_tui.app import SCROLLBAR_CSS, SPT_THEME  # noqa: E402


class Field(App):
    CSS = SCROLLBAR_CSS + "Input { width: 20; height: 1; border: none; padding: 0 1; }"

    def __init__(self):
        super().__init__()
        self.register_theme(SPT_THEME)
        self.theme = SPT_THEME.name

    def get_css_variables(self):
        return {"spt-sel": "#333333", "spt-muted": "#888888", **super().get_css_variables()}

    def compose(self):
        yield Input()


async def main():
    app = Field()
    async with app.run_test() as pilot:
        field = app.query_one(Input)
        field.focus()
        url = "http://nas.example:5000/DATOS/DESCARGAS/MUSICA"
        await pilot.press(*[{":": "colon", "/": "slash", ".": "full_stop"}.get(c, c) for c in url])
        await pilot.pause()
        assert field.scrollbar_size_horizontal == 0, "scrollbar over the text"
        shown = field.render_line(0).text
        assert "MUSICA" in shown and "http" not in shown, shown      # it moved with the cursor


asyncio.run(main())
print("1/1 checks passed")
