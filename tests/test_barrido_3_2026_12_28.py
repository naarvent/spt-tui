"""Third bug sweep of 2026-12-28: whose playlist it is, the match cache, lyrics files, the Spicy key, the
visualizer, saving the queue, searching everywhere.

Run standalone:  python tests/test_barrido_3_2026_12_28.py
"""
import _isolate  # noqa: F401  (private data dir; before any spt_tui import)
import json
import os
import sys
import tempfile
import threading
import time
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from spt_tui import i18n
from spt_tui.app import SptPy
from spt_tui.lyrics.spicy_lyrics import SpicyService
from spt_tui.spotify import spotify_import as si
from spt_tui.spotify import spotify_link as sl

RESULTS = []


def check(name, cond, detail=""):
    RESULTS.append(bool(cond))
    print(("PASS" if cond else "FAIL"), "-", name, f"  :: {detail}" if detail and not cond else "")


class HTTPError(Exception):
    def __init__(self, status):
        super().__init__(f"http {status}")
        self.http_status = status


def raises(fn):
    try:
        fn()
    except Exception as exc:
        return exc
    return None


def host(**kw):
    """The app's methods on a bare object: ``said`` collects its notices."""
    h = SimpleNamespace(said=[], call_from_thread=lambda f, *a: f(*a), _closing=False, **kw)
    h._notify = lambda msg, **_k: h.said.append(msg)
    return h


def wait(cond, secs=5.0):
    end = time.monotonic() + secs
    while not cond() and time.monotonic() < end:
        time.sleep(0.01)
    return cond()


def owners():
    pls = [{"id": "a", "name": "Mine", "owner": {"id": "me"}}, {"id": "b", "name": "Followed", "owner": {"id": "x"}}]

    def source(user):
        return si.SpotifySource(SimpleNamespace(
            current_user=user, current_user_playlists=lambda limit=50, offset=0: {"items": pls if not offset else []}))

    def down():
        raise HTTPError(503)
    check("the account is known: only the user's playlists",
          [p["id"] for p in source(lambda: {"id": "me"}).playlists()] == ["a"])
    for name, user in (("fails", down), ("is empty", lambda: {})):
        exc = raises(source(user).playlists)
        check(f"the account {name}: no playlist is taken as the user's", isinstance(exc, RuntimeError), repr(exc))

    def refused(user, **meta):
        return raises(lambda: sl.LinkSource(SimpleNamespace(current_user=user))._refuse_not_own(
            {"owner": {"id": "x"}, **meta}))

    def app_token():
        raise HTTPError(401)
    check("link: somebody else's playlist is refused", isinstance(refused(lambda: {"id": "me"}), sl.NotOwnedError))
    check("link: also a collaborative one",
          isinstance(refused(lambda: {"id": "me"}, collaborative=True), sl.NotOwnedError))
    check("link: refused when Spotify does not answer who is signed in", refused(down) is not None)
    check("link: without a sign-in it is still read", refused(app_token) is None)
    check("link: the user's own is read", refused(lambda: {"id": "x"}) is None)


def match_cache():
    path = os.path.join(tempfile.mkdtemp(), "cache.json")
    importing = si.TrackMatcher(None, cache_path=path)
    importing.cache["tracks"]["s1"] = {"status": "doubtful", "track": {"uri": "local:1"}}
    importing.save()
    review = si.TrackMatcher(None, cache_path=path)
    review.cache["tracks"]["s1"] = {"status": "ok", "track": {"uri": "local:2"}, "user": True}
    review.save()
    importing.cache["tracks"]["s2"] = {"status": "ok", "track": {"uri": "local:3"}}
    importing.save()
    with open(path, encoding="utf-8") as f:
        got = json.load(f)["tracks"]
    check("an import under way keeps the answer given in the review",
          got["s1"].get("user") and got["s1"]["track"]["uri"] == "local:2" and "s2" in got, str(got))


def sync_start():
    for cards, runs in ((1, True), (2, False)):
        asked = []
        h = host(_import_running=False, screen_stack=[object()] * cards,
                 _navidrome_running_now=lambda: asked.append(1) or True)
        SptPy._start_spotify_import(h, [], source=object(), sync=True)
        check(f"the refresh at start {'goes on' if runs else 'waits for the next start with a card open'}",
              bool(asked) == runs)


def lyrics():
    path = os.path.join(tempfile.mkdtemp(), "a.lrc")
    with open(path, "w", encoding="utf-8-sig") as f:
        f.write("[00:12.00]First\n[00:15.00]Second\n")
    h = SimpleNamespace(_parse_lrc=lambda text: SptPy._parse_lrc(SimpleNamespace(), text))
    lines, _kl, _src = SptPy._load_local_lyrics(h, path)
    check("a .lrc with a BOM: the first line has its time", [x[1] for x in lines] == ["First", "Second"]
          and abs(float(lines[0][0]) - (12 if lines[0][0] < 1000 else 12000)) < 1, str(lines))

    keys = ["old"]
    svc = SpicyService(None, key_fn=lambda: keys[0], client=object())
    svc.has_key()
    svc._cooldown_until = time.monotonic() + 600      # the old key was refused
    keys[0] = "new"
    svc.key_changed()
    check("a new Spicy Lyrics key is used at once",
          svc._cached_key() == "new" and svc._cooldown_until <= time.monotonic())


def favorites():
    i18n.set_language("es")
    try:
        h = host(_input_mark=lambda: 0, _fav_lock_for=lambda _i: threading.Lock(),
                 _call_first=lambda *_a: [False], _call_first_ok=lambda *_a: False)
        SptPy._toggle_saved_item(h, None, "x", contains_name="c", add_names=[], del_names=[], label="Saved Albums",
                                 view_key="albums", refresh_fn=None)
        wait(lambda: h.said)
        check("a favorite that fails names the list in Spanish", h.said and "Saved Albums" not in h.said[0], str(h.said))
    finally:
        i18n.set_language("en")


def visualizer():
    stopped = []
    timer = SimpleNamespace(stop=lambda: stopped.append("timer"))
    proc = SimpleNamespace(pause=lambda: None, resume=lambda: None, alive=lambda: False, error="cava broke",
                           stop=lambda: stopped.append("cava"))
    h = host(_vis_on=True, _vis_proc=proc, _vis_timer=timer, _vis_period=0.5, VIS_IDLE_TICK=0.5)
    h._stop_visualizer_process = lambda: SptPy._stop_visualizer_process(h)
    SptPy._vis_tick(h)
    check("cava died: the repaint timer stops and the reason is told",
          "timer" in stopped and not h._vis_on and "cava broke" in h.said[0], f"{stopped} {h.said}")


def queue_save():
    def save(uris):
        made, added = [], []
        prov = SimpleNamespace(create_playlist=lambda name, **_k: made.append(name) or {"id": "p"},
                               add_items_to_playlist=lambda _p, u: added.extend(u) or True)
        h = host(_load_playlists=lambda force=False: None)
        SptPy._queue_save_work(h, prov, "Queue", uris)
        return made, added, h.said[0]
    made, added, said = save(["spotify:track:1", "spotify:local:a", "spotify:track:2"])
    check("saving the queue counts what was saved and tells the local files left out",
          len(added) == 2 and "(2 songs)" in said and "1 local files left out" in said, said)
    made, added, said = save(["spotify:local:a"])
    check("only local files: no empty playlist is made", not made and "Could not save" in said, f"{made} {said}")
    _m, added, said = save(["ytmusic:1", "ytmusic:2"])
    check("other sources save as before", len(added) == 2 and "left out" not in said, said)


def everywhere():
    closed = []
    old = SimpleNamespace(close=lambda: closed.append(1))
    other = object()
    h = SimpleNamespace(_unified_cache={"subsonic": old, "ytmusic": other})
    SptPy._unified_forget(h, "subsonic")
    check("search everywhere forgets the server whose settings changed",
          wait(lambda: closed) and h._unified_cache == {"ytmusic": other})
    SptPy._unified_forget(SimpleNamespace(), "subsonic")
    check("nothing cached yet: nothing happens", True)


def main():
    for part in (owners, match_cache, sync_start, lyrics, favorites, visualizer, queue_save, everywhere):
        part()
    print(f"{sum(RESULTS)}/{len(RESULTS)} checks passed")
    return all(RESULTS)


if __name__ == "__main__":
    sys.exit(0 if main() else 1)
