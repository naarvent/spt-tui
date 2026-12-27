"""The «you are responsible» card shown before a third-party tool is turned on (2026-12-02).

Same look as every other card (``CardScreen``: frame, step line, warning line, buttons, keys
line). The safe answer, Cancel, is focused; Esc cancels too. Accepting is recorded by
``spt_tui.privacy.consent`` and never asked again for that tool (until its notice changes).

``ConsentMixin._with_consent(key, then)`` is the one way the app asks: it runs ``then`` at once
when the tool was already accepted, else shows the card and runs ``then`` only on acceptance."""
from __future__ import annotations

from typing import Callable, Optional

from textual.app import ComposeResult
from textual.containers import Horizontal
from textual.widgets import Button, Static

from ..privacy import consent
from ..config import logger
from ..i18n import t as _t
from .playlist_dialogs import CardScreen

KEYS_CONSENT = "Enter or Space press · ←→ move · Esc cancel"


def _using_line(key: str) -> str:
    """Browser cookies: which browser and profile (or cookies.txt) the card is about."""
    if key != consent.YOUTUBE_COOKIES:
        return ""
    try:
        from ..youtube import ytdlp_opts
        return using_text(ytdlp_opts.cookie_source())
    except Exception:
        logger.debug("consent: cookie source not described", exc_info=True)
        return ""


def using_text(src) -> str:
    from ..youtube import ytdlp_opts
    from ..ui.keymap import esc
    if not src:
        return _t("[b]Cookies from:[/b] nothing chosen yet. Pick a browser profile in «YouTube cookies from» "
                  "(nothing is used until then).")
    return _t("[b]Cookies from:[/b] {}", esc(ytdlp_opts.source_label(src)))


class ConsentScreen(CardScreen):
    """Dismisses with True (accepted) or None."""

    DEFAULT_CSS = """
    ConsentScreen .card { width: 76; }
    """

    def __init__(self, key: str, using: Optional[str] = None) -> None:
        super().__init__()
        self.key = key
        self.texts = consent.notice(key) or {}
        # What exactly will be used (browser cookies: «Zen — Default (release)»); 2026-12-03.
        self.using = using if using is not None else _using_line(key)

    def compose(self) -> ComposeResult:
        n = self.texts
        yield self._card(
            n.get("title") or _t("Turn on a third-party tool?"),
            Static(_t(n["step"]) if n.get("step") else _t("Third-party tool · {}", n.get("name", self.key)),
                   classes="card-step"),
            Static(n.get("what", ""), classes="card-text"),
            *([Static(self.using, classes="card-text card-using")] if self.using else []),
            *[Static("• " + d, classes="card-text") for d in n.get("details") or ()],
            Static(n.get("terms", ""), classes="card-warn"),
            Static(n.get("responsible", ""), classes="card-text"),
            Static(_t(n.get("help") or "spt-tui keeps working without it. You can turn it off again in Settings › Third-party tools."),
                   classes="card-help"),
            Horizontal(Button(_t("Cancel"), variant="primary", id="cs_cancel", compact=True),
                       Button(n.get("accept") or _t("I accept and take responsibility"), variant="warning", id="cs_accept", compact=True),
                       classes="card-buttons"),
            Static(_t(KEYS_CONSENT), classes="card-keys"),
            subtitle=_t("notice v{}", consent.TERMS_VERSION))

    def on_mount(self) -> None:
        self.query_one("#cs_cancel", Button).focus()

    def on_button_pressed(self, event: Button.Pressed) -> None:
        event.stop()
        self.dismiss(True if event.button.id == "cs_accept" else None)

    def action_cancel(self) -> None:
        self.dismiss(None)


class ConsentMixin:
    """App side: ask before a third-party tool is used."""

    def _with_consent(self, key: str, then: Callable[[], None],
                      on_cancel: Optional[Callable[[], None]] = None, *,
                      force: bool = False, using: Optional[str] = None) -> bool:
        """Run ``then`` now if ``key`` is accepted (returns True); else show the card and run
        ``then`` after «I accept» (``on_cancel`` after Cancel / Esc). Returns False when it asked.
        ``force``: show the card even if accepted (the browser cookies' profile changed);
        ``using``: the line that says what will be used (default: worked out from ``key``)."""
        if consent.accepted(key) and not force:
            then()
            return True
        if getattr(self, "_consent_open", None) == key:
            return False            # the same card is already up (a key pressed twice)
        self._consent_open = key

        def answered(ok) -> None:
            self._consent_open = None
            if ok:
                if not consent.accept(key):
                    self._notify(_t("[b]Could not save the acceptance[/b] (spt_config.json); it will be asked again."),
                                 warn=True)
                try:
                    then()
                except Exception:
                    logger.exception("consent: the action after accepting %s failed", key)
            elif on_cancel is not None:
                on_cancel()
            else:
                self._notify(_t("[b]Not turned on:[/b] {}", consent.notice(key)["name"]))
        try:
            self.push_screen(ConsentScreen(key, using=using), answered)
        except Exception:
            self._consent_open = None
            logger.exception("consent: could not show the card for %s", key)
        return False

    def _ask_consent_from_thread(self, key: str, then: Callable[[], None]) -> None:
        """The same, from a worker thread (the card goes up on the UI thread)."""
        try:
            self.call_from_thread(self._with_consent, key, then)
        except Exception:
            logger.exception("consent: could not ask for %s from a worker", key)
