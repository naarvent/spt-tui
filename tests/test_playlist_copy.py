"""Copy a followed playlist to a private one and sync it: only adds, never duplicates."""
import _isolate  # noqa: F401  (private data dir; before any spt_tui import)
import sys

from spt_tui.spotify import playlist_copy as pc

results = []


def check(name, ok):
    results.append(bool(ok))
    print(("ok   " if ok else "FAIL ") + name)


class Fake:
    def __init__(self):
        self.lists = {"src": ["spotify:track:a", "spotify:track:b", "spotify:local:x"]}
        self.snap, self.created, self.ok = "1", [], True

    def playlist(self, pid):
        return {"name": "Theirs", "snapshot_id": self.snap, "owner": {"id": "them"}}

    def playlist_items(self, pid, limit=100, offset=0, fields=None):
        rows = self.lists[pid][offset:offset + limit]
        return {"items": [{"item": {"uri": u}} for u in rows], "next": offset + limit < len(self.lists[pid])}

    def user_playlists(self, limit=50, offset=0):
        return {"items": [{"id": k} for k in self.lists], "next": None}

    def create_playlist(self, name, public=True, collaborative=False):
        self.created.append((name, public, collaborative))
        self.lists["copy"] = []
        return {"id": "copy"}

    def add_items_to_playlist(self, pid, uris):
        if self.ok:
            self.lists[pid] += uris
        return self.ok


p = Fake()
res = pc.copy(p, "src")
check("private, not collaborative", p.created == [("Theirs", False, False)])
check("songs copied, local files left out", p.lists["copy"] == ["spotify:track:a", "spotify:track:b"] and res["count"] == 2)
check("linked from both sides", pc.source_of("copy") == "src" and pc.source_of("src") == "src")
check("unchanged source: nothing to do", pc.sync(p, "src") == 0)
p.lists["copy"].remove("spotify:track:a")
p.lists["copy"].append("spotify:track:mine")
p.lists["src"].append("spotify:track:c")
p.snap = "2"
p.ok = False
try:
    pc.sync(p, "src")
    check("a failed add is reported", False)
except RuntimeError:
    check("a failed add is reported", True)
p.ok = True
check("only the new song is added", pc.sync(p, "src") == 1)
check("removed stays removed, own songs stay",
      p.lists["copy"] == ["spotify:track:b", "spotify:track:mine", "spotify:track:c"])
try:
    pc.copy(p, "src")
    check("never a second copy", False)
except RuntimeError:
    check("never a second copy", True)

del p.lists["copy"]
try:
    pc.sync(p, "src")
    check("a deleted copy drops the link", False)
except RuntimeError:
    check("a deleted copy drops the link", pc.source_of("src") is None)

print(f"{sum(results)}/{len(results)} checks passed")
sys.exit(0 if all(results) else 1)
