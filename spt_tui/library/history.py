"""Local listening history and statistics. Nothing leaves the computer.

Every track that counts as a listen (same rule as scrobbling: half of it, or
four minutes) is appended to ``history.jsonl`` in the data folder, one JSON
object per line, whichever provider played it. ``stats`` turns a period of it
into the numbers the Stats view shows.

``HistorySink`` has the ``submit`` interface the ``Scrobbler`` drives, so the
history is fed by one more ``Scrobbler`` (see app/session_view.py).
"""

from __future__ import annotations

import json
import os
import threading
import time
from datetime import date, timedelta
from collections import Counter
from typing import Dict, Iterable, List, Optional, Tuple

from .. import config
from ..config import logger

HISTORY_FILE = "history.jsonl"
PERIODS = (("week", "Last 7 days", 7), ("month", "Last 30 days", 30),
           ("year", "Last 365 days", 365), ("all", "All time", None))


def enabled(cfg: Optional[dict] = None) -> bool:
    if cfg is None:
        cfg = config.LOCAL_CFG if isinstance(config.LOCAL_CFG, dict) else {}
    return cfg.get("history", True) is not False


def record_for(track: dict, provider_name: str = "") -> Optional[dict]:
    """The line kept for ``track`` (``meta_fn`` of the history Scrobbler)."""
    if not isinstance(track, dict):
        return None
    title = str(track.get("name") or "").strip()
    artists = [str(a.get("name")).strip() for a in (track.get("artists") or [])
               if isinstance(a, dict) and a.get("name")]
    if not title:
        return None
    alb = track.get("album") if isinstance(track.get("album"), dict) else {}
    return {"provider": provider_name, "id": track.get("id"), "uri": track.get("uri"),
            "name": title, "artists": artists, "album": str(alb.get("name") or ""),
            "duration_ms": int(track.get("duration_ms") or 0)}


def _clean_labels(e: dict) -> dict:
    """``artists`` a list of names (a text "Abba" was counted letter by letter,
    a number broke the stats), ``name`` / ``album`` text (F3B-6)."""
    arts = e.get("artists")
    if isinstance(arts, str):
        arts = [arts]
    elif not isinstance(arts, list):
        arts = []
    clean = [a if isinstance(a, str) else str(a.get("name") or "") if isinstance(a, dict) else "" for a in arts]
    out = dict(e, artists=[a for a in clean if a])
    for k in ("name", "album"):
        if k in out and not isinstance(out[k], str):
            out[k] = "" if out[k] is None else str(out[k])
    return out


def _num(v) -> Optional[float]:
    """A finite number from a history field, 0 for empty, None if it is not one."""
    if v is None or v == "":
        return 0.0
    if isinstance(v, bool):
        return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if f == f and f not in (float("inf"), float("-inf")) else None


class HistoryStore:
    def __init__(self, path: Optional[str] = None):
        self.path = path or os.path.join(config.CACHE_DIR, HISTORY_FILE)
        self._lock = threading.Lock()

    def append(self, entries: Iterable[dict]) -> int:
        lines = [json.dumps(e, ensure_ascii=False) for e in entries if isinstance(e, dict)]
        if not lines:
            return 0
        with self._lock:
            # D6: a crash mid-write leaves a last line without "\n"; appending
            # straight after it glued the new entry to it and both were lost.
            torn = False
            try:
                with open(self.path, "rb") as rf:
                    rf.seek(0, os.SEEK_END)
                    if rf.tell():
                        rf.seek(-1, os.SEEK_END)
                        torn = rf.read(1) != b"\n"
            except FileNotFoundError:
                pass
            with open(self.path, "a", encoding="utf-8") as f:
                f.write(("\n" if torn else "") + "\n".join(lines) + "\n")
        return len(lines)

    def entries(self, since: Optional[float] = None) -> List[dict]:
        out: List[dict] = []
        try:
            # errors="replace": a crash in the middle of a multi-byte character (ñ, 日本)
            # left bytes that are not UTF-8; decoding raised out of the loop and the
            # whole history (Listening Stats) was unreadable from then on.
            with self._lock, open(self.path, "r", encoding="utf-8", errors="replace") as f:
                for line in f:
                    try:
                        e = json.loads(line)
                    except ValueError:
                        continue          # a torn last line (crash mid-write): skip it
                    if not isinstance(e, dict):
                        continue
                    # One hand-edited / foreign line with a text ts or length must
                    # not break every period of the stats (A-2): skip or zero it.
                    ts = _num(e.get("ts"))
                    if ts is None or not 0 <= ts < 4e9:
                        continue          # 1e30 broke time.localtime in every period (F3B-6)
                    if _num(e.get("duration_ms")) is None:
                        e = dict(e, duration_ms=0)
                    e = _clean_labels(e)
                    if since is None or ts >= since:
                        out.append(e)
        except FileNotFoundError:
            pass
        except OSError:
            logger.exception("history: could not read %s", self.path)
        return out

    def clear(self) -> None:
        with self._lock:
            try:
                os.remove(self.path)
            except FileNotFoundError:
                pass


class HistorySink:
    """Scrobbler client that writes to the local history instead of a service."""

    def __init__(self, store: Optional[HistoryStore] = None):
        self.store = store or HistoryStore()

    def validate(self) -> Tuple[bool, str]:
        return True, "local"

    def submit(self, listen_type: str, payload: List[dict]) -> None:
        if listen_type == "playing_now":
            return
        try:
            self.store.append({"ts": int(p.get("listened_at") or time.time()),
                               **(p.get("track_metadata") or {})} for p in payload)
        except OSError as exc:
            # A missing / read-only folder or a full disk: the Scrobbler keeps the
            # listen in its queue and retries, instead of losing it (F3B-4).
            from ..integrations.scrobble import ScrobbleError
            raise ScrobbleError(str(exc), retry=True) from exc


def _top(counter: Counter, labels: Dict[str, dict], limit: int,
         ms: Optional[Counter] = None) -> List[dict]:
    return [{**labels[k], "plays": n, "ms": int((ms or {}).get(k, 0))}
            for k, n in counter.most_common(limit)]


def _streaks(day_keys, now: float) -> tuple:
    """``(current, best)`` runs of consecutive days with music. The current one
    still counts when today has nothing yet but yesterday had."""
    ords = set()
    for d in day_keys:
        try:
            ords.add(date.fromisoformat(d).toordinal())
        except ValueError:
            continue
    if not ords:
        return 0, 0
    best = run = 0
    prev = None
    for o in sorted(ords):
        run = run + 1 if prev is not None and o == prev + 1 else 1
        best = max(best, run)
        prev = o
    today = date.fromtimestamp(now).toordinal()
    cur, o = 0, today if today in ords else today - 1
    while o in ords:
        cur += 1
        o -= 1
    return cur, best


# A song with no artist. The label stays in English in the data (the view
# translates it, flagged by ``*_unknown``); the key cannot be a real name.
UNKNOWN_ARTIST = "Unknown artist"
_UNKNOWN_KEY = "\x00unknown-artist"


def stats(entries: List[dict], *, limit: int = 15, now: Optional[float] = None) -> dict:
    """Totals and tops for ``entries`` (already limited to a period)."""
    now = time.time() if now is None else now
    tracks, artists, albums, providers = Counter(), Counter(), Counter(), Counter()
    t_lab: Dict[str, dict] = {}
    a_lab: Dict[str, dict] = {}
    al_lab: Dict[str, dict] = {}
    days: Counter = Counter()
    hours: Counter = Counter()
    weekdays: Counter = Counter()
    t_ms, a_ms, al_ms = Counter(), Counter(), Counter()
    total_ms = 0
    for e in entries:
        names = [str(a) for a in (e.get("artists") or []) if a]
        # No artist: a key no real artist can have (a band called "Unknown
        # artist" stays apart) and a flag, so the view translates the label
        # when it paints it (F3B-22).
        unknown = not names
        main = names[0] if names else UNKNOWN_ARTIST
        main_key = _UNKNOWN_KEY if unknown else main.casefold()
        name = str(e.get("name") or "")
        tk = f"{name.casefold()}\x1f{main_key}"
        dur = int(_num(e.get("duration_ms")) or 0)
        tracks[tk] += 1
        t_ms[tk] += dur
        t_lab.setdefault(tk, {"name": name, "artist": ", ".join(names) or main,
                              "artist_unknown": unknown,
                              "uri": e.get("uri"), "id": e.get("id"),
                              "provider": e.get("provider")})
        for a in names or [main]:
            key = _UNKNOWN_KEY if unknown else a.casefold()
            artists[key] += 1
            a_ms[key] += dur
            a_lab.setdefault(key, {"name": a, "name_unknown": unknown})
        if e.get("album"):
            ak = f"{str(e['album']).casefold()}\x1f{main_key}"
            albums[ak] += 1
            al_ms[ak] += dur
            al_lab.setdefault(ak, {"name": str(e["album"]), "artist": main,
                                   "artist_unknown": unknown})
        providers[str(e.get("provider") or "?")] += 1
        total_ms += dur
        ts = _num(e.get("ts")) or 0
        if ts:
            lt = time.localtime(ts)
            days[time.strftime("%Y-%m-%d", lt)] += 1
            hours[lt.tm_hour] += 1
            weekdays[lt.tm_wday] += 1
    # The last 14 days, oldest first, including the empty ones.
    recent_days = []
    # Calendar days, not ``now - n*86400``: across a DST change that lands
    # an hour off and, near midnight, repeats one day and skips another.
    today = date.fromtimestamp(now)
    for back in range(13, -1, -1):
        d = (today - timedelta(days=back)).isoformat()
        recent_days.append((d, days.get(d, 0)))
    streak, best_streak = _streaks(days, now)
    return {"plays": len(entries), "total_ms": total_ms,
            "unique_tracks": len(tracks), "unique_artists": len(artists),
            "top_tracks": _top(tracks, t_lab, limit, t_ms),
            "top_artists": _top(artists, a_lab, limit, a_ms),
            "top_albums": _top(albums, al_lab, limit, al_ms),
            "weekdays": [weekdays.get(d, 0) for d in range(7)],     # Monday first
            "streak": streak, "best_streak": best_streak,
            "providers": providers.most_common(), "days": recent_days,
            "hours": [hours.get(h, 0) for h in range(24)],
            "active_days": len(days)}


def period_stats(period: str = "week", *, store: Optional[HistoryStore] = None,
                 limit: int = 15, now: Optional[float] = None) -> dict:
    now = time.time() if now is None else now
    days = {k: d for k, _label, d in PERIODS}.get(period, 7)
    since = None if days is None else now - days * 86400
    out = stats((store or HistoryStore()).entries(since), limit=limit, now=now)
    out["period"] = period
    return out
