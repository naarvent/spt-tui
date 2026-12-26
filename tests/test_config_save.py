"""Issue #9: saving a setting right after entering the Spotify credentials
must not wipe client_id / client_secret / redirect_uri from spt_config.json.

Run standalone:  python tests/test_config_save.py
"""
import _isolate  # noqa: F401  (private data dir; before any spt_tui import)
import os, sys, json, tempfile, shutil

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from spt_tui import config

RESULTS = []
def check(name, cond, detail=""):
    RESULTS.append((name, bool(cond), detail))
    print(("PASS" if cond else "FAIL"), "-", name, (("  :: " + detail) if detail and not cond else ""))

def read(p):
    with open(p, encoding="utf-8") as f:
        return json.load(f)

d = tempfile.mkdtemp(prefix="spt_cred_")
old = (config.CONFIG_PATH, config.LOCAL_CFG, config.CLIENT_ID, config.CLIENT_SECRET, config.REDIRECT_URI, config.CONFIG_LOADED)
try:
    config.CONFIG_PATH = os.path.join(d, "spt_config.json")

    # 1. Form first, then a setting (the reported sequence), starting with no file.
    config.LOCAL_CFG = {}
    config.save_credentials("cid", "sec", "http://127.0.0.1:8888/callback")
    config.LOCAL_CFG["playlist_sort"] = "artist"
    config.LOCAL_CFG["playlist_sort_desc"] = False
    config.save_local_config(config.LOCAL_CFG)
    got = read(config.CONFIG_PATH)
    check("credentials survive a later setting save",
          got.get("client_id") == "cid" and got.get("client_secret") == "sec"
          and got.get("redirect_uri") == "http://127.0.0.1:8888/callback" and got.get("playlist_sort") == "artist", str(got))
    check("globals updated", config.CLIENT_ID == "cid" and config.CONFIG_LOADED is True)

    # 2. The form keeps the settings that were already there.
    config.LOCAL_CFG = {"provider": "ytmusic"}
    config.save_credentials("c2", "s2", "r2")
    got = read(config.CONFIG_PATH)
    check("form keeps other settings", got.get("provider") == "ytmusic" and got.get("client_id") == "c2", str(got))

    # 3. Safety net: a stale dict without credentials cannot wipe them on disk.
    config.LOCAL_CFG = {"lyrics_mode": "line"}
    config.save_local_config(config.LOCAL_CFG)
    got = read(config.CONFIG_PATH)
    check("stale dict does not wipe credentials", got.get("client_id") == "c2" and got.get("lyrics_mode") == "line", str(got))

    # 4. A broken spt_config.json (hand edit, truncated sync copy) is not wiped
    #    by the next save: the original is kept as .bad first.
    broken = '{"client_id": "cid9", "language": "es", "volume": 30,'   # truncated
    with open(config.CONFIG_PATH, "w", encoding="utf-8") as f:
        f.write(broken)
    loaded = config.load_local_config()
    check("broken config loads as empty", loaded == {}, str(loaded))
    bad = config.CONFIG_PATH + ".bad"
    check("broken config is copied to .bad", os.path.exists(bad), bad)
    try:
        with open(bad, encoding="utf-8") as f:
            check(".bad keeps the original bytes", f.read() == broken)
    except OSError as e:
        check(".bad keeps the original bytes", False, str(e))
    config.save_local_config({"volume": 50})
    check("a save after a broken load still works (the original is safe in .bad)",
          read(config.CONFIG_PATH).get("volume") == 50)

    # 5. If the broken file could not be backed up, a save must not overwrite it.
    with open(config.CONFIG_PATH, "w", encoding="utf-8") as f:
        f.write(broken)
    os.remove(bad)
    real_copy = shutil.copy2
    def _fail_copy(*a, **k): raise OSError("disk full")
    shutil.copy2 = _fail_copy
    try:
        config.load_local_config()
    finally:
        shutil.copy2 = real_copy
    config.save_local_config({"volume": 70})
    with open(config.CONFIG_PATH, encoding="utf-8") as f:
        check("no backup -> the broken file is left as it was", f.read() == broken)
    config.CONFIG_LOAD_FAILED = False

    # Revisión general 2026-11-26: the new file reaches the disk (fsync) BEFORE the rename,
    # or a power cut right after saving could leave an empty spt_config.json (F3B-15).
    events = []
    real_fsync, real_replace = os.fsync, os.replace
    os.fsync = lambda fd: (events.append("fsync"), real_fsync(fd))[1]
    os.replace = lambda a, b: (events.append("replace"), real_replace(a, b))[1]
    try:
        config.save_local_config({"volume": 71})
    finally:
        os.fsync, os.replace = real_fsync, real_replace
    check("save_local_config: fsync of the temp file before the rename",
          "fsync" in events and "replace" in events and events.index("fsync") < events.index("replace"), str(events))
finally:
    (config.CONFIG_PATH, config.LOCAL_CFG, config.CLIENT_ID, config.CLIENT_SECRET, config.REDIRECT_URI, config.CONFIG_LOADED) = old
    shutil.rmtree(d, ignore_errors=True)

ok = sum(1 for _, c, _ in RESULTS if c)
print(f"{ok}/{len(RESULTS)} checks passed")
sys.exit(0 if ok == len(RESULTS) else 1)
