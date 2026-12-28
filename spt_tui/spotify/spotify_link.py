"""Spotify playlist links, read with the official Web API and the user's OWN Spotify app.

Replaces the anonymous link reader (``spt_tui/scraper``, removed 2026-12-02): it took a token
from the web player's embed page and called Spotify's private GraphQL API while posing as the
web player, which Spotify's Developer Terms do not allow. Now a link is read like any other
Spotify data in this app:

* with the user's sign-in token when Spotify is already set up here (any playlist they can see);
* else with Client Credentials, from the Client ID + Client secret of the user's own developer
  app (public playlists only, no sign-in);
* else :class:`NoCredentialsError`, whose text says how to set the app up, or to import the
  playlist from a CSV file instead (Exportify and the like), which needs nothing here.

``LinkSource`` has the shape ``SpotifyImporter`` / ``NavidromeImporter`` expect from a source
(the same one ``ScraperSource`` had), so the import flows did not change."""
from __future__ import annotations

import re
from typing import Callable, Dict, List, Optional, Tuple
from urllib.parse import urlsplit

from ..config import logger
from ..i18n import t as _t


class LinkError(Exception):
    """Base of every error reading a Spotify link."""


class URLError(LinkError):
    """Not a Spotify link / URI / id."""


class NotFoundError(LinkError):
    """The playlist does not exist, or it is private."""


class RateLimitedError(LinkError):
    """Spotify answered 429."""


class NetworkError(LinkError):
    """Spotify could not be reached."""


class NoCredentialsError(LinkError):
    """No Spotify app (Client ID + secret) nor sign-in on this computer."""


class SignInError(LinkError):
    """401: the token was refused (expired sign-in, wrong Client secret)."""


class NotOwnedError(LinkError):
    """Spotify gave the playlist without its songs, or refused it. Spotify's rules only let an app
    move a user's OWN playlists to another service."""


NOT_OWNED_HELP = ("Spotify did not give the songs of this playlist. Its rules only let you take your own playlists "
                  "to another service: add the songs to a playlist of yours in Spotify and import that one, or "
                  "import your Spotify data export (Account › Privacy › Download your data).")


KINDS = ("playlist", "album", "track", "artist", "episode", "show", "user")
_HOSTS = ("open.spotify.com", "play.spotify.com")
_ID_RE = re.compile(r"[0-9A-Za-z]{22}")
_INTL_RE = re.compile(r"intl-[a-z]{2}(?:-[a-z]{2})?", re.I)


def parse_ref(value: str, kind_hint: Optional[str] = None) -> Tuple[str, str]:
    """A link (``open.spotify.com/…``, also ``/intl-es/`` and ``/embed/``), a URI
    ``spotify:<kind>:<id>`` or a bare 22-character id (needs ``kind_hint``) -> ``(kind, id)``."""
    text = (value or "").strip()
    if not text:
        raise URLError("empty Spotify reference")
    if _ID_RE.fullmatch(text):
        if kind_hint not in KINDS:
            raise URLError("a bare id needs its kind")
        return str(kind_hint), text
    if text.startswith("spotify:"):
        parts = text.split(":")
        if len(parts) != 3 or parts[1] not in KINDS or not _ID_RE.fullmatch(parts[2]):
            raise URLError("not a Spotify URI")
        return parts[1], parts[2]
    try:
        split = urlsplit(text if "://" in text else f"https://{text}")
    except ValueError:              # "https://[bad": a broken IPv6 host (F3A-4)
        raise URLError("not a Spotify link") from None
    if split.scheme not in ("http", "https") or split.hostname not in _HOSTS:
        raise URLError("not a Spotify link")
    segs = [s for s in split.path.split("/") if s]
    if segs and segs[0] == "embed":
        segs.pop(0)
    if segs and _INTL_RE.fullmatch(segs[0]):
        segs.pop(0)
    if len(segs) != 2 or segs[0] not in KINDS or not _ID_RE.fullmatch(segs[1]):
        raise URLError("not a Spotify link")
    return segs[0], segs[1]


NO_APP_HELP = ("Reading a Spotify link needs your own Spotify developer app (Client ID and Client secret), "
               "as Spotify's terms ask: press P, choose 'spotify' and follow the steps (Spotify only lets "
               "Premium accounts create that app). Without one, export the playlist to a CSV file (for "
               "example with Exportify) and type the file's path here instead.")


def official_reader(*, token_reader: Optional[Callable[[], object]] = None,
                    app_reader: Optional[Callable[[], object]] = None):
    """A read-only spotipy client for links: the user's token when Spotify is signed in here,
    else Client Credentials from their own app. Never opens a browser. Raises
    :class:`NoCredentialsError` when neither is possible."""
    from .. import config
    from . import spotify_import as si
    if token_reader is None:
        token_reader = si.default_spotify_reader
    if si.spotify_credentials_configured() and si.spotify_token_cached():
        try:
            return token_reader()
        except Exception:
            # A stale token must not block a public link: Client Credentials below.
            logger.info("Spotify link: the sign-in token did not work; trying the app's own token", exc_info=True)
    if config.CLIENT_ID and config.CLIENT_SECRET:
        return (app_reader or _client_credentials_reader)()
    raise NoCredentialsError(_t(NO_APP_HELP))


def _client_credentials_reader():
    # The provider's client: capped Retry-After, 429 cooldown, app token in memory only.
    from ..providers.spotify import SPOTIPY_KW, RateLimiter, _Spotify, _SpotifyProxy, client_credentials_manager
    from .spotify_import import READ_TIMEOUT, ReadOnlySpotify
    sp = _Spotify(auth_manager=client_credentials_manager(), requests_timeout=READ_TIMEOUT, **SPOTIPY_KW)
    return ReadOnlySpotify(_SpotifyProxy(sp, RateLimiter()))


def _translate(exc: BaseException) -> BaseException:
    """spotipy / requests errors -> this module's (the original stays as ``__cause__``)."""
    if isinstance(exc, LinkError):
        return exc
    status = getattr(exc, "http_status", None)
    from ..providers.spotify import QuotaExceededError
    if isinstance(exc, QuotaExceededError):
        return RateLimitedError(str(exc))
    if status in (400, 404):
        return NotFoundError(str(exc))
    if status == 403:
        # Development-mode apps (Feb 2026): someone else's playlist; or a private one.
        return NotOwnedError(_t(NOT_OWNED_HELP))
    if status == 401:
        return SignInError(str(exc))
    if status == 429:
        return RateLimitedError(str(exc))
    try:
        import requests
        if isinstance(exc, (requests.ConnectionError, requests.Timeout)):
            return NetworkError(str(exc))
    except ImportError:
        pass
    return exc


class LinkSource:
    """A Spotify playlist read by link, shaped like ``SpotifySource`` for the importers."""

    def __init__(self, sp):
        self.sp = sp
        self._playlists: Dict[str, List[dict]] = {}
        self.info: Dict[str, dict] = {}

    def close(self) -> None:
        """Nothing to close (kept so callers can treat every reader alike)."""

    def load(self, value: str, *, max_tracks: Optional[int] = None) -> dict:
        """Read a playlist (link / URI / id) once. Returns ``{"id", "name", "total", "read",
        "skipped", "partial"}``. Raises this module's errors."""
        from .spotify_import import SpotifySource
        kind, pid = parse_ref(value, "playlist")
        if kind != "playlist":
            raise URLError(f"a Spotify {kind} link, not a playlist")
        try:
            meta = self.sp.playlist(pid) or {}
            src = SpotifySource(self.sp)
            tracks = src.playlist_tracks(pid, max_tracks=max_tracks)
        except Exception as exc:
            new = _translate(exc)
            if new is exc:
                raise
            raise new from exc
        self._refuse_not_own(meta)
        page = meta.get("items") or meta.get("tracks") or {}
        total = int((page.get("total") if isinstance(page, dict) else 0) or len(tracks))
        if not src.last_read and (total > 0 or ("items" not in meta and "tracks" not in meta)):
            # The playlist came without its entries: not the user's own. (One with only podcast
            # episodes does have entries: it is just empty of songs.)
            raise NotOwnedError(_t(NOT_OWNED_HELP))
        partial = False
        if max_tracks is not None and len(tracks) > max_tracks:
            tracks, partial = tracks[:max_tracks], True
        info = {"id": meta.get("id") or pid, "name": meta.get("name") or pid, "total": total,
                "read": len(tracks), "skipped": max(0, total - len(tracks)) if not partial else 0,
                "partial": partial}
        self._playlists[info["id"]] = tracks
        self.info[info["id"]] = info
        return info

    def _refuse_not_own(self, meta: dict) -> None:
        """Somebody else's playlist (collaborative too), with the user signed in: Spotify's Developer Policy
        (III.9) does not let an app move it. Without a sign-in (the app's own token) nothing says whose it is."""
        owner = (meta.get("owner") or {}).get("id") if isinstance(meta.get("owner"), dict) else None
        if not owner:
            return
        try:
            me = (self.sp.current_user() or {}).get("id")
        except Exception as exc:
            if getattr(exc, "http_status", None) not in (401, 403):     # signed in, but no answer: not known, not allowed
                raise _translate(exc) from exc
            logger.debug("Spotify link: no user signed in; owner not checked", exc_info=True)
            return
        if me and str(me) != str(owner):
            raise NotOwnedError(_t(NOT_OWNED_HELP))

    # --- the part of SpotifySource the importers use --------------------- #
    def playlist_tracks(self, pid: str) -> List[dict]:
        return list(self._playlists.get(pid, []))

    def playlists(self) -> List[dict]:
        return [{"id": i["id"], "name": i["name"], "total": i["total"]} for i in self.info.values()]

    def liked_tracks(self) -> List[dict]:
        return []

    def saved_albums(self) -> List[dict]:
        return []

    def followed_artists(self) -> List[dict]:
        return []

    def summary(self) -> dict:
        return {"liked": 0, "albums": 0, "artists": 0, "playlists": self.playlists()}
