"""Upload downloaded songs to a remote Navidrome over WebDAV, then ask it to rescan.

Navidrome (and the Subsonic API) has no upload endpoint: it only reads its music
folder. So the file travels over plain HTTP(S) to a WebDAV server that exposes
that folder (``rclone serve webdav``, Caddy/nginx/Apache WebDAV, Nextcloud…;
nothing to install on the user's side besides what the server already has), and
the Subsonic ``startScan`` call, which Navidrome does support, makes it show up.

* :class:`WebDAVClient`   -- ``HEAD`` / ``MKCOL`` / ``PUT`` with basic auth.
* :func:`remote_path`     -- ``Artist/Album/NN - Title.ext`` from the file's metadata.
* :func:`start_scan`      -- Subsonic ``startScan`` (token + salt auth).
* :func:`upload_pending`  -- upload what a store has not sent yet: an
  :class:`OfflineStore` (YouTube Music downloads) or a :class:`LocalUploadSource`
  (the local music folder), which share the same small interface.
* :class:`UploadRegistry` -- what this computer already sent to each WebDAV
  server (tracks, and the Navidrome playlists an import created), on disk.

Passwords are never written here: the caller passes them in (from the keyring).
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import secrets
import threading
import time
from typing import Callable, Dict, List, Optional, Tuple
from urllib.parse import quote

from ..config import logger
from ..i18n import t as _t

CLIENT_NAME = "spt-tui"
UNKNOWN_ALBUM = "Singles"
_BAD_CHARS = re.compile(r'[\\/:*?"<>|\x00-\x1f]')


WEBDAV_PASSWORD_ENV = "SPT_WEBDAV_PASSWORD"


def webdav_account(url: str, user: str) -> str:
    """Keyring account name for one WebDAV server + user."""
    return f"webdav:{user}@{(url or '').rstrip('/')}"


def load_settings(cfg: dict, store=None) -> Tuple[Optional[dict], str]:
    """Everything an upload needs, from ``spt_config.json`` + the keyring/env.
    Returns ``(settings, "")`` or ``(None, "what is missing")``. ``scan`` may be
    None when the Subsonic server is not configured (the files still go up; the
    user then rescans from Navidrome)."""
    cfg = cfg if isinstance(cfg, dict) else {}
    url = str(cfg.get("webdav_url") or "").strip().rstrip("/")
    user = str(cfg.get("webdav_user") or "").strip()
    if not url:
        return None, _t("Set the WebDAV URL in Settings > Upload to Navidrome first.")
    if store is None:
        from ..privacy.secret_store import default_store
        store = default_store()
    password = ""
    try:
        password = store.get(webdav_account(url, user), env=WEBDAV_PASSWORD_ENV) or ""
    except Exception:
        logger.exception("WebDAV password lookup failed")
    if user and not password:
        return None, (_t("No WebDAV password saved for {} at {}: enter it again in Settings (it is stored per URL "
                         "+ user, so changing either one forgets it) or export {}.", user, url, WEBDAV_PASSWORD_ENV))
    scan = None
    sub_url = str(cfg.get("subsonic_url") or "").strip().rstrip("/")
    sub_user = str(cfg.get("subsonic_user") or "").strip()
    if sub_url and sub_user:
        from ..providers.subsonic import PASSWORD_ENV, password_account
        try:
            sub_pw = store.get(password_account(sub_url, sub_user), env=PASSWORD_ENV) or ""
        except Exception:
            sub_pw = ""
        if sub_pw:
            scan = {"url": sub_url, "user": sub_user, "password": sub_pw}
    return {"url": url, "user": user, "password": password, "scan": scan}, ""


class UploadError(RuntimeError):
    """An upload step failed (the text is safe to show: no URLs with secrets).
    ``fatal``: every other file would fail the same way (login refused, server
    unreachable), so the run stops. Decided by this flag, not by the message,
    which is translated."""

    def __init__(self, *args, fatal: bool = False, refused: bool = False):
        super().__init__(*args)
        self.fatal = fatal
        self.refused = refused          # the server said no to a PUT: it wrote nothing


NOT_WEBDAV = ("This address does not accept uploads (405). Check that the WebDAV URL is the one of your "
              "WebDAV server, not Navidrome's.")


NO_SPACE = "The server has no free space left (507)."

MAX_FAILS_IN_A_ROW = 8     # uploads failing one after another: it is the server, not the files

PART_MAX_BYTES = 180       # leaves room for "NN - ", " [id]" and the extension


def clean_part(text: str, fallback: str) -> str:
    """One path component: no separators or reserved characters, no trailing dots."""
    # A lone "?" (the album "?") would become "_": the full-width "？" keeps the name readable
    # and is valid everywhere (Windows/SMB shares too). The tags keep the real "?".
    s = _BAD_CHARS.sub("_", str(text or "").replace("?", "\uff1f")).strip().strip(".")
    s = s[:120]
    # Servers cap a name at 255 BYTES: 120 CJK characters are 360 (D15).
    while len(s.encode("utf-8")) > PART_MAX_BYTES:
        s = s[:-1]
    return s.strip().strip(".").strip() or fallback    # the cut above can leave a trailing dot or space


def remote_path(track: dict, info: Optional[dict], filename: str) -> str:
    """``Artist/Album/NN - Title.ext``. Artist = album artist, else first artist;
    album ``?``/missing -> ``Singles``; ``NN`` only when the track number is known,
    ``D-NN`` on a multi-disc album."""
    info = info or {}
    ext = os.path.splitext(filename)[1] or ".opus"
    artists = [a.get("name") for a in (track.get("artists") or []) if isinstance(a, dict) and a.get("name")]
    album_artists = [str(a) for a in (info.get("album_artists") or []) if a]
    artist = clean_part((album_artists or artists or [""])[0], "Unknown Artist")
    alb = track.get("album")
    album = str(info.get("album") or (alb.get("name") if isinstance(alb, dict) else alb) or "").strip()
    album = clean_part(album, UNKNOWN_ALBUM) if album.lower() not in ("-", "unknown", "unknown album") else UNKNOWN_ALBUM
    title = clean_part(info.get("title") or track.get("name"), "Track")
    try:
        n = int(info.get("track_no") or 0)
    except (TypeError, ValueError):
        n = 0
    try:
        disc = int(info.get("disc_no") or 0) if (int(info.get("disc_total") or 0) > 1
                                                  or int(info.get("disc_no") or 0) > 1) else 0
    except (TypeError, ValueError):
        disc = 0
    num = (f"{disc}-{n:02d}" if disc else f"{n:02d}") if n > 0 else ""
    stem = f"{num} - {title}" if num and album != UNKNOWN_ALBUM else title
    return f"{artist}/{album}/{stem}{ext}"


def sends_password_in_clear(url: str) -> bool:
    """True for ``http://`` to a host that is not this machine or a private LAN address: the
    password goes with Basic auth, readable by anyone on the way."""
    import ipaddress
    from urllib.parse import urlparse
    u = urlparse(str(url or ""))
    if u.scheme != "http":
        return False
    host = (u.hostname or "").lower()
    if host in ("localhost", "") or host.endswith((".local", ".ts.net")) or "." not in host and not host.count(":"):
        return False
    try:
        ip = ipaddress.ip_address(host)
        # 100.64.0.0/10 is where Tailscale lives (.ts.net too): encrypted on its way.
        tailnet = ip.version == 4 and ip in ipaddress.ip_network("100.64.0.0/10")
        return not (ip.is_loopback or ip.is_private or ip.is_link_local or tailnet)
    except ValueError:
        return True


class WebDAVClient:
    def __init__(self, base_url: str, user: str = "", password: str = "", *,
                 session=None, timeout: float = 60.0, verify: bool = True):
        if not (base_url or "").lower().startswith(("http://", "https://")):
            raise UploadError(_t("The WebDAV URL must start with http:// or https://"))
        self.base = base_url.rstrip("/")
        self.timeout = timeout
        if session is None:
            import requests
            session = requests.Session()
        self.session = session
        self.session.verify = verify
        if user:
            self.session.auth = (user, password or "")
        self._made: set = set()

    def url(self, rel: str) -> str:
        return self.base + "/" + "/".join(quote(p) for p in rel.strip("/").split("/") if p)

    def check(self) -> None:
        """Raise UploadError if the server/credentials are not usable."""
        r = self._req("PROPFIND", "", headers={"Depth": "0"})
        if r.status_code in (401, 403):
            raise UploadError(_t("The WebDAV server refused the user/password."), fatal=True)
        if r.status_code == 405:        # a web page or Navidrome itself, not WebDAV
            raise UploadError(_t(NOT_WEBDAV), fatal=True)
        if r.status_code >= 400:
            raise UploadError(_t("The WebDAV server answered {}.", r.status_code))

    RETRY_WAITS = (2.0, 6.0, 15.0)      # a single dropped connection must not end a long import
    _sleep = staticmethod(time.sleep)

    def _req(self, method: str, rel: str, **kw):
        last = None
        for attempt in range(len(self.RETRY_WAITS) + 1):
            try:
                return self.session.request(method, self.url(rel) if rel else self.base + "/",
                                            timeout=self.timeout, **kw)
            except Exception as exc:
                last = exc
                if attempt >= len(self.RETRY_WAITS):
                    break
                logger.warning("WebDAV %s %s: %s, retrying in %.0f s", method, rel, type(exc).__name__,
                               self.RETRY_WAITS[attempt])
                self._sleep(self.RETRY_WAITS[attempt])
                data = kw.get("data")
                if hasattr(data, "seek"):
                    try:
                        data.seek(0)            # an upload starts again from the beginning
                    except Exception:
                        break
        raise UploadError(_t("Could not reach the WebDAV server ({}).", type(last).__name__), fatal=True) from last

    def exists(self, rel: str, size: Optional[int] = None) -> bool:
        """True if the file is on the server. With ``size``, a file whose
        Content-Length differs (an upload cut halfway) does not count, so it
        is uploaded again instead of being marked done for good (D15)."""
        r = self._req("HEAD", rel)
        if r.status_code in (401, 403):
            raise UploadError(_t("The WebDAV server refused the user/password."), fatal=True)
        if r.status_code in (500, 502, 503, 504, 408, 429):
            # The server is struggling (restarting, overloaded): it did NOT say the file is missing.
            # False here made forget_missing unmark every file during a NAS restart.
            raise UploadError(_t("The WebDAV server could not answer ({}).", r.status_code))
        if r.status_code != 200:
            return False
        if size is not None:
            try:
                remote = int((getattr(r, "headers", None) or {}).get("Content-Length"))
            except (TypeError, ValueError):
                return True          # no size given by the server: trust the HEAD
            return remote == int(size)
        return True

    def mkcols(self, rel_dir: str) -> None:
        """Create each folder level (already existing is fine)."""
        parts, cur = [p for p in rel_dir.strip("/").split("/") if p], ""
        for p in parts:
            cur = f"{cur}/{p}" if cur else p
            if cur in self._made:
                continue
            r = self._req("MKCOL", cur)
            # 201 created; 405 already exists; 301/302 some servers redirect to the slash form.
            if r.status_code in (401, 403):
                raise UploadError(_t("The WebDAV server refused the user/password (or no write permission)."), fatal=True)
            if r.status_code == 507:
                raise UploadError(_t(NO_SPACE), fatal=True)
            if r.status_code not in (200, 201, 204, 301, 302, 405):
                raise UploadError(_t("Could not create the folder '{}' ({}).", cur, r.status_code))
            self._made.add(cur)

    @staticmethod
    def safe_file_rel(rel: str) -> bool:
        """A path DELETE may touch: relative, one file (an audio extension), no
        "..", no empty part, never a folder (T1, 2026-11-26)."""
        rel = str(rel or "")
        parts = rel.split("/")
        # B06 (2026-11-27): no "\" (a separator on a Windows server), ":" or
        # control characters either: clean_part never writes them.
        if re.search(r'[\\:\x00-\x1f]', rel):
            return False
        return (bool(rel) and not rel.startswith("/") and not rel.endswith("/")
                and all(p and p not in (".", "..") for p in parts)
                and rel.lower().endswith(LOCAL_READY_EXT))

    def delete(self, rel: str) -> str:
        """DELETE one file the app uploaded: ``"deleted"`` or ``"absent"`` (404:
        already gone). Refuses anything but a single audio file path
        (``safe_file_rel``). Only called by navidrome_delete after the user's
        explicit confirmation."""
        if not self.safe_file_rel(rel):
            raise UploadError(_t("Refused to delete '{}': not a single audio file.", rel), fatal=True)
        r = self._req("DELETE", rel)
        if r.status_code in (401, 403):
            raise UploadError(_t("The WebDAV server refused the user/password (or no write permission)."), fatal=True)
        if r.status_code == 404:
            return "absent"
        if r.status_code not in (200, 202, 204):
            raise UploadError(_t("The server refused to delete it ({}).", r.status_code))
        return "deleted"

    def put(self, rel: str, local_path: str) -> None:
        self.mkcols(os.path.dirname(rel))
        with open(local_path, "rb") as fh:
            r = self._req("PUT", rel, data=fh)
        if r.status_code in (401, 403):
            raise UploadError(_t("The WebDAV server refused the user/password (or no write permission)."), fatal=True,
                              refused=True)
        if r.status_code == 405:
            raise UploadError(_t(NOT_WEBDAV), fatal=True, refused=True)
        if r.status_code == 507:
            raise UploadError(_t(NO_SPACE), fatal=True)
        if r.status_code not in (200, 201, 204):
            raise UploadError(_t("The upload was refused ({}).", r.status_code), refused=r.status_code < 500)


def start_scan(subsonic_url: str, user: str, password: str, *, session=None, timeout: float = 20.0) -> bool:
    """Subsonic ``startScan`` (Navidrome rescans its folder). True if the server
    accepted it; never raises."""
    try:
        if session is None:
            import requests
            session = requests
        salt = secrets.token_hex(6)
        token = hashlib.md5(((password or "") + salt).encode("utf-8")).hexdigest()
        r = session.get(subsonic_url.rstrip("/") + "/rest/startScan",
                        params={"u": user, "t": token, "s": salt, "v": "1.16.1", "c": CLIENT_NAME, "f": "json"},
                        timeout=timeout)
        body = r.json().get("subsonic-response", {})
        return r.status_code == 200 and body.get("status") == "ok"
    except Exception as exc:
        # No exc_info: a requests error carries the URL, and the URL carries the token and salt.
        logger.debug("startScan failed: %s", type(exc).__name__)
        return False


UNFINISHED_FILE = "navidrome_unfinished.json"
_UNFINISHED_LOCK = threading.Lock()


def unfinished(url: str, add: Optional[bool] = None) -> bool:
    """Whether a PUT to ``url`` was started and never confirmed (cut, or spt closed): the file
    there is ours and incomplete, so it is sent again over it. ``add`` notes or clears it."""
    from .. import config
    from ..library.local_library import atomic_write_json
    path = os.path.join(config.CACHE_DIR, UNFINISHED_FILE)
    with _UNFINISHED_LOCK:
        try:
            with open(path, "r", encoding="utf-8") as fh:
                urls = set(json.load(fh))
        except (OSError, ValueError, TypeError):
            urls = set()
        was = url in urls
        if add is not None and add != was:
            urls ^= {url}
            try:
                atomic_write_json(path, sorted(urls))
            except OSError:
                logger.debug("could not note the unfinished upload", exc_info=True)
        return was


def _address(client, rel: str) -> str:
    url = getattr(client, "url", None)
    return url(rel) if callable(url) else rel


def free_name(client, rel: str, path: str, track: dict, lyrics, owned: bool, tag: str) -> str:
    """``rel``, unless a file this app never sent is there with other content (the user's own rip of
    the same song): then ``rel`` with ``tag``, so nothing of theirs is overwritten."""
    if owned or unfinished(_address(client, rel)) or not client.exists(rel):
        return rel
    try:
        if client.exists(rel, size=os.path.getsize(path)):
            return rel                  # the same file
    except OSError:
        return rel                      # our own file cannot be read: the put says so
    try:
        tmp = lyrics(path, track) if lyrics else None
    except Exception:
        tmp = None                      # as in put_checked: no lyrics never stops an upload
    if tmp:
        try:
            if client.exists(rel, size=os.path.getsize(tmp)):
                return rel              # our copy with the lyrics inside
        finally:
            if os.path.exists(tmp):
                os.remove(tmp)
    stem, ext = os.path.splitext(rel)
    return f"{stem} [{clean_part(tag, 'x')[:24]}]{ext}"


def put_checked(client, rel: str, path: str, track: dict,
                lyrics: Optional[Callable[[str, dict], Optional[str]]] = None) -> Tuple[bool, int]:
    """Send ``path`` to ``rel`` unless the server has it whole; ``(sent, size on the server)``.

    The server's copy may be the original OR the copy with the lyrics inside (``lyrics(path,
    track)`` -> a temporary copy, deleted here; the original is never touched): that one is
    bigger, so comparing only with the original's size re-sent every song that got lyrics
    whenever the "already sent" mark was lost. After a put the size is checked: a cut upload
    raises UploadError and is NOT marked (it used to be marked as sent by `u`)."""
    try:
        size: Optional[int] = os.path.getsize(path)
    except OSError:
        size = None                  # gone meanwhile: the put below says so (OSError for the caller)
    if client.exists(rel, size=size):
        return False, int(size or 0)
    tmp = None
    try:
        try:
            tmp = lyrics(path, track) if lyrics else None
        except Exception:
            tmp = None
        up = tmp or path
        if tmp:
            size = os.path.getsize(tmp)
            if client.exists(rel, size=size):
                return False, size
        unfinished(_address(client, rel), True)
        try:
            client.put(rel, up)
        except UploadError as exc:
            if exc.refused:
                unfinished(_address(client, rel), False)
            raise
        size = os.path.getsize(up)
    finally:
        if tmp and os.path.exists(tmp):
            try:
                os.remove(tmp)
            except OSError:
                logger.debug("could not delete the lyrics copy %s", tmp)
    if not client.exists(rel, size=size):
        raise UploadError(_t("The server does not have the whole file after the upload."))
    unfinished(_address(client, rel), False)
    return True, size


def forget_missing(store, client: WebDAVClient, *, should_stop: Optional[Callable[[], bool]] = None,
                   workers: int = 6) -> int:
    """B19 (2026-12-02): the «sent» marks are a cache, the server is the truth. Ask
    the server (one HEAD per file, a few at a time) for every copy ``store`` gives as
    sent; the ones it no longer has are pending again, so ``upload_pending`` sends
    them (a library emptied on the NAS was never uploaded again). Any doubt (no
    answer, network error) keeps the mark; a refused login raises UploadError.
    Returns how many were unmarked (saved)."""
    items_fn = getattr(store, "uploaded_items", None)
    items = list(items_fn()) if callable(items_fn) else []
    if not items:
        return 0
    from concurrent.futures import ThreadPoolExecutor

    def gone(item) -> bool:
        if should_stop is not None and should_stop():
            return False
        try:
            return not client.exists(item[1])
        except UploadError as exc:
            if getattr(exc, "fatal", False):
                raise
            return False
        except Exception:
            logger.debug("could not check %s on the server", item[1], exc_info=True)
            return False
    with ThreadPoolExecutor(max_workers=max(1, min(workers, len(items))), thread_name_prefix="spt-head") as ex:
        flags = list(ex.map(gone, items))
    lost = [tid for (tid, _rel), g in zip(items, flags) if g]
    for tid in lost:
        store.unmark_uploaded(tid)
    if lost:
        logger.info("Navidrome upload: %d file(s) marked as sent are no longer on the server", len(lost))
        store.save()
    return len(lost)


def upload_pending(store, client: WebDAVClient, *, scan: Optional[Callable[[], bool]] = None,
                   should_stop: Callable[[], bool] = None,
                   progress: Callable[[int, int, str], None] = None,
                   only: Optional[List[str]] = None,
                   lyrics: Optional[Callable[[str, dict], Optional[str]]] = None) -> Dict[str, object]:
    """Upload the copies of ``store`` not uploaded yet (or just ``only``).
    Skips files that already exist remotely (and marks them). One failing track
    does not stop the others, but an auth/connection error does.
    Copies that are not readable by a server yet (untagged ``.webm``) are left out and counted in ``not_ready``.
    Returns ``{"uploaded": n, "skipped": n, "failed": [(id, reason)], "scanned": bool, "not_ready": n}``."""
    ids = [i for i in (only if only is not None else store.not_uploaded()) if store.has(i)]
    out = {"uploaded": 0, "skipped": 0, "failed": [], "scanned": False, "not_ready": 0}
    ready = [i for i in ids if store.ready_for_upload(i)]
    out["not_ready"] = len(ids) - len(ready)          # left for later, NOT marked as uploaded
    ids = ready
    taken = dict(store.uploaded_paths()) if hasattr(store, "uploaded_paths") else {}
    lower = {k.casefold(): v for k, v in taken.items()}      # a share may ignore case
    fail_run = 0
    try:
        for n, tid in enumerate(ids, 1):
            if should_stop is not None and should_stop():
                break
            path = store.path_for(tid)
            meta = store.entry_info(tid)
            if not path or not isinstance(meta, dict):
                continue            # gone since the list was made (L4-6)
            try:
                rel = remote_path(meta.get("track") or {}, meta.get("info") or {}, os.path.basename(path))
            except Exception as exc:
                out["failed"].append((tid, type(exc).__name__))
                continue
            owned = taken.get(rel) == tid
            if lower.get(rel.casefold(), tid) != tid:
                # Another track already owns this path (live and studio version with the same title and
                # no track number): keep both, or the second would be "skipped" without ever uploading.
                stem, ext = os.path.splitext(rel)
                rel = f"{stem} [{clean_part(tid, 'x')[:24]}]{ext}"
            if progress:
                progress(n, len(ids), rel)
            try:
                rel = free_name(client, rel, path, meta.get("track") or {}, lyrics,
                                owned or taken.get(rel) == tid, str(tid))
                taken[rel] = lower[rel.casefold()] = tid
                sent, _size = put_checked(client, rel, path, meta.get("track") or {}, lyrics)
                out["uploaded" if sent else "skipped"] += 1
                store.mark_uploaded(tid, rel)
                fail_run = 0
            except UploadError as exc:
                out["failed"].append((tid, str(exc)))
                if getattr(exc, "fatal", False):
                    break               # the rest would fail the same way
                fail_run += 1
                if fail_run >= MAX_FAILS_IN_A_ROW:
                    break
            except OSError as exc:
                # The file went away / is not readable (deleted between path_for and
                # put): this track fails, the others go on (L4-6).
                out["failed"].append((tid, f"{type(exc).__name__}: {exc.strerror or exc}"))
    finally:
        # Even if something unexpected stops the loop, the tracks already
        # uploaded keep their mark (L4-6).
        store.save()
    if scan is not None and (out["uploaded"] or out["skipped"]):
        out["scanned"] = bool(scan())
    return out


# --------------------------------------------------------------------------- #
# What was already sent (local files, imports): one JSON per computer
# --------------------------------------------------------------------------- #
REGISTRY_FILE = "navidrome_uploads.json"
_REGISTRY_FILE_LOCK = threading.RLock()      # saves of different registry instances in this process


class UploadRegistry:
    """``CACHE_DIR/navidrome_uploads.json``: per WebDAV server (its URL, no
    secret), the tracks sent (``key -> {"path", "size", "at", "server_id"}``)
    and the Navidrome playlists an import made (``source key -> playlist id``).
    Keys: ``local:<track id>`` (hash of the path) for a local file, ``ytmusic:<video id>``
    for a YouTube Music song. Thread-safe; ``save()`` writes atomically."""

    def __init__(self, server: str, *, path: Optional[str] = None, now: Callable[[], float] = None):
        import threading
        import time
        from .. import config
        self.server = (server or "").rstrip("/")
        self.path = path or os.path.join(config.CACHE_DIR, REGISTRY_FILE)
        self._now = now or time.time
        self._lock = threading.RLock()
        self._touched: set = set()          # track keys this instance changed / dropped since it loaded
        self._dropped: set = set()
        self._pl_touched: set = set()
        self._data = self._load()

    def _load(self) -> dict:
        import json
        try:
            with open(self.path, "r", encoding="utf-8") as fh:
                raw = json.load(fh)
        except FileNotFoundError:
            raw = None
        except Exception:
            logger.exception("upload registry unreadable; starting a new one")
            from ..library.local_library import keep_bad_copy
            keep_bad_copy(self.path)
            raw = None
        if not isinstance(raw, dict) or not isinstance(raw.get("servers"), dict):
            raw = {"version": 1, "servers": {}}
        srv = raw["servers"].get(self.server)
        if not isinstance(srv, dict):
            srv = raw["servers"][self.server] = {}
        for k in ("tracks", "playlists"):
            if not isinstance(srv.get(k), dict):
                srv[k] = {}
        return raw

    @property
    def _srv(self) -> dict:
        return self._data["servers"][self.server]

    def get(self, key: str) -> Optional[dict]:
        with self._lock:
            e = self._srv["tracks"].get(str(key))
            return dict(e) if isinstance(e, dict) else None

    def done(self, key: str) -> bool:
        """Sent (or found on the server) already."""
        e = self.get(key)
        return bool(e and (e.get("path") or e.get("server_id")))

    def mark(self, key: str, *, path: str = "", size: Optional[int] = None, server_id: str = "",
             album_id: str = "", src: Optional[dict] = None, sent: Optional[bool] = None) -> None:
        """Record a track: where it went, its size, its id on the server (once
        found) and ``src`` (title / artists / album / duration, to find it with
        search3 on a later run). ``sent``: True = this app's PUT wrote the file
        (``"sent": True``); False = the file was already there with the same
        size (``"found_there": True`` unless an upload of ours is recorded):
        only the first kind can ever be offered for deletion (navidrome_delete)."""
        with self._lock:
            e = self._srv["tracks"].setdefault(str(key), {})
            self._touched.add(str(key))
            self._dropped.discard(str(key))
            if sent is True:
                e["sent"] = True
                e.pop("found_there", None)
            elif sent is False and not e.get("sent"):
                e["found_there"] = True
            if path:
                e["path"] = path
            if size is not None:
                e["size"] = int(size)
            if server_id:
                e["server_id"] = str(server_id)
            if album_id:
                e["album_id"] = str(album_id)
            if src:
                e["src"] = {k: src.get(k) for k in ("name", "artists", "album", "duration_ms")}
            e["at"] = self._now()

    def forget(self, key: str) -> Optional[dict]:
        """Drop a track's record (its file was deleted from the server)."""
        with self._lock:
            e = self._srv["tracks"].pop(str(key), None)
            self._dropped.add(str(key))
            self._touched.discard(str(key))
            return dict(e) if isinstance(e, dict) else None

    def paths(self) -> Dict[str, str]:
        """``{remote path: key}`` of what was sent."""
        with self._lock:
            return {str(e["path"]): k for k, e in self._srv["tracks"].items()
                    if isinstance(e, dict) and e.get("path")}

    def path_owners(self) -> List[Tuple[str, str]]:
        """``[(key, remote path)]`` of every record with a path (B04: unlike
        ``paths()``, two keys sharing a path are both listed)."""
        with self._lock:
            return [(k, str(e["path"])) for k, e in self._srv["tracks"].items()
                    if isinstance(e, dict) and e.get("path")]

    def without_server_id(self) -> List[str]:
        """Keys sent (or recorded) whose id on the server is not known yet."""
        with self._lock:
            return [k for k, e in self._srv["tracks"].items() if isinstance(e, dict) and not e.get("server_id")]

    def playlist(self, source_key: str) -> Optional[str]:
        with self._lock:
            v = self._srv["playlists"].get(str(source_key))
            return str(v) if v else None

    def playlist_ids(self) -> set:
        """Server playlist ids already tied to some source playlist."""
        with self._lock:
            return {str(v) for v in self._srv["playlists"].values() if v}

    def set_playlist(self, source_key: str, playlist_id: str) -> None:
        with self._lock:
            self._srv["playlists"][str(source_key)] = str(playlist_id)
            self._pl_touched.add(str(source_key))

    def save(self) -> None:
        from ..library.local_library import atomic_write_json
        with self._lock, _REGISTRY_FILE_LOCK:
            try:
                # Another operation (an upload, a review's delete) may have saved since this one loaded:
                # write what THIS instance changed on top of the file as it is now, not the old copy of it.
                fresh = self._load()
                mine, theirs = self._srv, fresh["servers"][self.server]
                for k in self._touched:
                    if k in mine["tracks"]:
                        theirs["tracks"][k] = mine["tracks"][k]
                for k in self._dropped:
                    theirs["tracks"].pop(k, None)
                for k in self._pl_touched:
                    if k in mine["playlists"]:
                        theirs["playlists"][k] = mine["playlists"][k]
                atomic_write_json(self.path, fresh)
                self._data = fresh
                self._touched.clear()
                self._dropped.clear()
                self._pl_touched.clear()
            except Exception:
                logger.exception("could not save the upload registry")


LOCAL_READY_EXT = (".mp3", ".flac", ".ogg", ".opus", ".m4a", ".aac", ".wav", ".wma", ".aiff",
                   ".aif", ".ape", ".wv", ".mpc", ".dsf")      # what Navidrome (taglib) reads


class LocalUploadSource:
    """The local music folder as an upload store for :func:`upload_pending`:
    same methods as :class:`~spt_tui.library.offline.OfflineStore`, the bookkeeping in
    an :class:`UploadRegistry`. ``tracks`` are the local provider's tracks
    (``_path`` + tags); the files themselves are only read, never changed."""

    def __init__(self, tracks: List[dict], registry: UploadRegistry):
        self.registry = registry
        self._tracks: Dict[str, dict] = {}
        for t in tracks or []:
            p = t.get("_path") if isinstance(t, dict) else None
            if p:
                # The local provider's id is a hash of the path: stable, and short
                # enough to tell two files apart in a "[id]" suffix.
                tid = str(t.get("id") or hashlib.sha1(os.path.abspath(p).encode("utf-8", "surrogatepass")).hexdigest()[:16])
                self._tracks["local:" + tid] = t

    def ids(self) -> List[str]:
        return list(self._tracks)

    def not_uploaded(self) -> List[str]:
        return [k for k in self._tracks if not self.registry.done(k)]

    def has(self, key) -> bool:
        t = self._tracks.get(str(key))
        return bool(t and os.path.isfile(t["_path"]))

    def ready_for_upload(self, key) -> bool:
        t = self._tracks.get(str(key))
        return bool(t) and os.path.splitext(t["_path"])[1].lower() in LOCAL_READY_EXT

    def path_for(self, key) -> Optional[str]:
        t = self._tracks.get(str(key))
        return t["_path"] if t and os.path.isfile(t["_path"]) else None

    def entry_info(self, key) -> Optional[dict]:
        t = self._tracks.get(str(key))
        if not t:
            return None
        alb = t.get("album") if isinstance(t.get("album"), dict) else {}
        info = {"album": alb.get("name") or "", "title": t.get("name") or "",
                "track_no": t.get("track_number") or 0, "disc_no": t.get("disc_number") or 0}
        if t.get("_album_artist"):
            info["album_artists"] = [t["_album_artist"]]
        if (info["album"] or "") == "(no album)":
            info["album"] = ""
        return {"track": {"id": str(key), "name": t.get("name") or "", "artists": list(t.get("artists") or []),
                          "album": {"name": info["album"]}},
                "info": info, "uploaded": self.registry.get(key)}

    def mark_uploaded(self, key, remote_path: str) -> None:
        p = self.path_for(key)
        size = None
        try:
            size = os.path.getsize(p) if p else None
        except OSError:
            pass
        self.registry.mark(str(key), path=remote_path, size=size)

    def uploaded_paths(self) -> dict:
        return self.registry.paths()

    def uploaded_items(self) -> List[Tuple[str, str]]:
        """``[(key, remote path)]`` of THIS folder's files the registry gives as sent (B19)."""
        out = []
        for k in self._tracks:
            e = self.registry.get(k) or {}
            if e.get("path"):
                out.append((k, str(e["path"])))
        return out

    def unmark_uploaded(self, key) -> None:
        self.registry.forget(str(key))

    def save(self) -> None:
        self.registry.save()
