"""Update check end to end, against a local server that imitates the GitHub
releases API (``SPT_UPDATE_API``), and the real card in the running app.

  * the HTTP side: newer release / same / ``v``-prefixed tags, pre-release
    channel (list endpoint, drafts ignored), connection refused, timeout,
    404 (private repo), 403 and 429 (rate limit), non-JSON body: never an
    exception, silence when there is no answer;
  * the 24 h cache (one request a day; an answer from another API root does
    not count), "Skip this version" persisted and a newer one offered again;
  * SPT_UPDATE_API only accepts https, or http on localhost;
  * detect_install resolves symlinks (an editable install made through a
    symlinked folder proposes the real path);
  * the app: the startup check opens the card, and each button does its job
    for pipx / pip, git checkout and the installer.

Run standalone:  python tests/test_update_e2e.py
"""
import _isolate  # noqa: F401  (private data dir; before any spt_tui import)
import asyncio, json, os, socket, sys, tempfile, threading, time, traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from spt_tui import config                       # noqa: E402
from spt_tui.system import update_check as uc  # noqa: E402

RESULTS = []


def check(name, cond, detail=""):
    RESULTS.append((name, bool(cond), detail))
    print(("PASS" if cond else "FAIL"), "-", name, (("  :: " + detail) if detail and not cond else ""))


# ---------------------------------------------------------------- fake GitHub
PAGE = "https://github.com/naarvent/Spotify-TUI/releases/tag/"


class State:
    mode = "ok"            # ok | 404 | 403 | 429 | html | slow
    latest = "v1.1.0"
    pre = None             # e.g. "v1.2.0rc1"
    notes: dict = {}       # tag -> release body, for /releases/tags/<tag> (test_whats_new.py)
    hits = []


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):          # quiet
        pass

    def do_GET(self):                   # noqa: N802
        State.hits.append(self.path)
        if State.mode == "slow":
            time.sleep(1.5)
        if State.mode in ("404", "403", "429"):
            body = json.dumps({"message": "Not Found" if State.mode == "404" else "API rate limit exceeded"})
            self.send_response(int(State.mode))
            if State.mode == "429":
                self.send_header("Retry-After", "60")
            self.end_headers()
            self.wfile.write(body.encode())
            return
        if State.mode == "html":
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"<html>oops</html>")
            return
        if self.path.endswith("/releases/latest"):
            payload = {"tag_name": State.latest, "html_url": PAGE + State.latest, "prerelease": False, "draft": False}
        elif "/releases?" in self.path:
            payload = [{"tag_name": State.latest, "html_url": PAGE + State.latest, "prerelease": False}]
            if State.pre:
                payload.insert(0, {"tag_name": State.pre, "html_url": PAGE + State.pre, "prerelease": True})
            payload.append({"tag_name": "v99.0.0", "draft": True})
        elif "/releases/tags/" in self.path and self.path.rsplit("/", 1)[-1] in State.notes:
            tag = self.path.rsplit("/", 1)[-1]
            payload = {"tag_name": tag, "html_url": PAGE + tag, "body": State.notes[tag], "draft": False}
        else:
            self.send_response(404)
            self.end_headers()
            return
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(json.dumps(payload).encode())


def start_server():
    srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    srv.handle_error = lambda *a: None      # the timeout case leaves a broken pipe: expected
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, f"http://127.0.0.1:{srv.server_address[1]}/repos/naarvent/Spotify-TUI"


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def reset(mode="ok", latest="v1.1.0", pre=None):
    State.mode, State.latest, State.pre = mode, latest, pre
    State.hits = []
    try:
        os.remove(uc._cache_file())
    except OSError:
        pass


# ---------------------------------------------------------------- HTTP side
def test_http(base):
    os.environ[uc.API_ENV] = base
    env = {}
    check("api: SPT_UPDATE_API is used", uc.api_urls()[0] == base + "/releases/latest", str(uc.api_urls()))
    check("api: plain http to another host is refused",
          uc.api_base({uc.API_ENV: "http://example.com/repos/x/y"}) == uc.API_BASE)
    check("api: https to another host is accepted (a mirror)",
          uc.api_base({uc.API_ENV: "https://ghe.example.com/api/v3/repos/x/y/"}) ==
          "https://ghe.example.com/api/v3/repos/x/y")
    check("api: junk falls back to GitHub", uc.api_base({uc.API_ENV: "file:///etc/passwd"}) == uc.API_BASE)

    reset(latest="v1.1.0")
    rel = uc.check(cfg={}, env=env, current="1.0.1")
    check("http: a newer release (tag with v) is offered", rel is not None and rel.version == "1.1.0", str(rel))
    check("http: the release page comes from the answer", rel is not None and rel.url == PAGE + "v1.1.0")
    check("http: asked the latest endpoint", State.hits and State.hits[0].endswith("/releases/latest"), str(State.hits))

    reset(latest="v1.0.1")
    check("http: same version = nothing", uc.check(cfg={}, env=env, current="1.0.1") is None)
    reset(latest="1.0.0")
    check("http: an older tag (no v) = nothing", uc.check(cfg={}, env=env, current="1.0.1") is None)

    reset(latest="v1.1.0", pre="v1.2.0rc1")
    rel = uc.check(cfg={"update_channel": "pre"}, env=env, current="1.0.1")
    check("http: pre channel -> the newest pre-release from the list (drafts ignored)",
          rel is not None and rel.version == "1.2.0rc1" and rel.prerelease, str(rel))
    check("http: pre channel asks the list endpoint", any("/releases?per_page=" in h for h in State.hits), str(State.hits))
    reset(latest="v1.1.0", pre="v1.2.0rc1")
    rel = uc.check(cfg={}, env=env, current="1.0.1")
    check("http: stable channel never offers the pre-release", rel is not None and rel.version == "1.1.0", str(rel))
    reset(latest="v1.1.0", pre="v1.1.0rc1")
    rel = uc.check(cfg={"update_channel": "pre"}, env=env, current="1.0.1")
    check("http: pre channel prefers the final release over its own rc", rel is not None and rel.version == "1.1.0")

    for mode in ("404", "403", "429", "html"):
        reset(mode=mode)
        t0 = time.monotonic()
        try:
            rel = uc.check(cfg={}, env=env, current="1.0.1")
            ok = rel is None
        except Exception as exc:           # noqa: BLE001
            ok, rel = False, exc
        check(f"http: {mode} answer = silence (None, no exception)", ok and time.monotonic() - t0 < 3, str(rel))

    reset(mode="slow")
    slow_fetch = lambda url: uc._http_get(url, timeout=0.3)   # noqa: E731
    t0 = time.monotonic()
    rel = uc.check(cfg={}, env=env, current="1.0.1", fetch=slow_fetch)
    check("http: a timeout = silence, and quick", rel is None and time.monotonic() - t0 < 1.4,
          f"{rel} {time.monotonic() - t0:.2f}s")

    os.environ[uc.API_ENV] = f"http://127.0.0.1:{free_port()}/repos/naarvent/Spotify-TUI"
    reset()
    t0 = time.monotonic()
    rel = uc.check(cfg={}, env=env, current="1.0.1")
    check("http: no server (offline) = silence", rel is None and time.monotonic() - t0 < 3)
    os.environ[uc.API_ENV] = base


def test_cache(base):
    os.environ[uc.API_ENV] = base
    reset(latest="v1.1.0")
    clock = [1_000_000.0]
    now = lambda: clock[0]                  # noqa: E731
    uc.check(cfg={}, env={}, current="1.0.1", now=now)
    clock[0] += 23 * 3600
    rel = uc.check(cfg={}, env={}, current="1.0.1", now=now)
    check("cache: one request within 24 h", len(State.hits) == 1 and rel and rel.version == "1.1.0", str(State.hits))
    State.latest = "v1.2.0"
    clock[0] += 2 * 3600
    rel = uc.check(cfg={}, env={}, current="1.0.1", now=now)
    check("cache: after 24 h it asks again and sees the new one", len(State.hits) == 2 and rel and rel.version == "1.2.0",
          f"{State.hits} {rel}")
    State.mode = "429"
    clock[0] += 25 * 3600
    rel = uc.check(cfg={}, env={}, current="1.0.1", now=now)
    check("cache: rate limited after the TTL -> the last answer", rel is not None and rel.version == "1.2.0")
    with open(uc._cache_file(), encoding="utf-8") as f:
        data = json.load(f)
    check("cache: the simulated API root is stamped in the cache", data.get("stable", {}).get("api") == base, str(data))
    os.environ.pop(uc.API_ENV, None)
    calls = []
    rel = uc.check(cfg={}, env={}, current="1.0.1", now=now,
                   fetch=lambda u: calls.append(u) or json.dumps({"tag_name": "v1.0.1"}).encode())
    check("cache: an answer from another API root is not reused", len(calls) == 1 and rel is None, f"{calls} {rel}")
    os.environ[uc.API_ENV] = base


def test_skip(base):
    os.environ[uc.API_ENV] = base
    reset(latest="v1.1.0")
    config.LOCAL_CFG = {"language": "en"}
    check("skip: offered before", uc.check(env={}, current="1.0.1") is not None)
    uc.ignore_version("1.1.0")
    with open(config.CONFIG_PATH, encoding="utf-8") as f:
        disk = json.load(f)
    check("skip: saved in spt_config.json", disk.get("update_ignored") == "1.1.0", str(disk))
    check("skip: not offered again", uc.check(env={}, current="1.0.1") is None)
    reset(latest="v1.1.1")
    rel = uc.check(env={}, current="1.0.1")
    check("skip: a newer one is offered again", rel is not None and rel.version == "1.1.1", str(rel))
    rel = uc.check(env={}, current="1.0.1", force=True)
    check("skip: 'Check now' (force) still finds it", rel is not None)
    config.LOCAL_CFG = {}


def test_symlink_root():
    tmp = tempfile.mkdtemp(prefix="spt_upd_link_")
    real = os.path.join(tmp, "Programas", "Spotify-TUI")
    os.makedirs(os.path.join(real, ".git"))
    os.makedirs(os.path.join(real, "spt_tui", "system"))
    link = os.path.join(tmp, "Spotify-TUI")
    try:
        os.symlink(real, link, target_is_directory=True)
    except (OSError, NotImplementedError):
        check("install: symlinked checkout (skipped: no symlinks here)", True)
        return
    fake_file = os.path.join(link, "spt_tui", "system", "update_check.py")
    orig = uc.__file__
    try:
        uc.__file__ = fake_file
        root = uc._package_root()
    finally:
        uc.__file__ = orig
    check("install: the package root resolves the symlink", root == os.path.realpath(real), root)
    i = uc.detect_install(frozen=False, root=root)
    check("install: git command uses the real path", i.kind == "git" and os.path.realpath(real) in i.command and link + " " not in i.command,
          i.command)
    i = uc.detect_install(frozen=False, root="/home/u/someone's projects/Spotify-TUI",
                          isdir=lambda p: p.endswith(".git"))
    check("install: a path with an apostrophe is quoted", "\"/home/u/someone's projects/Spotify-TUI\"" in i.command,
          i.command)


# ---------------------------------------------------------------- the app
async def scenario_app(base):
    from spt_tui.app import SptPy
    from spt_tui.app.update_screen import UpdateScreen
    from spt_tui.system import opener
    import test_esc_flows as T

    class App(SptPy):
        def __init__(self):
            super().__init__()
            self.spotify = T.Fake()
            self.notes = []

        def _notify(self, msg, *a, **k):
            self.notes.append(str(msg))

    async def wait_for(pred, secs=6.0):
        t0 = time.monotonic()
        while time.monotonic() - t0 < secs:
            if pred():
                return True
            await asyncio.sleep(0.1)
        return pred()

    os.environ[uc.API_ENV] = base
    os.environ["SPT_UPDATE_CHECK"] = "on"
    real_detect, real_run, real_open = uc.detect_install, uc.run_update, opener.open_url
    ran, opened = [], []
    kinds = {
        "pipx": uc.Install("pipx", "pipx upgrade spotify-tui", True, ("/usr/bin/pipx", "upgrade", "spotify-tui")),
        "git": uc.Install("git", "git -C /src/Spotify-TUI pull && python -m pip install -e /src/Spotify-TUI", False),
        "frozen": uc.Install("frozen", "", False),
    }
    try:
        uc.run_update = lambda inst, **k: (ran.append(inst.argv), uc.Outcome(True, "Updated. Restart spt to use the new version."))[1]
        opener.open_url = lambda url, **k: opened.append(url) or "test"
        for kind, want_label in (("pipx", "Update now"), ("git", "Show the command"), ("frozen", "Release page")):
            reset(latest="v98.1.0")
            config.LOCAL_CFG = {}
            uc.detect_install = lambda tag="", _k=kind, **kw: kinds[_k]
            app = App()
            async with app.run_test(size=(100, 30)) as pilot:
                ok = await wait_for(lambda: _isolate.showing(app, UpdateScreen))
                check(f"app/{kind}: the startup check opens the card (local server)", ok, str(app.screen))
                if not ok:
                    continue
                await pilot.pause(0.2)
                label = str(app.screen.query_one("#upd_update").label)
                check(f"app/{kind}: first button reads {want_label!r}", label == want_label, label)
                body = " ".join(str(s.render()) for s in app.screen.query("Static"))
                check(f"app/{kind}: card says 98.1.0 and the current version", "98.1.0" in body and uc.current_version() in body)
                await pilot.press("enter")
                await pilot.pause(0.5)
                check(f"app/{kind}: Enter closes the card", not isinstance(app.screen, UpdateScreen))
                if kind == "pipx":
                    await wait_for(lambda: any("Updated" in n for n in app.notes))
                    check("app/pipx: Update now runs pipx upgrade", ran and ran[-1][-2:] == ("upgrade", "spotify-tui"), str(ran))
                    check("app/pipx: success asks for a restart", any("Restart spt" in n for n in app.notes), str(app.notes))
                elif kind == "git":
                    check("app/git: nothing is run", not ran or len(ran) == 1)
                    check("app/git: the command is shown", any("git -C /src/Spotify-TUI pull" in n for n in app.notes),
                          str(app.notes))
                else:
                    check("app/frozen: the release page is opened", opened and opened[-1] == PAGE + "v98.1.0", str(opened))

        # Not now / Skip this version on a fresh app
        reset(latest="v98.1.0")
        config.LOCAL_CFG = {}
        uc.detect_install = lambda tag="", **kw: kinds["pipx"]
        n_ran = len(ran)
        app = App()
        async with app.run_test(size=(80, 24)) as pilot:
            await wait_for(lambda: _isolate.showing(app, UpdateScreen))
            await pilot.pause(0.3)
            await pilot.click("#upd_keep")
            await pilot.pause(0.3)
            check("app: Not now closes, runs nothing, saves nothing",
                  not isinstance(app.screen, UpdateScreen) and len(ran) == n_ran and not config.LOCAL_CFG.get("update_ignored"))
        app = App()
        async with app.run_test(size=(80, 24)) as pilot:
            ok = await wait_for(lambda: _isolate.showing(app, UpdateScreen))
            check("app: after Not now it asks again next start", ok)
            if ok:
                await pilot.pause(0.3)          # let the card lay out before clicking
                app.screen.query_one("#upd_ignore").press()
                await wait_for(lambda: config.LOCAL_CFG.get("update_ignored"))
                check("app: Skip this version saves it", config.LOCAL_CFG.get("update_ignored") == "98.1.0",
                      str(config.LOCAL_CFG))
        app = App()
        async with app.run_test(size=(80, 24)) as pilot:
            await pilot.pause(1.5)
            check("app: the skipped version is not offered at the next start", not isinstance(app.screen, UpdateScreen))
        # Offline at start: nothing at all
        os.environ[uc.API_ENV] = f"http://127.0.0.1:{free_port()}/repos/naarvent/Spotify-TUI"
        reset()
        config.LOCAL_CFG = {}
        app = App()
        async with app.run_test(size=(80, 24)) as pilot:
            await pilot.pause(1.5)
            check("app: offline at start = no card, no notice",
                  not isinstance(app.screen, UpdateScreen) and not any("version" in n.lower() for n in app.notes),
                  str(app.notes))
    finally:
        uc.detect_install, uc.run_update, opener.open_url = real_detect, real_run, real_open
        os.environ["SPT_UPDATE_CHECK"] = "off"
        os.environ[uc.API_ENV] = base


def main():
    srv, base = start_server()
    try:
        for fn in (test_http, test_cache, test_skip):
            try:
                fn(base)
            except Exception:
                check(fn.__name__ + " crashed", False, traceback.format_exc())
        try:
            test_symlink_root()
        except Exception:
            check("test_symlink_root crashed", False, traceback.format_exc())
        try:
            asyncio.run(scenario_app(base))
        except Exception:
            check("scenario_app crashed", False, traceback.format_exc())
    finally:
        srv.shutdown()
        os.environ.pop(uc.API_ENV, None)
    bad = [r for r in RESULTS if not r[1]]
    print(f"\n{len(RESULTS) - len(bad)}/{len(RESULTS)} checks passed")
    sys.exit(1 if bad else 0)


def serve(argv):
    """Manual simulation: ``python tests/test_update_e2e.py --serve [v1.2.0] [--pre v1.3.0rc1] [--mode 429]``
    keeps the fake GitHub running; start ``spt`` in another terminal with the
    printed SPT_UPDATE_API (and a temporary SPT_TUI_CACHE_DIR)."""
    args = list(argv)
    if "--pre" in args:
        i = args.index("--pre"); State.pre = args[i + 1]; del args[i:i + 2]
    if "--mode" in args:
        i = args.index("--mode"); State.mode = args[i + 1]; del args[i:i + 2]
    if args:
        State.latest = args[0]
    # What's new card: every served tag has sample notes (releases/tags/<tag>).
    State.notes = {t: f"## {t}\n\n- Sample release notes from the fake server.\n- **Bold** and a [link](https://example.org)."
                   for t in (State.latest, State.pre) if t}
    srv, base = start_server()
    print(f"fake GitHub releases: latest={State.latest} pre={State.pre} mode={State.mode}")
    print(f"  bash/zsh: export SPT_UPDATE_API={base}")
    print(f"  fish:     set -x SPT_UPDATE_API {base}")
    print("Ctrl+C to stop. Requests:")
    seen = 0
    try:
        while True:
            time.sleep(0.5)
            for h in State.hits[seen:]:
                print("  GET", h)
            seen = len(State.hits)
    except KeyboardInterrupt:
        srv.shutdown()


if __name__ == "__main__":
    if "--serve" in sys.argv:
        serve(sys.argv[sys.argv.index("--serve") + 1:])
    else:
        main()
