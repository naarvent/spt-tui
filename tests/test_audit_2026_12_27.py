"""A file of the user's on the server is never overwritten by an upload with the same name."""
import _isolate  # noqa: F401  (private data dir; before any spt_tui import)
import os, sys, tempfile

from spt_tui.navidrome import uploader

results = []


def check(name, ok):
    results.append(bool(ok))
    print(("ok   " if ok else "FAIL ") + name)


class Dav:
    def __init__(self, files):
        self.files = files

    def exists(self, rel, size=None):
        return rel in self.files and (size is None or self.files[rel] == size)


with tempfile.NamedTemporaryFile(delete=False) as f:
    f.write(b"12345")
dav = Dav({"A/B/01 - T.flac": 999})
args = (f.name, {}, None)
check("their file with other content: ours gets another name",
      uploader.free_name(dav, "A/B/01 - T.flac", *args, False, "xyz") == "A/B/01 - T [xyz].flac")
check("a file the app sent is replaced as before", uploader.free_name(dav, "A/B/01 - T.flac", *args, True, "xyz") == "A/B/01 - T.flac")
check("a free name is kept", uploader.free_name(dav, "A/B/02 - U.flac", *args, False, "xyz") == "A/B/02 - U.flac")
dav.files["A/B/01 - T.flac"] = 5
check("the same file keeps the name", uploader.free_name(dav, "A/B/01 - T.flac", *args, False, "xyz") == "A/B/01 - T.flac")
os.remove(f.name)

print(f"{sum(results)}/{len(results)} checks passed")
sys.exit(0 if all(results) else 1)
