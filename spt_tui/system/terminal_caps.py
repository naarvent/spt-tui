"""Can this terminal show images? One answer for the whole app.

The views that only make sense with pictures (the cover view ``i`` and the small
cover left of Now Playing) ask :func:`images_ok`; when
it is False they are not opened, their keys leave the bottom bar and Help, and
the key says why instead.

"Supports images" means a real terminal image protocol: the kitty graphics
protocol, Sixel or iTerm2's inline images. The half-block drawing
(``cover_art.render``) works in more terminals, but it is a fallback: in auto
mode a terminal without a protocol counts as "no images"; "Always" (Settings >
Appearance > Images, or ``SPT_IMAGES=1``) brings the half blocks back.

Order of the decision (first that answers wins):

1. ``SPT_IMAGES`` = ``1/on/yes/true`` or ``0/off/no/false`` (``auto`` / empty: no say).
2. ``"images"`` in spt_config.json: ``"on"`` / ``"off"`` (``"auto"`` / missing: no say).
3. A text-only terminal by name: ``TERM`` = dumb / linux / vt100… → no.
4. The terminal's own answer. ``textual_image`` (imported by ``cover_art`` before
   the app starts, when it still owns stdin) sends the kitty query
   ``ESC _Gi=…,s=1,v=1,a=q,t=d,f=24;AAAA ESC \\`` and a primary DA (``ESC [c``)
   in one batch, with a 2 s timeout; ``OK`` to the first = kitty protocol,
   attribute ``4`` in the DA reply = Sixel. It also wraps the queries for tmux.
   Only its cached result is read here: a new probe once Textual reads stdin
   would lose the reply (and could hang), so this module never probes itself.
5. The terminal by name (environment): kitty, ghostty, WezTerm, iTerm2, Konsole,
   foot, mlterm, contour, Rio, Warp. Used when the probe said nothing (timeout over a
   slow SSH, textual_image missing) or cannot know (iTerm2's own protocol is
   not part of the query). Not trusted inside tmux / screen / zellij (the
   variables there belong to whatever terminal started the server) and not
   over SSH (except ``LC_TERMINAL``, which iTerm2 forwards on purpose).
6. Nothing → no images.

Pure functions over an ``environ`` dict, a config dict and a probe tuple, so the
tests can simulate any terminal; :func:`caps` caches the real answer.
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Mapping, Optional, Tuple

MODES = ("auto", "on", "off")
CFG_KEY = "images"
ENV_KEY = "SPT_IMAGES"

# Actions that need images: hidden from the bottom bar and Help, refused with a notice.
# The visualizer (`v`) is text only (cava bars + a FIGlet title): never gated.
GATED_ACTIONS = ("toggle_cover",)

_TRUE = {"1", "on", "yes", "true", "force", "always"}
_FALSE = {"0", "off", "no", "false", "never", "none"}

# TERM values of terminals that can draw nothing but text (and few colours).
TEXT_ONLY_TERMS = ("dumb", "linux", "vt52", "vt100", "vt102", "vt220", "ansi", "cons25", "sun", "unknown")

# Multiplexers: the variables inside them describe the terminal that started the server.
_MUX_VARS = ("TMUX", "STY", "ZELLIJ")


@dataclass(frozen=True)
class ImageCaps:
    supported: bool
    protocol: str = ""        # "kitty" | "sixel" | "iterm2" | "" (none / unknown)
    terminal: str = ""        # name guessed from the environment ("" when unknown)
    source: str = "none"      # env | config | term | probe | name | none
    reason: str = ""          # one short English line (translated where shown)


def parse_flag(value) -> Optional[bool]:
    """``"1"`` → True, ``"0"`` → False, ``"auto"`` / empty / junk → None."""
    v = str(value if value is not None else "").strip().lower()
    if v in _TRUE:
        return True
    if v in _FALSE:
        return False
    return None


def config_mode(cfg) -> str:
    """The Settings choice: ``auto`` (default), ``on`` or ``off``. A bool is accepted too."""
    raw = cfg.get(CFG_KEY) if isinstance(cfg, dict) else None
    if raw is True:
        return "on"
    if raw is False:
        return "off"
    flag = parse_flag(raw)
    return "auto" if flag is None else ("on" if flag else "off")


def _in_mux(env: Mapping[str, str]) -> bool:
    return any(env.get(k) for k in _MUX_VARS) or (env.get("TERM_PROGRAM") or "").lower() == "tmux" \
        or (env.get("TERM") or "").startswith(("screen", "tmux"))


def terminal_name(env: Mapping[str, str]) -> Tuple[str, str]:
    """``(name, protocol)`` of a terminal known to draw images, from its variables; ``("", "")``
    when the environment does not say (or cannot be trusted: multiplexer, SSH)."""
    term = (env.get("TERM") or "").lower()
    prog = (env.get("TERM_PROGRAM") or "").lower()
    # iTerm2 forwards LC_TERMINAL over SSH on purpose: the one hint that survives it and tmux.
    if (env.get("LC_TERMINAL") or "").lower() == "iterm2" and not prog.startswith("apple"):
        return "iTerm2", "iterm2"
    if _in_mux(env) or env.get("SSH_CONNECTION") or env.get("SSH_TTY"):
        return "", ""
    if env.get("KITTY_WINDOW_ID") or env.get("KITTY_PID") or term == "xterm-kitty":
        return "kitty", "kitty"
    if prog == "ghostty" or env.get("GHOSTTY_RESOURCES_DIR") or term == "xterm-ghostty":
        return "ghostty", "kitty"
    if prog == "wezterm" or env.get("WEZTERM_PANE") or env.get("WEZTERM_EXECUTABLE"):
        return "WezTerm", "kitty"
    if prog == "iterm.app" or env.get("ITERM_SESSION_ID"):
        return "iTerm2", "iterm2"
    if env.get("KONSOLE_VERSION"):
        return "Konsole", "kitty"
    if term.startswith("foot"):
        return "foot", "sixel"
    if env.get("MLTERM") or term.startswith("mlterm"):
        return "mlterm", "sixel"
    if term == "contour" or env.get("TERMINAL_NAME", "").lower() == "contour":
        return "contour", "sixel"
    if prog == "rio" or term == "rio":
        return "Rio", "sixel"
    if prog == "warpterminal":
        return "Warp", "kitty"
    return "", ""


def read_probe() -> Optional[Tuple[bool, bool]]:
    """``(kitty, sixel)`` from textual_image's cached probe; None when it did not run.

    Never starts a probe: after Textual starts, its input thread would eat the reply."""
    try:
        from textual_image._terminal import probe_terminal
    except Exception:
        return None
    res = getattr(probe_terminal, "_result", None)
    if res is None:
        return None
    try:
        return bool(res.tgp), bool(res.sixel)
    except Exception:
        return None


def detect(env: Optional[Mapping[str, str]] = None, cfg=None,
           probe: Optional[Tuple[bool, bool]] = None) -> ImageCaps:
    """Decide (see the module doc). ``probe`` = ``(kitty, sixel)`` or None when unknown."""
    env = os.environ if env is None else env
    forced = parse_flag(env.get(ENV_KEY))
    name, proto = terminal_name(env)
    kitty, sixel = probe if probe else (False, False)
    detected = "kitty" if kitty else ("sixel" if sixel else "")
    if forced is not None:
        return ImageCaps(forced, detected or (proto if forced else ""), name, "env",
                         f"{ENV_KEY}={env.get(ENV_KEY)}")
    mode = config_mode(cfg)
    if mode != "auto":
        return ImageCaps(mode == "on", detected or (proto if mode == "on" else ""), name, "config",
                         "Settings: always" if mode == "on" else "Settings: never")
    term = (env.get("TERM") or "").lower()
    if not term and os.name != "nt" and probe is None and not name:
        return ImageCaps(False, "", "", "term", "TERM is not set")
    if term in TEXT_ONLY_TERMS:
        return ImageCaps(False, "", "", "term", f"text-only terminal (TERM={term})")
    if detected:
        return ImageCaps(True, detected, name, "probe",
                         "the terminal answered: kitty graphics" if kitty else "the terminal answered: Sixel")
    if name:
        why = "known terminal" if probe is None else "known terminal (no answer to the query)"
        return ImageCaps(True, proto, name, "name", f"{why}: {name}")
    if probe is None:
        return ImageCaps(False, "", "", "none", "could not ask the terminal")
    return ImageCaps(False, "", "", "probe", "the terminal has no kitty graphics, Sixel or iTerm2 images")


_CACHE: Optional[ImageCaps] = None


def caps(refresh: bool = False) -> ImageCaps:
    """The real answer for this run (cached; ``refresh`` after Settings changes the mode)."""
    global _CACHE
    if _CACHE is None or refresh:
        try:
            from .. import config
            cfg = config.LOCAL_CFG if isinstance(config.LOCAL_CFG, dict) else {}
        except Exception:
            cfg = {}
        try:
            _CACHE = detect(os.environ, cfg, read_probe())
        except Exception:                                   # never break the app over this
            _CACHE = ImageCaps(False, "", "", "none", "detection failed")
        try:
            from ..config import logger
            logger.info("terminal images: %s (%s, protocol=%s, terminal=%s)", _CACHE.supported,
                        _CACHE.reason, _CACHE.protocol or "-", _CACHE.terminal or "-")
        except Exception:
            pass
    return _CACHE


def images_ok() -> bool:
    return caps().supported


def skip_probe(env: Optional[Mapping[str, str]] = None, cfg=None) -> bool:
    """True when images are off for sure before asking the terminal (forced off, text-only TERM):
    ``cover_art`` then does not import textual_image, so no query is sent at start-up."""
    env = os.environ if env is None else env
    forced = parse_flag(env.get(ENV_KEY))
    if forced is not None:
        return not forced
    mode = config_mode(cfg)
    if mode != "auto":
        return mode == "off"
    return (env.get("TERM") or "").lower() in TEXT_ONLY_TERMS


def blocked_notice() -> str:
    """The notice for a key that needs images (already translated)."""
    from ..i18n import t
    return t("[b]This terminal cannot show images[/b] ({}), so the cover is off. "
             "Use kitty, ghostty, WezTerm, Konsole, foot or iTerm2, or turn it on anyway in "
             "Settings > Appearance > Images (blocky covers).", t(caps().reason))
