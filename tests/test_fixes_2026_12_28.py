import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _isolate  # noqa: F401,E402

from spt_tui.app.tables import TablesMixin  # noqa: E402
from spt_tui.navidrome import uploader as up  # noqa: E402
from spt_tui.spotify import spotify_import as si  # noqa: E402


class App(TablesMixin):
    pass


rows = [{"id": "a"}, {"id": "b"}, {"id": "a"}]
app = App()
app._now_internal_track_id = "a"
assert app._playing_row(rows, "p") == 0
app._playing_click = ("p", "a", 2)
assert app._playing_row(rows, "p") == 2 and app._playing_row(rows, "p") == 2
app._playing_click = ("p", "a", 0)
assert app._playing_row(rows, "p") == 0
app._now_internal_track_id = "b"
assert app._playing_row(rows, "p") == 1
app._now_internal_track_id = "a"
assert app._playing_row(rows, "p") == 2       # the queue moved on to the second copy


class Server:
    """WebDAV stand-in whose first PUT is cut halfway."""
    def __init__(self):
        self.files, self.cut = {}, True

    def url(self, rel):
        return "http://nas/" + rel

    def exists(self, rel, size=None):
        return rel in self.files and (size is None or self.files[rel] == size)

    def put(self, rel, path):
        size = os.path.getsize(path)
        self.files[rel] = size // 2 if self.cut else size
        if self.cut:
            raise up.UploadError("cut")


with tempfile.TemporaryDirectory() as d:
    song = os.path.join(d, "s.mp3")
    with open(song, "wb") as fh:
        fh.write(b"x" * 100)
    srv = Server()
    try:
        up.put_checked(srv, "A/s.mp3", song, {})
    except up.UploadError:
        pass
    srv.cut = False
    assert up.free_name(srv, "A/s.mp3", song, {}, None, False, "t") == "A/s.mp3"
    assert up.put_checked(srv, "A/s.mp3", song, {}) == (True, 100)
    assert not up.unfinished(srv.url("A/s.mp3"))

    cache = os.path.join(d, "c.json")
    with open(cache, "w") as fh:
        fh.write('{"tracks": {"x": 1, "y": {"status": "doubtful", "track": "bad", "src": []}}}')
    m = si.TrackMatcher(None, cache_path=cache)
    assert list(m.cache["tracks"]) == ["y"]
    assert si.pending_doubtful(m.cache) == []

# Ctrl+P survives the keymap
import asyncio  # noqa: E402

from spt_tui.ui import keymap  # noqa: E402
from textual.app import App as TApp  # noqa: E402


async def main():
    class A(TApp):
        _ = None

    a = A()
    async with a.run_test():
        keymap.apply_to_app(a, keymap.Keymap())
        assert any(b.action.endswith("command_palette")
                   for bl in a._bindings.key_to_bindings.values() for b in bl)


asyncio.run(main())
print("1/1 checks passed")

# The fixed section names follow the language of the moment
from spt_tui import i18n  # noqa: E402

i18n.set_language("es")
liked = {"kind": "liked", "name": "Liked Songs"}
es = si.section_label(liked)
i18n.set_language("en")
assert es != "Liked Songs" and si.section_label(liked) == "Liked Songs"
assert si.section_label({"kind": "playlist", "name": "Liked Songs 2"}) == "Liked Songs 2"


class NotDav:
    """Navidrome's own address: nothing but GET."""
    def request(self, method, url, **kw):
        return type("R", (), {"status_code": 405, "headers": {}})()


dav = up.WebDAVClient("http://nas:4533", "u", "p", session=NotDav())
try:
    dav.check()
    raise AssertionError("405 accepted as WebDAV")
except up.UploadError as exc:
    assert exc.fatal
