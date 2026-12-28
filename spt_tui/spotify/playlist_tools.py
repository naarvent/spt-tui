"""Check a playlist of the user's own: repeated and unavailable songs, and remove the repeats."""
from __future__ import annotations

from typing import List, Optional, Tuple

from ..config import logger


def entries(provider, playlist_id: str) -> List[dict]:
    """``[{"uri", "name", "playable"}]`` in playlist order (a song Spotify no longer has: uri "")."""
    out, offset = [], 0
    while True:
        page = provider.playlist_items(playlist_id, limit=100, offset=offset,
                                       fields="items(item(uri,name,is_playable),track(uri,name,is_playable)),next") or {}
        items = page.get("items") or []
        for it in items:
            t = (it or {}).get("item") or (it or {}).get("track") or {}
            out.append({"uri": str(t.get("uri") or ""), "name": str(t.get("name") or ""),
                        "playable": bool(t) and t.get("is_playable") is not False})
        offset += len(items)
        if not items or not page.get("next"):
            return out


def mark_unavailable(provider, playlist_id: str, rows: List[dict]) -> None:
    """Ask which entries cannot be played here; without an answer they stay as they were."""
    ask = getattr(provider, "playlist_playable", None)
    if not callable(ask):
        return
    try:
        flags = ask(playlist_id)
    except Exception:
        logger.warning("playlist check: could not ask what is playable", exc_info=True)
        return
    if len(flags) == len(rows):             # edited between the two reads: do not guess
        for row, flag in zip(rows, flags):
            if flag is False:
                row["playable"] = False


def check(rows: List[dict]) -> Tuple[List[str], int]:
    """(uris that appear more than once, how many entries are unavailable). Local files are left
    alone: the Web API cannot add them back."""
    seen, dups = set(), {}
    for r in rows:
        uri = r["uri"]
        if not uri or uri.startswith("spotify:local:"):
            continue
        if uri in seen:
            dups[uri] = True
        seen.add(uri)
    return list(dups), sum(1 for r in rows if not r["playable"])


def remove_duplicates(provider, playlist_id: str, taken: Optional[list] = None) -> int:
    """Keep the first of each repeated song, where it was. The Web API removes every copy of a
    song at once, so each is removed and put back. Returns how many entries went away; ``taken``
    gets their ``(uri, position before)``, to undo it."""
    rows = entries(provider, playlist_id)
    dups, _missing = check(rows)
    if not dups:
        return 0
    final, seen = [], set()                 # what the playlist must look like afterwards
    extra = []
    for i, r in enumerate(rows):
        if r["uri"] in dups and r["uri"] in seen:
            extra.append((r["uri"], i))
            continue
        seen.add(r["uri"])
        final.append(r["uri"])
    sp = provider.ensure()
    gone = len(rows) - len(final)
    removed, error = [], None
    try:
        for start in range(0, len(dups), 100):
            sp.playlist_remove_all_occurrences_of_items(playlist_id, dups[start:start + 100])
            removed += dups[start:start + 100]
    except Exception as exc:
        if not removed:
            raise
        error = exc                         # put back what was already removed, then report it
    failed = []
    for uri in sorted(removed, key=final.index):    # ascending: each lands where it was
        for _attempt in (1, 2, 3):
            try:
                # the songs that could not be put back are not there to count
                sp.playlist_add_items(playlist_id, [uri], position=final.index(uri) - len(failed))
                break
            except Exception:
                logger.warning("duplicates: could not put a song back", exc_info=True)
        else:
            failed.append(uri)
    if failed:
        raise RuntimeError(f"{len(failed)} songs could not be put back; the playlist was exported first")
    if error is not None:
        raise error
    if taken is not None:
        taken.extend(extra)
    return gone
