"""Imported first by every suite: a private data directory and no desktop side effects.

`run_all.py` already gives each suite its own SPT_TUI_CACHE_DIR (and marks it with
SPT_TEST_RUNNER); this makes a suite run on its own (`python tests/test_x.py`) just
as hermetic, instead of reading and writing the user's real config, library, caches
and log. On its own the values are FORCED: a data dir, librespot or opener the
developer exported must not leak into a test.
"""
import atexit
import os
import shutil
import sys
import tempfile

if os.environ.get("SPT_TEST_RUNNER") != "1":
    _tmp = tempfile.mkdtemp(prefix="spt_test_")
    atexit.register(shutil.rmtree, _tmp, True)
    os.environ["SPT_TUI_CACHE_DIR"] = _tmp
    os.environ["SPT_LOCAL_PLAYER"] = "0"           # no real librespot / OAuth
    # "opening" a URL is a no-op (Windows has no `true`: see run_all.py)
    os.environ["SPT_OPEN_COMMAND"] = "true" if os.name != "nt" else f'"{sys.executable}" -c pass'
os.environ.setdefault("SPT_SPICY_LYRICS", "off")     # never the user's real API key
os.environ.setdefault("SPT_SCROBBLE", "off")         # never submit a test play
os.environ.setdefault("SPT_KEYRING", "off")         # never the user's real keyring (Spotify client secret)
os.environ.setdefault("SPT_MPRIS", "off")           # never on the real session bus (media keys)
os.environ.setdefault("SPT_UPDATE_CHECK", "off")    # no GitHub request for a new release
os.environ.setdefault("SPT_SETTINGS_FLOATING", "0")   # suites written for Settings in the panel (§4.15);
                                                     # test_paso4_settings_float.py turns it on
os.environ.setdefault("SPT_LYRICS_EMBED", "off")    # no LRCLIB request per uploaded song (2026-11-26)
os.environ.setdefault("SPT_CONSENT", "ytmusic,youtube_downloads,librespot,youtube_to_server,spotify_terms")
os.environ.setdefault("SPT_NO_TOUR", "1")
os.environ.setdefault("SPT_LOCAL_PLAYER_KIND", "librespot")     # the suites drive librespot; Soloist has its own      # third-party tools: as if accepted (consent.py)
os.environ.setdefault("SPT_TUI_ASCII", "0")          # the same symbols on every system
os.environ["SPT_LANG"] = "en"                       # the suites assert the English texts


def showing(app, screen) -> bool:
    """`screen` is on top and already built. Waiting only for its type is not enough: a slow
    machine shows it empty for a moment, and the next query finds nothing."""
    return isinstance(app.screen, screen) and app.screen.is_mounted
