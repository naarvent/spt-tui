"""Why a yt-dlp download failed, in a few plain groups (2026-11-26).

yt-dlp raises one generic ``DownloadError`` whatever went wrong; only its message tells
«video unavailable» from «blocked in your country», «rate limited» or «format not available».
The Navidrome import used to keep just the class name, so 565 failures looked all the same.
``classify`` turns the message into a short code (``unavailable``, ``private``, ``age``,
``region``, ``members``, ``login``, ``js_runtime``, ``forbidden``, ``rate_limit``, ``bot_check``, ``format``,
``network``, ``other``), and
``clean_detail`` gives a one-line, ANSI-free, length-bounded version of the message for the log
and the report (it carries a video id at most: no URLs with tokens, no paths).
"""

from __future__ import annotations

import re
from typing import Tuple

from ..i18n import t as _t

_ANSI = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")
_URL = re.compile(r"https?://\S+")
# Local paths (a «Permission denied: '/home/user/...'» would carry the user name into the log).
_PATH = re.compile(r"(?:[A-Za-z]:\\[^\s'\"]+|(?<![\w:])/(?:[\w.@+\-]+/)+[\w.@+\-]*)")

# Order matters: the first group whose pattern matches wins.
_RULES = (
    # Chrome / Edge on Windows (127+) encrypt cookies with a key yt-dlp cannot read; Chrome open locks the file.
    ("cookies", re.compile(r"failed to decrypt with dpapi|could not copy (chrome )?cookie database|"
                           r"failed to decrypt cookie|cannot decrypt v\d+ cookies", re.I)),
    # Verification 2026-11-26: «HTTP Error 503: Service Unavailable» and «ffmpeg not found» were
    # taken for removed videos by the broad «unavailable» / «not found» below.
    ("network", re.compile(r"service unavailable|bad gateway|gateway time|http error 5\d\d", re.I)),
    ("other", re.compile(r"\bff(mpeg|probe)\b|command not found|executable|no such file", re.I)),
    ("rate_limit", re.compile(r"\b429\b|too many requests|rate.?limit|try again later", re.I)),
    ("bot_check", re.compile(r"not a bot|confirm you.re not|captcha", re.I)),
    ("age", re.compile(r"confirm your age|age.restricted|inappropriate for some users", re.I)),
    # 2026-12-03: yt-dlp without a JavaScript runtime / yt-dlp-ejs says so in a warning, and the song then
    # fails with a bare «HTTP Error 403»: see spt_tui/youtube/ytdlp_opts.py and classify().
    ("js_runtime", re.compile(r"javascript runtime|yt-dlp-ejs|\bejs\b|challenge solv|n challenge", re.I)),
    ("private", re.compile(r"private video|this video is private", re.I)),
    ("members", re.compile(r"members.only|join this channel|channel.s members|premium (members|subscribers|content)|"
                         r"(youtube|music) premium|requires payment|subscribers.only", re.I)),
    ("region", re.compile(r"available in your country|blocked it in your country|geo.?restrict|your location", re.I)),
    # «Please sign in» / LOGIN_REQUIRED without an age reason (age and bot checks matched above).
    ("login", re.compile(r"sign in|signin|log in to|login.required", re.I)),
    ("forbidden", re.compile(r"http error 403|\b403\b.{0,3}forbidden", re.I)),
    ("unavailable", re.compile(r"video unavailable|unavailable|has been removed|removed by|terminated|"
                               r"no longer available|does not exist|deleted|copyright|not found|\b404\b|"
                               r"this video is not available|account associated", re.I)),
    ("format", re.compile(r"requested format|format is not available|no video formats|unable to extract|"
                          r"nsig|signature|player response|no suitable|unsupported url|without writing a file|"
                          r"not available on this app", re.I)),
    ("network", re.compile(r"timed out|timeout|connection|network|temporary failure|name or service|"
                           r"ssl|unreachable|read error|incomplete read|http error 5\d\d|\b50[0-9]\b", re.I)),
)

CODES = tuple(dict.fromkeys([code for code, _ in _RULES] + ["other"]))


def clean_detail(text, limit: int = 160) -> str:
    """One short line: no colours, no URLs, no «ERROR:» prefix, cut with «…»."""
    s = _ANSI.sub("", str(text or ""))
    s = _URL.sub("<url>", s)
    s = _PATH.sub("<path>", s)
    s = re.sub(r"^\s*(ERROR:\s*)+", "", s)
    s = " ".join(s.split())
    return s if len(s) <= limit else s[: limit - 1].rstrip() + "…"


def classify(text) -> str:
    """The reason code for a yt-dlp (or any download) error message."""
    s = _ANSI.sub("", str(text or ""))
    for code, rx in _RULES:
        if rx.search(s):
            if code == "forbidden" and _js_missing():
                return "js_runtime"     # the 403 is yt-dlp's unsolved challenge, not a ban
            return code
    return "other"


def _js_missing() -> bool:
    try:
        from .ytdlp_opts import ready
        return not ready()
    except Exception:
        return False


def reason_of(exc: BaseException) -> Tuple[str, str]:
    """``(code, detail)`` of an exception: ``exc.reason`` when the downloader already set one,
    else the classification of its message (and of the exception it was raised from)."""
    code = getattr(exc, "reason", None)
    chain = [exc, getattr(exc, "__cause__", None)]
    text = " | ".join(str(e) for e in chain if e is not None)
    detail = getattr(exc, "detail", None) or clean_detail(
        str(getattr(exc, "__cause__", None) or exc) or type(exc).__name__)
    if code not in CODES:
        code = classify(text)
        if code == "other" and not text.strip():
            detail = type(exc).__name__
    return code, detail


def provider_error(exc: BaseException):
    """The ``ProviderError`` for a failed download, carrying ``reason`` (code) and ``detail``."""
    from ..providers.base import ProviderError
    code, detail = reason_of(exc)
    err = ProviderError(_t("Download failed ({}): {}", code, detail))
    err.reason = code
    err.detail = detail
    return err


def label(code: str, n: int = 1) -> str:
    """Short human label of a code for the summary («400 unavailable, 120 blocked in your region»)."""
    return {
        "unavailable": _t("unavailable (removed or deleted)"),
        "private": _t("private"),
        "age": _t("age-restricted (browser cookies may help)"),
        "region": _t("blocked in your region"),
        "members": _t("members-only or paid"),
        "cookies": _t("the browser's cookies could not be read (Chrome and Edge on Windows lock or encrypt them; "
                      "close the browser, or use Firefox or a cookies.txt file)"),
        "login": _t("YouTube asks to sign in (browser cookies may help)"),
        "js_runtime": _t("no JavaScript runtime / yt-dlp-ejs for yt-dlp (install deno or node and yt-dlp-ejs)"),
        "forbidden": _t("refused by YouTube (HTTP 403; update yt-dlp)"),
        "rate_limit": _t("rate limited by YouTube"),
        "bot_check": _t("YouTube asked to prove you are not a bot"),
        "format": _t("no usable format (yt-dlp may be outdated)"),
        "network": _t("network error"),
        "other": _t("other error"),
        "upload": _t("upload failed"),
        "tags": _t("tags could not be written"),
    }.get(code, code)


def summarize(counts: dict, top: int = 4) -> str:
    """``{"unavailable": 400, "region": 120, ...}`` -> «400 unavailable (removed or deleted), 120 …»."""
    items = sorted(((n, c) for c, n in (counts or {}).items() if n), reverse=True)
    parts = [f"{n} {label(c)}" for n, c in items[:top]]
    rest = sum(n for n, _ in items[top:])
    if rest:
        parts.append(_t("{} other reasons", rest))
    return ", ".join(parts)
