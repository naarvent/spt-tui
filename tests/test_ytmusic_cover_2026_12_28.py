"""A library song of YouTube Music carries no image: its cover is asked for by video id.

Run standalone:  python tests/test_ytmusic_cover_2026_12_28.py
"""
import _isolate  # noqa: F401  (private data dir; before any spt_tui import)
import os, sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from spt_tui.providers.ytmusic import YTMusicProvider
from spt_tui.ui import cover_art

RESULTS = []


def check(name, cond, detail=""):
    RESULTS.append((name, bool(cond), detail))
    print(("PASS" if cond else "FAIL"), "-", name, (("  :: " + str(detail)) if detail and not cond else ""))


class YT:
    def get_watch_playlist(self, vid, limit=1):
        return {"tracks": [{"videoId": vid, "thumbnail": [{"url": "http://x/c.jpg", "width": 60}]}]}


p = YTMusicProvider.__new__(YTMusicProvider)
p._yt = lambda: YT()
p._fetch_cover = lambda url: b"img:" + url.encode()
saved = {"uri": "ytmusic:track:abc", "album": {"name": "A"}}
own = {"uri": "ytmusic:track:def", "album": {"images": [{"url": "http://x/own.jpg"}]}}
check("a saved song gets its cover", p.cover_art(saved) == b"img:http://x/c.jpg")
check("a song with an image keeps it", p.cover_art(own) is None)
check("…and one download per album", cover_art._cache_key(p, own) == "http://x/own.jpg")
check("a saved song is cached by song", cover_art._cache_key(p, saved) == "ytmusic:track:abc")

failed = [r for r in RESULTS if not r[1]]
print("\n%d/%d checks passed" % (len(RESULTS) - len(failed), len(RESULTS)))
sys.exit(1 if failed else 0)
