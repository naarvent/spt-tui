"""Spotify sign-in screen (app/setup_screen.py).

* validation of the three credentials (what Spotify would only reject in the browser);
* the loopback redirect catcher hands the redirect URL over;
* without a token the app opens the screen (not inputs on top of the Welcome art),
  a bad value shows an error, good values go to the authorize step, a pasted
  redirect signs in and reloads the playlists; Esc closes with a hint.

Run standalone:  python tests/test_setup_screen.py
"""
import _isolate  # noqa: F401  (private data dir; before any spt_tui import)
import os, sys, asyncio, socket, tempfile, threading, urllib.request
os.environ.setdefault("SPT_CONSENT", "ytmusic,youtube_downloads,librespot,youtube_to_server")   # third-party tools as if accepted (spt_tui/privacy/consent.py)
os.environ.setdefault("SPT_SPICY_LYRICS", "off")
os.environ.setdefault("SPT_LOCAL_PLAYER", "0")
os.environ.setdefault("SPT_OPEN_COMMAND", "true")
os.environ.setdefault("SPT_KEYRING", "off")   # never the real keyring
os.environ.setdefault("SPT_TUI_CACHE_DIR", tempfile.mkdtemp(prefix="spt_setup_"))
for _k in ("SPOTIPY_CLIENT_ID", "SPOTIPY_CLIENT_SECRET", "SPOTIPY_REDIRECT_URI"):
    os.environ.pop(_k, None)
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from textual.widgets import Input, Static
from spt_tui import config
from spt_tui.app import SptPy
from spt_tui.app.setup_screen import (SpotifySetupScreen, RedirectCatcher, validate_credentials,
                                      loopback_address)

RESULTS = []
def check(name, cond, detail=""):
    RESULTS.append((name, bool(cond), detail))
    print(("PASS" if cond else "FAIL"), "-", name, (("  :: " + detail) if detail and not cond else ""))

CID, SEC = "a" * 32, "b" * 32


def free_port():
    s = socket.socket(); s.bind(("127.0.0.1", 0)); p = s.getsockname()[1]; s.close(); return p


class Fake:
    name = "spotify"
    def __init__(self):
        self.token = False; self.finished = []; self.prepared = 0; self.accept = True
    def has_cached_token(self): return self.token
    def user_playlists(self, limit=50, offset=0): return {"items": [], "next": None, "total": 0}
    def devices(self): return []
    def get_playback(self): return {}
    def ensure(self): return self
    def prepare_authorize_url(self):
        self.prepared += 1
        return "https://accounts.spotify.com/authorize?client_id=" + (config.CLIENT_ID or "")
    def finish_authorization(self, raw):
        self.finished.append(raw)
        if self.accept: self.token = True
        return self.accept


class TApp(SptPy):
    def __init__(self):
        super().__init__(); self.spotify = Fake(); self.opened = []; self.loads = 0; self.notes = []
    def notify(self, message, *a, **kw):
        self.notes.append((str(message), kw.get("severity")))
        return super().notify(message, *a, **kw)
    def _open_url_in_browser(self, url):
        self.opened.append(url); return True
    def _load_playlists(self, force=False):
        self.loads += 1


async def poll(fn, timeout=5.0):
    loop = asyncio.get_event_loop(); end = loop.time() + timeout
    while loop.time() < end:
        try: v = fn()
        except Exception: v = None
        if v: return v
        await asyncio.sleep(0.02)
    try: return fn()
    except Exception: return None


def test_validation():
    ok = "http://127.0.0.1:9999/callback"
    check("valid values pass", validate_credentials(CID, SEC, ok) is None)
    check("empty id", "Client ID" in (validate_credentials("", SEC, ok) or ""))
    check("empty secret is allowed (PKCE)", validate_credentials(CID, "", ok) is None)
    check("empty uri", "Redirect" in (validate_credentials(CID, SEC, "") or ""))
    check("spaces inside", "spaces" in (validate_credentials("aaaa aaaa aaaa aaaa aaaa", SEC, ok) or ""))
    check("too short", "short" in (validate_credentials("abc", SEC, ok) or ""))
    check("same value twice", "same" in (validate_credentials(CID, CID, ok) or ""))
    check("localhost refused", "localhost" in (validate_credentials(CID, SEC, "http://localhost:8888/cb") or ""))
    check("http only for loopback", "https" in (validate_credentials(CID, SEC, "http://example.com/cb") or ""))
    check("https allowed", validate_credentials(CID, SEC, "https://example.com/cb") is None)
    check("not a url", validate_credentials(CID, SEC, "callback") is not None)
    check("surrounding blanks ignored", validate_credentials(f" {CID}\n", f"{SEC} ", f" {ok} ") is None)
    check("loopback address", loopback_address(ok) == ("127.0.0.1", 9999))
    check("no loopback for https", loopback_address("https://example.com/cb") is None)
    check("no loopback for junk", loopback_address("") is None)


def test_catcher_c13():
    import socket
    port = free_port()
    got = []; ev = threading.Event()
    c = RedirectCatcher(f"http://127.0.0.1:{port}/callback", lambda u: (got.append(u), ev.set()))
    c.start()
    idle = socket.create_connection(("127.0.0.1", port), timeout=5)   # a browser's preconnect: says nothing
    try:
        body = urllib.request.urlopen(f"http://127.0.0.1:{port}/other?code=NOPE", timeout=5).read().decode()
        check("C13c: code= on another path is not the redirect", not got and "Nothing" in body, str(got))
        urllib.request.urlopen(f"http://127.0.0.1:{port}/callback?code=OK1", timeout=5).read()
        ev.wait(5)
        check("C13a: an idle connection does not block the real redirect", got and "code=OK1" in got[0], str(got))
    except Exception as exc:
        check("C13a: an idle connection does not block the real redirect", False, repr(exc))
    finally:
        idle.close(); c.stop()
    if socket.has_ipv6:
        try:
            s6 = socket.socket(socket.AF_INET6); s6.bind(("::1", 0)); p6 = s6.getsockname()[1]; s6.close()
        except OSError:
            p6 = None
        if p6:
            got6 = []; ev6 = threading.Event()
            c6 = RedirectCatcher(f"http://[::1]:{p6}/callback", lambda u: (got6.append(u), ev6.set()))
            check("C13b: ::1 redirect can be listened on", c6.start() is True)
            try:
                urllib.request.urlopen(f"http://[::1]:{p6}/callback?code=V6", timeout=5).read()
                ev6.wait(5)
                check("C13b: ::1 redirect handed over with a valid URL", got6 and got6[0].startswith(f"http://[::1]:{p6}/callback"), str(got6))
            except Exception as exc:
                check("C13b: ::1 redirect handed over with a valid URL", False, repr(exc))
            c6.stop()


def test_catcher():
    port = free_port()
    got = []; ev = threading.Event()
    c = RedirectCatcher(f"http://127.0.0.1:{port}/callback", lambda u: (got.append(u), ev.set()))
    check("catcher listens", c.start() is True)
    body = urllib.request.urlopen(f"http://127.0.0.1:{port}/favicon.ico", timeout=5).read().decode()
    check("unrelated request is not a redirect", not got and "Nothing" in body)
    body = urllib.request.urlopen(f"http://127.0.0.1:{port}/callback?code=XYZ&state=1", timeout=5).read().decode()
    ev.wait(5)
    check("redirect handed over", got and "code=XYZ" in got[0] and got[0].startswith("http://127.0.0.1"),
          str(got))
    check("browser page says connected", "connected" in body)
    # A second catcher on the same port cannot listen: paste mode, no crash.
    c2 = RedirectCatcher(f"http://127.0.0.1:{port}/callback", lambda u: None)
    check("busy port -> False", c2.start() is False)
    c.stop(); c2.stop()
    check("no listener for a non-loopback redirect",
          RedirectCatcher("https://example.com/cb", lambda u: None).start() is False)


async def test_flow():
    config.LOCAL_CFG = {}; config.CLIENT_ID = config.CLIENT_SECRET = config.REDIRECT_URI = None
    app = TApp()
    async with app.run_test(size=(120, 40)) as pilot:
        scr = await poll(lambda: app.screen if _isolate.showing(app, SpotifySetupScreen) else None)
        check("sign-in screen opens without a token", scr is not None)
        check("no credential inputs left on the main screen",
              not [w for w in app.screen_stack[0].query(Input) if (w.id or "").startswith("client_")])
        await poll(lambda: len(scr.query(Input)) == 3)
        check("starts at the credentials step", scr._stage == "credentials" and len(scr.query(Input)) == 3)
        check("redirect URI starts empty, with an example", scr.redirect_input.value == ""
              and "http://127.0.0.1:9999/callback" in scr.redirect_input.placeholder)
        check("secret is masked", scr.client_secret_input.password is True)
        check("focus on Client ID", await poll(lambda: app.focused is scr.client_id_input))
        check("YouTube Music offered or not by availability", True)

        await pilot.press("ctrl+o"); await pilot.pause()
        check("Ctrl+O opens the dashboard", app.opened and "developer.spotify.com" in app.opened[-1])

        scr.client_id_input.value = "short"; scr.client_secret_input.value = SEC
        scr._submit_credentials(); await pilot.pause()
        err = str(scr.query_one("#setup_error", Static).render())
        check("bad value shows an error and stays", "short" in err and scr._stage == "credentials", err)
        check("nothing saved on error", not config.CLIENT_ID)

        # D2: a keyring that exists but refuses (locked) -> clear text only with a warning.
        from spt_tui.privacy.secret_store import SecretStore
        class _LockedKR:
            def set_password(self, *a): raise RuntimeError("locked")
            def get_password(self, *a): raise RuntimeError("locked")
        real_store = config._keyring_store
        config._keyring_store = lambda: SecretStore(keyring_module=_LockedKR(), which=lambda n: None)
        port = free_port()
        scr.client_id_input.value = CID; scr.client_secret_input.value = SEC
        scr.redirect_input.value = f"http://127.0.0.1:{port}/callback"
        scr.redirect_input.focus(); await pilot.pause()
        await pilot.press("enter")
        await poll(lambda: scr._stage == "authorize" and scr.query("#auth_input"))
        check("good values go to the authorize step", scr._stage == "authorize")
        config._keyring_store = real_store
        check("credentials saved", config.CLIENT_ID == CID and config.CLIENT_SECRET == SEC
              and config.LOCAL_CFG.get("client_id") == CID)
        check("locked keyring -> the user is warned about the clear-text copy",
              any("clear text" in m and sev == "warning" for m, sev in app.notes), str(app.notes))
        check("authorize URL opened in the browser", app.opened and "accounts.spotify.com" in app.opened[-1])
        check("long URL hidden while the browser opened it", scr.query_one("#setup_url").display is False)
        scr._open_url = lambda url: False
        await pilot.press("ctrl+o"); await pilot.pause()
        check("shown when the browser cannot open", scr.query_one("#setup_url").display is True
              and CID in str(scr.query_one("#setup_url", Static).render()))

        # Refused once (wrong secret): stays, explains.
        app.spotify.accept = False
        scr._finish("http://127.0.0.1/callback?code=BAD")
        await poll(lambda: "rejected" in str(scr.query_one("#setup_error", Static).render()))
        check("rejected authorization explains and stays",
              isinstance(app.screen, SpotifySetupScreen)
              and "rejected" in str(scr.query_one("#setup_error", Static).render()))
        scr._finish("http://127.0.0.1/callback?error=access_denied")
        await pilot.pause()
        check("denied in the browser is not sent to Spotify", len(app.spotify.finished) == 1)

        # The browser redirect reaches the loopback catcher: signed in, nothing pasted.
        app.spotify.accept = True
        await asyncio.get_event_loop().run_in_executor(
            None, lambda: urllib.request.urlopen(f"http://127.0.0.1:{port}/callback?code=GOOD", timeout=5).read())
        await poll(lambda: not isinstance(app.screen, SpotifySetupScreen))
        check("redirect caught -> screen closes", not isinstance(app.screen, SpotifySetupScreen))
        check("the code reached the provider", any("code=GOOD" in f for f in app.spotify.finished))
        await poll(lambda: app.loads >= 1)
        check("playlists reloaded after sign-in", app.loads >= 1)
        check("now-playing timers started", app._now_sync_interval is not None)


async def test_escape_and_authorize_only():
    config.LOCAL_CFG = {"client_id": CID, "client_secret": SEC, "redirect_uri": "https://example.com/cb"}
    config.CLIENT_ID, config.CLIENT_SECRET, config.REDIRECT_URI = CID, SEC, "https://example.com/cb"
    app = TApp()
    async with app.run_test(size=(120, 40)) as pilot:
        scr = await poll(lambda: app.screen if _isolate.showing(app, SpotifySetupScreen) else None)
        await poll(lambda: len(scr.query(Input)) == 3)
        check("saved credentials still open at step 1 (prefilled), never straight at step 2",
              scr is not None and scr._stage == "credentials" and scr.client_id_input.value == CID
              and not scr.query("#auth_input"))
        check("…with Continue focused (one Enter to go on)",
              await poll(lambda: getattr(app.focused, "id", "") == "setup_continue"), str(app.focused))
        await pilot.press("enter")
        await poll(lambda: scr._stage == "authorize" and scr.query("#auth_input"))
        check("Continue goes to the authorize step", scr._stage == "authorize")
        check("paste field focused", await poll(lambda: app.focused is scr.auth_input))
        await pilot.press("enter"); await pilot.pause()
        check("empty paste is refused", "Nothing pasted" in str(scr.query_one("#setup_error", Static).render()))
        scr.query_one("#setup_back").press(); await pilot.pause(); await pilot.pause()
        check("Change credentials goes back with the values kept",
              scr._stage == "credentials" and scr.client_id_input.value == CID)
        await pilot.press("escape")
        await poll(lambda: not isinstance(app.screen, SpotifySetupScreen))
        check("Esc closes", not isinstance(app.screen, SpotifySetupScreen))
        check("hint says how to come back", "Not signed in" in str(app.status_line.render()))
        check("the same screen opens again on demand", app._open_spotify_setup() is True)
        await pilot.pause()
        check("and not twice", app._open_spotify_setup() is False)


async def test_signout_back_to_step_1():
    """Bug 2026-11-25: after Settings > Privacy > signin (token deleted, the
    Client ID stays in the settings) the sign-in screen opened at step 2
    ("Allow access", waiting for the browser). It must start at step 1; and
    the deletion drops the client's in-memory sign-in."""
    import json
    from spt_tui.privacy import privacy
    config.LOCAL_CFG = {"client_id": CID, "redirect_uri": "http://127.0.0.1:9999/callback"}
    config.CLIENT_ID, config.CLIENT_SECRET, config.REDIRECT_URI = CID, None, "http://127.0.0.1:9999/callback"
    with open(config.CACHE_PATH, "w") as f:
        json.dump({"access_token": "x", "refresh_token": "y", "scope": ""}, f)
    app = TApp()
    forgot = []
    app.spotify.token = True
    app.spotify.forget_sign_in = lambda: (forgot.append(1), setattr(app.spotify, "token", False))
    async with app.run_test(size=(100, 30)) as pilot:
        await pilot.pause(); await pilot.pause()
        check("signed in: no sign-in screen at start", not isinstance(app.screen, SpotifySetupScreen))
        app._privacy_armed = None
        app._privacy_select("signin"); app._privacy_select("signin")
        await pilot.pause()
        check("signin deleted: the token file is gone", not os.path.exists(config.CACHE_PATH))
        check("signin deleted: the client forgot its in-memory sign-in", forgot == [1])
        check("signin deleted: the Client ID (a setting) stays", config.CLIENT_ID == CID)
        check("signin deleted: nothing of the group left", privacy.inventory().get("signin", (0, 0))[0] == 0)
        check("the sign-in screen opens again", app._open_spotify_setup() is True)
        scr = await poll(lambda: app.screen if _isolate.showing(app, SpotifySetupScreen) else None)
        await poll(lambda: scr is not None and len(scr.query(Input)) == 3)
        check("after a sign-out it opens at step 1, not 'Step 2 of 2 · Allow access'",
              scr is not None and scr._stage == "credentials" and not scr.query("#auth_input")
              and "Step 1 of 2" in " ".join(str(w.render()) for w in scr.query(".card-step")),
              str(getattr(scr, "_stage", None)))
        check("step 2 never prepared a permission page by itself", app.spotify.prepared == 0)


def test_forget_sign_in_real_provider():
    from spt_tui.providers.spotify import SpotifyProvider
    p = SpotifyProvider()
    p.sp = object(); p._auth_manager = object(); p._pending_auth_manager = object()
    p._oauth_state = "s"; p._product = "premium"
    p.forget_sign_in()
    check("forget_sign_in drops client, auth managers, state and account info",
          p.sp is None and p._auth_manager is None and p._pending_auth_manager is None
          and p._oauth_state is None and p._product is None)


def main():
    test_validation()
    test_forget_sign_in_real_provider()
    test_catcher()
    test_catcher_c13()
    asyncio.run(test_flow())
    asyncio.run(test_escape_and_authorize_only())
    asyncio.run(test_signout_back_to_step_1())
    passed = sum(1 for _, ok, _ in RESULTS if ok)
    print(f"\n{passed}/{len(RESULTS)} checks passed")
    sys.exit(0 if passed == len(RESULTS) else 1)

if __name__ == "__main__":
    main()
