"""Cover art of the playing track, drawn in the terminal with half blocks.

Each character cell shows two vertically stacked pixels (``▀``: foreground =
upper pixel, background = lower one), so it works in any truecolor terminal
without sixel / kitty graphics. Needs Pillow; without it :func:`render`
raises ``CoverUnavailable`` and the view says so.
"""
from __future__ import annotations

import hashlib
import os
import time
from typing import Optional

from rich.text import Text

from .. import config
from ..i18n import t as _t

# textual-image asks the terminal what it can draw (kitty graphics / sixel) when it is IMPORTED, so
# this module must be imported before the app starts (app/__init__.py does). Without a graphics
# terminal (or without the package) the half-block drawing below is used.
# Images forced off (SPT_IMAGES=0, Settings > Images: never) or a text-only TERM: no query is sent at all
# (terminal_caps decides whether the image views open; see there).
_ti_r = _ti_w = None
try:
    from ..system import terminal_caps as _caps
    _skip = _caps.skip_probe(os.environ, config.LOCAL_CFG if isinstance(config.LOCAL_CFG, dict) else {})
except Exception:                                    # pragma: no cover - never block the import
    _skip = False
if not _skip:
    try:
        import textual_image.renderable as _ti_r
        import textual_image.widget as _ti_w
    except Exception:                                # pragma: no cover - optional
        _ti_r = _ti_w = None

MAX_BYTES = 8 * 1024 * 1024      # a cover bigger than this is not a cover


class CoverUnavailable(RuntimeError):
    """No image for this track, or it cannot be drawn."""


def cover_url(track: Optional[dict]) -> str:
    """Largest image URL of a track dict (album images, or the track's own)."""
    if not isinstance(track, dict):
        return ""
    alb = track.get("album") if isinstance(track.get("album"), dict) else {}
    imgs = [i for i in (alb.get("images") or track.get("images") or [])
            if isinstance(i, dict) and i.get("url")]
    if not imgs:
        return ""
    return max(imgs, key=lambda i: int(i.get("width") or 0))["url"]


def _cache_path(key: str) -> str:
    d = os.path.join(getattr(config, "CACHE_DIR", None) or os.path.expanduser("~/.cache/spt_tui"), "covers")
    os.makedirs(d, exist_ok=True)
    return os.path.join(d, hashlib.sha1(key.encode("utf-8")).hexdigest() + ".img")


def fetch_limited(url: str, limit: int = MAX_BYTES, timeout: float = 15.0) -> bytes:
    """Download an image, giving up as soon as it is bigger than ``limit`` (never the whole thing first)."""
    import requests
    with requests.get(url, timeout=timeout, stream=True) as r:
        r.raise_for_status()
        buf = bytearray()
        for chunk in r.iter_content(65536):
            buf += chunk
            if len(buf) > limit:
                raise CoverUnavailable(_t("the cover is too big"))
        return bytes(buf)


MAX_AGE_DAYS = 30       # Spotify's terms only allow a temporary cache


def prune_cache(max_files: int = 300) -> None:
    """Keep the disk cache of covers bounded and temporary: drop the oldest files beyond ``max_files``
    and the ones older than ``MAX_AGE_DAYS``."""
    try:
        d = os.path.dirname(_cache_path("x"))
        files = sorted((os.path.join(d, f) for f in os.listdir(d)), key=os.path.getmtime)
        limit = time.time() - MAX_AGE_DAYS * 86400
        for i, f in enumerate(files):
            if i < len(files) - max_files or os.path.getmtime(f) < limit:
                os.remove(f)
    except OSError:
        pass


def _cache_key(provider, track: dict) -> str:
    """What a cover is stored under.

    The image URL when the cover comes from one: every song of an album shares its cover, so a whole
    album is ONE download (and one file), not one per song. A provider hook (Subsonic: the URL carries
    a fresh salt every time) keeps the per-track key."""
    fetches = callable(getattr(provider, "cover_art", None)) and not getattr(provider, "cover_art_is_fallback", False)
    url_key = "" if fetches else cover_url(track)      # a fallback hook leaves tracks with an image alone
    return url_key or str(track.get("uri") or track.get("id") or "")


def load_file(provider, track: dict) -> str:
    """Path of the cover on disk, downloaded if it was not there ("" when it could not be kept)."""
    load(provider, track)
    path = _cache_path(_cache_key(provider, track))
    return path if os.path.isfile(path) else ""


def load(provider, track: dict) -> bytes:
    """Cover bytes: provider hook first (Subsonic needs auth), else the URL. Cached on disk."""
    hook = getattr(provider, "cover_art", None)
    key = _cache_key(provider, track)
    if not key:
        raise CoverUnavailable(_t("no track"))
    path = _cache_path(key)
    try:
        with open(path, "rb") as fh:
            data = fh.read()
        if data:
            return data
    except OSError:
        pass
    data = None
    if callable(hook):
        data = hook(track)
    if not data:
        url = cover_url(track)
        if not url:
            raise CoverUnavailable(_t("this track has no cover"))
        data = fetch_limited(url)
    if not data or len(data) > MAX_BYTES:
        raise CoverUnavailable(_t("no usable cover"))
    tmp = None
    try:
        # A unique temp name: two loads of the same cover (prefetch + view) wrote
        # one fixed ".tmp" and a reader could get half an image (F3B-20).
        import tempfile
        fd, tmp = tempfile.mkstemp(prefix=os.path.basename(path) + ".", suffix=".tmp",
                                   dir=os.path.dirname(path) or ".")
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
        os.replace(tmp, path)
        tmp = None
        prune_cache()
    except OSError:
        pass
    finally:
        if tmp:
            try:
                os.unlink(tmp)
            except OSError:
                pass
    return data


def render(data: bytes, cols: int, rows: int) -> Text:
    """Draw the image to fit ``cols`` x ``rows`` cells (square pixels: a cell is 1 x 2 pixels)."""
    try:
        from PIL import Image
    except Exception as exc:
        raise CoverUnavailable(_t("Pillow is not installed (pip install Pillow)")) from exc
    import io
    try:
        img = Image.open(io.BytesIO(data)).convert("RGB")
    except Exception as exc:
        raise CoverUnavailable(_t("the cover is not a readable image")) from exc
    cols, rows = max(4, int(cols)), max(2, int(rows))
    size = min(cols, rows * 2)                   # the cover is square: side in pixels
    w, h = img.size
    side = min(w, h)
    img = img.crop(((w - side) // 2, (h - side) // 2, (w + side) // 2, (h + side) // 2))
    img = img.resize((size, size - size % 2), Image.LANCZOS)
    px = img.load()
    out = Text(no_wrap=True, overflow="crop")
    # ASCII mode (SPT_TUI_ASCII, the default on Windows consoles that draw "▀" badly): one
    # colour per cell as a plain space on that background, no glyph at all. Half the
    # vertical resolution, but never a box of "?" / tofu.
    from ..constants import USE_ASCII
    for y in range(0, img.size[1], 2):
        for x in range(img.size[0]):
            top, bot = px[x, y], px[x, y + 1]
            if USE_ASCII:
                avg = tuple((a + b) // 2 for a, b in zip(top[:3], bot[:3]))
                out.append(" ", style=f"on rgb({avg[0]},{avg[1]},{avg[2]})")
            else:
                out.append("▀", style=f"rgb({top[0]},{top[1]},{top[2]}) on rgb({bot[0]},{bot[1]},{bot[2]})")
        if y + 2 < img.size[1]:
            out.append("\n")
    return out


def graphics() -> bool:
    """True when the terminal can show real images (kitty graphics protocol or sixel)."""
    return _protocol() != ""


def _protocol() -> str:
    """"kitty" / "sixel" / "" for the image protocol used to draw covers.

    textual-image picks its class ONCE, when imported, from a 2 s query to the terminal. When that
    query gets no answer (slow start, busy terminal, tmux) it silently falls back to block characters
    (the pixelated cover) even in kitty. So the protocol the terminal_caps module settled on (probe, or
    the terminal's name, or Settings > Images: Always) wins over textual-image's own pick."""
    if _ti_r is None:
        return ""
    try:
        if issubclass(_ti_r.Image, _ti_r.TGPImage):
            return "kitty"
        if issubclass(_ti_r.Image, _ti_r.SixelImage):
            return "sixel"
    except Exception:
        pass
    try:
        from ..system import terminal_caps as caps
        c = caps.caps()
        if c.supported and c.protocol in ("kitty", "sixel"):
            return c.protocol
    except Exception:
        pass
    return ""


def square_rounded(img, radius_frac: float = 0.09):
    """Centre-crop to a square and round the corners (transparent), so the cover is never stretched."""
    from PIL import Image, ImageDraw
    img = img.convert("RGB")
    w, h = img.size
    side = min(w, h)
    img = img.crop(((w - side) // 2, (h - side) // 2, (w + side) // 2, (h + side) // 2))
    if side > 512:
        img = img.resize((512, 512), Image.LANCZOS)
        side = 512
    scale = 4                                                     # supersample the mask: smooth edge
    mask = Image.new("L", (side * scale, side * scale), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, side * scale - 1, side * scale - 1),
                                           radius=int(side * scale * radius_frac), fill=255)
    out = img.convert("RGBA")
    out.putalpha(mask.resize((side, side), Image.LANCZOS))
    return out


def make_widget(data: bytes, **kw):
    """A textual-image widget for the cover (sharp, square, rounded). Only when :func:`graphics` is true."""
    from PIL import Image
    import io
    try:
        img = square_rounded(Image.open(io.BytesIO(data)))
    except Exception as exc:
        raise CoverUnavailable(_t("the cover is not a readable image")) from exc
    cls = {"kitty": getattr(_ti_w, "TGPImage", None), "sixel": getattr(_ti_w, "SixelImage", None)}.get(_protocol())
    return (cls or _ti_w.Image)(img, **kw)


def release_images(*roots) -> int:
    """Free the textual-image widgets under ``roots`` (and the roots themselves)
    before they are removed. textual-image only deletes an image from the
    terminal when the widget gets a new image, never on unmount: every cover
    shown stayed in the terminal's memory (kitty: up to its quota, GPU side)
    and its pixels in ours (~1.3 MB per cover change, measured). Returns how
    many were released. Never raises."""
    n = 0
    for root in roots:
        if root is None:
            continue
        try:
            widgets = [root] + list(root.walk_children())
        except Exception:
            widgets = [root]
        for w in widgets:
            if not hasattr(w, "_renderable") or not isinstance(getattr(type(w), "image", None), property):
                continue
            try:
                if w.image is not None:
                    w.image = None          # the setter runs the renderable's cleanup (TGP: delete)
                    n += 1
            except Exception:
                pass
    return n


def cell_aspect() -> float:
    """Height / width of a terminal cell in pixels (about 2). Used to draw a square cover."""
    try:
        from textual_image._terminal import get_cell_size
        cs = get_cell_size()
        if cs.width and cs.height:
            return max(1.2, min(3.0, cs.height / cs.width))
    except Exception:
        pass
    return 2.0


def _figlet(text: str, width: int, fonts, max_lines: int) -> str:
    """The text in the first FIGlet font that fits ``width`` and ``max_lines``; '' when none does."""
    try:
        import pyfiglet
    except Exception:
        return ""
    for font in fonts:
        try:
            out = pyfiglet.figlet_format(text, font=font, width=max(20, width)).rstrip("\n")
        except Exception:
            continue
        lines = [l.rstrip() for l in out.split("\n")]
        while lines and not lines[-1].strip():
            lines.pop()
        while lines and not lines[0].strip():
            lines.pop(0)
        if lines and len(lines) <= max_lines and max(len(l) for l in lines) <= width:
            return "\n".join(lines)
    return ""


def title_art(track: dict, width: int) -> Text:
    """Title and artist of a track as ASCII art (FIGlet), falling back to plain bold text when the
    name is too long for the width or has characters FIGlet cannot draw."""
    name = str(track.get("name") or "").strip()
    arts = track.get("artists") or []
    names = [str((a.get("name") if isinstance(a, dict) else a) or "").strip() for a in arts[:2] if a]
    artist = ", ".join(n for n in names if n)        # never "None" (F3B-7)
    out = Text(no_wrap=True, overflow="crop")      # never wrap: a wrapped ASCII art is unreadable
    for i, (txt, fonts, lines, style) in enumerate((
            (name, ("standard", "small", "mini"), 9, "bold"),
            (artist, ("small", "mini"), 6, ""))):
        if not txt:
            continue
        if i:
            out.append("\n\n")
        art = _figlet(txt, width, fonts, lines)
        if art:
            out.append(art, style=style or None)
        else:
            out.append(txt if len(txt) <= width else txt[: max(1, width - 1)] + "…", style=style or None)
    return out
