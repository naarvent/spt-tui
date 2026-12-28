"""Send to Navidrome: stop when nothing can work, and leave no temporary copy behind (2026-12-28).

Offline: fake WebDAV client, fake Navidrome API, fake YouTube Music provider.
Run standalone:  python tests/test_navidrome_stops.py
"""
import _isolate  # noqa: F401
import json
import os
import sys
import tempfile
import time

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import requests

from spt_tui.library import audio_tags
from spt_tui.library.offline import OfflineStore
from spt_tui.lyrics import lyrics_embed
from spt_tui.navidrome import uploader
from spt_tui.navidrome.navidrome import NavidromeAPI, NavidromeError
from spt_tui.navidrome.navidrome_import import NavidromeImporter
from spt_tui.providers.subsonic import SubsonicProvider
from spt_tui.spotify.radio_bridge import YTRadioBridge
from spt_tui.spotify.spotify_import import _expire_playlists

RESULTS = []


def check(name, cond, detail=""):
    RESULTS.append(bool(cond))
    print(("PASS" if cond else "FAIL") + f" - {name}" + ("" if cond else f" :: {detail}"))


class Answer:
    def __init__(self, status, headers=None):
        self.status_code, self.headers = status, headers or {}


class Session:
    """A WebDAV server that answers every PUT with ``status``."""
    verify, auth = True, None

    def __init__(self, status=201):
        self.status, self.puts, self.files = status, 0, {}

    def request(self, method, url, timeout=None, data=None, headers=None):
        if method == "HEAD":
            return Answer(200, {"Content-Length": str(self.files[url])}) if url in self.files else Answer(404)
        if method == "PUT":
            self.puts += 1
            if self.status == 201:
                self.files[url] = len(data.read())
            return Answer(self.status)
        return Answer(201)


class Api:
    """Navidrome with the songs of ``index`` (video id -> song)."""
    last_index_complete, last_index_ids = True, None

    def __init__(self, index=None):
        self.index = index or {}

    def song_index(self):
        return dict(self.index)

    def find_song(self, src, rel="", vid=""):
        return None

    def start_scan(self):
        return True

    def wait_scan(self, **kw):
        return True

    def playlist_song_ids(self, pid):
        return None

    def find_playlists(self, name):
        return []

    def create_playlist(self, name, songs):
        return "pl1"


def song(n):
    return {"id": f"vid{n:06d}", "uri": f"ytmusic:track:vid{n:06d}", "name": f"Song {n}",
            "artists": [{"name": "A"}], "album": {"name": "B"}, "duration_ms": 1000}


class Prov:
    name = "ytmusic"

    def __init__(self, tmp, songs, user=None, ext=".opus"):
        self.tmp, self.songs, self.offline, self.ext, self.downloads = tmp, songs, user, ext, 0

    def playlist_items(self, pid, limit=None):
        return {"items": [{"track": t} for t in self.songs]}

    def download_track_to(self, st, track):
        self.downloads += 1
        return put_copy(st, self.tmp, track, self.ext)


def put_copy(st, tmp, track, ext=".opus"):
    path = os.path.join(tmp, track["id"] + ext)
    with open(path, "wb") as fh:
        fh.write(b"OggS" + track["id"].encode() * 9)
    return st.add(track, path)


def radio_cache_expires():
    path = os.path.join(tempfile.mkdtemp(prefix="radio_"), "c.json")
    now = int(time.time())
    with open(path, "w", encoding="utf-8") as fh:
        json.dump({"old": {"uri": "x:1", "_at": now - 31 * 86400}, "new": {"uri": "x:2", "_at": now},
                   "undated": {"uri": "x:3"}, "none": None, "miss": {"_miss_at": now}}, fh)
    got = YTRadioBridge(lambda q, n: [], cache_path=path)._load_cache()
    check("songs kept for the radio expire after 30 days",
          sorted(got) == ["miss", "new", "none", "undated"] and got["undated"]["_at"] >= now, str(got))


class Body:
    """A streamed answer of 6 bytes that says it has ``size``."""
    def __init__(self, size, **headers):
        self.headers = {"Content-Type": "audio/mpeg", "Content-Length": str(size), **headers}

    def iter_content(self, chunk_size=0):
        yield b"abc"
        yield b"def"


def subsonic_answers():
    p = SubsonicProvider.__new__(SubsonicProvider)
    base = os.path.join(tempfile.mkdtemp(prefix="sub_"), "song")
    try:
        p._write_response(Body(10), "download", base, "mp3")
        check("a download cut half way is an error", False)
    except ConnectionError as exc:
        check("a download cut half way is an error", "6 of 10" in str(exc), str(exc))
    check("a whole download is kept", os.path.getsize(p._write_response(Body(6), "download", base, "mp3")) == 6)
    check("a compressed answer is not compared with its length",
          p._write_response(Body(10, **{"Content-Encoding": "gzip"}), "download", base, "mp3") == base + ".mp3")

    # the server refuses the play: not again on every poll
    p._scrobble_id, p._scrobble_max_ms, p._scrobble_dur_ms = "s", 0, 100000
    p._scrobble_done, p._scrobble_retry_at = False, 0.0
    sent = []
    p.scrobble = lambda sid, *, submission: bool(sent.append((sid, submission)))
    for pos in (60000, 61000, 62000):
        p.on_playback_state({"id": "s"}, pos, 100000, True)
    check("a play the server refuses is not sent on every poll", sent == [("s", True)], str(sent))
    p._scrobble_retry_at = 0.0
    p.on_playback_state({"id": "s"}, 63000, 100000, True)
    check("and is tried again later", sent == [("s", True)] * 2, str(sent))
    p.on_playback_state({"id": "t"}, 0, 100000, True)
    check("and once more when the song changes", sent[2:] == [("s", True), ("t", False)], str(sent))


def lrclib_down():
    class Down:
        calls = 0

        def get(self, *a, **k):
            self.calls += 1
            raise requests.ConnectTimeout()
    s = Down()
    got = [lyrics_embed.fetch("Song", "Band", session=s) for _ in range(10)]
    check("LRCLIB down: asked 3 times, not once per song", s.calls == 3 and not any(got), str(s.calls))
    lyrics_embed._silent.update(n=0, until=0.0)
    lyrics_embed.fetch("Song", "Band", session=s)
    check("and asked again after the pause", s.calls == 4, str(s.calls))
    lyrics_embed._silent.update(n=0, until=0.0)


def main():
    tmp = tempfile.mkdtemp()
    count = [0]

    def job(status=201, songs=(), user=None, ext=".opus", index=None, tag=False, staging=None, **kw):
        count[0] += 1
        root = os.path.join(tmp, str(count[0]))
        os.makedirs(root)
        ses = Session(status)
        dav = uploader.WebDAVClient("http://nas.test/dav", session=ses)
        staging = staging or OfflineStore("st", root=os.path.join(root, "staging"), tag_files=tag)
        prov = Prov(root, list(songs), user, ext)
        imp = NavidromeImporter(prov, dav, uploader.UploadRegistry("http://nas.test/dav", path=os.path.join(root, "r.json")),
                                api=Api(index), staging=staging, **kw)
        return imp, prov, staging, ses

    pl = [{"kind": "yt_playlist", "id": "p", "name": "P"}]
    many = [song(n) for n in range(30)]

    # a server that cannot take any file
    imp, prov, _st, ses = job(507, many)
    out = imp.run(pl)
    check("server full (507): stops at the first song", ses.puts == 1 and prov.downloads == 1, f"{ses.puts} {prov.downloads}")
    check("...and says why", "507" in str(out["aborted"]), str(out["aborted"]))
    imp, prov, _st, ses = job(500, many)
    out = imp.run(pl)
    check("every upload fails (500): stops after 8, not 30", ses.puts == 8 and out["aborted"], f"{ses.puts} {out['aborted']}")

    # `u` (Downloaded -> server)
    down = OfflineStore("dl", root=os.path.join(tmp, "dl"))
    for t in many:
        put_copy(down, tmp, t)
    ses = Session(500)
    res = uploader.upload_pending(down, uploader.WebDAVClient("http://nas.test/dav", session=ses))
    check("Upload downloads stops after 8 failures in a row", ses.puts == 8 and len(res["failed"]) == 8, f"{ses.puts}")
    ses = Session(201)

    def bad_lyrics(path, track):
        raise ValueError("odd answer")
    res = uploader.upload_pending(down, uploader.WebDAVClient("http://nas.test/dav", session=ses), lyrics=bad_lyrics)
    check("a lyrics failure never stops the uploads", res["uploaded"] == 30 and not res["failed"], str(res)[:200])

    # no ffmpeg / mutagen: nothing downloaded can ever be sent
    real = audio_tags.missing_tool, audio_tags.write_tags_ex
    audio_tags.missing_tool, audio_tags.write_tags_ex = (lambda p: "ffmpeg"), (lambda *a, **k: (None, False))
    try:
        imp, prov, _st, _ses = job(201, many, ext=".webm", tag=True)
        out = imp.run(pl)
    finally:
        audio_tags.missing_tool, audio_tags.write_tags_ex = real
    check("no ffmpeg: one download, then it stops and names it", prov.downloads == 1 and "ffmpeg" in str(out["aborted"]),
          f"{prov.downloads} {out['aborted']}")

    # temporary copies of an earlier failed import
    st = OfflineStore("st", root=os.path.join(tmp, "left"))
    for n in (1, 2):
        put_copy(st, tmp, song(n))
    imp, _p, _s, _ses = job(staging=st, index={song(1)["id"]: {"id": "srv1", "name": "Song 1"}})
    imp.run(pl)
    check("a leftover the server has (its index says so) is deleted", not st.has(song(1)["id"]), str(st.ids()))
    check("...and its file too; one the server lacks is kept",
          sorted(f for f in os.listdir(st.root) if f.endswith(".opus")) == [song(2)["id"] + ".opus"], str(os.listdir(st.root)))
    user = OfflineStore("user", root=os.path.join(tmp, "user"))
    st = OfflineStore("st", root=os.path.join(tmp, "left2"))
    put_copy(user, tmp, song(3))
    put_copy(st, tmp, song(3))
    imp, _p, _s, _ses = job(staging=st, user=user, delete_temp=False,
                            index={song(3)["id"]: {"id": "srv3", "name": "Song 3"}})
    imp.run(pl)
    check("«Delete temporary» off and already in Downloaded: no second copy stays",
          not st.ids() and user.path_for(song(3)["id"]), f"{st.ids()} {user.ids()}")

    # the server does not answer: never a second playlist, never "the scan ended"
    api = NavidromeAPI("http://nas.test", "u", "p", session=object(), sleep=lambda s: None)
    try:
        api.find_playlists("Mix")
        check("playlists that cannot be listed are an error, not «none»", False)
    except NavidromeError:
        check("playlists that cannot be listed are an error, not «none»", True)
    states = [True, None, True, None, None, False, True]
    api.scanning = lambda: states.pop(0)
    check("a lost answer while scanning is not the end of the scan", api.wait_scan() and states == [True], str(states))

    # Spotify's song lists kept by snapshot: 30 days
    now = time.time()
    lists = {"new": {"at": now, "tracks": []}, "old": {"at": now - 31 * 86400, "tracks": []}, "undated": {"tracks": []}, "x": 3}
    _expire_playlists(lists, now)
    check("cached Spotify playlists expire after 30 days", sorted(lists) == ["new", "undated"] and lists["undated"]["at"],
          str(lists))
    radio_cache_expires()
    subsonic_answers()
    lrclib_down()
    print(f"{sum(RESULTS)}/{len(RESULTS)} checks passed")
    sys.exit(0 if all(RESULTS) else 1)


if __name__ == "__main__":
    main()
