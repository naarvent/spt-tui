"""Setting up the local Spotify player (librespot) from the app: the card that says how to install it,
notices by itself when it is there, and starts the one-time sign-in.

librespot is a third-party tool that spt-tui neither ships nor installs, so the way in is always the same:
its notice first (consent_card.py), then this card. Two places lead here: the local player's row in Devices,
which is always there, and turning librespot on in Settings › Third-party tools."""
from __future__ import annotations

import os
import threading
import time

from textual.app import ComposeResult
from textual.containers import Horizontal
from textual.widgets import Button, Input, Static

from .. import config

from ..config import logger
from ..i18n import t as _t
from ..playback import soloist
from ..privacy import consent
from ..spotify import exportify
from ..system.platform_support import install_hint, is_windows
from ..ui.keymap import esc as rich_escape
from .playlist_dialogs import CardScreen

KEYS_SETUP = "Enter or Space press · ←→ move · Esc later"


def consent_key(lp) -> str:
    return consent.SOLOIST if getattr(lp, "kind", "") == "soloist" else consent.LIBRESPOT


def player_state(lp) -> str:
    """What the local player still needs: "off" (notice not accepted), "missing" (no program), "signin"
    (never signed in) or "ready". A player that cannot tell is taken as ready: starting it says why not."""
    soloist = getattr(lp, "kind", "") == "soloist"
    if not consent.accepted(consent_key(lp)):
        return "off"
    installed = getattr(lp, "is_installed", None)
    if callable(installed) and not installed():
        return "missing"
    if soloist and not (lp.has_key() or lp.is_authenticated()):
        return "key"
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


class SoloistSetupScreen(CardScreen):
    """Get Soloist (let the app fetch it, take it from the browser's Downloads, or point to it), give it
    the API key, then start. Dismisses with "start", "off" or None (later)."""

    DEFAULT_CSS = """
    SoloistSetupScreen .card { width: 84; }
    """
    LOOK_EVERY_S = 1.5

    def __init__(self, lp) -> None:
        super().__init__()
        self.lp = lp
        self._since = None              # guided way: watching Downloads since this moment
        self._fetching = False
        self._unpacking = False
        self._left = (None, None)       # (program path, days it still works)

    def compose(self) -> ComposeResult:
        yield self._card(
            _t("Set up Spotify Soloist"),
            Static("", classes="card-text", id="so_program"),
            Horizontal(Button(_t("Download it for me"), id="so_fetch", compact=True),
                       Button(_t("Open the download page"), id="so_page", compact=True),
                       classes="card-buttons"),
            Input(placeholder=_t("Or the path of a soloist you installed yourself, then Enter"), id="so_path",
                  compact=True),
            Static(_t("[b]API key[/b]  Make one in the Spotify developer dashboard (Soloist API key), paste it "
                      "and press Enter. Soloist keeps it; spt-tui does not."), classes="card-text"),
            Input(placeholder=_t("API key"), password=True, id="so_key", compact=True),
            Static("", classes="card-help", id="so_status"),
            Horizontal(Button(_t("Start"), variant="primary", id="so_start", compact=True),
                       Button(_t("Key page"), id="so_keypage", compact=True),
                       Button(_t("Turn off"), id="so_off", compact=True),
                       Button(_t("Later"), id="so_later", compact=True),
                       classes="card-buttons"),
            Static(_t(KEYS_SETUP), classes="card-keys"))

    def on_mount(self) -> None:
        self._paint()
        self.set_interval(self.LOOK_EVERY_S, self._look)

    def _say(self, text: str) -> None:
        self.query_one("#so_status", Static).update(text)

    def _paint(self) -> None:
        path = self.lp.binary_path()
        if path:
            if self._left[0] != path:
                self._left = (path, None)
                self._ask_days(path)
            left = self._left[1]
            text = _t("[b]Program[/b]  ● found: {}", rich_escape(path))
            if left is not None:
                text += "\n" + (_t("This version has expired: get the new one.") if left < 0
                                else _t("This version works for {} more days.", left))
        else:
            text = _t("[b]Program[/b]  ○ not installed yet. Spotify does not let apps include it.")
        self.query_one("#so_program", Static).update(text)
        ready = bool(path) and (self.lp.has_key() or self.lp.is_authenticated())
        self.query_one("#so_start", Button).disabled = not ready
        if self.lp.has_key():
            self.query_one("#so_key", Input).placeholder = _t("Key saved (paste a new one to replace it)")

    def _in_worker(self, fn, then) -> None:
        """Run ``fn`` off the UI thread (it starts a program), then ``then(result)`` on it."""
        def work() -> None:
            result = fn()
            try:
                self.app.call_from_thread(lambda: then(result) if self.is_attached else None)
            except Exception:
                logger.debug("soloist card closed meanwhile", exc_info=True)
        threading.Thread(target=work, daemon=True, name="spt-soloist-card").start()

    def _ask_days(self, path) -> None:
        def then(left) -> None:
            self._left = (path, left)
            self._paint()
        self._in_worker(self.lp.days_left, then)

    def _installed(self) -> None:
        """A fresh build was installed: an older path written by hand no longer wins."""
        if config.LOCAL_CFG.pop("soloist_path", None):
            config.save_local_config(config.LOCAL_CFG)
        self.lp._path_override = None
        self._left = (None, None)

    def _look(self) -> None:
        if self._since is None:
            return
        folder = exportify.downloads_dir()
        found = soloist.find_archive(folder, self._since) if folder else None
        if found and not self._unpacking:
            self._unpacking = True

            def unpack() -> bool:       # off the UI thread: unpacking freezes it for a moment
                try:
                    soloist.install_archive(found, self.lp._cache_dir)
                    return True
                except (OSError, ValueError):
                    logger.debug("soloist: archive not ready yet", exc_info=True)
                    return False        # still downloading: look again

            def done(ok) -> None:
                self._unpacking = False
                if ok:
                    self._since = None
                    self._installed()
                    self._say(_t("Installed."))
                    self._paint()
            self._in_worker(unpack, done)

    def _fetch(self) -> None:
        if self._fetching:
            return
        self._fetching = True
        self._say(_t("Downloading from Spotify…"))

        def work() -> None:
            try:
                soloist.download(self.lp._cache_dir, cancelled=lambda: not self.is_attached)
                self._installed()
                message = _t("Installed.")
            except soloist.Cancelled:
                return
            except Exception as exc:
                logger.exception("soloist download failed")
                message = _t("Download failed: {}", rich_escape(str(exc) or type(exc).__name__))
            try:
                self.app.call_from_thread(done, message)
            except Exception:
                logger.debug("soloist card closed meanwhile", exc_info=True)

        def done(message) -> None:
            self._fetching = False
            if self.is_attached:
                self._say(message)
                self._paint()
        threading.Thread(target=work, daemon=True, name="spt-soloist-download").start()

    def on_input_submitted(self, event: Input.Submitted) -> None:
        event.stop()
        text = event.value.strip()
        if not text:
            return
        if event.input.id == "so_path":
            path = os.path.abspath(os.path.expanduser(text.strip("'\"")))
            if not os.path.isfile(path):
                self._say(_t("There is no file there."))
                return
            config.LOCAL_CFG["soloist_path"] = path
            config.save_local_config(config.LOCAL_CFG)
            self.lp._path_override = path
        else:
            event.input.value = ""

            def saved(ok) -> None:
                self._say(_t("Key saved.") if ok
                          else _t("The key could not be saved: install Soloist first and check the key."))
                self._paint()
            self._in_worker(lambda: self.lp.save_key(text), saved)
            return
        self._paint()

    def on_button_pressed(self, event: Button.Pressed) -> None:
        event.stop()
        which = event.button.id
        if which == "so_fetch":
            self._fetch()
        elif which == "so_page":
            self._since = time.time() - 5
            self.app._open_url_in_browser(soloist.DOWNLOAD_PAGE)
            self._say(_t("Download the file for your computer: it is picked up from Downloads on its own."))
        elif which == "so_keypage":
            self.app._open_url_in_browser(soloist.KEY_PAGE)
        else:
            self.dismiss({"so_start": "start", "so_off": "off"}.get(which or ""))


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
        key = consent_key(lp)
        ask = getattr(self, "_with_consent", None)
        if callable(ask):
            ask(key, go)
        elif consent.accepted(key):
            go()

    def _start_chosen_local_player(self) -> None:
        threading.Thread(target=self._activate_local_player, daemon=True).start()

    def _setup_local_player(self) -> None:
        lp = getattr(self, "local_player", None)
        if lp is None or isinstance(getattr(self, "screen", None), (LocalPlayerSetupScreen, SoloistSetupScreen)):
            return

        def answered(what) -> None:
            if lp is not getattr(self, "local_player", None):
                return                      # the provider changed meanwhile
            if what == "start":
                self._notify(_t("[b]{}:[/b] starting…", rich_escape(lp.device_name)), sticky=True)
                self._start_chosen_local_player()
            elif what == "off":
                self._turn_off_librespot(consent_key(lp))
            refresh = getattr(self, "_refresh_devices_table", None)
            if callable(refresh):
                refresh()
        card = SoloistSetupScreen if getattr(lp, "kind", "") == "soloist" else LocalPlayerSetupScreen
        self.push_screen(card(lp), answered)

    def _turn_off_librespot(self, key: str = "") -> None:
        """Forget the acceptance and stop the program, wherever it was turned off from."""
        lp = getattr(self, "local_player", None)
        key = key or consent_key(lp)
        consent.revoke(key)
        if consent.accepted(key):
            self._notify(_t("[b]{}[/b] is turned on by {} in the environment.", key, consent.ENV), warn=True)
            return
        if lp is not None and consent_key(lp) == key and callable(getattr(lp, "stop", None)):
            # Waits for the process to end: never on the UI thread.
            threading.Thread(target=lp.stop, name="spt-librespot-stop", daemon=True).start()
        self._notify(_t("[b]Turned off:[/b] {}. It will not be used until you turn it on again.", key))
        self._third_party_refresh()
