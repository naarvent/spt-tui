"""SecretStore: env var > keyring > secret-tool, the password goes through stdin
(never argv) and nothing is stored when there is no secure backend.
Fake keyring and fake command runner; no real keyring is touched.

Run standalone:  python tests/test_secret_store.py
"""
import _isolate  # noqa: F401  (private data dir; before any spt_tui import)
import os, sys, traceback

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from spt_tui.privacy.secret_store import SecretStore

RESULTS = []
def check(name, cond, detail=""):
    RESULTS.append((name, bool(cond), detail))
    print(("PASS" if cond else "FAIL"), "-", name, (("  :: " + detail) if detail and not cond else ""))


class KR:
    def __init__(self): self.d = {}
    def get_password(self, s, a): return self.d.get((s, a))
    def set_password(self, s, a, p): self.d[(s, a)] = p


class Run:
    def __init__(self, lookup_out="", rc=0):
        self.calls = []; self.lookup_out = lookup_out; self.rc = rc
    def __call__(self, argv, **kw):
        self.calls.append((list(argv), kw))
        class R: pass
        r = R(); r.returncode = self.rc; r.stderr = ""
        r.stdout = self.lookup_out if argv[1] == "lookup" else ""
        return r


def test_env_first():
    os.environ["SPT_TEST_PW"] = "from-env"
    try:
        kr = KR(); kr.set_password("spt-tui", "acc", "from-kr")
        s = SecretStore(keyring_module=kr)
        check("env var wins over the keyring", s.get("acc", env="SPT_TEST_PW") == "from-env")
    finally:
        os.environ.pop("SPT_TEST_PW", None)


def test_keyring():
    kr = KR()
    s = SecretStore(keyring_module=kr, which=lambda n: None)
    check("backend: keyring", s.backend() == "keyring")
    check("set via keyring", s.set("acc", "pw") == "keyring" and kr.d[("spt-tui", "acc")] == "pw")
    check("get via keyring", s.get("acc") == "pw")


def test_secret_tool():
    run = Run(lookup_out="tool-pw\n")
    s = SecretStore(use_keyring=False, which=lambda n: "/usr/bin/secret-tool" if n == "secret-tool" else None, run=run)
    check("backend: secret-tool", s.backend() == "secret-tool")
    check("lookup strips the newline", s.get("acc") == "tool-pw")
    check("store returns the backend", s.set("acc", "hunter2") == "secret-tool")
    argv, kw = run.calls[-1]
    check("store passes the password on stdin", kw.get("input") == "hunter2")
    check("…and never on the command line", "hunter2" not in " ".join(argv), repr(argv))
    check("attributes service/account used", [os.path.basename(argv[0]), argv[1]] == ["secret-tool", "store"] and "service" in argv and "account" in argv)
    run.rc = 1
    check("store failure -> None", s.set("acc", "x") is None)


def test_no_backend():
    s = SecretStore(use_keyring=False, which=lambda n: None)
    check("no backend reported", s.backend() is None)
    check("set refuses (returns None)", s.set("acc", "pw") is None)
    check("get -> None", s.get("acc") is None)


def test_file_fallback():
    import tempfile, stat
    path = os.path.join(tempfile.mkdtemp(), "secrets.json")
    s = SecretStore(use_keyring=False, which=lambda n: None, file_path=path)
    check("backend: file when nothing else exists", s.backend() == "file")
    check("set via the private file", s.set("acc", "pw") == "file")
    if os.name == "posix":      # Windows has no such mode bits (os.stat reports 0o666)
        check("the file is only readable by the user", stat.S_IMODE(os.stat(path).st_mode) == 0o600, oct(os.stat(path).st_mode))
    check("get from the file (new store, same path)", SecretStore(use_keyring=False, which=lambda n: None, file_path=path).get("acc") == "pw")
    check("no file_path -> nothing is stored", SecretStore(use_keyring=False, which=lambda n: None).set("a", "b") is None)
    # a keyring that never answers must not hang the caller
    import time
    from spt_tui.privacy import secret_store as ss
    class Hang:
        def get_password(self, *a): time.sleep(5)
    old = ss.KEYRING_TIMEOUT
    ss.KEYRING_TIMEOUT = 0.3
    try:
        t0 = time.time()
        try: ss._with_timeout(lambda: Hang().get_password(), 0.3); ok = False
        except TimeoutError: ok = time.time() - t0 < 2
    finally: ss.KEYRING_TIMEOUT = old
    check("a keyring call that never answers times out", ok)


def test_concurrent_file_saves_keep_every_account():
    """Several passwords are saved at once from worker threads: the private file
    used read-modify-write with a fixed .tmp name, so most of them were lost."""
    import tempfile, threading
    path = os.path.join(tempfile.mkdtemp(), "secrets.json")
    stores = [SecretStore(use_keyring=False, which=lambda n: None, file_path=path) for _ in range(8)]
    start = threading.Barrier(8)
    def save(i):
        start.wait()
        for k in range(5):
            stores[i].set(f"acc{i}-{k}", f"pw{i}-{k}")
    ts = [threading.Thread(target=save, args=(i,)) for i in range(8)]
    for t in ts: t.start()
    for t in ts: t.join()
    s = SecretStore(use_keyring=False, which=lambda n: None, file_path=path)
    missing = [f"acc{i}-{k}" for i in range(8) for k in range(5) if s.get(f"acc{i}-{k}") != f"pw{i}-{k}"]
    check("40 concurrent saves: none lost", not missing, f"missing {len(missing)}: {missing[:5]}")
    leftovers = [f for f in os.listdir(os.path.dirname(path)) if f != "secrets.json"]
    check("no temp files left behind", not leftovers, str(leftovers))


def test_keyring_without_backend_falls_back_to_file():
    """`keyring` installed but no Secret Service (server, WSL): its backend is
    keyring.backends.fail.Keyring and every save raised, so no password could
    ever be stored. That is 'no keyring', not 'a locked keyring'."""
    import tempfile
    FailBackend = type("Keyring", (), {"__module__": "keyring.backends.fail"})
    class NoBackendKR:
        def get_keyring(self): return FailBackend()
        def get_password(self, s, a): raise RuntimeError("No recommended backend was available")
        def set_password(self, s, a, p): raise RuntimeError("No recommended backend was available")
    path = os.path.join(tempfile.mkdtemp(), "secrets.json")
    s = SecretStore(keyring_module=NoBackendKR(), which=lambda n: None, file_path=path)
    check("no-backend keyring: saved to the private file", s.set("acc", "pw") == "file")
    check("no-backend keyring: read back from the file", s.get("acc") == "pw")

    Chainer = type("ChainerBackend", (), {"__module__": "keyring.backends.chainer", "backends": []})
    class EmptyChainKR(NoBackendKR):
        def get_keyring(self): return Chainer()
    s2 = SecretStore(keyring_module=EmptyChainKR(), which=lambda n: None, file_path=path)
    check("empty chainer: treated as no keyring", s2.set("acc2", "pw2") == "file")

    # A real (but locked / refusing) backend must still never fall back to clear text.
    Real = type("Keyring", (), {"__module__": "keyring.backends.SecretService"})
    class LockedKR(NoBackendKR):
        def get_keyring(self): return Real()
    s3 = SecretStore(keyring_module=LockedKR(), which=lambda n: None, file_path=path)
    check("locked real keyring: no clear-text fallback", s3.set("acc3", "pw3") is None)


ALL = [test_env_first, test_keyring, test_secret_tool, test_no_backend, test_file_fallback,
       test_concurrent_file_saves_keep_every_account, test_keyring_without_backend_falls_back_to_file]

def main():
    for fn in ALL:
        try:
            fn()
        except Exception:
            check(fn.__name__ + " (crashed)", False, traceback.format_exc())
    passed = sum(1 for _, ok, _ in RESULTS if ok)
    print("\n==== SUMMARY (secret_store) ====")
    print(f"{passed}/{len(RESULTS)} checks passed")
    for name, ok, detail in RESULTS:
        if not ok:
            print("  FAIL:", name)
    return passed == len(RESULTS)

if __name__ == "__main__":
    sys.exit(0 if main() else 1)
