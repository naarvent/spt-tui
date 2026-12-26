"""WebDAV upload to Navidrome: remote paths, the WebDAV client against a fake
local server, the store bookkeeping and startScan. No network, no real server."""
import _isolate  # noqa: F401  (private data dir; before any spt_tui import)
import os, sys, tempfile, threading, json
from http.server import BaseHTTPRequestHandler, HTTPServer
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from spt_tui.navidrome import uploader
from spt_tui.navidrome.uploader import WebDAVClient, UploadError, remote_path
from spt_tui.library.offline import OfflineStore

RESULTS = []
def check(name, cond, detail=""):
    RESULTS.append((name, bool(cond), detail))
    print(("PASS" if cond else "FAIL") + f" - {name} " + ("" if cond else f":: {detail}"))


class FakeDav(BaseHTTPRequestHandler):
    files, dirs, log = {}, {"/dav"}, []
    user, password = "u", "p"
    def log_message(self, *a): pass
    def _auth(self):
        import base64
        want = "Basic " + base64.b64encode(f"{self.user}:{self.password}".encode()).decode()
        if self.headers.get("Authorization") != want:
            self.send_response(401); self.send_header("Content-Length", "0"); self.end_headers(); return False
        return True
    def _ans(self, code, body=b""):
        self.send_response(code); self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)
    def do_PROPFIND(self):
        if self._auth(): self._ans(207)
    def do_HEAD(self):
        # Like a real server: HEAD gives the stored file's size (D15 compares it).
        if not self._auth(): return
        if self.path in self.files:
            self.send_response(200); self.send_header("Content-Length", str(len(self.files[self.path]))); self.end_headers()
        else:
            self._ans(404)
    def do_MKCOL(self):
        if not self._auth(): return
        self.log.append(("MKCOL", self.path))
        if self.path in self.dirs: return self._ans(405)
        self.dirs.add(self.path); self._ans(201)
    def do_PUT(self):
        if not self._auth(): return
        n = int(self.headers.get("Content-Length") or 0)
        self.files[self.path] = self.rfile.read(n)
        self.log.append(("PUT", self.path)); self._ans(201)
    def do_GET(self):          # fake Navidrome: /rest/startScan
        if self.path.startswith("/rest/startScan"):
            self.log.append(("SCAN", self.path))
            self._ans(200, json.dumps({"subsonic-response": {"status": "ok"}}).encode())
        else:
            self._ans(404)


def main():
    # remote paths
    tr = {"id": "v1", "name": "TEST DRIVE", "artists": [{"name": "Joji"}, {"name": "B"}], "album": {"name": "-"}}
    check("single without album -> Artist/Singles/Title.ext, no number",
          remote_path(tr, {}, "v1.opus") == "Joji/Singles/TEST DRIVE.opus", remote_path(tr, {}, "v1.opus"))
    check("the album '?' is a real album: folder with the full-width ?, not Singles",
          remote_path(tr, {"album": "?", "track_no": 3}, "v1.opus") == "Joji/\uff1f/03 - TEST DRIVE.opus")
    info = {"album": "BALLADS 1", "album_artists": ["Joji"], "track_no": 3}
    check("album track -> Artist/Album/NN - Title.ext",
          remote_path(tr, info, "v1.opus") == "Joji/BALLADS 1/03 - TEST DRIVE.opus")
    check("multi-disc album -> Artist/Album/D-NN - Title.ext",
          remote_path(tr, dict(info, disc_no=2, disc_total=2), "v1.opus") == "Joji/BALLADS 1/2-03 - TEST DRIVE.opus")
    check("disc 1 of 1 -> plain NN", remote_path(tr, dict(info, disc_no=1, disc_total=1), "v1.opus") == "Joji/BALLADS 1/03 - TEST DRIVE.opus")
    p = remote_path({"name": "a/b: c?", "artists": [{"name": "../x"}]}, {"album": "..\\y"}, "z.m4a")
    check("no '..' or separators in any component", ".." not in p.split("/") and p.count("/") == 2, p)

    srv = HTTPServer(("127.0.0.1", 0), FakeDav)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_port}"
    try:
        bad = WebDAVClient(base + "/dav", "u", "wrong")
        raised = False
        try: bad.check()
        except UploadError as e: raised = "refused" in str(e)
        check("wrong password -> clear error", raised)
        raised = False
        try: WebDAVClient("ftp://x")
        except UploadError: raised = True
        check("non-http URL refused", raised)
        raised = False
        try: WebDAVClient("http://127.0.0.1:1/dav", "u", "p", timeout=2).check()
        except UploadError as e: raised = "Could not reach" in str(e)
        check("unreachable server -> clear error (no URL leaked)", raised)

        cl = WebDAVClient(base + "/dav", "u", "p")
        cl.check()
        tmp = tempfile.mkdtemp()
        store = OfflineStore("x", root=os.path.join(tmp, "s"))
        for i, name in enumerate(["Uno", "Dos ñ"]):
            f = os.path.join(tmp, f"{i}.opus"); open(f, "wb").write(b"OggS" + bytes([i]) * 100)
            store.add({"id": f"v{i}", "name": name, "artists": [{"name": "Joji"}], "album": {"name": "A B"},
                       "duration_ms": 1000}, f, {"album": "A B", "album_artists": ["Joji"], "track_no": i + 1})
        check("both pending", store.not_uploaded() == ["v0", "v1"])
        res = uploader.upload_pending(store, cl, scan=lambda: uploader.start_scan(base, "u", "p"))
        check("uploaded 2, scanned", res["uploaded"] == 2 and res["scanned"] and not res["failed"], str(res))
        check("files at Artist/Album/NN - Title (quoted in the URL)",
              "/dav/Joji/A%20B/01%20-%20Uno.opus" in FakeDav.files and "/dav/Joji/A%20B/02%20-%20Dos%20%C3%B1.opus" in FakeDav.files,
              str(list(FakeDav.files)))
        check("content intact", FakeDav.files["/dav/Joji/A%20B/01%20-%20Uno.opus"].startswith(b"OggS"))
        check("folders created level by level, once each",
              [x for x in FakeDav.log if x[0] == "MKCOL"] == [("MKCOL", "/dav/Joji"), ("MKCOL", "/dav/Joji/A%20B")],
              str([x for x in FakeDav.log if x[0] == "MKCOL"]))
        check("startScan called with token+salt (no plain password)",
              any(x[0] == "SCAN" and "t=" in x[1] and "s=" in x[1] and "p=p" not in x[1] for x in FakeDav.log))
        check("marked as uploaded, persisted", store.not_uploaded() == []
              and OfflineStore("x", root=os.path.join(tmp, "s")).entry_info("v0")["uploaded"]["path"] == "Joji/A B/01 - Uno.opus")
        n_put = len([x for x in FakeDav.log if x[0] == "PUT"])
        res = uploader.upload_pending(store, cl)
        check("nothing pending: nothing sent", res["uploaded"] == 0 and len([x for x in FakeDav.log if x[0] == "PUT"]) == n_put)
        # file already on the server (e.g. uploaded from another machine): skipped, marked
        store.entry_info("v0")
        store._load()["v0"].pop("uploaded"); store.save()
        res = uploader.upload_pending(store, WebDAVClient(base + "/dav", "u", "p"))
        check("already on the server: skipped, not re-sent", res["skipped"] == 1 and res["uploaded"] == 0
              and len([x for x in FakeDav.log if x[0] == "PUT"]) == n_put, str(res))
        # a copy a server cannot read (untagged .webm) is never sent nor marked
        wst = OfflineStore("w", root=os.path.join(tmp, "w"), tag_files=True)
        wf = os.path.join(tmp, "raw.webm"); open(wf, "wb").write(b"not really audio" * 10)
        wst.add({"id": "w1", "name": "Raw", "artists": [{"name": "Joji"}], "album": {"name": "A"}, "duration_ms": 1}, wf)
        n_put = len([x for x in FakeDav.log if x[0] == "PUT"])
        res = uploader.upload_pending(wst, WebDAVClient(base + "/dav", "u", "p"))
        check("untagged .webm: not uploaded, not marked, reported as not ready",
              res["uploaded"] == 0 and res["not_ready"] == 1 and wst.not_uploaded() == ["w1"]
              and not wst.ready_for_upload("w1") and len([x for x in FakeDav.log if x[0] == "PUT"]) == n_put, str(res))
        check("startScan failure is False, never raises", uploader.start_scan("http://127.0.0.1:1", "u", "p", timeout=1) is False)
        res = uploader.upload_pending(store, WebDAVClient(base + "/dav", "u", "wrong"), only=["v0"])
        check("auth error stops the run and is reported", res["failed"] and "refused" in res["failed"][0][1], str(res))
        # one dropped connection in the middle of a long upload must not stop the whole import
        class Flaky:
            def __init__(s, fails): s.fails, s.calls, s.pos = fails, 0, []
            auth = None; verify = True
            def request(s, method, url, **kw):
                s.calls += 1
                d = kw.get("data")
                if d is not None: s.pos.append(d.tell()); d.read(3)       # consume: a retry must rewind
                if s.calls <= s.fails: raise ConnectionError("dropped")
                class R: status_code = 201; headers = {}
                return R()
        import tempfile as _tf
        fp = os.path.join(_tf.mkdtemp(), "a.opus"); open(fp, "wb").write(b"OggSxxxxxxxx")
        waits = []
        c1 = WebDAVClient(base + "/dav", "u", "p", session=Flaky(2)); c1._sleep = waits.append; c1._made.add("")
        c1.put("a.opus", fp)
        check("a dropped connection is retried (waits 2 s, 6 s) and the upload starts again from byte 0",
              c1.session.calls == 3 and waits == [2.0, 6.0] and set(c1.session.pos) == {0}, f"{c1.session.calls} {waits} {c1.session.pos}")
        waits.clear()
        c2 = WebDAVClient(base + "/dav", "u", "p", session=Flaky(99)); c2._sleep = waits.append; c2._made.add("")
        try:
            c2.put("a.opus", fp); err = None
        except UploadError as e:
            err = e
        check("still down after the retries: fatal 'Could not reach', 4 attempts",
              err is not None and err.fatal and c2.session.calls == 4 and len(waits) == 3, f"{err} {c2.session.calls}")
    finally:
        srv.shutdown()
    okc = sum(1 for _, c, _ in RESULTS if c)
    print(f"{okc}/{len(RESULTS)} checks passed")
    sys.exit(0 if okc == len(RESULTS) else 1)


if __name__ == "__main__":
    main()
