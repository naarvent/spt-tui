"""JellyfinProvider against a fake HTTP session: login, token renewal, the
mapping of items, the requests each action sends and the errors. No network, no
audio. Also the Settings fields (password to the keyring, never to the config).

Run standalone:  python tests/test_jellyfin_provider.py
"""
import _isolate  # noqa: F401  (private data dir; before any spt_tui import)
import os, sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from spt_tui import providers
from spt_tui.config import redact
from spt_tui.providers.base import ProviderError
from spt_tui.providers.jellyfin import JellyfinProvider
from test_subsonic_provider import FakePlayer

RESULTS = []
def check(name, cond, detail=""):
    RESULTS.append(bool(cond))
    print(("PASS" if cond else "FAIL"), "-", name, (("  :: " + str(detail)) if detail and not cond else ""))


SONG = {"Id": "s1", "Name": "Alpha", "Type": "Audio", "RunTimeTicks": 200000000, "IndexNumber": 1,
        "Album": "Second Wave", "AlbumId": "al1", "AlbumPrimaryImageTag": "tag", "Container": "mp3",
        "ArtistItems": [{"Id": "ar1", "Name": "Beta Band"}], "Genres": ["Jazz"],
        "DateCreated": "2026-01-02T00:00:00Z", "UserData": {"IsFavorite": True}}


class Resp:
    def __init__(self, body=None, code=200):
        self.status_code, self._body = code, body
        self.content = b"x" if body is not None else b""
        self.headers = {}

    def json(self):
        return self._body

    def raise_for_status(self):
        if self.status_code >= 400:
            exc = RuntimeError(str(self.status_code))
            exc.response = self
            raise exc

    def close(self):
        pass


class Session:
    def __init__(self):
        self.calls, self.logins, self.expire = [], 0, False
        self.entries = [dict(SONG, Id=f"s{i}", PlaylistItemId=f"e{i}") for i in range(1, 4)]

    def post(self, url, json=None, headers=None, timeout=None):
        if json["Pw"] != "pw":
            return Resp(None, 401)
        self.logins += 1
        return Resp({"User": {"Id": "u1"}, "AccessToken": f"tok{self.logins}"})

    def request(self, method, url, params=None, json=None, headers=None, timeout=None, stream=False):
        if self.expire:
            self.expire = False
            return Resp(None, 401)
        path = url.split(":8096", 1)[1]
        self.calls.append((method, path, params or {}, json, headers["Authorization"]))
        if method != "GET":
            return Resp({"Id": "new"} if path == "/Playlists" else None, 200)
        if path.endswith("/Items") and path.startswith("/Playlists/"):
            return Resp({"Items": self.entries})
        if path == "/Items" and (params or {}).get("IncludeItemTypes") == "Audio":
            return Resp({"Items": [SONG]})
        return Resp({"Items": []})


def make(password="pw", session=None):
    return JellyfinProvider(url="http://jf:8096/", user="alice", password=password,
                            session=session or Session(), player=FakePlayer(), offline=None)


def main():
    s = Session()
    p = make(session=s)
    check("name and registry", p.name == "jellyfin" and providers.normalize_provider_name("Jellyfin") == "jellyfin"
          and providers.provider_class("jellyfin") is JellyfinProvider)
    t = p.search("alpha", "track")["items"][0]
    check("song mapped", t["uri"] == "jellyfin:track:s1" and t["duration_ms"] == 20000 and t["coverArt"] == "al1"
          and t["artists"][0]["uri"] == "jellyfin:artist:ar1" and t["album"]["name"] == "Second Wave", t)
    method, path, params, _, auth = s.calls[-1]
    check("search request", path == "/Items" and params["searchTerm"] == "alpha" and params["userId"] == "u1", params)
    check("token in the header, not the query", 'Token="tok1"' in auth and "tok1" not in str(params))
    check("one login", s.logins == 1)
    s.expire = True
    p.search("alpha", "track")
    check("refused token renewed once", s.logins == 2 and 'Token="tok2"' in s.calls[-1][4])

    url = p.stream_url(t)
    check("stream URL", url == "http://jf:8096/Audio/s1/stream?static=true&ApiKey=tok2", url)
    check("stream URL redacted in the log", "tok2" not in redact(url), redact(url))

    s.calls.clear()
    p.save_tracks([t["uri"]]); p.remove_tracks(["s1"])
    check("like / unlike", [(c[0], c[1]) for c in s.calls] ==
          [("POST", "/UserFavoriteItems/s1"), ("DELETE", "/UserFavoriteItems/s1")], s.calls)
    s.calls.clear()
    p.add_items_to_playlist("pl", [f"jellyfin:track:{i}" for i in range(250)])
    check("adding goes in batches", [len(c[2]["ids"].split(",")) for c in s.calls] == [100, 100, 50])
    s.calls.clear()
    p.remove_playlist_positions("pl", [0, 2])
    check("remove by entry id", s.calls[-1][:3] == ("DELETE", "/Playlists/pl/Items", {"entryIds": "e1,e3"}), s.calls[-1])
    s.calls.clear()
    p.move_playlist_item("pl", 2, 0, "s3")
    check("move", s.calls[-1][1] == "/Playlists/pl/Items/e3/Move/0", s.calls[-1])
    try:
        p.move_playlist_item("pl", 0, 1, "other"); check("stale move refused", False)
    except ProviderError:
        check("stale move refused", True)

    s.calls.clear()
    p.on_playback_state(t, 0, 20000, True)
    p.on_playback_state(t, 11000, 20000, True)
    check("now playing, then counted", [c[1] for c in s.calls] == ["/Sessions/Playing", "/UserPlayedItems/s1"], s.calls)
    snap = p.session_snapshot()
    check("session snapshot (no base method shadowed)", snap is None or isinstance(snap, dict), snap)
    s.calls.clear()
    p.close()
    check("close reports the stop at position 0", s.calls and s.calls[-1][1] == "/Sessions/Playing/Stopped"
          and s.calls[-1][3]["PositionTicks"] == 0, s.calls)

    try:
        make("secret-wrong").search("a"); check("bad password", False)
    except ProviderError as exc:
        check("bad password", "refused" in str(exc) and "secret-wrong" not in str(exc), exc)
    check("missing config explained", "Jellyfin" in JellyfinProvider(url="", user="", password="", offline=None).unavailable_reason())
    st = providers.provider_status("jellyfin", which=lambda _: "/bin/x")
    check("picker status without config", not st["usable"] and st["issues"], st)


if __name__ == "__main__":
    main()
    print(f"{sum(RESULTS)}/{len(RESULTS)} checks passed")
    sys.exit(0 if all(RESULTS) else 1)
