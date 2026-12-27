"""Soloist as the local player: build choice, install from an archive, key, expiry, selection."""
import _isolate  # noqa: F401  (private data dir; before any spt_tui import)
import datetime, io, os, sys, tarfile, tempfile

os.environ.pop("SPT_LOCAL_PLAYER_KIND", None)
from spt_tui.playback import soloist
from spt_tui.playback.local_player import LocalPlayer

results = []


def check(name, ok):
    results.append(bool(ok))
    print(("ok   " if ok else "FAIL ") + name)


check("linux x86_64 build", soloist.build_name("linux", "x86_64") == "x86_64.tar.gz")
check("windows build", soloist.build_name("win32", "AMD64") == "windows_x86_64.zip")
check("no build for Intel Macs", soloist.build_name("darwin", "x86_64") == "")
ver = "soloist 2.1.1.16 build 1798221707 (20261225) (gf827bc67b2) (linux/x86_64)"
check("90 days from the build date", soloist.days_left(ver, datetime.date(2026, 12, 27)) == 88)
check("unknown version: no expiry claimed", soloist.days_left("soloist") is None)

with tempfile.TemporaryDirectory() as d:
    arc = os.path.join(d, "soloist_release_x86_64.tar.gz")
    with tarfile.open(arc, "w:gz") as t:
        for name, data in (("../evil", b"x"), (soloist.exe_name(), b"#!/bin/sh\n")):
            info = tarfile.TarInfo(name)
            info.size = len(data)
            t.addfile(info, io.BytesIO(data))
    cache = os.path.join(d, "cache")
    path = soloist.install_archive(arc, cache)
    check("the program is installed, executable", os.path.isfile(path) and os.access(path, os.X_OK))
    check("nothing else leaves the archive", not os.path.exists(os.path.join(cache, "soloist", "evil")))
    open(arc, "wb").write(b"half")
    try:
        soloist.install_archive(arc, cache)
        check("an unfinished download is refused", False)
    except ValueError:
        check("an unfinished download is refused", True)

    player = soloist.SoloistPlayer(None, cache_dir=cache)
    argv = player._build_argv(path, login=False)
    check("no WebSocket and no key on the command line", "--ws" not in argv and "--api-key" not in argv)
    check("not paired yet", not player.is_authenticated())
    os.makedirs(os.path.join(player.data_dir, "credentials"))
    open(os.path.join(player.data_dir, "credentials", "a"), "w").close()
    check("paired once a session is stored", player.is_authenticated())
    check("a bad key is refused before running anything", not player.save_key("with space"))

    check("new install: Soloist where Spotify has a build",
          soloist.chosen(cache) == ("soloist" if soloist.supported() else "librespot"))
    os.makedirs(os.path.join(cache, "librespot"))
    open(os.path.join(cache, "librespot", LocalPlayer.CREDENTIALS_FILE), "w").close()
    check("librespot users stay on librespot", soloist.chosen(cache) == "librespot")

print(f"{sum(results)}/{len(results)} checks passed")
sys.exit(0 if all(results) else 1)
