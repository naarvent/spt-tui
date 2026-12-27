"""Spotify provider: Spotify Web API wrapper, rate limiting and OAuth handling.

This is the historical ``SpotifyClient`` (``spt_tui/spotify/spotify_client.py`` still
re-exports it under that name), now a :class:`Provider`. On top of the original
behaviour it detects the account tier: with a Free account (``product !=
"premium"``) the Web API refuses every playback-control call, so the provider
reports a degraded :class:`Capabilities` set instead of letting each keypress
fail — search, library, likes and playlists keep working.
"""

from __future__ import annotations

import json
import math
import os
import re
import time
import threading
from typing import Dict, List, Optional

import spotipy
from spotipy.cache_handler import MemoryCacheHandler
from spotipy.oauth2 import SpotifyOAuth, SpotifyPKCE, SpotifyClientCredentials

from .. import config
from ..config import logger, CACHE_PATH, SCOPE
from . import spotify_fmt
from .spotify_feed import SpotifyFeedMixin, refuses_uris
from .base import Capabilities, Provider, ProviderError, ProviderUnsupported, empty_page, liked_signature
from ..i18n import t as _t

# Capabilities of a Premium (or not yet detected) account.
# Top tracks / related artists exist in the Web API but Spotify removed them for
# development-mode apps (related artists and recommendations: 27 Nov 2024;
# artist top tracks: February 2026 migration guide). They are tried once and,
# on 403/404, reported as unavailable for the rest of the session.
_PREMIUM_CAPS = Capabilities(supports_local_player=True, needs_spotify_auth=True,
                             can_artist_top_tracks=True, can_related_artists=True,
                             can_radio=True)
# Free account: the Web API answers 403 PREMIUM_REQUIRED to every player
# endpoint, and librespot also needs Premium.
_FREE_CAPS = _PREMIUM_CAPS.replace(
    can_play=False, can_control_playback=False, can_seek=False,
    can_set_volume=False, can_shuffle_repeat=False, can_control_queue=False,
    can_list_devices=False, supports_local_player=False)

FREE_NOTICE = ("Spotify Free account: playback control needs Premium, so play/pause/"
               "seek/volume are disabled. Search, library, likes and playlists still "
               "work.")


def is_premium_required_error(exc: BaseException) -> bool:
    """True for spotipy's 403 PREMIUM_REQUIRED (or its text form)."""
    reason = str(getattr(exc, "reason", "") or "")
    return "PREMIUM_REQUIRED" in reason or "PREMIUM_REQUIRED" in str(exc) \
        or "Premium required" in str(exc)

class SignInRequiredError(ProviderError):
    """There is no usable cached token: the user has to sign in again from the app."""


class QuotaExceededError(ProviderError):
    """429 with ``"reason": "QUOTA_EXCEEDED"``: the user's own Spotify app has used up its
    allowance. Not a burst: asking again does not help, so it is never retried."""
    http_status = 429


QUOTA_MESSAGE = ("Your Spotify app has used up the requests Spotify allows it for now. This is Spotify's limit, "
                 "not a fault of spt-tui: try again later.")


def _no_prompt(*_a, **_k):
    # spotipy would print the authorize URL and block on input() (or a 60 s local
    # server) in whatever worker thread made the call, writing over the TUI (S-3).
    raise SignInRequiredError(_t("Spotify sign-in needed: sign in again from the app."))


class _NoPromptOAuth(SpotifyOAuth):
    get_auth_response = _no_prompt


class _NoPromptPKCE(SpotifyPKCE):
    _get_auth_response = _no_prompt


# Seconds a token request may take: spotipy's OAuth managers have no timeout of their own, and a
# server that accepts the connection and never answers held the worker thread for good.
AUTH_TIMEOUT = 15


def _auth_manager(*, client_id=None, client_secret=None, redirect_uri=None, scope=None,
                  cache_path=None, open_browser=True, show_dialog=False, state=None,
                  interactive=True):
    """The OAuth manager for the configured credentials. Without a client secret
    it is the PKCE flow (nothing secret to keep on disk; the Spotify app only
    needs its redirect URI registered); with one, the classic code flow.
    ``interactive=False`` (the client used by the app's calls) never asks for a
    login on the terminal: it raises SignInRequiredError instead."""
    if client_secret:
        cls = SpotifyOAuth if interactive else _NoPromptOAuth
        return cls(client_id=client_id, client_secret=client_secret,
                   redirect_uri=redirect_uri, scope=scope, cache_path=cache_path,
                   open_browser=open_browser, show_dialog=show_dialog, state=state,
                   requests_timeout=AUTH_TIMEOUT)
    cls = SpotifyPKCE if interactive else _NoPromptPKCE
    return cls(client_id=client_id, redirect_uri=redirect_uri, scope=scope,
               cache_path=cache_path, open_browser=open_browser, state=state,
               requests_timeout=AUTH_TIMEOUT)


def client_credentials_manager():
    """The app's own token (Client ID + secret), kept in memory only: spotipy's default writes it to
    ``.cache`` in whatever folder the program was started from."""
    return SpotifyClientCredentials(client_id=config.CLIENT_ID, client_secret=config.CLIENT_SECRET,
                                    cache_handler=MemoryCacheHandler(), requests_timeout=AUTH_TIMEOUT)


class MissingCredentialsError(ProviderError):
    """client_id / client_secret / redirect_uri are not set."""


class RateLimiter:
    def __init__(self, max_calls: int = 25, period: float = 1.0) -> None:
        self.max_calls = max(1, int(max_calls))
        period = float(period)
        # "nan" / "inf" from SPT_RATE_PERIOD would turn the limiter off (or sleep for ever).
        self.period = period if math.isfinite(period) and period > 0 else 1.0
        self._lock = threading.Lock()
        self._tokens = self.max_calls
        self._last = time.monotonic()  # immune to wall-clock jumps (F3A-9)

    def acquire(self) -> None:
        with self._lock:
            now = time.monotonic()
            elapsed = now - self._last
            if elapsed >= self.period or elapsed < 0:
                self._tokens = self.max_calls
                self._last = now

            if self._tokens > 0:
                self._tokens -= 1
                return None

            to_wait = min(self.period, max(0.0, self.period - (now - self._last)))
        time.sleep(to_wait)
        return self.acquire()

# spotipy retries a 429 three times in quick succession by default (each retry
# counts against the same limit): one retry, a longer pause.
SPOTIPY_KW = {"status_retries": 1, "backoff_factor": 1.0}

# urllib3 sleeps the whole Retry-After inside the call, with no cap: a 429 with
# "Retry-After: 3600" froze the calling thread for an hour. Only a Retry-After
# of at most this many seconds is waited (and retried once); a longer one fails
# at once and the cooldown below takes its real value.
MAX_RETRY_WAIT = 8
_RETRY_AFTER = threading.local()   # the last 429's Retry-After (and "quota"), per calling thread

# Methods whose request may be sent again after a server error. Not POST: "next song", "add to the
# queue" or "add to the playlist" would happen twice when only the answer was lost.
RETRY_METHODS = frozenset({"GET", "PUT", "DELETE"})


def _is_quota_response(response) -> bool:
    """The 429's JSON body says ``"reason": "QUOTA_EXCEEDED"``."""
    try:
        err = json.loads(response.data or b"{}").get("error")
        return isinstance(err, dict) and str(err.get("reason") or "").upper() == "QUOTA_EXCEEDED"
    except Exception:
        return False


def _base_retry():
    """spotipy's Retry subclass (it only adds a log line), else urllib3's own:
    a spotipy release that drops ``spotipy.util.Retry`` must not break the import."""
    r = getattr(getattr(spotipy, "util", None), "Retry", None)
    if isinstance(r, type):
        return r
    from urllib3.util.retry import Retry
    return Retry


_BaseRetry = _base_retry()


def _retry_hook_available(cls=None) -> bool:
    """The cap hooks spotipy's private ``Spotify._build_session`` (spotipy
    2.26). If a release renames it, the override is never called: no crash,
    spotipy's own retries (the uncapped sleep) and a warning in the log."""
    return callable(getattr(spotipy.Spotify if cls is None else cls, "_build_session", None))


_RETRY_CAP_WARNED = False


def _warn_retry_cap_off(why: str) -> None:
    global _RETRY_CAP_WARNED
    if not _RETRY_CAP_WARNED:
        _RETRY_CAP_WARNED = True
        logger.warning("Spotify Retry-After cap is OFF (%s): spotipy's own retries apply "
                       "and a long Retry-After may block the calling thread", why)


class _CappedRetry(_BaseRetry):
    def increment(self, method=None, url=None, response=None, error=None, _pool=None, _stacktrace=None):
        if response is not None:
            status = getattr(response, "status", None)
            wait = None
            # A 503 (or 413) may carry a Retry-After too: urllib3 would sleep it whole as well.
            try:
                wait = self.parse_retry_after(response.headers.get("Retry-After") or "")
            except Exception:
                wait = None
            # spotipy raises its SpotifyException(429) without the headers, so
            # keep the value for note_rate_limited (same thread, same call).
            quota = status == 429 and _is_quota_response(response)
            if status == 429:
                _RETRY_AFTER.value = wait
                _RETRY_AFTER.quota = quota
            if quota or (wait is not None and wait > MAX_RETRY_WAIT):
                # status=0: this increment exhausts the retries, so urllib3
                # raises at once instead of sleeping.
                return _BaseRetry.increment(self.new(status=0), method, url, response=response,
                                            error=error, _pool=_pool, _stacktrace=_stacktrace)
        return super().increment(method, url, response=response, error=error,
                                 _pool=_pool, _stacktrace=_stacktrace)


class _Spotify(spotipy.Spotify):
    """spotipy.Spotify whose HTTP retries never sleep more than MAX_RETRY_WAIT."""
    def _build_session(self):
        super()._build_session()
        # Anything unexpected (another session type, renamed Retry fields in a
        # new spotipy/urllib3): keep spotipy's session as it is and say so.
        try:
            import requests
            from urllib3.util.retry import Retry
            old = self._session.get_adapter("https://").max_retries
            if not isinstance(old, Retry):
                raise TypeError(f"unexpected retry object {type(old).__name__}")
            retry = _CappedRetry(
                total=old.total, connect=old.connect, read=old.read,
                allowed_methods=RETRY_METHODS, status=old.status,
                backoff_factor=old.backoff_factor, status_forcelist=old.status_forcelist)
            adapter = requests.adapters.HTTPAdapter(max_retries=retry)
            self._session.mount("http://", adapter)
            self._session.mount("https://", adapter)
        except Exception as exc:
            _warn_retry_cap_off(f"{type(exc).__name__}: {exc}")


if not _retry_hook_available():
    _warn_retry_cap_off("spotipy.Spotify has no _build_session")


def _take_retry_after() -> float:
    wait = getattr(_RETRY_AFTER, "value", None)
    _RETRY_AFTER.value = None
    return float(wait or 0)


def _take_quota(exc: BaseException) -> bool:
    """This thread's last 429 was the app's quota, not a burst (spotipy keeps the reason only when
    it did not retry)."""
    quota = bool(getattr(_RETRY_AFTER, "quota", False))
    _RETRY_AFTER.quota = False
    return quota or "QUOTA_EXCEEDED" in f"{getattr(exc, 'reason', '') or ''} {exc}".upper()

# Rate limiting (HTTP 429): after one, background polls stand still for a while
# (Retry-After, at least 10 s, doubling with each new 429 up to 5 min) instead of
# asking again and again. A successful call clears the strikes.
_COOLDOWN = {"until": 0.0, "strikes": 0}
_COOLDOWN_LOCK = threading.Lock()


def rate_limit_left() -> float:
    """Seconds left of the 429 cooldown (0 when none)."""
    return max(0.0, _COOLDOWN["until"] - time.monotonic())


def _server_error_status(exc: BaseException) -> str:
    """spotipy reports "too many retries" as a 429 whatever the status was: the real one
    ("500") when it was not a 429, else "" (S-13)."""
    m = re.search(r"too many (\d{3}) error", str(getattr(exc, "reason", "") or ""))
    return m.group(1) if m and m.group(1) != "429" else ""


def note_rate_limited(exc: BaseException) -> float:
    retry = 0
    try:
        headers = getattr(exc, "headers", None) or {}
        retry = int(float(headers.get("Retry-After") or headers.get("retry-after") or 0))
    except Exception:
        retry = 0
    if not retry:
        retry = int(_take_retry_after())   # spotipy drops the headers on a 429
    with _COOLDOWN_LOCK:
        _COOLDOWN["strikes"] = min(_COOLDOWN["strikes"] + 1, 6)
        wait = max(retry, min(300, 10 * 2 ** (_COOLDOWN["strikes"] - 1)))
        _COOLDOWN["until"] = max(_COOLDOWN["until"], time.monotonic() + wait)
    status = _server_error_status(exc)
    if status:
        logger.warning("spotify: server errors (%s) after retries, background polls paused for %d s",
                       status, wait)
    else:
        logger.warning("spotify: rate limited (429), background polls paused for %d s", wait)
    return wait


# Calls that change what plays: the app polls again right after one of them
# (app/playback.py _sync_due), whichever view or key sent it.
_MUTATING = frozenset({"start_playback", "pause_playback", "next_track", "previous_track", "seek_track",
                       "transfer_playback", "shuffle", "repeat", "volume", "add_to_queue"})
_STATE_CHANGED = {"at": 0.0}


def state_changed_at() -> float:
    """time.monotonic() of the last call that changed the playback (0 if none)."""
    return _STATE_CHANGED["at"]


def _note_call_ok() -> None:
    _RETRY_AFTER.value = None      # a retried 429 that then succeeded
    _RETRY_AFTER.quota = False
    if _COOLDOWN["strikes"]:
        with _COOLDOWN_LOCK:
            _COOLDOWN["strikes"] = 0


# Results per search request that Spotify accepts for this app (see _search_wrapper).
_SEARCH_CAP = [50]


def _is_limit_error(exc: BaseException) -> bool:
    return getattr(exc, "http_status", None) == 400 and "limit" in str(exc).lower()


# Refresh tokens die 6 months after the user authorized the app (Spotify, 2026-06-18).
SIGN_IN_EXPIRED = "Your Spotify sign-in has expired: sign in again from the app."


def drop_revoked_token(exc) -> bool:
    """A refresh refused with ``invalid_grant``: the token is dead for good, so it is
    deleted (never retried) and the next start goes through the sign-in."""
    if getattr(exc, "error", None) != "invalid_grant":
        return False
    try:
        os.remove(CACHE_PATH)
    except FileNotFoundError:
        pass
    except OSError:
        logger.warning("spotify: could not delete the expired token", exc_info=True)
    logger.info("spotify: the refresh token was refused (invalid_grant); sign-in needed")
    return True


class _SpotifyProxy:
    def __init__(self, sp, rate_limiter: Optional[RateLimiter] = None):
        self._sp = sp
        self._rl = rate_limiter

    def __getattr__(self, name):
        attr = getattr(self._sp, name)
        if name == "search" and callable(attr):
            return self._search_wrapper(attr)
        return self._wrap(name, attr)

    def _search_wrapper(self, attr):
        """search() within Spotify's per-request limit.

        The Feb-2026 migration guide (vault note «endpoints retirados», not checked
        against a real account) caps ``search`` at 10 results per request for
        development-mode apps; older or Extended-Quota apps still take 50 (S-6).
        A larger limit is tried as asked; if Spotify answers 400 about the limit,
        the cap is remembered for the session and the same results are fetched in
        pages of 10, so callers get what they asked for in both cases."""
        call = self._wrap("search", attr)

        def search(q, limit=10, offset=0, type="track", market=None, **kw):
            limit = int(limit or 10)
            offset = int(offset or 0)
            if limit <= _SEARCH_CAP[0]:
                try:
                    return call(q, limit=limit, offset=offset, type=type, market=market, **kw)
                except Exception as exc:
                    if limit <= 10 or not _is_limit_error(exc):
                        raise
                    _SEARCH_CAP[0] = 10
                    logger.info("spotify: search limit %d refused, using pages of 10", limit)
            merged: Dict[str, dict] = {}
            wanted = [k.strip() for k in str(type or "track").split(",") if k.strip()]
            got = 0
            # Each kind goes on while IT has more: a search with no artists still has 25 songs.
            while got < limit and wanted:
                n = min(10, limit - got)
                res = call(q, limit=n, offset=offset + got, type=",".join(wanted), market=market, **kw) or {}
                for k, v in res.items():
                    if not isinstance(v, dict):
                        continue
                    if k not in merged:
                        merged[k] = {**v, "items": []}
                    merged[k]["items"].extend(v.get("items") or [])
                    merged[k]["next"] = v.get("next")
                wanted = [k for k in wanted if (res.get(k + "s") or {}).get("next")]
                got += n
            for v in merged.values():
                v["limit"] = limit
                v["offset"] = offset
            return merged
        return search

    def _wrap(self, name, attr):
        if callable(attr):
            def wrapped(*args, **kwargs):
                try:
                    if self._rl:
                        self._rl.acquire()
                except Exception:
                    pass
                try:
                    out = attr(*args, **kwargs)
                except Exception as exc:
                    if getattr(exc, "http_status", None) == 429:
                        quota = _take_quota(exc)
                        if name in _MUTATING and not quota and _server_error_status(exc):
                            # The device failed to do it (librespot with nothing to resume answers
                            # 500 to a transfer): it says nothing about Spotify's limits.
                            logger.warning("spotify: %s failed (%s); not a limit, no pause", name,
                                           _server_error_status(exc))
                            raise
                        note_rate_limited(exc)
                        if quota:
                            raise QuotaExceededError(_t(QUOTA_MESSAGE)) from exc
                    if drop_revoked_token(exc):
                        raise SignInRequiredError(_t(SIGN_IN_EXPIRED)) from exc
                    raise
                _note_call_ok()
                if name in _MUTATING:
                    _STATE_CHANGED["at"] = time.monotonic()
                return out
            return wrapped
        return attr

# What to say when Spotify answers 403/404 to an endpoint it retired for
# development-mode apps (Extended Quota apps may still have it).
RETIRED_ENDPOINTS = {
    "top_tracks": ("Artist top tracks: Spotify removed this endpoint for development-mode "
                   "apps (Feb 2026)."),
    "related": ("Related artists: Spotify no longer gives this to development-mode apps "
                "(since Nov 2024)."),
    "recommendations": ("Spotify recommendations: removed for development-mode apps "
                        "(since Nov 2024)."),
}


# Checked 2026-11-07: the Web API has no download endpoint, and Premium's
# offline downloads exist only inside Spotify's own apps, encrypted (DRM).
# Saving librespot's decrypted stream would be circumventing that, so it is
# not done. Pending: revisit if Spotify ever offers a sanctioned way.
DOWNLOAD_UNSUPPORTED = ("Offline downloads are not possible with Spotify: the Web API has no download "
                        "endpoint and Premium downloads only work inside Spotify's own apps (DRM). "
                        "Pending; use YouTube Music or Subsonic for offline copies.")


def _is_bad_id_error(exc: BaseException) -> bool:
    """A 400/404 about the id itself ("Non existing id", "invalid id"): that one
    artist or seed is wrong, the endpoint is fine (S-4)."""
    text = (str(getattr(exc, "msg", "") or "") + " " + str(exc)).lower()
    return ("non existing id" in text or "invalid id" in text
            or "invalid base62" in text or "not found: id" in text)


def is_retired_endpoint_error(exc: BaseException) -> bool:
    """403/404 from spotipy: the endpoint is gone (or forbidden) for this app.
    A 404 for an id that does not exist is not (it must not block the endpoint
    for every other artist until a restart)."""
    status = getattr(exc, "http_status", None)
    return (status in (403, 404) and not is_premium_required_error(exc)
            and not _is_bad_id_error(exc))


class SpotifyProvider(SpotifyFeedMixin, Provider):
    name = "spotify"
    display_name = "Spotify"

    def __init__(self):
        super().__init__()
        # Account tier from current_user()['product']; None until detected.
        self._product: Optional[str] = None
        self.sp: Optional[spotipy.Spotify] = None
        self.sp_app: Optional[spotipy.Spotify] = None
        self._auth_manager: Optional[SpotifyOAuth] = None
        self._last_create_error: Optional[str] = None
        self._dev_cache = None  # (device_id, timestamp) — short-lived active-device cache
        self._ensure_lock = threading.Lock()  # guards lazy client creation across threads
        try:
            max_calls = int(os.getenv('SPT_MAX_CALLS', '25'))
        except Exception:
            max_calls = 25
        try:
            period = float(os.getenv('SPT_RATE_PERIOD', '1.0'))
        except Exception:
            period = 1.0
        try:
            self._rate_limiter = RateLimiter(max_calls=max_calls, period=period)
        except Exception:
            self._rate_limiter = RateLimiter(max_calls=5, period=1.0)

    # ------------------------------------------------------------------ #
    # Capabilities and the Free-account degraded mode
    # ------------------------------------------------------------------ #
    @property
    def product(self) -> Optional[str]:
        return getattr(self, "_product", None)

    def is_free_account(self) -> bool:
        p = self.product
        return bool(p) and str(p).lower() != "premium"

    @property
    def capabilities(self) -> Capabilities:
        return _FREE_CAPS if self.is_free_account() else _PREMIUM_CAPS

    def status_notice(self) -> Optional[str]:
        return _t(FREE_NOTICE) if self.is_free_account() else None

    def unsupported_message(self, capability: str) -> str:
        if capability == "can_download":
            return _t(DOWNLOAD_UNSUPPORTED)
        if self.is_free_account():
            return _t("Spotify Premium is required for playback control (Free account).")
        return super().unsupported_message(capability)

    def refresh_account(self) -> None:
        """Read the account tier (``product``) once. Never raises: if it cannot
        be read we keep the full capability set and the API decides."""
        try:
            user = self.ensure().current_user() or {}
        except Exception:
            logger.exception("SpotifyProvider.refresh_account: current_user failed")
            return
        product = user.get("product") if isinstance(user, dict) else None
        if isinstance(user, dict) and user.get("id"):
            self._user_id = str(user["id"])       # for playlist_writable
        if product:
            self._product = str(product).lower()
            logger.info("Spotify account product: %s", self._product)

    def _mark_free(self) -> None:
        if not self.is_free_account():
            logger.info("Spotify answered PREMIUM_REQUIRED: switching to Free mode")
            self._product = "free"

    def ensure(self) -> spotipy.Spotify:
        if self.sp is not None:
            return self.sp
        with self._ensure_lock:
            if self.sp is not None:
                return self.sp
            if not config.has_spotify_credentials():
                # Without them SpotifyOAuth cannot be built, and an unauthenticated
                # client only produces confusing 401s: say what is missing.
                missing = [n for n, v in (("client_id", config.CLIENT_ID),
                                          ("redirect_uri", config.REDIRECT_URI)) if not v]
                raise MissingCredentialsError(
                    _t("Spotify credentials missing ({}). Enter them in the app "
                       "or set SPOTIPY_CLIENT_ID / SPOTIPY_REDIRECT_URI.", ", ".join(missing)))
            try:
                open_browser_flag = threading.current_thread() is threading.main_thread()
                logger.debug("SpotifyClient.ensure: creating/refreshing SpotifyOAuth (open_browser=%s, thread=%s)", open_browser_flag, threading.current_thread().name)
                if getattr(self, "_auth_manager", None) is None:
                    self._auth_manager = _auth_manager(
                        client_id=config.CLIENT_ID,
                        client_secret=config.CLIENT_SECRET,
                        redirect_uri=config.REDIRECT_URI,
                        scope=SCOPE,
                        cache_path=CACHE_PATH,
                        open_browser=open_browser_flag,
                        show_dialog=False,
                        interactive=False,
                    )
                else:
                    try:
                        # Secret added or removed since: the flow itself changes.
                        if isinstance(self._auth_manager, SpotifyPKCE) == bool(config.CLIENT_SECRET):
                            raise TypeError("auth flow changed")
                        self._auth_manager.client_id = config.CLIENT_ID
                        if config.CLIENT_SECRET:
                            self._auth_manager.client_secret = config.CLIENT_SECRET
                        self._auth_manager.redirect_uri = config.REDIRECT_URI
                    except Exception:
                        self._auth_manager = _auth_manager(
                            client_id=config.CLIENT_ID,
                            client_secret=config.CLIENT_SECRET,
                            redirect_uri=config.REDIRECT_URI,
                            scope=SCOPE,
                            cache_path=CACHE_PATH,
                            open_browser=open_browser_flag,
                            show_dialog=False,
                            interactive=False,
                        )

                try:
                    token_info = None
                    if hasattr(self._auth_manager, "get_cached_token"):
                        try:
                            token_info = self._auth_manager.get_cached_token()
                        except Exception:
                            token_info = None

                    if token_info and hasattr(self._auth_manager, "is_token_expired") and self._auth_manager.is_token_expired(token_info):
                        try:
                            refresh_token = token_info.get("refresh_token")
                            if refresh_token:
                                logger.debug("SpotifyClient.ensure: token expired, attempting refresh using refresh_token")
                                self._auth_manager.refresh_access_token(refresh_token)
                                logger.debug("SpotifyClient.ensure: token refreshed successfully")
                        except Exception as exc:
                            if not drop_revoked_token(exc):
                                logger.exception("SpotifyClient.ensure: refresh_access_token failed")

                except Exception:
                    logger.exception("SpotifyClient.ensure: error checking/refreshing cached token")

                # Built in a local: the lock-free fast path of ensure() must never
                # see the raw client, without rate limiter nor 429 handling (F3A-12).
                client = _Spotify(auth_manager=self._auth_manager, **SPOTIPY_KW)
                try:
                    client = _SpotifyProxy(client, self._rate_limiter)
                except Exception:
                    pass
                self.sp = client
                logger.debug("SpotifyClient.ensure: Spotify client created successfully")
            except Exception as exc:
                logger.exception("SpotifyClient.ensure: failed creating the Spotify client")
                # Said as it is. A client without auth hid the reason behind a 401. Nothing is
                # kept, so the next call builds it again once the settings are right (C7).
                raise ProviderError(_t("The Spotify sign-in could not be prepared ({}). Check the Client ID and "
                                       "the redirect URI.", type(exc).__name__)) from exc
        return self.sp

    def forget_sign_in(self) -> None:
        """Drop what this client keeps in memory of the sign-in (after Settings >
        Privacy deleted the token file): the client and its auth manager (spotipy
        keeps the access token they already read), a half-done authorization
        and what was learnt about the account. The next call needs a new sign-in."""
        with self._ensure_lock:
            self.sp = None
            self._auth_manager = None
            self._pending_auth_manager = None
            self._oauth_state = None
            self.sp_app = None
            self._forget_account()

    def _forget_account(self) -> None:
        """Everything learnt about the account that was signed in: its tier and id (playlists it may
        edit), its devices, the rest of a long list it was playing, half-done playlist additions."""
        self._product = None
        self._user_id = None
        self._dev_cache = None
        self._vol_dev_cache = None
        self._retired_endpoints = set()
        self._not_found_ids = {}
        self._add_resume = {}
        with self._PLAY_LOCK:
            self._play_gen = int(getattr(self, "_play_gen", 0) or 0) + 1
            self._play_tail = None

    def has_cached_token(self) -> bool:
        """A token the app can use without a new sign-in: readable JSON with a
        refresh (or access) token whose scopes cover SCOPE. spotipy drops a token
        of other scopes and would then ask for a login (S-3). No network here."""
        try:
            import json as _json
            if not (os.path.exists(CACHE_PATH) and os.path.getsize(CACHE_PATH) > 0):
                return False
            with open(CACHE_PATH, encoding="utf-8") as fh:
                info = _json.load(fh)
            if not isinstance(info, dict):
                return False
            if not (info.get("refresh_token") or info.get("access_token")):
                return False
            have = set(str(info.get("scope") or "").split())
            return set(str(SCOPE or "").replace(",", " ").split()) <= have
        except Exception:
            return False

    def prepare_authorize_url(self) -> Optional[str]:
        try:
            import secrets as _secrets
            self._oauth_state = _secrets.token_urlsafe(16)      # checked in finish_authorization
            auth_manager = _auth_manager(
                state=self._oauth_state,
                client_id=config.CLIENT_ID,
                client_secret=config.CLIENT_SECRET,
                redirect_uri=config.REDIRECT_URI,
                scope=SCOPE,
                cache_path=CACHE_PATH,
                open_browser=False,
                show_dialog=True,
            )
            self._pending_auth_manager = auth_manager
            return auth_manager.get_authorize_url()
        except Exception:
            logger.exception("prepare_authorize_url failed")
            return None

    def finish_authorization(self, redirected_url_or_code: str) -> bool:
        """Exchange the code of the redirect (or the bare code pasted) for a token.

        A redirect URL must carry the ``state`` this sign-in sent: one without it,
        or with another, is not ours (any local page can hit the catcher) and its
        code is never exchanged (L3-2). A bare code pasted by hand is still
        accepted. The exchange never reuses a cached token (the user may be signing
        in with another account) and the account-specific state is cleared."""
        try:
            mgr = getattr(self, "_pending_auth_manager", None)
            if mgr is None:
                mgr = _auth_manager(
                    client_id=config.CLIENT_ID,
                    client_secret=config.CLIENT_SECRET,
                    redirect_uri=config.REDIRECT_URI,
                    scope=SCOPE,
                    cache_path=CACHE_PATH,
                    open_browser=False,
                    show_dialog=True,
                )
                self._pending_auth_manager = mgr

            raw = str(redirected_url_or_code or "").strip()
            code = raw
            if "://" in raw or raw.lower().startswith("http"):
                from urllib.parse import urlparse, parse_qs
                params = parse_qs(urlparse(raw).query)
                expected = getattr(self, "_oauth_state", None)
                got = (params.get("state") or [None])[0]
                if expected and got != expected:
                    # A redirect that this sign-in did not start (another page hitting the
                    # local catcher, or a URL without state): never exchange its code.
                    logger.warning("Spotify sign-in: the redirect's state is missing or does not match; ignored")
                    return False
                if not params.get("code"):
                    logger.warning("Spotify sign-in: the redirect has no code")
                    return False
                code = params["code"][0]
            if not code:
                return False

            kw = {}
            try:
                import inspect as _inspect
                sig = _inspect.signature(mgr.get_access_token).parameters
                if "check_cache" in sig:
                    kw["check_cache"] = False       # a fresh code, never the cached token
                if "as_dict" in sig:
                    kw["as_dict"] = False
            except (TypeError, ValueError):
                pass
            # One call only: the code is single-use, a retry would hide the real error (S-16).
            mgr.get_access_token(code, **kw)

            client_mgr = _auth_manager(
                client_id=config.CLIENT_ID,
                client_secret=config.CLIENT_SECRET,
                redirect_uri=config.REDIRECT_URI,
                scope=SCOPE,
                cache_path=CACHE_PATH,
                open_browser=False,
                show_dialog=False,
                interactive=False,
            )
            # spotipy only logs a token file it could not write: without this the app said
            # "signed in" and the first call failed.
            if not client_mgr.get_cached_token():
                logger.error("Spotify sign-in: the new token could not be saved to %s", CACHE_PATH)
                return False
            sp = _Spotify(auth_manager=client_mgr, **SPOTIPY_KW)
            try:
                sp = _SpotifyProxy(sp, self._rate_limiter)
            except Exception:
                pass
            with self._ensure_lock:
                self._auth_manager = client_mgr
                self.sp = sp
                # Possibly another account: forget what was learnt about the old one.
                self._forget_account()
            self._pending_auth_manager = None
            return True
        except Exception:
            logger.exception("finish_authorization failed")
            return False

    def ensure_app(self) -> spotipy.Spotify:
        if self.sp_app is None and not config.CLIENT_SECRET:
            # PKCE setup: there is no app-only token, the user's client does it.
            return self.ensure()
        if self.sp_app is None:
            # Built in a local, as in ensure(): another thread must not get the client
            # without the rate limiter and the 429 handling.
            client = _Spotify(auth_manager=client_credentials_manager(), **SPOTIPY_KW)
            try:
                client = _SpotifyProxy(client, self._rate_limiter)
            except Exception:
                pass
            self.sp_app = client
        return self.sp_app

    def search(self, query: str, kind: str = "track", limit: int = 10, offset: int = 0) -> dict:
        """One page of ``kind`` results, like the other providers (the base class
        returned an empty page, so unified search and copying a playlist TO
        Spotify found nothing). Spotify allows at most 50 per page."""
        limit = max(1, min(50, int(limit or 10)))
        res = self.ensure().search(q=query or "", limit=limit, offset=int(offset or 0), type=kind) or {}
        page = res.get(kind + "s") if isinstance(res.get(kind + "s"), dict) else None
        if page is None:
            return empty_page()
        page = dict(page)
        page["items"] = [x for x in page.get("items") or [] if x]
        return page

    def _normalize_track_id(self, any_id: Optional[str]) -> Optional[str]:
        if not any_id:
            return None
        s = str(any_id).strip()
        # A shared link carries ?si=… (and maybe #…): not part of the id (S-12).
        s = s.split("?", 1)[0].split("#", 1)[0]
        if ":" in s:
            s = s.split(":")[-1]
        if "/" in s:
            s = s.rstrip("/").rsplit("/", 1)[-1]
        return s or None

    # Moved to spotify_fmt (no spotipy) so the UI need not import this module (P3).
    fmt_duration = staticmethod(spotify_fmt.fmt_duration)
    fmt_date = staticmethod(spotify_fmt.fmt_date)

    # ------------------------------------------------------------------ #
    # Artist page
    # ------------------------------------------------------------------ #
    def _retired(self) -> set:
        r = getattr(self, "_retired_endpoints", None)
        if r is None:
            r = self._retired_endpoints = set()
        return r

    def _call_maybe_retired(self, key: str, fn, ident: Optional[str] = None):
        """Run a Web API call that Spotify may have retired for this app.
        A 403 (or a 404 of a call about no id) marks it retired for the session and
        raises ProviderUnsupported with the explanation; other errors propagate.
        A 404 for ``ident`` may just be an artist that is gone: the endpoint is only
        given up after two different ids got one."""
        if key in self._retired():
            raise ProviderUnsupported(_t(RETIRED_ENDPOINTS[key]))
        try:
            return fn()
        except ProviderUnsupported:
            raise
        except Exception as exc:
            if is_retired_endpoint_error(exc):
                if getattr(exc, "http_status", None) == 404 and ident:
                    if not isinstance(getattr(self, "_not_found_ids", None), dict):
                        self._not_found_ids = {}
                    ids = self._not_found_ids.setdefault(key, set())
                    ids.add(ident)
                    if len(ids) < 2:
                        raise ProviderUnsupported(_t("Spotify does not know this artist.")) from exc
                self._retired().add(key)
                logger.info("spotify: %s endpoint unavailable (%s)", key,
                            getattr(exc, "http_status", "?"))
                raise ProviderUnsupported(_t(RETIRED_ENDPOINTS[key])) from exc
            raise

    def artist_top_tracks(self, artist_id, artist_name=None, limit=10):
        res = self._call_maybe_retired(
            "top_tracks", lambda: self.ensure().artist_top_tracks(artist_id, country="from_token"), ident=artist_id) or {}
        return [t for t in (res.get("tracks") or []) if isinstance(t, dict)][:int(limit or 10)]

    def related_artists(self, artist_id, artist_name=None, limit=20):
        res = self._call_maybe_retired(
            "related", lambda: self.ensure().artist_related_artists(artist_id), ident=artist_id) or {}
        return [a for a in (res.get("artists") or []) if isinstance(a, dict)][:int(limit or 20)]

    # Spotify's recommendations take at most 5 seeds in total.
    RADIO_MAX_SEEDS = 5

    def _native_radio(self, seed_kind, seed_id, *, seed=None, limit=50):
        """GET /recommendations (retired for development-mode apps since
        Nov 2024: tried once, then reported as unavailable)."""
        limit = max(1, min(int(limit or 50), 100))
        if "recommendations" in self._retired():
            # Known retired: do not download the playlist for nothing (S-21).
            raise ProviderUnsupported(_t(RETIRED_ENDPOINTS["recommendations"]))
        kw = {}
        notes = []
        if seed_kind == "track":
            kw["seed_tracks"] = [self._normalize_track_id(seed_id)]
        elif seed_kind == "artist":
            kw["seed_artists"] = [self._normalize_track_id(seed_id)]
        elif seed_kind == "playlist":
            page = self.playlist_items(seed_id, limit=50, offset=0) or {}
            ids = []
            for e in page.get("items") or []:
                t = self.playlist_entry_track(e)
                if t.get("id") and t.get("type", "track") == "track" and t["id"] not in ids:
                    ids.append(t["id"])
                if len(ids) >= self.RADIO_MAX_SEEDS:
                    break
            if not ids:
                raise ProviderUnsupported(_t("This playlist is empty: nothing to start a radio from."))
            kw["seed_tracks"] = ids
            notes.append(_t("Playlist radio: seeded with its first {} tracks.", len(ids)))
        else:
            raise ProviderUnsupported(_t("Radio starts from a track, an artist or a playlist."))
        res = self._call_maybe_retired(
            "recommendations", lambda: self.ensure().recommendations(limit=limit, **kw)) or {}
        tracks = [t for t in (res.get("tracks") or []) if isinstance(t, dict) and t.get("uri")]
        return {"tracks": tracks, "notes": notes}

    def _radio_seed_track(self, seed_id, seed) -> dict:
        seed = seed if isinstance(seed, dict) else {}
        if seed.get("name") and seed.get("artists"):
            return seed
        return self.ensure().track(self._normalize_track_id(seed_id)) or {}

    def radio(self, seed_kind, seed_id, *, seed=None, limit=50, on_progress=None):
        """Spotify's own recommendations where the app still has them (extended-quota apps).
        Otherwise, without another service's streams (Developer Policy III.5, 2026-12-02):
        Last.fm's similar songs when the user turned that on (its notice, its own key), else a
        radio from Spotify's own data (spt_tui/spotify/spotify_radio.py). Played from Spotify either way."""
        try:
            return self._native_radio(seed_kind, seed_id, seed=seed, limit=limit)
        except ProviderUnsupported:
            if seed_kind not in ("track", "artist", "playlist"):
                raise
        from ..privacy import consent
        from ..spotify.spotify_radio import LastfmRadio, SpotifyOnlyRadio, lastfm_api_key
        limit = max(1, min(int(limit or 50), 100))
        notes = []
        kind = seed_kind
        if seed_kind == "artist":
            sd = seed if isinstance(seed, dict) and seed.get("name") and seed.get("id") else None
            the_seed = sd or (self.ensure().artist(self._normalize_track_id(seed_id)) or {})
        else:
            if seed_kind == "playlist":
                page = self.playlist_items(seed_id, limit=50, offset=0) or {}
                first = None
                for e in page.get("items") or []:
                    t = self.playlist_entry_track(e)
                    if t.get("id") and t.get("name") and t.get("type", "track") == "track":
                        first = t
                        break
                if not first:
                    raise ProviderUnsupported(_t("This playlist is empty: nothing to start a radio from."))
                notes.append(_t("Playlist radio: based on its first song, {}.", first.get('name')))
                the_seed, kind = first, "track"
            else:
                the_seed = self._radio_seed_track(seed_id, seed)
        res = None
        if consent.accepted(consent.LASTFM_RADIO):
            key = lastfm_api_key()
            if key:
                def search(query: str, n: int):
                    r = self.ensure().search(q=query, type="track", limit=n) or {}
                    return [t for t in ((r.get("tracks") or {}).get("items") or []) if isinstance(t, dict)]
                try:
                    res = LastfmRadio(search, key).radio(kind, the_seed, limit=limit, on_progress=on_progress)
                    if len(res.get("tracks") or []) < min(10, limit):
                        res = None          # too little: Spotify's own data below
                except (ProviderError, ProviderUnsupported) as exc:
                    logger.info("spotify radio: Last.fm gave nothing (%s)", exc)
                    res = None
                except Exception:
                    logger.exception("spotify radio: Last.fm failed")
                    res = None
            else:
                notes.append(_t("Last.fm radio is on but there is no Last.fm API key (Settings › Last.fm)."))
        if res is None:
            res = SpotifyOnlyRadio(self).radio(kind, the_seed, limit=limit, on_progress=on_progress)
        return {"tracks": res.get("tracks") or [], "notes": notes + list(res.get("notes") or [])}

    def user_playlists(self, limit=50, offset=0):
        return self.ensure().current_user_playlists(limit=limit, offset=offset)

    def create_playlist(self, name: str, public: bool = True, collaborative: bool = False, description: str = ""):
        """POST /me/playlists (spotipy marks the old /users/{id}/playlists form as
        deprecated by Spotify, S-22). A collaborative playlist must be private:
        Spotify answers 400 to public + collaborative."""
        if collaborative:
            public = False
        try:
            self._last_create_error = None
            sp = self.ensure()
            try:
                if callable(getattr(type(getattr(sp, "_sp", sp)), "current_user_playlist_create", None)):
                    pl = sp.current_user_playlist_create(name, public=public, collaborative=collaborative,
                                                         description=description)
                else:
                    user = sp.current_user() or {}
                    user_id = user.get("id")
                    if not user_id:
                        msg = "create_playlist: could not determine current user id"
                        logger.error(msg)
                        self._last_create_error = msg
                        return None
                    pl = sp.user_playlist_create(user_id, name, public=public, collaborative=collaborative,
                                                 description=description)
            except Exception as e:
                status = getattr(e, 'http_status', None)
                msg = f"create_playlist failed (status={status}): {repr(e)}"
                logger.exception(msg)
                self._last_create_error = f"{type(e).__name__} (status={status})"
                return None
            return pl
        except Exception as exc:
            # The traceback goes to the log only: this text is shown in the UI (F3A-18).
            logger.exception("Error creating playlist")
            self._last_create_error = type(exc).__name__ + (
                f" (status={getattr(exc, 'http_status', None)})" if getattr(exc, "http_status", None) else "")
            return None

    _user_id: Optional[str] = None

    def playlist_writable(self, playlist: dict):
        """Spotify adds songs to your own playlists and to collaborative ones
        (scopes playlist-modify-public/-private); another user's playlist that
        you follow answers 403. None until the account id is known."""
        pl = playlist if isinstance(playlist, dict) else {}
        if pl.get("collaborative"):
            return True
        owner = (pl.get("owner") or {}).get("id") if isinstance(pl.get("owner"), dict) else None
        if not owner or not self._user_id:
            return None
        return str(owner) == self._user_id

    last_add_error: Optional[str] = None

    @staticmethod
    def classify_write_error(exc: BaseException) -> str:
        """Why a playlist write failed, for a clear message instead of a raw
        exception: ``scope`` (a token signed in before the app asked for
        playlist-modify-*: sign in again), ``forbidden`` (someone else's
        playlist), ``rate`` (429) or ``other``."""
        status = getattr(exc, "http_status", None)
        text = (str(getattr(exc, "msg", "") or "") + " " + str(exc)).lower()
        if status in (401, 403) and "scope" in text:
            return "scope"
        if status == 403:
            return "forbidden"
        if status == 429:
            return "rate"
        return "other"

    def playlist_edit_spec(self, playlist: dict) -> dict:
        """Name, description, public and collaborative (PUT /playlists/{id}).
        Only the owner: collaborators add songs but cannot change the details.
        Read fresh (the sidebar cache keeps only id / name / uri)."""
        import html
        pl = playlist if isinstance(playlist, dict) else {}
        pid = str(pl.get("id") or "")
        no = {"editable": False, "fields": [], "values": {}}
        try:
            full = self.ensure().playlist(pid, fields="id,name,description,public,collaborative,owner(id,display_name)") or {}
        except Exception as exc:
            logger.exception("Spotify: reading the playlist to edit failed")
            return dict(no, reason=_t("Could not read the playlist from Spotify ({}).", type(exc).__name__))
        if not self._user_id:
            self.refresh_account()
        owner = (full.get("owner") or {}) if isinstance(full.get("owner"), dict) else {}
        if not self._user_id or str(owner.get("id") or "") != self._user_id:
            return dict(no, reason=_t("This playlist is not yours (it belongs to {}): only its owner can edit it.",
                                      owner.get("display_name") or owner.get("id") or "?"))
        return {"editable": True, "reason": "", "fields": ["name", "description", "public", "collaborative"],
                "values": {"name": full.get("name") or "",
                           # The Web API gives the description HTML-escaped (&#x27; …).
                           "description": html.unescape(full.get("description") or ""),
                           "public": bool(full.get("public")), "collaborative": bool(full.get("collaborative"))}}

    def update_playlist_details(self, playlist_id: str, changes: dict) -> bool:
        ch = dict(changes or {})
        if ch.get("collaborative"):
            ch["public"] = False             # Spotify answers 400 to public + collaborative
        args = {k: ch[k] for k in ("name", "public", "collaborative", "description") if ch.get(k) is not None}
        if not args:
            return True
        try:
            self.ensure().playlist_change_details(playlist_id, **args)
        except Exception as exc:
            logger.exception("Spotify playlist_change_details failed")
            why = {"scope": _t("sign in again: the app needs permission to change playlists"),
                   "forbidden": _t("Spotify refused it: only the owner can edit this playlist"),
                   "rate": _t("too many requests, try again in a moment")}.get(self.classify_write_error(exc))
            raise ProviderError(why or _t("Spotify refused it ({}).", type(exc).__name__)) from exc
        return True

    def missing_scopes(self) -> List[str]:
        """Scopes of SCOPE that the cached token does not have (sorted). Empty
        when there is no token or it covers everything. No network."""
        try:
            import json as _json
            with open(CACHE_PATH, encoding="utf-8") as fh:
                info = _json.load(fh)
            if not isinstance(info, dict) or not (info.get("refresh_token") or info.get("access_token")):
                return []
            have = set(str(info.get("scope") or "").split())
            return sorted(set(str(SCOPE or "").replace(",", " ").split()) - have)
        except Exception:
            return []

    def add_items_to_playlist(self, playlist_id: str, uris: List[str]):
        """Add in blocks of 100. One request per block: the old fallback
        re-sent every failed block with each bare id guessed as track AND
        episode (a sure 400) and also after a 429 (C6). spotipy already turns a
        bare id into ``spotify:track:``. Local files (``spotify:local:``) cannot
        be added through the Web API: left out, with a warning (B14)."""
        clean, local = [], 0
        self.last_add_skipped = 0
        self.last_add_progress = (0, 0)   # never a rest of an earlier call (F3C-15)
        self.last_add_error = None        # "scope" / "forbidden" / "rate" / "other" after a failure
        for u in uris or []:
            if not u:
                continue
            if str(u).startswith("spotify:local:"):
                local += 1
                continue
            clean.append(u)
        if local:
            # ``last_add_skipped``: how many were left out, so the caller can say so (S-22).
            self.last_add_skipped = local
            logger.warning("playlist %s: %d local file(s) left out (the Web API cannot add them)",
                           playlist_id, local)
            if not clean:
                return False
        # C6: when a later block fails, the earlier ones are already in the
        # playlist. Remember how many went in for this exact (playlist, list)
        # so the user's retry sends only the rest instead of duplicating them.
        # ``last_add_progress`` = (added, total) of the last call, for the UI.
        resume = getattr(self, "_add_resume", None)
        if resume is None:
            resume = self._add_resume = {}
        key = (playlist_id, hash(tuple(clean)))
        had, at = resume.get(key, (0, 0.0))
        if time.monotonic() - at > 600:
            had = 0                     # not a retry any more: the playlist may have changed
        start = min(had, len(clean))
        done = start
        self.last_add_progress = (done, len(clean))
        try:
            for i in range(start, len(clean), 100):
                chunk = clean[i:i+100]
                self.ensure().playlist_add_items(playlist_id, chunk)
                done += len(chunk)
                self.last_add_progress = (done, len(clean))
            resume.pop(key, None)
            return True
        except Exception as exc:
            logger.exception("Error adding items to playlist %s (%d of %d added before the error)",
                             playlist_id, done, len(clean))
            self.last_add_error = self.classify_write_error(exc)
            if done:
                if len(resume) >= 16 and key not in resume:
                    resume.pop(next(iter(resume)))
                resume[key] = (done, time.monotonic())
            return False

    playlist_entry_track = staticmethod(spotify_fmt.playlist_entry_track)

    def playlist(self, playlist_id):
        """Name, owner… of any playlist the account can see (not only those of the sidebar)."""
        return self.ensure().playlist(playlist_id) or {}

    def playlist_items(self, playlist_id, limit=100, offset=0, fields=None):
        if fields:
            return self.ensure().playlist_items(playlist_id, limit=limit, offset=offset, fields=fields) or {}
        # An empty answer (204 / None from spotipy) is an empty page, not a crash.
        return self.ensure().playlist_items(playlist_id, limit=limit, offset=offset) or {}

    def playlist_playable(self, playlist_id) -> list:
        """``is_playable`` of each entry, in order. Spotify only says it when asked for a market, and
        then may answer with another track id, so this is a read apart from the one that edits."""
        out, offset = [], 0
        while True:
            page = self.ensure().playlist_items(playlist_id, limit=100, offset=offset, market="from_token",
                                                fields="items(item(is_playable),track(is_playable)),next") or {}
            items = page.get("items") or []
            out += [((it or {}).get("item") or (it or {}).get("track") or {}).get("is_playable") for it in items]
            offset += len(items)
            if not items or not page.get("next"):
                return out

    def saved_tracks(self, limit=50, offset=0):
        return self.ensure().current_user_saved_tracks(limit=limit, offset=offset) or {}

    def can_move_playlist_items(self, playlist_id):
        return bool(playlist_id)      # own / collaborative ones: playlist_writable says which

    def move_playlist_item(self, playlist_id, pos, new_pos, track_id=None):
        """``playlist_reorder_items``: Spotify's ``insert_before`` counts in the
        list before the move (down one = pos + 2, up one = pos - 1).
        ``track_id``: the song the user sees at ``pos``. If another one is there now (the playlist
        was changed elsewhere), nothing is moved; ``snapshot_id`` tells Spotify which version the
        positions belong to."""
        pos, new_pos = int(pos), int(new_pos)
        if pos == new_pos or pos < 0 or new_pos < 0:
            return pos == new_pos
        insert_before = new_pos + 1 if new_pos > pos else new_pos
        kw = {}
        if track_id:
            snap = self.playlist_snapshot(playlist_id)
            if snap:
                kw["snapshot_id"] = snap
            rows = (self.playlist_items(playlist_id, limit=1, offset=pos) or {}).get("items") or []
            now = self.playlist_entry_track(rows[0]) if rows else {}
            ids = {now.get("id"), (now.get("linked_from") or {}).get("id")}
            if self._normalize_track_id(track_id) not in ids:
                raise ProviderError(_t("the playlist has changed in Spotify; open it again"))
        self.ensure().playlist_reorder_items(playlist_id, range_start=pos, insert_before=insert_before, **kw)
        return True

    def playlist_snapshot(self, playlist_id):
        """The playlist's ``snapshot_id`` (one tiny request), or None when it
        cannot be told: then the caller downloads the playlist as before."""
        if not playlist_id:
            return None
        try:
            data = self.ensure().playlist(playlist_id, fields="snapshot_id") or {}
        except Exception:
            logger.debug("playlist_snapshot(%s) failed; full download", playlist_id, exc_info=True)
            return None
        snap = data.get("snapshot_id") if isinstance(data, dict) else None
        return str(snap) if snap else None

    def saved_tracks_signature(self):
        """Liked Songs has no snapshot_id: (total, newest id, its added_at) from a
        ``limit=1`` page. Liking anything puts it on top and unliking changes the
        total, so an equal signature means an unchanged list. None = unknown."""
        try:
            page = self.ensure().current_user_saved_tracks(limit=1, offset=0) or {}
        except Exception:
            logger.debug("saved_tracks_signature failed; full download", exc_info=True)
            return None
        return liked_signature(page)

    def recently_played(self, limit=50):
        return self.ensure().current_user_recently_played(limit=limit) or {}

    # Max ids per call to the saved-tracks endpoints. spotipy routes all three
    # through `me/library` with the ids in the query string, and that endpoint
    # answers `400 Too many uris requested` above 40 — measured against the live
    # API: 40 succeeds, 41 does not. It used to be 50 here, so *every* batch was
    # rejected and fell through to the per-id retry below: 51 requests instead of
    # 1, ~612 for a 600-track playlist, and a logged traceback per batch.
    SAVED_BATCH = 40

    @staticmethod
    def _saved_check_transient(exc: BaseException) -> bool:
        """429, 5xx or a network error: asking again id by id would only
        multiply the failing requests, and the answer is unknown, not False."""
        status = getattr(exc, "http_status", None)
        if status in (401, 403, 429) or (isinstance(status, int) and status >= 500):
            return True     # 401/403: token or scope, the same for every id (S-5)
        try:
            from spotipy.oauth2 import SpotifyOauthError
            if isinstance(exc, SpotifyOauthError):
                return True
        except Exception:
            pass
        if isinstance(exc, (SignInRequiredError, MissingCredentialsError)):
            return True
        return isinstance(exc, OSError)   # requests' ConnectionError/Timeout

    def check_saved_tracks(self, ids: List[str], on_batch=None) -> List[Optional[bool]]:
        """Return one value per id (aligned to `ids`). Never raises: a single
        bad id (local track, episode, unavailable) in a batch would otherwise
        make the whole call fail — which zeroed the hearts on big playlists.

        ``None`` means *unknown*: on a 429, a 5xx or a network error the lookup
        stops there (no per-id retry, no further batches) and the remaining ids
        are None, so callers neither paint them as "not saved" nor act on it.
        A 401/403 or a failed token refresh is the same for every id: also None.
        Only a rejected batch (400/404, a bad id) is retried one id at a time.

        The API takes 40 ids per call, so a long playlist means many sequential
        calls. `on_batch(start_index, values)` is invoked as each batch lands, so
        a caller can show those hearts instead of waiting for the last batch.
        """
        out: List[Optional[bool]] = []
        stopped = False
        for i in range(0, len(ids), self.SAVED_BATCH):
            batch = ids[i:i + self.SAVED_BATCH]
            if stopped:
                out.extend([None] * len(batch))
                continue
            vals: List[Optional[bool]] = []
            try:
                res = self.ensure().current_user_saved_tracks_contains(batch)
                if not isinstance(res, list) or len(res) != len(batch):
                    # Not an answer: unknown. Asking 40 times more would not make it one.
                    logger.warning("check_saved_tracks: unexpected answer for %d ids; left unknown", len(batch))
                    out.extend([None] * len(batch))
                    continue
                vals = [bool(x) for x in res]
            except Exception as exc:
                if self._saved_check_transient(exc):
                    logger.warning("check_saved_tracks: batch of %d failed (%s), "
                                   "stopping; %d ids left unknown", len(batch),
                                   str(exc).split(" - ")[0], len(ids) - i)
                    stopped = True
                    out.extend([None] * len(batch))
                    continue
                logger.warning("check_saved_tracks: batch of %d failed (%s), "
                               "retrying one id at a time", len(batch),
                               str(exc).split(" - ")[0])
                for tid in batch:
                    if stopped:
                        vals.append(None)
                        continue
                    try:
                        r = self.ensure().current_user_saved_tracks_contains([tid])
                        vals.append(bool(r[0]) if r else None)
                    except Exception as exc1:
                        if self._saved_check_transient(exc1):
                            stopped = True
                            vals.append(None)
                        else:
                            vals.append(False)
            out.extend(vals)
            if on_batch is not None:
                try:
                    on_batch(i, vals)
                except Exception:
                    logger.exception("check_saved_tracks: on_batch callback failed")
        return out

    def save_tracks(self, ids: List[str]) -> bool:
        """Return True only if the save actually went through (callers rely on
        this to avoid showing a confirmed state on failure)."""
        try:
            for chunk in range(0, len(ids), self.SAVED_BATCH):
                self.ensure().current_user_saved_tracks_add(ids[chunk:chunk + self.SAVED_BATCH])
            return True
        except Exception:
            logger.exception("Error save_tracks")
            return False

    def remove_tracks(self, ids: List[str]) -> bool:
        try:
            for chunk in range(0, len(ids), self.SAVED_BATCH):
                self.ensure().current_user_saved_tracks_delete(ids[chunk:chunk + self.SAVED_BATCH])
            return True
        except Exception:
            logger.exception("Error remove_tracks")
            return False

    def devices(self):
        return (self.ensure().devices() or {}).get("devices") or []

    def transfer(self, device_id: str, force_play: bool = False):
        self._dev_cache = None  # active device is changing
        self._vol_dev_cache = None
        self.ensure().transfer_playback(device_id, force_play=force_play)
        time.sleep(0.25)
        try:
            pb = self.ensure().current_playback() or {}
            if force_play and not bool(pb.get("is_playing")):
                self.ensure().start_playback()
        except Exception:
            logger.exception("Fallback start_playback failed")

    def _active_device_id(self) -> Optional[str]:
        # Cache the resolved id for a few seconds so rapid volume/seek presses
        # don't each fire a devices() round-trip. Invalidated by transfer().
        # "None found" is not cached: Spotify opened on the phone right after
        # must be seen by the next press (S-14).
        cached = self._dev_cache
        if cached and cached[0] and (time.time() - cached[1]) < 5.0:
            return cached[0]
        devs = [d for d in (self.devices() or []) if isinstance(d, dict) and d.get("id")]
        dev_id = next((d.get("id") for d in devs if d.get("is_active")), None)
        if dev_id is None:
            # No active one: the first that the Web API may control.
            dev_id = next((d.get("id") for d in devs if not d.get("is_restricted")), None)
        self._dev_cache = (dev_id, time.time()) if dev_id else None
        return dev_id

    def _device_failed(self, exc: BaseException) -> None:
        """A 404 "Device not found" (or 403 for it): the cached id is stale."""
        if getattr(exc, "http_status", None) in (403, 404):
            self._dev_cache = None
        if is_premium_required_error(exc):
            self._mark_free()

    # B14: most URIs sent in one start_playback(uris=...). The Web API does not
    # document a limit for /me/player/play (long bodies are reported to fail);
    # 100 is the limit it documents for URI lists elsewhere (add to playlist,
    # several tracks). A longer list is NOT cut: the provider keeps the rest
    # (``_play_tail``) and the app's poll calls play_window_tick(), which sends
    # the next part before the window runs out (see _play_refill).
    MAX_PLAY_URIS = 100
    PLAY_REFILL_AT = 5           # refill when at most this many window songs are left unplayed
    PLAY_REFILL_MIN_LEFT_MS = 4000   # never restart a song that is about to end
    PLAY_TAIL_GRACE_S = 60.0     # a poll may still show the previous song this long
    PLAY_REFILL_MAX_FAILS = 3
    _PLAY_LOCK = threading.RLock()   # one play request at a time: the last one wins

    @classmethod
    def _cap_play_uris(cls, uris, offset):
        """``uris`` cut to MAX_PLAY_URIS, keeping the track the offset points at
        first in the window (the offset is moved to match). Returns
        ``(window, offset, rest)``: ``rest`` are the songs after the window,
        which start_playback keeps for the refill (the songs before the offset
        are not part of it, as with Spotify's own offset)."""
        if not uris or len(uris) <= cls.MAX_PLAY_URIS:
            return uris, offset, []
        uris = list(uris)
        start = 0
        if isinstance(offset, dict):
            if isinstance(offset.get("position"), int):
                start = max(0, min(offset["position"], len(uris) - 1))
            elif offset.get("uri") in uris:
                start = uris.index(offset["uri"])
        window = uris[start:start + cls.MAX_PLAY_URIS]
        rest = uris[start + cls.MAX_PLAY_URIS:]
        logger.info("start_playback: %d URIs, sending %d (from #%d); %d follow by refill",
                    len(uris), len(window), start, len(rest))
        if isinstance(offset, dict) and ("position" in offset or "uri" in offset):
            offset = {"position": 0}
        return window, offset, rest

    def _send_play(self, context_uri, uris, offset, position_ms):
        device_id = self._active_device_id()
        if device_id is None:
            raise RuntimeError(_t("No devices found. Open Spotify and try again."))
        kw = {"position_ms": int(position_ms)} if position_ms else {}
        first = None
        if uris:
            pos = (offset or {}).get("position") if isinstance(offset, dict) else None
            at = (offset or {}).get("uri") if isinstance(offset, dict) else None
            idx = uris.index(at) if at in uris else (pos if isinstance(pos, int) and 0 <= pos < len(uris) else 0)
            first = uris[idx]
        if first and self._feed_needed(device_id):
            return self._send_one(device_id, first, idx, position_ms)
        try:
            return self.ensure().start_playback(
                device_id=device_id,
                context_uri=context_uri,
                uris=uris,
                offset=offset,
                **kw
            )
        except Exception as exc:
            if first and refuses_uris(exc):
                res = self._send_one(device_id, first, idx, position_ms)
                self._feed_mark(device_id)       # only once the other way worked
                return res
            self._device_failed(exc)
            # A Free account learns its tier here if refresh_account() could
            # not run: switch to the degraded mode and say why, once.
            if is_premium_required_error(exc):
                self._mark_free()
                raise ProviderError(self.unsupported_message("can_play")) from exc
            raise

    def _send_one(self, device_id, uri: str, idx: int, position_ms):
        try:
            self._feed_play(device_id, uri, position_ms)
        except Exception as exc:
            self._device_failed(exc)
            raise
        self._feed_sent = (device_id, idx)

    def start_playback(self, *, context_uri: Optional[str] = None, uris: Optional[List[str]] = None, offset: Optional[dict] = None,
                       position_ms: Optional[int] = None):
        uris, offset, rest = self._cap_play_uris(uris, offset)
        with self._PLAY_LOCK:
            self._feed_sent = None
            res = self._send_play(context_uri, uris, offset, position_ms)
            # Any new play request replaces a pending refill (and a refill that
            # already decided to send sees the new generation and gives up). Only once
            # Spotify took it: after a refused one the old list goes on playing.
            self._play_gen = int(getattr(self, "_play_gen", 0) or 0) + 1
            self._play_tail = None
            old, self._feed = getattr(self, "_feed", None), None
            if self._feed_sent:          # one by one: the provider follows the whole list itself
                device_id, at = self._feed_sent
                self._feed_start(device_id, list(uris) + rest, at, old=old)
            elif rest:
                self._play_tail = {"gen": self._play_gen, "window": list(uris), "rest": list(rest),
                                   "seen": set(), "idx": 0, "started": False, "t": time.monotonic(),
                                   "busy": False, "fails": 0}
            return res

    @staticmethod
    def _item_uris(item) -> tuple:
        item = item or {}
        return (item.get("uri"), (item.get("linked_from") or {}).get("uri"))

    def play_window_tick(self, item, progress_ms: int, duration_ms: int, is_playing: bool) -> bool:
        """B14: called by the app's playback poll (a worker thread) with what is
        playing. Cheap; when the long list sent by start_playback is about to run
        out, starts _play_refill on a thread and returns True."""
        if getattr(self, "_feed", None):
            return self._feed_tick(self._item_uris(item), int(progress_ms or 0), int(duration_ms or 0),
                                   bool(is_playing))
        with self._PLAY_LOCK:
            tail = getattr(self, "_play_tail", None)
            if not tail or tail.get("busy"):
                return False
            win = tail["window"]
            cur = next((u for u in self._item_uris(item) if u and u in win), None)
            if cur is not None:
                idx = self._window_index(tail, cur, int(progress_ms or 0))
            if cur is None:
                # Something else is playing (another list, the phone, autoplay
                # after the end): the long list is over. Right after the
                # request a poll may still show the previous song.
                if tail["started"] or time.monotonic() - tail["t"] > self.PLAY_TAIL_GRACE_S:
                    logger.info("play window: %s is not in the list; %d songs dropped",
                                (item or {}).get("uri"), len(tail["rest"]))
                    self._play_tail = None
                return False
            tail["started"] = True
            # "seen" holds window POSITIONS (a song may be in the list twice, S-11).
            # In order, everything before the song playing counts as played even
            # if no poll saw it (skipped quickly, R-1); with shuffle there is no
            # order, so only what a poll saw.
            if getattr(self, "_last_shuffle", False):
                tail["seen"].add(idx)
            else:
                tail["seen"].update(range(idx + 1))
            if not is_playing:
                return False
            unplayed = [p for p in range(len(win)) if p not in tail["seen"]]
            if len(unplayed) > self.PLAY_REFILL_AT:
                return False
            if duration_ms and unplayed:
                # A very short song never has 4 s left: half of it is enough. On the last one of the
                # window there is no later chance.
                need = min(self.PLAY_REFILL_MIN_LEFT_MS, int(duration_ms) // 2)
                if int(duration_ms) - int(progress_ms or 0) < need:
                    return False
            if rate_limit_left() > 0:
                return False
            tail["busy"] = True
            gen = tail["gen"]
        threading.Thread(target=self._play_refill, args=(gen, cur), name="spt-play-refill", daemon=True).start()
        return True

    @staticmethod
    def _window_index(tail, cur, progress_ms: int = 0) -> int:
        """Position in the window of the song playing: the one already followed
        while it is the same song, else its next copy after it, else the first.
        The same song twice in a row is told apart by its progress going back."""
        win = tail["window"]
        last = int(tail.get("idx") or 0)
        before, tail["progress"] = int(tail.get("progress") or 0), progress_ms
        if 0 <= last < len(win) and win[last] == cur:
            if progress_ms < before - 1500 and last + 1 < len(win) and win[last + 1] == cur:
                tail["idx"] = last + 1
                return last + 1
            return last
        pos = [i for i, u in enumerate(win) if u == cur]
        idx = next((i for i in pos if i > last), pos[0])
        tail["idx"] = idx
        return idx

    def _play_refill(self, gen: int, cur: str) -> None:
        """Restart the song playing at the same second followed by the unplayed
        rest of the window and the next part of the list (what the queue
        rebuild does, see SpotifyQueueEditMixin). Gives up if another play
        request came meanwhile or the song changed (the next poll decides again)."""
        tail = None
        try:
            t0 = time.monotonic()
            pb = self.get_playback() or {}
            with self._PLAY_LOCK:
                tail = getattr(self, "_play_tail", None)
                if tail is None or tail.get("gen") != gen or int(getattr(self, "_play_gen", 0) or 0) != gen:
                    tail = None      # not ours: leave its busy flag alone
                    return
                if cur not in self._item_uris(pb.get("item")) or not pb.get("is_playing"):
                    return
                win = tail["window"]
                cidx = int(tail.get("idx") or 0)
                if not (0 <= cidx < len(win) and win[cidx] == cur):
                    cidx = win.index(cur) if cur in win else -1
                keep = [cur] + [u for p, u in enumerate(win) if p not in tail["seen"] and p != cidx]
                room = max(0, self.MAX_PLAY_URIS - len(keep))
                new = keep + tail["rest"][:room]
                shuffle_on = bool(pb.get("shuffle_state"))
                pos = int(pb.get("progress_ms") or 0) + int((time.monotonic() - t0) * 1000)
                if shuffle_on:
                    self.shuffle(False)
                try:
                    self._send_play(None, new, {"position": 0}, pos)
                finally:
                    if shuffle_on:
                        self.shuffle(True)
                tail.update(window=new, rest=tail["rest"][room:], seen={0}, idx=0, fails=0)
                logger.info("play window refilled: %d sent, %d still to come", len(new), len(tail["rest"]))
                if not tail["rest"]:
                    self._play_tail = None
        except Exception:
            logger.exception("play window refill failed")
            if tail is not None:
                tail["fails"] = int(tail.get("fails") or 0) + 1
                if tail["fails"] >= self.PLAY_REFILL_MAX_FAILS:
                    with self._PLAY_LOCK:
                        if getattr(self, "_play_tail", None) is tail:
                            logger.warning("play window: giving up after %d failures; %d songs dropped",
                                           tail["fails"], len(tail["rest"]))
                            self._play_tail = None
        finally:
            if tail is not None:
                tail["busy"] = False

    def pause(self):
        """True if Spotify accepted the pause (callers may ignore it)."""
        try:
            self.ensure().pause_playback()
            return True
        except Exception as exc:
            self._device_failed(exc)
            self.transport_error = exc
            logger.exception("Error in pause_playback")
            return False

    # Transport calls: True if Spotify accepted it, False (logged) if not, so a
    # caller can tell; PREMIUM_REQUIRED switches to the Free mode (S-17).
    def _transport(self, what: str, fn) -> bool:
        try:
            fn()
            return True
        except Exception as exc:
            self._device_failed(exc)
            self.transport_error = exc       # what the app says
            logger.exception("Error %s", what)
            return False

    def resume(self):
        return self._transport("resume playback", lambda: self.ensure().start_playback())

    def next(self):
        done = self._feed_step(1)
        if done is not None:
            return done
        return self._transport("next_track", lambda: self.ensure().next_track())

    def prev(self):
        done = self._feed_step(-1)
        if done is not None:
            return done
        return self._transport("previous_track", lambda: self.ensure().previous_track())

    def shuffle(self, state: bool):
        return self._transport("shuffle", lambda: self.ensure().shuffle(state))

    def repeat(self, state: str):
        return self._transport("repeat", lambda: self.ensure().repeat(state))

    def set_volume(self, volume: int):
        """Volume of the device Spotify is playing on (this PC, the phone, a speaker...).
        Raises ProviderError with the reason when it cannot be changed from here: the
        device does not allow remote volume (Spotify's ``supports_volume`` is false, typical
        of phones), or there is no device."""
        vol = max(0, min(100, int(volume)))
        # The active device's dict (supports_volume) for a few seconds: a held
        # volume key no longer costs a devices() call per press (S-15).
        cached = getattr(self, "_vol_dev_cache", None)
        if cached and (time.time() - cached[1]) < 5.0:
            dev = cached[0]
        else:
            try:
                devs = self.devices() or []
            except Exception as exc:
                # Not "no device": the list could not be read (429, network).
                logger.warning("set_volume: devices() failed: %s", exc)
                raise ProviderError(_t("The volume could not be changed ({}).", type(exc).__name__)) from exc
            dev = next((d for d in devs if isinstance(d, dict) and d.get("is_active")), None)
            if dev is None:
                self._vol_dev_cache = None
                raise ProviderError(_t("No active Spotify device: play something first."))
            self._vol_dev_cache = (dev, time.time())
        self._dev_cache = (dev.get("id"), time.time())        # fresh: it may just have changed
        name = dev.get("name") or _t("that device")
        if dev.get("supports_volume") is False:
            raise ProviderError(_t("{} does not let other apps change its volume (Spotify's rule for "
                                   "that device): use its own volume.", name))
        try:
            self.ensure().volume(vol, device_id=dev.get("id"))
        except Exception as exc:
            self._vol_dev_cache = None
            self._device_failed(exc)
            if getattr(exc, "http_status", None) in (403, 404):
                raise ProviderError(_t("{} refused the volume change (it does not allow remote volume).",
                                       name)) from exc
            logger.exception("Error set_volume")
            raise ProviderError(_t("The volume could not be changed ({}).", type(exc).__name__)) from exc

    def state_changed_at(self) -> float:
        return state_changed_at()

    def rate_limit_left(self) -> float:
        """Seconds the app should leave Spotify alone after a 429 (background polls)."""
        return rate_limit_left()

    def get_playback(self):
        try:
            pb = self.ensure().current_playback() or {}
        except Exception as exc:
            self._note_poll_failure(exc)
            return {}
        self._note_poll_ok()
        if isinstance(pb, dict) and "shuffle_state" in pb:
            self._last_shuffle = bool(pb.get("shuffle_state"))
            self._last_repeat = str(pb.get("repeat_state") or "off")
        return pb

    def seek_ms(self, ms: int):
        """True if Spotify accepted the seek. One request: never repeated without
        the device id (that could move another device, S-17)."""
        try:
            device_id = None
            try:
                device_id = self._active_device_id()
            except Exception:
                device_id = None
            self.ensure().seek_track(int(ms), device_id=device_id)
            return True
        except Exception as exc:
            self._device_failed(exc)
            logger.exception("Error seek_ms")
            return False

    def add_to_queue(self, uri: str):
        try:
            device_id = self._active_device_id()
            if not device_id:
                raise RuntimeError(_t("No active devices found. Open Spotify and try again."))
            self.ensure().add_to_queue(uri, device_id=device_id)
            self._feed_user_queued(uri)
        except Exception as exc:
            self._device_failed(exc)
            logger.exception("Error add_to_queue"); raise


# Historical name: the rest of the code base (and the tests) still import
# ``SpotifyClient``; it is the same class.
SpotifyClient = SpotifyProvider
