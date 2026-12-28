"""Import a Spotify library into an account-less provider (YouTube Music).

Read-only on the Spotify side: the user's own playlists, Liked Songs, saved
albums and followed artists are read with the official Web API and the
user's own credentials/token, through :class:`ReadOnlySpotify`, which refuses
every method that is not a read. Nothing on Spotify is ever modified, no
cookies, no scraping.

Each Spotify track is matched to a YouTube Music song with the public
``ytmusicapi`` search (through the target provider's ``import_search``):

* query ``"<title> [version words] <first artist>"`` with ``filter="songs"``;
* candidates are scored on the normalised title (``(feat. …)``,
  ``- Remastered 2011``… removed), every artist (also split on "&", "x",
  ","…), the duration (±3 s full marks; more than ``DURATION_HARD_MS`` off is
  never a match) and the album; a different version (live, remix, sped up…
  on one side only, :func:`version_tags`) loses ``VERSION_PENALTY``;
* ``score >= ACCEPT`` is a match, ``>= DOUBT`` a doubtful match (imported but
  marked, with its next best candidates kept); below ACCEPT a second, laxer
  search (no filter: videos too) is tried, below DOUBT a third with the title
  alone; near-ties go to the official song over videos and uploads;
* results are cached (``import_match_cache.json``: spotify id -> video id),
  so a re-run does not search again and an interrupted import resumes. Network
  errors are never cached, so they are retried next time.

Playlists become local playlists (original name), Liked Songs go to the local
Liked Songs, saved albums / followed artists are matched by search into Saved
Albums / Saved Artists. A report (``import_report.json``) lists what was
doubtful or not found. The job runs on a worker thread, reports progress,
pauses between searches (rate limit) and can be cancelled.
"""

from __future__ import annotations

import difflib
import os
import re
import threading
import time
import unicodedata
from typing import Callable, Dict, List, Optional

from .. import config
from ..config import logger
from ..library.local_library import atomic_write_json, keep_bad_copy
from ..i18n import t as _t

ACCEPT = 0.78
DOUBT = 0.58
DURATION_TOLERANCE_MS = 3000
# Matching knobs (agente Opus matching, 2026-11-26; see PREGUNTAS-MATCHING.md).
# A candidate that is another version (live, remix, sped up…) than the Spotify
# song loses this much: an exact title/artist/duration hit drops from 1.0 to
# "doubtful" (imported, marked). 0 = old behaviour (version words ignored).
VERSION_PENALTY = 0.25
# More than this apart in duration is never a "matched" (at most doubtful);
# neither is a candidate with no duration. None = old behaviour (only the
# 0.12 duration weight).
DURATION_HARD_MS: Optional[int] = 10000
# A title this different (0..1 similarity, normalised) is never a "matched":
# two instrumentals of one album share artist, album and a word. None = off.
TITLE_MIN_SIM: Optional[float] = 0.75
# More than this apart in duration (both lengths known) is no candidate at all:
# not matched, not doubtful, not offered (2026-11-26). Between DURATION_HARD_MS and this: at most doubtful. None = off.
DURATION_DISCARD_MS: Optional[int] = 15000
# Titles in two scripts (夜に駆ける / Yoru ni Kakeru) cannot be compared without
# a romaniser: when every other sign agrees (artist, length within
# DURATION_TOLERANCE_MS) the title counts this much (0..1) and the result is at
# most doubtful, so it is asked instead of lost. None = off (title similarity 0).
CROSS_SCRIPT_TITLE: Optional[float] = 0.5
# Near-ties (within this) go to the official song over an official video over
# a user upload. 0 = old behaviour (first best score wins).
OFFICIAL_TIE = 0.02
# Doubtful matches keep their next best candidates (cache + report).
DOUBTFUL_ALTERNATIVES = 3
# The candidates thrown out by DURATION_DISCARD_MS (another cut, 20-160 s off:
# WASTELAND) are still OFFERED in the review card, clearly marked
# "discarded" and never imported by themselves: only when chosen by hand (with
# a second Enter; 2026-11-26). The automatic
# status does not change (a song with only discarded candidates stays
# "not_found"); the entry keeps them under "discarded" and the card asks.
# False = old behaviour (not kept, not offered).
OFFER_DISCARDED = True
# How many discarded candidates are kept per song, and how good they must be
# with the length ignored (title + artist + album must still agree).
DISCARDED_OFFERS = 2
DISCARDED_MIN_SCORE = DOUBT
# Bumped when the matching changes: cached "not_found" from an older version
# are searched again once; matched / doubtful ones are kept unless the import
# is run with "re-check old matches" (``recheck_old``). An entry the user
# decided in the review card (``"user"``) is never searched again by itself.
# 3 = 15 s discard + titles in two scripts (2026-11-26, second round).
MATCH_ALGO = 3
CACHE_FILE = "import_match_cache.json"
REPORT_FILE = "import_report.json"


# --------------------------------------------------------------------------- #
# Read-only Spotify access
# --------------------------------------------------------------------------- #
class ReadOnlySpotify:
    """Wrap a spotipy client so only read endpoints can be called."""

    ALLOWED = frozenset({
        "current_user", "current_user_playlists", "playlist", "playlist_items",
        "current_user_saved_tracks", "current_user_saved_albums",
        "current_user_followed_artists", "next", "track",
    })

    def __init__(self, sp):
        self._sp = sp

    def __getattr__(self, name):
        if name not in self.ALLOWED:
            raise PermissionError(f"Spotify import is read-only: '{name}' is not allowed")
        return getattr(self._sp, name)


def spotify_credentials_configured() -> bool:
    return bool(config.CLIENT_ID and config.REDIRECT_URI)


def spotify_token_cached() -> bool:
    try:
        return os.path.exists(config.CACHE_PATH) and os.path.getsize(config.CACHE_PATH) > 0
    except OSError:
        return False


NO_TOKEN_HELP = ("Spotify is not signed in on this computer yet. To import, sign in once: "
                 "press P, choose 'spotify', complete the browser sign-in, then press P again "
                 "and come back to this provider. Your library here is not touched.")
NO_CREDENTIALS_HELP = ("No Spotify credentials configured. Switch to 'spotify' with P once and "
                       "enter your Spotify app's Client ID / Secret / Redirect URI. Spotify only lets "
                       "Premium accounts create that developer app: with any account, ask Spotify for your data "
                       "(Account › Privacy › Download your data) and type the path of that ZIP in "
                       "Library › Import Playlists: playlists, Liked Songs, albums and artists, no app needed.")


# --------------------------------------------------------------------------- #
# "Import Playlists": what was pasted, and what to tell the user
# --------------------------------------------------------------------------- #
_SPOTIFY_ID_RE = re.compile(r"[0-9A-Za-z]{22}")
_YOUTUBE_HOSTS = ("music.youtube.com", "www.youtube.com", "youtube.com", "m.youtube.com", "youtu.be")


def classify_import_input(raw: str):
    """``("spotify_playlist", id)`` | ``("spotify_other", kind)`` | ``("youtube", None)`` |
    ``("other", None)``. A bare 22-character id counts as a Spotify playlist id (YouTube playlist
    ids are longer: ``PL…`` has 34 characters)."""
    from urllib.parse import urlsplit
    from .spotify_link import parse_ref, URLError
    s = (raw or "").strip()
    if not s:
        return "other", None
    if s.startswith("ytmusic:"):
        return "youtube", None
    try:
        host = urlsplit(s if "://" in s else "https://" + s).hostname or ""
    except ValueError:  # "[2020] list.m3u8" reads as a broken IPv6 host (F3A-4)
        return "other", None
    if host in _YOUTUBE_HOSTS:
        return "youtube", None
    if s.startswith("spotify:") or host in ("open.spotify.com", "play.spotify.com"):
        try:
            kind, sid = parse_ref(s, "playlist")
        except URLError:
            return "other", None
        return ("spotify_playlist", sid) if kind == "playlist" else ("spotify_other", kind)
    if _SPOTIFY_ID_RE.fullmatch(s):
        return "spotify_playlist", s
    return "other", None


_EXPORT_LINE = ("\n• Your [b]Spotify data export[/b] (the ZIP from Spotify › Account › Privacy › Download your "
                "data): playlists, Liked Songs, albums and artists, without a Spotify app.")
_FILE_LINE = ("\n• A playlist [b]file[/b] on this computer (.m3u8, .m3u, .json exported with W, .csv "
              "from Exportify, .txt with one 'Artist - Title' per line): type its path.")


def import_playlists_text(provider_name: str, supports_spotify_import: bool) -> tuple:
    """``(title+help text, input placeholder)`` for the Library > Import Playlists view."""
    if provider_name == "local":
        return (_t("[b]Import a playlist[/b]\n"
                   "• Spotify link (public playlist): it is [b]copied[/b] into your local library and each song "
                   "is matched against the files in your music folder. Reading the link needs your own Spotify app.")
                + _t(_EXPORT_LINE) + _t(_FILE_LINE) + _t("\nPress Enter."),
                _t("Spotify playlist link, or the path to a playlist file…"))
    if supports_spotify_import:
        return (_t("[b]Import a playlist[/b]\n"
                   "• Spotify link (public playlist): it is [b]copied[/b] into your local library and each song is "
                   "matched on YouTube Music. Reading the link needs your own Spotify app.\n"
                   "• YouTube Music link or ID: it is added as it is, and stays on YouTube.")
                + _t(_EXPORT_LINE) + _t(_FILE_LINE) + _t("\nPaste it and press Enter."),
                _t("Spotify or YouTube Music playlist link, or a file path…"))
    if provider_name == "spotify":
        return (_t("[b]Add a playlist to your library[/b]\n"
                   "• Spotify playlist link, spotify:playlist: URI or ID: it is followed on your "
                   "Spotify account (nothing is copied).") + _t(_FILE_LINE) + _t("\nPress Enter."),
                _t("Spotify playlist link, URI or ID, or a file path…"))
    return (_t("[b]Import a playlist[/b]\n• A playlist link or ID.") + _t(_FILE_LINE) + _t("\nPress Enter."),
            _t("Playlist link or ID, or the path to a playlist file…"))


def describe_link_error(exc: BaseException) -> str:
    """A plain-language reason for a failed link import (the technical detail goes to the log)."""
    from . import spotify_link as sl
    if isinstance(exc, (sl.NoCredentialsError, sl.NotOwnedError)):
        return str(exc)
    if isinstance(exc, sl.SignInError):
        return _t("Spotify did not accept the sign-in (it has expired or the Client secret is wrong). Press [b]P[/b] "
                  "and sign in to Spotify again.")
    if isinstance(exc, sl.NotFoundError):
        return (_t("That Spotify playlist does not exist or is not public. Only public playlists can be "
                "imported by link."))
    if isinstance(exc, sl.RateLimitedError):
        return _t("Spotify is limiting requests right now. Try again in a minute.")
    if isinstance(exc, sl.NetworkError):
        return _t("Could not reach Spotify (network problem). Try again.")
    if isinstance(exc, sl.URLError):
        return _t("That is not a link to a Spotify playlist.")
    return _t("Could not read that playlist: {}", type(exc).__name__)


def default_spotify_reader():
    """A read-only spotipy client from the user's cached token, independent of
    the active provider. Never opens a browser or prompts (token must exist)."""
    if not spotify_credentials_configured():
        raise RuntimeError(_t(NO_CREDENTIALS_HELP))
    if not spotify_token_cached():
        raise RuntimeError(_t(NO_TOKEN_HELP))
    from ..providers.spotify import SpotifyProvider
    prov = SpotifyProvider()
    sp = prov.ensure()
    # spotipy cuts every request at 5 s by default, which aborted whole imports on one slow reply.
    try:
        getattr(sp, "_sp", sp).requests_timeout = READ_TIMEOUT
    except Exception:
        logger.debug("could not raise the Spotify read timeout")
    return ReadOnlySpotify(sp)


READ_TIMEOUT = 25           # seconds per Spotify request (spotipy's default is 5)
PAGE_RETRIES = 3            # extra tries for one page that timed out / dropped


def _is_transient(exc: Exception) -> bool:
    import requests
    return isinstance(exc, (requests.exceptions.Timeout, requests.exceptions.ConnectionError))


def _fetch_page(fetch: Callable[[int], dict], offset: int,
                sleep: Callable[[float], None] = time.sleep) -> dict:
    """One page, retried with a growing pause when the network is slow or drops.
    Anything else (401, 404, a bug) is raised at once."""
    for attempt in range(PAGE_RETRIES + 1):
        try:
            return fetch(offset) or {}
        except Exception as exc:
            if not _is_transient(exc) or attempt == PAGE_RETRIES:
                raise
            logger.warning("Spotify page at offset %d failed (%s), retry %d",
                           offset, type(exc).__name__, attempt + 1)
            sleep(min(8.0, 1.0 * (2 ** attempt)))
    return {}


# Only a guard against a server that never stops answering ``next``; real
# libraries (Liked Songs with 10 000+ songs) are fetched whole (D9).
PAGES_CAP = 200_000


def _pages(fetch: Callable[[int], dict], limit: int, cap: int = PAGES_CAP,
           enough: Optional[Callable[[List[dict]], bool]] = None) -> List[dict]:
    """Every item of a paged list. ``enough(items so far)``: stop early (a caller's own limit)."""
    out, offset, empty = [], 0, 0
    while True:
        if offset >= cap:
            logger.warning("Spotify import stopped at %d items (safety cap)", offset)
            break
        page = _fetch_page(fetch, offset)
        items = page.get("items") or []
        out.extend(items)
        if not page.get("next") or (enough is not None and enough(out)):
            break
        if not items:
            # An empty page that still has ``next`` is not "the end": returning the
            # prefix made a re-import replace a full playlist with it.
            empty += 1
            if empty >= 3:
                raise RuntimeError("Spotify returned empty pages before the end of the list")
            offset += limit
            continue
        empty = 0
        offset += len(items)  # Spotify may cap a page below ``limit`` (F3A-5)
    return out


class SpotifySource:
    """What can be imported from the user's Spotify account."""

    def __init__(self, sp):
        self.sp = sp
        self.last_read = 0          # entries of the last playlist read, songs or not
        self.not_own = 0            # followed playlists left out by playlists()

    def _me(self) -> Optional[str]:
        try:
            return str((self.sp.current_user() or {}).get("id") or "") or None
        except Exception:
            logger.warning("Spotify import: the account could not be read", exc_info=True)
            return None

    def playlists(self) -> List[dict]:
        """The user's own playlists. Not the ones they follow or only collaborate on: Spotify's
        Developer Policy (III.9) lets an app move a user's own data to another service, nobody else's."""
        items = _pages(lambda o: self.sp.current_user_playlists(limit=50, offset=o), 50)
        me = self._me()
        if not me and any(p and p.get("id") for p in items):
            # Without the account nothing says which ones are the user's: none may be taken.
            raise RuntimeError(_t("Spotify did not say which account this is, so your own playlists cannot be told "
                                  "from the ones you follow. Try again in a moment."))
        self.not_own = 0
        out = []
        for p in items:
            if not p or not p.get("id"):
                continue
            owner = (p.get("owner") or {}).get("id") if isinstance(p.get("owner"), dict) else None
            if not owner or str(owner) != me:     # unknown owner: not taken
                self.not_own += 1
                continue
            total = ((p.get("items") or p.get("tracks") or {}).get("total")) or 0
            out.append({"id": p["id"], "name": p.get("name") or "(no name)", "total": int(total),
                        "snapshot": str(p.get("snapshot_id") or "")})
        return out

    @staticmethod
    def _track(t: dict) -> Optional[dict]:
        if not t or (t.get("type") or "track") != "track" or not t.get("id"):
            return None
        return {"id": t["id"], "name": t.get("name") or "",
                "artists": [a.get("name") for a in t.get("artists") or [] if a and a.get("name")],
                "album": (t.get("album") or {}).get("name") or "",
                "duration_ms": int(t.get("duration_ms") or 0)}

    def playlist_tracks(self, pid: str, *, max_tracks: Optional[int] = None) -> List[dict]:
        """The playlist's songs. ``max_tracks``: no more pages once there are more than that many."""
        enough = None if max_tracks is None else (lambda got: len(got) > max_tracks)
        items = _pages(lambda o: self.sp.playlist_items(pid, limit=100, offset=o), 100, enough=enough)
        self.last_read = len(items)
        out = []
        for it in items:
            t = self._track((it or {}).get("item") or (it or {}).get("track") or {})
            if t:
                out.append(t)
        return out

    def liked_tracks(self) -> List[dict]:
        items = _pages(lambda o: self.sp.current_user_saved_tracks(limit=50, offset=o), 50)
        return [t for t in (self._track((it or {}).get("track") or {}) for it in items) if t]

    def saved_albums(self) -> List[dict]:
        items = _pages(lambda o: self.sp.current_user_saved_albums(limit=50, offset=o), 50)
        out = []
        for it in items:
            a = (it or {}).get("album") or {}
            if a.get("id"):
                out.append({"id": a["id"], "name": a.get("name") or "",
                            "artists": [x.get("name") for x in a.get("artists") or [] if x]})
        return out

    def followed_artists(self) -> List[dict]:
        out, after = [], None
        seen = set()
        for _ in range(200):
            page = (self.sp.current_user_followed_artists(limit=50, after=after) or {}).get("artists") or {}
            items = page.get("items") or []
            out.extend({"id": a["id"], "name": a.get("name") or ""} for a in items if a and a.get("id"))
            after = (page.get("cursors") or {}).get("after")
            if not page.get("next") or not after or not items or after in seen:
                break               # a cursor seen before: the server is going round in circles
            seen.add(after)
        return out

    def summary(self) -> dict:
        """Counts for the selection screen (one cheap page each)."""
        def total(fn):
            try:
                return int((fn() or {}).get("total") or 0)
            except Exception:
                logger.exception("Spotify import: counting failed")
                return 0
        return {
            "liked": total(lambda: self.sp.current_user_saved_tracks(limit=1, offset=0)),
            "albums": total(lambda: self.sp.current_user_saved_albums(limit=1, offset=0)),
            "artists": total(lambda: (self.sp.current_user_followed_artists(limit=1) or {}).get("artists")),
            "playlists": self.playlists(),
        }


# --------------------------------------------------------------------------- #
# Matching
# --------------------------------------------------------------------------- #
_NOISE_PARENS = re.compile(
    r"[\(\[][^\)\]]*\b(feat|ft|featuring|with|remaster(ed)?|version|edit|live|mono|stereo|"
    r"deluxe|bonus|explicit|clean|radio|mix|from|prod|official|audio|video|lyrics?)\b[^\)\]]*[\)\]]",
    re.I)
_NOISE_DASH = re.compile(
    r"\s+-\s+.*\b(remaster(ed)?|version|edit|live|mono|stereo|mix|bonus|single|demo|"
    r"from|soundtrack|ost|theme)\b.*$", re.I)
_FEAT = re.compile(r"\s+(feat\.?|ft\.?|featuring)\s+.*$", re.I)


def _strip_accents(s: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", s) if not unicodedata.combining(c))


def normalize_title(s: str) -> str:
    s = _strip_accents(str(s or "")).lower()
    s = _NOISE_PARENS.sub(" ", s)
    s = _NOISE_DASH.sub(" ", s)
    s = _FEAT.sub(" ", s)
    s = re.sub(r"[^\w\s]", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def clean_title_for_query(s: str) -> str:
    """The title as typed in a search box: "(feat. …)", "- Remastered 2011"
    and similar noise removed, case kept."""
    s = str(s or "")
    s = _NOISE_PARENS.sub(" ", s)
    s = _NOISE_DASH.sub(" ", s)
    s = _FEAT.sub(" ", s)
    return re.sub(r"\s+", " ", s).strip()


def normalize_artist(s: str) -> str:
    s = _strip_accents(str(s or "")).lower()
    if s.endswith(" - topic"):
        s = s[:-8]
    s = re.sub(r"^the\s+", "", s)
    s = re.sub(r"[^\w\s]", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def _sim(a: str, b: str) -> float:
    if not a or not b:
        return 0.0
    if a == b:
        return 1.0
    return difflib.SequenceMatcher(None, a, b).ratio()


# Version words. Only read inside (…)/[…] or after " - " / " | " (so "Live
# Forever" or "Cover Me Up" are plain titles), except the phrases that are
# never part of a real title (sped up, slowed, nightcore, 8D audio, karaoke).
_VERSION_TAGS = (
    ("live", r"live|en vivo|en directo|ao vivo|unplugged"),
    ("remix", r"remix|rmx|bootleg|flip"),
    ("sped_up", r"sped[\s-]*up|speed[\s-]*up|nightcore"),
    ("slowed", r"slowed|s l o w e d"),
    ("reverb", r"reverb(?:ed)?|r e v e r b(?: e d)?"),
    ("instrumental", r"instrumental|karaoke|backing track|acapella|a cappella|off vocal"),
    ("acoustic", r"acoustic|acustic[oa]|ac[uú]stico|piano version"),
    ("cover", r"cover"),
    ("8d", r"8d"),
    ("demo", r"demo"),
)
_VERSION_RES = tuple((tag, re.compile(r"\b(?:" + rx + r")\b", re.I)) for tag, rx in _VERSION_TAGS)
_ANYWHERE_TAGS = frozenset({"sped_up", "slowed", "reverb", "8d"})
_ANYWHERE_KARAOKE = re.compile(r"\bkaraoke\b", re.I)
_SEGMENTS = re.compile(r"[\(\[\{]([^\)\]\}]*)[\)\]\}]|\s[-–—|]\s(.*)$")


def version_tags(title: str) -> frozenset:
    """The version words of a title: ``{"live"}`` for "Song (Live at X)",
    ``{"remix"}`` for "Song - Club Remix", ``{"sped_up", "reverb"}`` for
    "song - sped up + reverb". Empty for a plain studio title."""
    s = _strip_accents(str(title or ""))
    seg = " ".join(a or b or "" for a, b in _SEGMENTS.findall(s))
    tags = set()
    for tag, rx in _VERSION_RES:
        if rx.search(seg) or (tag in _ANYWHERE_TAGS and rx.search(s)):
            tags.add(tag)
    if _ANYWHERE_KARAOKE.search(s):
        tags.add("instrumental")
    return frozenset(tags)


_ARTIST_SPLIT = re.compile(
    r"\s*(?:,|&|\+|/|;|\s(?:feat\.?|ft\.?|featuring|with|x|y|e|and|vs\.?|con)\s)\s*", re.I)


def _artist_keys(names: List[str]) -> List[str]:
    """Normalised artist names plus their parts ("A & B", "A x B", "A, B",
    "A feat. B"…), so "Daft Punk & Pharrell" meets "Pharrell"."""
    out: List[str] = []
    for raw in names:
        full = normalize_artist(raw)
        if full and full not in out:
            out.append(full)
        parts = [normalize_artist(p) for p in _ARTIST_SPLIT.split(str(raw or ""))]
        if len(parts) > 1:
            out.extend(p for p in parts if len(p) >= 3 and p not in out)
    return out


def _scripts(s: str) -> frozenset:
    """{"latin"} / {"other"} / both / empty: the scripts of the letters of a
    normalised title (accents are already stripped; ø, ß… count as Latin)."""
    out = set()
    for c in s:
        if c.isalpha():
            out.add("latin" if c.isascii() or "LATIN" in unicodedata.name(c, "") else "other")
    return frozenset(out)


def _cross_script(a: str, b: str) -> bool:
    """One title only in Latin letters, the other only in another script."""
    sa, sb = _scripts(a), _scripts(b)
    return {sa, sb} == {frozenset({"latin"}), frozenset({"other"})}


def is_discarded(src: dict, cand: dict) -> bool:
    """Both lengths known and more than ``DURATION_DISCARD_MS`` apart."""
    sd, cd = int(src.get("duration_ms") or 0), int(cand.get("duration_ms") or 0)
    return DURATION_DISCARD_MS is not None and bool(sd and cd) and abs(sd - cd) > DURATION_DISCARD_MS


def score_candidate(src: dict, cand: dict, *, discard: bool = True) -> float:
    """0..1: how likely ``cand`` (Spotify-shaped track from the target
    provider) is the same recording as ``src`` (Spotify track summary).
    ``discard=False``: the score a discarded candidate would have (for the
    review card's "discarded" offers; still capped below ACCEPT)."""
    sd, cd = int(src.get("duration_ms") or 0), int(cand.get("duration_ms") or 0)
    diff = abs(sd - cd) if sd and cd else 0
    if discard and is_discarded(src, cand):
        return 0.0          # another cut / another song: not even offered
    n_src, n_cand = normalize_title(src.get("name")), normalize_title(cand.get("name"))
    t = _sim(n_src, n_cand)
    # 夜に駆ける / Yoru ni Kakeru: no way to compare the titles; the length must
    # agree closely and the result is at most doubtful (asked, not lost).
    cross = (CROSS_SCRIPT_TITLE is not None and t < CROSS_SCRIPT_TITLE and sd and cd
             and diff <= DURATION_TOLERANCE_MS and _cross_script(n_src, n_cand))
    if cross:
        t = float(CROSS_SCRIPT_TITLE or 0.0)
    s_names = [a for a in src.get("artists") or [] if a]
    s_art = _artist_keys(s_names)
    c_art = _artist_keys([a.get("name") for a in cand.get("artists") or [] if a and a.get("name")])
    if s_art and c_art:
        # Every artist on both sides (a third credited artist can be the one
        # the target lists first).
        best = max(max(_sim(x, y) for y in c_art) for x in s_art)
        # Nearly binary: a cover / another artist with the same title must not
        # reach the acceptance threshold on title + duration alone.
        art = 1.0 if best >= 0.85 else (0.5 if best >= 0.6 else 0.0)
        # Channel uploads often carry the artist in the title instead.
        if art < 0.5:
            ct = normalize_title(cand.get("name"))
            if any(x and x in ct for x in (normalize_artist(n) for n in s_names)):
                art = 0.8
    else:
        art = 0.5
    if sd and cd:
        dur = 1.0 if diff <= DURATION_TOLERANCE_MS else (0.6 if diff <= 10000 else (0.2 if diff <= 30000 else 0.0))
    else:
        dur = 0.5
    s_alb = normalize_title(src.get("album"))
    c_alb = normalize_title((cand.get("album") or {}).get("name") if isinstance(cand.get("album"), dict) else "")
    alb = _sim(s_alb, c_alb) if s_alb and c_alb else 0.5
    score = 0.45 * t + 0.35 * art + 0.12 * dur + 0.08 * alb
    # Another version of the song (live, remix, sped up… on one side only) is
    # another recording: "(Live)" used to vanish from both titles and score 1.0.
    if VERSION_PENALTY and version_tags(src.get("name")) != version_tags(cand.get("name")):
        score -= VERSION_PENALTY
    # Too far apart, or a video whose length YouTube did not give (the lax
    # search often omits it): the length cannot back the match up.
    if DURATION_HARD_MS is not None and sd and (not cd or diff > DURATION_HARD_MS):
        score = min(score, ACCEPT - 0.01)
    if (TITLE_MIN_SIM is not None and t < TITLE_MIN_SIM) or cross:
        score = min(score, ACCEPT - 0.01)
    return round(max(score, 0.0), 4)


# Official song (YouTube Music "song" / Topic) > official video > user upload.
_KIND_RANK = {"song": 0, "official_video": 1, "upload": 2}


def _kind_rank(cand: dict) -> int:
    return _KIND_RANK.get(str(cand.get("_match_kind") or ""), 1)


def build_query(src: dict) -> str:
    """Search text for a Spotify song: the cleaned title, the version words
    the cleaning removed ("(Live at X)" -> "live", so the live recording is
    among the results), and the first artist."""
    name = str(src.get("name") or "")
    q = clean_title_for_query(name)
    low = q.lower()
    extra = [w for w in ("live", "acoustic", "instrumental", "remix", "demo")
             if w in version_tags(name) and w not in low]
    artist = (src.get("artists") or [""])[0]
    return " ".join(x for x in (q, " ".join(extra), artist) if x).strip()


def cache_path_for(provider) -> str:
    """The match cache file of an import target. YouTube Music keeps the original name (Send to
    Navidrome and existing users read it); a target with its own library (local files) gets its own
    file: one shared file made a local import reuse ``ytmusic:track:...`` hits and overwrite the
    playlist map of the other one."""
    name = str(getattr(provider, "name", "") or "")
    if name and name != "ytmusic" and getattr(provider, "library", None) is not None:
        return os.path.join(config.CACHE_DIR, f"import_match_cache_{name}.json")
    return os.path.join(config.CACHE_DIR, CACHE_FILE)


_CACHE_FILE_LOCK = threading.Lock()     # one matcher at a time reads-merges-writes a cache file


class TrackMatcher:
    """Match Spotify tracks to the target provider's songs, with a persistent
    cache and a pause between searches."""

    # "synced": Spotify playlist id -> {"snapshot", "ids"}: what the last import of it left in the copy.
    SECTIONS = ("tracks", "albums", "artists", "playlists", "synced")

    def __init__(self, provider, *, cache_path: Optional[str] = None,
                 min_interval: float = 0.4, sleep: Callable[[float], None] = time.sleep,
                 now: Callable[[], float] = time.monotonic, retries: int = 2):
        self.provider = provider
        self.cache_path = cache_path or cache_path_for(provider)
        name = str(getattr(provider, "name", "") or "") if provider is not None else ""
        self._prefix = f"{name}:" if name else ""
        self.min_interval = float(min_interval)
        self._sleep = sleep
        self._now = now
        self._last = 0.0
        self.retries = int(retries)
        self.searches = 0
        self._lock = threading.Lock()
        self.cache = self._load()
        self._note_synced()

    # -- cache ----------------------------------------------------------- #
    def _own(self, hit: dict) -> bool:
        uri = str(((hit or {}).get("track") or {}).get("uri") or "")
        # Only a hit that clearly belongs to the OTHER known import target is foreign.
        other = {"ytmusic:": "local:", "local:": "ytmusic:"}.get(self._prefix)
        return not (other and uri.startswith(other))

    def _load(self) -> dict:
        import json
        try:
            with open(self.cache_path, "r", encoding="utf-8") as f:
                d = json.load(f)
            if isinstance(d, dict):
                # Entries keep their own "algo" (missing = 1): an old not_found
                # is searched again once by match_track; nothing is dropped.
                for k in self.SECTIONS:
                    if not isinstance(d.get(k), dict):      # missing, or null / a list in a damaged file
                        d[k] = {}
                for k in ("tracks", "albums", "artists", "synced"):     # entries edited by hand
                    d[k] = {i: v for i, v in d[k].items() if isinstance(v, dict)}
                for e in d["tracks"].values():
                    for part in ("track", "src"):
                        if part in e and not isinstance(e[part], dict):
                            del e[part]
                _expire_source_data(d["tracks"])
                _expire_playlists(d.get("spotify_playlists"))
                _refill_source_data(d)
                return d
        except FileNotFoundError:
            pass
        except Exception:
            logger.exception("import match cache unreadable; starting a new one")
            keep_bad_copy(self.cache_path)
        return {k: {} for k in self.SECTIONS}

    def _file_stamp(self) -> Optional[tuple]:
        try:
            st = os.stat(self.cache_path)
            return st.st_mtime_ns, st.st_size, st.st_ino
        except OSError:
            return None

    def _merge_others(self) -> None:
        """Another matcher (the review card, a second import) saved since this one read the file:
        keep what it added. Ours wins where both have the key (except over an answer of the user, given
        in the review card meanwhile); what we deleted stays deleted."""
        if self._file_stamp() == self._stamp:
            return
        disk = self._load()
        for k in self.SECTIONS:
            mine, known = self.cache.setdefault(k, {}), self._known.get(k, set())
            for key, val in disk[k].items():
                if key not in mine and key not in known:
                    mine[key] = val
                elif k == "tracks" and val.get("user") and key in mine and not mine[key].get("user"):
                    mine[key] = val

    def _note_synced(self) -> None:
        self._stamp = self._file_stamp()
        self._known = {k: set(self.cache.get(k) or ()) for k in self.SECTIONS}

    def save(self, *, strict: bool = False) -> None:
        """``strict`` (B13, 2026-11-27): raise when it cannot be written (the
        review card must not count an answer that was not saved)."""
        with _CACHE_FILE_LOCK, self._lock:
            try:
                self._merge_others()
                atomic_write_json(self.cache_path, self.cache)
                self._note_synced()
            except Exception:
                logger.exception("could not save the import match cache")
                if strict:
                    raise

    # -- searching ------------------------------------------------------- #
    def _throttle(self) -> None:
        wait = self.min_interval - (self._now() - self._last)
        if wait > 0:
            self._sleep(wait)
        self._last = self._now()

    def _search(self, query: str, kind: str, lax: bool) -> List[dict]:
        last_exc = None
        for attempt in range(self.retries + 1):
            self._throttle()
            try:
                self.searches += 1
                return list(self.provider.import_search(query, kind, lax=lax) or [])
            except Exception as exc:
                last_exc = exc
                logger.warning("import search failed (%s), attempt %d", type(exc).__name__, attempt + 1)
                self._sleep(min(4.0, 0.5 * (2 ** attempt)))
        raise ConnectionError(_t("search failed: {}", type(last_exc).__name__)) from last_exc

    @staticmethod
    def _ranked(src: dict, cands: List[dict]) -> List[tuple]:
        """``[(score, cand)]`` best first: by score, and among near-ties
        (``OFFICIAL_TIE``) the official song before a video or an upload.
        Same video id twice keeps its best score."""
        seen: dict = {}
        for c in cands:
            s = score_candidate(src, c)
            k = c.get("id") or id(c)
            if k not in seen or s > seen[k][0]:
                seen[k] = (s, c)
        scored = sorted(seen.values(), key=lambda sc: -sc[0])
        if OFFICIAL_TIE and scored:
            top = scored[0][0]
            near = [sc for sc in scored if top - sc[0] <= OFFICIAL_TIE]
            near.sort(key=lambda sc: (_kind_rank(sc[1]), -sc[0]))
            scored = near + scored[len(near):]
        return scored

    @staticmethod
    def discarded_offers(src: dict, pool: List[dict]) -> List[tuple]:
        """``[(score, candidate)]`` of the candidates DURATION_DISCARD_MS threw
        out that are otherwise the same song (score with the length ignored >=
        DISCARDED_MIN_SCORE), best first, one per id (OFFER_DISCARDED)."""
        if not OFFER_DISCARDED or DURATION_DISCARD_MS is None:
            return []
        seen: dict = {}
        for c in pool:
            if not is_discarded(src, c):
                continue
            s = score_candidate(src, c, discard=False)
            k = c.get("id") or id(c)
            if s >= DISCARDED_MIN_SCORE and (k not in seen or s > seen[k][0]):
                seen[k] = (s, c)
        return sorted(seen.values(), key=lambda sc: -sc[0])[:DISCARDED_OFFERS]

    def search_ranked(self, src: dict, *, with_discarded: bool = False):
        """``[(score, candidate)]`` best first, after the searches below; the
        cache is neither read nor written (the review card's "Search again").
        ``with_discarded``: ``(ranked, discarded_offers)`` instead.

        Searches: the songs filter; below ACCEPT, songs + videos; still below
        DOUBT, the title alone (an artist spelt or romanised differently)."""
        q = build_query(src)
        pool: List[dict] = list(self._search(q, "track", lax=False))
        ranked = self._ranked(src, pool)
        if not ranked or ranked[0][0] < ACCEPT:
            pool += self._search(q, "track", lax=True)
            ranked = self._ranked(src, pool)
        title_q = clean_title_for_query(src.get("name", ""))
        if (not ranked or ranked[0][0] < DOUBT) and title_q and title_q != q:
            pool += self._search(title_q, "track", lax=False)
            ranked = self._ranked(src, pool)
        # A candidate scored 0 (DURATION_DISCARD_MS) is not one.
        good = [sc for sc in ranked if sc[0] > 0]
        if with_discarded:
            return good, self.discarded_offers(src, pool)
        return good

    @staticmethod
    def _keep_cached(hit: dict, retry_not_found: bool, recheck_old: bool) -> bool:
        if hit.get("user"):
            return True                     # decided in the review card: never re-searched by itself
        old = int(hit.get("algo") or 1) < MATCH_ALGO
        if hit.get("status") == "not_found":
            # Not found before the discarded offers existed: searched once
            # more, so a song lost only by its length reaches the review card.
            if OFFER_DISCARDED and "discarded" not in hit:
                return False
            return not retry_not_found and not old
        return not (recheck_old and old)

    def match_track(self, src: dict, *, retry_not_found: bool = False, recheck_old: bool = False) -> dict:
        """``{"status": matched|doubtful|not_found, "track": <target track>|None,
        "score": float}`` (+ ``"alternatives"`` for a doubtful one). Raises
        ConnectionError when the search itself keeps failing (not cached, so a
        later run retries it).

        ``recheck_old``: a matched / doubtful entry of an older ``MATCH_ALGO``
        is searched again (Import > "Re-check old matches"). When that changes
        the song (or its status), the result carries ``"previous_id"`` (not
        cached) so the caller can swap it in the library; when the new search
        finds nothing, the old song is kept as doubtful (asked, never lost)."""
        sid = src.get("id")
        hit = self.cache["tracks"].get(sid) if sid else None
        if hit and not self._own(hit):
            hit = None              # a hit of another target (an old shared cache): search again
        if hit and self._keep_cached(hit, retry_not_found, recheck_old):
            if not (hit.get("src") or {}).get("name"):
                hit["src"] = _src_summary(src)  # for the review card (saved with the next save)
                hit["at"] = int(time.time())
            return dict(hit)
        ranked, discarded = self.search_ranked(src, with_discarded=True)
        best, score = (ranked[0][1], max(ranked[0][0], 0.0)) if ranked else (None, 0.0)
        status = "matched" if score >= ACCEPT else ("doubtful" if score >= DOUBT else "not_found")
        res = {"status": status, "score": score, "algo": MATCH_ALGO,
               "track": _min_track(best) if best is not None and status != "not_found" else None}
        alts = ranked[1:] if status != "not_found" else ranked
        old_track = (hit or {}).get("track") if hit and hit.get("status") != "not_found" else None
        if status == "not_found" and old_track:
            # Re-checked and nothing good now: keep the old song, to be asked.
            res.update(status="doubtful", track=dict(old_track), score=float(hit.get("score") or 0.0),
                       rechecked=True)
            alts = ranked
        if res["status"] == "doubtful" and DOUBTFUL_ALTERNATIVES:
            keep = (res["track"] or {}).get("id")
            res["alternatives"] = [{"score": sc, "track": _min_track(c)} for sc, c in alts
                                   if sc >= DOUBT * 0.75 and c.get("id") != keep][:DOUBTFUL_ALTERNATIVES]
        if OFFER_DISCARDED and res["status"] != "matched":
            # Kept even empty on a not_found: the marker that it was looked for.
            res["discarded"] = [_discarded_entry(src, sc, c) for sc, c in discarded]
        res["src"] = _src_summary(src)
        res["at"] = int(time.time())
        if sid:
            self.cache["tracks"][sid] = res
        out = dict(res)
        if old_track and ((res.get("track") or {}).get("id") != old_track.get("id")
                          or res["status"] != hit.get("status")):
            out["previous_id"] = old_track.get("id")
        return out

    def id_in_use(self, track_id: str, except_sid: Optional[str] = None) -> bool:
        """Another cached Spotify song is matched to this target id."""
        for k, e in self.cache["tracks"].items():
            if k != except_sid and e.get("status") != "not_found" and (e.get("track") or {}).get("id") == track_id:
                return True
        return False

    def match_named(self, kind: str, src: dict) -> dict:
        """Albums (name + artist) and artists (name) by search."""
        key = "albums" if kind == "album" else "artists"
        sid = src.get("id")
        hit = self.cache[key].get(sid) if sid else None
        if hit and hit.get("status") != "not_found":
            return dict(hit)
        artist = (src.get("artists") or [""])[0] if kind == "album" else ""
        q = f"{src.get('name', '')} {artist}".strip()
        cands = self._search(q, kind, lax=False)
        best, score = None, 0.0
        for c in cands:
            s = _sim(normalize_title(src.get("name")), normalize_title(c.get("name")))
            if kind == "album" and artist:
                ca = [normalize_artist(a.get("name")) for a in c.get("artists") or [] if a and a.get("name")]
                a_s = max((_sim(normalize_artist(artist), x) for x in ca), default=0.5)
                s = 0.7 * s + 0.3 * a_s
            if s > score:
                best, score = c, s
        threshold = 0.85 if kind == "artist" else 0.75
        status = "matched" if score >= threshold else ("doubtful" if score >= threshold - 0.15 else "not_found")
        res = {"status": status, "score": round(score, 4),
               "item": dict(best) if best is not None and status != "not_found" else None}
        if sid and status != "not_found":     # a miss is searched again next time, as with songs
            self.cache[key][sid] = res
        return dict(res)


SOURCE_DATA_DAYS = 30


def _expire_source_data(tracks: dict, now: Optional[float] = None) -> None:
    """What the cache holds of Spotify (title, artists…) is temporary (Developer Terms IV.3): dropped
    after 30 days. The match itself (Spotify id -> the other service's song) stays, and the data
    comes back the next time that song is imported."""
    now = time.time() if now is None else now
    for entry in tracks.values():
        if not isinstance(entry, dict) or not (entry.get("src") or entry.get("discarded")):
            continue
        at = entry.get("at")
        if not isinstance(at, (int, float)):
            entry["at"] = int(now)          # from before the date was kept: 30 days from today
        elif now - at > SOURCE_DATA_DAYS * 86400:
            entry.pop("src", None)
            entry.pop("discarded", None)


def _expire_playlists(playlists, now: Optional[float] = None) -> None:
    """The same 30 days for the song lists Send to Navidrome keeps by snapshot (they stayed for
    ever): dropped, and read again from Spotify the next time."""
    if not isinstance(playlists, dict):
        return
    now = time.time() if now is None else now
    for pid, e in list(playlists.items()):
        at = e.get("at") if isinstance(e, dict) else None
        if not isinstance(e, dict) or (isinstance(at, (int, float)) and now - at > SOURCE_DATA_DAYS * 86400):
            del playlists[pid]
        elif not isinstance(at, (int, float)):
            e["at"] = int(now)          # from before the date was kept: 30 days from today


def _refill_source_data(cache: dict) -> None:
    """The Spotify data a doubtful song lacks, from the lists Send to Navidrome keeps (with their
    date, so it does not outlive the 30 days)."""
    missing = set(unreviewable_doubtful(cache))
    lists = cache.get("spotify_playlists")
    if not missing or not isinstance(lists, dict):
        return
    for e in lists.values():
        tracks = e.get("tracks")
        for src in tracks if isinstance(tracks, list) else []:
            if isinstance(src, dict) and src.get("id") in missing and src.get("name"):
                missing.discard(src["id"])
                cache["tracks"][src["id"]].update(src=_src_summary(src), at=e["at"])


def fetch_source_data(matcher: "TrackMatcher", sp, limit: int = 100) -> int:
    """Ask Spotify, song by song, for the data the doubtful ones lack (their id is kept), and save
    it: importing again only helps while the song is still in a list. Returns how many were
    recovered; one that Spotify no longer has is passed over, any other failure stops."""
    found: Dict[str, dict] = {}
    for sid in unreviewable_doubtful(matcher.cache)[:limit]:
        try:
            t = sp.track(sid) or {}
        except Exception as exc:
            if getattr(exc, "http_status", None) in (400, 404):
                continue
            logger.warning("review: the Spotify data could not be read (%s)", type(exc).__name__)
            break
        if not t.get("name"):
            continue
        src = {"name": t["name"], "artists": [a.get("name") for a in t.get("artists") or [] if isinstance(a, dict)],
               "album": (t.get("album") or {}).get("name"), "duration_ms": t.get("duration_ms")}
        found[sid] = _src_summary(src)
    if not found:
        return 0
    # Read again: an import may have changed the file while Spotify answered.
    fresh = TrackMatcher(None, cache_path=matcher.cache_path)
    for sid in unreviewable_doubtful(fresh.cache):
        if sid in found:
            fresh.cache["tracks"][sid].update(src=found[sid], at=int(time.time()))
    fresh.save()
    return len(found)


def _min_track(t: dict) -> dict:
    out = {"id": t.get("id"), "uri": t.get("uri"), "type": "track", "name": t.get("name"),
           "artists": [{"name": a.get("name"), "id": a.get("id")} for a in t.get("artists") or [] if a],
           "album": {"name": ((t.get("album") or {}).get("name") or "") if isinstance(t.get("album"), dict) else "",
                     "id": (t.get("album") or {}).get("id") if isinstance(t.get("album"), dict) else None},
           "duration_ms": int(t.get("duration_ms") or 0)}
    kind = t.get("_match_kind") or t.get("kind")
    if kind:
        out["kind"] = kind      # song / official_video / upload, shown by the review card
    return out


def _src_summary(src: dict) -> dict:
    """The Spotify song as the review card shows it (kept in the cache entry)."""
    return {"name": src.get("name") or "", "artists": [a for a in src.get("artists") or [] if a],
            "album": src.get("album") or "", "duration_ms": int(src.get("duration_ms") or 0)}


# --------------------------------------------------------------------------- #
# Doubtful matches: the review card (app/match_review.py) asks, this records
# --------------------------------------------------------------------------- #
def _discarded_entry(src: dict, score: float, cand: dict) -> dict:
    """One discarded offer as the cache keeps it (score with the length ignored)."""
    return {"score": round(float(score or 0.0), 4), "track": _min_track(cand),
            "diff_ms": int(cand.get("duration_ms") or 0) - int(src.get("duration_ms") or 0)}


def offered_only(e: dict) -> bool:
    """A not_found entry that only has discarded offers (asked in the card,
    nothing imported until chosen)."""
    return (OFFER_DISCARDED and isinstance(e, dict) and e.get("status") == "not_found" and not e.get("user")
            and bool(e.get("discarded")) and bool((e.get("src") or {}).get("name")))


def pending_doubtful(cache: dict) -> List[tuple]:
    """``[(spotify id, cache entry)]`` of the songs to ask nobody decided yet:
    the doubtful ones and (OFFER_DISCARDED) the not found ones that only have
    discarded candidates. Without the Spotify song's data there is nothing to
    ask about (see ``unreviewable_doubtful``)."""
    return [(sid, e) for sid, e in (cache.get("tracks") or {}).items()
            if isinstance(e, dict) and not e.get("user")
            and ((e.get("status") == "doubtful" and e.get("track") and (e.get("src") or {}).get("name"))
                 or offered_only(e))]


def unreviewable_doubtful(cache: dict) -> List[str]:
    """Spotify ids of the undecided doubtful songs whose Spotify data is missing
    (an old cache, or dropped after SOURCE_DATA_DAYS). Left as they are:
    importing the song again brings the data back and it is asked."""
    return [sid for sid, e in (cache.get("tracks") or {}).items()
            if isinstance(e, dict) and not e.get("user") and e.get("status") == "doubtful" and e.get("track")
            and not (e.get("src") or {}).get("name")]


def entry_for_track(cache: dict, track_id: str) -> Optional[tuple]:
    """``(spotify id, entry)`` of the imported song matched to this target id
    (Library: "check this song's match"); None when it was not imported."""
    if not track_id:
        return None
    for sid, e in (cache.get("tracks") or {}).items():
        if isinstance(e, dict) and e.get("status") != "not_found" and (e.get("track") or {}).get("id") == track_id:
            return sid, e
    return None


# Why a match is doubtful, in a few words (S6: a small line in the card).
_TAG_REASONS = {"live": "live version", "remix": "remix", "sped_up": "sped up", "slowed": "slowed",
                "reverb": "reverb version", "instrumental": "instrumental", "acoustic": "acoustic version",
                "cover": "cover", "8d": "8D audio", "demo": "demo"}


def doubt_reasons(src: dict, track: Optional[dict], entry: Optional[dict] = None) -> List[str]:
    """Short English reasons (translated by the card) why ``track`` is not a
    sure match for the Spotify song ``src``: "live version", "12 s
    difference", "video without a length", "title in another script"…"""
    src = src or {}
    entry = entry or {}
    if not track:
        offers = entry.get("discarded") or []
        if offers:
            d = abs(int(offers[0].get("diff_ms") or 0)) // 1000
            return [_t("only found {} s apart", d)]
        return []
    out: List[str] = []
    if entry.get("rechecked"):
        out.append(_t("re-checked: nothing better found"))
    st, ct = version_tags(src.get("name")), version_tags(track.get("name"))
    if st != ct:
        extra = sorted(ct - st) or sorted(st - ct)
        out.append(_t(_TAG_REASONS.get(extra[0], "another version")) if extra else _t("another version"))
    sd, cd = int(src.get("duration_ms") or 0), int(track.get("duration_ms") or 0)
    if sd and not cd:
        out.append(_t("video without a length"))
    elif sd and cd and abs(sd - cd) > DURATION_TOLERANCE_MS:
        out.append(_t("{} s difference", round(abs(sd - cd) / 1000)))
    n_src, n_cand = normalize_title(src.get("name")), normalize_title(track.get("name"))
    if _cross_script(n_src, n_cand):
        out.append(_t("title in another script"))
    elif TITLE_MIN_SIM is not None and _sim(n_src, n_cand) < TITLE_MIN_SIM:
        out.append(_t("different title"))
    s_art = _artist_keys([a for a in src.get("artists") or [] if a])
    c_art = _artist_keys([a.get("name") if isinstance(a, dict) else a for a in track.get("artists") or [] if a])
    if s_art and c_art and max(max(_sim(x, y) for y in c_art) for x in s_art) < 0.85:
        ct_title = normalize_title(track.get("name"))
        if not any(x and x in ct_title for x in (normalize_artist(n) for n in src.get("artists") or [] if n)):
            out.append(_t("another artist"))
    if not out and track.get("kind") == "upload":
        out.append(_t("user upload"))
    return out or [_t("low score")]


_PENDING_MEMO: dict = {}


def _review_counts(path: Optional[str]) -> tuple:
    """(to ask, unreviewable) in the cache file; re-read only when it changes."""
    import json
    path = path or os.path.join(config.CACHE_DIR, CACHE_FILE)
    try:
        st = os.stat(path)
    except OSError:
        return 0, 0
    key = (path, st.st_mtime_ns, st.st_size)
    if _PENDING_MEMO.get("key") != key:
        try:
            with open(path, "r", encoding="utf-8") as f:
                cache = json.load(f)
            n = len(pending_doubtful(cache)), len(unreviewable_doubtful(cache))
        except Exception:
            n = 0, 0
        _PENDING_MEMO.clear()
        _PENDING_MEMO.update(key=key, n=n)
    return _PENDING_MEMO.get("n") or (0, 0)


def pending_count(path: Optional[str] = None) -> int:
    """How many doubtful songs wait for an answer."""
    return int(_review_counts(path)[0])


def unreviewable_count(path: Optional[str] = None) -> int:
    """How many cannot be asked about for lack of data."""
    return int(_review_counts(path)[1])


def resolve_doubtful(matcher: "TrackMatcher", library, sid: str, choice: Optional[dict],
                     score: Optional[float] = None, *, only_doubtful: bool = True) -> int:
    """The user decided a doubtful song: ``choice`` is the target track to keep
    (the imported one or another candidate) or None ("none of these"). The
    cache remembers it (never asked again, also for Send to Navidrome, which
    reads the same cache) and the copies marked "(? check match)" in the local
    library (Liked Songs and playlists) are swapped / removed. Returns how many
    library entries changed.

    A song that was not imported (only discarded offers) and gets a choice is
    added where the import met it (``places``: Liked Songs / the imported
    playlists), at the end of the playlist / top of Liked Songs.
    ``only_doubtful=False`` (Library › check this song's match, S8): the
    copies of an import that was not marked doubtful are swapped too, only in
    Liked Songs and the playlists imported from Spotify."""
    e = matcher.cache["tracks"].get(sid)
    if not isinstance(e, dict):
        return 0
    old_id = (e.get("track") or {}).get("id")
    before = dict(e)
    if choice:
        e.update(status="matched", track=_min_track(choice), user="chosen")
        if score is not None:
            e["score"] = score
    else:
        e.update(status="not_found", track=None, user="none")
    e.pop("alternatives", None)
    e.pop("rechecked", None)
    e.pop("discarded", None)
    try:
        matcher.save(strict=True)
    except Exception:
        e.clear()
        e.update(before)            # as it was: answering again starts from the same song
        raise
    if library is None:
        return 0
    try:
        if not old_id:
            n = _add_to_places(matcher, library, e) if choice else 0
        elif matcher.id_in_use(old_id, except_sid=sid):
            n = _replace_shared(matcher, library, sid, e, old_id, choice, only_doubtful)
        else:
            pls = None if only_doubtful else set((matcher.cache.get("playlists") or {}).values())
            n = library.replace_track(old_id, dict(e["track"]) if choice else None,
                                      only_doubtful=only_doubtful, playlists=pls)
        if getattr(library, "save_failed", False):
            raise OSError("the local library could not be saved")
        return n
    except Exception:
        # The answer is not applied: undo it in the cache too, or the song would leave the pending
        # list with its copy unchanged (and the review card must show it as not saved).
        logger.exception("review: the library could not be updated; the answer is undone")
        e.clear()
        e.update(before)
        try:
            matcher.save(strict=True)
        except Exception:
            logger.exception("review: could not undo the answer in the cache")
        raise


def _replace_shared(matcher: "TrackMatcher", library, sid: str, e: dict, old_id: str,
                    choice: Optional[dict], only_doubtful: bool) -> int:
    """Another Spotify song uses the same target video: change only the places THIS song was met in
    (its Liked Songs entry, its playlists). Without recorded places (a cache from before they were
    kept) nothing is touched: the other song's copy must not change."""
    places = e.get("places") or []
    if not places:
        return 0
    pl_map = matcher.cache.get("playlists") or {}
    pls = {pl_map[p[3:]] for p in places if isinstance(p, str) and p.startswith("pl:") and p[3:] in pl_map}
    others_like = any("liked" in (o.get("places") or []) for k, o in matcher.cache["tracks"].items()
                      if k != sid and o.get("status") != "not_found" and (o.get("track") or {}).get("id") == old_id)
    liked = "liked" in places and not others_like
    new = dict(e["track"]) if choice else None
    n = library.replace_track(old_id, new, only_doubtful=only_doubtful, playlists=pls, liked=liked)
    if choice and "liked" in places and others_like:
        n += library.add("tracks", [new])      # the other song keeps its like on the old video
    return n


def _add_to_places(matcher: "TrackMatcher", library, e: dict) -> int:
    """A song chosen from the discarded offers: add it to Liked Songs and the
    imported playlists the import met it in (``e["places"]``)."""
    t = dict(e.get("track") or {})
    if not t.get("id"):
        return 0
    n = 0
    for p in e.get("places") or []:
        if p == "liked":
            n += library.add("tracks", [t])
        elif isinstance(p, str) and p.startswith("pl:"):
            local = (matcher.cache.get("playlists") or {}).get(p[3:])
            pl = library.playlist(local) if local else None
            if pl is not None and t["id"] not in {x.get("id") for x in pl.get("tracks") or []}:
                n += library.add_tracks(local, [t])
    return n


# --------------------------------------------------------------------------- #
# The import job
# --------------------------------------------------------------------------- #
def changed_playlists(source: SpotifySource, matcher: "TrackMatcher", library) -> List[dict]:
    """The playlists imported before, still in the library, whose Spotify version is another one now
    (``snapshot_id``): what the refresh at start has to read. The rest costs no request."""
    known = matcher.cache["playlists"]
    out = []
    for p in source.playlists():
        local_id = known.get(p["id"])
        if not local_id or not p.get("snapshot") or library.playlist(local_id) is None:
            continue
        last = matcher.cache.get("synced", {}).get(p["id"])
        if isinstance(last, dict) and last.get("snapshot") == p["snapshot"]:
            continue
        out.append({"kind": "playlist", "id": p["id"], "name": p["name"], "snapshot": p["snapshot"]})
    return out


class ImportCancelled(Exception):
    pass


_SECTION_NAMES = {"liked": "Liked Songs", "albums": "Saved Albums", "artists": "Followed Artists"}


def section_label(entry: dict, default: Optional[str] = None) -> str:
    """Progress name of an import entry. Liked Songs, albums and artists are translated now, not
    when the job started (the language may have changed since); a playlist keeps its own name."""
    fixed = _SECTION_NAMES.get(entry.get("kind"))
    return _t(fixed) if fixed else (entry["name"] if default is None else default)


class SpotifyImporter:
    """Run an import of the selected items. ``selection`` is a list of
    ``{"kind": "playlist", "id", "name"}`` / ``{"kind": "liked"}`` /
    ``{"kind": "albums"}`` / ``{"kind": "artists"}``."""

    MAX_CONSECUTIVE_ERRORS = 5

    def __init__(self, source: SpotifySource, provider, *, matcher: Optional[TrackMatcher] = None,
                 progress: Callable[[str], None] = lambda m: None,
                 cancel: Optional[threading.Event] = None,
                 report_path: Optional[str] = None, recheck_old: bool = False, sync: bool = False):
        self.source = source
        # The automatic refresh at start (changed_playlists), not an import by hand.
        self.sync = bool(sync)
        # Import > "Re-check old matches": songs matched by an older MATCH_ALGO
        # are searched again (one search each); the library copy is swapped.
        self.recheck_old = bool(recheck_old)
        self.provider = provider
        self.library = provider.library
        self.matcher = matcher or TrackMatcher(provider)
        self.progress = progress
        self.cancel = cancel or threading.Event()
        self.report_path = report_path or os.path.join(config.CACHE_DIR, REPORT_FILE)
        self.summary = {"matched": 0, "doubtful": 0, "not_found": 0, "errors": 0}
        self.items: List[dict] = []
        self.cancelled = False
        self.aborted: Optional[str] = None
        self._consecutive_errors = 0
        self.report_written = False

    def _check_cancel(self):
        if self.cancel.is_set():
            raise ImportCancelled()

    def _match_tracks(self, label: str, tracks: List[dict], entry: dict) -> List[dict]:
        out = []
        n = len(tracks)
        for i, src in enumerate(tracks, 1):
            self._check_cancel()
            self.progress(_t("Importing '{}' {}/{}…", section_label(entry, label), i, n))
            try:
                res = (self.matcher.match_track(src, recheck_old=True) if getattr(self, "recheck_old", False)
                       else self.matcher.match_track(src))
                self._consecutive_errors = 0
            except ConnectionError as exc:
                self.summary["errors"] += 1
                entry["errors"].append(_describe(src))
                self._consecutive_errors += 1
                if self._consecutive_errors >= self.MAX_CONSECUTIVE_ERRORS:
                    self.aborted = _t("network problem ({}); run the import again to resume", exc)
                    raise ImportCancelled()
                continue
            status = res["status"]
            self.summary[status] += 1
            if res.get("previous_id"):
                self._swap_previous(src, res)
            if status == "not_found" or not res.get("track"):
                entry["not_found"].append(_describe(src))
                if offered_only(res):
                    self._note_place(src, entry)
                continue
            t = dict(res["track"])
            if status == "doubtful":
                t["import_status"] = "doubtful"
                entry["doubtful"].append({**_describe(src), "matched": _describe_target(t),
                                          "score": res.get("score"),
                                          "alternatives": [{**_describe_target(a.get("track") or {}),
                                                            "score": a.get("score")}
                                                           for a in res.get("alternatives") or []]})
            self._remember_place(src, entry)
            out.append(t)
            if i % 20 == 0:
                self.matcher.save()
        self.matcher.save()
        return out

    def _note_place(self, src: dict, entry: dict) -> None:
        """A not found song with discarded offers: remember where it was met
        (Liked Songs / this Spotify playlist), so choosing one in the review
        card adds it there; and count it for the card (``to_review``)."""
        self.summary["to_review"] = self.summary.get("to_review", 0) + 1
        self._remember_place(src, entry)

    def _remember_place(self, src: dict, entry: dict) -> None:
        """Where a Spotify song was met (Liked Songs / this playlist), for every imported song: the
        review of a doubtful match changes only the copies of the song being reviewed."""
        e = self.matcher.cache["tracks"].get(src.get("id"))
        if not isinstance(e, dict):
            return
        place = "liked" if entry.get("kind") == "liked" else (
            "pl:" + str(entry["spotify_id"]) if entry.get("spotify_id") else "")
        places = e.setdefault("places", [])
        if place and place not in places:
            places.append(place)

    def _swap_previous(self, src: dict, res: dict) -> None:
        """A re-checked song now matches another video (or is now doubtful):
        swap the old copy in Liked Songs and the imported playlists, unless
        another Spotify song still uses that video."""
        prev = res.get("previous_id")
        if not prev or self.matcher.id_in_use(prev, except_sid=src.get("id")):
            return
        new = dict(res["track"]) if res.get("track") else None
        if new is not None and res.get("status") == "doubtful":
            new["import_status"] = "doubtful"
        try:
            n = self.library.replace_track(prev, new, only_doubtful=False,
                                           playlists=set(self.matcher.cache["playlists"].values()))
            self.summary["rechecked_changed"] = self.summary.get("rechecked_changed", 0) + (1 if n else 0)
        except Exception:
            logger.exception("re-check: the library copy could not be swapped")

    def _import_playlist(self, sel: dict) -> None:
        name = sel.get("name") or _t("Spotify playlist")
        entry = self._entry("playlist", name)
        entry["spotify_id"] = sel.get("id")
        self.progress(_t("Reading '{}' from Spotify…", name))
        tracks = self.source.playlist_tracks(sel["id"])
        matched = self._match_tracks(name, tracks, entry)
        # Re-importing the same Spotify playlist refreshes its local copy. What the user added to the
        # copy stays (at the end); a song they took out of it comes back only on an import by hand.
        local_id = self.matcher.cache["playlists"].get(sel["id"])
        existing = self.library.playlist(local_id) if local_id else None
        if existing is None:
            local_id = self.library.create_playlist(name, "Imported from Spotify")["id"]
            self.matcher.cache["playlists"][sel["id"]] = local_id
            self.library.set_tracks(local_id, matched)
        elif entry["errors"]:
            # Some songs could not be checked (network): replacing would drop
            # them, and anything added by hand, without a word. Keep the old
            # copy and only add what is new (D10).
            have = {t.get("id") for t in (existing.get("tracks") or [])}
            self.library.add_tracks(local_id, [t for t in matched if t.get("id") not in have])
        else:
            now = [t for t in (existing.get("tracks") or []) if isinstance(t, dict)]
            last = self.matcher.cache.get("synced", {}).get(sel["id"])
            ids = {t.get("id") for t in matched}
            wanted = matched
            if isinstance(last, dict) and isinstance(last.get("ids"), list):
                before = set(last["ids"])
                if self.sync:
                    have = {t.get("id") for t in now}
                    wanted = [t for t in matched if t.get("id") in have or t.get("id") not in before]
            elif self.sync:
                before = set()      # imported by an older version: nothing says what was added by hand, keep it all
            else:
                before = {t.get("id") for t in now}     # …and by hand the copy is replaced, as it always was
            mine = [t for t in now if t.get("id") not in before and t.get("id") not in ids]
            entry["kept_added_by_hand"] = len(mine)
            self.library.set_tracks(local_id, wanted + mine)
        if not entry["errors"]:
            self.matcher.cache.setdefault("synced", {})[sel["id"]] = {"snapshot": sel.get("snapshot") or "",
                                                       "ids": [t.get("id") for t in matched]}
        self.matcher.save()
        entry["imported"] = len(matched)

    def _import_liked(self) -> None:
        entry = self._entry("liked", "Liked Songs")
        self.progress(_t("Reading Liked Songs from Spotify…"))
        matched = self._match_tracks(_t("Liked Songs"), self.source.liked_tracks(), entry)
        # Spotify lists newest first; add oldest first so the order is kept.
        added = self.library.add("tracks", list(reversed(matched)))
        entry["imported"] = len(matched)
        # Several Spotify songs (album + single, remasters...) can match the same YouTube video, and
        # songs already liked here are not added twice: say how many really were new.
        entry["added_new"] = added
        entry["merged_or_already_there"] = len(matched) - added

    def _import_named(self, kind: str) -> None:
        label = _t("Saved Albums") if kind == "album" else _t("Followed Artists")
        entry = self._entry(kind + "s", label)
        self.progress(_t("Reading {} from Spotify…", label))
        srcs = self.source.saved_albums() if kind == "album" else self.source.followed_artists()
        found = []
        for i, src in enumerate(srcs, 1):
            self._check_cancel()
            self.progress(_t("Importing '{}' {}/{}…", section_label(entry), i, len(srcs)))
            try:
                res = self.matcher.match_named(kind, src)
                self._consecutive_errors = 0
            except ConnectionError:
                self.summary["errors"] += 1
                entry["errors"].append({"name": src.get("name")})
                self._consecutive_errors += 1
                if self._consecutive_errors >= self.MAX_CONSECUTIVE_ERRORS:
                    self.aborted = _t("network problem; run the import again to resume")
                    raise ImportCancelled()
                continue
            self.summary[res["status"]] += 1
            if res["status"] == "not_found" or not res.get("item"):
                entry["not_found"].append({"name": src.get("name"), "artists": src.get("artists", [])})
                continue
            if res["status"] == "doubtful":
                entry["doubtful"].append({"name": src.get("name"), "matched": res["item"].get("name"),
                                          "score": res.get("score")})
            found.append(res["item"])
        self.matcher.save()
        self.library.add("albums" if kind == "album" else "artists", list(reversed(found)))
        entry["imported"] = len(found)

    def _entry(self, kind: str, name: str) -> dict:
        e = {"kind": kind, "name": name, "imported": 0, "doubtful": [], "not_found": [], "errors": []}
        self.items.append(e)
        return e

    def run(self, selection: List[dict]) -> dict:
        try:
            for sel in selection:
                self._check_cancel()
                k = sel.get("kind")
                n_items = len(self.items)
                try:
                    if k == "playlist":
                        self._import_playlist(sel)
                    elif k == "liked":
                        self._import_liked()
                    elif k == "albums":
                        self._import_named("album")
                    elif k == "artists":
                        self._import_named("artist")
                except ImportCancelled:
                    raise
                except Exception as exc:
                    # One unreadable playlist (403 on a followed one, 5xx) must not
                    # throw away the rest of the selection (F3A-3).
                    logger.warning("Spotify import: %s %r failed: %s", k, sel.get("name"), exc)
                    self.summary["errors"] += 1
                    entry = (self.items[-1] if len(self.items) > n_items
                             else self._entry(str(k), sel.get("name") or str(k)))
                    entry["failed"] = _safe_reason(exc)
        except ImportCancelled:
            self.cancelled = not self.aborted
        finally:
            self.matcher.save()
            self.write_report()
        return self.result()

    def result(self) -> dict:
        return {"summary": dict(self.summary), "cancelled": self.cancelled, "aborted": self.aborted,
                "report": self.report_path if self.report_written else None, "items": self.items}

    def write_report(self) -> None:
        data = {"finished_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                "provider": getattr(self.provider, "name", "?"),
                "cancelled": self.cancelled, "aborted": self.aborted,
                "summary": self.summary, "items": self.items,
                "note": "Read-only import from Spotify. 'doubtful' entries were imported and are "
                        "marked '(? check match)'; 'not_found' were not imported."}
        try:
            atomic_write_json(self.report_path, data, indent=1)
            self.report_written = True
        except Exception:
            self.report_written = False
            logger.exception("could not write the import report")


def _safe_reason(exc: BaseException) -> str:
    """Why an item failed, fit for a report the user may paste somewhere: no URLs with their query
    (ids, tokens, a Subsonic password hash) nor object addresses."""
    import re
    text = re.sub(r"\bhttps?://\S+", "<url>", str(exc))
    text = re.sub(r"\burl: \S+", "url: <…>", text)
    text = re.sub(r"(?i)\b(bearer|token|secret|password|key|sig|salt|[tsup])=\S+", r"\1=<…>", text)
    text = re.sub(r"<[\w.]+ object at 0x[0-9a-f]+>", "<…>", text)
    text = " ".join(text.split())[:300]
    return type(exc).__name__ + (f": {text}" if text else "")


def _describe(src: dict) -> dict:
    return {"spotify_id": src.get("id"), "name": src.get("name"),
            "artists": src.get("artists", []), "album": src.get("album"),
            "duration_ms": src.get("duration_ms")}


def _describe_target(t: dict) -> dict:
    return {"id": t.get("id"), "name": t.get("name"),
            "artists": [a.get("name") for a in t.get("artists") or [] if a]}
