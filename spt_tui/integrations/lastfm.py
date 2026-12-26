"""Last.fm scrobbling: the same job as ListenBrainz (spt_tui/integrations/scrobble.py), sent
to Last.fm's API. ``LastfmClient.submit`` takes the ListenBrainz-shaped payloads
the ``Scrobbler`` produces, so one more ``Scrobbler`` with its own queue file
is all the app needs.

Last.fm needs an API account (https://www.last.fm/api/account/create): its API
key and shared secret, plus a session key obtained once by approving the app in
the browser (``request_token`` -> ``auth_url`` -> ``fetch_session``). All three
live in the keyring, never in the JSON config or the log.
"""

from __future__ import annotations

import hashlib
import os
from typing import List, Optional, Tuple

from .. import __version__
from ..config import logger
from .scrobble import ScrobbleError
from ..i18n import t as _t

API_ROOT = "https://ws.audioscrobbler.com/2.0/"
AUTH_URL = "https://www.last.fm/api/auth/"
QUEUE_FILE = "scrobble_queue_lastfm.json"
ACCOUNTS = {"key": "lastfm-api-key", "secret": "lastfm-api-secret", "session": "lastfm-session",
            "user": "lastfm-user"}
ENVS = {"key": "SPT_LASTFM_API_KEY", "secret": "SPT_LASTFM_API_SECRET",
        "session": "SPT_LASTFM_SESSION"}
# Error codes that will not fix themselves: bad key / session / signature / suspended.
FATAL = {4, 9, 10, 13, 14, 15, 26}
# The request's data was rejected (6 = invalid parameters): retrying the same
# listens can never work, so they are dropped instead of blocking the queue.
BAD_DATA = {6}


def _store(store=None):
    if store is None:
        from ..privacy.secret_store import default_store
        store = default_store()
    return store


def credentials(store=None, *, env=None) -> dict:
    """``{key, secret, session, user}`` (missing ones are None). May touch the
    keyring: call it off the UI thread."""
    env = os.environ if env is None else env
    out = {}
    try:
        st = _store(store)
    except Exception:
        logger.exception("lastfm: no secret store")
        st = None
    for name, account in ACCOUNTS.items():
        v = (env.get(ENVS.get(name, "")) or "").strip() if name in ENVS else ""
        if not v and st is not None:
            try:
                v = (st.get(account) or "").strip()
            except Exception:
                logger.exception("lastfm: credential lookup failed")
                v = ""
        out[name] = v or None
    return out


def store_credential(name: str, value: str, store=None) -> Optional[str]:
    """Keep one of ``key`` / ``secret`` / ``session`` / ``user`` in the keyring.
    Returns the backend used, or None."""
    value = (value or "").strip()
    if name not in ACCOUNTS or not value:
        return None
    try:
        return _store(store).set(ACCOUNTS[name], value)
    except Exception:
        logger.exception("lastfm: storing a credential failed")     # never log the value
        return None


def sign(params: dict, secret: str) -> str:
    raw = "".join(f"{k}{params[k]}" for k in sorted(params) if k not in ("format", "callback"))
    return hashlib.md5((raw + secret).encode("utf-8")).hexdigest()


class LastfmClient:
    def __init__(self, api_key: str, secret: str, session_key: Optional[str] = None, *,
                 session=None, root: str = API_ROOT, timeout: float = 10.0):
        self._key, self._secret, self._sk = api_key, secret, session_key
        self._root, self._timeout, self._session = root, timeout, session

    def _http(self):
        if self._session is None:
            import requests
            self._session = requests.Session()
        return self._session

    def _call(self, method: str, params: dict, *, signed: bool = True, post: bool = True) -> dict:
        p = {"method": method, "api_key": self._key, **{k: str(v) for k, v in params.items()}}
        if signed:
            p["api_sig"] = sign(p, self._secret)
        p["format"] = "json"
        headers = {"User-Agent": f"spt-tui/{__version__} (https://github.com/naarvent/spt-tui)"}
        try:
            http = self._http()
            if post:
                r = http.post(self._root, data=p, headers=headers, timeout=self._timeout)
            else:
                r = http.get(self._root, params=p, headers=headers, timeout=self._timeout)
        except Exception as exc:
            raise ScrobbleError(_t("network: {}", type(exc).__name__)) from exc
        try:
            data = r.json() if r.content else {}
        except ValueError:
            data = {}
        if isinstance(data, dict) and data.get("error"):
            try:
                code = int(data.get("error") or 0)
            except (TypeError, ValueError):
                code = 0             # a foreign error body: not one of Last.fm's codes
            raise ScrobbleError(f"Last.fm error {code}: {data.get('message') or ''}".strip(),
                                retry=code not in FATAL, bad_data=code in BAD_DATA)
        if r.status_code in (400, 401, 403):
            # A refusal with no Last.fm error in it: pause (the queue is kept).
            raise ScrobbleError(f"HTTP {r.status_code}", retry=False)
        if r.status_code >= 400:
            # 408 / 429 / a proxy's HTML page / 5xx: transient. Pausing the whole
            # session on a 429 without a body lost every later scrobble (L4-2).
            raise ScrobbleError(f"HTTP {r.status_code}")
        return data if isinstance(data, dict) else {}

    # -- one-time sign-in -------------------------------------------------- #
    def request_token(self) -> str:
        return str(self._call("auth.getToken", {}, post=False).get("token") or "")

    def auth_url(self, token: str) -> str:
        return f"{AUTH_URL}?api_key={self._key}&token={token}"

    def fetch_session(self, token: str) -> Tuple[str, str]:
        """``(session key, user name)`` once the user approved ``token`` in the browser."""
        s = self._call("auth.getSession", {"token": token}, post=False).get("session") or {}
        self._sk = str(s.get("key") or "")
        return self._sk, str(s.get("name") or "")

    # -- the Scrobbler's client interface ----------------------------------- #
    def validate(self) -> Tuple[bool, str]:
        if not self._sk:
            return False, _t("not connected yet")
        try:
            u = self._call("user.getInfo", {"sk": self._sk}).get("user") or {}
        except ScrobbleError as exc:
            return False, str(exc)
        return True, str(u.get("name") or "")

    @staticmethod
    def _fields(item: dict, suffix: str = "") -> dict:
        meta = item.get("track_metadata") or {}
        info = meta.get("additional_info") or {}
        names = info.get("artist_names") or []
        out = {f"artist{suffix}": names[0] if names else meta.get("artist_name") or "",
               f"track{suffix}": meta.get("track_name") or ""}
        if meta.get("release_name"):
            out[f"album{suffix}"] = meta["release_name"]
        def num(v):
            # A bad number in a saved queue must not block every later flush (F3C-11).
            try:
                return int(float(v))
            except (TypeError, ValueError, OverflowError):
                return None
        dur = num(info.get("duration_ms"))
        if dur:
            out[f"duration{suffix}"] = dur // 1000
        ts = num(item.get("listened_at"))
        if ts:
            out[f"timestamp{suffix}"] = ts
        return out

    def submit(self, listen_type: str, payload: List[dict]) -> None:
        if not self._sk:
            raise ScrobbleError(_t("not connected to Last.fm"), retry=False)
        if listen_type == "playing_now":
            if payload:
                data = self._call("track.updateNowPlaying", {**self._fields(payload[0]), "sk": self._sk})
                self._expect(data, "nowplaying")
            return
        params = {"sk": self._sk}
        for i, item in enumerate(payload[:50]):
            params.update(self._fields(item, f"[{i}]"))
        self._expect(self._call("track.scrobble", params), "scrobbles")

    @staticmethod
    def _expect(data, key: str) -> None:
        """A 200 that is not Last.fm's answer (a hotel / captive portal page)
        is no success: the listens stay queued (F3C-2)."""
        if not isinstance(data, dict) or key not in data:
            raise ScrobbleError(_t("unexpected answer from Last.fm"))


def default_client() -> Optional[LastfmClient]:
    c = credentials()
    if not (c["key"] and c["secret"] and c["session"]):
        return None
    return LastfmClient(c["key"], c["secret"], c["session"])
