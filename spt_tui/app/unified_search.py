"""Search every provider at once ("unified search").

``* query`` in the search box (or every search, with Settings > Search > "Search
every provider") asks each usable provider for SONGS in parallel and lists them
in one table with a Source column: the active provider first, then the others.
Enter on a song of the active provider plays it as usual; on a song of another
provider the app switches to that provider and plays it there.

The other providers are created once (``providers.create_named``) and kept for
the next searches; they are closed with the app. A provider that fails or is too
slow is left out and named in the title.

Spotify is never part of it (2026-12-02): Spotify's Developer Policy (III.5) does not allow
a Spotify app integrated with other services' content, so its songs are not listed next to
YouTube Music's or a server's. A normal search (no ``*``) with Spotify active searches Spotify.
"""

from __future__ import annotations

import threading
import time
from concurrent.futures import ThreadPoolExecutor, wait as _wait
from typing import Dict, List, Optional

from ..ui.keymap import esc as rich_escape  # Textual-safe: escapes every "[" (A5/C5)

from .. import config, providers
from ..library import playlist_io as pio
from ..config import logger
from ..i18n import t as _t

PREFIX = "*"
# Providers whose terms keep their catalogue out of a mixed list (Spotify Developer Policy III.5).
SEPARATE = ("spotify",)
TIMEOUT_S = 12.0
PER_PROVIDER = 12


_UNIFIED_LOCK = threading.Lock()     # the * search providers cache (B10)
_CREATE_LOCKS: Dict[str, threading.Lock] = {}   # one creation at a time per provider name

class UnifiedSearchMixin:
    def _search_all_default(self) -> bool:
        cfg = config.LOCAL_CFG if isinstance(config.LOCAL_CFG, dict) else {}
        return bool(cfg.get("search_all", False))

    def _unified_query(self, raw: str) -> Optional[str]:
        """The query to search everywhere, or None for a normal search."""
        raw = (raw or "").strip()
        if raw.startswith(PREFIX):
            q = raw[len(PREFIX):].strip()
            return q or None
        # With Spotify active the setting does not apply: Spotify is never part of the mixed list, so
        # a plain search would have had no way to reach it.
        if getattr(getattr(self, "spotify", None), "name", None) in SEPARATE:
            return None
        if self._search_all_default() and raw and not raw.startswith("/"):
            return raw
        return None

    def _unified_get(self, name: str):
        """The cached provider ``name``, created on first use; None if it is not
        usable. The global lock is only held to read / write the cache: the
        creation (keyring, network, mpv) runs under a lock of its own name, so a
        provider that hangs blocks neither the other ones nor the next search
        (L3-7), and two searches still create it once (B10)."""
        with _UNIFIED_LOCK:
            cache: Dict[str, object] = getattr(self, "_unified_cache", None)
            if cache is None:
                cache = self._unified_cache = {}
            prov = cache.get(name)
            if prov is not None:
                return prov
            lock = _CREATE_LOCKS.setdefault(name, threading.Lock())
        with lock:
            with _UNIFIED_LOCK:
                prov = (getattr(self, "_unified_cache", None) or {}).get(name)
            if prov is not None:
                return prov
            try:
                from ..privacy import consent
                if name == "ytmusic" and not consent.accepted(consent.YTMUSIC):
                    return None         # a third-party tool the user has not turned on
                if not providers.provider_status(name).get("usable"):
                    return None
                prov = providers.create_named(name)
            except Exception as exc:
                logger.info("unified search: %s not available (%s)", name, exc)
                return None
            with _UNIFIED_LOCK:
                cache = getattr(self, "_unified_cache", None)
                if cache is None:
                    cache = self._unified_cache = {}
                cache[name] = prov
            return prov

    def _unified_providers(self) -> List[tuple]:
        """[(name, provider)] usable now: the active one first, then the others
        (created now, see _unified_get)."""
        out = []
        for name, prov in self._unified_plan():
            prov = prov if prov is not None else self._unified_get(name)
            if prov is not None:
                out.append((name, prov))
        return out

    def _unified_plan(self) -> List[tuple]:
        """[(name, provider or None)]: the active one first, then the other names;
        None = to be created by the search task itself, under its time limit."""
        active = getattr(self, "spotify", None)
        active_name = getattr(active, "name", None)
        out = [(active_name, active)] if active is not None and active_name not in SEPARATE else []
        from ..privacy import consent
        off = () if consent.accepted(consent.YTMUSIC) else ("ytmusic",)   # not a source: nothing failed
        out += [(n, None) for n in providers.PROVIDER_NAMES if n != active_name and n not in SEPARATE + off]
        return out

    def _unified_forget(self, name: str) -> None:
        """The settings of ``name`` changed: the copy kept for searching everywhere still has the old
        address / password. The next search creates it again."""
        with _UNIFIED_LOCK:
            prov = (getattr(self, "_unified_cache", None) or {}).pop(name, None)
        if prov is not None:
            threading.Thread(target=prov.close, name="spt-unified-close", daemon=True).start()

    def _unified_close(self) -> None:
        # Bounded wait: at exit a provider still being created must not hang
        # the teardown; without the lock a worker could insert while this
        # iterated ("dictionary changed size") (B10).
        got = _UNIFIED_LOCK.acquire(timeout=2.0)
        try:
            provs = list((getattr(self, "_unified_cache", None) or {}).values())
            self._unified_cache = {}
        finally:
            if got:
                _UNIFIED_LOCK.release()
        for prov in provs:
            try:
                prov.close()
            except Exception:
                logger.debug("closing a search provider failed", exc_info=True)

    def _unified_rows(self, name: str, prov, tracks: List[dict]) -> List[dict]:
        fmt = getattr(prov, "fmt_duration", None)
        label = _t(getattr(prov, "display_name", "") or name)
        rows = []
        for t in tracks[:PER_PROVIDER]:
            if not isinstance(t, dict) or not t.get("uri"):
                continue
            alb = t.get("album") if isinstance(t.get("album"), dict) else {}
            artists = [a.get("name", "") for a in (t.get("artists") or []) if isinstance(a, dict)]
            dur = int(t.get("duration_ms") or 0)
            rows.append({"type": "track", "id": t.get("id"), "uri": t["uri"], "raw": t,
                         "title": t.get("name") or _t("(no title)"), "artist": ", ".join(a for a in artists if a),
                         "album": alb.get("name", ""),
                         "dur": fmt(dur) if callable(fmt) and dur else (f"{dur // 60000}:{dur // 1000 % 60:02d}" if dur else ""),
                         "source": label, "_provider": name})
        return rows

    def _unified_search(self, query: str, raw: str, token: int) -> None:
        """Worker thread."""
        provs = self._unified_plan()
        results: Dict[str, List[dict]] = {}
        failed: List[str] = []
        made: Dict[str, object] = {}

        def one(name, prov):
            if prov is None:
                prov = self._unified_get(name)      # inside the time limit (L3-7)
                if prov is None:
                    return name, None
                made[name] = prov
            return name, pio._SearchAdapter(prov).import_search(query, "track")

        started = time.monotonic()
        # Not "with ThreadPoolExecutor": its exit waits for EVERY provider, so a slow
        # one held the results past TIMEOUT_S. The slow ones are left running (their
        # threads end on their own) and named in the title.
        ex = ThreadPoolExecutor(max_workers=max(1, len(provs)), thread_name_prefix="spt-unified")
        try:
            futs = {ex.submit(one, n, p): (n, p) for n, p in provs}
            done, pending = _wait(futs, timeout=TIMEOUT_S)
            for f in done:
                n, p = futs[f]
                try:
                    _n, tracks = f.result()
                    if tracks is None and p is None:
                        continue                     # not usable now: not a failure
                    p = made.get(n, p)
                    results[n] = self._unified_rows(n, p, tracks or [])
                except Exception as exc:
                    logger.info("unified search on %s failed: %s", n, exc)
                    p = made.get(n, p)
                    failed.append(_t(getattr(p, "display_name", "") or n))
            for f in pending:
                n, p = futs[f]
                p = made.get(n, p)
                failed.append(_t(getattr(p, "display_name", "") or n))
        finally:
            ex.shutdown(wait=False, cancel_futures=True)
        rows = [r for n, _p in provs for r in results.get(n, [])]
        logger.info("unified search %r: %d songs from %d providers in %.1fs", query, len(rows),
                    len(results), time.monotonic() - started)

        def paint() -> None:
            # Same rules as _render_search_results: not over a newer search, not
            # after the user left Search (_clear_right resets _searching_token), and
            # marked rendered so the spinner / "taking longer" watchdog stop.
            if (getattr(self, "_last_search_worker", None) != token
                    or getattr(self, "_searching_token", None) != token):
                return
            title = _t("Everywhere: {} · {} songs", rich_escape(query), len(rows))
            title += "  " + _t("(Spotify is searched on its own: its terms keep it separate)")
            if failed:
                title += "  " + _t("(no answer: {})", ", ".join(failed))
            if not rows:
                right = self._clear_right()
                right.update(_t("[b]Nothing found anywhere for[/b] {}", rich_escape(query)))
                self._searching_token = token          # _clear_right reset it
                self._search_rendered_token = token
                return
            # As asked at submit: keys pressed meanwhile keep their focus.
            search_mark = getattr(self, "_search_mark", None)
            if callable(search_mark):
                self._view_input_mark = search_mark(token)
            self._render_search_table(title, rows, check_saved=False, layout="everywhere")
            self._right_view = ("search", raw, token, None)
            self._search_rendered_token = token
        if getattr(self, "_closing", False):
            return
        try:
            self.call_from_thread(paint)
        except Exception:
            logger.debug("unified search paint dropped", exc_info=True)

    # ------------------------------------------------------------------ #
    # Enter on a song of another provider
    # ------------------------------------------------------------------ #
    def _unified_foreign_row(self, table, row_key) -> Optional[dict]:
        if getattr(table, "id", "") != "search_table":
            return None
        try:
            idx = int(getattr(row_key, "value", row_key))
            r = (getattr(table, "_model_rows", None) or [])[idx]
        except Exception:
            return None
        name = r.get("_provider") if isinstance(r, dict) else None
        if not name or name == getattr(getattr(self, "spotify", None), "name", None):
            return None
        return r

    def _unified_row_foreign(self, r) -> bool:
        """A unified-search row of ANOTHER provider (its uri / id mean nothing to
        the active one)."""
        name = r.get("_provider") if isinstance(r, dict) else None
        return bool(name) and name != getattr(getattr(self, "spotify", None), "name", None)

    def _refuse_foreign_focused(self) -> bool:
        """Row actions other than Enter (queue, like, download, radio, add to a
        playlist) on a unified-search song of another provider: say so and refuse
        (True), instead of passing its uri to the active provider."""
        table = getattr(self, "focused", None)
        if getattr(table, "id", "") != "search_table":
            return False
        try:
            row = self._get_cursor_row(table)
            r = (getattr(table, "_model_rows", None) or [])[row]
        except Exception:
            return False
        if not self._unified_row_foreign(r):
            return False
        self._notify(_t("[b]{}[/b] is on {}: press Enter to switch to it and play it. "
                        "Other actions need that provider active.",
                        rich_escape(r.get("title", "")), rich_escape(r.get("source", ""))), warn=True)
        return True

    def _unified_play_foreign(self, r: dict) -> None:
        """Switch to the song's provider, then play it (see _unified_after_switch)."""
        self._unified_pending_play = {"provider": r["_provider"], "uri": r["uri"], "title": r.get("title", "")}
        self._notify(_t("[b]{}[/b] is on {}: switching provider to play it…",
                        rich_escape(r.get("title", "")), rich_escape(r.get("source", ""))), sticky=True)
        self.switch_provider(r["_provider"])
        if not getattr(self, "_switching_provider", False):
            self._unified_pending_play = None       # refused at once (another switch, an import…)

    def _unified_after_switch(self) -> None:
        """Called once the new provider is installed (UI thread)."""
        want = getattr(self, "_unified_pending_play", None)
        self._unified_pending_play = None
        if not want or getattr(getattr(self, "spotify", None), "name", None) != want["provider"]:
            return
        prov = self.spotify

        def work():
            try:
                prov.start_playback(uris=[want["uri"]])
                self._play_context = {"name": want["title"], "source": "Search"}
            except Exception as exc:
                msg = rich_escape(str(exc) or type(exc).__name__)
                self.call_from_thread(lambda: self._notify(_t("[b]Could not play it:[/b] {}", msg), warn=True))
        threading.Thread(target=work, name="spt-unified-play", daemon=True).start()
