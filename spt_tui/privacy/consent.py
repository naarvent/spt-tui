"""Third-party tools the user turns on themselves, and takes responsibility for (2026-12-02).

spt-tui does not ship these tools in its installers and never uses them on its own: each one is
used only after the user accepted, once, a card (``app/consent_card.py``) that says what the tool
is, that neither spt-tui nor the service behind it endorses it, and that following the service's
terms and the law is the user's responsibility. spt-tui works without any of them (Spotify through
the official Web API, Subsonic / Navidrome, local files).

Stored in ``spt_config.json``: ``"consent": {"<key>": {"v": TERMS_VERSION, "at": "YYYY-MM-DD"}}``.
A new ``TERMS_VERSION`` asks again. ``SPT_CONSENT=all`` or ``SPT_CONSENT=key1,key2`` in the
environment counts as accepted (headless runs, the test suites)."""
from __future__ import annotations

import os
import time
from typing import Any, Dict, List, Optional

from .. import config
from ..config import logger
from ..i18n import t as _t

TERMS_VERSION = 1
ENV = "SPT_CONSENT"

YTMUSIC = "ytmusic"
YOUTUBE_DOWNLOADS = "youtube_downloads"
LIBRESPOT = "librespot"
LASTFM_RADIO = "lastfm_radio"
YOUTUBE_TO_SERVER = "youtube_to_server"
YOUTUBE_COOKIES = "youtube_cookies"
EXPORTIFY = "exportify"
SOLOIST = "soloist"
SPOTIFY_TERMS = "spotify_terms"     # Developer Terms V.11 / V.12: end-user agreement and privacy policy

_RESPONSIBLE = ("[b]You are responsible[/b] for using it and for following the service's terms and the law "
                "where you live. spt-tui's authors do not provide or endorse this tool and accept no "
                "responsibility for how it is used.")

# key -> (card title, what the tool is, what to keep in mind). Plain English; translated with _t.
# Optional: "details" (a list of points, shown one per line) and "accept" (the accept button's text).
COMPONENTS: Dict[str, Dict[str, Any]] = {
    YTMUSIC: {
        "title": "Turn on YouTube Music?",
        "name": "YouTube Music (ytmusicapi, yt-dlp)",
        "what": ("Searching and playing YouTube Music uses two third-party tools that spt-tui does not include: "
                 "ytmusicapi, an unofficial client of YouTube Music's private API, and yt-dlp, which fetches "
                 "the audio stream. Neither is made, endorsed or allowed by Google or YouTube."),
        "terms": ("YouTube's Terms of Service may not allow using YouTube this way."),
    },
    YOUTUBE_DOWNLOADS: {
        "title": "Save audio from YouTube?",
        "name": "Downloads from YouTube (yt-dlp)",
        "what": ("Offline copies of YouTube Music songs and «Send to Navidrome» from YouTube save the audio "
                 "to disk with yt-dlp, a third-party tool that spt-tui does not include."),
        "terms": ("YouTube's Terms of Service only allow downloading where YouTube offers it, and copyright "
                  "applies to what you save: keep only what you have the right to keep."),
    },
    YOUTUBE_TO_SERVER: {
        "title": "Copy songs from YouTube to your server?",
        "name": "Send to Navidrome from YouTube (yt-dlp)",
        "what": ("Importing a playlist, your likes, albums or artists into Navidrome finds each song on YouTube "
                 "Music, saves its audio with yt-dlp and uploads it to your server: it makes lasting copies of "
                 "many songs at once. Uploading your own downloads or your own music folder does not need this."),
        "terms": ("YouTube's Terms of Service do not allow it except where YouTube offers downloads, and copyright "
                  "applies to every copy: copy only what you have the right to keep, and keep the server private."),
    },
    # 2026-12-03 (spt_tui/youtube/ytdlp_opts.py): off by default; the card lists every consequence and the
    # setting also needs a browser or a cookies.txt chosen in Settings › Third-party tools.
    YOUTUBE_COOKIES: {
        "title": "Use your browser's cookies for YouTube?",
        "name": "Browser cookies for YouTube (yt-dlp)",
        "what": ("When a song asks to sign in (age-restricted or sign-in only), yt-dlp tries once more with your "
                 "real YouTube / Google session: it reads the cookies of the browser you choose (or of the "
                 "cookies.txt file you give) at that moment. Cookies are used only on that retry, never on "
                 "normal plays or downloads."),
        "details": (
            "Access: to get YouTube's cookies, yt-dlp opens your browser's cookie store, which also holds the "
            "sessions of every other site you are signed in to. Only YouTube's and Google's are used.",
            "Your account: YouTube / Google may limit, ask to verify or block accounts that download with "
            "automated tools. Doing it is at your own risk; a secondary account is recommended.",
            "Privacy: cookies give access to your account. spt-tui never saves, copies or logs them and never "
            "sends them to any spt-tui service; only the browser and profile you chose (its folder) or the "
            "path of your cookies.txt is kept in the settings (yt-dlp may refresh the cookies inside that cookies.txt).",
            "Some browsers encrypt their cookies (Chrome, Chromium, Edge, Brave, Opera, Vivaldi…): reading "
            "them may ask for your system keyring or password.",
            "It may stop working at any time, whenever YouTube changes.",
            "You can turn it off at any time in Settings › Third-party tools.",
        ),
        "terms": ("YouTube's Terms of Service do not allow downloading with automated tools; using your "
                  "account for it can get that account limited or closed."),
        "accept": "I understand the risks: use my cookies",
    },
    LIBRESPOT: {
        "title": "Turn on the local Spotify player?",
        "name": "librespot (local Spotify Connect device)",
        "what": ("Playing Spotify inside spt-tui uses librespot, an open-source, unofficial Spotify Connect "
                 "client that spt-tui does not include. It is not made or endorsed by Spotify and it signs "
                 "in with its own client, not your developer app."),
        "terms": ("Spotify's terms may not allow third-party players. Without it, spt-tui still controls "
                  "Spotify's own apps (phone, computer, speakers) through the official Web API."),
    },
    SOLOIST: {
        "title": "Turn on Spotify Soloist?",
        "name": "Spotify Soloist (Spotify's own player)",
        "what": ("Soloist is Spotify's headless player. spt-tui does not include it: you get it from Spotify and use "
                 "your own Soloist API key. The account that makes the key needs Premium, and each version stops "
                 "working after 90 days."),
        "terms": ("Using it means accepting Spotify's Terms and Conditions of Use. Do not share your key or the "
                  "program."),
        "accept": "I accept",
    },
    LASTFM_RADIO: {
        "title": "Use Last.fm for the Spotify radio?",
        "name": "Last.fm similar songs for the Spotify radio",
        "what": ("When Spotify gives no recommendations, the Spotify radio can ask Last.fm for similar songs "
                 "(names only, with your own Last.fm API key) and play each one from Spotify. Without it, the "
                 "radio uses Spotify's own data only (same artists, their albums and genres)."),
        "terms": ("Spotify's Developer Policy does not allow combining Spotify with content from another "
                  "service (III.5); using Last.fm's suggestions may count as that. Last.fm's API terms apply too."),
    },
    EXPORTIFY: {
        "title": "Import with Exportify?",
        "name": "Exportify (exportify.app)",
        "what": ("Exportify is a free web page made by someone else (open source, by watsonbox). spt-tui opens it in "
                 "your browser; you sign in to Spotify there, it reads your playlists and saves them as a file. "
                 "spt-tui then only reads that file from your Downloads folder: it sends nothing to either of them."),
        "terms": ("You give Exportify, not spt-tui, permission to read your Spotify playlists; you can take it back at "
                  "spotify.com › Account › Manage apps. Import only your own playlists."),
    },
}


# Cards that are not third-party tools: never listed in Settings › Third-party tools.
NOTICES: Dict[str, Dict[str, Any]] = {
    SPOTIFY_TERMS: {
        "title": 'Before you connect Spotify',
        "name": 'Terms of use and privacy',
        "what": 'spt-tui is not made or endorsed by Spotify. It uses your own Spotify developer app and keeps everything on your computer.',
        "details": ('Terms: no warranties from Spotify; do not reverse-engineer it or copy (rip) its audio.',
                    'Privacy: your sign-in, temporary caches and listening history stay here. Settings › Privacy › Disconnect Spotify deletes them.'),
        "terms": 'Read both before accepting: github.com/naarvent/spt-tui (TERMS.md and PRIVACY.md).',
        "step": 'Spotify · terms of use',
        "help": 'Without accepting, spt-tui still works with your other sources.',
        "accept": 'I accept',
        "responsible": "",
    },
}


class ConsentRequired(RuntimeError):
    """A third-party tool was about to be used without the user's acceptance."""

    def __init__(self, key: str):
        self.key = key
        name = COMPONENTS.get(key, {}).get("name", key)
        super().__init__(_t("{} is off: turn it on and accept its notice first.", _t(name)))


def _env_keys() -> List[str]:
    raw = (os.environ.get(ENV) or "").strip().lower()
    return [k.strip() for k in raw.split(",") if k.strip()]


def _store() -> dict:
    cfg = config.LOCAL_CFG if isinstance(config.LOCAL_CFG, dict) else {}
    raw = cfg.get("consent")
    return raw if isinstance(raw, dict) else {}


def accepted(key: str) -> bool:
    """True when ``key`` was accepted (this version of the notice) or ``SPT_CONSENT`` allows it."""
    env = _env_keys()
    if "all" in env or key in env:
        return True
    e = _store().get(key)
    try:
        return isinstance(e, dict) and int(e.get("v") or 0) >= TERMS_VERSION
    except (TypeError, ValueError):
        return False


def accept(key: str) -> bool:
    """Record the acceptance of ``key``. True if it reached spt_config.json."""
    if key not in COMPONENTS and key not in NOTICES:
        raise KeyError(key)
    if not isinstance(config.LOCAL_CFG, dict):
        config.LOCAL_CFG = {}
    store = dict(_store())
    store[key] = {"v": TERMS_VERSION, "at": time.strftime("%Y-%m-%d")}
    config.LOCAL_CFG["consent"] = store
    logger.info("consent: %s accepted (notice v%d)", key, TERMS_VERSION)
    return bool(config.save_local_config(config.LOCAL_CFG))


def revoke(key: str) -> bool:
    """Forget the acceptance of ``key`` (the tool stays off until accepted again)."""
    if not isinstance(config.LOCAL_CFG, dict):
        return False
    store = dict(_store())
    if store.pop(key, None) is None:
        return True
    config.LOCAL_CFG["consent"] = store
    logger.info("consent: %s revoked", key)
    return bool(config.save_local_config(config.LOCAL_CFG))


def require(key: str) -> None:
    """Raise :class:`ConsentRequired` unless ``key`` was accepted (the last line of defence:
    the UI asks before it gets here)."""
    if not accepted(key):
        raise ConsentRequired(key)


def accepted_list() -> List[str]:
    return [k for k in COMPONENTS if accepted(k)]


def notice(key: str) -> Optional[Dict[str, Any]]:
    """The card's texts for ``key``, translated: ``{"title", "name", "what", "terms", "responsible",
    "details" (list, maybe empty), "accept" (button text)}``."""
    c = COMPONENTS.get(key) or NOTICES.get(key)
    if not c:
        return None
    return {"title": _t(c["title"]), "name": _t(c["name"]), "what": _t(c["what"]),
            "terms": _t(c["terms"]), "responsible": (_t(c.get("responsible", _RESPONSIBLE)) if c.get("responsible", _RESPONSIBLE) else ""),
            "step": c.get("step") or "", "help": c.get("help") or "",
            "details": [_t(d) for d in c.get("details") or ()],
            "accept": _t(c.get("accept") or "I accept and take responsibility")}
