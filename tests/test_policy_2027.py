"""Spotify's 2027 rules: a dead refresh token is dropped, never retried, and "Disconnect" deletes it all."""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from spotipy.oauth2 import SpotifyOauthError

from spt_tui.app.updates_privacy import _groups_of
from spt_tui.privacy import privacy
from spt_tui.providers import spotify as sp

results = []


def check(name, ok):
    results.append(ok)
    print(("ok   " if ok else "FAIL ") + name)


class Dead:
    calls = 0

    def me(self):
        Dead.calls += 1
        raise SpotifyOauthError("refused", error="invalid_grant")

    def other(self):
        raise SpotifyOauthError("refused", error="invalid_client")


with tempfile.TemporaryDirectory() as d:
    sp.CACHE_PATH = os.path.join(d, "token")
    open(sp.CACHE_PATH, "w").write("{}")
    proxy = sp._SpotifyProxy(Dead())
    try:
        proxy.other()
        check("other oauth errors pass through", False)
    except SpotifyOauthError:
        check("other oauth errors pass through, token kept", os.path.exists(sp.CACHE_PATH))
    try:
        proxy.me()
        check("invalid_grant asks for a sign-in", False)
    except sp.SignInRequiredError:
        check("invalid_grant asks for a sign-in", True)
    check("the dead token is deleted", not os.path.exists(sp.CACHE_PATH))
    check("it was not retried", Dead.calls == 1)

check("disconnect = sign-in, caches and history", _groups_of("disconnect") == ("spotify", "caches", "history"))
check("all = every group", _groups_of("all") == tuple(privacy.GROUPS))
check("a single row stays single", _groups_of("logs") == ("logs",))

from spt_tui.app.multi_add import spotify_web_url

check("a track URI gives its page", spotify_web_url("spotify:track:abc123") == "https://open.spotify.com/track/abc123")
check("a bare album id too", spotify_web_url("abc", "album") == "https://open.spotify.com/album/abc")
check("a local file has none", spotify_web_url("/home/x/a.mp3") == "" and spotify_web_url("spotify:local:a:b") == "")

from spt_tui.spotify.spotify_import import _expire_source_data

now = 10_000_000
tracks = {"old": {"track": {"id": "y"}, "src": {"name": "s"}, "at": now - 31 * 86400},
          "new": {"src": {"name": "s"}, "at": now - 86400}, "undated": {"src": {"name": "s"}}}
_expire_source_data(tracks, now)
check("Spotify data older than 30 days is dropped, the match stays",
      "src" not in tracks["old"] and tracks["old"]["track"] == {"id": "y"})
check("fresh data stays; undated data starts its 30 days", "src" in tracks["new"] and tracks["undated"]["at"] == now)

from types import SimpleNamespace

from spt_tui.app import playback
from spt_tui.playback.sync import PlaybackSync

clock = [1000.0]
playback._mono = lambda: clock[0]
prov = SimpleNamespace(rate_limit_left=lambda: 0, state_changed_at=lambda: 0.0)
state = PlaybackSync()
state.last_prov = prov
host = SimpleNamespace(spotify=prov, _sync=state, _now_internal_is_playing=False)
for name in ("SYNC_REMOTE_PLAYING", "SYNC_REMOTE_IDLE", "POLL_PLAYING_RANGE", "POLL_IDLE_RANGE",
             "SYNC_LONG_IDLE_AFTER", "SYNC_LONG_IDLE"):
    setattr(host, name, getattr(playback.PlaybackMixin, name))
host._poll_interval = lambda playing: playback.PlaybackMixin._poll_interval(host, playing)


def due(after):
    state.last_mono = clock[0] - after
    return playback.PlaybackMixin._sync_due(host)


check("idle: every 15 s", due(16))
clock[0] += 400
check("forgotten for 5 min: not every 15 s any more", not due(16) and due(46))

print(f"{sum(results)}/{len(results)} checks passed")
sys.exit(0 if all(results) else 1)
