"""Interface language (English by default, Spanish optional).

The source strings stay in English in the code; ``t()`` looks them up in a
catalog when another language is active and returns them untouched otherwise.
A catalog key may carry ``{}`` placeholders: it then also matches the *already
formatted* text (``"Current: 5%"`` matches ``"Current: {}%"``), which is what
lets the views translate at a few choke points (Settings shell, status line,
Help) without touching every call site.

Everywhere else the text is translated where it is written, with the values
as arguments: ``_t("[b]Playlist deleted:[/b] {}", name)`` (not an f-string,
so the lookup is one dict access). A module-level constant is translated
where it is shown (``_t(SORT_LABELS[key])``), never where it is defined, so
changing the language needs no restart.

Language: ``SPT_LANG`` (env) > ``"language"`` in spt_config.json > ``en``.
Changed from Settings > Appearance > Language.

A string that is not in the catalog is shown in English: adding a translation
is adding a line to ``ES`` in ``i18n_es.py``.
"""

from __future__ import annotations

import os
import re
from typing import Dict, List, Optional, Tuple

from .i18n_es import ES

LANGUAGES = (("en", "English"), ("es", "Español"))
_CODES = tuple(code for code, _name in LANGUAGES)
_lang: Optional[str] = None


def _normalize(code) -> str:
    code = str(code or "").strip().lower()[:2]
    return code if code in _CODES else "en"


def language() -> str:
    """The active language code (``en`` / ``es``)."""
    global _lang
    if _lang is None:
        env = os.environ.get("SPT_LANG")
        if env:
            _lang = _normalize(env)
        else:
            try:
                from . import config
                cfg = config.LOCAL_CFG if isinstance(config.LOCAL_CFG, dict) else {}
                _lang = _normalize(cfg.get("language"))
            except Exception:
                _lang = "en"
    return _lang


def set_language(code) -> str:
    """Switch the language for this run (the caller persists it)."""
    global _lang
    _lang = _normalize(code)
    return _lang


CATALOGS: Dict[str, Dict[str, str]] = {"es": ES}

# Values worth translating when they are what fills a ``{}`` ("Background: opaque").
_VALUES = ("on", "off", "transparent", "opaque", "mirrored", "bars", "not set", "not found")

_patterns: Dict[str, List[Tuple["re.Pattern", str]]] = {}


def _compiled(lang: str) -> List[Tuple["re.Pattern", str]]:
    pats = _patterns.get(lang)
    if pats is None:
        pats = []
        for src, dst in CATALOGS.get(lang, {}).items():
            if "{}" not in src:
                continue
            # The key is a format template: "{{ }}" stands for a literal "{ }"
            # in the formatted text (B11: the lyrics-offset notice).
            rx = "(.*?)".join(re.escape(part.replace("{{", "{").replace("}}", "}"))
                              for part in src.split("{}"))
            pats.append((re.compile(rx, re.DOTALL), dst))
        # Longest first: "Current: {} ({})…" must win over "Current: {}".
        pats.sort(key=lambda p: -len(p[0].pattern))
        _patterns[lang] = pats
    return pats


def t(text, *args):
    """``text`` in the active language. With ``args`` the (translated)
    template is ``.format``-ed; without, an already formatted text is matched
    against the ``{}`` templates of the catalog. Unknown text comes back as is."""
    if not isinstance(text, str):
        return text
    lang = language()
    cat = CATALOGS.get(lang)
    if cat is None:
        return text.format(*args) if args else text
    if args:
        return cat.get(text, text).format(*[cat.get(a, a) if a in _VALUES else a for a in args])
    hit = cat.get(text)
    if hit is not None:
        return hit
    if not text or len(text) > 600:
        return text
    for rx, dst in _compiled(lang):
        m = rx.fullmatch(text)
        if m:
            try:
                return dst.format(*[cat.get(g, g) if g in _VALUES else g for g in m.groups()])
            except (IndexError, KeyError, ValueError):
                return text
    return text


def translate_widget(widget) -> None:
    """Translate what a not-yet-mounted form widget shows: a Static's text, an
    OptionList's rows, an Input's placeholder. No-op in English."""
    if language() == "en":
        return
    try:
        from textual.widgets import Input, OptionList, Static
    except Exception:
        return
    try:
        if isinstance(widget, Static):
            content = getattr(widget, "content", None)
            if isinstance(content, str):
                new = t(content)
                if new != content:
                    widget.content = new
            # Status lines are repainted later with update(): translate those too.
            if not getattr(widget, "_spt_i18n", False):
                plain_update = widget.update
                widget.update = lambda content="", **kw: plain_update(t(content), **kw)
                widget._spt_i18n = True
        elif isinstance(widget, OptionList):
            for i in range(widget.option_count):
                prompt = widget.get_option_at_index(i).prompt
                if isinstance(prompt, str):
                    new = t(prompt)
                    if new != prompt:
                        widget.replace_option_prompt_at_index(i, new)
        elif isinstance(widget, Input):
            if isinstance(widget.placeholder, str) and widget.placeholder:
                widget.placeholder = t(widget.placeholder)
    except Exception:
        from .config import logger
        logger.debug("i18n: could not translate %r", widget, exc_info=True)
