"""Send to Navidrome: never download or search twice what is already somewhere (2026-11-25/26).

Against the fake WebDAV + Subsonic server of ``test_navidrome.py``:
  * the server's songs are found by the YouTube Music video id our uploads write
    in the comment tag, with ONE listing of the library (``song_index``), not one
    search per song; songs with several artists ("A • B • C" in Navidrome's
    ``artist``) are found too (they all failed before: 24 on a real server);
  * the server id is stored in the registry right after the scan (no search on
    later runs);
  * a copy kept by an earlier import (temporary store) is uploaded, not
    downloaded again; at the end, the copies the server has follow «Delete
    temporary»: deleted, or moved into YouTube Music's Downloaded only if it fits
    under the cap (the user's downloads are never pruned for it);
  * a Spotify playlist whose snapshot did not change is not read again.

Run standalone:  python tests/test_navidrome_reuse.py
"""
import _isolate  # noqa: F401
import os, sys, tempfile, threading
from http.server import HTTPServer

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import test_navidrome as tn
from test_navidrome import Fake, FakeProv, song
from spt_tui.navidrome.navidrome import NavidromeAPI, server_track, comment_vid
from spt_tui.navidrome.navidrome_import import NavidromeImporter
from spt_tui.library.offline import OfflineStore
from spt_tui.navidrome.uploader import UploadRegistry, WebDAVClient

RESULTS = tn.RESULTS
check = tn.check


def server_song(sid, vid, title, artist="Joji", album="Nectar"):
    return {"id": sid, "title": title, "artist": artist, "album": album, "albumId": "al-" + album,
            "path": f"{artist}/{album}/01 - {title}.opus", "comment": f"YouTube Music {vid}"}


def main():
    tmp = tempfile.mkdtemp()
    srv = HTTPServer(("127.0.0.1", 0), Fake)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_port}"
    reg_path = os.path.join(tmp, "reg.json")
    try:
        # -- matching -------------------------------------------------------- #
        multi = server_track({"id": "x", "title": "Accordion", "artist": "Madvillain • Madlib • MF Doom",
                              "album": "Madvillainy", "comment": "YouTube Music bGCHT6fIEBw"})
        check("server_track: Navidrome's «A • B • C» is three artists, and the video id is read",
              [a["name"] for a in multi["artists"]] == ["Madvillain", "Madlib", "MF Doom"]
              and multi["_vid"] == "bGCHT6fIEBw", str(multi))
        check("comment_vid: nothing in a foreign comment", comment_vid("ripped by me") == "" and comment_vid(None) == "")
        api = NavidromeAPI(base, "u", "p", sleep=lambda s: None)
        Fake.songs.clear()
        Fake.songs["s-mv"] = dict(server_song("s-mv", "vid-other", "Accordion", "Madvillain • Madlib • MF Doom",
                                              "Madvillainy"), comment="")
        hit = api.find_song({"name": "Accordion", "artists": ["Madvillain", "Madlib", "MF Doom"],
                             "album": "Madvillainy", "duration_ms": 0})
        check("find_song: a song with several artists is found (scored 0.65 before: never found)",
              hit and hit["id"] == "s-mv", str(hit))
        Fake.songs["s-renamed"] = server_song("s-renamed", "vid-ren", "Totally Different Title", "Someone")
        hit = api.find_song({"name": "Totally Different Title", "artists": ["Joji"], "album": "", "duration_ms": 0},
                            vid="vid-ren")
        check("find_song: the same video id wins even when the tags disagree", hit and hit["id"] == "s-renamed", str(hit))
        Fake.songs["s-tail"] = dict(server_song("s-tail", "", "Tail Song", "A • B", "Alb"), comment="",
                                    path="A • B/Alb/03 - Tail Song.opus")
        hit = api.find_song({"name": "Tail Song", "artists": ["Zzz"], "album": "", "duration_ms": 0},
                            "A/Alb/03 - Tail Song.opus")
        check("find_song: same Album/NN - Title.ext as our upload (Navidrome's own artist folder)",
              hit and hit["id"] == "s-tail", str(hit))
        Fake.songs.clear()
        for i in range(7):
            Fake.songs[f"s{i}"] = server_song(f"s{i}", f"yt{i:09d}", f"Song {i}")
        api.INDEX_PAGE = 3
        idx = api.song_index()
        check("song_index: the whole library in pages, by video id", sorted(idx) == [f"yt{i:09d}" for i in range(7)]
              and idx["yt000000004"]["id"] == "s4", str(sorted(idx)))

        # -- the import uses the index, not one search per song -------------- #
        user = OfflineStore("ytmusic", root=os.path.join(tmp, "user"))
        staging = OfflineStore("navidrome-staging", root=os.path.join(tmp, "staging"))
        prov = FakeProv(user, tmp)
        prov.pls["P1"] = [song(f"yt{i:09d}", f"Renamed on YT {i}") for i in range(7)]
        dav = WebDAVClient(base + "/dav", "u", "p")
        Fake.search_calls = Fake.index_calls = 0
        out = NavidromeImporter(prov, dav, UploadRegistry(base + "/dav", path=reg_path), api=api,
                                staging=staging).run([{"kind": "yt_playlist", "id": "P1", "name": "Idx"}])
        reg = UploadRegistry(base + "/dav", path=reg_path)
        check("songs already on the server (by video id): nothing downloaded, no per-song search",
              out["summary"]["on_server"] == 7 and not prov.downloads and Fake.search_calls == 0
              and Fake.index_calls <= 6, f"{out['summary']} search={Fake.search_calls} index={Fake.index_calls}")
        check("their server ids are in the registry", all(reg.get(f"ytmusic:yt{i:09d}") and reg.get(f"ytmusic:yt{i:09d}")["server_id"] == f"s{i}"
                                                           for i in range(7)), str(reg.get("ytmusic:yt000000000")))
        pid = reg.playlist("ytmusic:pl:P1")
        check("and the playlist has them all", pid and len(Fake.playlists[pid]["entry"]) == 7, str(Fake.playlists.get(pid)))

        # uploaded songs get their server id right after the scan (the next run searches nothing)
        api.INDEX_PAGE = 500
        prov.pls["P2"] = [song("ytnew000001", "New One"), song("ytnew000002", "New Two")]

        def scan_with_comments():
            # The fake scan makes songs from the files; ours carry the video id in the comment.
            for sg in Fake.songs.values():
                for vid, title in (("ytnew000001", "New One"), ("ytnew000002", "New Two")):
                    if not sg.get("comment") and sg["title"] == title:
                        sg["comment"] = f"YouTube Music {vid}"
        orig_scan = api.start_scan

        def start_scan():
            ok = orig_scan()
            scan_with_comments()
            return ok
        api.start_scan = start_scan
        Fake.search_calls = 0
        out = NavidromeImporter(prov, dav, UploadRegistry(base + "/dav", path=reg_path), api=api,
                                staging=staging).run([{"kind": "yt_playlist", "id": "P2", "name": "New"}])
        reg = UploadRegistry(base + "/dav", path=reg_path)
        check("uploaded: server id stored right after the scan", reg.get("ytmusic:ytnew000001").get("server_id")
              and reg.get("ytmusic:ytnew000002").get("server_id"), f"{reg.get('ytmusic:ytnew000001')} {out['summary']}")
        before = Fake.search_calls
        NavidromeImporter(prov, dav, UploadRegistry(base + "/dav", path=reg_path), api=api,
                          staging=staging).run([{"kind": "yt_playlist", "id": "P2", "name": "New"}])
        check("second run: no search on the server at all", Fake.search_calls == before, f"{before} -> {Fake.search_calls}")

        # -- temporary copies ------------------------------------------------- #
        # a copy kept by an earlier run is uploaded from the temporary store, not downloaded again
        f = os.path.join(tmp, "k1.opus")
        with open(f, "wb") as fh:
            fh.write(b"OggS" + b"k" * 40)
        staging.add(song("k1", "Kept Before"), f, {"album": "Nectar", "album_artists": ["Joji"], "track_no": 1})
        staging._load()["k1"]["tagged"] = 1
        prov.downloads.clear()
        prov.pls["P3"] = [song("k1", "Kept Before")]
        out = NavidromeImporter(prov, dav, UploadRegistry(base + "/dav", path=reg_path), api=api, staging=staging,
                                delete_temp=True).run([{"kind": "yt_playlist", "id": "P3", "name": "Kept"}])
        check("kept temporary copy: uploaded from it, not downloaded, then deleted (option on)",
              not prov.downloads and out["summary"]["uploaded"] == 1 and not staging.has("k1"), f"{prov.downloads} {out['summary']}")
        check("kept temporary copy: used before searching the server (no search3 for it)",
              "search on the server" not in out["timings"], str(out["timings"]))

        # option off, Downloaded nearly full: stays in the temporary store, the user's downloads untouched
        small = OfflineStore("ytmusic", root=os.path.join(tmp, "small"), max_bytes=150)
        fu = os.path.join(tmp, "mine2.opus")
        with open(fu, "wb") as fh:
            fh.write(b"OggS" + b"u" * 100)
        small.add(song("u1", "User Song"), fu, None)
        sprov = FakeProv(small, tmp)
        sprov.pls["P4"] = [song("big1", "Too Big For The Cap")]
        out = NavidromeImporter(sprov, dav, UploadRegistry(base + "/dav", path=reg_path), api=api, staging=staging,
                                delete_temp=False).run([{"kind": "yt_playlist", "id": "P4", "name": "Full"}])
        check("Downloaded full: the import copy stays in the temporary store, the user's download is NOT pruned",
              staging.has("big1") and small.has("u1") and not small.has("big1")
              and out["summary"]["kept_temp"] >= 1, f"{out['summary']} {small.ids()} {staging.ids()}")

        # end of a job: earlier copies the server has follow the choice (here: moved into Downloaded)
        f = os.path.join(tmp, "old.opus")
        with open(f, "wb") as fh:
            fh.write(b"OggS" + b"o" * 30)
        staging.add(song("old1", "Old Leftover"), f, None)
        reg = UploadRegistry(base + "/dav", path=reg_path)
        reg.mark("ytmusic:old1", path="Joji/Nectar/01 - Old Leftover.opus", size=34)
        reg.save()
        f2 = os.path.join(tmp, "stray.opus")
        with open(f2, "wb") as fh:
            fh.write(b"OggS" + b"s" * 30)
        staging.add(song("stray1", "Never Sent"), f2, None)
        prov.pls["P5"] = []
        NavidromeImporter(prov, dav, UploadRegistry(base + "/dav", path=reg_path), api=api, staging=staging,
                          delete_temp=False).run([{"kind": "yt_playlist", "id": "P5", "name": "Empty"}])
        check("leftover copy already on the server: moved into Downloaded, marked as uploaded",
              user.has("old1") and not staging.has("old1") and "old1" not in user.not_uploaded(), f"{user.ids()} {staging.ids()}")
        check("a copy the server does NOT have is left alone", staging.has("stray1"), str(staging.ids()))

        # -- Spotify snapshot --------------------------------------------- #
        class Src:
            reads = 0

            def playlist_tracks(self, pid):
                Src.reads += 1
                return [{"id": "sp9", "name": "Song 1", "artists": ["Joji"], "album": "", "duration_ms": 0}]

        class Matcher:
            def __init__(self):
                self.cache = {"tracks": {}, "albums": {}, "artists": {}, "playlists": {}}

            def match_track(self, src):
                return {"status": "matched", "track": song("v1", "Song 1")}

            def save(self):
                pass
        m = Matcher()
        sel = [{"kind": "playlist", "id": "SPX", "name": "Snap", "snapshot": "abc"}]
        for _ in range(2):
            NavidromeImporter(prov, dav, UploadRegistry(base + "/dav", path=reg_path), api=api, staging=staging,
                              source=Src(), matcher=m).run([dict(s) for s in sel])
        check("same Spotify snapshot: the playlist is read once", Src.reads == 1, str(Src.reads))
        sel[0]["snapshot"] = "def"
        NavidromeImporter(prov, dav, UploadRegistry(base + "/dav", path=reg_path), api=api, staging=staging,
                          source=Src(), matcher=m).run([dict(s) for s in sel])
        check("changed snapshot: read again", Src.reads == 2, str(Src.reads))
        NavidromeImporter(prov, dav, UploadRegistry(base + "/dav", path=reg_path), api=api, staging=staging,
                          source=Src(), matcher=m).run([{"kind": "playlist", "id": "SPX", "name": "Snap"}])
        check("no snapshot (a link): always read", Src.reads == 3, str(Src.reads))
        # «Delete temporary: No» + Subsonic: the kept copies show in the Subsonic provider's Downloaded too,
        # by their Navidrome id, as hard links (no second copy), and play without network (2026-11-26)
        sub_store = OfflineStore("subsonic/test", root=os.path.join(tmp, "sub"))
        kprov = FakeProv(user, tmp)
        kprov.pls["P7"] = [song("keepme00001", "Keep Me"), song("keepme00002", "Keep Me Too")]

        def scan_comments_p7():
            for sg in Fake.songs.values():
                for vid, title in (("keepme00001", "Keep Me"), ("keepme00002", "Keep Me Too")):
                    if not sg.get("comment") and sg["title"] == title:
                        sg["comment"] = f"YouTube Music {vid}"
        api7 = NavidromeAPI(base, "u", "p", sleep=lambda s: None)
        orig7 = api7.start_scan

        def start_scan7():
            ok = orig7()
            scan_comments_p7()
            return ok
        api7.start_scan = start_scan7
        out = NavidromeImporter(kprov, dav, UploadRegistry(base + "/dav", path=reg_path), api=api7, staging=staging,
                                delete_temp=False, server_store=sub_store).run([{"kind": "yt_playlist", "id": "P7", "name": "Keep"}])
        reg = UploadRegistry(base + "/dav", path=reg_path)
        sid1 = (reg.get("ytmusic:keepme00001") or {}).get("server_id")
        check("kept copies: in YouTube Music's Downloaded AND in the Subsonic store under the Navidrome id",
              user.has("keepme00001") and sid1 and sub_store.has(sid1) and out["summary"].get("in_server_downloads") == 2,
              f"{sid1} {sub_store.ids()} {out['summary']}")
        p_user, p_sub = user.path_for("keepme00001"), sub_store.path_for(sid1) if sid1 else None
        check("…as a hard link: one file on disk, not a copy",
              p_user and p_sub and os.path.samefile(p_user, p_sub), f"{p_user} {p_sub}")
        t = sub_store.track(sid1) or {}
        check("…with Subsonic metadata (its uri), so Downloaded plays it as a Navidrome song",
              t.get("uri") == f"subsonic:track:{sid1}" and t.get("name") == "Keep Me", str(t))
        from spt_tui.providers.subsonic import SubsonicProvider

        class FakePlayer:
            def __init__(self): self.loaded = None
            available = True
            def unavailable_reason(self): return None
            def load(self, urls, start_index=0): self.loaded = (list(urls), start_index)
            def append(self, url): pass
            def is_running(self): return True
            def get(self, prop, default=None): return default

        class NoNet:
            def get(self, *a, **k): raise ConnectionError("no network")
        sp = SubsonicProvider(url="http://nas:4533", user="u", password="p", session=NoNet(), player=FakePlayer(),
                              offline=sub_store)
        url = sp._url_for(t)
        check("Subsonic provider without network: the song plays from the local file", url == p_sub, str(url))
        sub_store.remove(sid1)
        check("deleting it from the Subsonic Downloaded keeps the YouTube Music copy and the registry",
              user.has("keepme00001") and os.path.isfile(p_user)
              and UploadRegistry(base + "/dav", path=reg_path).done("ytmusic:keepme00001"), str(user.ids()))
        tiny = OfflineStore("subsonic/tiny", root=os.path.join(tmp, "tiny"), max_bytes=10)
        check("Subsonic store full: nothing linked (nothing pruned)",
              not tiny.link_from(user, "keepme00002", as_id="zz", track={"name": "x"}) and not tiny.ids())
        n_before = len(sub_store.ids())
        NavidromeImporter(kprov, dav, UploadRegistry(base + "/dav", path=reg_path), api=api7, staging=staging,
                          delete_temp=True, server_store=sub_store).run([{"kind": "yt_playlist", "id": "P7", "name": "Keep"}])
        check("«Delete temporary: Yes»: nothing is linked into the Subsonic store", len(sub_store.ids()) == n_before,
              str(sub_store.ids()))

        # a stopped job waits for the scan at most STOP_SCAN_TIMEOUT (it used to be the whole 15 min)
        waits = []

        class SlowScanAPI(NavidromeAPI):
            def wait_scan(self, *, should_stop=lambda: False, timeout=900.0, **kw):
                waits.append(timeout)
                return False
        ev = threading.Event()

        class StopProv(FakeProv):
            def download_track_to(self, st, track):
                ev.set()
                return super().download_track_to(st, track)
        sp = StopProv(user, tmp)
        sp.pls["P6"] = [song("stopme00001", "Stop Me"), song("stopme00002", "Never")]
        out = NavidromeImporter(sp, dav, UploadRegistry(base + "/dav", path=reg_path),
                                api=SlowScanAPI(base, "u", "p", sleep=lambda s: None), staging=staging,
                                cancel=ev).run([{"kind": "yt_playlist", "id": "P6", "name": "Stop"}])
        check("stopped job: the scan wait is capped", out["cancelled"] and waits == [NavidromeImporter.STOP_SCAN_TIMEOUT],
              f"{waits} {out['cancelled']}")
    finally:
        srv.shutdown()
    okc = sum(1 for _, c, _ in RESULTS if c)
    print(f"{okc}/{len(RESULTS)} checks passed")
    sys.exit(0 if okc == len(RESULTS) else 1)


if __name__ == "__main__":
    main()
