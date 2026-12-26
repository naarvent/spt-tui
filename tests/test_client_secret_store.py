"""D2: the Spotify client secret from the sign-in form goes to the keyring
FIRST; spt_config.json keeps it in clear text only when there is no usable
keyring (none at all, or one that refused / did not answer, which the caller
is told about so the user can be warned). Reading finds it in either place, so
a secret saved in the .json by an older version keeps working (migration).

No real keyring: a fake keyring module, or none at all.

Run standalone:  python tests/test_client_secret_store.py
"""
import _isolate  # noqa: F401  (private data dir; before any spt_tui import)
import os, sys, json, tempfile, shutil

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.pop("SPOTIPY_CLIENT_SECRET", None)
from spt_tui import config
from spt_tui.privacy.secret_store import SecretStore

RESULTS = []
def check(name, cond, detail=""):
    RESULTS.append((name, bool(cond), detail))
    print(("PASS" if cond else "FAIL"), "-", name, (("  :: " + detail) if detail and not cond else ""))

def read(p):
    with open(p, encoding="utf-8") as f:
        return json.load(f)


class FakeKR:
    """A keyring module with a working (or refusing) backend."""
    def __init__(self, refuse=False):
        self.data = {}; self.refuse = refuse
    def set_password(self, service, account, pw):
        if self.refuse:
            raise RuntimeError("keyring is locked")
        self.data[(service, account)] = pw
    def get_password(self, service, account):
        if self.refuse:
            raise RuntimeError("keyring is locked")
        return self.data.get((service, account))


def use(kr):
    """Point config at a fake keyring (None = no keyring and no secret-tool)."""
    if kr is None:
        config._keyring_store = lambda: SecretStore(use_keyring=False, which=lambda n: None)
    else:
        config._keyring_store = lambda: SecretStore(keyring_module=kr, which=lambda n: None)


def fresh_read():
    """What a new start of the app sees: LOCAL_CFG from disk, secret resolved again."""
    config.LOCAL_CFG = config.load_local_config()
    config.__dict__.pop("CLIENT_SECRET", None)
    return config.CLIENT_SECRET


URI = "http://127.0.0.1:8888/callback"
d = tempfile.mkdtemp(prefix="spt_secret_")
real_store = config._keyring_store
old = (config.CONFIG_PATH, config.LOCAL_CFG, config.CLIENT_ID, config.CLIENT_SECRET, config.REDIRECT_URI, config.CONFIG_LOADED)
try:
    config.CONFIG_PATH = os.path.join(d, "spt_config.json")

    # 1. A working keyring: the secret goes there, never to the .json.
    kr = FakeKR(); use(kr)
    config.LOCAL_CFG = {"provider": "spotify"}
    where = config.save_credentials("cid", "sec1", URI)
    got = read(config.CONFIG_PATH)
    check("keyring available -> stored in the keyring", where == "keyring", str(where))
    check("keyring -> no clear-text secret in spt_config.json",
          got.get("client_secret") == "" and "sec1" not in json.dumps(got), str(got))
    check("keyring -> the .json remembers where it is", got.get("client_secret_store") == "keyring", str(got))
    check("keyring -> the secret is in the keyring",
          kr.data.get((config.SPOTIFY_SECRET_SERVICE, config.secret_account(config.CLIENT_ID))) == "sec1", str(kr.data))
    check("in memory for this session", config.CLIENT_SECRET == "sec1")
    check("next start reads it back from the keyring", fresh_read() == "sec1")

    # 2. A later save of another setting with a stale dict keeps the marker.
    config.save_local_config({"lyrics_mode": "line"})
    got = read(config.CONFIG_PATH)
    check("stale dict does not wipe the keyring marker", got.get("client_secret_store") == "keyring", str(got))
    check("...and the secret is still found", fresh_read() == "sec1")

    # 3. No keyring at all: last resort, clear text in spt_config.json.
    use(None)
    config.LOCAL_CFG = {}
    where = config.save_credentials("cid", "sec2", URI)
    got = read(config.CONFIG_PATH)
    check("no keyring -> spt_config.json (last resort)", where == "config", str(where))
    check("no keyring -> secret in the .json, no keyring marker",
          got.get("client_secret") == "sec2" and not got.get("client_secret_store"), str(got))
    check("no keyring -> read back from the .json", fresh_read() == "sec2")

    # 4. A keyring that exists but refuses (locked): clear text only as a
    #    fallback the caller is told about (the screen warns the user).
    use(FakeKR(refuse=True))
    config.LOCAL_CFG = {}
    where = config.save_credentials("cid", "sec3", URI)
    got = read(config.CONFIG_PATH)
    check("locked keyring -> reported as a fallback, not as a normal save", where == "config-fallback", str(where))
    check("locked keyring -> the secret is not lost", got.get("client_secret") == "sec3", str(got))

    # 5. Migration: a secret saved in the .json by an older version still works,
    #    even when a keyring exists now.
    with open(config.CONFIG_PATH, "w", encoding="utf-8") as f:
        json.dump({"client_id": "cid", "client_secret": "oldsec", "redirect_uri": URI}, f)
    use(FakeKR())
    check("old clear-text secret is still read", fresh_read() == "oldsec")
    # ...and the next form save moves it to the keyring and blanks the .json.
    kr = FakeKR(); use(kr)
    where = config.save_credentials("cid", "oldsec", URI)
    got = read(config.CONFIG_PATH)
    check("re-saving the form moves the secret to the keyring",
          where == "keyring" and got.get("client_secret") == "" and fresh_read() == "oldsec", str(got))

    # 6. PKCE (empty secret) after a keyring secret: nothing is looked up any more.
    where = config.save_credentials("cid", "", URI)
    got = read(config.CONFIG_PATH)
    check("PKCE clears the marker", not got.get("client_secret_store") and got.get("client_secret") == "", str(got))
    check("PKCE -> no secret on the next start", fresh_read() is None)

    # 7. The marker says keyring but the keyring cannot be read (locked at
    #    start): no crash, no secret (PKCE), the .json is left as it was.
    with open(config.CONFIG_PATH, "w", encoding="utf-8") as f:
        json.dump({"client_id": "cid", "client_secret": "", "client_secret_store": "keyring", "redirect_uri": URI}, f)
    use(FakeKR(refuse=True))
    check("unreadable keyring -> None, no exception", fresh_read() is None)
    check("unreadable keyring -> the marker is kept for the next start",
          read(config.CONFIG_PATH).get("client_secret_store") == "keyring")

    # 8. SPOTIPY_CLIENT_SECRET still wins over both.
    os.environ["SPOTIPY_CLIENT_SECRET"] = "envsec"
    try:
        check("SPOTIPY_CLIENT_SECRET wins", fresh_read() == "envsec")
    finally:
        os.environ.pop("SPOTIPY_CLIENT_SECRET", None)

    # 9. The test runner never touches the real keyring.
    os.environ["SPT_KEYRING"] = "off"
    check("SPT_KEYRING=off -> no keyring backend", real_store().backend() is None)
finally:
    config._keyring_store = real_store
    (config.CONFIG_PATH, config.LOCAL_CFG, config.CLIENT_ID, config.CLIENT_SECRET, config.REDIRECT_URI, config.CONFIG_LOADED) = old
    shutil.rmtree(d, ignore_errors=True)

ok = sum(1 for _, c, _ in RESULTS if c)
print(f"{ok}/{len(RESULTS)} checks passed")
sys.exit(0 if ok == len(RESULTS) else 1)
