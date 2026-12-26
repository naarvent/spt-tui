"""Colours generated from the wallpaper by Matugen (§4.11, paso 4, 2026-11-26).

Settings > Appearance > Colour source "Matugen" makes the theme follow a file
Matugen (or a script around it) writes. Only READ here, never written. The file
is looked for in ``matugen_path`` (spt_config.json) or, when empty, in the
usual places (``CANDIDATES``). Formats understood (first that fits):

1. ``matugen image … --json hex`` output: ``{"colors": {"dark": {"primary": "#…"}}}``
   (older), ``{"colors": {"primary": {"dark": "#…"}}}`` (newer) or
   ``{"colors": {"primary": {"dark": {"color": "#…"}}}}`` (matugen 4.x);
2. a flat map ``{"primary": "#…", "secondary": …}`` (or under ``"colors"``), e.g. a
   Matugen template that writes JSON;
3. a palette-replacement state file (set its path in ``matugen_path``):
   ``{"palette": {catppuccin hex: new hex}}``; mauve = primary, lavender =
   secondary, pink = tertiary, red = error (same map as its script);
4. pywal's ``colors.json`` (Matugen's pywal template writes it):
   color4 = primary, color5 = secondary, color6 = tertiary, color1 = error.

The app re-reads it when its modification time changes (a ``stat`` every few
seconds, only while the source is Matugen).
"""

from __future__ import annotations

import json
import os
from typing import Dict, List, Optional

from ..config import logger
from .theming import normalize_color

NAMES = ("primary", "secondary", "tertiary", "error", "surface", "on_surface")

CANDIDATES = (
    "~/.cache/matugen/colors.json",
    "~/.config/matugen/colors.json",
    "~/.cache/wal/colors.json",
)

_CATPPUCCIN = {"cba6f7": "primary", "b4befe": "secondary", "f5c2e7": "tertiary", "f38ba8": "error",
               "1e1e2e": "surface", "cdd6f4": "on_surface"}
_PYWAL = {"color4": "primary", "color5": "secondary", "color6": "tertiary", "color1": "error"}


def candidate_paths(configured: str = "") -> List[str]:
    if configured and configured.strip():
        return [os.path.expanduser(configured.strip())]
    return [os.path.expanduser(p) for p in CANDIDATES]


def find(configured: str = "") -> Optional[str]:
    for p in candidate_paths(configured):
        if os.path.isfile(p):
            return p
    return None


def mtime(path: Optional[str]) -> Optional[float]:
    try:
        return os.stat(path).st_mtime if path else None
    except OSError:
        return None


def _pick(d: dict) -> Dict[str, str]:
    out = {}
    for n in NAMES:
        v = d.get(n)
        if isinstance(v, dict):
            v = v.get("dark") or v.get("default") or v.get("color")
        if isinstance(v, dict):
            # B15 (2026-11-27): matugen 4.x: {"dark": {"color": "#…"}, …}.
            v = v.get("color")
        c = normalize_color(v) if isinstance(v, str) else None
        if c:
            out[n] = c
    return out


def parse(raw) -> Dict[str, str]:
    """``{primary, secondary, tertiary, error, …: '#rrggbb'}`` from any of the
    formats above; {} when none fits."""
    if not isinstance(raw, dict):
        return {}
    colors = raw.get("colors")
    if isinstance(colors, dict):
        dark = colors.get("dark")
        if isinstance(dark, dict):
            got = _pick(dark)
            if got.get("primary"):
                return got
        got = _pick(colors)
        if got.get("primary"):
            return got
        pw = {_PYWAL[k]: normalize_color(v) for k, v in colors.items()
              if k in _PYWAL and isinstance(v, str) and normalize_color(v)}
        if pw.get("primary"):
            return {k: v for k, v in pw.items() if v}
    pal = raw.get("palette")
    if isinstance(pal, dict):
        out = {}
        for k, v in pal.items():
            name = _CATPPUCCIN.get(str(k).lstrip("#").lower())
            c = normalize_color(v) if isinstance(v, str) else None
            if name and c:
                out[name] = c
        if out.get("primary"):
            return out
    got = _pick(raw)
    return got if got.get("primary") else {}


def read(path: Optional[str]) -> Dict[str, str]:
    """The colours in ``path`` ({} when missing, unreadable or not understood)."""
    if not path:
        return {}
    try:
        with open(path, "r", encoding="utf-8") as f:
            raw = json.load(f)
    except Exception:
        logger.info("matugen: %s could not be read", path)
        return {}
    got = parse(raw)
    if not got:
        logger.info("matugen: %s has no colours this app understands", path)
    return got
