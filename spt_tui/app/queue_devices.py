"""Queue management and playback device selection."""

from __future__ import annotations

import time
import threading
from textual.widgets import DataTable
from ..ui.keymap import esc as rich_escape  # Textual-safe: escapes every "[" (A5/C5)
from rich.text import Text

try:
    import pyfiglet
except Exception:
    pyfiglet = None

from textual.css.query import NoMatches

from ..i18n import t as _t
from ..constants import GLYPHS as _GLYPHS
from ..ui.theming import heart_style as _heart_style
from .. import config
from ..config import logger
from ..providers.base import Provider
from ..providers.spotify_fmt import SpotifyFmt
from .playlist_add import PlaylistAddMixin
from .devices_view import DevicesViewMixin
from .queue_edit import QueueEditMixin, SpotifyQueueConfirm, SpotifyQueueEditMixin  # noqa: F401  (re-exported: app/__init__.py and tests import them from here)

# _local_queue: appended by the add-to-queue worker, filtered by the refresh worker.
_LOCAL_QUEUE_LOCK = threading.Lock()


class QueueDevicesMixin(DevicesViewMixin, PlaylistAddMixin):
    # The widget id used to leak into the queue's Source column ("tracks_table").
    _QUEUE_SOURCE_LABELS = {
        "tracks_table": "Playlist",
        "search_table": "Search",
        "songs_table": "Search",
        "albums_table": "Album",
        "artists_table": "Artist",
        "playlists_table": "Playlist",
        "queue_table": "Queue",
    }

    # #tracks_table is shared by playlists, Liked Songs, Recently Played, albums
    # and podcasts (and #search_table by the saved-library lists), so the view
    # kind (_right_view[0]) decides the label; the widget id is the fallback.
    _QUEUE_SOURCE_VIEW_LABELS = {
        "playlist": "Playlist",
        "liked": "Liked Songs",
        "recent": "Recently Played",
        "album": "Album",
        "artist": "Artist",
        "podcast": "Podcast",
        "search": "Search",
        "albums": "Saved Albums",
        "artists": "Saved Artists",
        "podcasts": "Saved Podcasts",
        "episodes": "Saved Episodes",
        "queue": "Queue",
        "downloaded": "Downloaded",
        "server": "Server Library",
        "server_genre": "Server Library",
        "radio": "Radio",
    }

    def _queue_source_label(self, table) -> str:
        wid = getattr(table, "id", "") or ""
        rv = getattr(self, "_right_view", None)
        kind = rv[0] if rv else None
        if wid != "queue_table" and kind in self._QUEUE_SOURCE_VIEW_LABELS:
            return _t(self._QUEUE_SOURCE_VIEW_LABELS[kind])
        return _t(self._QUEUE_SOURCE_LABELS.get(wid, ""))

    def _queue_add_submit(self, job) -> None:
        """Run the «add to queue» jobs one after another, in the order of the key presses.
        One thread per press (as before) let `c` on A then B reach the provider as B, A
        (the second request overtook a slow first one) and the queue came out reversed."""
        with _LOCAL_QUEUE_LOCK:
            jobs = self.__dict__.get("_queue_add_jobs")
            if jobs is None:
                import queue as _queue
                jobs = self._queue_add_jobs = _queue.SimpleQueue()
            jobs.put(job)
            if self.__dict__.get("_queue_add_busy"):
                return                       # the running worker takes it next
            self._queue_add_busy = True

        def drain():
            while True:
                with _LOCAL_QUEUE_LOCK:
                    if jobs.empty():
                        self._queue_add_busy = False
                        return
                    nxt = jobs.get()
                try:
                    nxt()
                except Exception:
                    logger.exception("add to queue job failed")
        threading.Thread(target=drain, name="spt-queue-add", daemon=True).start()

    def action_queue_track(self):
        req = getattr(self, "_require_cap", None)
        if callable(req) and not req("can_control_queue"):
            return
        if getattr(self, "_refuse_foreign_focused", lambda: False)():
            return
        try:
            focused = self.focused
            if not isinstance(focused, DataTable):
                return
            row = self._get_cursor_row(focused)
            if row is None:
                return
            uri = getattr(focused, 'row_to_uri', {}).get(row) or getattr(focused, 'row_to_id', {}).get(row)
            title = getattr(focused, 'row_to_title', {}).get(row, "")

            fid = getattr(focused, 'id', '')
            if fid == 'search_table':
                rtype = getattr(focused, 'row_to_type', {}).get(row)
                if rtype not in (None, 'track', 'single'):
                    try:
                        self._notify(_t('[b]Only songs can be added to the queue:[/b] highlight one.'), warn=True)
                    except Exception:
                        logger.debug("action_queue_track: ignored exception", exc_info=True)
                    return

            if not uri:
                return

            try:
                s = str(uri)
                if s.startswith('http') and 'open.spotify.com' in s:
                    norm_id = s.split('/')[-1].split('?')[0]
                    uri = f'spotify:track:{norm_id}'
            except Exception:
                logger.debug("action_queue_track: ignored exception", exc_info=True)

            try:
                model_rows = getattr(focused, "_model_rows", []) or []
                row_obj = model_rows[row] if row is not None and row < len(model_rows) else {}
            except Exception:
                row_obj = {}
            # Resolved now: by the time add_to_queue returns the user may be
            # in another view, and the label follows _right_view.
            source_label = self._queue_source_label(focused)

            asked = self.spotify         # the provider of this song, even if it is switched before the job runs

            def worker():
                try:
                    asked.add_to_queue(uri)
                except Exception as e:
                    err_msg = rich_escape(str(e))
                    try:
                        self.call_from_thread(lambda: self._notify(_t("[b]Could not add to queue:[/b] {}", err_msg), warn=True))
                    except Exception:
                        logger.debug("worker: ignored exception", exc_info=True)
                    logger.exception("queue_track failed")
                    return
                try:
                    qitem = {
                        "uri": uri,
                        "title": title or row_obj.get("title") or "(unknown)",
                        "artist": row_obj.get("artist") or "",
                        "album": row_obj.get("album") or "",
                        "dur": row_obj.get("dur") or "",
                        "source": source_label or row_obj.get('source', '') or '',
                        "added_at": int(time.time() * 1000),
                    }
                    if asked is not self.spotify:
                        return                   # its queue was reset with the switch
                    with _LOCAL_QUEUE_LOCK:      # the refresh filters it from another thread (L3-10)
                        self._local_queue.append(qitem)
                except Exception:
                    logger.exception("Could not record local queue item")
                try:
                    self.call_from_thread(lambda: self._notify(_t("[b]Added to queue:[/b] {}", rich_escape(title))))
                except Exception:
                    logger.debug("worker: ignored exception", exc_info=True)
                rv = getattr(self, "_right_view", None)
                if rv and rv[0] == "queue":
                    try:
                        self.call_from_thread(self._refresh_queue_table)
                    except Exception:
                        logger.debug("worker: ignored exception", exc_info=True)
            self._queue_add_submit(worker)
        except Exception as e:
            err_msg = rich_escape(str(e))
            try:
                self._notify(_t("[b]Could not add to queue:[/b] {}", err_msg), warn=True)
            except Exception:
                logger.debug("worker: ignored exception", exc_info=True)
            logger.exception("queue_track failed")

    def action_open_queue(self):
        req = getattr(self, "_require_cap", None)
        if callable(req) and not req("can_control_queue"):
            return
        # Ctrl+C held down (auto-repeat) fires this dozens of times. Ignore it
        # while a mount is in flight and, if the queue is already on screen,
        # just refresh it: never remount #queue_table (DuplicateIds).
        if getattr(self, "_queue_opening", False):
            return
        rv = getattr(self, "_right_view", None)
        if rv and rv[0] == "queue":
            try:
                table = self.right_panel.query_one("#queue_table", DataTable)
            except NoMatches:
                table = None
            if table is not None:
                # Already on screen (maybe with focus on the menu): bring the
                # user back to it without remounting.
                try: table.focus()
                except Exception: logger.debug("action_open_queue: ignored exception", exc_info=True)
                self.level = self.LVL_VIEW
                try:
                    self._refresh_queue_table()
                except Exception:
                    logger.exception('_refresh_queue_table failed')
                return
        self._leave_lyrics_mode()
        token = self._new_view_token("queue", "")
        self._queue_opening = True
        try:
            self.run_worker(self._open_queue_view(token), group="open_queue", exit_on_error=False)
        except Exception:
            self._queue_opening = False
            raise

    async def _open_queue_view(self, token: int):
        try:
            await self._mount_queue_view(token)
        finally:
            self._queue_opening = False

    async def _mount_queue_view(self, token: int):
        # A newer view may already own the panel: leave its intervals and
        # widgets alone.
        if not self._is_current_view("queue", "", token):
            return
        try:
            if getattr(self, '_queue_interval', None):
                try: self._drop_timer(self._queue_interval)      # F3E-6
                except Exception: logger.debug("_mount_queue_view: ignored exception", exc_info=True)
                self._queue_interval = None
        except Exception:
            logger.debug("_mount_queue_view: ignored exception", exc_info=True)

        right = self._clear_right()
        # Widget.remove() is asynchronous: wait until the previous view (maybe
        # an older #queue_table) is really gone before mounting the new one.
        try:
            await right.remove_children()
        except Exception:
            logger.exception('remove_children before queue mount failed')
        if not self._is_current_view("queue", "", token):
            return  # another view took over while we waited
        # Same frame as an open playlist: the table borrows #right's border and
        # title (no "Queue" box inside the panel), so the rows fill the panel.
        table = self._create_table_with_full_width(
            ["#", "↓", "♥", "Title", "Artist", "Album", "Duration", "Source"],
            ["num", "dl", "heart", "title", "artist", "album", "dur", "source"],
            widget_id="queue_table", fields_attr="_queue_fields",
        )
        table.row_to_uri = {}; table.row_to_title = {}; table.row_to_id = {}
        table._model_rows = []
        self.right_panel.add_class("table-view")
        table._view_title = "Queue"
        self._refresh_table_title(table)
        right.mount(table)
        try: table.focus()
        except Exception: logger.debug("_mount_queue_view: ignored exception", exc_info=True)
        self._refit_after_mount(table)
        self.level = self.LVL_VIEW

        try:
            self._refresh_queue_table()
        except Exception:
            logger.exception('Initial _refresh_queue_table failed')

        try:
            self._queue_interval = self.set_interval(5.0, self._refresh_queue_table, pause=False)
        except Exception:
            logger.exception('Could not start queue refresh interval')

    def _play_queue_row(self, row_key, table) -> None:
        """Enter on a Queue row: jump playback to that track (providers that own their queue)."""
        prov = getattr(self, "spotify", None)
        fn = getattr(prov, "play_queue_position", None)
        if not callable(fn):
            self._notify(_t("[b]Playing from the queue is not supported by this provider.[/b]"), warn=True)
            return
        try:
            idx = int(row_key.value if hasattr(row_key, "value") else row_key)
        except Exception:
            return
        pos = getattr(table, "row_to_qpos", {}).get(idx)
        if pos is None:      # a "Next in queue" / "Next from" header
            return
        # Enter fires both the "open" action and DataTable.RowSelected: act once.
        now = time.time()
        last = getattr(self, "_last_queue_play", None)
        if last and last[0] == idx and now - last[1] < 0.8:
            return
        self._last_queue_play = (idx, now)

        def work():
            try:
                fn(pos)
            except Exception as exc:
                logger.exception("play_queue_position failed")
                msg = rich_escape(str(exc))
                self.call_from_thread(lambda: self._notify(_t("[b]Could not play that entry:[/b] {}", msg), warn=True))
                return
            self.call_from_thread(self._refresh_queue_table)
        self.run_worker(work, thread=True, group="queue_play", exit_on_error=False)

    def _queue_paint_sig(self, rows) -> tuple:
        """What the queue rows show (texts, heart, download mark): equal = same paint."""
        out = []
        for it in rows:
            if not isinstance(it, dict):
                out.append(None)
                continue
            dl = None
            if not it.get('_header'):
                try:
                    dl = self._dl_state(it)
                except Exception:
                    dl = "?"
            out.append((it.get('_header'), it.get('uri'), it.get('title'), it.get('artist'), it.get('album'),
                        it.get('dur'), it.get('source'), it.get('_num'), bool(it.get('liked')), dl))
        return tuple(out)

    def _queue_cells(self, item: dict, index: int, fields):
        """Build one queue row's cells for the surviving field list — the fitter
        drops low-priority columns on a narrow terminal, so the cells have to
        follow the header rather than a fixed order."""
        if item.get('_header'):
            # "Next in queue" / "Next from: …": a section title, not a track.
            return [Text(str(item.get('title', '')), style="bold") if f == "title" else ""
                    for f in fields]
        heart = Text(_GLYPHS["heart"], style=_heart_style()) if bool(item.get('liked', False)) else Text("")
        cell_map = {
            "num": str(item.get('_num') or (index + 1)),
            "dl": self._dl_cell(item),
            "heart": heart,
            "title": item.get('title', ''),
            "artist": item.get('artist', ''),
            "album": item.get('album', ''),
            "dur": item.get('dur', ''),
            "source": item.get('source', ''),
        }
        return [cell_map[f] for f in fields]

    def _provider_queue_rows(self):
        """Rows for the queue view from a provider that knows its own queue (the mpv-backed ones:
        YouTube Music, Subsonic), in two parts like Spotify: "Next in queue" (what the user queued,
        Source "Queue") and "Next from: <context>" (what follows by itself). None when the active
        provider has no queue of its own (Spotify: its Web API queue is used, as before)."""
        prov = getattr(self, "spotify", None)
        if not isinstance(prov, Provider) or type(prov).queue is Provider.queue:
            return None
        try:
            data = prov.queue() or {}
        except Exception:
            logger.exception("provider queue() failed")
            return []
        items = [t for t in (data.get("queue") or []) if isinstance(t, dict)]
        ctx = getattr(self, "_play_context", None) or {}

        def row(t, source, num):
            return {
                'uri': t.get('uri') or t.get('id'),
                'id': t.get('id'),
                'type': 'track',
                'title': t.get('name') or '',
                'artist': ', '.join(a.get('name', '') for a in (t.get('artists') or []) if isinstance(a, dict)),
                'album': (t.get('album') or {}).get('name', '') if isinstance(t.get('album'), dict) else '',
                'dur': SpotifyFmt.fmt_duration(int(t.get('duration_ms') or 0)),
                'source': source,
                '_num': num,
            }

        mine = [t for t in items if t.get('_queued')]
        rest = [t for t in items if not t.get('_queued')]
        rows, num = [], 0
        if mine:
            rows.append({'_header': True, 'title': _t('Next in queue'), 'uri': None})
            for t in mine:
                num += 1
                rows.append(row(t, 'Queue', num))
        if rest:
            name = ctx.get('name') or ''
            rows.append({'_header': True, 'uri': None,
                         'title': _t("Next from: {}", name) if name else _t("Next up")})
            for t in rest:
                num += 1
                rows.append(row(t, ctx.get('source') or 'Playlist', num))
        return rows

    def _queue_view_limit(self) -> int:
        cfg = config.LOCAL_CFG if isinstance(config.LOCAL_CFG, dict) else {}
        try:
            n = int(cfg.get("queue_context_limit") or 300)
        except (TypeError, ValueError, OverflowError):  # 1e999 in the JSON (F3E-11)
            n = 300
        return max(20, min(1000, n))

    def _remember_played_rows(self, rows) -> None:
        """What a list sent to play looks like, for ``_feed_queue_rows``."""
        self._played_rows = {r["uri"]: r for r in rows or [] if isinstance(r, dict) and r.get("uri")}

    def _feed_queue_rows(self):
        """Rows of the list the app plays song by song (librespot, spotify_feed.py); None if it
        is not doing that. Worker thread: looks up a few songs it has no name for."""
        fn = getattr(self.spotify, "feed_upcoming", None)
        uris = fn() if callable(fn) else None
        if uris is None:
            return None
        known = dict(getattr(self, "_played_rows", None) or {})
        with _LOCAL_QUEUE_LOCK:
            for it in getattr(self, "_local_queue", None) or []:
                known.setdefault(it.get("uri"), it)
        name = str((getattr(self, "_play_context", None) or {}).get("name") or "")
        out, asked = [], 0
        for u in uris[:self._queue_view_limit()]:
            r = known.get(u)
            if r is None and asked < 10 and ":track:" in u:
                asked += 1
                try:
                    tr = self.spotify.ensure().track(u.split(":")[-1]) or {}
                    r = {"title": tr.get("name") or "", "album": (tr.get("album") or {}).get("name", ""),
                         "artist": ", ".join(a.get("name", "") for a in tr.get("artists") or [] if a),
                         "dur": SpotifyFmt.fmt_duration(int(tr.get("duration_ms") or 0))}
                    if isinstance(getattr(self, "_played_rows", None), dict):
                        self._played_rows[u] = r
                except Exception:
                    logger.debug("queue: a song could not be looked up", exc_info=True)
            r = r or {}
            out.append({"uri": u, "id": u.split(":")[-1], "type": "track", "title": r.get("title") or _t("(no title)"),
                        "artist": r.get("artist") or "", "album": r.get("album") or "", "dur": r.get("dur") or "",
                        "source": name, "liked": bool(r.get("liked"))})
        return out

    def _spotify_queue_continuation(self, api_items):
        """Spotify only: ``GET /me/player/queue`` returns a short list with no
        paging. When the playback context is a playlist or album and shuffle is
        OFF, the tracks after the last one Spotify listed are taken from that
        context, in its order. Returns ``(tracks, header, note)``; with shuffle
        on (order unknowable) or no loadable context, no tracks and a note."""
        pb = self.spotify.get_playback() or {}
        ctx = pb.get('context') or {}
        uri = ctx.get('uri') or ''
        kind = (ctx.get('type') or (uri.split(':')[1] if uri.count(':') >= 2 else '')).lower()
        cur = (pb.get('item') or {}).get('uri')
        if pb.get('shuffle_state'):
            return [], None, _t("shuffle is on: only Spotify's own short queue is known")
        if kind not in ('playlist', 'album') or not cur:
            return [], None, _t("Spotify's queue only (no playlist/album context to continue)")
        cid = uri.split(':')[-1]
        limit = self._queue_view_limit()
        tracks, name = self._queue_context_tracks(kind, cid, uri, cur, pb)
        uris = [t['uri'] for t in tracks]
        if cur not in uris:
            return [], None, _t("the playing track is not in its context any more")
        listed = [((t.get('track') if isinstance(t, dict) and t.get('track') else t) or {}).get('uri')
                  for t in (api_items or [])]
        # The song may appear several times: of all its positions take the one
        # after which Spotify's list lines up best with the context order.
        # Spotify lists user-queued songs first, then the next context tracks,
        # so the context part is a tail of ``listed`` equal to the head of
        # ``after`` (matching "anywhere" jumped over hundreds of songs).
        best_after, best_start = None, -1
        for p in (i for i, u in enumerate(uris) if u == cur):
            after = tracks[p + 1:]
            start = 0
            for k in range(len(listed) + 1):
                n = len(listed) - k
                if n and [t['uri'] for t in after[:n]] == listed[k:]:
                    start = n
                    break
            if start > best_start:
                best_after, best_start = after, start
        rest = best_after[best_start:best_start + limit]
        if not rest:
            return [], None, _t("Spotify's queue reaches the end of the context")
        return rest, _t("Then from {} (deduced from its order, not from Spotify)", name), \
            _t("Spotify lists a short queue; the rest is deduced from the playlist order")

    def _queue_context_tracks(self, kind, cid, ctx_uri, cur, pb):
        """Tracks of the playing playlist/album and its name. Cached for 2 min
        per context (the 5 s queue refresh must not re-download it); paged
        until the playing track is found plus the rows the view can show."""
        import time as _time
        cache = getattr(self, '_queue_ctx_cache', None)
        if cache and cache['uri'] == ctx_uri and _time.time() - cache['t'] < 120 \
                and any(t['uri'] == cur for t in cache['tracks']):
            return cache['tracks'], cache['name']
        limit = self._queue_view_limit()
        tracks = []
        found = -1
        off = 0
        for _ in range(60):             # safety cap: 6000 tracks
            if kind == 'playlist':
                page = self.spotify.playlist_items(cid, limit=100, offset=off) or {}
            else:
                page = self.spotify.ensure().album_tracks(cid, limit=50, offset=off) or {}
            items = page.get('items') or []
            for e in items:
                t = SpotifyFmt.playlist_entry_track(e) if kind == 'playlist' else e
                if t and t.get('uri'):
                    tracks.append(t)
                    if found < 0 and t['uri'] == cur:
                        found = len(tracks) - 1
            if not page.get('next') or not items:
                break
            off += len(items)
            if found >= 0 and len(tracks) - found > limit + 100:
                break
        if kind == 'playlist':
            name = next((p.get('name') for p in (getattr(self, 'playlists_cache', None) or [])
                         if p.get('id') == cid), None) or _t('the playlist')
        else:
            name = ((pb.get('item') or {}).get('album') or {}).get('name') or _t('the album')
        self._queue_ctx_cache = {'uri': ctx_uri, 't': _time.time(), 'tracks': tracks, 'name': name}
        return tracks, name

    def _queue_refresh_finished(self, started: float = 0.0):
        """Main thread: release the in-flight guard and run one coalesced
        refresh if more were requested meanwhile."""
        self._queue_refresh_running = False
        # A queue edit waits for a refresh fetched AFTER it to repaint the rows (positions).
        done_at = getattr(self, "_queue_edit_done_at", None)
        if done_at is not None and started >= done_at:
            self._queue_edit_busy_since = None
            self._queue_edit_done_at = None
        if getattr(self, "_queue_refresh_pending", False):
            self._queue_refresh_pending = False
            self._refresh_queue_table()

    def _refresh_queue_table(self):
        # Another view took the panel without going through the menu: stop the
        # 5 s interval instead of fetching the queue for a table that is gone (F3E-3).
        rv = getattr(self, "_right_view", None)
        if not (isinstance(rv, tuple) and rv and rv[0] == "queue"):
            iv = getattr(self, "_queue_interval", None)
            if iv is not None:
                try:
                    self._drop_timer(iv)          # called from that interval's own tick
                except Exception:
                    logger.debug("_refresh_queue_table: interval stop failed", exc_info=True)
                self._queue_interval = None
            return
        # While Spotify's queue is being edited / rebuilt (SpotifyQueueEditMixin) the
        # table holds the user's new order: a refresh would paint the old one back.
        if getattr(self, "_spq_editing", False):
            return
        # One fetch at a time: held Ctrl+C or the 5 s interval landing on a slow
        # request used to start a parallel API call per trigger. Requests made
        # while one is in flight collapse into a single follow-up refresh.
        if getattr(self, "_queue_refresh_running", False):
            self._queue_refresh_pending = True
            return
        self._queue_refresh_running = True
        started = time.monotonic()

        def worker():
            try:
                _worker_body()
            finally:
                try:
                    self.call_from_thread(self._queue_refresh_finished, started)
                except Exception:
                    self._queue_refresh_running = False

        def _worker_body():
            self._queue_note = ''
            try:
                api_items = None
                feed_rows = self._feed_queue_rows()
                # B5: through the provider (rate limiter, 429 cooldown), not a bare
                # requests.get with the token; Spotify only (it has _auth_manager).
                if feed_rows is None and getattr(self.spotify, '_auth_manager', None) is not None:
                    left = getattr(self.spotify, 'rate_limit_left', None)
                    try:
                        if callable(left) and left() > 0:
                            return          # rate limited: keep what is shown, ask later
                    except Exception:
                        logger.debug("queue: rate_limit_left failed", exc_info=True)
                    try:
                        j = self.spotify.ensure().queue() or {}
                        api_items = list(j.get('queue') or [])
                    except Exception:
                        logger.exception('Failed fetching /me/player/queue')
                        api_items = None
                if api_items is not None:
                    # B4: Spotify answered: what it no longer lists has played (or was
                    # removed) — drop it from the local fallback list.
                    listed = {(t.get('uri') or '') for t in api_items if isinstance(t, dict)}
                    with _LOCAL_QUEUE_LOCK:
                        # In place: a song queued meanwhile is not lost in an old list (L3-10).
                        lq = getattr(self, '_local_queue', None)
                        if isinstance(lq, list):
                            lq[:] = [lit for lit in lq if (lit.get('uri') or '') in listed]

                q = []
                provider_rows = feed_rows
                if provider_rows is None and api_items is None:
                    provider_rows = self._provider_queue_rows()
                if provider_rows is not None:
                    # The provider's own queue is the truth: no stale _local_queue entries, and
                    # no de-duplication (one song may be both queued and in the playlist).
                    q = provider_rows
                elif api_items is not None:      # B4: an empty answer is the truth too
                    def _sp_row(tr, source):
                        return {
                            'uri': tr.get('uri') or tr.get('id'), 'id': tr.get('id'), 'type': 'track',
                            'title': tr.get('name') or '',
                            'artist': ', '.join(a.get('name', '') for a in (tr.get('artists') or []) if a),
                            'album': (tr.get('album') or {}).get('name', '') if isinstance(tr.get('album'), dict) else '',
                            'dur': SpotifyFmt.fmt_duration(int(tr.get('duration_ms') or 0)),
                            'source': source,
                        }
                    # What Spotify itself reports (its queue endpoint has no paging
                    # and returns only a short list).
                    q.append({'_header': True, 'uri': None, 'title': _t('Spotify queue (from Spotify)')})
                    for t in api_items:
                        try:
                            tr = t.get('track') if isinstance(t, dict) and t.get('track') else t
                            q.append(_sp_row(tr, _t('Spotify queue')))
                        except Exception:
                            continue
                    # …then, when it can be known, the rest of the playlist/album
                    # it is playing from, marked as deduced.
                    try:
                        extra, header, self._queue_note = self._spotify_queue_continuation(api_items)
                    except Exception:
                        logger.exception('queue continuation failed')
                        extra, header, self._queue_note = [], None, ''
                    if header:
                        q.append({'_header': True, 'uri': None, 'title': header})
                    for tr in extra:
                        q.append(_sp_row(tr, 'Deduced'))
                else:
                    q = list(getattr(self, '_local_queue', []) or [])

                try:
                    if provider_rows is None:     # Spotify / no provider queue: merge with _local_queue
                        max_items = self._queue_view_limit() + 4     # + section headers
                        seen = set()
                        merged = []
                        for it in q:
                            uid = (it.get('uri') or it.get('id') or '').strip()
                            if it.get('_header'):
                                merged.append(it)
                                continue
                            if uid and uid in seen and it.get('source') != 'Deduced':
                                continue
                            merged.append(it)
                            if uid: seen.add(uid)
                            if len(merged) >= max_items:
                                break

                        # B4: _local_queue only fills in when Spotify did not answer.
                        if len(merged) < max_items and api_items is None:
                            local = list(getattr(self, '_local_queue', []) or [])
                            for lit in reversed(local):
                                if len(merged) >= max_items:
                                    break
                                luid = (lit.get('uri') or lit.get('id') or '').strip()
                                if luid and luid in seen:
                                    continue
                                merged.append(lit)
                                if luid: seen.add(luid)

                        q = merged[:max_items]
                except Exception:
                    try:
                        q = (q or [])[:50]
                    except Exception:
                        logger.debug("_sp_row: ignored exception", exc_info=True)

                try:
                    import time as _time
                    now = _time.time()
                    lc = getattr(self, '_queue_liked_cache', None)
                    if lc is None:
                        lc = self._queue_liked_cache = {}
                    ids = []
                    for it in q:
                        u = (it.get('uri') or it.get('id') or '')
                        tid = None
                        if it.get('_header') or (isinstance(u, str) and u.startswith('spotify:local:')):
                            ids.append('')      # headers and local files have no Spotify id
                            continue
                        try:
                            tid = self.spotify._normalize_track_id(u)
                        except Exception:
                            tid = None
                        if not tid and isinstance(u, str) and u:
                            tid = u.split('/')[-1].split('?')[0]
                        ids.append(tid or '')
                    # Ask Spotify only for ids not checked in the last 60 s: the
                    # view now holds hundreds of rows and refreshes every 5 s.
                    todo = list(dict.fromkeys(i for i in ids if i and (i not in lc or now - lc[i][1] > 60)))
                    if todo:
                        try:
                            res = self.spotify.check_saved_tracks(todo) or []
                            for i, r in zip(todo, res):
                                if r is not None:   # None = unknown (429/network): ask again later
                                    lc[i] = (bool(r), now)
                        except Exception:
                            logger.exception('queue liked check failed')
                    for idx, it in enumerate(q):
                        tid = ids[idx] if idx < len(ids) else ''
                        if tid and tid in lc:
                            it['liked'] = lc[tid][0]
                        else:
                            it['liked'] = bool(it.get('liked', False))
                except Exception:
                    logger.exception('Could not determine liked state for queue items')

                n_row = 0
                for it in q:       # real position: section headers take no number
                    if not it.get('_header'):
                        n_row += 1
                        it['_num'] = n_row

                def _update():
                    # Fetched before an edit of Spotify's queue started: painting it now
                    # would bring the old order back and the next edit would use it.
                    if getattr(self, "_spq_editing", False):
                        return
                    try:
                        table = None
                        try: table = self.query_one("#queue_table", DataTable)
                        except NoMatches: table = None
                        if table is None:
                            return
                        # The 5 s refresh mostly brings the same queue back: rebuilding
                        # its (up to 300) rows every time was ~1-2 % CPU with the view
                        # open. Skip it when nothing a cell shows changed, and nobody
                        # else repainted the table with other rows meanwhile.
                        sig = self._queue_paint_sig(q)
                        if (sig == getattr(table, "_q_sig", None)
                                and self._queue_paint_sig(getattr(table, "_model_rows", None) or []) == sig
                                and getattr(self, "_queue_follow_qpos", None) is None):
                            return
                        first = getattr(table, "_q_sig", None) is None
                        table._q_sig = sig
                        table.row_to_uri = {}
                        table.row_to_title = {}
                        table.row_to_id = {}
                        table._model_rows = list(q)
                        table._liked_map = {i: bool(it.get('liked')) for i, it in enumerate(q)}
                        # Same repaint as every content table: keeps the cursor and
                        # scroll across the 5 s refresh and honours the "/" filter.
                        self._repaint_rows_from_model(table)
                        self._queue_apply_follow(table)
                        if first and q and q[0].get('_header') and table.cursor_row == 0 and table.row_count > 1:
                            table.move_cursor(row=1)     # on the heading, no key did anything
                        n_real = sum(1 for it in q if not it.get('_header'))
                        note = getattr(self, '_queue_note', '') or ''
                        if not n_real:
                            note = _t("nothing comes next")
                        table._view_title = (_t("Queue · 1 song") if n_real == 1 else _t("Queue · {} songs", n_real)) + (f"  [dim]({note})[/dim]" if note else "")
                        self._refresh_table_title(table)
                    except Exception:
                        logger.exception('UI update for queue failed')

                try:
                    self.call_from_thread(_update)
                except Exception:
                    if getattr(self, '_closing', False):
                        logger.debug("queue refresh paint dropped during teardown")
                    else:
                        logger.exception("queue refresh paint: call_from_thread failed")

            except Exception:
                logger.exception('Error in _refresh_queue_table worker')

        try:
            threading.Thread(target=worker, daemon=True).start()
        except Exception:
            self._queue_refresh_running = False
            logger.exception('Could not start _refresh_queue_table thread')
