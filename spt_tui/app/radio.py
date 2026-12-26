"""Radio / discovery (`R`): a list of tracks like the highlighted track,
artist or playlist, from the active provider's ``radio()``.

The seed comes from what has focus: a track row (any track table, search
results, the queue, the artist page), an artist row, a playlist row or the
highlighted sidebar playlist; with nothing usable focused, the track that is
playing. The result opens as a normal tracks view ("Radio: …"): Enter plays
from that row and the rest of the radio follows. It does not start playing on
its own. Providers without a radio (``can_radio`` False) get the usual
status-line notice; a provider whose radio endpoint is gone (Spotify's
recommendations for development-mode apps) explains it there too.
"""

from __future__ import annotations

import threading
from typing import Dict, List, Optional

from textual.widgets import DataTable, ListView
from ..ui.keymap import esc as rich_escape  # Textual-safe: escapes every "[" (A5/C5)

from ..config import logger
from ..providers.base import ProviderError, ProviderUnsupported, RADIO_SEEDS
from ..i18n import t as _t


class RadioMixin:
    RADIO_LIMIT = 50
    RADIO_HELP = "Radio starts from a track, an artist or a playlist."

    # ------------------------------------------------------------------ #
    # Seed
    # ------------------------------------------------------------------ #
    @staticmethod
    def _seed_name(obj: dict, fallback: str = "") -> str:
        return (obj or {}).get("name") or (obj or {}).get("title") or fallback

    def _radio_seed_from_row(self, table: DataTable) -> Optional[Dict]:
        row = self._get_cursor_row(table)
        if row is None:
            return None
        model = getattr(table, "_model_rows", None) or []
        mr = model[row] if isinstance(row, int) and 0 <= row < len(model) else {}
        mr = mr if isinstance(mr, dict) else {}
        rtype = (getattr(table, "row_to_type", {}) or {}).get(row) or mr.get("type") or "track"
        raw = (getattr(table, "row_to_obj", {}) or {}).get(row) or mr.get("raw") or {}
        raw = raw if isinstance(raw, dict) else {}
        rid = (getattr(table, "row_to_id", {}) or {}).get(row) or mr.get("id") or raw.get("id")
        if rtype == "single":
            rtype = "album"
        if not rid:
            return {"kind": rtype, "id": None}
        name = mr.get("title") or self._seed_name(raw, str(rid))
        return {"kind": rtype, "id": rid, "name": name, "raw": raw or mr}

    def _radio_seed(self) -> Optional[Dict]:
        """What `R` should start a radio from, or None (nothing usable)."""
        focused = getattr(self, "focused", None)
        if isinstance(focused, ListView) and getattr(focused, "id", "") == "pl_list" \
                and focused.index is not None:
            try:
                pdata = getattr(focused.children[focused.index], "data", {}) or {}
            except Exception:
                pdata = {}
            if pdata.get("type") == "playlist" and pdata.get("id"):
                return {"kind": "playlist", "id": pdata["id"], "name": self._seed_name(pdata, "playlist"),
                        "raw": pdata}
        if isinstance(focused, DataTable) and getattr(focused, "id", "") != "devices_table":
            seed = self._radio_seed_from_row(focused)
            if seed is not None:
                return seed
        cached = getattr(self, "_bar_last_track", None) or {}
        if cached.get("id") and (cached.get("type") or "track") == "track":
            return {"kind": "track", "id": cached["id"], "name": cached.get("name") or cached["id"],
                    "raw": cached}
        return None

    # ------------------------------------------------------------------ #
    # Action and view
    # ------------------------------------------------------------------ #
    def action_start_radio(self) -> None:
        """`R`: radio from the highlighted track / artist / playlist."""
        if not self._require_cap("can_radio"):
            return
        if getattr(self, "_refuse_foreign_focused", lambda: False)():
            return
        seed = self._radio_seed()
        if not seed or not seed.get("id") or seed.get("kind") not in RADIO_SEEDS:
            self._notify(_t("[b]{}[/b] Highlight one and press R.", _t(self.RADIO_HELP)), warn=True)
            return
        self._open_radio_view(seed)

    def _radio_rows(self, tracks: List[dict]) -> List[Dict]:
        fmt = getattr(self.spotify, "fmt_duration", None)
        rows, seen = [], set()
        for t in tracks or []:
            if not isinstance(t, dict) or not t.get("uri") or t["uri"] in seen:
                continue
            seen.add(t["uri"])
            alb = t.get("album") if isinstance(t.get("album"), dict) else {}
            rows.append({
                "_pos": len(rows), "id": t.get("id"), "uri": t["uri"], "type": "track",
                "title": t.get("name", _t("(no title)")),
                "artist": ", ".join(a.get("name", "") for a in (t.get("artists") or []) if isinstance(a, dict)),
                "album": alb.get("name", ""),
                "dur": fmt(t.get("duration_ms") or 0) if callable(fmt) else "",
                "raw": t,
            })
        return rows

    def _radio_fetch(self, kind, sid, seed, name, ident, token) -> dict:
        """Ask the provider for the radio (worker thread). A provider that builds it
        track by track (Spotify through YouTube Music) reports how far it is."""
        prov = self.spotify
        last = [0.0]

        def progress(done: int, total: int) -> None:
            import time as _time       # not "_t": that is the translator used in paint()
            now = _time.monotonic()
            if now - last[0] < 0.4 and done < total:
                return
            last[0] = now

            def paint():
                if self._is_current_view("radio", ident, token):
                    try:
                        self.query_one("#right").update(_t("[b]Starting radio:[/b] {} …\n"
                                                           "\n"
                                                           "[dim]Finding the tracks here: {}/{}[/dim]", rich_escape(str(name)), done, total))
                    except Exception:
                        logger.debug("radio progress paint failed", exc_info=True)
            try:
                self.call_from_thread(paint)
            except Exception:
                logger.debug("paint: ignored exception", exc_info=True)
        import inspect
        try:
            takes_progress = "on_progress" in inspect.signature(prov.radio).parameters
        except (TypeError, ValueError):
            takes_progress = False
        if takes_progress:
            return prov.radio(kind, sid, seed=seed.get("raw"), limit=self.RADIO_LIMIT, on_progress=progress)
        return prov.radio(kind, sid, seed=seed.get("raw"), limit=self.RADIO_LIMIT)

    def _open_radio_view(self, seed: Dict, push_stack: bool = True) -> None:
        kind, sid = seed["kind"], seed["id"]
        ident = f"{kind}:{sid}"
        if push_stack:
            token = self._new_view_token("radio", ident)
        else:
            token = self._restamp_view()   # same view again (back / refresh): see _restamp_view
        self._right_view = ("radio", ident, token, dict(seed))
        name = seed.get("name") or sid
        right = self._clear_right()
        right.update(_t("[b]Starting radio:[/b] {} …", rich_escape(str(name))))

        def worker():
            notes: List[str] = []
            rows: List[Dict] = []
            failure = None
            try:
                res = self._radio_fetch(kind, sid, seed, name, ident, token) or {}
                rows = self._radio_rows(res.get("tracks") or [])
                notes = [str(n) for n in (res.get("notes") or [])]
            except ProviderUnsupported as exc:
                failure = str(exc) or _t(self.RADIO_HELP)
            except ProviderError as exc:
                failure = str(exc)
            except Exception as exc:
                logger.exception("radio failed")
                failure = _t("The radio could not be loaded ({}).", type(exc).__name__)

            def paint():
                if not self._is_current_view("radio", ident, token):
                    return
                if failure or not rows:
                    msg = failure or _t("No similar tracks found.")
                    self._clear_right().update(f"[b]Radio:[/b] {rich_escape(str(name))}\n\n{rich_escape(msg)}")
                    self._notify(f"[b]Radio:[/b] {rich_escape(msg)}", warn=True, seconds=7.0)
                    return
                label = _t({"track": "song", "artist": "artist", "playlist": "playlist"}.get(kind, kind))
                title = _t("[b]Radio:[/b] {}  [dim]({} radio · {} tracks)[/dim]", rich_escape(str(name)), label, len(rows))
                table = self._render_tracks_table(title, rows, None,
                                                  context_uris=[r["uri"] for r in rows], profile="radio")
                table._radio_seed = dict(seed)
                table._queue_name = _t("Radio: {}", name)
                extra = ("  ·  " + "  ·  ".join(rich_escape(n) for n in notes)) if notes else ""
                self._notify(_t("[b]Radio ready:[/b] {} tracks. Enter plays from a row.{}", len(rows), extra),
                             seconds=6.0)
                self._fill_track_likes(table, rows, lambda: self._is_current_view("radio", ident, token))

            try:
                self.call_from_thread(paint)
            except Exception:
                if not getattr(self, "_closing", False):
                    logger.exception("radio paint: call_from_thread failed")

        threading.Thread(target=worker, daemon=True).start()

    # ------------------------------------------------------------------ #
    # Queue finished -> keep playing a radio (Settings > Session, `auto_radio`)
    # ------------------------------------------------------------------ #
    AUTO_RADIO_END_MS = 4000        # "was at the end": this close to the end of the song
    AUTO_RADIO_PAUSED_MS = 1500     # stopped further than this from the end: a pause

    def _auto_radio_enabled(self) -> bool:
        from .. import config
        cfg = config.LOCAL_CFG if isinstance(config.LOCAL_CFG, dict) else {}
        return cfg.get("auto_radio", True) is not False

    def _auto_radio_observe(self, prev: Optional[tuple], item: Optional[dict], pos_ms: int,
                            dur_ms: int, is_playing: bool) -> None:
        """Called by every playback sync with the state before it (``prev`` =
        (track id, estimated position, duration, playing)) and the new answer.
        The queue has ended when a song was playing up to its last seconds and
        the player has now stopped on that same song (or on nothing). Then a
        radio from that song starts playing, once per song."""
        # A10: something plays (another song, or the same one again): the "once
        # per song" mark is spent, so the next real end of the queue starts a
        # radio again; a radio still being built is dropped (see worker).
        if is_playing:
            self._auto_radio_for = None
        if not prev or not self._auto_radio_enabled():
            return
        p_id, p_pos, p_dur, p_playing = prev
        if not (p_playing and p_id and p_dur and p_pos >= p_dur - self.AUTO_RADIO_END_MS):
            return
        if is_playing:
            return                                  # the next song (or Spotify's own Autoplay) is on
        if getattr(self, "_pb_uncertain", False):
            return                                  # an empty / failed poll: says nothing for sure
        # A song that really ended is reported at its end or back at 0; paused a few
        # seconds before the end (from the phone, another device) is a pause, not the
        # end of the queue (the position before is only an estimate, so it cannot tell).
        if item and dur_ms and 0 < pos_ms < dur_ms - self.AUTO_RADIO_PAUSED_MS:
            return
        now_id = (item or {}).get("id") if item else None
        if now_id not in (None, p_id):
            return                                  # something else was chosen meanwhile
        if getattr(self, "_auto_radio_for", None) == p_id:
            return
        if not self._cap("can_radio"):
            return
        seed = dict(getattr(self, "_bar_last_track", None) or {})
        if seed.get("id") != p_id:
            seed = {"id": p_id, "type": "track"}
        self._auto_radio_for = p_id
        self._auto_radio_start(seed)

    def _auto_radio_start(self, seed: dict) -> None:
        name = self._seed_name(seed, _t("the last song"))
        prov = self.spotify
        ctx0 = getattr(self, "_play_context", None)     # every play the user starts replaces it

        def worker():
            try:
                res = prov.radio("track", seed["id"], seed=seed, limit=self.RADIO_LIMIT) or {}
                uris = [t["uri"] for t in (res.get("tracks") or [])
                        if isinstance(t, dict) and t.get("uri") and t.get("id") != seed.get("id")]
                if not uris:
                    raise ProviderError(_t("the radio came back empty"))
                if prov is not self.spotify:
                    return                          # provider switched meanwhile
                # Building the radio takes a while: if the user started something
                # meanwhile (or the song plays again), leave it alone.
                if (getattr(self, "_auto_radio_for", None) != seed.get("id")
                        or getattr(self, "_play_context", None) is not ctx0):
                    return
                try:
                    pb = prov.get_playback() or {}
                except Exception:
                    pb = {}
                cur = (pb.get("item") or {}).get("id")
                if pb.get("is_playing") or (cur and cur != seed.get("id")):
                    logger.info("auto radio: something else started meanwhile; not replacing it")
                    return
                prov.start_playback(uris=uris)
                self._play_context = {"name": _t("Radio: {}", name), "source": "Radio"}
                msg, warn = _t("[b]Queue finished:[/b] playing a radio from {}.", rich_escape(name)), False
            except Exception as exc:
                logger.info("auto radio failed: %s", exc)
                msg, warn = _t("[b]Queue finished.[/b] The radio could not start ({}).",
                               rich_escape(str(exc) or type(exc).__name__)), True
            try:
                self.call_from_thread(lambda: self._notify(msg, warn=warn, seconds=6.0))
            except Exception:
                logger.debug("auto radio notice dropped")
        threading.Thread(target=worker, name="spt-auto-radio", daemon=True).start()
