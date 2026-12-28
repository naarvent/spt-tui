"""One look for every centred card (2026-11-25 redesign).

Used by the Spotify sign-in screen (``setup_screen``), the new-version card
(``update_screen``) and the playlist cards (``playlist_dialogs``: create,
rename, delete, discard). Same frame, width, spacing, fields and buttons, in
the language of the Settings pages:

* a round ``$primary`` frame with the title on it, ``padding: 1 2``, 78 columns
  wide (never wider than the terminal);
* a step line in ``$secondary`` over a thin rule (like a Settings section);
* one-line fields with a fill (light fill + dark text with the focus), the
  label in a fixed 18-column column;
* one-line buttons (no tall frame): a soft fill at rest, the accent fill with
  the focus. Each row of buttons is **centred and every button of the row has
  the same width** (the widest label); when they do not fit side by side they
  are stacked, full width (``-stacked``);
* the keys line at the bottom, muted, centred, under a thin rule.

``card_css(selector)`` gives the DEFAULT_CSS of a screen (standard theme
variables only, so a bare test App can mount it); ``CARD_APP_CSS`` goes into
the app's CSS after the transparent rules and uses the app's theme variables
(``$spt-sel`` and friends) so the fields and buttons match Settings in every
theme, opaque or see-through.
"""
from __future__ import annotations

from rich.cells import cell_len

CARD_CLASS = "spt-card"
CARD_WIDTH = 78
LABEL_WIDTH = 18
BUTTON_PAD = 2          # 1 column each side of the label
BUTTON_GAP = 2          # columns between two buttons (margin 0 1 each)


def card_css(s: str) -> str:
    """DEFAULT_CSS for a card screen whose type selector is ``s``."""
    return f"""
    {s} {{ align: center middle; background: $background 60%; }}
    {s} .card {{ width: {CARD_WIDTH}; max-width: 100%; height: auto; max-height: 100%;
        border: round $primary; border-title-color: $primary; border-title-style: bold;
        border-subtitle-color: $text-muted; background: $surface; padding: 1 2; }}
    {s} .card-body {{ height: auto; max-height: 100%; scrollbar-size-vertical: 1; }}
    {s} .card-step {{ width: 1fr; color: $secondary; text-style: bold;
        border-bottom: solid $primary 30%; margin-bottom: 0; }}
    {s} .card-text {{ width: 1fr; color: $foreground; margin-bottom: 1; }}
    {s} .card-warn {{ width: 1fr; color: $warning; text-style: bold; margin-bottom: 1; }}
    {s} .card-muted {{ width: 1fr; color: $text-muted; }}
    {s} .card-code {{ width: 1fr; color: $accent; background: $boost; padding: 0 1; margin-bottom: 1; }}
    {s} .card-row {{ height: 1; width: 1fr; margin-bottom: 1; }}
    {s} .card-label {{ width: {LABEL_WIDTH}; padding: 0 1 0 0; text-style: bold; color: $foreground; }}
    {s} .card-row > Input {{ width: 1fr; }}
    {s} .card-row > Button {{ margin: 0 2 0 0; }}
    {s} .card-error {{ width: 1fr; color: $warning; height: auto; margin: 0 0 1 0; }}
    {s} .card-status {{ width: 1fr; color: $success; height: auto; margin: 0 0 1 0; }}
    {s} .card-buttons {{ width: 1fr; height: auto; margin-top: 1; align-horizontal: center; }}
    {s} .card-buttons > Button {{ margin: 0 1; }}
    {s} .card-buttons.-stacked {{ layout: vertical; }}
    {s} .card-buttons.-stacked > Button {{ width: 1fr; margin: 0 0 1 0; }}
    {s} .card-keys {{ width: 1fr; margin-top: 1; padding: 0 1; color: $text-muted; text-align: center;
        border-top: solid $primary 30%; }}
    {s} .card Button {{ height: 1; min-width: 8; border: none; padding: 0; line-pad: 1;
        background: $boost; color: $foreground; text-style: bold; }}
    {s} .card Button.-primary {{ color: $primary; background: $boost; }}
    {s} .card Button.-error {{ color: $error; background: $boost; }}
    {s} .card Button:hover {{ background: $primary 25%; }}
    {s} .card Button.-primary:hover, {s} .card Button.-error:hover {{ background: $primary 25%; }}
    {s} .card Button:focus, {s} .card Button.-primary:focus {{ background: $secondary; color: auto; text-style: bold; }}
    {s} .card Button.-error:focus {{ background: $error; color: auto; text-style: bold; }}
    {s} .card Input {{ height: 1; border: none; padding: 0 1; background: $boost; }}
    {s} .card Input:focus {{ background: $primary 25%; border: none; }}
    """


# App-level (after TRANSPARENT_CSS: same specificity, later wins). The fields
# and buttons of Settings: dark tint at rest, light fill + black text focused.
_C = "." + CARD_CLASS + " .card "
CARD_APP_CSS = (
    _C + "Input { background: $spt-sel; color: $spt-text-hi; }\n"
    + _C + "Input:focus { background: $secondary; color: #000000; background-tint: transparent; }\n"
    + _C + "Input > .input--placeholder { color: $spt-muted; text-style: italic; }\n"
    + _C + "Input:focus > .input--placeholder { color: #1e1e1e; text-style: italic; }\n"
    + _C + "Input:focus > .input--cursor { background: #000000; color: $secondary; }\n"
    + _C + "Input:focus > .input--selection { background: #000000; color: #ffffff; }\n"
    + _C + "Button { background: $spt-sel; color: $spt-text-hi; }\n"
    + _C + "Button.-primary { color: $primary; }\n"
    + _C + "Button.-error { color: $error; }\n"
    + _C + "Button:hover { background: $spt-sel2; }\n"
    + _C + "Button.-primary:hover, " + _C + "Button.-error:hover { background: $spt-sel2; }\n"
    + _C + "Button:focus, " + _C + "Button.-primary:focus { background: $secondary; color: #000000; text-style: bold; }\n"
    + _C + "Button.-error:focus { background: $error; color: #000000; }\n"
    + _C + ".card-step { border-bottom: solid $spt-dim; }\n"
    + _C + ".card-keys { border-top: solid $spt-dim; background: transparent; }\n"
    + _C + ".card-code { background: $spt-sel; }\n"
    + ".-transparent ." + CARD_CLASS + " .card-buttons, .-transparent ." + CARD_CLASS
    + " .card-row { background: ansi_default; }\n"
)


def _label_width(button) -> int:
    try:
        return cell_len(str(button.label.plain if hasattr(button.label, "plain") else button.label))
    except Exception:
        return 12


def fit_button_rows(screen) -> None:
    """Every ``.card-buttons`` row of ``screen``: all its buttons as wide as the
    widest label; stacked (full width, one per line) when they do not fit side
    by side in the row's width. Call after mount and on resize."""
    from textual.widgets import Button
    for row in screen.query(".card-buttons"):
        buttons = [b for b in row.query(Button) if b.display]
        if not buttons:
            continue
        each = max(_label_width(b) for b in buttons) + BUTTON_PAD
        need = len(buttons) * (each + BUTTON_GAP)
        avail = int(getattr(row.content_size, "width", 0) or 0) or int(getattr(row.size, "width", 0) or 0)
        stacked = bool(avail) and need > avail and len(buttons) > 1
        row.set_class(stacked, "-stacked")
        # ``-fields``: the row fills the column of the fields above (padded past the
        # labels), edges aligned with them, instead of being centred on the card.
        fill = row.has_class("-fields") and not stacked and bool(avail)
        if fill:
            each, spare = divmod(avail - BUTTON_GAP * (len(buttons) - 1), len(buttons))
        for i, b in enumerate(buttons):
            if stacked:
                b.styles.width = None
            elif fill:
                last = i == len(buttons) - 1
                b.styles.width = each + (spare if last else 0)
                b.styles.margin = (0, 0 if last else BUTTON_GAP, 0, 0)
            else:
                b.styles.width = each
    # Choice rows (label + Private / Public…): the same width too, room kept
    # for the "● " of the chosen one so choosing does not move anything.
    for row in screen.query(".card-row"):
        buttons = [b for b in row.query(Button) if b.display]
        if len(buttons) < 2:
            continue
        each = max(_label_width(b) - (2 if str(b.label).startswith("● ") else 0) for b in buttons) + 2 + BUTTON_PAD
        for b in buttons:
            b.styles.min_width = each     # a short row («No / Sí») must not be padded wider: its ● would shift
            b.styles.width = each


def hide_empty_lines(screen, selector: str = ".card-error, .card-status") -> None:
    """The error / status lines take no row while they say nothing (no hole
    above the buttons); setting a text shows them again (``set_line``)."""
    for w in screen.query(selector):
        try:
            w.display = bool(str(w.render()).strip())
        except Exception:
            pass


def set_line(widget, text: str) -> None:
    """Update an error / status line and show it only when it has text."""
    widget.update(text)
    widget.display = bool((text or "").strip())


class FitButtons:
    """Mixin for a card Screen: keeps ``fit_button_rows`` up to date."""

    def _fit_buttons_soon(self) -> None:
        try:
            self.call_after_refresh(fit_button_rows, self)
        except Exception:
            pass

    def on_resize(self, event) -> None:
        self._fit_buttons_soon()
