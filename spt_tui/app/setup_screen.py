"""First-run / sign-in screen for Spotify.

One modal screen replaces the old credential inputs that were mounted on top of
the Welcome art (and its three copies for "authorization required"). Two steps:

1. ``credentials`` – how to create the Spotify app, plus Client ID / secret /
   redirect URI with validation;
2. ``authorize``   – the browser opens Spotify's consent page; a tiny loopback
   HTTP server catches the redirect so nothing has to be pasted (pasting the
   address stays possible: other machine, port in use, https redirect...).

The screen dismisses with ``"authorized"``, ``("provider", name)`` when the user
prefers a provider that needs no Spotify account, or ``None`` (Esc).
"""

from __future__ import annotations

import os
import threading
import socket
from http.server import BaseHTTPRequestHandler, HTTPServer, ThreadingHTTPServer
from typing import Callable, Optional
from urllib.parse import urlparse

from ..ui.keymap import esc as rich_escape  # Textual-safe: escapes every "[" (A5/C5)
from textual.app import ComposeResult, ScreenStackError
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import Button, Input, Static

from ..privacy import consent
from .. import config
from ..config import logger
from ..i18n import LANGUAGES, language, set_language, t
from ..i18n import t as _t
from .card_nav import CardNav
from .card_style import CARD_CLASS, FitButtons, card_css, hide_empty_lines, set_line
from textual.css.query import QueryError

DASHBOARD_URL = "https://developer.spotify.com/dashboard"
DEFAULT_REDIRECT = "http://127.0.0.1:9999/callback"
LOOPBACK_HOSTS = ("127.0.0.1", "[::1]", "::1")


def validate_credentials(client_id: str, client_secret: str, redirect_uri: str) -> Optional[str]:
    """Why these values cannot work, or None. Catches what Spotify would only
    answer with an opaque INVALID_CLIENT page in the browser."""
    cid, sec, uri = (client_id or "").strip(), (client_secret or "").strip(), (redirect_uri or "").strip()
    if not cid:
        return "Client ID is empty."
    # The secret is optional: left empty, the sign-in uses PKCE and nothing
    # secret is written to the config file.
    for label, value in (("Client ID", cid), ("Client secret", sec)):
        if not value:
            continue
        if any(ch.isspace() for ch in value):
            return f"{label} must not contain spaces."
        if len(value) < 16:
            return f"{label} looks too short: copy the whole value from the dashboard."
    if cid == sec:
        return "Client ID and Client secret are the same value: copy each from its own field."
    if not uri:
        return "Redirect URI is empty."
    p = urlparse(uri)
    if p.scheme not in ("http", "https") or not p.netloc:
        return "Redirect URI must look like http://127.0.0.1:9999/callback"
    host = (p.hostname or "").lower()
    if host == "localhost":
        return "Spotify no longer accepts 'localhost': use http://127.0.0.1:<port>/… instead."
    if p.scheme == "http" and host not in ("127.0.0.1", "::1"):
        return "A plain http:// redirect is only allowed for 127.0.0.1 (use https:// otherwise)."
    return None


def loopback_address(redirect_uri: str) -> Optional[tuple]:
    """(host, port) this app can listen on to catch the redirect, or None."""
    try:
        p = urlparse((redirect_uri or "").strip())
        if p.scheme != "http" or (p.hostname or "") not in ("127.0.0.1", "::1"):
            return None
        return (p.hostname, int(p.port or 80))
    except Exception:
        return None


class RedirectCatcher:
    """Listens on the loopback redirect address and reports the first request
    that carries ``code=`` or ``error=`` to ``on_url`` (called on its thread)."""

    PAGE = ("<!doctype html><meta charset='utf-8'><title>spt-tui</title>"
            "<body style='font-family:sans-serif;background:#0b1e24;color:#d7f5ee;"
            "text-align:center;padding-top:18vh'><h2>{title}</h2><p>{body}</p></body>")

    def __init__(self, redirect_uri: str, on_url: Callable[[str], None]):
        self._addr = loopback_address(redirect_uri)
        try:
            self._path = (urlparse((redirect_uri or "").strip()).path or "/").rstrip("/") or "/"
        except Exception:
            self._path = "/"
        self._on_url = on_url
        self._server: Optional[HTTPServer] = None
        self._thread: Optional[threading.Thread] = None

    def start(self) -> bool:
        if self._addr is None or self._server is not None:
            return self._server is not None
        catcher = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):  # noqa: N802 (http.server API)
                from urllib.parse import parse_qs
                q = parse_qs(urlparse(self.path).query)     # real parameters, not a substring of the path
                # Only the redirect's own path counts (C13c).
                ours = (urlparse(self.path).path.rstrip("/") or "/") == catcher._path
                ok = ours and bool((q.get("code") or [""])[0])
                has_answer = ok or (ours and bool((q.get("error") or [""])[0]))
                body = catcher.PAGE.format(
                    title=_t("spt-tui is connected") if ok else "spt-tui",
                    body=(_t("You can close this tab and go back to the terminal.") if ok else
                          _t("Authorization was not granted. Go back to the terminal.")
                          if has_answer else _t("Nothing to see here.")))
                data = body.encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
                if has_answer:
                    h = catcher._addr[0]
                    h = f"[{h}]" if ":" in h else h
                    host = f"{h}:{catcher._addr[1]}"      # ours, never the request's Host header
                    try:
                        catcher._on_url(f"http://{host}{self.path}")
                    except Exception:
                        logger.exception("redirect catcher callback failed")

            def log_message(self, *args):  # silence http.server's stderr log
                return

        # Threaded: a browser's speculative connection that never sends a
        # request blocked the single-threaded server and the real redirect
        # was not caught (C13a). IPv6 for http://[::1]:port (C13b: an AF_INET
        # server could not even bind it).
        class Server(ThreadingHTTPServer):
            daemon_threads = True
            # On Windows "reuse" lets two programs share the port, and the sign-in could go to the other one.
            allow_reuse_address = os.name != "nt"
            address_family = socket.AF_INET6 if ":" in self._addr[0] else socket.AF_INET

        try:
            self._server = Server(self._addr, Handler)
        except OSError as exc:
            logger.info("redirect catcher: cannot listen on %s:%s (%s); paste mode only",
                        self._addr[0], self._addr[1], exc)
            self._server = None
            return False
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True,
                                        name="spt-redirect-catcher")
        self._thread.start()
        return True

    def stop(self) -> None:
        srv, self._server = self._server, None
        if srv is None:
            return

        def _close():
            try:
                srv.shutdown()
                srv.server_close()
            except Exception:
                logger.exception("stopping the redirect catcher failed")
        # shutdown() blocks until serve_forever returns and must not run on the
        # server's own thread (the callback) nor stall the UI.
        threading.Thread(target=_close, daemon=True).start()


class SpotifySetupScreen(FitButtons, CardNav, ModalScreen):
    """See the module docstring."""

    BINDINGS = [
        ("escape", "cancel", t("Close")),
        ("ctrl+o", "open_link", t("Open in browser")),
        ("ctrl+l", "next_language", t("Language")),
    ]
    DEFAULT_CLASSES = CARD_CLASS
    DEFAULT_CSS = card_css("SpotifySetupScreen") + """
    SpotifySetupScreen { background: $background; }
    #setup_url { color: $accent; margin: 0 0 1 0; }
    SpotifySetupScreen #setup_buttons.-fields { padding-left: 18; }
    SpotifySetupScreen #setup_buttons.-stacked { padding-left: 0; }
    """

    def __init__(self, provider, *, stage: str = "credentials",
                 open_url: Optional[Callable[[str], bool]] = None,
                 alternatives: Optional[list] = None, note: str = ""):
        super().__init__()
        self._provider = provider
        self._stage = stage if stage in ("credentials", "authorize") else "credentials"
        self._open_url = open_url
        # [(provider name, button label)] offered as "no Spotify account needed".
        self._alternatives = list(alternatives or [])
        self._note = note
        self._auth_url = ""
        self._catcher: Optional[RedirectCatcher] = None
        self._finishing = False
        self._done = False
        self._saving = False
        self._draft: Optional[dict] = None

    # ------------------------------------------------------------------ #
    def compose(self) -> ComposeResult:
        body = VerticalScroll(id="setup_body", classes="card-body")
        card = Vertical(body, id="setup_card", classes="card")
        card.border_title = t("♫ Connect Spotify")
        yield card

    def on_mount(self) -> None:
        self._show_stage(self._stage)

    def _body(self) -> VerticalScroll:
        return self.query_one("#setup_body", VerticalScroll)

    def _show_stage(self, stage: str) -> None:
        if stage == "authorize" and self._stage == "authorize" and getattr(self, "_authorize_pending", False):
            # Two quick Enters: one permission page, one redirect server (F3E-5).
            return
        self._authorize_pending = stage == "authorize"
        self._stage = stage
        self.call_later(self._render_stage)

    async def _render_stage(self) -> None:
        body = self._body()
        # Awaited: the old step's widgets (same ids) must be gone before the new
        # ones are mounted, or Textual raises DuplicateIds.
        await body.remove_children()
        if self._stage == "credentials":
            self._mount_credentials(body)
        else:
            self._mount_authorize(body)
        self.call_after_refresh(hide_empty_lines, self)
        self._fit_buttons_soon()

    # ------------------------------------------------------------------ #
    # Step 1: credentials
    # ------------------------------------------------------------------ #
    def _mount_credentials(self, body) -> None:
        # What was already typed survives a language change (the step is rebuilt).
        draft = self._draft or {}
        self._draft = None
        cid = draft.get("cid", config.CLIENT_ID or "")
        sec = draft.get("sec", config.CLIENT_SECRET or "")
        uri = draft.get("uri", config.REDIRECT_URI or "")
        # Language first: it is the first thing a new user has to be able to read.
        # A labelled row like the fields below (same label column), the choices
        # as one-line buttons, the current one with ● (card_style).
        parts = [Horizontal(
            Static("Language / Idioma" if language() == "en" else "Idioma / Language",
                   id="setup_lang_label", classes="card-label"),
            *[Button(("● " if code == language() else "") + name, id=f"setup_lang_{code}",
                     variant="primary" if code == language() else "default", compact=True)
              for code, name in LANGUAGES],
            id="setup_lang", classes="card-row")]
        parts.append(Static(t("Step 1 of 2 · Your Spotify app"), classes="setup-step card-step"))
        if self._note:
            parts.append(Static(rich_escape(t(self._note)), classes="setup-text card-warn"))
        parts += [
            Static(t("Spotify asks every user for their own (free) developer app. It takes a minute:"),
                   classes="setup-text card-text"),
            Static(t("[b]1.[/b] Open [$accent]{}[/]  [dim](Ctrl+O)[/dim]\n"
                     "[b]2.[/b] Create app (any name without «Spotify», e.g. spt-tui), Redirect URI [$accent]{}[/]\n"
                     "[b]3.[/b] Tick [b]Web API[/b] and save\n"
                     "[b]4.[/b] In the app's Settings, copy the Client ID and the Client secret",
                     DASHBOARD_URL, DEFAULT_REDIRECT),
                   classes="setup-text card-text"),
        ]
        self.client_id_input = Input(value=cid, placeholder=t("32 letters and digits"), id="client_id_input",
                                     compact=True)
        self.client_secret_input = Input(value=sec, placeholder=t("Optional: leave empty to sign in with PKCE"),
                                         password=True, id="client_secret_input", compact=True)
        self.redirect_input = Input(value=uri, placeholder=t("e.g. {}", DEFAULT_REDIRECT),
                                    id="redirect_input", compact=True)
        for label, widget in (("Client ID", self.client_id_input),
                              ("Client secret", self.client_secret_input),
                              ("Redirect URI", self.redirect_input)):
            parts.append(Horizontal(Static(label, classes="setup-label card-label"), widget,
                                    classes="setup-row card-row"))
        parts.append(Static("", id="setup_error", classes="card-error"))
        buttons = [Button(t("Continue"), variant="primary", id="setup_continue", compact=True)]
        for name, label in self._alternatives:
            buttons.append(Button(t(label), id=f"setup_alt_{name}", compact=True))
        parts.append(Horizontal(*buttons, id="setup_buttons", classes="card-buttons -fields"))
        parts.append(Static(t("Enter continue · ↑↓ Tab move · ←→ buttons · Ctrl+O dashboard · Ctrl+L language · Esc close"),
                            id="setup_keys", classes="card-keys"))
        body.mount(*parts)
        # What counts as "typed" for Esc: anything not from the saved settings
        # (a language change rebuilds the step with the draft: still typed).
        self._input_defaults = {self.client_id_input: (config.CLIENT_ID or "").strip(),
                                self.client_secret_input: (config.CLIENT_SECRET or "").strip(),
                                self.redirect_input: (config.REDIRECT_URI or "").strip()}
        # Saved values (a new sign-in, a sign-out, a token that expired): they
        # are prefilled and Continue is focused, one Enter goes to step 2.
        if not cid:
            self.client_id_input.focus()
        else:
            buttons[0].focus()

    def _cred_fields(self) -> list:
        return [w for w in (getattr(self, "client_id_input", None),
                            getattr(self, "client_secret_input", None),
                            getattr(self, "redirect_input", None)) if w is not None]

    def _set_error(self, text: str, detail: str = "") -> None:
        """``detail``: an untranslated reason (the opener's message) shown under it."""
        try:
            msg = ("▲ " + rich_escape(t(text))) if text else ""
            if msg and detail:
                msg += "\n[dim]" + rich_escape(detail) + "[/dim]"
            set_line(self.query_one("#setup_error", Static), msg)
        except (QueryError, ScreenStackError):
            logger.debug("_set_error: ignored exception", exc_info=True)

    def _set_status(self, text: str) -> None:
        try:
            set_line(self.query_one("#setup_status", Static), t(text) if text else "")
        except (QueryError, ScreenStackError):
            logger.debug("_set_status: ignored exception", exc_info=True)

    def _submit_credentials(self) -> None:
        cid = (self.client_id_input.value or "").strip()
        sec = (self.client_secret_input.value or "").strip()
        uri = (self.redirect_input.value or "").strip()
        problem = validate_credentials(cid, sec, uri)
        if problem:
            self._set_error(problem)
            bad = (self.client_id_input if "Client ID" in problem and "secret are" not in problem
                   else self.client_secret_input if "secret" in problem else self.redirect_input)
            bad.focus()
            return
        self._set_error("")
        ask = getattr(self.app, "_with_consent", None)
        if callable(ask):
            ask(consent.SPOTIFY_TERMS, lambda: self._save_and_authorize(cid, sec, uri))
        else:
            self._save_and_authorize(cid, sec, uri)

    def _save_and_authorize(self, cid: str, sec: str, uri: str) -> None:
        if not sec:
            config.save_credentials(cid, sec, uri)        # PKCE: nothing goes to the keyring
            self._warn_if_not_saved()
            self._show_stage("authorize")
            return
        if self._saving:
            return
        self._saving = True

        # The secret goes to the keyring first, which may wait for the user to
        # unlock it: never on the UI thread.
        def worker():
            try:
                where = config.save_credentials(cid, sec, uri)
            except Exception:
                logger.exception("save_credentials failed")
                where = ""
            try:
                self.app.call_from_thread(self._credentials_saved, where)
            except Exception:
                logger.debug("credentials saved after the setup screen closed")
        threading.Thread(target=worker, daemon=True, name="spt-save-credentials").start()

    def _warn_if_not_saved(self) -> None:
        """spt_config.json could not be written: the sign-in works now, but the
        credentials are asked again at the next start (F3B-16)."""
        if getattr(config, "CREDENTIALS_SAVE_FAILED", False):
            self.app.notify(t("spt_config.json could not be written: these credentials work for this "
                              "session only. Check the folder's permissions and space."),
                            severity="warning", timeout=12)

    def _credentials_saved(self, where: str) -> None:
        self._saving = False
        self._warn_if_not_saved()
        if self._done:
            return
        if where == "config-fallback":
            self.app.notify(t("The keyring did not accept the Client secret (locked?). It was saved in "
                              "clear text in spt_config.json; unlock the keyring and save again to move it."),
                            severity="warning", timeout=15)
        elif where == "config":
            self.app.notify(t("No keyring here: the Client secret was saved in clear text in spt_config.json "
                              "(leave it empty to use PKCE)."), severity="warning", timeout=10)
        self._show_stage("authorize")

    # ------------------------------------------------------------------ #
    # Step 2: authorize
    # ------------------------------------------------------------------ #
    def _mount_authorize(self, body) -> None:
        try:
            self._auth_url = self._provider.prepare_authorize_url() or ""
        except Exception:
            logger.exception("prepare_authorize_url failed")
            self._auth_url = ""
        if not self._auth_url:
            # The credentials cannot even build a URL: back to step 1.
            self._note = "Those credentials did not work. Check them and try again."
            self._show_stage("credentials")
            return
        # Not the URL itself: it carries the client_id, which never goes to the log.
        logger.info("Authorization URL ready (%d chars)", len(self._auth_url))
        old, self._catcher = self._catcher, None
        if old is not None:
            old.stop()           # never two servers on the redirect port (F3E-5)
        self._catcher = RedirectCatcher(config.REDIRECT_URI or "", self._caught)
        listening = self._catcher.start()
        opened = False
        if self._open_url is not None:
            try:
                opened = bool(self._open_url(self._auth_url))
            except Exception:
                logger.exception("The browser could not be opened automatically")
        how = t("Your browser has opened Spotify's permission page." if opened else
                "Open this address in your browser (Ctrl+O tries again):")
        after = t("Accept it and this screen continues by itself." if listening else
                  "Accept it; the browser then shows an address it cannot open — "
                  "that is expected. Copy that address and paste it below.")
        self.auth_input = Input(placeholder=t("…or paste the address the browser ended on, then Enter"),
                                id="auth_input", compact=True)
        # The address is ~600 characters: only shown when the browser did not open.
        url_w = Static(self._auth_url, id="setup_url", markup=False)
        url_w.display = not opened
        body.mount(
            Static(t("Step 2 of 2 · Allow access"), classes="setup-step card-step"),
            Static(f"{how} {after}", classes="setup-text card-text"),
            url_w,
            Static(t("⏳ Waiting for Spotify…") if listening else "", id="setup_status", classes="card-status"),
            Horizontal(Static(t("Address"), classes="card-label"), self.auth_input, classes="card-row"),
            Static("", id="setup_error", classes="card-error"),
            Horizontal(Button(t("Open the page again"), variant="primary", id="setup_reopen", compact=True),
                       Button(t("Change credentials"), id="setup_back", compact=True),
                       id="setup_buttons", classes="card-buttons"),
            Static(t("Ctrl+O open the page again · Enter confirm a pasted address · ↑↓ Tab move · Esc close"),
                   id="setup_keys", classes="card-keys"),
        )
        self._input_defaults = {self.auth_input: ""}
        self.auth_input.focus()
        # The focused Continue button was just removed: Textual may move the focus
        # after this; put it on the paste field once the step is laid out.
        auth = self.auth_input
        self.call_after_refresh(lambda: auth.focus() if auth.is_attached and self.focused is not auth else None)
        if self._open_url is not None and not opened:
            # Why the browser did not open (no opener found, no display…), D-3.
            why = str(getattr(self.app, "_last_open_error", "") or "")
            if why:
                self.call_after_refresh(lambda: self._set_error("The browser did not open:", why))

    def _caught(self, url: str) -> None:
        """Redirect seen by the loopback server (its thread)."""
        try:
            self.app.call_from_thread(self._finish, url)
        except Exception:
            logger.debug("redirect arrived after the setup screen closed")

    def _finish(self, raw: str) -> None:
        raw = (raw or "").strip()
        if not raw or self._finishing or self._done:
            return
        if "error=" in raw and "code=" not in raw:
            self._set_status("")
            self._set_error("Spotify did not grant access (you pressed Cancel?). Press Ctrl+O to try again.")
            return
        self._finishing = True
        self._set_error("")
        self._set_status("⏳ Signing in…")

        def worker():
            try:
                ok = bool(self._provider.finish_authorization(raw))
            except Exception:
                logger.exception("finish_authorization failed")
                ok = False
            try:
                self.app.call_from_thread(self._finished, ok)
            except Exception:
                logger.debug("authorization result arrived after the setup screen closed")
        threading.Thread(target=worker, daemon=True).start()

    def _finished(self, ok: bool) -> None:
        self._finishing = False
        if self._done:
            return
        if ok:
            self._close("authorized")
            return
        self._set_status("")
        self._set_error("Spotify rejected it. Check the Client secret and that the Redirect URI here "
                        "is exactly the one in the dashboard, then try again.")

    # ------------------------------------------------------------------ #
    # Events
    # ------------------------------------------------------------------ #
    def _close(self, result) -> None:
        if self._done:
            return
        self._done = True
        c, self._catcher = self._catcher, None
        if c is not None:
            c.stop()
        self.dismiss(result)

    def on_input_submitted(self, event: Input.Submitted) -> None:
        event.stop()
        if self._stage == "authorize":
            if not (event.value or "").strip():
                self._set_error("Nothing pasted yet.")
                return
            self._finish(event.value)
            return
        fields = self._cred_fields()
        if event.input in fields and event.input is not fields[-1]:
            nxt = fields[fields.index(event.input) + 1]
            if not (nxt.value or "").strip() or nxt is not fields[-1]:
                nxt.focus()
                return
        self._submit_credentials()

    def on_button_pressed(self, event: Button.Pressed) -> None:
        event.stop()
        bid = event.button.id or ""
        if bid == "setup_continue":
            self._submit_credentials()
        elif bid == "setup_reopen":
            self.action_open_link()
        elif bid == "setup_back":
            c, self._catcher = self._catcher, None
            if c is not None:
                c.stop()
            self._note = ""
            self._show_stage("credentials")
        elif bid.startswith("setup_lang_"):
            self._set_language(bid[len("setup_lang_"):])
        elif bid.startswith("setup_alt_"):
            self._close(("provider", bid[len("setup_alt_"):]))

    def action_next_language(self) -> None:
        codes = [code for code, _name in LANGUAGES]
        self._set_language(codes[(codes.index(language()) + 1) % len(codes)])

    def _set_language(self, code: str) -> None:
        """Switch the interface language, remember it and repaint this step."""
        if code == language():
            return
        set_language(code)
        try:
            if not isinstance(config.LOCAL_CFG, dict):
                config.LOCAL_CFG = {}
            config.LOCAL_CFG["language"] = language()
            if config.save_local_config(config.LOCAL_CFG) is False:
                # Applied now, but not remembered (L3-6): say so on this screen.
                self._set_error("Could not save the settings file (spt_config.json): the change only "
                                "lasts until you quit. See the log.")
        except Exception:
            logger.exception("could not save the language")
        try:
            self.app._refresh_library_items(force=True)
        except Exception:
            logger.debug("library menu not refreshed", exc_info=True)
        try:
            self.query_one("#setup_card").border_title = t("♫ Connect Spotify")
        except Exception:
            logger.debug("setup title not repainted", exc_info=True)
        if self._stage == "credentials":
            try:
                self._draft = {"cid": self.client_id_input.value or "", "sec": self.client_secret_input.value or "",
                               "uri": self.redirect_input.value or ""}
            except Exception:
                self._draft = None
            self._show_stage("credentials")

    def action_open_link(self) -> None:
        url = self._auth_url if self._stage == "authorize" else DASHBOARD_URL
        ok = False
        if self._open_url is not None and url:
            try:
                ok = bool(self._open_url(url))
            except Exception:
                logger.exception("opening %s failed", url.split("?")[0])
        if not ok:
            try:
                self.query_one("#setup_url", Static).display = True
            except (QueryError, ScreenStackError):
                logger.debug("action_open_link: ignored exception", exc_info=True)
            why = str(getattr(self.app, "_last_open_error", "") or "")
            self._set_error("Could not open the browser: copy the address shown above."
                            if self._stage == "authorize" else f"Could not open the browser: go to {DASHBOARD_URL}",
                            why)

    def action_cancel(self) -> None:
        """Esc: closes; with something typed (not the saved values), asks
        "Discard what you typed?" first, as the playlist cards do (Opus E)."""
        from .playlist_dialogs import ask_discard, typed_something
        if typed_something(self, getattr(self, "_input_defaults", {})):
            ask_discard(self, lambda: self._close(None))
            return
        self._close(None)
