"""Runtime configuration: paths, logging and Spotify credentials.

This module owns all the mutable process-wide state (credentials, loaded
config) so that every other module reads/writes a single source of truth via
attribute access (``config.CLIENT_ID`` etc.). Never do ``from .config import
CLIENT_ID`` for the mutable values or you will capture a stale copy.
"""

from __future__ import annotations

import os
import re
import sys
import json
import logging
from logging.handlers import RotatingFileHandler
from typing import Optional

# --------------------------------------------------------------------------- #
# Paths
# --------------------------------------------------------------------------- #
USER_HOME = os.path.expanduser("~")
USER_DOCS = os.path.join(USER_HOME, "Documents")
# SPT_TUI_CACHE_DIR redirects every cache/config/log path. The test runner points
# each suite at its own temp directory with it: the suites drive a real app, so
# without it they read and write the user's real token, playlist cache and log —
# and running them in parallel would have them race over those files.
# Otherwise the folder of an older version when it already exists, else the
# system's standard one (~/.local/share/spt-tui, %LOCALAPPDATA%\spt-tui,
# ~/Library/Application Support/spt-tui): platform_support.data_dir explains
# why and how to move an old one.
from .system import platform_support as _plat
CACHE_DIR = _plat.data_dir()
os.makedirs(CACHE_DIR, exist_ok=True)

CACHE_PATH = os.path.join(CACHE_DIR, ".cache_spotify_token")
CONFIG_PATH = os.path.join(CACHE_DIR, "spt_config.json")

LOG_DIR = _plat.log_dir(CACHE_DIR)          # ~/Library/Logs/spt-tui on macOS (new installs)
os.makedirs(LOG_DIR, exist_ok=True)
LOG_PATH = os.path.join(LOG_DIR, "spt_py_textual_spotify.log")

# --------------------------------------------------------------------------- #
# Logging (configured first so config loading can log failures safely)
# --------------------------------------------------------------------------- #
try:
    LOG_MAX_BYTES = int(os.getenv("SPT_LOG_MAX_BYTES", str(5 * 1024 * 1024)))
except Exception:
    LOG_MAX_BYTES = 5 * 1024 * 1024
try:
    LOG_BACKUP_COUNT = int(os.getenv("SPT_LOG_BACKUP_COUNT", "5"))
except Exception:
    LOG_BACKUP_COUNT = 5

_env_level = os.getenv("SPT_LOG_LEVEL", "INFO").upper()
ROOT_LOG_LEVEL = getattr(logging, _env_level, logging.INFO)

# Secrets never reach the log, whatever a message or an exception carries: a
# requests error prints the whole URL (Subsonic ?u=&t=&s=&p=, Last.fm api_key /
# sk / api_sig, an OAuth redirect with ?code=), spotipy can print headers.
_SECRET_QS = ("access_token", "refresh_token", "token", "t", "s", "p", "password", "passwd",
              "api_key", "apikey", "api_sig", "sk", "secret", "client_secret", "code", "key", "auth")
_REDACT_RES = (
    re.compile(r"([?&](?:%s)=)[^&#\s'\")]+" % "|".join(re.escape(k) for k in _SECRET_QS), re.I),
    re.compile(r"((?:\"|')?(?:access_token|refresh_token|client_secret|password|api_key|session_key|token)"
               r"(?:\"|')?\s*[:=]\s*(?:\"|')?)[^\s\"',}]{4,}", re.I),
    re.compile(r"(Authorization\W{1,4}(?:Bearer|Basic)\s+)[A-Za-z0-9._~+/=-]+", re.I),
    re.compile(r"(https?://)[^/\s:@]+:[^/\s@]+(?=@)"),      # user:password@host
)


def redact(text: str) -> str:
    """``text`` with every credential-looking value replaced by ``***``."""
    if not text:
        return text
    for rx in _REDACT_RES:
        text = rx.sub(lambda m: m.group(1) + "***", text)
    return text


class _RedactingFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        return redact(super().format(record))


_formatter = _RedactingFormatter("%(asctime)s [%(levelname)s] %(message)s")
# UTF-8 whatever the locale (cp1252 on Windows, ASCII with LC_ALL=C): a title in
# Japanese printed a "Logging error" traceback over the TUI and lost the line (F3B-1).
_handler = RotatingFileHandler(LOG_PATH, maxBytes=LOG_MAX_BYTES, backupCount=LOG_BACKUP_COUNT,
                               encoding="utf-8", errors="replace")
_handler.setFormatter(_formatter)
try:
    # The log can carry track names, paths and server URLs: owner only.
    if os.name != "nt":
        os.chmod(LOG_PATH, 0o600)
except OSError:
    pass
_handler.setLevel(ROOT_LOG_LEVEL)

root_logger = logging.getLogger()
root_logger.setLevel(ROOT_LOG_LEVEL)
root_logger.addHandler(_handler)

logger = logging.getLogger("spt_tui")
logger.setLevel(ROOT_LOG_LEVEL)


def set_log_level(name: str) -> None:
    """Change the log level now (``spt --log-level``: this module is already
    imported by then, so SPT_LOG_LEVEL set at that point is never read)."""
    level = getattr(logging, str(name or "").upper(), None)
    if not isinstance(level, int):
        return
    for target in (_handler, root_logger, logger):
        target.setLevel(level)

_IGNORED_SEEN: set = set()


def warn_ignored() -> None:
    """Call inside an ``except`` that only keeps the app running: the error and its
    traceback reach the log at the default level, once per place (timers repeat)."""
    frame = sys._getframe(1)
    site = (frame.f_code.co_filename, frame.f_lineno)
    if site in _IGNORED_SEEN:
        return
    _IGNORED_SEEN.add(site)
    logger.warning("ignored exception in %s (%s:%d)", frame.f_code.co_name,
                   os.path.basename(site[0]), site[1], exc_info=True)


for _noisy in ("spotipy", "requests", "urllib3"):
    logging.getLogger(_noisy).setLevel(logging.WARNING)

# --------------------------------------------------------------------------- #
# Local config file
# --------------------------------------------------------------------------- #
# True when spt_config.json exists but could not be read and no .bad copy of it
# could be made: saving then would replace every setting with the few in memory.
CONFIG_LOAD_FAILED = False
# Set when spt_config.json was unreadable at load (the app tells the user once).
CONFIG_UNREADABLE = False


def load_local_config() -> dict:
    global CONFIG_LOAD_FAILED, CONFIG_UNREADABLE
    CONFIG_LOAD_FAILED = False
    CONFIG_UNREADABLE = False
    try:
        if os.path.exists(CONFIG_PATH):
            with open(CONFIG_PATH, "r", encoding="utf-8") as f:
                data = json.load(f)
            if data is None:
                return {}
            if not isinstance(data, dict):
                raise ValueError("not a JSON object")
            return data
    except Exception as exc:
        # A broken file (hand edit, truncated sync copy) used to load as {} and
        # the next save rewrote it with that one setting: everything else was
        # lost. Keep the original as .bad first; if even that fails, refuse to
        # save over it (save_local_config checks CONFIG_LOAD_FAILED).
        CONFIG_UNREADABLE = True
        logger.error("spt_config.json unreadable (%s); starting with default settings", exc)
        try:
            import shutil
            shutil.copy2(CONFIG_PATH, CONFIG_PATH + ".bad")
            logger.error("the unreadable spt_config.json was copied to %s", CONFIG_PATH + ".bad")
        except Exception:
            CONFIG_LOAD_FAILED = True
            logger.exception("could not back up the unreadable spt_config.json; "
                             "settings will not be saved this session so it is not overwritten")
    return {}

import threading as _threading
import time as _time
_SAVE_LOCK = _threading.Lock()

_CRED_KEYS = ("client_id", "client_secret", "redirect_uri", "client_secret_store")

def replace_file(src: str, dst: str) -> None:
    """``os.replace`` that waits a moment on Windows: there it is refused ("Access is denied") while another
    thread, an antivirus or a sync program has the target open, and the change was lost."""
    for wait in (0.01, 0.03, 0.05, 0.1, 0.2, 0.4):
        try:
            os.replace(src, dst)
            return
        except PermissionError:
            if os.name != "nt":
                raise
            _time.sleep(wait)
    os.replace(src, dst)


def save_local_config(cfg: dict) -> bool:
    """Atomic write (unique temp file + rename) under a lock: several workers
    (playlist import, provider switch, settings) may save at the same time.
    Returns True if it was written (B12: callers said "saved" regardless)."""
    import tempfile
    if CONFIG_LOAD_FAILED:
        logger.warning("save_local_config skipped: spt_config.json is unreadable and has no .bad copy")
        return False
    with _SAVE_LOCK:
        tmp = None
        try:
            cfg = dict(cfg or {})
            # A file born in this version carries its stamp from the first save, so the
            # next start never takes it for an old file to migrate (v1 -> v2 below).
            if "config_version" not in cfg and _FRESH_INSTALL:
                cfg["config_version"] = CONFIG_VERSION
            # Safety net: a stale in-memory dict (loaded before the credentials
            # form ran) must never wipe the credentials already on disk.
            if any(k not in cfg for k in _CRED_KEYS):
                try:
                    with open(CONFIG_PATH, "r", encoding="utf-8") as f:
                        on_disk = json.load(f)
                    if isinstance(on_disk, dict):
                        for k in _CRED_KEYS:
                            if k not in cfg and on_disk.get(k):
                                cfg[k] = on_disk[k]
                except (OSError, ValueError):
                    pass
            d = os.path.dirname(os.path.abspath(CONFIG_PATH))
            fd, tmp = tempfile.mkstemp(prefix="spt_config.", suffix=".tmp", dir=d)
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(cfg or {}, f, ensure_ascii=False, indent=2)
                # On disk before the rename (like atomic_write_json, F3B-15): after a power
                # cut spt_config.json must be the old file or the new one, never empty.
                f.flush()
                os.fsync(f.fileno())
            replace_file(tmp, CONFIG_PATH)
            tmp = None
            return True
        except Exception:
            logger.exception("save_local_config failed")
            return False
        finally:
            if tmp:
                try:
                    os.unlink(tmp)
                except OSError:
                    pass

# --------------------------------------------------------------------------- #
# Settings format version. Settings are read with .get(key, default) everywhere,
# so a key added by a newer version simply takes its default with an older file,
# and keys this version does not know (written by a newer one) are kept as they
# are on every save. CONFIG_VERSION only changes when an existing key changes
# meaning or shape; migrate_config() then converts it, after a one-time backup
# of the file as it was (spt_config.json.pre-v<N>.bak). Nothing is ever dropped.
# --------------------------------------------------------------------------- #
CONFIG_VERSION = 3
CONFIG_MIGRATED_FROM = None      # the version an older file had, when it was migrated
# Title bar (top) and key-hints bar (bottom): optional, OFF by default since 2026-11-26
# (CONFIG_VERSION 2). Older files keep them on through migrate_config.
BARS_KEYS = ("show_header", "show_key_hints")
BARS_DEFAULT = False


def migrate_config(cfg: dict) -> "tuple[dict, bool]":
    """``(cfg, changed)``. Pure: no disk access. Unknown keys are kept."""
    if not isinstance(cfg, dict) or not cfg:
        return cfg if isinstance(cfg, dict) else {}, False
    try:
        old = int(cfg.get("config_version") or 0)
    except (TypeError, ValueError):
        old = 0
    if old >= CONFIG_VERSION:
        return cfg, False
    out = dict(cfg)
    # v0 -> v1: no key changed meaning; the version stamp is new. Each later step
    # (`if old < N: ...`) only rewrites its own keys.
    if old < 2:
        # v2 (2026-11-26): the title bar and the key-hints bar are OFF by default. A file
        # written before keeps what it showed: a missing key meant "shown", so it is
        # written down as True. An explicit choice (True or False) is never touched.
        for key in BARS_KEYS:
            if key not in out:
                out[key] = True
    if old < 3:
        # v3 (2026-11-26, §4.11): colour roles. ``accent_color`` keeps its meaning; a
        # valid value is written in its canonical form ("Pink" / "#FFF" -> "#rrggbb"),
        # so Settings shows the same thing the theme uses. Anything not understood is
        # left as it was (never dropped). ``color_roles`` / ``color_source`` are new
        # keys and need no conversion.
        try:
            from .ui.theming import normalize_color, parse_role_value
            acc = out.get("accent_color")
            if isinstance(acc, str) and acc.strip():
                canon = normalize_color(acc)
                if canon:
                    out["accent_color"] = canon
            roles = out.get("color_roles")
            if isinstance(roles, dict):
                fixed = dict(roles)
                for k, v in roles.items():
                    pv = parse_role_value(v)
                    if pv and pv != "auto":
                        fixed[k] = pv
                out["color_roles"] = fixed
        except Exception:
            logger.exception("config v3: colours left as they were")
    out["config_version"] = CONFIG_VERSION
    return out, True


def _apply_migration(cfg: dict) -> dict:
    global CONFIG_MIGRATED_FROM
    new, changed = migrate_config(cfg)
    if not changed or CONFIG_LOAD_FAILED:
        return new
    try:
        old = int(cfg.get("config_version") or 0)
    except (TypeError, ValueError):
        old = 0
    backup = f"{CONFIG_PATH}.pre-v{CONFIG_VERSION}.bak"
    try:
        if not os.path.exists(backup):
            import shutil
            shutil.copy2(CONFIG_PATH, backup)
            if os.name != "nt":
                os.chmod(backup, 0o600)
    except OSError:
        logger.warning("settings migration: no backup copy could be made; not migrating this session")
        return cfg
    CONFIG_MIGRATED_FROM = old
    if save_local_config(new):
        logger.info("settings migrated from format %s to %s (backup: %s)", old, CONFIG_VERSION, backup)
    return new


_FRESH_INSTALL = False            # no settings yet (first run): saves stamp CONFIG_VERSION
LOCAL_CFG = _apply_migration(load_local_config())
CONFIG_LOADED = bool(LOCAL_CFG)
_FRESH_INSTALL = not LOCAL_CFG and not CONFIG_LOAD_FAILED



def bar_shown(key: str, cfg: "dict | None" = None) -> bool:
    """Whether the bar ``key`` (one of BARS_KEYS) is on, for ``cfg`` (default: LOCAL_CFG)."""
    if cfg is None:
        cfg = LOCAL_CFG
    value = cfg.get(key) if isinstance(cfg, dict) else None
    return BARS_DEFAULT if value is None else value is not False


# Transparent background is the default since 2026-11-25: a key missing from the
# file means "transparent"; only an explicit ``false`` (saved from Settings >
# Appearance) keeps the opaque spt-teal look. Saved choices are never rewritten.
TRANSPARENT_DEFAULT = True


def transparent_background(cfg: "dict | None" = None) -> bool:
    """Whether the transparent look is on, for ``cfg`` (default: LOCAL_CFG)."""
    if cfg is None:
        cfg = LOCAL_CFG
    if not isinstance(cfg, dict):
        return TRANSPARENT_DEFAULT
    value = cfg.get("transparent_background")
    if value is None:
        return TRANSPARENT_DEFAULT
    return bool(value)


def has_spotify_credentials() -> bool:
    """True when client id and redirect URI are set (env or JSON). The client
    secret is optional: without it the sign-in uses PKCE."""
    return bool(CLIENT_ID and REDIRECT_URI)


# Where the client secret of the sign-in form is kept: the system keyring first
# (account below); spt_config.json in clear text only as the last resort.
SPOTIFY_SECRET_SERVICE = "spt-tui"              # same service as secret_store.SERVICE
SPOTIFY_SECRET_ACCOUNT = "spotify-client-secret"     # before 1.1: one entry for every app (read only)


def secret_account(client_id: Optional[str]) -> str:
    """The keyring account of one Spotify app's client secret: one entry PER Client ID
    (2026-12-03). With a single shared entry, signing in with another app (a second data
    folder, a test account) overwrote the secret of the first one, which then failed with
    "invalid_client". No Client ID: the old shared entry."""
    cid = (client_id or "").strip()
    return f"{SPOTIFY_SECRET_ACCOUNT}:{cid}" if cid else SPOTIFY_SECRET_ACCOUNT


def _current_client_id(cfg: Optional[dict] = None) -> str:
    if cfg is None:
        cfg = LOCAL_CFG if isinstance(LOCAL_CFG, dict) else {}
    return (os.getenv("SPOTIPY_CLIENT_ID") or cfg.get("client_id") or "").strip()
_SECRET_LOCK = _threading.Lock()
# save_credentials and migrate_secret_to_keyring both write the keyring and the
# JSON: one at a time, or a migration of the OLD secret could overwrite the new
# one in the keyring just saved by the form (Opus D review).
_CRED_LOCK = _threading.Lock()


def _keyring_store():
    """The keyring for the Spotify client secret, WITHOUT secret_store's private
    file (here the last resort is spt_config.json itself). SPT_KEYRING=off (the
    test runner) means no keyring at all."""
    from .privacy.secret_store import SecretStore
    if (os.getenv("SPT_KEYRING") or "").strip().lower() in ("off", "0", "no", "false"):
        return SecretStore(use_keyring=False, which=lambda _n: None, service=SPOTIFY_SECRET_SERVICE)
    return SecretStore(service=SPOTIFY_SECRET_SERVICE)


def _resolve_client_secret():
    """SPOTIPY_CLIENT_SECRET, else a clear-text secret in spt_config.json (last
    resort, or saved by an older version), else the keyring when the .json says
    it is there. None = PKCE."""
    env = os.getenv("SPOTIPY_CLIENT_SECRET")
    if env:
        return env
    cfg = LOCAL_CFG if isinstance(LOCAL_CFG, dict) else {}
    if cfg.get("client_secret"):
        return cfg["client_secret"]
    if cfg.get("client_secret_store") == "keyring":
        acct = secret_account(_current_client_id(cfg))
        try:
            st = _keyring_store()
            v = st.get(acct)
            if not v and acct != SPOTIFY_SECRET_ACCOUNT:
                # Saved by a version before 1.1 under the shared entry: still read, and copied
                # to this app's own entry (the shared one stays: another folder may use it).
                v = st.get(SPOTIFY_SECRET_ACCOUNT)
                if v:
                    try:
                        st.set(acct, v)
                    except Exception:
                        logger.debug("client secret: copy to its own entry failed", exc_info=True)
        except Exception:
            logger.exception("client secret: keyring lookup failed")
            v = None
        if v:
            return v
        logger.warning("client secret: it is in the keyring but could not be read "
                       "(locked or not answering); signing in without it (PKCE)")
    return None


# A keyring that said nothing (locked, timed out) is asked again after this
# long, not cached as "no secret" for the whole session (F3B-17).
SECRET_RETRY_S = 30.0
_secret_retry_at = 0.0


def __getattr__(name):
    if name == "CLIENT_SECRET":
        global _secret_retry_at
        with _SECRET_LOCK:
            g = globals()
            if "CLIENT_SECRET" in g:
                return g["CLIENT_SECRET"]
            cfg = LOCAL_CFG if isinstance(LOCAL_CFG, dict) else {}
            if _time.monotonic() < _secret_retry_at and not os.getenv("SPOTIPY_CLIENT_SECRET") \
                    and not cfg.get("client_secret"):
                return None                 # the keyring failed a moment ago: PKCE until the retry
            v = _resolve_client_secret()
            if v is None and cfg.get("client_secret_store") == "keyring" \
                    and not os.getenv("SPOTIPY_CLIENT_SECRET"):
                # It IS in the keyring, which did not answer: try again later.
                _secret_retry_at = _time.monotonic() + SECRET_RETRY_S
                return None
            g["CLIENT_SECRET"] = v
            return v
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def warm_client_secret() -> None:
    """Resolve CLIENT_SECRET on a worker at startup, so the first reader on the
    UI thread (Settings, the sign-in form) finds it cached instead of waiting
    for the keyring (F3B-17)."""
    try:
        globals().get("CLIENT_SECRET") or __getattr__("CLIENT_SECRET")
    except Exception:
        logger.debug("client secret warm-up failed", exc_info=True)


def save_credentials(client_id: str, client_secret: str, redirect_uri: str) -> str:
    """Persist the Spotify credentials, keeping every other setting and keeping
    the in-memory LOCAL_CFG in sync (later saves dump LOCAL_CFG whole).

    The secret goes to the keyring first. Returns where it went: "keyring" /
    "secret-tool"; "config" (no keyring at all: clear text in spt_config.json,
    the documented last resort); "config-fallback" (a keyring exists but refused
    or did not answer, e.g. locked: also clear text, and the caller must warn
    the user); "" (no secret: PKCE). Storing may wait for the user to unlock the
    keyring (up to a minute): call it from a worker thread when there is a secret."""
    if not client_secret:
        # PKCE (called on the UI thread): nothing goes to the keyring, so no
        # lock; a migration running meanwhile sees the JSON changed and stops.
        return _save_credentials_locked(client_id, client_secret, redirect_uri)
    with _CRED_LOCK:
        return _save_credentials_locked(client_id, client_secret, redirect_uri)


def _save_credentials_locked(client_id: str, client_secret: str, redirect_uri: str) -> str:
    global LOCAL_CFG, CLIENT_ID, CLIENT_SECRET, REDIRECT_URI, CONFIG_LOADED
    where, in_json, marker = "", "", ""
    if client_secret:
        store = _keyring_store()
        secure = store.backend() in ("keyring", "secret-tool")
        used = store.set(secret_account(client_id), client_secret) if secure else None
        if used:
            where, marker = used, "keyring"
        else:
            where, in_json = ("config-fallback" if secure else "config"), client_secret
            logger.warning("client secret saved in clear text in spt_config.json (%s)",
                           "the keyring refused it or did not answer" if secure else
                           "no keyring here: no Python 'keyring' package with a backend and no "
                           "'secret-tool' (libsecret) found; install one and it moves on the next start")
    if not isinstance(LOCAL_CFG, dict):
        LOCAL_CFG = {}
    was_in_keyring = LOCAL_CFG.get("client_secret_store") == "keyring"
    # client_secret / client_secret_store always present (maybe empty) so the
    # safety net in save_local_config does not restore old values from disk.
    LOCAL_CFG.update(client_id=client_id, client_secret=in_json, redirect_uri=redirect_uri,
                     client_secret_store=marker)
    global CREDENTIALS_SAVE_FAILED
    # The sign-in works this session either way; the form says when it will
    # not survive a restart (F3B-16: "saved" was reported regardless).
    CREDENTIALS_SAVE_FAILED = save_local_config(LOCAL_CFG) is False
    CLIENT_ID, CLIENT_SECRET, REDIRECT_URI = client_id, (client_secret or None), redirect_uri  # type: ignore[name-defined]  # module __getattr__
    CONFIG_LOADED = True
    if not client_secret and was_in_keyring:
        _forget_keyring_secret_later()
    return where


CREDENTIALS_SAVE_FAILED = False


def _forget_keyring_secret_later() -> None:
    """Moving to PKCE (empty secret) left the old client secret in the keyring
    for good (F3B-16, F3E-19). Deleted on a worker (a locked keyring may wait),
    and only if no secret was saved again meanwhile."""
    def work():
        with _CRED_LOCK:
            cfg = LOCAL_CFG if isinstance(LOCAL_CFG, dict) else {}
            if cfg.get("client_secret_store") == "keyring" or cfg.get("client_secret"):
                return
            try:
                st = _keyring_store()
                gone = False
                for acct in {secret_account(_current_client_id(cfg)), SPOTIFY_SECRET_ACCOUNT}:
                    gone = bool(st.delete(acct)) or gone
                if gone:
                    logger.info("client secret: the old one was removed from the keyring (PKCE now)")
            except Exception:
                logger.debug("client secret: removing the old one from the keyring failed", exc_info=True)
    _threading.Thread(target=work, name="spt-secret-forget", daemon=True).start()

def migrate_secret_to_keyring(store=None) -> str:
    """A client secret left in clear text in spt_config.json (saved when no
    keyring was found, e.g. the first start on a user's PC with a minimal PATH,
    D-3) goes to the keyring as soon as there is one, and out of the JSON.

    Only after reading it back from the keyring and finding the same value;
    the backups of spt_config.json (``*.bak`` beside it) lose their copy too.
    The secret is never logged. Returns the backend used ("keyring" /
    "secret-tool"), or "" when nothing was moved (no secret in the JSON, no
    keyring, or it refused). May wait for the user to unlock the keyring:
    call it from a worker thread."""
    with _CRED_LOCK:
        return _migrate_secret_locked(store)


def _migrate_secret_locked(store=None) -> str:
    cfg = LOCAL_CFG if isinstance(LOCAL_CFG, dict) else {}
    secret = cfg.get("client_secret")
    if not isinstance(secret, str) or not secret or CONFIG_LOAD_FAILED:
        return ""
    st = store if store is not None else _keyring_store()
    try:
        if st.backend() not in ("keyring", "secret-tool"):
            return ""
        acct = secret_account(_current_client_id(cfg))
        used = st.set(acct, secret)
        if not used or st.get(acct) != secret:
            logger.warning("client secret: the keyring did not keep it; it stays in spt_config.json")
            return ""
    except Exception:
        logger.warning("client secret: moving it to the keyring failed; it stays in spt_config.json",
                       exc_info=False)
        return ""
    with _SECRET_LOCK:
        cur = LOCAL_CFG if isinstance(LOCAL_CFG, dict) else {}
        if cur.get("client_secret") != secret:
            return ""                       # changed meanwhile (the setup form): leave it
        cur["client_secret"] = ""
        cur["client_secret_store"] = "keyring"
        if not save_local_config(cur):
            logger.warning("client secret: copied to the keyring but spt_config.json could not be rewritten")
            return ""
    _scrub_secret_backups(secret)
    logger.info("client secret moved from spt_config.json to the keyring (%s)", used)
    return used


def _scrub_secret_backups(secret: str) -> None:
    """Blank the same secret in the spt_config.json backups (pre-v<N>.bak)."""
    folder = os.path.dirname(CONFIG_PATH)
    base = os.path.basename(CONFIG_PATH)
    try:
        names = [n for n in os.listdir(folder) if n.startswith(base) and n.endswith(".bak")]
    except OSError:
        return
    for n in names:
        path = os.path.join(folder, n)
        try:
            with open(path, "r", encoding="utf-8") as fh:
                data = json.load(fh)
            if not isinstance(data, dict) or data.get("client_secret") != secret:
                continue
            data["client_secret"] = ""
            data["client_secret_store"] = "keyring"
            tmp = path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as fh:
                json.dump(data, fh, indent=2, ensure_ascii=False)
            try:
                os.chmod(tmp, 0o600)
            except OSError:
                pass
            replace_file(tmp, path)
        except (OSError, ValueError):
            logger.debug("could not scrub the secret from %s", n)


# --------------------------------------------------------------------------- #
# Human-readable size parsing (lyrics cache size cap)
#
# The app stores the cap internally as a plain byte count (matching the existing
# ``_LYRICS_CACHE_MAX_BYTES`` field), so the user-facing setting is parsed into
# bytes on save and formatted back to a human-readable string on display. Units
# are binary (1 MB = 1024*1024 bytes) to stay consistent with the current
# byte-based cap. An explicit MB/GB suffix is REQUIRED — a bare number is
# rejected so the unit is never ambiguous.
# --------------------------------------------------------------------------- #
_SIZE_UNITS = {"MB": 1024 * 1024, "GB": 1024 * 1024 * 1024}
_SIZE_RE = re.compile(r"^\s*(\d+(?:[.,]\d+)?)\s*([A-Za-z]+)\s*$")   # "1,5 GB" too (Spanish decimal comma, A-5)

LYRICS_CACHE_DEFAULT_BYTES = 2 * 1024 * 1024              # matches the in-app default
LYRICS_CACHE_MIN_BYTES = 1 * 1024 * 1024                  # 1 MB floor
LYRICS_CACHE_MAX_BYTES_LIMIT = 8 * 1024 * 1024 * 1024     # 8 GB ceiling

def parse_size(text: str) -> "int | None":
    """Parse a human-readable size like ``'200 MB'`` or ``'1 GB'`` into a byte
    count. Requires an explicit MB/GB suffix (case-insensitive); a bare number,
    an unsupported unit, a non-positive value or any other malformed input
    returns ``None``."""
    if not isinstance(text, str):
        return None
    m = _SIZE_RE.match(text)
    if not m:
        return None
    value, unit = m.group(1), m.group(2).upper()
    mult = _SIZE_UNITS.get(unit)
    if mult is None:
        return None
    try:
        n = float(value.replace(",", "."))
    except (TypeError, ValueError):
        return None
    if n <= 0:
        return None
    return int(round(n * mult))

def format_size(num_bytes: int) -> str:
    """Format a byte count back into a human-readable ``'N MB'`` / ``'N GB'``
    string, always with an explicit unit. Uses GB once the value is at least
    1 GB, MB otherwise; drops a trailing ``.0`` for whole numbers."""
    try:
        n = int(num_bytes)
    except (TypeError, ValueError):
        n = 0
    gb = n / (1024 * 1024 * 1024)
    if gb >= 1:
        return (f"{gb:.0f} GB" if gb == int(gb) else f"{gb:.1f} GB")
    mb = n / (1024 * 1024)
    return (f"{mb:.0f} MB" if mb == int(mb) else f"{mb:.1f} MB")

# --------------------------------------------------------------------------- #
# Spotify credentials (env vars take precedence over the local config file)
# --------------------------------------------------------------------------- #
CLIENT_ID = os.getenv("SPOTIPY_CLIENT_ID") or (LOCAL_CFG.get("client_id") if isinstance(LOCAL_CFG, dict) else None)
# CLIENT_SECRET is resolved on first use (module __getattr__ below): it may live
# in the keyring, and a keyring lookup must not run at import time.
REDIRECT_URI = os.getenv("SPOTIPY_REDIRECT_URI") or (LOCAL_CFG.get("redirect_uri") if isinstance(LOCAL_CFG, dict) else None)

SCOPE = " ".join([
    "user-read-private",
    "user-read-playback-state",
    "user-modify-playback-state",
    "user-read-currently-playing",
    "user-read-recently-played",
    "user-read-playback-position",
    "app-remote-control",
    "playlist-read-private",
    "playlist-read-collaborative",
    "playlist-modify-public",
    "playlist-modify-private",
    "user-follow-read",
    "user-follow-modify",
    "user-top-read",
    "user-library-read",
    "user-library-modify",
    "ugc-image-upload",            # the cover of a copied playlist (spotify/playlist_copy.py)
])

