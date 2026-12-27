"""Accent colour of the UI: one colour from the user, the rest of the palette derived from it.

The default (``None``) is the hand-picked teal the app always had. Any other colour gives a theme with
the same structure (frames, titles, selection tints, text) in that hue. Pure functions, no Textual
app needed: ``build_theme`` returns a ``textual.theme.Theme``."""
from __future__ import annotations

import os

import json

import colorsys
import re
from typing import Optional

from textual.theme import Theme

from .. import config

DEFAULT_ACCENT = "#27e1c1"

# name -> hex, shown in Settings > Appearance. "teal" is the original look.
PRESETS = {
    "teal": DEFAULT_ACCENT,
    "blue": "#4da3ff",
    "purple": "#b388ff",
    "pink": "#ff7eb6",
    "red": "#ff6b6b",
    "orange": "#ffa94d",
    "yellow": "#f2d95c",
    "green": "#5fd068",
    "white": "#e6e6e6",
}

_HEX = re.compile(r"^#?([0-9a-fA-F]{6})$")
_SHORT = re.compile(r"^#?([0-9a-fA-F]{3})$")


def normalize_color(text: str) -> Optional[str]:
    """'#27E1C1', '27e1c1', '#2ec' or a preset name -> '#rrggbb' lowercase; None when invalid."""
    if not isinstance(text, str):
        return None                       # a number / list from a hand-edited JSON (L4-14)
    t = text.strip()
    if t.lower() in PRESETS:
        return PRESETS[t.lower()]
    m = _HEX.match(t)
    if m:
        return "#" + m.group(1).lower()
    m = _SHORT.match(t)
    if m:
        return "#" + "".join(c * 2 for c in m.group(1).lower())
    return None


def _hls(h: float, l: float, s: float) -> str:
    r, g, b = colorsys.hls_to_rgb(h % 1.0, max(0.0, min(1.0, l)), max(0.0, min(1.0, s)))
    return "#%02x%02x%02x" % (round(r * 255), round(g * 255), round(b * 255))


MIN_PRIMARY_L = 0.45                     # lightness floor of the primary colour


def _derive(accent: str) -> dict:
    """Palette for ``accent``. For the default teal the exact original colours are used."""
    if accent == DEFAULT_ACCENT:
        return {"primary": "#27e1c1", "secondary": "#93e1e1", "accent": "#6ef7d6", "foreground": "#a9d5d9",
                    "background": "#0b1e24", "surface": "#0d252c", "panel": "#123a40", "dim": "#1a3a40",
                    "sel": "#0e2d34", "sel2": "#12474f", "sel3": "#17606a", "text_hi": "#d7f7ef", "muted": "#5f8a8f"}
    r, g, b = (int(accent[i:i + 2], 16) / 255 for i in (1, 3, 5))
    h, l, s = colorsys.rgb_to_hls(r, g, b)
    grey = s < 0.15                      # white / grey accent: keep the tints neutral
    # The primary is text and frames on a background of lightness 0.09: a very
    # dark accent ("#000000", "#202040") was unreadable. Lift it to MIN_PRIMARY_L,
    # same hue and saturation (L4-14).
    primary = accent if l >= MIN_PRIMARY_L else _hls(h, MIN_PRIMARY_L, s)
    s = max(s, 0.05)
    ts = 0.0 if grey else min(s, 0.55)   # saturation of the dark tints
    return {
        "primary": primary,
        "secondary": _hls(h, 0.74, 0.0 if grey else 0.55),
        "accent": _hls(h, 0.72, 0.0 if grey else min(1.0, s + 0.1)),
        "foreground": _hls(h, 0.78, 0.0 if grey else 0.30),
        "background": _hls(h, 0.09, ts), "surface": _hls(h, 0.11, ts), "panel": _hls(h, 0.17, ts),
        "dim": _hls(h, 0.19, ts * 0.8), "sel": _hls(h, 0.15, ts), "sel2": _hls(h, 0.21, ts), "sel3": _hls(h, 0.28, ts),
        "text_hi": _hls(h, 0.92, 0.0 if grey else 0.5), "muted": _hls(h, 0.50, 0.0 if grey else 0.2),
    }


CUSTOM_FILE = "theme.json"      # colours that replace the ones derived from the accent (spt theme import)


def _custom_path() -> str:
    return os.path.join(config.CACHE_DIR, CUSTOM_FILE)


def _valid(data) -> dict:
    keys = set(_derive(DEFAULT_ACCENT))
    if not isinstance(data, dict):
        return {}
    return {k: v for k, v in data.items() if k in keys and isinstance(v, str)
            and re.fullmatch(r"#[0-9a-fA-F]{6}", v)}


def custom_colours() -> dict:
    try:
        with open(_custom_path(), encoding="utf-8") as fh:
            return _valid(json.load(fh))
    except (OSError, ValueError):
        return {}


def import_custom(path: str) -> int:
    """Keep the valid colours of a theme file; ValueError if it has none."""
    with open(path, encoding="utf-8") as fh:
        colours = _valid(json.load(fh))
    if not colours:
        raise ValueError("no colours in that file")
    os.makedirs(config.CACHE_DIR, exist_ok=True)
    with open(_custom_path(), "w", encoding="utf-8") as fh:
        json.dump(colours, fh, indent=2)
    return len(colours)


def clear_custom() -> None:
    try:
        os.remove(_custom_path())
    except FileNotFoundError:
        pass


def build_theme(name: str, accent: Optional[str] = None) -> Theme:
    """The app's Textual theme for ``accent`` (None = the original teal). The extra values are
    exposed to the CSS as $spt-dim, $spt-sel, $spt-sel2, $spt-sel3, $spt-text-hi and $spt-muted."""
    a = normalize_color(accent or "") or DEFAULT_ACCENT
    p = {**_derive(a), **custom_colours()}
    return Theme(
        name=name, primary=p["primary"], secondary=p["secondary"], accent=p["accent"],
        foreground=p["foreground"], background=p["background"], surface=p["surface"], panel=p["panel"],
        success="#5fd068", warning="#ffb454", error="#ff6b6b", dark=True,
        variables={"spt-dim": p["dim"], "spt-sel": p["sel"], "spt-sel2": p["sel2"], "spt-sel3": p["sel3"],
                   "spt-text-hi": p["text_hi"], "spt-muted": p["muted"],
                   # The key-hints bar: keys in the accent colour, descriptions quiet, no blocks.
                   "footer-foreground": p["foreground"], "footer-background": p["surface"],
                   "footer-key-foreground": p["primary"], "footer-key-background": "transparent",
                   "footer-description-foreground": p["foreground"],
                   "footer-description-background": "transparent", "footer-item-background": "transparent"},
    )


# --------------------------------------------------------------------------- #
# Colour roles (§4.11, paso 4, 2026-11-26)
# --------------------------------------------------------------------------- #
# Each role takes a palette name, a hex colour or "auto". "auto" = derived from the
# accent (primary / secondary / highlight) or the app's own colour (the rest); with
# the colour source "matugen", "auto" roles take the wallpaper's colours instead.
ROLES = ("primary", "secondary", "highlight", "lyrics", "playing", "heart")
ROLE_LABELS = {
    "primary": "Primary (frames, titles, keys)",
    "secondary": "Secondary (focused fields, second titles)",
    "highlight": "Highlight (search frame, status line, codes)",
    "lyrics": "Lyrics current line and Now Playing big title",
    "playing": "Song playing (its row in the lists)",
    "heart": "Heart of liked songs",
}
ROLE_DEFAULTS = {"lyrics": "#e6ff71", "playing": "#b388ff", "heart": "#ff5f5f"}
# Matugen colour feeding each "auto" role when the source is "matugen".
MATUGEN_ROLE = {"primary": "primary", "secondary": "secondary", "highlight": "tertiary",
                "lyrics": "tertiary", "playing": "secondary", "heart": "error"}
ROLES_KEY = "color_roles"            # spt_config.json: {role: "name" | "#hex" | "auto"}
SOURCE_KEY = "color_source"          # "manual" (default) | "matugen"
MATUGEN_PATH_KEY = "matugen_path"    # "" = look in the usual places (spt_tui/ui/matugen.py)
DARK_BG = "#0b1e24"                  # what the text sits on (opaque theme; transparent: a dark terminal)
MIN_CONTRAST = 4.5                   # WCAG AA for normal text

_ACTIVE: dict = {}                   # role -> hex in use now (set by the app; read by the tables)


def _lum(hexv: str) -> float:
    def ch(v):
        v = v / 255
        return v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4
    r, g, b = (int(hexv[i:i + 2], 16) for i in (1, 3, 5))
    return 0.2126 * ch(r) + 0.7152 * ch(g) + 0.0722 * ch(b)


def contrast_ratio(a: str, b: str) -> float:
    la, lb = _lum(a), _lum(b)
    hi, lo = max(la, lb), min(la, lb)
    return (hi + 0.05) / (lo + 0.05)


def ensure_contrast(hexv: str, bg: str = DARK_BG, min_ratio: float = MIN_CONTRAST) -> str:
    """``hexv`` lightened (same hue and saturation) until it reads on ``bg``: any
    hex the user types (or Matugen gives, "#000000" included) stays legible."""
    c = normalize_color(hexv) or DEFAULT_ACCENT
    if contrast_ratio(c, bg) >= min_ratio:
        return c
    r, g, b = (int(c[i:i + 2], 16) / 255 for i in (1, 3, 5))
    h, lt, s = colorsys.rgb_to_hls(r, g, b)
    while lt < 1.0:
        lt = min(1.0, lt + 0.02)
        out = _hls(h, lt, s)
        if contrast_ratio(out, bg) >= min_ratio:
            return out
    return "#ffffff"


def parse_role_value(text) -> Optional[str]:
    """'auto' / '' -> 'auto'; a palette name or hex -> '#rrggbb'; anything else -> None (invalid)."""
    if text is None:
        return "auto"
    if not isinstance(text, str):
        return None
    t = text.strip().lower()
    if t in ("", "auto", "default"):
        return "auto"
    return normalize_color(t)


def resolve_roles(accent: Optional[str], roles: Optional[dict] = None,
                  matugen: Optional[dict] = None) -> dict:
    """role -> '#rrggbb' actually used (legible on the dark background).

    Priority for each role: an explicit value in ``roles`` > Matugen (when given)
    > the accent's derived palette / the app's default."""
    roles = roles if isinstance(roles, dict) else {}
    a = normalize_color(accent or "") or DEFAULT_ACCENT
    if matugen and not normalize_color(str(roles.get("primary") or "")) and matugen.get("primary"):
        a = normalize_color(matugen["primary"]) or a      # the tints follow the wallpaper too
    derived = {**_derive(a), **custom_colours()}     # an imported theme is the new "auto"
    base = {"primary": derived["primary"], "secondary": derived["secondary"], "highlight": derived["accent"],
            **ROLE_DEFAULTS}
    out = {}
    for role in ROLES:
        v = parse_role_value(roles.get(role))
        if v and v != "auto":
            out[role] = v
        elif matugen and normalize_color(str(matugen.get(MATUGEN_ROLE[role]) or "")):
            out[role] = normalize_color(str(matugen[MATUGEN_ROLE[role]])) or base[role]
        else:
            out[role] = base[role]
        out[role] = ensure_contrast(out[role])
    return out


def set_active_roles(roles: dict) -> None:
    _ACTIVE.clear()
    _ACTIVE.update(roles or {})


def role(name: str) -> str:
    """The colour of ``name`` in use now (defaults before the app applied any)."""
    v = _ACTIVE.get(name)
    if v:
        return v
    if name in ROLE_DEFAULTS:
        return ROLE_DEFAULTS[name]
    return {"primary": "#27e1c1", "secondary": "#93e1e1", "highlight": "#6ef7d6"}.get(name, DEFAULT_ACCENT)


def heart_style() -> str:
    return "bold " + role("heart")


def playing_style() -> str:
    return "bold " + role("playing")


def build_theme_roles(name: str, accent: Optional[str], roles: dict) -> Theme:
    """``build_theme`` with the primary / secondary / highlight of ``roles``
    (from ``resolve_roles``). The dark tints keep following the primary's hue."""
    base = build_theme(name, roles.get("primary") or accent)
    variables = dict(base.variables)
    variables["footer-key-foreground"] = roles.get("primary") or base.primary
    return Theme(
        name=name, primary=roles.get("primary") or base.primary,
        secondary=roles.get("secondary") or base.secondary,
        accent=roles.get("highlight") or base.accent,
        foreground=base.foreground, background=base.background, surface=base.surface, panel=base.panel,
        success=base.success, warning=base.warning, error=base.error, dark=True, variables=variables,
    )
