"""Third-party tools need the user's acceptance (2026-12-02, spt_tui/privacy/consent.py).

spt-tui does not ship ytmusicapi / yt-dlp / librespot and never uses them before the user accepts a
card that says they are responsible for following the service's terms:
  * consent.accepted / accept / revoke, the notice version and SPT_CONSENT;
  * the last line of defence in the core: YouTube Music (search and playback), saving YouTube audio,
    librespot (is_available) and the Spotify radio fallback refuse to run without it;
  * the card (same look as the others): Cancel is focused, Esc cancels, «I accept» records it and runs
    what was asked; switching to YouTube Music (P), the local Spotify device and downloads ask first;
  * Settings › Third-party tools lists them and turns one off again.

Run standalone:  python tests/test_consent.py
"""
import _isolate  # noqa: F401  (private data dir; before any spt_tui import)
import os, sys, asyncio, json, time

os.environ.pop("SPT_CONSENT", None)          # this suite checks the real behaviour
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from textual.widgets import Button, Static

from spt_tui import config
from spt_tui.privacy import consent
from spt_tui.app import SptPy
from spt_tui.app.consent_card import ConsentScreen
from spt_tui.providers.base import Capabilities, ProviderError, ProviderUnsupported

RESULTS = []


def check(name, cond, detail=""):
    RESULTS.append((name, bool(cond), detail))
    print(("PASS" if cond else "FAIL"), "-", name, (("  :: " + detail) if detail and not cond else ""))


def on_disk() -> dict:
    try:
        with open(config.CONFIG_PATH, encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return {}


def reset():
    config.LOCAL_CFG = {}
    config.save_local_config({})
    consent.accept(consent.SPOTIFY_TERMS)     # its own card at start is not what this suite checks


def test_module():
    reset()
    check("nothing accepted on a new install", consent.accepted_list() == [])
    check("every tool has a notice with the responsibility line",
          all(consent.notice(k) and "responsible" in consent.notice(k)["responsible"] for k in consent.COMPONENTS))
    check("accept writes spt_config.json", consent.accept(consent.YTMUSIC)
          and on_disk().get("consent", {}).get("ytmusic", {}).get("v") == consent.TERMS_VERSION, repr(on_disk()))
    check("accepted after accept", consent.accepted(consent.YTMUSIC) and not consent.accepted(consent.LIBRESPOT))
    consent.TERMS_VERSION += 1
    try:
        check("a new version of the notice asks again", not consent.accepted(consent.YTMUSIC))
    finally:
        consent.TERMS_VERSION -= 1
    check("revoke", consent.revoke(consent.YTMUSIC) and not consent.accepted(consent.YTMUSIC)
          and "ytmusic" not in on_disk().get("consent", {}))
    os.environ["SPT_CONSENT"] = "librespot"
    try:
        check("SPT_CONSENT=librespot counts for librespot only",
              consent.accepted(consent.LIBRESPOT) and not consent.accepted(consent.YTMUSIC))
        os.environ["SPT_CONSENT"] = "all"
        check("SPT_CONSENT=all counts for everything", all(consent.accepted(k) for k in consent.COMPONENTS))
    finally:
        os.environ.pop("SPT_CONSENT", None)
    try:
        consent.require(consent.YOUTUBE_DOWNLOADS); ok = False
    except consent.ConsentRequired as e:
        ok = e.key == consent.YOUTUBE_DOWNLOADS and "Downloads from YouTube" in str(e)
    check("require raises ConsentRequired with the tool's name", ok)
    config.LOCAL_CFG = {"consent": "garbage"}
    check("a broken consent entry counts as not accepted", not consent.accepted(consent.YTMUSIC))
    reset()


def test_core_guards():
    reset()
    from spt_tui.providers.ytmusic import YTMusicProvider

    class Player:
        def unavailable_reason(self): return None

    class Mod:
        made = 0
        class YTMusic:
            def __init__(self):
                Mod.made += 1
    p = YTMusicProvider(module_loader=lambda: Mod, player=Player(), stream_resolver=None, offline=None,
                        which=lambda n: "/usr/bin/" + n)
    try:
        p._yt(); ok = False
    except ProviderError as e:
        ok = "YouTube Music" in str(e)
    check("YouTube Music: no ytmusicapi call before its notice", ok and Mod.made == 0)
    reason = p.playback_unavailable_reason()
    check("YouTube Music: playback refused with the reason", bool(reason) and "accept" in reason, repr(reason))
    got = []
    p2 = YTMusicProvider(module_loader=lambda: Mod, player=Player(), stream_resolver=None, offline=None,
                         downloader=lambda url, base: got.append(url) or base)
    try:
        p2._download_file({"id": "abc"}, "/tmp/x"); ok = False
    except ProviderError as e:
        ok = "Downloads from YouTube" in str(e)
    check("saving YouTube audio refused before its notice (no download made)", ok and not got)
    consent.accept(consent.YTMUSIC)
    p._yt()
    check("YouTube Music works once accepted", Mod.made == 1)
    consent.accept(consent.YOUTUBE_DOWNLOADS)
    p2._download_file({"id": "abc"}, "/tmp/x")
    check("downloads work once accepted", len(got) == 1)

    from spt_tui.playback.local_player import LocalPlayer
    lp = LocalPlayer.__new__(LocalPlayer)
    lp._enabled = True
    lp.binary_path = lambda: "/usr/bin/librespot"
    check("librespot: installed but not available before its notice", lp.is_installed() and not lp.is_available())
    consent.accept(consent.LIBRESPOT)
    check("librespot: available once accepted", lp.is_available())

    # The Spotify radio never uses YouTube Music any more (tests/test_spotify_radio.py).
    reset()


def test_frozen_tool_install():
    """The Windows build fetches ytmusicapi itself: PyPI's wheel, checked against PyPI's SHA-256."""
    import hashlib, io, zipfile
    from spt_tui.youtube import ytdlp_update as yu

    def wheel(files):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as zf:
            for name, text in files.items():
                zf.writestr(name, text)
        return buf.getvalue()

    def pypi(data, digest=None):
        meta = {"info": {"version": "9.9"}, "urls": [
            {"packagetype": "sdist", "filename": "ytmusicapi-9.9.tar.gz", "url": "x://sdist", "digests": {}},
            {"packagetype": "bdist_wheel", "filename": "ytmusicapi-9.9-py3-none-any.whl", "url": "x://whl",
             "digests": {"sha256": digest or hashlib.sha256(data).hexdigest()}}]}
        return lambda url: json.dumps(meta).encode() if "pypi.org" in url else data

    good = wheel({"ytmusicapi/__init__.py": "MARK = 'frozen-test'\n", "ytmusicapi-9.9.dist-info/METADATA": "x"})
    ver = yu._install_wheel_frozen("ytmusicapi", pypi(good))
    dest = yu.python_tools_dir()
    check("wheel unpacked into <data>/tools/python", ver == "9.9"
          and os.path.isfile(os.path.join(dest, "ytmusicapi", "__init__.py")), dest)
    try:
        yu._install_wheel_frozen("ytmusicapi", pypi(good, digest="0" * 64)); ok = False
    except RuntimeError:
        ok = True
    check("a wheel whose SHA-256 does not match PyPI's is refused", ok)
    bad = wheel({"../evil.py": "x", "ytmusicapi/__init__.py": ""})
    try:
        yu._install_wheel_frozen("ytmusicapi", pypi(bad)); ok = False
    except RuntimeError:
        ok = True
    check("a wheel with a path outside its folder is refused",
          ok and not os.path.exists(os.path.join(os.path.dirname(dest), "evil.py")))


URL = "https://accounts.spotify.com/authorize?response_type=code&client_id=x&state=y"


def fake_librespot(tmp):
    """A LocalPlayer with an injected popen / browser opener (no real librespot, no browser)."""
    import threading
    from spt_tui.playback.local_player import LocalPlayer
    exe = os.path.join(tmp, "librespot-bin")
    open(exe, "w").close()
    os.environ["SPT_LIBRESPOT_PATH"] = exe
    os.environ["SPT_LOCAL_PLAYER"] = "1"
    spawned, opened = [], []

    class Out:
        def __init__(self):
            self.lines = [f"Browse to: {URL}\n"]
            self.closed = threading.Event()
        def readline(self):
            if self.lines:
                return self.lines.pop(0)
            self.closed.wait(2)
            return ""

    class Proc:
        def __init__(self):
            self.stdout, self.returncode = Out(), None
        def poll(self): return self.returncode
        def terminate(self): self.returncode = -15; self.stdout.closed.set()
        def kill(self): self.terminate()
        def wait(self, timeout=None): return self.returncode

    def popen(argv, **kw):
        spawned.append(argv)
        return Proc()
    t = [0.0]

    def sleep(sec):
        t[0] += sec
        time.sleep(0.001)
    lp = LocalPlayer(object(), cache_dir=tmp, popen=popen, open_url=lambda u: opened.append(u) or True,
                     now=lambda: t[0], sleep=sleep)
    lp.OAUTH_WAIT_SECONDS = 2.0
    return lp, spawned, opened


def test_librespot_no_signin_page():
    """The first time the local device is chosen the notice comes first; until it is accepted
    librespot is not started and its sign-in page never opens (2026-12-02)."""
    import tempfile
    reset()
    lp, spawned, opened = fake_librespot(tempfile.mkdtemp(prefix="lp_consent_"))
    check("librespot not accepted: start() spawns nothing", lp.start() is False and not spawned)
    check("…authenticate() spawns nothing and opens no sign-in page", lp.authenticate() is False
          and not spawned and not opened)
    check("…the reason says why", "librespot" in (lp.last_error or ""), repr(lp.last_error))
    lp._announce_url(URL)
    check("…even a sign-in URL handed over is not opened", not opened)
    check("…start_and_activate does nothing either", lp.start_and_activate() is None and not spawned and not opened)
    consent.accept(consent.LIBRESPOT)
    lp.authenticate()
    check("accepted: librespot starts its sign-in and the page opens once", len(spawned) == 1 and opened == [URL],
          f"{spawned} {opened}")
    lp.stop()
    reset()


class Fake:
    name = "spotify"
    display_name = "Spotify"
    def __init__(self):
        self.capabilities = Capabilities(can_podcasts=False, can_download=True)
        self.offline = None
    def has_cached_token(self): return True
    def user_playlists(self, limit=50, offset=0): return {"items": [], "next": None, "total": 0}
    def get_playback(self): return {}
    def recently_played(self, limit=50): return {"items": []}
    def ensure(self): return self
    def fmt_duration(self, ms): return "0:00"
    def devices(self): return []


class TApp(SptPy):
    def __init__(self):
        super().__init__()
        self.spotify = Fake()
        self.switched = []
        self.started_local = []

    def _switch_provider_worker(self, canon):
        self.switched.append(canon)
        self._switching_provider = False

    def _activate_local_player(self):
        self.started_local.append(True)


async def wait(pilot, fn, timeout=3.0):
    end = time.time() + timeout
    while time.time() < end:
        await pilot.pause()
        try:
            if fn():
                return True
        except Exception:
            pass
    return False


async def test_ui():
    reset()
    app = TApp()
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.pause()
        # P › ytmusic: the notice first
        app.switch_provider("ytmusic")
        ok = await wait(pilot, lambda: _isolate.showing(app, ConsentScreen))
        check("switching to YouTube Music shows the notice first", ok and app.switched == [])
        scr = app.screen
        check("the card looks like the others: title, step, warning, keys line",
              scr.query_one(".card").border_title == "Turn on YouTube Music?"
              and scr.query(".card-step") and scr.query(".card-warn") and scr.query(".card-keys"))
        check("the safe answer, Cancel, is focused", getattr(app.focused, "id", "") == "cs_cancel", repr(app.focused))
        await pilot.press("escape")
        ok = await wait(pilot, lambda: not isinstance(app.screen, ConsentScreen))
        check("Esc cancels: nothing switched, nothing saved", ok and app.switched == []
              and not consent.accepted(consent.YTMUSIC))
        app.switch_provider("ytmusic")
        await wait(pilot, lambda: _isolate.showing(app, ConsentScreen))
        app.screen.query_one("#cs_accept", Button).press()
        ok = await wait(pilot, lambda: app.switched == ["ytmusic"])
        check("«I accept» records it and the switch runs", ok and consent.accepted(consent.YTMUSIC)
              and on_disk().get("consent", {}).get("ytmusic"), repr(app.switched))
        app.switch_provider("ytmusic")
        await wait(pilot, lambda: app.switched == ["ytmusic", "ytmusic"])
        check("accepted once: no card the next time", app.switched == ["ytmusic", "ytmusic"]
              and not isinstance(app.screen, ConsentScreen))

        # Devices › local player (start), Cancel: no librespot, no sign-in page (real LocalPlayer, fake popen)
        import tempfile
        from spt_tui.app.device_select import LOCAL_START_SENTINEL
        real_lp, spawned, opened = fake_librespot(tempfile.mkdtemp(prefix="lp_ui_"))
        app.local_player = real_lp
        app._last_device_select = None
        app._select_device(LOCAL_START_SENTINEL)
        ok = await wait(pilot, lambda: _isolate.showing(app, ConsentScreen) and app.screen.key == "librespot")
        check("first time on the local device: the librespot notice comes first", ok and not spawned and not opened)
        await pilot.press("escape")
        await wait(pilot, lambda: not isinstance(app.screen, ConsentScreen))
        await asyncio.sleep(0.3)
        check("Cancel: librespot not started, no sign-in page opened", not spawned and not opened
              and not consent.accepted(consent.LIBRESPOT) and not app.started_local)

        # Devices › local player (start): asks first
        from spt_tui.app.device_select import LOCAL_START_SENTINEL
        app.local_player = type("LP", (), {"is_running": lambda self: False})()
        app._last_device_select = None
        app._select_device(LOCAL_START_SENTINEL)
        ok = await wait(pilot, lambda: _isolate.showing(app, ConsentScreen) and app.screen.key == "librespot")
        check("choosing the local Spotify device asks first (librespot)", ok and not app.started_local)
        app.screen.query_one("#cs_accept", Button).press()
        ok = await wait(pilot, lambda: app.started_local == [True], timeout=4)
        check("…and starts it after «I accept»", ok)

        # Settings › Third-party tools
        w = app._third_party_settings_widgets()
        opts = [str(o.prompt) for o in app._third_party_options()]
        check("Settings lists the seven tools / integrations with their state",
              len(opts) == 7 and sum("● on" in o for o in opts) == 2 and sum("○ off" in o for o in opts) == 5
              and any("Browser cookies for YouTube" in o for o in opts)
              and any("Last.fm" in o for o in opts) and any("Send to Navidrome" in o for o in opts), repr(opts))
        app._third_party_select("librespot")
        check("turning one off revokes it", not consent.accepted(consent.LIBRESPOT))
        app._third_party_select("youtube_downloads")
        ok = await wait(pilot, lambda: _isolate.showing(app, ConsentScreen) and app.screen.key == "youtube_downloads")
        check("turning one on from Settings shows its notice", ok)
        await pilot.press("escape")
        await wait(pilot, lambda: not isinstance(app.screen, ConsentScreen))
        check("…Esc leaves it off", not consent.accepted(consent.YOUTUBE_DOWNLOADS))

        # Send to Navidrome from YouTube: its own notice, after the YouTube Music and downloads ones.
        consent.accept(consent.YOUTUBE_DOWNLOADS)
        ran = []
        check("import into Navidrome: not started without its own notice",
              app._youtube_consents(lambda: ran.append(1)) is False and not ran)
        ok = await wait(pilot, lambda: _isolate.showing(app, ConsentScreen) and app.screen.key == "youtube_to_server")
        check("…the card «Copy songs from YouTube to your server?» comes up", ok
              and app.screen.query_one(".card").border_title == "Copy songs from YouTube to your server?")
        app.screen.query_one("#cs_accept", Button).press()
        ok = await wait(pilot, lambda: ran == [1])
        check("…and the import starts after «I accept»", ok and consent.accepted(consent.YOUTUBE_TO_SERVER))
        check("…not asked again", app._youtube_consents(lambda: ran.append(2)) is True)

        # Browser cookies for YouTube (2026-12-03): off by default; turning it on always shows its
        # warning card, Cancel is the focused (Enter) answer, and only «I understand» turns it on.
        from spt_tui.youtube import ytdlp_opts
        check("browser cookies: off by default", not ytdlp_opts.cookies_enabled() and ytdlp_opts.cookie_opts() is None)
        app._third_party_select("youtube_cookies")
        ok = await wait(pilot, lambda: _isolate.showing(app, ConsentScreen) and app.screen.key == "youtube_cookies")
        check("…turning it on shows its own warning card", ok)
        if ok:
            txt = " ".join(str(w.render()) for w in app.screen.query(Static))
            check("…the card explains account risk, keyring, privacy and how to turn it off",
                  all(k in txt for k in ("secondary account", "keyring", "never saves, copies or logs",
                                         "other site", "stop working", "turn it off at any time")), txt[:300])
            check("…Cancel is focused (an accidental Enter cancels)", app.screen.focused is not None
                  and app.screen.focused.id == "cs_cancel")
            await pilot.press("enter")
            await wait(pilot, lambda: not isinstance(app.screen, ConsentScreen))
            check("…Enter on the card leaves it off", not ytdlp_opts.cookies_enabled()
                  and not consent.accepted(consent.YOUTUBE_COOKIES))
        app._third_party_select("youtube_cookies")
        ok = await wait(pilot, lambda: _isolate.showing(app, ConsentScreen) and app.screen.key == "youtube_cookies")
        if ok:
            app.screen.query_one("#cs_accept", Button).press()
        ok = await wait(pilot, lambda: ytdlp_opts.cookies_enabled())
        check("…«I understand the risks» turns it on and records the notice",
              ok and consent.accepted(consent.YOUTUBE_COOKIES))
        check("…but nothing is used until a browser or cookies.txt is chosen", ytdlp_opts.cookie_opts() is None)
        # «YouTube cookies from» is a list of the detected profiles (2026-12-03): fake home folder.
        from spt_tui.youtube import browser_profiles
        bhome = tempfile.mkdtemp(prefix="spt_consent_browsers_")
        for rel in (".config/zen/aaa.Default (release)/cookies.sqlite", ".config/zen/bbb.Work/cookies.sqlite"):
            os.makedirs(os.path.dirname(os.path.join(bhome, rel)), exist_ok=True)
            open(os.path.join(bhome, rel), "w").close()
        with open(os.path.join(bhome, ".config/zen/installs.ini"), "w") as fh:
            fh.write("[X]\nDefault=aaa.Default (release)\n")
        real_detect = browser_profiles.detect
        browser_profiles.detect = lambda home=None, system=None: real_detect(home=bhome, system="linux")
        try:
            app._third_party_settings_widgets()
            ids = [app.yt_cookies_select.get_option_at_index(i).id for i in range(app.yt_cookies_select.option_count)]
            texts = [str(app.yt_cookies_select.get_option_at_index(i).prompt) for i in range(len(ids))]
            check("…the list: detected profiles (default first), cookies.txt, None",
                  ids == ["p0", "p1", "file", "none"] and "Zen — Default (release)" in texts[0]
                  and "(default)" in texts[0] and "Work" in texts[1], repr(texts))
            check("…the cookies.txt box only shows for that option",
                  not any(w.display for w in app._yt_cookies_file_widgets))
            app._set_youtube_cookies_source(os.path.join(bhome, "nope.txt"))
            check("…a cookies.txt that does not exist is refused", ytdlp_opts.cookie_source() is None)
            # cookies are on: choosing a profile shows the card again, naming that profile
            app._yt_cookies_choose("p0")
            ok = await wait(pilot, lambda: _isolate.showing(app, ConsentScreen))
            txt = " ".join(str(w.render()) for w in app.screen.query(Static)) if ok else ""
            check("…choosing a profile with the cookies on asks again, naming it",
                  ok and "Cookies from:" in txt and "Zen — Default (release)" in txt and bhome not in txt, txt[:300])
            if ok:
                await pilot.press("escape")
                await wait(pilot, lambda: not isinstance(app.screen, ConsentScreen))
            check("…Cancel keeps what was set (nothing)", ytdlp_opts.cookie_source() is None)
            app._yt_cookies_choose("p0")
            ok = await wait(pilot, lambda: _isolate.showing(app, ConsentScreen))
            if ok:
                app.screen.query_one("#cs_accept", Button).press()
            zen_path = os.path.realpath(os.path.join(bhome, ".config/zen/aaa.Default (release)"))
            ok = await wait(pilot, lambda: ytdlp_opts.cookie_opts() is not None)
            check("…«I understand» saves engine + profile path; yt-dlp gets the path",
                  ok and ytdlp_opts.cookie_opts() == {"cookiesfrombrowser": ("firefox", zen_path, None, None)}
                  and config.LOCAL_CFG["youtube_cookies"].get("label") == "Zen — Default (release)",
                  repr(config.LOCAL_CFG.get("youtube_cookies")))
            check("…and the list marks it", "●" in str(app.yt_cookies_select.get_option_at_index(0).prompt))
            app._yt_cookies_choose("p1")
            ok = await wait(pilot, lambda: _isolate.showing(app, ConsentScreen))
            txt = " ".join(str(w.render()) for w in app.screen.query(Static)) if ok else ""
            check("…switching to another profile asks again", ok and "Zen — Work" in txt)
            if ok:
                await pilot.press("enter")          # Cancel is focused
                await wait(pilot, lambda: not isinstance(app.screen, ConsentScreen))
            check("…Cancel keeps the previous profile", ytdlp_opts.cookie_opts() ==
                  {"cookiesfrombrowser": ("firefox", zen_path, None, None)})
            app._yt_cookies_choose("p0")
            await asyncio.sleep(0.2)
            check("…the same profile again: no card", not isinstance(app.screen, ConsentScreen))
            # nothing detected: said plainly, only cookies.txt / None to pick
            os.remove(os.path.join(zen_path, "cookies.sqlite"))     # the chosen profile is gone
            empty = tempfile.mkdtemp(prefix="spt_consent_nobrowser_")
            browser_profiles.detect = lambda home=None, system=None: real_detect(home=empty, system="linux")
            app._yt_cookies_refresh()
            ids = [app.yt_cookies_select.get_option_at_index(i).id for i in range(app.yt_cookies_select.option_count)]
            texts = " ".join(str(app.yt_cookies_select.get_option_at_index(i).prompt) for i in range(len(ids)))
            check("…no browser found: said so; the old choice stays shown as not found",
                  "none_found" in ids and "No browser with cookies found" in texts and "saved" in ids
                  and "not found any more" in texts and ids[-2:] == ["file", "none"], repr(ids))
            app._yt_cookies_choose("none")
            check("…«None» clears it", ytdlp_opts.cookie_source() is None)
            config.LOCAL_CFG["youtube_cookies"] = {"enabled": True, "browser": "firefox"}
        finally:
            browser_profiles.detect = real_detect
        app._third_party_select("youtube_cookies")
        check("…turning it off forgets the notice too", not ytdlp_opts.cookies_enabled()
              and not consent.accepted(consent.YOUTUBE_COOKIES) and ytdlp_opts.cookie_opts() is None)
        app._third_party_select("youtube_cookies")
        ok = await wait(pilot, lambda: _isolate.showing(app, ConsentScreen) and app.screen.key == "youtube_cookies")
        check("…and turning it on again shows the card again", ok)
        if ok:
            await pilot.press("escape")
            await wait(pilot, lambda: not isinstance(app.screen, ConsentScreen))
    reset()


async def test_librespot_path_setting():
    """Settings › Third-party tools › librespot path: Enter saves it, a folder means the program
    inside it, a wrong path is refused, an empty Enter clears it (2026-12-03)."""
    import tempfile, stat
    from textual.widgets import Input, Static
    from spt_tui.playback.local_player import LocalPlayer
    reset()
    config.LOCAL_CFG.pop("librespot_path", None)
    os.environ.pop("SPT_LIBRESPOT_PATH", None)
    tmp = tempfile.mkdtemp()
    exe = os.path.join(tmp, "librespot.exe" if os.name == "nt" else "librespot")
    with open(exe, "w") as fh:
        fh.write("#!/bin/sh\n")
    os.chmod(exe, os.stat(exe).st_mode | stat.S_IXUSR)
    app = TApp()
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.pause()
        app.local_player = LocalPlayer(app.spotify, cache_dir=os.path.join(tmp, "cache"))
        lp = app.local_player
        widgets = app._third_party_settings_widgets()
        await app.screen.mount(*widgets)
        box = app.librespot_path_input
        check("Settings › Third-party tools has the librespot path box",
              isinstance(box, Input) and box in app.screen.query(Input))

        async def submit(text):
            box.focus()
            box.value = text
            await pilot.press("enter")
            await pilot.pause()

        await submit(os.path.join(tmp, "nope"))
        check("a path with no librespot is refused and not saved", "librespot_path" not in config.LOCAL_CFG
              and "librespot_path" not in on_disk())
        await submit(tmp)
        check("a folder means the librespot program inside it, saved to spt_config.json",
              config.LOCAL_CFG.get("librespot_path") == exe and on_disk().get("librespot_path") == exe,
              repr(config.LOCAL_CFG.get("librespot_path")))
        check("…the box empties and shows it", box.value == "" and box.placeholder == exe)
        if True:
            check("…the local player uses it from now on", lp.binary_path() == exe, repr(lp.binary_path()))
            status = str(app.librespot_where_status.render())
            check("…the line under it says where librespot is", exe in status or "found" in status, status)
        if os.name != "nt":
            os.chmod(exe, 0o644)
            config.LOCAL_CFG.pop("librespot_path", None)
            await submit(exe)
            check("a file that cannot be run is refused", "librespot_path" not in config.LOCAL_CFG)
            os.chmod(exe, 0o755)
            await submit(exe)
        await submit("")
        check("an empty Enter clears it: found on its own again", "librespot_path" not in config.LOCAL_CFG
              and "librespot_path" not in on_disk() and (lp is None or lp._path_override is None))
        os.environ["SPT_LIBRESPOT_PATH"] = "/somewhere/else/librespot"
        try:
            if lp is not None:
                lp._path_override = "/somewhere/else/librespot"
            await submit(exe)
            check("with SPT_LIBRESPOT_PATH set it is saved but the environment still wins",
                  config.LOCAL_CFG.get("librespot_path") == exe
                  and (lp is None or lp._path_override == "/somewhere/else/librespot"))
        finally:
            os.environ.pop("SPT_LIBRESPOT_PATH", None)
            config.LOCAL_CFG.pop("librespot_path", None)
    reset()


def main():
    for fn in (test_module, test_core_guards, test_frozen_tool_install, test_librespot_no_signin_page):
        try:
            fn()
        except Exception:
            import traceback
            check(fn.__name__ + " (crashed)", False, traceback.format_exc(limit=5))
    try:
        asyncio.run(test_ui())
    except Exception:
        import traceback
        check("test_ui (crashed)", False, traceback.format_exc(limit=6))
    try:
        asyncio.run(test_librespot_path_setting())
    except Exception:
        import traceback
        check("test_librespot_path_setting (crashed)", False, traceback.format_exc(limit=6))
    ok = sum(1 for _, c, _ in RESULTS if c)
    print(f"\n{ok}/{len(RESULTS)} checks passed")
    for n, c, d in RESULTS:
        if not c:
            print("  FAIL:", n, "::", d)
    sys.exit(0 if ok == len(RESULTS) else 1)


if __name__ == "__main__":
    main()
