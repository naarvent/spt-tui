"""Memory, CPU and response times of spt-tui with test data (no account, no network).

    python scripts/perf/measure.py [local spotify] [--browse 600] [--runs 1] [--out FILE.json]

The app runs for real (not ``run_test``) inside a 160x45 pseudo-terminal, with its own data
directory, 3000 generated songs (local files, played by mpv into a null output) or a fake
Spotify Web API with the same amounts. Sockets to the network are refused. Linux only.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SIZE = (160, 45)
SONGS = 3000
API_DELAY = 0.08          # seconds a fake Spotify request takes


# ---------------------------------------------------------------- /proc
def rss_mb(pid="self", key="VmRSS") -> float:
    try:
        with open(f"/proc/{pid}/status") as f:
            for line in f:
                if line.startswith(key):
                    return int(line.split()[1]) / 1024
    except OSError:
        pass
    return 0.0


def cpu_s(pid) -> float:
    try:
        with open(f"/proc/{pid}/stat") as f:
            fields = f.read().rsplit(")", 1)[1].split()
        return (int(fields[11]) + int(fields[12])) / os.sysconf("SC_CLK_TCK")
    except OSError:
        return 0.0


def children(pid=None) -> list:
    """[(pid, name)] of every descendant (mpv, cava, librespot…)."""
    pid = pid or os.getpid()
    out = []
    try:
        for tid in os.listdir(f"/proc/{pid}/task"):
            with open(f"/proc/{pid}/task/{tid}/children") as f:
                for c in f.read().split():
                    with open(f"/proc/{c}/comm") as g:
                        out.append((int(c), g.read().strip()))
                    out += children(int(c))
    except OSError:
        pass
    return out


# ---------------------------------------------------------------- test data
def make_music(folder: str, n: int = SONGS) -> None:
    """``n`` silent one-minute WAV files (sparse: they take almost no space)."""
    rate, secs = 8000, 60
    size = rate * secs
    header = (b"RIFF" + struct.pack("<I", 36 + size) + b"WAVEfmt " +
              struct.pack("<IHHIIHH", 16, 1, 1, rate, rate, 1, 8) + b"data" + struct.pack("<I", size))
    for i in range(n):
        album = os.path.join(folder, f"Artist {i // 60:02d}", f"Album {i // 12:03d}")
        os.makedirs(album, exist_ok=True)
        with open(os.path.join(album, f"{i % 12 + 1:02d} - Song {i:04d}.wav"), "wb") as f:
            f.write(header)
            f.truncate(len(header) + size)


def track(i: int) -> dict:
    a, b = i // 60, i // 12
    return {"id": f"t{i}", "uri": f"spotify:track:t{i}", "type": "track", "name": f"Song {i:04d}",
            "duration_ms": 180000 + i % 60 * 1000, "explicit": False, "popularity": 50,
            "artists": [{"id": f"a{a}", "name": f"Artist {a:02d}", "uri": f"spotify:artist:a{a}"}],
            "album": {"id": f"b{b}", "name": f"Album {b:03d}", "uri": f"spotify:album:b{b}",
                      "images": [], "release_date": "2020-01-01", "total_tracks": 12,
                      "artists": [{"id": f"a{a}", "name": f"Artist {a:02d}"}]}}


def fake_api(method: str, url: str, payload, params):
    from urllib.parse import parse_qs, urlsplit
    parts = urlsplit(url)
    path = parts.path.split("/v1/")[-1].strip("/")
    q = {k: v[0] for k, v in parse_qs(parts.query).items()}
    q.update({k: v for k, v in (params or {}).items() if v is not None})
    offset, limit = int(q.get("offset") or 0), int(q.get("limit") or 50)

    def page(total, make):
        items = [make(i) for i in range(offset, min(total, offset + limit))]
        nxt = (f"https://api.spotify.com/v1/{path}?offset={offset + limit}&limit={limit}"
               if offset + limit < total else None)
        return {"items": items, "total": total, "offset": offset, "limit": limit, "next": nxt}

    def playlist(i):
        n = SONGS if i == 0 else 100
        return {"id": f"pl{i}", "uri": f"spotify:playlist:pl{i}", "name": f"Playlist {i:02d}", "type": "playlist",
                "owner": {"id": "me", "display_name": "me"}, "snapshot_id": "s", "images": [],
                "collaborative": False, "public": False, "tracks": {"total": n}, "items": {"total": n}}

    artist = lambda i: {"id": f"a{i}", "name": f"Artist {i:02d}", "uri": f"spotify:artist:a{i}",
                        "type": "artist", "images": [], "followers": {"total": 1}, "genres": []}
    album = lambda i: dict(track(i * 12)["album"], type="album")
    playing = {"is_playing": True, "progress_ms": 1000, "currently_playing_type": "track", "item": track(5),
               "shuffle_state": False, "repeat_state": "off",
               "device": {"id": "d", "name": "Test", "type": "Computer", "volume_percent": 50, "is_active": True}}
    if method != "GET":
        return None
    if path == "me":
        return {"id": "me", "display_name": "me", "product": "premium"}
    if path == "me/playlists":
        return page(60, playlist)
    m = re.match(r"playlists/pl(\d+)(/tracks|/items)?$", path)
    if m:
        n = SONGS if m.group(1) == "0" else 100
        if not m.group(2):
            return playlist(int(m.group(1)))
        return page(n, lambda i: {"added_at": "2024-01-01T00:00:00Z", "track": track(i), "item": track(i)})
    if path == "me/tracks":
        return page(SONGS, lambda i: {"added_at": "2024-01-01T00:00:00Z", "track": track(i)})
    if path.endswith("contains"):
        ids = str(q.get("ids") or q.get("uris") or "").split(",")
        return [False] * len(ids)
    if path == "me/albums":
        return page(250, lambda i: {"added_at": "2024-01-01T00:00:00Z", "album": album(i)})
    if path == "me/following":
        return {"artists": {"items": [artist(i) for i in range(50)], "total": 50, "next": None,
                            "cursors": {"after": None}}}
    if path == "search":
        kinds = str(q.get("type") or "track").split(",")
        make = {"track": track, "artist": artist, "album": album, "playlist": playlist}
        return {k + "s": page(20, make[k]) for k in kinds if k in make}
    if path in ("me/player", "me/player/currently-playing"):
        return playing
    if path == "me/player/devices":
        return {"devices": [playing["device"]]}
    if path == "me/player/recently-played":
        return {"items": [{"track": track(i), "played_at": "2024-01-01T00:00:00Z"} for i in range(20)]}
    if path == "me/player/queue":
        return {"currently_playing": track(5), "queue": [track(i) for i in range(6, 26)]}
    return {}


# ---------------------------------------------------------------- the app under test
def block_network() -> None:
    import socket
    real = socket.socket.connect

    def connect(self, address):
        if self.family != getattr(socket, "AF_UNIX", None):
            raise OSError("measure.py: no network")
        return real(self, address)
    socket.socket.connect = connect


def child(provider: str, browse: int, out: str, started: float) -> None:
    block_network()
    sys.path.insert(0, ROOT)
    if provider == "spotify":
        import spotipy

        def call(self, method, url, payload, params):
            time.sleep(API_DELAY)
            return fake_api(method, url, payload, params)
        spotipy.Spotify._internal_call = call
    from spt_tui.app import SptPy
    from textual.widgets import DataTable

    res = {"provider": provider, "errors": []}

    def tables(app) -> list:
        return list(app.right_panel.query(DataTable))

    def rows(app) -> int:
        return sum(t.row_count for t in tables(app))

    async def autopilot(pilot):
        app = pilot.app
        lag = {"max": 0.0}

        async def heartbeat():
            last = time.monotonic()
            while True:
                await asyncio.sleep(0.01)
                now = time.monotonic()
                lag["max"] = max(lag["max"], now - last - 0.01)
                last = now
        beat = asyncio.create_task(heartbeat())

        def mem(name):
            res[name + "_rss_mb"] = round(rss_mb(), 1)
            for pid, comm in children():
                res[f"{name}_{comm}_rss_mb"] = round(rss_mb(pid), 1)

        async def until(pred, secs=60.0):
            end = time.monotonic() + secs
            while time.monotonic() < end:
                if pred():
                    return True
                await asyncio.sleep(0.005)
            return False

        async def timed(name, action, first, full=None):
            """ms until ``first`` (something on screen) and ``full``; the longest UI stall meanwhile."""
            await asyncio.sleep(0.5)
            lag["max"] = 0.0
            old = tables(app)
            t0 = time.monotonic()
            done = action()
            pending = asyncio.ensure_future(done) if asyncio.iscoroutine(done) else None   # don't wait for it

            def fresh(n=1):
                """A table that was not there before, with ``n`` rows."""
                return any(t not in old and t.row_count >= n for t in tables(app))
            if await until(lambda: first(fresh)):
                res[name + "_ms"] = round((time.monotonic() - t0) * 1000)
            else:
                res["errors"].append(name)
            if full is not None:
                if await until(lambda: full(fresh), 180):
                    res[name + "_all_ms"] = round((time.monotonic() - t0) * 1000)
                else:
                    res["errors"].append(name + "_all")
            if pending is not None:
                await pending
            await asyncio.sleep(0.3)
            res[name + "_stall_ms"] = round(lag["max"] * 1000)

        async def cpu_over(name, secs):
            lag["max"] = 0.0
            before = {p: cpu_s(p) for p, _ in children()}
            me, t0 = time.process_time(), time.monotonic()
            await asyncio.sleep(secs)
            wall = time.monotonic() - t0
            res[name + "_cpu_pct"] = round((time.process_time() - me) / wall * 100, 2)
            for pid, comm in children():
                res[f"{name}_{comm}_cpu_pct"] = round((cpu_s(pid) - before.get(pid, 0)) / wall * 100, 2)

        try:
            res["startup_ms"] = round((time.monotonic() - started) * 1000)
            await until(lambda: len(app.pl_list.children) > 0, 60)
            res["sidebar_ready_ms"] = round((time.monotonic() - started) * 1000)
            await asyncio.sleep(4)
            mem("start")
            await asyncio.sleep(8)
            await cpu_over("idle_stopped" if provider == "local" else "idle", 20)
            mem("idle")

            async def search():
                app.search_input.value = "song 001"
                app.search_input.focus()
                await pilot.pause()
                await pilot.press("enter")
            await timed("search", search, lambda fresh: fresh())

            lists = app.spotify.user_playlists(limit=50)["items"]
            await timed("big_playlist", lambda: app._open_playlist_table(lists[0]),
                        lambda fresh: fresh(), lambda fresh: fresh(SONGS))
            mem("big_playlist")

            # play a song of that list
            tables(app)[0].focus()
            await pilot.press("enter")
            await asyncio.sleep(5)
            await cpu_over("playing", 20)
            mem("playing")

            for label, item, kind in (("liked", "Liked Songs", "liked"), ("albums", "Saved Albums", "albums"),
                                      ("artists", "Saved Artists", "artists"), ("liked_again", "Liked Songs", "liked")):
                await timed("view_" + label, lambda item=item: app._open_library_item(item),
                            lambda fresh: fresh() and app._right_view[0] == kind)
                await asyncio.sleep(2)
            # reopen a playlist that was left fully loaded (its cached copy)
            await timed("open_again", lambda: app._open_playlist_table(lists[0]), lambda fresh: fresh(SONGS))
            app._open_library_item("Recently Played")
            await asyncio.sleep(2)
            await timed("reopen_cached", lambda: app._open_playlist_table(lists[0]), lambda fresh: fresh())
            await asyncio.sleep(3)
            mem("views")

            # browse for a while: every view, over and over
            end = time.monotonic() + browse
            step, samples = 0, []
            next_sample = time.monotonic() + 60
            while time.monotonic() < end:
                kind = step % 6
                if kind == 0:
                    app._open_playlist_table(lists[step // 6 % len(lists)])
                elif kind == 1:
                    app._open_library_item("Liked Songs")
                elif kind == 2:
                    app._open_library_item("Saved Albums")
                elif kind == 3:
                    await search()
                elif kind == 4:
                    app._open_library_item("Recently Played")
                else:
                    app.action_toggle_lyrics()
                await asyncio.sleep(1.5)
                for key in ("pagedown", "pagedown", "down", "down", "pageup"):
                    await pilot.press(key)
                    await asyncio.sleep(0.2)
                step += 1
                if time.monotonic() >= next_sample:
                    samples.append(round(rss_mb(), 1))
                    next_sample += 60
            res["browse_samples_mb"] = samples
            res["browse_steps"] = step
            await asyncio.sleep(5)
            mem("after_browse")
            res["peak_rss_mb"] = round(rss_mb(key="VmHWM"), 1)
        except Exception as exc:
            import traceback
            res["errors"].append(repr(exc) + traceback.format_exc()[-600:])
        finally:
            beat.cancel()
            with open(out, "w") as f:
                json.dump(res, f, indent=1)
            app.exit()

    SptPy().run(auto_pilot=autopilot, size=SIZE)


# ---------------------------------------------------------------- parent
def environment(work: str, provider: str) -> dict:
    data, music, mpv = os.path.join(work, "data"), os.path.join(work, "music"), os.path.join(work, "mpv")
    for d in (data, music, mpv):
        os.makedirs(d, exist_ok=True)
    with open(os.path.join(mpv, "mpv.conf"), "w") as f:
        f.write("ao=null\n")
    env = dict(os.environ, SPT_TUI_CACHE_DIR=data, SPT_MUSIC_DIR=music, MPV_HOME=mpv, SPT_PROVIDER=provider,
               SPT_SPICY_LYRICS="off", SPT_SCROBBLE="off", SPT_KEYRING="off", SPT_MPRIS="off",
               SPT_UPDATE_CHECK="off", SPT_NO_TOUR="1", SPT_LOCAL_PLAYER="0", SPT_LYRICS_EMBED="off",
               SPT_CONSENT="ytmusic,youtube_downloads,librespot,youtube_to_server,spotify_terms",
               SPT_LANG="en", TERM="xterm-256color", COLORTERM="truecolor", PYTHONPATH=ROOT)
    env.pop("KITTY_WINDOW_ID", None)
    # A current config_version: without it the app takes the file for an old one and shows the
    # key-hints and title bars, which are hidden by default.
    config = {"provider": provider, "config_version": 3}
    if provider == "spotify":
        env.update(SPOTIPY_CLIENT_ID="0" * 32, SPOTIPY_CLIENT_SECRET="1" * 32,
                   SPOTIPY_REDIRECT_URI="http://127.0.0.1:9999/callback")
    with open(os.path.join(data, "spt_config.json"), "w") as f:
        json.dump(config, f)
    return env


def prepare(env: dict, provider: str) -> None:
    """Data written before the measured start (in a process of its own)."""
    if provider == "spotify":
        code = ("import json,time; from spt_tui.config import CACHE_PATH, SCOPE; "
                "json.dump({'access_token':'x','refresh_token':'y','token_type':'Bearer','expires_in':3600,"
                "'expires_at':int(time.time())+86400,'scope':str(SCOPE).replace(',',' ')}, open(CACHE_PATH,'w'))")
    else:
        make_music(env["SPT_MUSIC_DIR"])
        code = ("from spt_tui.providers import create_provider; p=create_provider('local')[0]; "
                "items=p.server_songs(); pl=p.library.create_playlist('Big'); p.library.set_tracks(pl['id'], items); "
                "p.library.add('tracks', items); "
                "[p.library.create_playlist('Mix %%02d' %% i) for i in range(20)]; "
                "assert len(items) >= %d, len(items); p.close()" % SONGS)
    subprocess.run([sys.executable, "-c", code], env=env, check=True, cwd=ROOT)


def answers(chunk: bytes) -> bytes:
    """What a kitty-like terminal replies to the start-up queries (without them the app waits
    for the 2 s timeout, which no real terminal costs)."""
    out = b""
    for ident in re.findall(rb"\x1b_Gi=(\d+)[^;\x1b]*a=q", chunk):
        out += b"\x1b_Gi=" + ident + b";OK\x1b\\"
    if b"\x1b[16t" in chunk:
        out += b"\x1b[6;18;9t"
    if b"\x1b[c" in chunk:
        out += b"\x1b[?62;c"
    return out


def run_in_terminal(argv: list, env: dict, timeout: float) -> int:
    """Run ``argv`` with a terminal of SIZE, discarding what it draws. Returns the bytes drawn."""
    import fcntl
    import pty
    import select
    import signal
    import termios
    master, slave = pty.openpty()
    fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("HHHH", SIZE[1], SIZE[0], SIZE[0] * 9, SIZE[1] * 18))
    proc = subprocess.Popen(argv, stdin=slave, stdout=slave, stderr=slave, env=env, start_new_session=True)
    os.close(slave)
    drawn, end = 0, time.monotonic() + timeout
    while proc.poll() is None:
        if time.monotonic() > end:
            os.killpg(proc.pid, signal.SIGKILL)
            break
        if select.select([master], [], [], 0.2)[0]:
            try:
                chunk = os.read(master, 65536)
                drawn += len(chunk)
                reply = answers(chunk)
                if reply:
                    os.write(master, reply)
            except OSError:
                break
    proc.wait()
    os.close(master)
    return drawn


def import_times(env: dict, provider: str) -> dict:
    mod = {"spotify": "spotify", "local": "local_files"}[provider]
    r = subprocess.run([sys.executable, "-X", "importtime", "-c",
                        f"import spt_tui.app, spt_tui.providers.{mod}"],
                       env=env, cwd=ROOT, capture_output=True, text=True, check=True)
    cum = {}
    for line in r.stderr.splitlines():
        m = re.match(r"import time:\s+\d+ \|\s+(\d+) \|( +)(\S+)", line)
        if m:
            cum[m.group(3)] = int(m.group(1)) / 1000
    total = cum.get("spt_tui.app", 0) + cum.get(f"spt_tui.providers.{mod}", 0)
    watched = ("requests", "spotipy", "PIL", "pyfiglet", "textual", "textual_image", "mutagen", "rich")
    return {"import_total_ms": round(total), **{f"import_{k}_ms": round(cum[k]) for k in watched if k in cum}}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("providers", nargs="*", default=["local", "spotify"])
    ap.add_argument("--browse", type=int, default=600, help="seconds of browsing")
    ap.add_argument("--runs", type=int, default=1, help="repeat and keep the median")
    ap.add_argument("--out", default="")
    ap.add_argument("--child", nargs=3, help=argparse.SUPPRESS)
    args = ap.parse_args()
    if args.child:
        child(args.child[0], args.browse, args.child[1], float(args.child[2]))
        return
    results = {}
    for provider in args.providers:
        runs = []
        for _ in range(args.runs):
            work = tempfile.mkdtemp(prefix="spt_perf_")
            try:
                env = environment(work, provider)
                prepare(env, provider)
                # twice: the first import writes the bytecode and warms the disk cache
                import_times(env, provider)
                res = import_times(env, provider)
                out = os.path.join(work, "result.json")
                drawn = run_in_terminal(
                    [sys.executable, os.path.abspath(__file__), "--browse", str(args.browse),
                     "--child", provider, out, str(time.monotonic())], env, args.browse + 600)
                try:
                    with open(out) as f:
                        res.update(json.load(f))
                except OSError:
                    res["errors"] = ["no result (the app died or timed out)"]
                    log = os.path.join(env["SPT_TUI_CACHE_DIR"], "spt_py_textual_spotify.log")
                    if os.path.exists(log):
                        res["log_tail"] = open(log).read()[-2000:]
                res["drawn_mb"] = round(drawn / 1e6, 1)
                runs.append(res)
            finally:
                shutil.rmtree(work, ignore_errors=True)
        merged = dict(runs[-1])
        for key, value in merged.items():
            values = sorted(r[key] for r in runs if isinstance(r.get(key), (int, float)))
            if isinstance(value, (int, float)) and values:
                merged[key] = values[len(values) // 2]
        results[provider] = merged
    text = json.dumps(results, indent=1)
    if args.out:
        with open(args.out, "w") as f:
            f.write(text)
    print(text)


if __name__ == "__main__":
    main()
