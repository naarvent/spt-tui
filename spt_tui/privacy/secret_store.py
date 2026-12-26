"""Where provider passwords live: never in ``spt_config.json`` in clear text.

Lookup order for a password:

1. an environment variable (e.g. ``SPT_SUBSONIC_PASSWORD``) — always honoured;
2. the system keyring through the ``keyring`` Python package, if installed;
3. libsecret's ``secret-tool`` command (GNOME Keyring / KWallet's Secret
   Service), if it is on PATH.

4. a private file (``secrets.json`` in the app's data folder, mode 600), the
   last resort for machines with no keyring at all.

Storing uses (2) or (3), else (4). The file is plain JSON readable only by the
user: anyone who can read your home folder can read it, so a real keyring is
better, but it is far less annoying than exporting an environment variable.
Without a ``file_path`` (the tests) there is no (4) and nothing is stored.

Every external touch point (the keyring module, the command runner, ``which``)
is injectable so the tests need no real keyring.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import threading
from typing import Callable, Optional

from ..config import logger, replace_file
from ..i18n import t as _t
from ..system import platform_support as _plat

SERVICE = "spt-tui"


def _import_keyring():
    try:
        import keyring  # type: ignore
        return keyring
    except Exception:
        return None


KEYRING_TIMEOUT = 8.0      # a locked / absent Secret Service can make keyring calls wait for ever


def _with_timeout(fn: Callable, timeout: float = KEYRING_TIMEOUT):
    """Run ``fn()`` in a daemon thread; raise TimeoutError if it does not answer in ``timeout`` s."""
    box: dict = {}

    def run():
        try:
            box["v"] = fn()
        except BaseException as exc:             # re-raised in the caller
            box["e"] = exc

    t = threading.Thread(target=run, daemon=True, name="spt-keyring")
    t.start()
    t.join(timeout)
    if t.is_alive():
        raise TimeoutError(_t("the keyring did not answer"))
    if "e" in box:
        raise box["e"]
    return box.get("v")


def _is_no_backend(backend) -> bool:
    """keyring is installed but has nothing to store in (no Secret Service:
    servers, WSL, sessions without D-Bus): its backend is the 'fail' one or an
    empty chainer. That is "no keyring", not "a locked keyring"."""
    mod = type(backend).__module__ or ""
    if mod.startswith("keyring.backends.fail"):
        return True
    if mod.startswith("keyring.backends.chainer") and not getattr(backend, "backends", None):
        return True
    return False


class SecretStore:
    SET_TIMEOUT_S = 60.0           # storing may wait for the user to unlock the keyring
    # The private file is read-modify-written; saves run on worker threads (and
    # through several SecretStore objects), so they must not interleave.
    _FILE_LOCK = threading.Lock()

    def __init__(self, *, keyring_module=None, use_keyring: bool = True,
                 which: Callable[[str], Optional[str]] = _plat.which_ext,
                 run: Callable = subprocess.run, service: str = SERVICE,
                 file_path: Optional[str] = None):
        self._file = file_path
        self._keyring = keyring_module if keyring_module is not None else (
            _import_keyring() if use_keyring else None)
        self._which = which
        self._run = run
        self._service = service
        self._kr_checked = False

    def _kr(self):
        """The keyring module, or None when it has no usable backend. Checked
        once, lazily (finding the backend may touch D-Bus)."""
        if self._keyring is None or self._kr_checked:
            return self._keyring
        self._kr_checked = True
        get = getattr(self._keyring, "get_keyring", None)
        if callable(get):
            try:
                if _is_no_backend(_with_timeout(get)):
                    logger.info("keyring has no backend here; using the private file instead")
                    self._keyring = None
            except Exception:
                logger.debug("keyring backend check failed", exc_info=True)
        return self._keyring

    def _secret_tool(self) -> str:
        """argv[0] for secret-tool: its absolute path when it is only in the
        usual folders and not on PATH (a minimal environment, D-3)."""
        hit = self._which("secret-tool")
        if isinstance(hit, str) and os.path.isabs(hit) and shutil.which("secret-tool") is None:
            return hit
        return "secret-tool"

    # ------------------------------------------------------------------ #
    def backend(self) -> Optional[str]:
        """'keyring', 'secret-tool' or None (nothing to store passwords in)."""
        if self._kr() is not None:
            return "keyring"
        if self._which("secret-tool"):
            return "secret-tool"
        return "file" if self._file else None

    # -- the private-file fallback ---------------------------------------- #
    def _file_load(self) -> dict:
        try:
            # A file written by an old version (or copied by hand) may be
            # readable by others: tighten it to owner-only on first read.
            if os.name != "nt":
                try:
                    if os.stat(self._file).st_mode & 0o077:
                        os.chmod(self._file, 0o600)
                        logger.warning("secrets file was readable by other users; now owner-only")
                except OSError:
                    pass
            with open(self._file, "r", encoding="utf-8") as fh:
                data = json.load(fh)
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}

    def _file_keep_broken(self) -> None:
        """A secrets file that is there but is not a JSON object: renamed to
        ``secrets.json.bad`` (same owner-only permissions) instead of being
        overwritten."""
        try:
            with open(self._file, "r", encoding="utf-8") as fh:
                data = json.load(fh)
            if isinstance(data, dict):
                return
        except FileNotFoundError:
            return
        except (OSError, ValueError):
            pass
        try:
            os.replace(self._file, self._file + ".bad")
            logger.warning("the private secrets file was unreadable; kept as secrets.json.bad")
        except OSError:
            logger.debug("could not set the unreadable secrets file aside", exc_info=True)

    def _file_get(self, account: str) -> Optional[str]:
        if not self._file:
            return None
        v = (self._file_load().get(self._service) or {}).get(account)
        return v if isinstance(v, str) and v else None

    def _file_set(self, account: str, password: str) -> bool:
        if not self._file:
            return False
        import tempfile
        tmp = None
        with SecretStore._FILE_LOCK:
            try:
                data = self._file_load()
                if not data:
                    # Unreadable JSON read as {}: kept aside (.bad) before the
                    # rewrite, or every other saved password was lost (F3B-16).
                    self._file_keep_broken()
                data.setdefault(self._service, {})[account] = password
                # Unique temp name in the same folder; mkstemp creates it 0600,
                # so the secret is never world-readable.
                fd, tmp = tempfile.mkstemp(prefix=".secrets.", suffix=".tmp",
                                           dir=os.path.dirname(os.path.abspath(self._file)))
                with os.fdopen(fd, "w", encoding="utf-8") as fh:
                    json.dump(data, fh)
                replace_file(tmp, self._file)
                tmp = None
                try:
                    os.chmod(self._file, 0o600)
                except OSError:
                    pass
                return True
            except OSError:
                logger.exception("could not write the private secrets file")
                return False
            finally:
                if tmp:
                    try:
                        os.unlink(tmp)
                    except OSError:
                        pass

    def get(self, account: str, *, env: Optional[str] = None) -> Optional[str]:
        if env:
            v = os.getenv(env)
            if v:
                return v
        if not account:
            return None
        if self._kr() is not None:
            try:
                v = _with_timeout(lambda: self._keyring.get_password(self._service, account))
                if v:
                    return v
            except Exception:
                logger.exception("keyring lookup failed")
        if self._which("secret-tool"):
            # `account` is what this app stores with; `username` is the attribute the
            # Python keyring package (and `keyring set`) uses, so both are tried.
            for attr in ("account", "username"):
                try:
                    p = self._run([self._secret_tool(), "lookup", "service", self._service,
                                   attr, account],
                                  capture_output=True, text=True, timeout=10)
                    if p.returncode == 0:
                        v = (p.stdout or "").rstrip("\n")
                        if v:
                            return v
                except Exception:
                    logger.exception("secret-tool lookup failed")
        return self._file_get(account)

    def set(self, account: str, password: str) -> Optional[str]:
        """Store ``password``; return the backend used, or None if there is no
        secure place for it (the caller must then not persist it at all)."""
        if not account or password is None:
            return None
        secure_exists = False
        if self._kr() is not None:
            secure_exists = True
            try:
                # Long limit: a locked keyring asks the user to unlock it, which can take
                # a while (this runs on a worker, never on the UI thread).
                _with_timeout(lambda: self._keyring.set_password(self._service, account, password),
                              self.SET_TIMEOUT_S)
                return "keyring"
            except Exception:
                logger.exception("keyring store failed")
        if self._which("secret-tool"):
            secure_exists = True
            try:
                # The secret goes through stdin, never through argv (which other
                # local users could read from /proc).
                p = self._run([self._secret_tool(), "store", f"--label=spt-tui ({account})",
                               "service", self._service, "account", account],
                              input=password, capture_output=True, text=True, timeout=10)
                if p.returncode == 0:
                    return "secret-tool"
                logger.warning("secret-tool store failed: %s", (p.stderr or "").strip())
            except Exception:
                logger.exception("secret-tool store failed")
        if secure_exists:
            # A keyring exists but refused or did not answer (locked, prompt not
            # answered): never fall back to a clear-text file then. The caller says it
            # was not saved; the user can unlock the keyring and try again.
            return None
        return "file" if self._file_set(account, password) else None


    def delete(self, account: str) -> bool:
        """Forget ``account`` everywhere this store can keep it (keyring,
        secret-tool, private file). True if nothing is left. Never raises; may
        wait for a locked keyring (call it from a worker thread). Used when the
        Spotify sign-in moves to PKCE: the old client secret stayed in the
        keyring for ever (F3B-16, F3E-19)."""
        if not account:
            return True
        ok = True
        if self._kr() is not None:
            try:
                _with_timeout(lambda: self._keyring.delete_password(self._service, account))
            except Exception as exc:
                # keyring raises PasswordDeleteError when there was nothing to delete.
                if type(exc).__name__ != "PasswordDeleteError":
                    logger.warning("keyring delete failed: %s", type(exc).__name__)
                    ok = False
        if self._which("secret-tool"):
            for attr in ("account", "username"):
                try:
                    self._run([self._secret_tool(), "clear", "service", self._service, attr, account],
                              capture_output=True, text=True, timeout=10)
                except Exception:
                    logger.debug("secret-tool clear failed", exc_info=True)
                    ok = False
        if self._file:
            with SecretStore._FILE_LOCK:
                data = self._file_load()
                svc = data.get(self._service)
                if isinstance(svc, dict) and account in svc:
                    svc.pop(account, None)
                    ok = self._file_write(data) and ok
        return ok

    def _file_write(self, data: dict) -> bool:
        """Atomic owner-only rewrite of the private file (lock held by the caller)."""
        import tempfile
        path = self._file
        if not path:
            return False
        tmp = None
        try:
            fd, tmp = tempfile.mkstemp(prefix=".secrets.", suffix=".tmp",
                                       dir=os.path.dirname(os.path.abspath(path)))
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                json.dump(data, fh)
            replace_file(tmp, path)
            tmp = None
            return True
        except OSError:
            logger.exception("could not write the private secrets file")
            return False
        finally:
            if tmp:
                try:
                    os.unlink(tmp)
                except OSError:
                    pass


_default: Optional[SecretStore] = None


def default_store() -> SecretStore:
    global _default
    if _default is None:
        from .. import config
        path = os.path.join(config.CACHE_DIR, "secrets.json")
        if (os.getenv("SPT_KEYRING") or "").strip().lower() in ("off", "0", "no", "false"):
            # Same switch as config.py: no system keyring at all, only the private
            # file. The test runner sets it; without this the suites read (and a
            # locked keyring made them wait 18 s on) the user's real keyring.
            _default = SecretStore(file_path=path, use_keyring=False, which=lambda _name: None)
        else:
            _default = SecretStore(file_path=path)
    return _default
