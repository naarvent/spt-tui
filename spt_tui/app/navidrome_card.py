"""Library > Send to Navidrome: the card where the user picks what to send.

Same look and keys as the other cards (``CardScreen``, ``card_style``,
``card_nav``): the server line, one action per row (Enter or Space starts
it), a «Link» field for «Import a playlist by link», the «Delete temporary
downloads» choice and a keys line. The card only asks; ``app/upload.py``
does the work. Dismisses with ``{"action", "link", "delete_temp"}`` or None.
"""
from __future__ import annotations

import time
from typing import List, Optional, Tuple

from textual.app import ComposeResult
from textual.containers import Horizontal, Vertical
from textual.widgets import Button, Input, Static

from ..i18n import t as _t
from .card_style import card_css, set_line
from .playlist_dialogs import CardScreen, _choice_label

KEYS_NAVIDROME = "Enter or Space starts the highlighted action · ↑↓ rows · ←→ options · Esc close"

# (action id, label already translated)
Action = Tuple[str, str]


class NavidromeScreen(CardScreen):
    DEFAULT_CSS = card_css("NavidromeScreen") + """
    NavidromeScreen .nd-actions { width: 1fr; height: auto; margin: 1 0 0 0; }
    NavidromeScreen .nd-actions > Button { width: 1fr; margin: 0 0 1 0; }
    """

    def __init__(self, actions: List[Action], *, server: str = "", error: str = "", note: str = "",
                 delete_temp: bool = True, focus: str = "", link: str = ""):
        super().__init__()
        self._actions = list(actions)
        self._server = server
        self._error = error
        self._note = note
        self.delete_temp = bool(delete_temp)
        self._focus = focus
        self._link0 = link

    def compose(self) -> ComposeResult:
        self.link_input: Optional[Input] = None
        parts = [Static(_t("Send songs and playlists to your Navidrome"), classes="card-step")]
        if self._server:
            parts.append(Static(self._server, classes="card-muted", id="nd_server"))
        buttons = [Button(label, id=f"nd_{aid}", variant="primary" if i == 0 else "default", compact=True)
                   for i, (aid, label) in enumerate(self._actions)]
        if buttons:
            # "-stacked": card_nav makes each button its own row (↑↓ move between them).
            parts.append(Vertical(*buttons, classes="nd-actions -stacked"))
        if any(aid == "link" for aid, _ in self._actions):
            self.link_input = Input(value=self._link0, placeholder=_t("Playlist link, or the path of a Spotify export (ZIP)…"),
                                    id="nd_link", compact=True)
            parts.append(self._row(_t("Link"), self.link_input))
        if any(aid in ("link", "ytlib", "spotify") for aid, _ in self._actions):
            parts.append(self._row(_t("Delete temporary"),
                                   Button(_choice_label(_t("Yes"), self.delete_temp), id="nd_tmp_yes",
                                          variant="primary" if self.delete_temp else "default", compact=True),
                                   Button(_choice_label(_t("No"), not self.delete_temp), id="nd_tmp_no",
                                          variant="default" if self.delete_temp else "primary", compact=True)))
            parts.append(Static(self._tmp_help(), classes="card-muted", id="nd_tmp_help"))
        if self._note:
            parts.append(Static(self._note, classes="card-muted", id="nd_note"))
        parts.append(Static(self._error, classes="card-error"))
        parts.append(Horizontal(Button(_t("Close"), id="nd_close", compact=True), classes="card-buttons"))
        parts.append(Static(_t(KEYS_NAVIDROME), classes="card-keys"))
        yield self._card(_t("☁ Navidrome"), *parts)

    # The Enter (key repeat) or the second click of the gesture that opened the
    # card must not start the focused action: for this long after it appears,
    # «start» is ignored (the card used to flash and fire «Upload my downloads»).
    OPEN_GUARD = 0.7

    def on_mount(self) -> None:
        self._shown_at = time.monotonic()
        if self._error:
            self._set_error(self._error)
        target = None
        if self._focus:
            try:
                target = self.query_one(f"#nd_{self._focus}", Button)
            except Exception:
                target = None
        if target is None:
            bs = list(self.query(".nd-actions Button"))
            target = bs[0] if bs else self.query_one("#nd_close", Button)
        target.focus()

    def _tmp_help(self) -> str:
        if self.delete_temp:
            return _t("Songs downloaded only for the import are deleted from this computer once the "
                      "server has them whole. Your own downloads and music files are never deleted.")
        return _t("Songs downloaded for the import stay in YouTube Music's Library > Downloaded (P → YouTube "
                  "Music to see them), as long as they fit under the offline limit; your own downloads are never "
                  "pushed out for them.")

    def _paint_tmp(self) -> None:
        try:
            self.query_one("#nd_tmp_help", Static).update(self._tmp_help())
        except Exception:
            pass
        for bid, text, on in (("nd_tmp_yes", _t("Yes"), self.delete_temp),
                              ("nd_tmp_no", _t("No"), not self.delete_temp)):
            try:
                b = self.query_one(f"#{bid}", Button)
            except Exception:
                continue
            b.label = _choice_label(text, on)
            b.variant = "primary" if on else "default"

    def _start(self, action: str) -> None:
        if time.monotonic() - getattr(self, "_shown_at", 0.0) < self.OPEN_GUARD:
            return
        if self._error:
            self._set_error(self._error)
            return
        link = (self.link_input.value or "").strip() if self.link_input is not None else ""
        if action == "link" and not link:
            self._set_error(_t("Put a YouTube Music or Spotify playlist link, or the path of a Spotify export, in the Link field first."))
            if self.link_input is not None:
                self.link_input.focus()
            return
        self.dismiss({"action": action, "link": link, "delete_temp": self.delete_temp})

    def on_button_pressed(self, event: Button.Pressed) -> None:
        event.stop()
        bid = event.button.id or ""
        if bid == "nd_close":
            self.dismiss(None)
        elif bid in ("nd_tmp_yes", "nd_tmp_no"):
            self.delete_temp = bid == "nd_tmp_yes"
            self._paint_tmp()
        elif bid.startswith("nd_"):
            self._start(bid[3:])

    def on_input_submitted(self, event: Input.Submitted) -> None:
        event.stop()
        self._start("link")

    def show_error(self, text: str) -> None:
        try:
            set_line(self.query_one(".card-error", Static), ("▲ " + text) if text else "")
        except Exception:
            pass
