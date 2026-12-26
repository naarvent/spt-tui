"""Static UI constants: welcome banner, glyphs and library menu items."""

from __future__ import annotations

import os
from .i18n import t as _t

# ASCII fallbacks are used on Windows terminals by default (many don't render
# the unicode glyphs correctly). Override with SPT_TUI_ASCII=0 / 1.
USE_ASCII = os.getenv("SPT_TUI_ASCII", "1" if os.name == "nt" else "0") == "1"

GLYPHS = {
    "heart": "*" if USE_ASCII else "❤",
    "dot_on": "[*]" if USE_ASCII else "◉",
    "dot_off": "[ ]" if USE_ASCII else "○",
    "play": ">" if USE_ASCII else "▶",
    "pause": "||" if USE_ASCII else "⏸",
    "sep": "-" if USE_ASCII else "—",
}

# The "saved" heart of the track tables. A hex colour, not ANSI "red": Textual's NO_COLOR
# filter (Monochrome) turns ANSI colours black, so the hearts vanished on a dark terminal.
HEART_STYLE = "bold #ff5f5f"

# The Library menu, in this order: first what you browse (your music), then
# the actions that add playlists (Create / Import ...). Entries that only some
# providers have (Server, Downloaded, Statistics, Import from Spotify) are
# slotted in by ``CoreMixin._visible_library_items``.
LIBRARY_ITEMS = [
    "Recently Played",
    "Liked Songs",
    "Saved Albums",
    "Saved Artists",
    "Saved Podcasts",
    "Saved Episodes",
    "Create Playlist",
    "Import Playlists",
]

# --- Welcome components (for the responsive _render_welcome levels) ---
WELCOME_AUTHOR = "by naarvent_ :)"

# "SPT" and "TUI" in the same block font (▒ shading). The name is spt-tui since 2026-12-02
# (Spotify's trademark is not ours): S and P come from the old SPOTIFY art, T from TUI.
WELCOME_SPT_ART = r"""  █████████  ███████████  ███████████
 ███▒▒▒▒▒███▒▒███▒▒▒▒▒███ ▒█▒▒▒███▒▒▒█
▒███    ▒▒▒  ▒███    ▒███ ▒   ▒███  ▒
▒▒█████████  ▒██████████      ▒███
 ▒▒▒▒▒▒▒▒███ ▒███▒▒▒▒▒▒       ▒███
 ███    ▒███ ▒███             ▒███
▒▒█████████  █████            █████
 ▒▒▒▒▒▒▒▒▒  ▒▒▒▒▒            ▒▒▒▒▒"""

WELCOME_TUI_ART = r"""███████████ █████  █████ █████
▒█▒▒▒███▒▒▒█▒▒███  ▒▒███ ▒▒███
▒   ▒███  ▒  ▒███   ▒███  ▒███
    ▒███     ▒███   ▒███  ▒███
    ▒███     ▒███   ▒███  ▒███
    ▒███     ▒███   ▒███  ▒███
    █████    ▒▒████████   █████
   ▒▒▒▒▒      ▒▒▒▒▒▒▒▒   ▒▒▒▒▒"""

# The headphones portrait (braille), 17 rows x 32 cells: as tall as the SPT + TUI title
# next to it and as wide as still fits the full welcome at 160 columns (title 81 + gap 3 + 32
# = 116, the panel's width there). Cleaned up (lone dots removed, one-dot holes filled).
# Blank cells are U+2800 (braille blank), not spaces, so rows keep their width in any font.
WELCOME_HEADPHONES = """⠀⠀⠀⠀⠀⠀⠀⠀⣀⣤⠖⠂⠉⠉⠉⠁⠐⠢⢤⣀⠀⠀⠀⠀⠀⠀⠀⠀⠀⠀⠀⠀
⠀⠀⠀⠀⠀⡀⢰⣾⡟⢀⣴⣶⣿⣿⣷⣶⣦⣀⡀⠉⠑⢤⡀⠀⠀⠀⠀⠀⠀⠀⠀⠀
⠀⠀⠀⣤⢞⣥⣿⣿⣶⡟⠛⠉⠉⠛⠛⠻⢿⣿⣿⣷⣦⡀⠙⢤⡀⠀⠀⠀⠀⠀⠀⠀
⠀⠀⣼⡏⣸⣿⢿⣾⠁⠀⠀⠀⠀⠀⠀⠀⠀⠈⠻⣿⣿⣷⣆⠈⠛⣄⠀⠀⠀⠀⠀⠀
⠀⢰⣿⡷⣿⣿⡿⠀⠀⠀⠀⠀⠀⠀⠀⠀⠀⠀⠀⠀⠹⣿⣿⣶⠀⠈⡆⠀⠀⠀⠀⠀
⠀⢸⣿⣶⣿⣀⡇⠀⠀⠀⠀⠀⠀⠀⠀⠀⠀⠀⠀⠀⠀⠘⣿⣿⡄⠀⠸⡄⠀⠀⠀⠀
⠀⠘⣷⣿⣿⣿⠁⠀⠀⠀⠀⠀⠀⠀⠀⠀⠀⠀⠀⠀⠀⠀⠹⣿⠟⠋⠉⢷⠀⠀⠀⠀
⢀⣼⣿⣿⡾⠋⠀⠀⣀⣀⡀⠀⠀⠀⠀⠀⠀⠀⠀⠀⠀⠀⠀⢿⣥⣶⣦⣾⠀⠀⠀⠀
⢸⣿⣿⣿⣟⣉⡁⠀⠀⠀⠈⠙⠦⣄⠀⠀⠀⠀⠀⠀⠀⠀⠀⠈⣿⣿⣿⣿⣆⡀⠀⠀
⢸⠁⠚⣿⡟⠛⡻⣿⣦⡀⠀⠀⠀⠈⠱⡀⠀⠀⠀⠀⢀⠔⣨⣶⣦⠓⠀⠩⢿⣧⡀⠀
⠸⣶⣾⣿⠥⠤⣀⠨⠿⢿⣦⡀⠀⠀⠀⢸⣦⠀⢀⡶⢁⣾⣿⣿⣿⡇⠀⠀⢸⣿⡻⡄
⠀⣿⣯⡶⠤⣀⠀⠙⠷⣬⣹⣿⣆⡀⠀⠈⡙⢧⣾⠇⣾⣿⡟⢻⡏⠀⠀⠀⢸⣿⠁⡇
⠀⣿⣿⣅⠀⠀⠑⢶⣦⣸⣿⣿⣿⣿⣄⡀⢡⢢⣿⣶⣿⡟⢀⣾⣁⠀⠀⠀⣾⡿⢠⣷
⠀⢸⣿⣧⣐⣂⢀⢸⣿⣿⡿⣿⣿⣿⣿⣆⢆⢿⣿⣿⣿⡷⢋⣼⣏⣐⠄⡼⠃⢠⣼⣿
⠀⠀⠻⣿⣆⣉⣰⣽⣿⣹⡇⢨⣿⣿⣿⣿⡶⣾⣿⣏⣩⣶⣿⣿⣿⣿⣿⣥⣤⣾⣿⠃
⠀⠀⠀⠀⠻⢿⣿⣿⣿⣿⣷⣿⣿⣿⣿⣿⣷⠞⢿⣿⣿⣿⣿⣿⣿⣿⣿⣿⡿⠟⠁⠀
⠀⠀⠀⠀⠀⠀⠈⠉⠛⠿⢿⣿⣿⣿⣿⡿⠋⠀⠀⠛⠿⣿⣿⣿⡿⠿⠋⠁⠀⠀⠀⠀"""


def _block(lines, width=None, align="left"):
    """Pad ``lines`` to one common width so a centred block keeps its shape (the panel centres every
    line on its own: lines of different lengths would shear the figlet art)."""
    lines = [l.rstrip() for l in lines]
    w = width if width is not None else max((len(l) for l in lines), default=0)
    out = []
    for l in lines:
        out.append(l.center(w) if align == "center" else l.ljust(w))
    return out


def _title_block():
    """SPT over TUI, both left-aligned in the same font, one blank row between them."""
    sp = [l.rstrip() for l in WELCOME_SPT_ART.split("\n")]
    tui = [l.rstrip() for l in WELCOME_TUI_ART.split("\n")]
    w = max(max(len(l) for l in sp), max(len(l) for l in tui))
    return _block(sp, w) + _block([""], w) + _block(tui, w)


def build_welcome(variant: str) -> str:
    """The welcome screen for a layout level. Every line has the same length (see ``_block``)."""
    if variant == "large":
        left = _title_block()
        hp = WELCOME_HEADPHONES.split("\n")
        lw, hw = max(len(l) for l in left), max(len(l) for l in hp)
        # Both blocks centred vertically on the taller one (the headphones sit to the right of the title).
        n = max(len(left), len(hp))
        lt, ht = (n - len(left)) // 2, (n - len(hp)) // 2
        left = [" " * lw] * lt + left + [" " * lw] * (n - len(left) - lt)
        hp = [""] * ht + hp + [""] * (n - len(hp) - ht)
        return "\n".join(a.ljust(lw) + "      " + b.ljust(hw) for a, b in zip(left, hp))
    if variant == "medium":
        return "\n".join(_title_block())
    if variant == "compact":
        sp = WELCOME_SPT_ART.split("\n")
        w = max(len(l) for l in sp)
        return "\n".join(_block(sp, w))
    if variant == "small":
        return "\n".join(_block(["SPT-TUI", _t("Your music in the terminal")], None, "center"))
    return "\n".join(_block(["SPT-TUI"], None, "center"))


def welcome_size(variant: str):
    """(width, height) of a variant's art: the panel must be at least this big to show it."""
    lines = build_welcome(variant).split("\n")
    return max(len(l) for l in lines), len(lines)


# What the app shows first / when the layout is unknown: the full welcome.
WELCOME = build_welcome("large")
