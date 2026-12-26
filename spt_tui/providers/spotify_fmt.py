"""Spotify-shaped formatting helpers without importing spotipy (P3, 2026-11-26).

The UI formats durations / dates and unwraps playlist entries for every
provider. These used to be static methods of ``SpotifyProvider`` only, so
importing the UI pulled in spotipy (and redis through it: ~27 ms and a few MB)
even when Spotify was never used. ``SpotifyProvider`` keeps the same static
methods (they point here), so old callers still work.
"""

from __future__ import annotations

from typing import Optional


def fmt_duration(ms: int) -> str:
    s = int(round((ms or 0) / 1000))
    m, s = divmod(s, 60)
    h, m = divmod(m, 60)
    return f"{h:d}:{m:02d}:{s:02d}" if h else f"{m:d}:{s:02d}"


def fmt_date(iso_str: Optional[str]) -> str:
    return iso_str[:10] if iso_str else ""


def playlist_entry_track(entry):
    """Return the track/episode dict of one playlist-items entry.

    Spotify's February 2026 API change renamed the per-entry wrapper from
    `track` to `item` (and deprecated `track`). Accept both so the app works
    against either shape."""
    if not isinstance(entry, dict):
        return {}
    return entry.get("item") or entry.get("track") or {}


class SpotifyFmt:
    """Namespace used by the UI modules (``SpotifyFmt.fmt_duration(...)``)."""
    fmt_duration = staticmethod(fmt_duration)
    fmt_date = staticmethod(fmt_date)
    playlist_entry_track = staticmethod(playlist_entry_track)
