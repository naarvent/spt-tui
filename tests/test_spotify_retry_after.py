"""A Spotify 429 must not freeze a thread for the whole Retry-After.

spotipy let urllib3 sleep the full Retry-After (no cap) inside the call, so a
429 with `Retry-After: 3600` blocked the poll thread for an hour; and the
SpotifyException it then raised carried no headers, so the cooldown ignored the
real Retry-After and fell back to 10 s, 20 s...

Now a short Retry-After (<= MAX_RETRY_WAIT s) is waited once and retried; a
longer one fails at once, and the cooldown takes the real value either way.

Local HTTP server only (127.0.0.1), no real Spotify.
Run standalone:  python tests/test_spotify_retry_after.py
"""
import _isolate  # noqa: F401  (private data dir; before any spt_tui import)
import os, sys, time, threading, traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import spt_tui.providers.spotify as SP

RESULTS = []
def check(name, cond, detail=""):
    RESULTS.append((name, bool(cond), detail))
    print(("PASS" if cond else "FAIL"), "-", name, (("  :: " + detail) if detail and not cond else ""))


class State:
    retry_after = "30"
    fail_times = 99
    hits = 0


class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def do_GET(self):
        State.hits += 1
        if State.hits <= State.fail_times:
            body = b'{"error": {"status": 429, "message": "API rate limit exceeded"}}'
            self.send_response(429)
            if State.retry_after is not None:
                self.send_header("Retry-After", State.retry_after)
        else:
            body = b'{"is_playing": false}'
            self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def client(port):
    sp = SP._Spotify(auth="fake-token", **SP.SPOTIPY_KW)
    sp.prefix = f"http://127.0.0.1:{port}/v1/"
    return SP._SpotifyProxy(sp)


def reset(retry_after, fail_times):
    State.retry_after = retry_after; State.fail_times = fail_times; State.hits = 0
    SP._COOLDOWN.update(until=0.0, strikes=0)


def call(px):
    t0 = time.monotonic(); exc = None; out = None
    try:
        out = px.current_playback()
    except Exception as e:
        exc = e
    return time.monotonic() - t0, out, exc


def main_checks(port):
    reset("3600", 99)
    dt, out, exc = call(client(port))
    check("long Retry-After: the call does not sleep it", dt < 3.0, f"took {dt:.1f} s")
    check("long Retry-After: it fails with a 429", getattr(exc, "http_status", None) == 429, repr(exc))
    check("long Retry-After: one request, no retry", State.hits == 1, f"hits={State.hits}")
    check("long Retry-After: the cooldown uses the real value",
          3500 < SP.rate_limit_left() <= 3600.5, f"left={SP.rate_limit_left():.0f}")     # 0.5: float rounding

    reset("1", 1)
    dt, out, exc = call(client(port))
    check("short Retry-After: waited once and retried", exc is None and State.hits == 2,
          f"exc={exc!r} hits={State.hits}")
    check("short Retry-After: the wait is about the Retry-After", 0.8 <= dt < 5.0, f"took {dt:.1f} s")

    reset(str(SP.MAX_RETRY_WAIT + 1), 99)
    dt, out, exc = call(client(port))
    check("just over the cap: no wait", dt < 3.0 and State.hits == 1, f"took {dt:.1f} s hits={State.hits}")

    reset(None, 99)
    dt, out, exc = call(client(port))
    check("no Retry-After: fails fast", dt < 5.0 and getattr(exc, "http_status", None) == 429,
          f"took {dt:.1f} s exc={exc!r}")
    check("no Retry-After: the cooldown keeps the 10 s step", 5 < SP.rate_limit_left() <= 10,
          f"left={SP.rate_limit_left():.1f}")
    check("the cap is a few seconds", 0 < SP.MAX_RETRY_WAIT <= 10, str(SP.MAX_RETRY_WAIT))
    SP._COOLDOWN.update(until=0.0, strikes=0)

    # Robust against spotipy/urllib3 changes: if the hook cannot be installed the
    # client still works with spotipy's own retries, and the log says so.
    import logging
    seen = []
    class _H(logging.Handler):
        def emit(self, rec): seen.append(rec.getMessage())
    h = _H(); SP.logger.addHandler(h)
    real = SP._CappedRetry
    class _Broken:
        def __init__(self, *a, **k): raise TypeError("unexpected keyword (new urllib3)")
    SP._CappedRetry = _Broken
    SP._RETRY_CAP_WARNED = False
    try:
        reset("1", 1)
        sp_raw = SP._Spotify(auth="fake-token", **SP.SPOTIPY_KW)
        sp_raw.prefix = f"http://127.0.0.1:{port}/v1/"
        dt, out, exc = call(SP._SpotifyProxy(sp_raw))
        check("hook fails -> the client still works (spotipy's own retry)", exc is None and State.hits == 2,
              f"exc={exc!r} hits={State.hits}")
        check("hook fails -> the log says the cap is off",
              any("Retry-After cap" in m for m in seen), str(seen))
    finally:
        SP._CappedRetry = real
        SP.logger.removeHandler(h)
        SP._COOLDOWN.update(until=0.0, strikes=0)
    class _NoHook:
        pass
    check("spotipy without _build_session is detected", SP._retry_hook_available(_NoHook) is False)
    check("the installed spotipy has the hook", SP._retry_hook_available() is True)
    check("the installed client really uses the capped retry",
          isinstance(SP._Spotify(auth="x")._session.get_adapter("https://").max_retries, SP._CappedRetry))


def main():
    srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        main_checks(srv.server_address[1])
    except Exception:
        check("retry-after (crashed)", False, traceback.format_exc())
    finally:
        srv.shutdown()
    passed = sum(1 for _, ok, _ in RESULTS if ok)
    print("\n==== SUMMARY (spotify retry-after) ====")
    print(f"{passed}/{len(RESULTS)} checks passed")
    for name, ok, detail in RESULTS:
        if not ok:
            last = (detail or "").strip().splitlines()[-1] if detail else ""
            print("  FAIL:", name, "::", last)
    return passed == len(RESULTS)

if __name__ == "__main__":
    sys.exit(0 if main() else 1)
