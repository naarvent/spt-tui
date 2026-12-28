"""Queue view editing: move/remove/save songs of the queue (QueueEditMixin) and the Spotify queue rebuild with its first-time confirmation (SpotifyQueueConfirm, SpotifyQueueEditMixin)."""

from __future__ import annotations

import time
import threading
from typing import Optional
from textual.screen import ModalScreen
from textual.widgets import Static, DataTable
from ..ui.keymap import esc as rich_escape  # Textual-safe: escapes every "[" (A5/C5)
from ..i18n import t as _t
from .. import config
from ..config import logger


class QueueEditMixin:
    """Queue view editing: Shift+↑/↓ move the highlighted song, Delete removes it
    (providers that own their queue: YouTube Music, Subsonic, local files; Spotify's
    API can only add), A saves the queue as a new playlist (every provider that can
    create playlists)."""

    def _queue_table_focused(self):
        table = getattr(self, "focused", None)
        if isinstance(table, DataTable) and getattr(table, "id", "") == "queue_table":
            return table
        return None

    def _queue_cursor_qpos(self, table):
        try:
            row = self._get_cursor_row(table)
            idx = int(row.value if hasattr(row, "value") else row)
        except Exception:
            return None
        return getattr(table, "row_to_qpos", {}).get(idx)

    QUEUE_EDIT_WAIT_S = 3.0

    def _queue_edit_busy(self) -> bool:
        """An edit is still on its way (or its rows are not repainted yet): the
        positions on screen are stale, so another key press would act on the
        wrong song (two quick Shift+Down swapped the same pair back)."""
        since = getattr(self, "_queue_edit_busy_since", None)
        if since is None:
            return False
        if time.monotonic() - since > self.QUEUE_EDIT_WAIT_S:
            self._queue_edit_busy_since = None          # never wait for ever
            return False
        return True

    def _queue_edit(self, fn, *args, follow=None, done: str = "") -> None:
        self._queue_edit_busy_since = time.monotonic()
        self._queue_edit_done_at = None
        # Where the cursor is now: if the user moves it before the edit lands,
        # the repaint must not take it back to the moved song (_queue_apply_follow).
        try:
            start_row = self.query_one("#queue_table", DataTable).cursor_row
        except Exception:
            start_row = None

        def work():
            try:
                res = fn(*args)
            except Exception as exc:
                msg = rich_escape(str(exc) or type(exc).__name__)
                self.call_from_thread(lambda: self._notify(_t("[b]Queue:[/b] {}", msg), warn=True))
                self._queue_edit_busy_since = None
                return
            if follow is not None:
                self._queue_follow_from = start_row
                self._queue_follow_qpos = follow(res)
            self._queue_edit_done_at = time.monotonic()
            if done:
                self.call_from_thread(lambda: self._notify(done))
            self.call_from_thread(self._refresh_queue_table)
        self.run_worker(work, thread=True, group="queue_edit", exit_on_error=False)

    def _queue_move(self, delta: int) -> None:
        table = self._queue_table_focused()
        if table is None:
            return
        pos = self._queue_cursor_qpos(table)
        prov = self.spotify
        if pos is None:
            return
        if getattr(prov, "can_edit_queue", False) and self._queue_edit_busy():
            return                          # the last edit is not on screen yet
        if not getattr(prov, "can_edit_queue", False):
            if self._spq_supported():
                self._spq_request(table, pos, delta)     # Spotify: rebuilt (SpotifyQueueEditMixin)
                return
            self._notify(_t("[b]{}[/b] does not let apps reorder the queue (only add to it).",
                            _t(getattr(prov, "display_name", ""))), warn=True)
            return
        self._queue_edit(prov.queue_move, pos, delta, follow=lambda new: new)

    def action_queue_move_up(self) -> None:
        self._move_highlighted(-1)

    def action_queue_move_down(self) -> None:
        self._move_highlighted(+1)

    def _move_highlighted(self, delta: int) -> None:
        """Shift+↑/↓: the Queue view as always; elsewhere the sidebar playlists,
        the Library menu or the songs of an open playlist (app/reorder.py)."""
        if self._queue_table_focused() is not None:
            self._queue_move(delta)
            return
        fn = getattr(self, "_reorder_focused", None)
        if callable(fn):
            fn(delta)

    def action_queue_remove(self) -> None:
        table = self._queue_table_focused()
        if table is None:
            return
        pos = self._queue_cursor_qpos(table)
        prov = self.spotify
        if pos is None:
            return
        if getattr(prov, "can_edit_queue", False) and self._queue_edit_busy():
            return                          # the last edit is not on screen yet
        if not getattr(prov, "can_edit_queue", False):
            if self._spq_supported():
                self._spq_request(table, pos, None)
                return
            self._notify(_t("[b]{}[/b] does not let apps remove songs from the queue (only add to it).",
                            _t(getattr(prov, "display_name", ""))), warn=True)
            return
        self._queue_edit(prov.queue_remove, pos, follow=lambda _r: pos, done=_t("Removed from the queue."))

    def action_queue_save(self) -> None:
        """A in the Queue view: the playing song + the queue as a new playlist."""
        table = self._queue_table_focused()
        if table is None:
            return
        if not self._cap("can_edit_playlists"):
            self._notify(_t("[b]This provider cannot create playlists.[/b]"), warn=True)
            return
        uris = []
        cur = getattr(self, "_bar_last_track", None) or {}
        if cur.get("uri"):
            uris.append(cur["uri"])
        for r in getattr(table, "_model_rows", None) or []:
            if not r.get("_header") and r.get("uri") and r.get("source") != "Deduced":
                uris.append(r["uri"])
        uris = list(dict.fromkeys(uris))
        if not uris:
            self._notify(_t("[b]The queue is empty.[/b]"), warn=True)
            return
        # A held / double-pressed A made two identical «Queue …» playlists.
        if getattr(self, "_queue_saving", False):
            self._notify(_t("[b]Saving the queue…[/b] wait for it to finish."), warn=True)
            return
        self._queue_saving = True
        import datetime as _dt
        name = _t("Queue {}", _dt.datetime.now().strftime("%Y-%m-%d %H:%M"))
        prov = self.spotify

        def work():
            try:
                self._queue_save_work(prov, name, uris)
            finally:
                self._queue_saving = False
        self.run_worker(work, thread=True, group="queue_save", exit_on_error=False)

    def _queue_save_work(self, prov, name, uris) -> None:
        """Worker thread of action_queue_save (create the playlist, add the songs)."""
        # Spotify cannot add local files: left out here, so the count told is the real one
        # and a queue of only local files does not leave an empty playlist behind.
        asked = len(uris)
        uris = [u for u in uris if not str(u).startswith("spotify:local:")]
        left_out = asked - len(uris)
        note = _t("({} local files left out: Spotify cannot add them.)", left_out) if left_out else ""
        if not uris:
            self.call_from_thread(lambda: self._notify(_t("[b]Could not save the queue:[/b] {}", note), warn=True))
            return
        try:
            pl = prov.create_playlist(name, public=False, description=_t("Saved from the queue in spt-tui"))
            if not pl or not pl.get("id"):
                raise RuntimeError(getattr(prov, "_last_create_error", None) or _t("could not create it"))
            for i in range(0, len(uris), 100):
                if prov.add_items_to_playlist(pl["id"], uris[i:i + 100]) is False:
                    raise RuntimeError(_t("could not add the songs"))
        except Exception as exc:
            msg = rich_escape(str(exc))
            self.call_from_thread(lambda: self._notify(_t("[b]Could not save the queue:[/b] {}", msg), warn=True))
            return
        saved = (_t("[b]Queue saved[/b] as the playlist {} (1 song).", rich_escape(name)) if len(uris) == 1 else
                 _t("[b]Queue saved[/b] as the playlist {} ({} songs).", rich_escape(name), len(uris)))
        self.call_from_thread(lambda: self._notify(f"{saved} {note}".strip()))
        try:
            self._load_playlists(force=True)
        except Exception:
            logger.debug("playlists reload after saving the queue failed", exc_info=True)

    def _queue_apply_follow(self, table) -> None:
        """After a repaint: put the cursor back on the moved song."""
        want = getattr(self, "_queue_follow_qpos", None)
        if want is None:
            return
        self._queue_follow_qpos = None
        start_row = getattr(self, "_queue_follow_from", None)
        self._queue_follow_from = None
        if start_row is not None and getattr(table, "cursor_row", start_row) != start_row:
            return      # the user moved the cursor while the edit ran (reported 2026-11-25)
        rows = [i for i, q in (getattr(table, "row_to_qpos", {}) or {}).items() if q == want]
        if not rows:
            return
        vis = getattr(table, "_filter_rows", None)
        order = list(vis) if vis is not None else list(range(len(getattr(table, "_model_rows", []) or [])))
        try:
            table.move_cursor(row=order.index(rows[0]))
        except Exception:
            logger.debug("queue cursor follow failed", exc_info=True)


class SpotifyQueueConfirm(ModalScreen):
    """First edit of Spotify's queue: what rebuilding it means. Dismisses with
    "yes", "always" or None."""

    BINDINGS = [("escape", "cancel", _t("Cancel"))]
    DEFAULT_CSS = """
    SpotifyQueueConfirm { align: center middle; background: $background 70%; }
    #spq_card { width: 84; max-width: 96%; height: auto; border: round $primary;
        border-title-color: $primary; border-title-style: bold; background: $surface; padding: 1 2; }
    #spq_text { padding-bottom: 1; }
    #spq_options { height: auto; border: round $panel-lighten-2; background: $surface; padding: 0 1; }
    #spq_options:focus { border: round $primary; }
    #spq_options > .option-list--option-highlighted { background: $primary 30%; }
    #spq_hint { margin-top: 1; color: $text-muted; background: $panel; padding: 0 1; }
    """

    def compose(self):
        from textual.containers import Vertical
        from textual.widgets import OptionList
        from textual.widgets.option_list import Option
        card = Vertical(
            Static(_t("Spotify does not let apps reorder its queue, so the app rebuilds it: the song "
                      "playing goes on from the same second, followed by the queue in your new order "
                      "(and the rest of the playlist or album, as listed here). After it:\n"
                      "  • Spotify plays a list, not \"the playlist\" any more (shuffle is switched off "
                      "so your order stays);\n"
                      "  • with shuffle on Spotify only shows about 20 songs: what comes after those is "
                      "dropped (the radio at the end of the queue carries on);\n"
                      "  • there may be a very short cut when it is applied."), id="spq_text"),
            OptionList(Option(_t("Rebuild the queue"), id="yes"),
                       Option(_t("Rebuild it, and do not ask again"), id="always"),
                       Option(_t("Cancel"), id="no"), id="spq_options"),
            Static(_t("↑↓ choose · Enter apply · Esc cancel"), id="spq_hint"),
            id="spq_card")
        card.border_title = _t("Edit Spotify's queue")
        yield card

    def on_mount(self) -> None:
        self.query_one("#spq_options").focus()

    def on_option_list_option_selected(self, event) -> None:
        event.stop()
        self.dismiss(None if event.option.id == "no" else event.option.id)

    def action_cancel(self) -> None:
        self.dismiss(None)


class SpotifyQueueEditMixin:
    """Spotify's queue cannot be edited through its API, so it is REBUILT: the
    edits are made in the table at once, and ~1.5 s after the last one the app
    restarts the same song at the same second followed by the edited queue (and
    the context continuation the view lists). One rebuild per burst of edits;
    shuffle off (or Spotify would reshuffle the chosen order); paused stays paused;
    nothing is done if the song changed meanwhile; Spotify local files skipped."""

    SPQ_COMMIT_DELAY = 1.5
    SPQ_MAX = 500

    def _spq_supported(self) -> bool:
        prov = getattr(self, "spotify", None)
        return getattr(prov, "name", "") == "spotify" and self._cap("can_play")

    def _spq_request(self, table, pos: int, delta: Optional[int]) -> None:
        """Shift+↑/↓ (delta ±1) or Delete (delta None) on Spotify's queue."""
        if getattr(self, "_spq_committing", False):
            self._notify(_t("[b]Queue:[/b] applying the previous change…"))
            return
        cfg = config.LOCAL_CFG if isinstance(config.LOCAL_CFG, dict) else {}
        if cfg.get("spotify_queue_rebuild_ok") or getattr(self, "_spq_ok_session", False):
            self._spq_edit(table, pos, delta)
            return

        def _items():
            return [r for r in (getattr(table, "_model_rows", None) or []) if not r.get("_header")]
        items0 = _items()
        uri0 = items0[pos].get("uri") if 0 <= pos < len(items0) else None

        def answered(choice) -> None:
            if not choice:
                return
            self._spq_ok_session = True
            if choice == "always":
                self._save_plain_flag("spotify_queue_rebuild_ok", True)
            if not table.is_attached:
                return
            # The queue kept refreshing while the question was up: act on the same
            # song, wherever it is now, not on whatever sits at the old row (F3E-16).
            p = pos
            items = _items()
            if uri0 and not (0 <= p < len(items) and items[p].get("uri") == uri0):
                hits = [k for k, r in enumerate(items) if r.get("uri") == uri0]
                if not hits:
                    return
                p = min(hits, key=lambda k: abs(k - pos))
            self._spq_edit(table, p, delta)
        self.push_screen(SpotifyQueueConfirm(), answered)

    def _spq_edit(self, table, pos: int, delta: Optional[int]) -> None:
        items = [r for r in (getattr(table, "_model_rows", None) or []) if not r.get("_header")]
        if not (0 <= pos < len(items)):
            return
        if delta is None:
            del items[pos]
            new = min(pos, len(items) - 1)
        else:
            new = pos + delta
            if not (0 <= new < len(items)):
                return
            items[pos], items[new] = items[new], items[pos]
        if not getattr(self, "_spq_editing", False):
            self._spq_base_track = getattr(self, "_now_internal_track_id", None)
        self._spq_editing = True
        self._spq_items = [dict(r) for r in items]
        table._model_rows = items
        table._liked_map = {i: bool(r.get("liked")) for i, r in enumerate(items)}
        self._repaint_rows_from_model(table)
        if new >= 0:
            self._queue_follow_qpos = new
            self._queue_apply_follow(table)
        table._view_title = _t("Queue · {} songs", len(items)) + "  [dim]" + _t("(edited: applying in a moment…)") + "[/dim]"
        self._refresh_table_title(table)
        t = getattr(self, "_spq_timer", None)
        if t is not None:
            try:
                t.stop()
            except Exception:
                pass
        self._spq_timer = self.set_timer(self.SPQ_COMMIT_DELAY, self._spq_commit)

    def _spq_commit(self) -> None:
        self._spq_timer = None
        items = getattr(self, "_spq_items", None)
        if items is None or getattr(self, "_spq_committing", False):
            return
        self._spq_committing = True
        base = getattr(self, "_spq_base_track", None)
        prov = self.spotify

        def work():
            msg, warn = "", False
            try:
                t0 = time.monotonic()
                pb = prov.get_playback() or {}
                item = pb.get("item") or {}
                if not item.get("uri"):
                    raise RuntimeError(_t("nothing is playing on Spotify"))
                if base and item.get("id") != base:
                    msg, warn = _t("[b]Queue not changed:[/b] the song changed while you were editing; edit it again."), True
                    return
                uris, local = [], 0
                for r in items:
                    u = r.get("uri") or ""
                    if not u:
                        continue
                    if u.startswith("spotify:local:"):
                        local += 1
                        continue
                    uris.append(u)
                uris = [item["uri"]] + uris[:self.SPQ_MAX - 1]
                shuffle_off = bool(pb.get("shuffle_state"))
                if shuffle_off:
                    prov.shuffle(False)
                pos = int(pb.get("progress_ms") or 0)
                if pb.get("is_playing"):
                    pos += int((time.monotonic() - t0) * 1000)
                prov.start_playback(uris=uris, offset={"position": 0}, position_ms=pos)
                if not pb.get("is_playing"):
                    time.sleep(0.4)
                    prov.pause()
                self._play_context = {"name": _t("Edited queue"), "source": "Queue"}
                msg = _t("[b]Queue updated[/b] on Spotify ({} songs).", len(uris) - 1)
                if shuffle_off:
                    msg += " " + _t("Shuffle is now off so your order stays.")
                if local:
                    msg += " " + _t("{} local files were left out (Spotify cannot queue them from here).", local)
            except Exception as exc:
                logger.exception("rebuilding Spotify's queue failed")
                msg, warn = _t("[b]Could not change Spotify's queue:[/b] {}", rich_escape(str(exc) or type(exc).__name__)), True
            finally:
                self._spq_items = None
                self._spq_editing = False
                self._spq_committing = False
                try:
                    self.call_from_thread(lambda: self._notify(msg, warn=warn, seconds=7.0) if msg else None)
                    self._sync_playback(force=True)
                    time.sleep(0.8)
                    self.call_from_thread(self._refresh_queue_table)
                except Exception:
                    logger.debug("after the queue rebuild: UI update dropped", exc_info=True)
        threading.Thread(target=work, name="spt-spq", daemon=True).start()
