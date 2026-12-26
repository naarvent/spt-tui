"""Setting up the local Spotify player (librespot) from the app: the card that says how to install it,
notices by itself when it is there, and starts the one-time sign-in.

librespot is a third-party tool that spt-tui neither ships nor installs, so the way in is always the same:
its notice first (consent_card.py), then this card. Two places lead here: the local player's row in Devices,
which is always there, and turning librespot on in Settings › Third-party tools."""
from __future__ import annotations

import threading

from textual.app import ComposeResult
from textual.containers import Horizontal
from textual.widgets import Button, Static

from ..config import logger
from ..i18n import t as _t
from ..privacy import consent
from ..system.platform_support import install_hint, is_windows
from ..ui.keymap import esc as rich_escape
from .playlist_dialogs import CardScreen

KEYS_SETUP = "Enter or Space press · ←→ move · Esc later"


def player_state(lp) -> str:
    """What the local player still needs: "off" (notice not accepted), "missing" (no program), "signin"
    (never signed in) or "ready". A player that cannot tell is taken as ready: starting it says why not."""
    if not consent.accepted(consent.LIBRESPOT):
        return "off"
    installed = getattr(lp, "is_installed", None)
    if callable(installed) and not installed():
        return "missing"
    signed = getattr(lp, "is_authenticated", None)
    if callable(signed) and not signed():
        return "signin"
    return "ready"


class LocalPlayerSetupScreen(CardScreen):
    """Dismisses with "start", "off" or None (later)."""

    DEFAULT_CSS = """
    LocalPlayerSetupScreen .card { width: 76; }
    """
    LOOK_EVERY_S = 1.5

    def __init__(self, lp) -> None:
        super().__init__()
        self.lp = lp
        self.command = install_hint("librespot")
        self._found = self._path()

    def _path(self) -> str:
        try:
            return str(self.lp.binary_path() or "")
        except Exception:
            logger.debug("local player setup: lookup failed", exc_info=True)
            return ""

    def _program_text(self) -> str:
        if self._found:
            return _t("[b]1. The program[/b]  ● found: {}", rich_escape(self._found))
        lines = [_t("[b]1. The program[/b]  ○ not installed yet. In another terminal:"),
                 f"    [b]{rich_escape(self.command)}[/b]"]
        if self.command.startswith("cargo "):
            lines.append(_t("It is built from source, so it needs Rust (rustup.rs) and takes a few minutes.")
                         + (" " + _t("On Windows, also the Visual Studio C++ build tools.") if is_windows() else ""))
        lines.append(_t("This card notices when it is there. If you keep it somewhere else, write its path in "
                        "Settings › Third-party tools."))
        return "\n".join(lines)

    def compose(self) -> ComposeResult:
        name = getattr(self.lp, "device_name", "spt-tui Local")
        yield self._card(
            _t("Set up the local Spotify player"),
            Static(_t("With librespot, spt-tui plays Spotify by itself, as the device «{}». It needs Spotify Premium.",
                      rich_escape(name)), classes="card-text"),
            Static(self._program_text(), classes="card-text", id="lp_program"),
            Static(_t("[b]2. Sign in[/b]  Your browser opens once to let librespot into your Spotify account. "
                      "After that it starts on its own."), classes="card-text"),
            Static(_t("Later: Devices (d) › {}.", rich_escape(name)), classes="card-help"),
            Horizontal(Button(_t("Sign in and start"), variant="primary", id="lp_start", compact=True,
                              disabled=not self._found),
                       Button(_t("Copy command"), id="lp_copy", compact=True),
                       Button(_t("Turn off"), id="lp_off", compact=True),
                       Button(_t("Later"), id="lp_later", compact=True),
                       classes="card-buttons"),
            Static(_t(KEYS_SETUP), classes="card-keys"))

    def on_mount(self) -> None:
        self._paint(first=True)
        self.set_interval(self.LOOK_EVERY_S, self._look)

    def _look(self) -> None:
        now = self._path()
        if now != self._found:
            self._found = now
            self._paint()

    def _paint(self, first: bool = False) -> None:
        start, copy = self.query_one("#lp_start", Button), self.query_one("#lp_copy", Button)
        self.query_one("#lp_program", Static).update(self._program_text())
        start.disabled = not self._found
        start.display = bool(self._found)
        copy.display = not self._found
        if self._found:
            start.focus()
        elif first or self.focused is start:
            copy.focus()

    def on_button_pressed(self, event: Button.Pressed) -> None:
        event.stop()
        which = event.button.id
        if which == "lp_copy":
            self.app.copy_to_clipboard(self.command)
            event.button.label = _t("Copied")
            return
        self.dismiss({"lp_start": "start", "lp_off": "off"}.get(which or ""))


class LocalPlayerSetupMixin:
    """App side: the way from «I want this device» to it playing (part of DeviceSelectMixin)."""

    def _open_local_player(self) -> None:
        """The local player's row in Devices: notice, then what is missing, then start."""
        lp = getattr(self, "local_player", None)
        if lp is None:
            return

        def go() -> None:
            if player_state(lp) == "ready" or not callable(getattr(self, "push_screen", None)):
                self._start_chosen_local_player()
            else:
                self._setup_local_player()
        ask = getattr(self, "_with_consent", None)
        if callable(ask):
            ask(consent.LIBRESPOT, go)
        elif consent.accepted(consent.LIBRESPOT):
            go()

    def _start_chosen_local_player(self) -> None:
        threading.Thread(target=self._activate_local_player, daemon=True).start()

    def _setup_local_player(self) -> None:
        lp = getattr(self, "local_player", None)
        if lp is None or isinstance(getattr(self, "screen", None), LocalPlayerSetupScreen):
            return

        def answered(what) -> None:
            if lp is not getattr(self, "local_player", None):
                return                      # the provider changed meanwhile
            if what == "start":
                self._notify(_t("[b]{}:[/b] starting…", rich_escape(lp.device_name)), sticky=True)
                self._start_chosen_local_player()
            elif what == "off":
                self._turn_off_librespot()
            refresh = getattr(self, "_refresh_devices_table", None)
            if callable(refresh):
                refresh()
        self.push_screen(LocalPlayerSetupScreen(lp), answered)

    def _turn_off_librespot(self) -> None:
        """Forget the acceptance and stop the program, wherever it was turned off from."""
        consent.revoke(consent.LIBRESPOT)
        if consent.accepted(consent.LIBRESPOT):
            self._notify(_t("[b]{}[/b] is turned on by {} in the environment.", "librespot", consent.ENV), warn=True)
            return
        lp = getattr(self, "local_player", None)
        if lp is not None and callable(getattr(lp, "stop", None)):
            # Waits for the process to end: never on the UI thread.
            threading.Thread(target=lp.stop, name="spt-librespot-stop", daemon=True).start()
        self._notify(_t("[b]Turned off:[/b] {}. It will not be used until you turn it on again.", "librespot"))
        self._third_party_refresh()
