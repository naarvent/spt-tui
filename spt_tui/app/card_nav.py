"""Arrow-key navigation shared by the centred cards (Opus E, 2026-11-25).

Used by ``playlist_dialogs.CardScreen`` (create / rename / delete playlist)
and ``setup_screen.SpotifySetupScreen`` (sign-in), so every card moves the
same way:

* The focusable widgets (``Input``, ``Button``; hidden or disabled ones left
  out) are grouped in **rows**: the buttons that share a parent (the
  ``Horizontal`` of a labelled row or of the buttons line) are one row; an
  ``Input`` is always a row of its own.
* ↑ / ↓ go to the row above / below and keep the column (from "Public", the
  2nd button, ↓ goes to "Yes", the 2nd one; when the row has fewer columns,
  to its last widget).
* ← / → move inside a row of buttons. In an ``Input`` they keep moving the
  text cursor (the card never takes them from it).
* At the ends nothing wraps: ↑ on the first row and ↓ on the last stay put
  (``NAV_WRAP = True`` on a class makes them go round). Tab / Shift+Tab are
  Textual's focus chain, which does wrap.
* Space on a focused button presses it, like Enter (Textual's Button only
  binds Enter). Choices (Private / Public…) are buttons, so Enter or Space
  *chooses* without moving the focus; the arrows only move it.
* With nothing focused, or the focus on something that is not a field (the
  card's scroll body after a click on a gap), the first arrow focuses the
  first field.
"""
from __future__ import annotations

from typing import List

from textual.widgets import Button, Input

ARROWS = ("up", "down", "left", "right")


class CardNav:
    """Mixin for a Screen: rows / columns arrow navigation (see the module)."""

    # Change to True to make ↑↓ / ←→ go round at the ends.
    NAV_WRAP = False

    def _nav_focusables(self) -> List:
        me = self
        return [w for w in self.query("Input, Button")  # type: ignore[attr-defined]
                if w.display and not w.disabled and w.focusable
                and all(getattr(p, "display", True) for p in w.ancestors_with_self if p is not me)]

    def _nav_rows(self) -> List[List]:
        rows: List[List] = []
        last_parent = None
        for w in self._nav_focusables():
            # A row of buttons stacked for lack of width (card_style "-stacked")
            # is one button per line: one nav row each.
            stacked = getattr(w.parent, "has_class", lambda _c: False)("-stacked")
            if isinstance(w, Input) or last_parent is None or w.parent is not last_parent or stacked:
                rows.append([w])
            else:
                rows[-1].append(w)
            last_parent = None if isinstance(w, Input) else w.parent
        return rows

    def _nav_step(self, i: int, step: int, n: int) -> int:
        j = i + step
        if self.NAV_WRAP:
            return j % n
        return max(0, min(n - 1, j))

    def _nav_key(self, key: str) -> bool:
        """Handle one key; True when it was used (the caller stops it)."""
        cur = self.focused  # type: ignore[attr-defined]
        if key == "space":
            if isinstance(cur, Button):
                cur.press()
                return True
            return False
        if key not in ARROWS:
            return False
        rows = self._nav_rows()
        if not rows:
            return False
        where = next(((r, c) for r, row in enumerate(rows) for c, w in enumerate(row) if w is cur), None)
        if where is None:
            # Nothing focused, or the card's scroll body (a click on a gap
            # inside the card): the arrow goes to the first field.
            rows[0][0].focus()
            return True
        r, c = where
        if key in ("left", "right"):
            if isinstance(cur, Input):
                return False                  # the text cursor
            row = rows[r]
            if len(row) > 1:
                row[self._nav_step(c, 1 if key == "right" else -1, len(row))].focus()
            return True
        nr = self._nav_step(r, 1 if key == "down" else -1, len(rows))
        target = rows[nr]
        target[min(c, len(target) - 1)].focus()
        return True

    def on_key(self, event) -> None:
        if self._nav_key(getattr(event, "key", "")):
            event.stop()
            event.prevent_default()
