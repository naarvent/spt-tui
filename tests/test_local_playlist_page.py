"""A page of a local playlist only works on the songs of that page (2026-12-27).

Every page used to build and flag the whole playlist: opening one of 3000 songs made about
58000 calls. Offline.

Run standalone:  python tests/test_local_playlist_page.py
"""
import _isolate  # noqa: F401  (private data dir; before any spt_tui import)
import os, sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from spt_tui.library.local_library import shared_library
from spt_tui.providers.base import make_page
from spt_tui.providers.local_store import LocalLibraryMixin

RESULTS = []


def check(name, cond, detail=""):
    RESULTS.append((name, bool(cond), detail))
    print(("PASS" if cond else "FAIL"), "-", name, (("  :: " + detail) if detail and not cond else ""))


class Provider(LocalLibraryMixin):
    name = "local"

    def __init__(self):
        self.library = shared_library("local")
        self.flagged = 0

    def _flag(self, item):
        self.flagged += 1
        return dict(item, flagged=True)


def main():
    prov = Provider()
    pl = prov.library.create_playlist("Big")
    prov.library.set_tracks(pl["id"], [{"id": f"t{i}", "name": f"Song {i}", "type": "track"} for i in range(250)])
    every = prov.local_playlist_entries(pl["id"])
    for offset, limit in ((0, 100), (100, 100), (200, 100), (250, 100), (7, None), (0, 0)):
        prov.flagged = 0
        page = prov.local_playlist_page(pl["id"], limit, offset)
        check(f"offset={offset} limit={limit}: same page as before",
              page == make_page(every, offset=offset, limit=limit))
        check(f"offset={offset} limit={limit}: only its songs are flagged",
              prov.flagged == 2 * len(page["items"]), f"{prov.flagged} calls for {len(page['items'])} songs")
    check("unknown playlist: no page", prov.local_playlist_page("nope", 100, 0) is None)
    failed = [r for r in RESULTS if not r[1]]
    print(f"\n{len(RESULTS) - len(failed)}/{len(RESULTS)} checks passed")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
