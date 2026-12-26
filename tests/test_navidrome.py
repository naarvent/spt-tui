"""Send to Navidrome (2026-11-25): upload registry, local files upload, the small
Subsonic client and the import into Navidrome (download -> upload -> rescan ->
playlist / stars), against ONE fake local server that is both the WebDAV
folder and the Navidrome API. No network, no real server, no yt-dlp (the
provider is a fake that "downloads" by writing a small file).

The rules checked here (2026-11-25):
  * a song the user already downloaded is uploaded from THAT file: never
    downloaded again, never deleted;
  * a song already sent (registry) or already on the server (search3) is
    neither downloaded nor uploaded;
  * only what the import downloaded by itself (temporary store) is deleted,
    only after the server has it with the same size, and only with the
    option on; the local music folder is only read;
  * a second run repeats nothing and only adds what the playlist lacks;
  * Esc (the cancel event) stops between songs; a fatal WebDAV error aborts.

Run standalone:  python tests/test_navidrome.py
"""
import _isolate  # noqa: F401  (private data dir; before any spt_tui import)
import os, sys, json, tempfile, threading, hashlib
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import urlsplit, parse_qs, unquote

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from spt_tui.navidrome import uploader
from spt_tui.navidrome.uploader import UploadRegistry, LocalUploadSource, WebDAVClient
from spt_tui.navidrome.navidrome import NavidromeAPI
from spt_tui.navidrome.navidrome_import import NavidromeImporter, delete_temp_enabled, suffix_same_name_enabled
from spt_tui.library.offline import OfflineStore

RESULTS = []


def check(name, cond, detail=""):
    RESULTS.append((name, bool(cond), detail))
    print(("PASS" if cond else "FAIL") + f" - {name} " + ("" if cond else f":: {detail}"))


class Fake(BaseHTTPRequestHandler):
    """WebDAV under /dav, Subsonic under /rest. ``songs`` is the server's
    catalogue; startScan turns every uploaded file into a song."""
    files, dirs, log = {}, {"/dav"}, []
    songs = {}             # id -> song
    missing = set()        # song ids whose file is gone: hidden from Subsonic, kept in playlists (Navidrome 0.5x+)
    native_calls = 0
    playlists = {}         # id -> {"name", "entry": [ids]}
    starred = {"id": [], "albumId": [], "artistId": []}
    artists = {"Joji": "ar-joji"}
    user, password = "u", "p"
    truncate = False
    index_calls = 0
    search_calls = 0

    def log_message(self, *a): pass

    def _ans(self, code, body=b"", length=None):
        self.send_response(code)
        self.send_header("Content-Length", str(len(body) if length is None else length))
        self.end_headers()
        if body:
            self.wfile.write(body)

    def _auth(self):
        import base64
        want = "Basic " + base64.b64encode(f"{self.user}:{self.password}".encode()).decode()
        if self.headers.get("Authorization") != want:
            self._ans(401)
            return False
        return True

    def do_PROPFIND(self):
        if self._auth(): self._ans(207)

    def do_HEAD(self):
        if not self._auth(): return
        if self.path in self.files:
            self.send_response(200); self.send_header("Content-Length", str(len(self.files[self.path]))); self.end_headers()
        else:
            self._ans(404)

    def do_MKCOL(self):
        if not self._auth(): return
        if self.path in self.dirs: return self._ans(405)
        self.dirs.add(self.path); self._ans(201)

    def do_PUT(self):
        if not self._auth(): return
        n = int(self.headers.get("Content-Length") or 0)
        data = self.rfile.read(n)
        Fake.files[self.path] = data[:-1] if Fake.truncate else data
        self.log.append(("PUT", unquote(self.path))); self._ans(201)

    def _sub(self, payload):
        self._ans(200, json.dumps({"subsonic-response": dict({"status": "ok"}, **payload)}).encode())

    def do_POST(self):
        # Navidrome's own API login (what the web UI uses): a JWT for /api/*.
        n = int(self.headers.get("Content-Length") or 0)
        body = json.loads(self.rfile.read(n) or b"{}")
        if urlsplit(self.path).path != "/auth/login" or body.get("username") != self.user \
                or body.get("password") != self.password:
            return self._ans(401)
        self._ans(200, json.dumps({"token": "jwt-ok"}).encode())

    def _native(self, u, q):
        if self.headers.get("x-nd-authorization") != "Bearer jwt-ok":
            return self._ans(401)
        parts = u.path.strip("/").split("/")      # api, playlist, <id>, tracks
        pl = Fake.playlists.get(parts[2]) if len(parts) == 4 and parts[1] == "playlist" else None
        if pl is None:
            return self._ans(404)
        Fake.native_calls += 1
        start, end = int(q.get("_start", ["0"])[0]), int(q.get("_end", ["0"])[0])
        rows = [{"id": str(k + 1), "mediaFileId": i, "missing": i in Fake.missing}
                for k, i in enumerate(pl["entry"])]
        body = json.dumps(rows[start:end]).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Total-Count", str(len(rows)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        u = urlsplit(self.path)
        q = parse_qs(u.query)
        if u.path.startswith("/api/"):
            return self._native(u, q)
        ep = u.path.rsplit("/", 1)[-1]
        token, salt = q.get("t", [""])[0], q.get("s", [""])[0]
        if hashlib.md5((self.password + salt).encode()).hexdigest() != token:
            return self._sub({"status": "failed", "error": {"code": 40, "message": "Wrong username or password"}})
        self.log.append((ep, u.query))
        if ep == "startScan":
            for p in list(Fake.files):
                rel = unquote(p)[len("/dav/"):]
                artist, album, fname = rel.split("/")
                title = os.path.splitext(fname)[0].split(" - ", 1)[-1]
                sid = "s-" + hashlib.sha1(rel.encode()).hexdigest()[:6]
                Fake.songs.setdefault(sid, {"id": sid, "title": title, "artist": artist, "album": album,
                                            "albumId": "al-" + album, "artistId": "ar-" + artist, "path": rel})
                Fake.missing.discard(sid)      # the file is back: the same id, no longer missing
            return self._sub({"scanStatus": {"scanning": True}})
        if ep == "getScanStatus":
            return self._sub({"scanStatus": {"scanning": False, "count": len(Fake.songs)}})
        if ep == "search3":
            query = q.get("query", [""])[0].lower()
            if int(q.get("artistCount", ["0"])[0]):
                arts = [{"id": i, "name": n} for n, i in Fake.artists.items() if n.lower() in query]
                return self._sub({"searchResult3": {"artist": arts}})
            if not query:
                # Navidrome lists the whole library with an empty query, in pages (song_index).
                off, cnt = int(q.get("songOffset", ["0"])[0]), int(q.get("songCount", ["20"])[0])
                Fake.index_calls += 1
                live = [s for s in Fake.songs.values() if s["id"] not in Fake.missing]
                return self._sub({"searchResult3": {"song": live[off:off + cnt]}})
            Fake.search_calls += 1
            hits = [s for s in Fake.songs.values() if s["title"].lower() in query and s["id"] not in Fake.missing]
            return self._sub({"searchResult3": {"song": hits}})
        if ep == "createPlaylist":
            pid = f"pl{len(Fake.playlists) + 1}"
            Fake.playlists[pid] = {"name": q.get("name", [""])[0], "entry": list(q.get("songId", []))}
            return self._sub({"playlist": {"id": pid, "name": Fake.playlists[pid]["name"]}})
        if ep == "getPlaylists":
            return self._sub({"playlists": {"playlist": [{"id": i, "name": v["name"], "songCount": len(v["entry"])}
                                                         for i, v in Fake.playlists.items()]}})
        if ep == "getPlaylist":
            pl = Fake.playlists.get(q.get("id", [""])[0])
            if pl is None:
                return self._sub({"status": "failed", "error": {"code": 70, "message": "not found"}})
            return self._sub({"playlist": {"id": q["id"][0], "songCount": len(pl["entry"]),
                                           "entry": [{"id": i} for i in pl["entry"] if i not in Fake.missing]}})
        if ep == "updatePlaylist":
            Fake.playlists[q["playlistId"][0]]["entry"] += q.get("songIdToAdd", [])
            return self._sub({})
        if ep == "star":
            for k in ("id", "albumId", "artistId"):
                Fake.starred[k] += q.get(k, [])
            return self._sub({})
        return self._sub({})


def song(vid, title, artist="Joji", album="Nectar", n=1):
    return {"id": vid, "uri": f"ytmusic:track:{vid}", "name": title, "artists": [{"name": artist}],
            "album": {"name": album, "id": "alb-" + album}, "duration_ms": 0, "track_number": n}


class FakeProv:
    """A YouTube Music provider: playlists / likes / albums / artists, and a
    "download" that writes a small file and keeps it like download_track_to."""
    name = "ytmusic"

    def __init__(self, user_store, tmp):
        self.offline = user_store
        self.tmp = tmp
        self.downloads = []
        self.pls = {}
        self.liked = []
        self.albums = {}
        self.artists = []

    def download_track_to(self, st, track):
        have = st.path_for(track["id"])
        if have:
            return have
        self.downloads.append(track["id"])
        f = os.path.join(self.tmp, track["id"] + ".opus")
        with open(f, "wb") as fh:
            fh.write(b"OggS" + track["id"].encode() * 20)
        return st.add(track, f, {"album": track["album"]["name"], "album_artists": [track["artists"][0]["name"]],
                                 "track_no": track.get("track_number") or 1})

    def playlist(self, pid):
        return {"name": "PL " + pid}

    def playlist_items(self, pid, limit=None, offset=0):
        return {"items": [{"track": t} for t in self.pls[pid]]}

    def saved_tracks(self, limit=None, offset=0):
        return {"items": [{"track": t} for t in self.liked]}

    def saved_albums(self, limit=None, offset=0):
        return {"items": [{"album": {"id": a, "name": a}} for a in self.albums]}

    def album_tracks(self, aid, limit=None, offset=0):
        return {"items": list(self.albums[aid])}

    def followed_artists(self, limit=None):
        return {"items": [{"name": n} for n in self.artists]}


def test_create_playlist_batches():
    """B11 (2026-11-27): createPlaylist goes in BATCH-sized requests too (URL length)."""
    api = NavidromeAPI("http://x", "u", "p", session=object())
    calls = []

    def call(ep, params=None):
        calls.append((ep, list(params or [])))
        return {"playlist": {"id": "pl9"}} if ep == "createPlaylist" else {}
    api.call = call
    ids = [f"s{i}" for i in range(api.BATCH * 2 + 5)]
    pid = api.create_playlist("Big", ids)
    sent = [v for ep, ps in calls for k, v in ps if k in ("songId", "songIdToAdd")]
    biggest = max(sum(1 for k, _ in ps if k in ("songId", "songIdToAdd")) for _, ps in calls)
    check("B11: a big playlist is created in batches, every song once, in order",
          pid == "pl9" and sent == ids and biggest <= api.BATCH and calls[0][0] == "createPlaylist",
          f"{len(calls)} calls, biggest {biggest}")


def main():
    test_create_playlist_batches()
    tmp = tempfile.mkdtemp()
    srv = HTTPServer(("127.0.0.1", 0), Fake)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_port}"
    reg_path = os.path.join(tmp, "reg.json")
    try:
        # -- registry ------------------------------------------------------ #
        r = UploadRegistry(base + "/dav", path=reg_path)
        r.mark("ytmusic:a", path="Joji/X/01 - A.opus", size=5, src={"name": "A", "artists": ["Joji"], "x": 1})
        r.set_playlist("spotify:pl:1", "pl9")
        r.save()
        r2 = UploadRegistry(base + "/dav", path=reg_path)
        check("registry persists tracks and playlists per server",
              r2.done("ytmusic:a") and r2.get("ytmusic:a")["src"] == {"name": "A", "artists": ["Joji"], "album": None,
                                                                       "duration_ms": None}
              and r2.playlist("spotify:pl:1") == "pl9", str(r2.get("ytmusic:a")))
        other = UploadRegistry("http://other/dav", path=reg_path)
        check("another WebDAV server has its own registry", not other.done("ytmusic:a"))
        os.remove(reg_path)
        check("delete temporaries: on by default, off when set", delete_temp_enabled({}) and
              not delete_temp_enabled({"navidrome_delete_temp": False}))

        # -- local files -------------------------------------------------- #
        music = os.path.join(tmp, "music")
        os.makedirs(os.path.join(music, "Joji", "Ballads"))
        f1 = os.path.join(music, "Joji", "Ballads", "01 - Slow.flac")
        f2 = os.path.join(music, "Joji", "Ballads", "notes.txt")
        for f in (f1, f2):
            with open(f, "wb") as fh:
                fh.write(b"fLaC" + b"x" * 50)
        tracks = [{"id": "h1", "name": "Slow Dancing", "artists": [{"name": "Joji"}],
                   "album": {"name": "Ballads 1"}, "track_number": 2, "disc_number": 1,
                   "_path": f1, "_album_artist": "Joji"},
                  {"id": "h2", "name": "notes", "artists": [{"name": "Joji"}], "album": {"name": "(no album)"},
                   "_path": f2}]
        reg = UploadRegistry(base + "/dav", path=reg_path)
        src = LocalUploadSource(tracks, reg)
        dav = WebDAVClient(base + "/dav", "u", "p")
        res = uploader.upload_pending(src, dav)
        check("local file uploaded at Artist/Album/NN - Title from its tags; a non-audio file is left out",
              res["uploaded"] == 1 and res["not_ready"] == 1
              and "/dav/Joji/Ballads%201/02%20-%20Slow%20Dancing.flac" in Fake.files, f"{res} {list(Fake.files)}")
        check("the local file is untouched", open(f1, "rb").read() == b"fLaC" + b"x" * 50)
        res = uploader.upload_pending(LocalUploadSource(tracks, UploadRegistry(base + "/dav", path=reg_path)), dav)
        check("second run (registry reloaded): nothing re-sent", res["uploaded"] == 0 and res["skipped"] == 0, str(res))
        os.remove(reg_path)
        res = uploader.upload_pending(LocalUploadSource(tracks, UploadRegistry(base + "/dav", path=reg_path)), dav)
        check("registry lost: the HEAD with the same size skips it", res["uploaded"] == 0 and res["skipped"] == 1, str(res))

        # -- the API ------------------------------------------------------ #
        api = NavidromeAPI(base, "u", "p", sleep=lambda s: None)
        check("startScan + wait_scan", api.start_scan() and api.wait_scan(timeout=5))
        Fake.songs["s-old"] = {"id": "s-old", "title": "Glimpse of Us", "artist": "Joji", "album": "SMITHEREENS",
                               "albumId": "al-SM", "path": "x"}
        hit = api.find_song({"name": "Glimpse of Us", "artists": ["Joji"], "album": "SMITHEREENS", "duration_ms": 0})
        check("find_song: same title + artist is accepted", hit and hit["id"] == "s-old", str(hit))
        miss = api.find_song({"name": "Glimpse of Us", "artists": ["Someone Else"], "album": "", "duration_ms": 0})
        check("find_song: a cover by another artist is not", miss is None, str(miss))
        bad = NavidromeAPI(base, "u", "wrong")
        check("wrong Subsonic password: start_scan False, no exception", bad.start_scan() is False)

        # -- the import --------------------------------------------------- #
        user_store = OfflineStore("ytmusic", root=os.path.join(tmp, "user"))
        staging = OfflineStore("navidrome-staging", root=os.path.join(tmp, "staging"))
        prov = FakeProv(user_store, tmp)
        mine = song("v-mine", "Run", album="Nectar", n=4)
        fu = os.path.join(tmp, "mine.opus")
        with open(fu, "wb") as fh:
            fh.write(b"OggS" + b"m" * 77)
        user_file = user_store.add(mine, fu, {"album": "Nectar", "album_artists": ["Joji"], "track_no": 4})
        pl = [song("v1", "Sanctuary", n=1), mine, song("v2", "Gimme Love", n=2),
              song("v-old", "Glimpse of Us", album="SMITHEREENS")]
        prov.pls["PLx"] = pl
        reg = UploadRegistry(base + "/dav", path=reg_path)
        msgs = []
        imp = NavidromeImporter(prov, dav, reg, api=api, staging=staging, delete_temp=True,
                                progress=msgs.append)
        out = imp.run([{"kind": "yt_playlist", "id": "PLx", "name": "Mix"}])
        s = out["summary"]
        check("import: only the two missing songs are downloaded", sorted(prov.downloads) == ["v1", "v2"],
              str(prov.downloads))
        check("import: the user's download is uploaded from its own file and kept",
              s["from_downloads"] == 1 and os.path.isfile(user_file) and user_store.has("v-mine")
              and (user_store.entry_info("v-mine") or {}).get("uploaded"), str(s))
        check("import: the song already on the server is not downloaded", s["on_server"] == 1, str(s))
        check("import: temporary copies deleted after a verified upload",
              s["deleted_temp"] == 2 and not staging.has("v1") and not staging.has("v2")
              and not [f for f in os.listdir(os.path.join(tmp, "staging")) if f.endswith(".opus")], str(s))
        pid = reg.playlist("ytmusic:pl:PLx")
        entry = (Fake.playlists.get(pid) or {}).get("entry") or []
        check("import: playlist created on Navidrome, 4 songs in the playlist's order",
              pid and len(entry) == 4 and entry[3] == "s-old"
              and [Fake.songs[i]["title"] for i in entry] == ["Sanctuary", "Run", "Gimme Love", "Glimpse of Us"],
              f"{pid} {entry}")
        check("report carries seconds per phase (to see what is slow)",
              {"download + tags (yt-dlp)", "upload (WebDAV)", "Navidrome scan"} <= set(out.get("timings") or {}), str(out.get("timings")))
        check("import: Navidrome was asked to rescan", any(x[0] == "startScan" for x in Fake.log))
        check("progress messages are plain text (no markup)", msgs and not any("[b]" in m for m in msgs))
        n_put = len([x for x in Fake.log if x[0] == "PUT"])
        prov.downloads.clear()
        prov.pls["PLx"] = pl + [song("v3", "Ew", n=3)]
        out = NavidromeImporter(prov, dav, UploadRegistry(base + "/dav", path=reg_path), api=api,
                                staging=staging).run([{"kind": "yt_playlist", "id": "PLx", "name": "Mix"}])
        entry = Fake.playlists[pid]["entry"]
        check("second run: only the new song is downloaded and added, same playlist",
              prov.downloads == ["v3"] and len(entry) == 5 and len(Fake.playlists) == 1
              and len([x for x in Fake.log if x[0] == "PUT"]) == n_put + 1, f"{prov.downloads} {entry}")

        # 2026-11-26: the registry is lost (new file): the playlist already on the server is REUSED by
        # name, not created a second time; two different sources with the same name stay two playlists.
        reg2 = os.path.join(tmp, "reg_lost.json")
        prov.downloads.clear()
        n_pl = len(Fake.playlists)
        out = NavidromeImporter(prov, dav, UploadRegistry(base + "/dav", path=reg2), api=api,
                                staging=staging).run([{"kind": "yt_playlist", "id": "PLx", "name": "Mix"}])
        check("lost registry: the same-name playlist is reused, not duplicated",
              len(Fake.playlists) == n_pl and "reused" in out["items"][0]["result"]
              and UploadRegistry(base + "/dav", path=reg2).playlist("ytmusic:pl:PLx") == pid, str(out["items"]))
        check("lost registry: nothing is added twice", len(Fake.playlists[pid]["entry"]) == len(set(Fake.playlists[pid]["entry"])),
              str(Fake.playlists[pid]["entry"]))
        prov.pls["PLa"] = [song("v1", "Sanctuary", n=1)]
        prov.pls["PLb"] = [song("v2", "Gimme Love", n=2)]
        sel = [{"kind": "yt_playlist", "id": "PLa", "name": "Twin"}, {"kind": "yt_playlist", "id": "PLb", "name": "Twin"}]
        NavidromeImporter(prov, dav, UploadRegistry(base + "/dav", path=reg_path), api=api, staging=staging).run(sel)
        twins = [v for v in Fake.playlists.values() if v["name"] == "Twin"]
        check("two playlists with the same name: two playlists, one song each, none merged",
              len(twins) == 2 and sorted(len(t["entry"]) for t in twins) == [1, 1]
              and twins[0]["entry"] != twins[1]["entry"], str(twins))
        for path_ in (reg_path, os.path.join(tmp, "reg_lost2.json")):     # normal rerun, and rerun with a lost registry
            NavidromeImporter(prov, dav, UploadRegistry(base + "/dav", path=path_), api=api, staging=staging).run(sel)
            twins = [v for v in Fake.playlists.values() if v["name"] == "Twin"]
            check(f"re-import ({os.path.basename(path_)}): still two Twin playlists, nothing lost or added twice",
                  len(twins) == 2 and sorted(len(t["entry"]) for t in twins) == [1, 1], str(twins))

        # 2026-11-26: optional suffix « (2)», « (3)»… for same-name playlists of other sources.
        check("suffix setting: off by default, on only when set",
              not suffix_same_name_enabled({}) and not suffix_same_name_enabled({"navidrome_suffix_same_name": "x"})
              and suffix_same_name_enabled({"navidrome_suffix_same_name": True}))
        prov.pls["PLc"] = [song("v1", "Sanctuary", n=1)]
        prov.pls["PLd"] = [song("v2", "Gimme Love", n=2)]
        prov.pls["PLe"] = [song("v3", "Ew", n=3)]
        sel3 = [{"kind": "yt_playlist", "id": p, "name": "Trio"} for p in ("PLc", "PLd", "PLe")]
        out = NavidromeImporter(prov, dav, UploadRegistry(base + "/dav", path=reg_path), api=api, staging=staging,
                                suffix_same_name=True).run(sel3)
        trio = sorted(v["name"] for v in Fake.playlists.values() if v["name"].startswith("Trio"))
        check("suffix on: «Trio», «Trio (2)», «Trio (3)»", trio == ["Trio", "Trio (2)", "Trio (3)"], f"{trio} {out['items']}")
        for path_ in (reg_path, os.path.join(tmp, "reg_lost3.json")):
            NavidromeImporter(prov, dav, UploadRegistry(base + "/dav", path=path_), api=api, staging=staging,
                              suffix_same_name=True).run(sel3)
            trio = sorted(v["name"] for v in Fake.playlists.values() if v["name"].startswith("Trio"))
            check(f"suffix on, re-import ({os.path.basename(path_)}): still the same three, none merged",
                  trio == ["Trio", "Trio (2)", "Trio (3)"]
                  and all(len(v["entry"]) == 1 for v in Fake.playlists.values() if v["name"].startswith("Trio")), str(trio))

        # keep temporaries when the option is off
        prov.pls["PLk"] = [song("v4", "Afterthought", n=5)]
        v4 = "v4"
        out = NavidromeImporter(prov, dav, UploadRegistry(base + "/dav", path=reg_path), api=api, staging=staging,
                                delete_temp=False).run([{"kind": "yt_playlist", "id": "PLk", "name": "Keep"}])
        check("report counts the copy kept in Downloaded", out["summary"]["kept_in_downloads"] == 1, str(out["summary"]))
        check("option off: the copy is moved into YouTube Music's Downloaded (visible there), marked as uploaded",
              not staging.has("v4") and user_store.has("v4") and v4 not in user_store.not_uploaded()
              and os.path.isfile(user_store.path_for("v4")), f"{staging.ids()} {user_store.ids()}")

        # downloads that start failing one after another (network down): the job stops, says why, and the
        # playlist is still made with what arrived (2026-11-25: 302 failures, no playlist at all)
        from spt_tui.providers.base import ProviderError
        class FailingProv(FakeProv):
            def download_track_to(self, st, track):
                if track["id"] in ("f1", "f2"):
                    return super().download_track_to(st, track)
                raise ProviderError("Download failed (network down)")
        fprov = FailingProv(user_store, tmp)
        fprov.pls["PLf"] = [song(f"f{i}", f"Fail Song {i}", n=i) for i in range(1, 15)]
        out = NavidromeImporter(fprov, dav, UploadRegistry(base + "/dav", path=reg_path), api=api,
                                staging=staging).run([{"kind": "yt_playlist", "id": "PLf", "name": "Falling"},
                                       {"kind": "yt_playlist", "id": "PLg", "name": "Never reached"}])
        check("the playlist that was never reached is listed in the report as not started",
              any(i["name"] == "Never reached" and "not started" in i["result"] for i in out["items"]), str(out["items"]))
        fpid = UploadRegistry(base + "/dav", path=reg_path).playlist("ytmusic:pl:PLf")
        check("8 failures in a row stop the job with a reason (not 300 failures)",
              out["aborted"] and "in a row" in out["aborted"] and out["summary"]["failed"] == NavidromeImporter.MAX_FAILS_IN_A_ROW,
              str(out["aborted"]) + str(out["summary"]))
        check("stopped by an error: the playlist is made anyway with the songs that arrived",
              fpid and len((Fake.playlists.get(fpid) or {}).get("entry") or []) >= 1, f"{fpid} {Fake.playlists.get(fpid)}")

        # 2026-11-26: the real yt-dlp reason per song reaches the report (failures) and the summary
        from spt_tui.providers.base import ProviderError as _PE
        class ReasonProv(FakeProv):
            calls = {}
            def download_track_to(self, st, track):
                ReasonProv.calls[track["id"]] = ReasonProv.calls.get(track["id"], 0) + 1
                if track["id"] == "r1":
                    err = _PE("Download failed (unavailable): Video unavailable"); err.reason = "unavailable"; raise err
                if track["id"] == "r2":
                    raise RuntimeError("HTTP Error 429: Too Many Requests")
                return super().download_track_to(st, track)
        rprov = ReasonProv(user_store, tmp)
        rprov.pls["PLr1"] = [song("r1", "Gone", n=1), song("r2", "Slow Down", n=2), song("r3", "Fine", n=3)]
        rprov.pls["PLr2"] = [song("r1", "Gone", n=1)]
        out = NavidromeImporter(rprov, dav, UploadRegistry(base + "/dav", path=reg_path), api=api, staging=staging) \
            .run([{"kind": "yt_playlist", "id": "PLr1", "name": "Reasons"}, {"kind": "yt_playlist", "id": "PLr2", "name": "Reasons 2"}])
        f1 = out["items"][0]["failures"]
        check("report: each failed song has its video id and the real reason",
              {(f["video_id"], f["reason"]) for f in f1} == {("r1", "unavailable"), ("r2", "rate_limit")}
              and "Video unavailable" in [f for f in f1 if f["video_id"] == "r1"][0]["detail"], str(f1))
        check("summary counts the reasons (the same song in two lists counts in both)",
              out["summary"]["fail_reasons"] == {"unavailable": 2, "rate_limit": 1} and out["summary"]["failed"] == 3,
              str(out["summary"]))
        check("a song that failed is not downloaded again for the next list of the same run",
              ReasonProv.calls.get("r1") == 1, str(ReasonProv.calls))
        from spt_tui.youtube import download_reasons as _dr
        check("the card line groups the reasons", _dr.summarize(out["summary"]["fail_reasons"]).startswith("2 unavailable"),
              _dr.summarize(out["summary"]["fail_reasons"]))

        # Verification 2026-11-26: songs that already failed in an earlier list are NOT new attempts, so
        # they must not count towards MAX_FAILS_IN_A_ROW (8 of them in a row stopped the whole job).
        class GoneProv(FakeProv):
            def download_track_to(self, st, track):
                if track["id"].startswith("g"):
                    raise _PE("Download failed (unavailable): Video unavailable")
                return super().download_track_to(st, track)
        gprov = GoneProv(user_store, tmp)
        mixed = []
        for i in range(1, 9):
            mixed += [song(f"g{i}", f"Gone {i}", n=i), song(f"ok{i}", f"Okay {i}", n=i)]
        gprov.pls["PLg1"] = mixed
        gprov.pls["PLg2"] = [song(f"g{i}", f"Gone {i}", n=i) for i in range(1, 9)] + [song("ok9", "Okay 9", n=9)]
        out = NavidromeImporter(gprov, dav, UploadRegistry(base + "/dav", path=reg_path), api=api, staging=staging) \
            .run([{"kind": "yt_playlist", "id": "PLg1", "name": "Gone A"}, {"kind": "yt_playlist", "id": "PLg2", "name": "Gone B"}])
        check("8 songs that already failed in an earlier list do not stop the job (no new attempt was made)",
              not out["aborted"] and out["summary"]["failed"] == 16 and "ok9" in gprov.downloads,
              f"{out['aborted']} {out['summary']} {gprov.downloads}")

        # Verification 2026-11-26: reuse by name never adopts another user's public playlist.
        from spt_tui.navidrome.navidrome import NavidromeAPI as _NA
        class _ListAPI(_NA):
            def call(self, endpoint, params=None):
                return {"playlists": {"playlist": [{"id": "x1", "name": "Mix", "owner": "someone"},
                                                   {"id": "x2", "name": "Mix", "owner": "Me"},
                                                   {"id": "x3", "name": "Mix"}, {"id": "x4", "name": "Other", "owner": "me"}]}}
        la = _ListAPI.__new__(_ListAPI); la.user = "me"
        check("find_playlists: only our own (or ownerless) playlists with that exact name",
              la.find_playlists("Mix") == ["x2", "x3"], str(la.find_playlists("Mix")))

        # 2026-11-26: «Retry only the failures»: 3 of 5 fail, then a retry from the report alone
        from spt_tui.navidrome.navidrome_import import retry_items, count_retryable
        bad = {"y2", "y3", "y5"}
        class CycleProv(FakeProv):
            def download_track_to(self, st, track):
                if track["id"] in bad:
                    raise _PE("Download failed (unavailable): Video unavailable")
                return super().download_track_to(st, track)
        yprov = CycleProv(user_store, tmp)
        yprov.pls["PLy"] = [song(f"y{i}", f"Cycle Song {i}", n=i) for i in range(1, 6)]
        out1 = NavidromeImporter(yprov, dav, UploadRegistry(base + "/dav", path=reg_path), api=api, staging=staging) \
            .run([{"kind": "yt_playlist", "id": "PLy", "name": "Cycle"}])
        import json as _json
        out1 = _json.loads(_json.dumps(out1))              # as read back from the report file
        ypid = UploadRegistry(base + "/dav", path=reg_path).playlist("ytmusic:pl:PLy")
        check("retry setup: 3 failed, 2 in the playlist, the report can retry the 3",
              out1["summary"]["failed"] == 3 and count_retryable(out1) == 3
              and len(Fake.playlists[ypid]["entry"]) == 2, str(out1["summary"]))
        bad.clear()
        yprov.downloads.clear()
        n_pls = len(Fake.playlists)
        yprov.reads = 0
        orig_items = yprov.playlist_items
        def counting(*a, **k):
            yprov.reads += 1
            return orig_items(*a, **k)
        yprov.playlist_items = counting
        out2 = NavidromeImporter(yprov, dav, UploadRegistry(base + "/dav", path=reg_path), api=api, staging=staging) \
            .run([], retry=retry_items(out1))
        check("retry: 0 failures now, only the 3 failed songs downloaded, the playlist was not read again",
              out2["summary"]["failed"] == 0 and sorted(yprov.downloads) == ["y2", "y3", "y5"] and yprov.reads == 0,
              f"{out2['summary']} {yprov.downloads}")
        check("retry: the SAME playlist now has all 5 songs, no second playlist was created",
              len(Fake.playlists) == n_pls and len(Fake.playlists[ypid]["entry"]) == 5
              and len(set(Fake.playlists[ypid]["entry"])) == 5, str(Fake.playlists[ypid]))
        check("retry: nothing left to retry", count_retryable(out2) == 0)

        # 2026-11-26: a retry that is STOPPED keeps the songs it never reached; the count is per song.
        from spt_tui.navidrome.navidrome_import import compact_track
        def frec(vid, name):
            return {"title": name, "video_id": vid, "reason": "unavailable", "detail": "x",
                    "track": compact_track(song(vid, name, n=1))}
        old_report = {"items": [
            {"kind": "playlist", "name": "RA", "retry_key": "ytmusic:pl:RA",
             "failures": [frec("z1", "Zed 1"), frec("z2", "Zed 2"), frec("z3", "Zed 3")]},
            {"kind": "playlist", "name": "RB", "retry_key": "ytmusic:pl:RB",
             "failures": [frec("z4", "Zed 4"), frec("z1", "Zed 1")]}]}
        check("count_retryable counts each song once (z1 is in two lists)", count_retryable(old_report) == 4,
              str(count_retryable(old_report)))
        stop = __import__("threading").Event()
        def prog(m):
            if "RA 2/3" in m:
                stop.set()
        out3 = NavidromeImporter(yprov, dav, UploadRegistry(base + "/dav", path=reg_path), api=api, staging=staging,
                                 cancel=stop, progress=prog).run([], retry=retry_items(old_report))
        left = {t["id"] for i in retry_items(out3) for t in i["tracks"]}
        check("stopped retry: the unreached songs (z3 of RA, all of RB) are still in the report to retry",
              out3["cancelled"] and {"z3", "z4"} <= left and "z1" not in
              {t["id"] for i in retry_items(out3) if i["name"] == "RA" for t in i["tracks"]},
              f"{left} {[(i.get('name'), i.get('result')) for i in out3['items']]}")
        check("stopped retry: the old reason is kept and marked not_reached",
              all(f.get("reason") == "unavailable" and f.get("not_reached")
                  for i in out3["items"] for f in i.get("failures") or []), str(out3["items"]))

        # the user cancels half-way: the playlist is still made with what already arrived
        import threading as _th
        cancel_ev = _th.Event()
        class CancelProv(FakeProv):
            def download_track_to(self, st, track):
                if track["id"] == "c3":
                    cancel_ev.set()
                return super().download_track_to(st, track)
        cprov = CancelProv(user_store, tmp)
        cprov.pls["PLq"] = [song(f"c{i}", f"Cancel Song {i}", n=i) for i in range(1, 7)]
        out = NavidromeImporter(cprov, dav, UploadRegistry(base + "/dav", path=reg_path), api=api, staging=staging,
                                cancel=cancel_ev).run([{"kind": "yt_playlist", "id": "PLq", "name": "Cancelled"}])
        qpid = UploadRegistry(base + "/dav", path=reg_path).playlist("ytmusic:pl:PLq")
        check("cancelled by the user: marked cancelled, and the playlist exists with what arrived",
              out["cancelled"] and qpid and len((Fake.playlists.get(qpid) or {}).get("entry") or []) >= 2,
              f"{out['cancelled']} {qpid} {Fake.playlists.get(qpid)}")

        # a cut upload: never deleted, reported
        Fake.truncate = True
        prov.pls["PLc"] = [song("v5", "Yeah Right", n=6)]
        out = NavidromeImporter(prov, dav, UploadRegistry(base + "/dav", path=reg_path), api=api,
                                staging=staging).run([{"kind": "yt_playlist", "id": "PLc", "name": "Cut"}])
        Fake.truncate = False
        check("size differs on the server: not marked, temporary copy NOT deleted",
              staging.has("v5") and out["summary"]["failed"] == 1
              and not UploadRegistry(base + "/dav", path=reg_path).done("ytmusic:v5"), str(out["summary"]))

        # liked -> stars, artists -> stars when on the server, albums -> upload + star
        prov.liked = [song("v1", "Sanctuary")]
        prov.artists = ["Joji", "Nobody Here"]
        prov.albums = {"alb1": [song("v6", "Daylight", album="Daylight", n=1)]}
        out = NavidromeImporter(prov, dav, UploadRegistry(base + "/dav", path=reg_path), api=api, staging=staging) \
            .run([{"kind": "yt_liked"}, {"kind": "yt_artists"}, {"kind": "yt_albums"}])
        check("liked songs starred on the server", Fake.starred["id"] and
              Fake.songs[Fake.starred["id"][0]]["title"] == "Sanctuary", str(Fake.starred))
        check("followed artists: only the one the server has is starred",
              Fake.starred["artistId"] == ["ar-joji"], str(Fake.starred))
        check("saved album: its songs uploaded and the album starred",
              "v6" in prov.downloads and "al-Daylight" in Fake.starred["albumId"], str(Fake.starred))
        alb = [i for i in out["items"] if i["kind"] == "albums"][0]
        check("saved albums: the report tells albums apart from songs (2026-11-26)",
              alb["albums"] == 1 and alb["songs"] == 1 and "1 albums starred (1 songs)" in alb["result"], str(alb))

        # Spotify: matched through the matcher, never downloaded from Spotify
        class Src:
            def playlist_tracks(self, pid):
                return [{"id": "sp1", "name": "Pixelated Kisses", "artists": ["Joji"], "album": "", "duration_ms": 0},
                        {"id": "sp2", "name": "Nothing Like It", "artists": ["Nobody"], "album": "", "duration_ms": 0}]

        class Matcher:
            def match_track(self, src):
                if src["id"] == "sp1":
                    return {"status": "matched", "track": song("v7", "Pixelated Kisses", n=7)}
                return {"status": "not_found", "track": None}

            def save(self): pass
        prov.downloads.clear()
        out = NavidromeImporter(prov, dav, UploadRegistry(base + "/dav", path=reg_path), api=api, staging=staging,
                                source=Src(), matcher=Matcher()).run([{"kind": "playlist", "id": "SP", "name": "From Spotify"}])
        pid2 = UploadRegistry(base + "/dav", path=reg_path).playlist("spotify:pl:SP")
        check("Spotify playlist: matched song downloaded from YouTube Music, playlist created, unmatched reported",
              prov.downloads == ["v7"] and pid2 and len(Fake.playlists[pid2]["entry"]) == 1
              and out["summary"]["not_matched"] == 1, f"{prov.downloads} {out['summary']}")

        # cancel and fatal error
        ev = threading.Event()
        ev.set()
        prov.pls["PLz"] = [song("v8", "Slow Dancing in the Dark", n=8)]
        prov.downloads.clear()
        out = NavidromeImporter(prov, dav, UploadRegistry(base + "/dav", path=reg_path), api=api, staging=staging,
                                cancel=ev).run([{"kind": "yt_playlist", "id": "PLz", "name": "Z"}])
        check("cancel (Esc): stops before downloading, reported as cancelled",
              out["cancelled"] and not prov.downloads, str(out))
        out = NavidromeImporter(prov, WebDAVClient(base + "/dav", "u", "wrong"),
                                UploadRegistry(base + "/dav", path=reg_path), api=api,
                                staging=staging).run([{"kind": "yt_playlist", "id": "PLz", "name": "Z"}])
        check("WebDAV refuses the password: the import stops with the reason",
              out["aborted"] and "refused" in out["aborted"] and not out["cancelled"], str(out["aborted"]))
        text = open(reg_path).read()
        check("no secret in the registry file", "password" not in text and "wrong" not in text
              and '"t":' not in text and '"s":' not in text)
        out = NavidromeImporter(prov, dav, UploadRegistry(base + "/dav", path=reg_path), api=None,
                                staging=staging).run([{"kind": "yt_playlist", "id": "PLz", "name": "Z"}])
        check("no Subsonic server: songs uploaded, the result says playlists need it",
              out["summary"]["uploaded"] == 1 and "Subsonic" in out["items"][0]["result"], str(out["items"]))
    finally:
        srv.shutdown()
    okc = sum(1 for _, c, _ in RESULTS if c)
    print(f"{okc}/{len(RESULTS)} checks passed")
    sys.exit(0 if okc == len(RESULTS) else 1)


if __name__ == "__main__":
    main()
