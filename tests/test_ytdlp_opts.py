"""yt-dlp's JavaScript runtime and the opt-in browser cookies (2026-12-03, spt_tui/youtube/ytdlp_opts.py).

* the runtime on the PATH (deno > node > bun > qjs) reaches the three ways yt-dlp runs: the module
  (downloads, stream resolver), mpv's yt-dlp and a yt-dlp command;
* without a runtime / yt-dlp-ejs a «HTTP Error 403» is classified as ``js_runtime``, not «other»;
* browser cookies are used only with the setting on *and* its notice accepted, only on a retry
  after «Sign in…» (age gate / login required; never after a bot check or a 403), and the cookies
  file's path never reaches the log;
* the updater installs yt-dlp-ejs with yt-dlp.

No network: a fake ``yt_dlp`` module stands in for yt-dlp.

Run standalone:  python tests/test_ytdlp_opts.py
"""
import _isolate  # noqa: F401  (private data dir; before any spt_tui import)
import logging
import os
import sys
import tempfile
import types

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from spt_tui import config
from spt_tui.privacy import consent
from spt_tui.youtube import download_reasons as dr, ytdlp_opts as yo  # noqa: E402

RESULTS = []


def check(name, cond, detail=""):
    RESULTS.append((name, bool(cond), detail))
    print(("PASS" if cond else "FAIL"), "-", name, (("  :: " + detail) if detail and not cond else ""))


def reset():
    config.LOCAL_CFG = {}
    config.save_local_config({})


def with_runtime(key, ejs=True):
    """Patch the runtime lookup (and yt-dlp-ejs) for one block."""
    yo.js_runtime = (lambda which=None: key)
    yo.has_ejs = (lambda: ejs)


_REAL_RT, _REAL_EJS = yo.js_runtime, yo.has_ejs


def restore():
    yo.js_runtime, yo.has_ejs = _REAL_RT, _REAL_EJS


# --------------------------------------------------------------------------- #
def test_runtime_lookup():
    def which_of(*names):
        return lambda exe: f"/x/{exe}" if exe in names else None
    check("node only -> node", _REAL_RT(which_of("node")) == "node")
    check("deno wins over node (yt-dlp's default)", _REAL_RT(which_of("node", "deno")) == "deno")
    check("bun found", _REAL_RT(which_of("bun")) == "bun")
    check("QuickJS is found by its program qjs", _REAL_RT(which_of("qjs")) == "quickjs")
    check("nothing on the PATH -> None", _REAL_RT(which_of()) is None)


def test_args():
    try:
        with_runtime("node")
        o = yo.python_opts({"quiet": True})
        check("module options get js_runtimes {node: {}}", o.get("js_runtimes") == {"node": {}} and o["quiet"], repr(o))
        check("yt-dlp command gets --js-runtimes node", yo.cli_args() == ["--js-runtimes", "node"])
        check("mpv gets --ytdl-raw-options-append=js-runtimes=node",
              yo.mpv_args() == ["--ytdl-raw-options-append=js-runtimes=node"])
        check("ready with node + yt-dlp-ejs", yo.ready() and yo.missing_text() is None)
        with_runtime(None)
        o = yo.python_opts({"quiet": True})
        check("no runtime: no js_runtimes option (yt-dlp keeps its default)", "js_runtimes" not in o)
        check("no runtime: no extra args", yo.cli_args() == [] and yo.mpv_args() == [])
        check("no runtime: a clear message naming deno / node and 403",
              all(k in (yo.missing_text() or "") for k in ("deno", "node", "403")), yo.missing_text())
        with_runtime("node", ejs=False)
        check("runtime but no yt-dlp-ejs: says to install yt-dlp-ejs", "yt-dlp-ejs" in (yo.missing_text() or ""))
        # warn_once: logged / shown once per run
        yo._warned.clear()
        got = []
        yo.warn_once(got.append)
        yo.warn_once(got.append)
        check("the missing runtime is told to the UI once", len(got) == 1 and "yt-dlp-ejs" in got[0], repr(got))
    finally:
        restore()


def test_mpv_argv():
    from spt_tui.players.mpv import MpvPlayer
    try:
        with_runtime("deno")
        pl = MpvPlayer(which=lambda n: "/usr/bin/mpv", register_atexit=False, socket_path="/tmp/x.sock",
                       extra_args=["--ytdl=yes"])
        argv = pl._argv("/usr/bin/mpv")
        check("mpv argv carries the runtime for its yt-dlp, and keeps no-playlist",
              "--ytdl-raw-options-append=js-runtimes=deno" in argv and "--ytdl-raw-options=no-playlist=" in argv, repr(argv))
        check("…before the provider's own args (they can still override)",
              argv.index("--ytdl-raw-options-append=js-runtimes=deno") < argv.index("--ytdl=yes"))
        pl2 = MpvPlayer(which=lambda n: "/usr/bin/mpv", register_atexit=False, socket_path="/tmp/y.sock",
                        extra_args=["--ytdl=no"])
        check("local files (--ytdl=no): nothing added", not any("js-runtimes" in a for a in pl2._argv("/usr/bin/mpv")))
    finally:
        restore()


def test_classify():
    try:
        with_runtime(None)
        check("HTTP 403 without a runtime -> js_runtime",
              dr.classify("ERROR: unable to download video data: HTTP Error 403: Forbidden") == "js_runtime")
        with_runtime("node")
        check("HTTP 403 with runtime and ejs -> forbidden",
              dr.classify("ERROR: unable to download video data: HTTP Error 403: Forbidden") == "forbidden")
        check("yt-dlp's own «No supported JavaScript runtime» -> js_runtime",
              dr.classify("WARNING: [youtube] No supported JavaScript runtime could be found") == "js_runtime")
        check("«Please sign in» -> login", dr.classify("ERROR: [youtube] enl: Please sign in") == "login")
        check("LOGIN_REQUIRED -> login", dr.classify("playability status LOGIN_REQUIRED") == "login")
        check("age gate still age", dr.classify("Sign in to confirm your age. This video may be inappropriate") == "age")
        check("bot check still bot_check", dr.classify("Sign in to confirm you're not a bot") == "bot_check")
        check("private still private", dr.classify("Private video. Sign in if you've been granted access") == "private")
        check("labels name the cause", "JavaScript" in dr.label("js_runtime") and "cookies" in dr.label("login"))
        check("new codes listed", all(c in dr.CODES for c in ("login", "js_runtime", "forbidden")))
    finally:
        restore()


# --------------------------------------------------------------------------- #
class DownloadError(Exception):
    pass


def fake_ytdlp(outcomes, calls, dest_dir):
    """``yt_dlp`` stand-in: each ``YoutubeDL(opts)`` records opts; ``outcomes`` pops an
    exception message (raise) or None (succeed, writing the file for a download)."""
    mod = types.ModuleType("yt_dlp")

    class YDL:
        def __init__(self, opts):
            self.opts = opts
            calls.append(dict(opts))

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def extract_info(self, url, download=False):
            out = outcomes.pop(0) if outcomes else None
            if out:
                raise DownloadError(out)
            if download:
                fp = self.opts["outtmpl"].replace("%(ext)s", "webm")
                with open(fp, "wb") as f:
                    f.write(b"x")
                return {"duration": 3, "requested_downloads": [{"filepath": fp}]}
            return {"url": "https://example.invalid/audio"}
    mod.YoutubeDL = YDL
    return mod


AGE = "ERROR: [youtube] LILL0AV0938: Sign in to confirm your age. This video may be inappropriate for some users."


def set_consent(with_cookies):
    keys = "ytmusic,youtube_downloads,librespot,youtube_to_server"
    os.environ["SPT_CONSENT"] = keys + (",youtube_cookies" if with_cookies else "")


def test_cookie_retry_download():
    from spt_tui.providers.ytmusic import YTMusicProvider

    class FakePlayer:
        available = True
        def unavailable_reason(self): return None
    tmp = tempfile.mkdtemp(prefix="spt_ytdlp_opts_")
    p = YTMusicProvider(client=object(), player=FakePlayer(), stream_resolver=None, offline=None)
    real_mod = sys.modules.get("yt_dlp")
    cookies_txt = os.path.join(tmp, "secret-cookies-name.txt")
    with open(cookies_txt, "w") as f:
        f.write("# Netscape HTTP Cookie File\n")

    def run(outcomes):
        calls = []
        sys.modules["yt_dlp"] = fake_ytdlp(list(outcomes), calls, tmp)
        err = None
        try:
            p._download_file({"id": "LILL0AV0938"}, os.path.join(tmp, f"song{len(os.listdir(tmp))}"))
        except Exception as exc:
            err = exc
        return calls, err

    def has_cookies(o):
        return "cookiesfrombrowser" in o or "cookiefile" in o
    try:
        with_runtime("node")
        reset()
        set_consent(True)
        calls, err = run([AGE])
        check("cookies setting off: one attempt, no cookies, the age error stands",
              len(calls) == 1 and not has_cookies(calls[0]) and err is not None, repr(calls))
        check("…the attempt carries the JavaScript runtime", calls[0].get("js_runtimes") == {"node": {}})

        yo.set_cookie_settings(enabled=True, browser="firefox")
        set_consent(False)
        calls, err = run([AGE])
        check("setting on but notice not accepted: no retry, no cookies",
              len(calls) == 1 and not has_cookies(calls[0]) and err is not None)

        set_consent(True)
        calls, err = run([None])
        check("setting on + accepted, song plays fine: no cookies sent", len(calls) == 1 and not has_cookies(calls[0])
              and err is None, repr(err))
        calls, err = run([AGE, None])
        check("age gate: retried once with cookiesfrombrowser=firefox",
              len(calls) == 2 and not has_cookies(calls[0])
              and calls[1].get("cookiesfrombrowser") == ("firefox", None, None, None) and err is None, repr(calls))
        check("…the retry keeps the runtime too", calls[1].get("js_runtimes") == {"node": {}})
        calls, err = run(["ERROR: [youtube] enl-EC3KR74: Please sign in", None])
        check("login required: retried with cookies", len(calls) == 2 and has_cookies(calls[1]) and err is None)
        calls, err = run(["ERROR: [youtube] x: Sign in to confirm you're not a bot"])
        check("bot check: never retried with the account", len(calls) == 1 and err is not None)
        calls, err = run(["ERROR: unable to download video data: HTTP Error 403: Forbidden"])
        check("HTTP 403: not a sign-in problem, no cookies", len(calls) == 1 and err is not None)
        calls, err = run([AGE, AGE])
        check("retry fails too: the error is raised, only two attempts", len(calls) == 2 and err is not None)

        # cookies.txt: only the path is kept; the path never reaches the log
        yo.set_cookie_settings(file=cookies_txt)
        records = []

        class H(logging.Handler):
            def emit(self, r): records.append(r.getMessage())
        h = H()
        config.logger.addHandler(h)
        try:
            calls, err = run([AGE, None])
        finally:
            config.logger.removeHandler(h)
        check("cookies.txt: retried with cookiefile=<that path>", len(calls) == 2
              and calls[1].get("cookiefile") == cookies_txt and "cookiesfrombrowser" not in calls[1], repr(calls[-1:]))
        check("…the config keeps only the path (no browser, no cookie)",
              config.LOCAL_CFG.get("youtube_cookies") == {"enabled": True, "file": cookies_txt})
        check("…and the log never shows the path", records and not any("secret-cookies-name" in r for r in records),
              repr(records))
        yo.set_cookie_settings(file=os.path.join(tmp, "gone.txt"))
        calls, err = run([AGE, None])
        check("a cookies.txt that no longer exists is not used", len(calls) == 1 and err is not None)

        yo.set_cookie_settings(enabled=False, browser="chrome")
        calls, err = run([AGE, None])
        check("turned off again: no retry", len(calls) == 1 and err is not None)
    finally:
        restore()
        set_consent(False)
        if real_mod is not None:
            sys.modules["yt_dlp"] = real_mod
        else:
            sys.modules.pop("yt_dlp", None)
        reset()


def test_cookie_retry_stream():
    from spt_tui.playback import stream_cache
    real_mod = sys.modules.get("yt_dlp")
    try:
        with_runtime("bun")
        reset()
        set_consent(True)
        yo.set_cookie_settings(enabled=True, browser="brave")
        calls = []
        sys.modules["yt_dlp"] = fake_ytdlp([AGE, None], calls, None)
        url = stream_cache.ytdlp_extractor()("https://music.youtube.com/watch?v=x")
        check("stream resolver: runtime on every attempt, cookies only on the retry",
              url.startswith("https://") and len(calls) == 2 and calls[0].get("js_runtimes") == {"bun": {}}
              and "cookiesfrombrowser" not in calls[0] and calls[1].get("cookiesfrombrowser")[0] == "brave", repr(calls))
    finally:
        restore()
        set_consent(False)
        if real_mod is not None:
            sys.modules["yt_dlp"] = real_mod
        else:
            sys.modules.pop("yt_dlp", None)
        reset()


def test_notice_and_updater():
    n = consent.notice(consent.YOUTUBE_COOKIES)
    blob = " ".join([n["what"], n["terms"], *n["details"]])
    check("cookies notice: every consequence is in it",
          all(k in blob for k in ("real YouTube / Google session", "other site", "secondary account",
                                  "never saves, copies or logs", "keyring", "stop working", "turn it off")), blob[:200])
    check("cookies notice: its own accept button", "risks" in n["accept"])
    from spt_tui.youtube import ytdlp_update as yu
    log = []

    class P:
        returncode, stdout, stderr = 0, "2026.11.05\n", ""
    yu._update_pip(lambda cmd, **kw: log.append(cmd) or P())
    check("updater: pip installs yt-dlp and yt-dlp-ejs together",
          log and log[0][-2:] == ["yt-dlp", "yt-dlp-ejs"], repr(log))


if __name__ == "__main__":
    for fn in (test_runtime_lookup, test_args, test_mpv_argv, test_classify, test_cookie_retry_download,
               test_cookie_retry_stream, test_notice_and_updater):
        try:
            fn()
        except Exception as exc:
            import traceback
            traceback.print_exc()
            check(f"{fn.__name__} raised", False, repr(exc))
    ok = sum(1 for _, c, _ in RESULTS if c)
    print(f"\n{ok}/{len(RESULTS)} checks passed")
    sys.exit(0 if ok == len(RESULTS) else 1)
