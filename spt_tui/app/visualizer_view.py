"""The "Visualizer" view (`v`): cava bars over the whole content panel.

`v` opens it in the same frame as a playlist / the Queue (title on #right's
frame, the lyrics view's song header at a fixed position, the bars below
filling the rest); `v` again or Esc leave it.
`M` (Shift+M; `m` stays Mute) switches plain bars ⇄ mirrored. Any other view
taking the panel (``_clear_right``) stops cava, so it never runs unseen.

Repaints are driven by a timer at ``visualizer_fps`` (spt_config.json, 30 by
default, 10–60; Settings > Visualizer) that reads cava's latest frame and skips identical frames.
While nothing plays, cava is SIGSTOPped and the timer slows down.
"""
from __future__ import annotations

import time


from textual.containers import Container, Vertical
from textual.widgets import Static
from rich.console import Group
from ..ui.keymap import esc as rich_escape  # Textual-safe: escapes every "[" (A5/C5)
from rich.text import Text

from ..i18n import t as _t
from .. import config
from ..ui import visualizer as viz
from ..config import logger
from .cover_mini import COVER_RETRY_S


class VisualizerMixin:
    VIS_IDLE_TICK = 0.5

    def _vis_fps(self) -> int:
        cfg = config.LOCAL_CFG if isinstance(config.LOCAL_CFG, dict) else {}
        raw = cfg.get("visualizer_fps")
        return viz.clamp_fps(viz.DEFAULT_FPS if raw is None or raw == "" else raw)

    def _vis_frame_period(self) -> float:
        """Repaint period: 1/fps, or every screen update when uncapped (0)."""
        n = self._vis_fps()
        if n == viz.UNLIMITED:
            try:
                from textual import constants as _tc
                return 1.0 / max(1, int(_tc.MAX_FPS))
            except Exception:
                return 1.0 / viz.TEXTUAL_DEFAULT_FPS
        return 1.0 / n

    def _vis_default_mirror(self) -> bool:
        """Settings > default mode: mirrored unless the config says ``bars``."""
        cfg = config.LOCAL_CFG if isinstance(config.LOCAL_CFG, dict) else {}
        return str(cfg.get("visualizer_mode") or "mirrored").strip().lower() != "bars"

    def _vis_is_mirror(self) -> bool:
        """Mirror now: Shift+M's choice for this session, else the configured default."""
        v = getattr(self, "_vis_mirror", None)
        return self._vis_default_mirror() if v is None else bool(v)

    def _apply_visualizer_mode(self, mirrored: bool) -> None:
        """Settings changed the default: it replaces any Shift+M choice and repaints a running view."""
        self._vis_mirror = bool(mirrored)
        self._vis_last_key = None

    def _apply_visualizer_fps(self) -> None:
        """Settings changed ``visualizer_fps``: a running visualizer picks it up at once (cava is
        restarted with the new framerate and the repaint timer re-armed); otherwise the next
        ``v`` reads it from the config."""
        if not getattr(self, "_vis_on", False) or getattr(self, "_vis_proc", None) is None:
            return
        self._stop_visualizer_process()
        self._vis_start_process()

    def action_toggle_visualizer(self) -> None:
        """`v`: open the visualizer, or close it (back to the menu)."""
        if getattr(self, "_vis_on", False):
            self._go_to_menu()
            return
        if not viz.find_cava():
            from ..system.platform_support import install_hint
            self._notify(_t("[b]The visualizer needs cava[/b] (not found on PATH). Install it, e.g. "
                         "[b]{}[/b], and press v again.", rich_escape(install_hint("cava"))),
                         warn=True, seconds=7.0)
            return
        self._open_visualizer()

    def action_visualizer_mirror(self) -> None:
        """`M` in the visualizer: plain bars ⇄ mirrored (bass in the middle)."""
        if not getattr(self, "_vis_on", False):
            return
        self._vis_mirror = not self._vis_is_mirror()
        self._vis_last_key = None
        self._notify(_t("[b]Visualizer:[/b] {}", "mirrored" if self._vis_mirror else "bars"))

    # ------------------------------------------------------------------ #
    # Cover art (`i`): the playing track's cover, full right panel
    # ------------------------------------------------------------------ #
    def action_toggle_cover(self) -> None:
        """`i`: show / hide the cover art of what is playing."""
        if getattr(self, "_cover_on", False):
            self._stop_cover()
            try:
                self._go_to_menu()
            except Exception:
                logger.exception("leaving the cover view failed")
            return
        if not self._images_allowed():
            return
        self._open_cover_view()

    def _images_allowed(self, quiet: bool = False) -> bool:
        """The cover view needs a terminal that draws images (terminal_caps; the visualizer does not):
        without one they do not open and the key says why."""
        from ..system import terminal_caps
        if terminal_caps.images_ok():
            return True
        if not quiet:
            self._notify(terminal_caps.blocked_notice(), warn=True, seconds=9.0)
        return False

    def _apply_images_mode(self) -> None:
        """Settings > Appearance > Images changed: decide again, close the cover if it may no longer show,
        bring back the small cover, and refresh the bottom bar / Help."""
        from ..system import terminal_caps
        from ..ui import keymap as _km
        ok = terminal_caps.caps(refresh=True).supported
        cfg = config.LOCAL_CFG if isinstance(config.LOCAL_CFG, dict) else {}
        if not ok:
            if getattr(self, "_cover_on", False):
                try:
                    self._go_to_menu()
                except Exception:
                    logger.debug("_apply_images_mode: ignored exception", exc_info=True)
            self._stop_cover()
        try:
            self._apply_mini_cover(bool(ok and cfg.get("mini_cover") is True))
        except Exception:
            logger.debug("_apply_images_mode: mini cover", exc_info=True)
        km = getattr(self, "keymap", None)
        if km is not None:
            _km.apply_to_app(self, km)

    def _open_cover_view(self) -> None:
        self._leave_lyrics_mode()
        self._new_view_token("cover", "")
        right = self._clear_right()
        right.add_class("table-view")
        right.border_title = _t("Cover")
        self._cover_box = Vertical(classes="cover_box")
        right.mount(self._cover_box)
        self._cover_on = True
        self._cover_key = None
        self._cover_size = None
        self._cover_data = None
        self._cover_gen = getattr(self, "_cover_gen", 0) + 1
        self.level = self.LVL_VIEW
        self._cover_tick()
        self._cover_timer = self.set_interval(1.0, self._cover_tick)

    def _stop_cover(self) -> None:
        """Idempotent: leave the cover view (timer stopped, in-flight loads dropped)."""
        if not getattr(self, "_cover_on", False) and getattr(self, "_cover_timer", None) is None:
            return
        self._cover_on = False
        self._cover_gen = getattr(self, "_cover_gen", 0) + 1
        t = getattr(self, "_cover_timer", None)
        self._cover_timer = None
        if t is not None:
            try:
                t.stop()
            except Exception:
                logger.debug("_stop_cover: ignored exception", exc_info=True)
        from ..ui import cover_art
        cover_art.release_images(getattr(self, "_cover_box", None))
        self._cover_box = None

    def _cover_tick(self) -> None:
        """Every second: a new track loads its cover; a resized panel redraws it."""
        if not getattr(self, "_cover_on", False):
            return
        track = getattr(self, "_bar_last_track", None)
        if not isinstance(track, dict) or not track:
            self._cover_paint_text(_t("[b]Nothing is playing.[/b]"))
            self._cover_key = None
            return
        key = str(track.get("uri") or track.get("id") or "")
        self._cover_track = track
        retry = getattr(self, "_cover_retry", None)
        if retry and retry[0] == key and time.monotonic() >= retry[1]:
            self._cover_retry = None          # a failed download is tried again (C19b)
            self._cover_key = None
        if key != getattr(self, "_cover_key", None):
            self._cover_key = key
            self._cover_data = None
            self._cover_gen += 1
            self._cover_paint_text(_t("Loading cover…"))
            import threading
            threading.Thread(target=self._cover_worker, args=(track, self._cover_gen), daemon=True).start()
            return
        if self._cover_data is not None:
            self._cover_paint()

    def _cover_worker(self, track: dict, gen: int) -> None:
        from ..ui import cover_art
        try:
            data = cover_art.load(self.spotify, track)
            err = ""
        except cover_art.CoverUnavailable as exc:
            data, err = None, str(exc)
        except Exception as exc:
            logger.warning("cover art failed: %s", type(exc).__name__)
            data, err = None, _t("could not download the cover")
            self._cover_retry = (str(track.get("uri") or track.get("id") or ""),
                                 time.monotonic() + COVER_RETRY_S)

        def done():
            if gen != getattr(self, "_cover_gen", None) or not getattr(self, "_cover_on", False):
                return        # another track, or the view was closed meanwhile
            if data is None:
                self._cover_paint_text(_t("[b]No cover:[/b] {}", rich_escape(err)))
                return
            self._cover_data = data
            self._cover_size = None
            self._cover_paint()
        try:
            self.call_from_thread(done)
        except Exception:
            logger.debug("done: ignored exception", exc_info=True)

    def _cover_set(self, widget) -> None:
        """Replace what the cover panel shows (text or the image)."""
        box = getattr(self, "_cover_box", None)
        if box is None:
            return
        try:
            from ..ui import cover_art
            cover_art.release_images(box)     # the old cover leaves the terminal too
            box.remove_children()
            box.mount(widget)
        except Exception:
            logger.exception("could not update the cover panel")

    def _cover_dims(self):
        box = getattr(self, "_cover_box", None)
        try:
            cs = box.content_size
            w, h = int(cs.width or 0), int(cs.height or 0)
        except Exception:
            w = h = 0
        return (w or 40), (h or 20)

    def _cover_paint(self) -> None:
        """Small square cover on the left, title and artist as ASCII art beside it."""
        from ..ui import cover_art
        from textual.containers import Horizontal
        track = getattr(self, "_cover_track", None)
        if getattr(self, "_cover_box", None) is None or self._cover_data is None or not track:
            return
        cols, rows = self._cover_dims()
        gfx = cover_art.graphics()
        ratio = cover_art.cell_aspect() if gfx else 2.0       # half blocks: a cell is 1 x 2 pixels
        r = max(6, min(rows, 14))
        c = round(r * ratio)
        if c > max(10, cols // 2):                              # narrow panel: shrink, keep it square
            c = max(10, cols // 2)
            r = max(4, round(c / ratio))
        sig = (cols, rows, gfx, self._cover_key)
        if sig == getattr(self, "_cover_size", None):
            return
        try:
            pic = (cover_art.make_widget(self._cover_data, classes="cover_img") if gfx
                   else Static(cover_art.render(self._cover_data, c, r)))
        except cover_art.CoverUnavailable as exc:
            self._cover_paint_text(_t("[b]No cover:[/b] {}", rich_escape(str(exc))))
            return
        # With graphics only the height is fixed: the widget derives the width from the image and the
        # terminal's real cell size, so the cover is square in pixels (a rounded cell count was not).
        pic.styles.height = r
        pic.styles.width = "auto" if gfx else c
        # A slot with explicit cells around the picture: before the image's pixel size is known an
        # "auto" width measured as the whole panel, which squeezed the text column.
        slot = Container(pic, classes="cover_slot")
        slot.styles.width, slot.styles.height = c, r
        art = cover_art.title_art(track, max(12, cols - c - 12))      # margin: the cover's real width is +-1
        info = Static(art, classes="cover_info")
        info.styles.height = r          # the separator line runs as tall as the cover
        # An explicit width (text + border + margin + padding): "auto" measured it before the cover had
        # its real width and cut the last letters of the ASCII title.
        info.styles.width = max((len(l) for l in art.plain.split("\n")), default=10) + 1 + 2 + 2 + 1
        self._cover_set(Horizontal(slot, info, classes="cover_row"))
        self._cover_size = sig

    def _cover_paint_text(self, markup: str) -> None:
        self._cover_set(Static(markup))
        self._cover_size = None

    def _vis_size(self):
        box = getattr(self, "_vis_box", None)
        w = h = 0
        try:
            cs = box.content_size
            w, h = int(cs.width or 0), int(cs.height or 0)
        except Exception:
            logger.debug("_vis_size: ignored exception", exc_info=True)
        if not w:
            w = max(20, int(getattr(self.size, "width", 100)) - 44)
        if not h:
            h = max(6, int(getattr(self.size, "height", 30)) - 12)
        return w, h

    def _open_visualizer(self) -> None:
        self._leave_lyrics_mode()
        self._new_view_token("visualizer", "")
        right = self._clear_right()           # also stops a previous cava
        right.add_class("table-view")
        right.border_title = _t("Visualizer · cava")
        self._vis_box = Static("", classes="visualizer_box")
        right.mount(self._vis_box)
        self._vis_on = True
        self._vis_last_key = None
        self._vis_proc = None
        self._vis_paints = 0
        self.level = self.LVL_VIEW
        # Start cava once the box has its real width (bars = width / 2).
        self.call_after_refresh(self._vis_start_process)

    def _vis_macos_audio_hint(self) -> None:
        """macOS, once per run: cava hears an input device (the microphone) unless
        the user's cava config picks a loopback such as BlackHole."""
        if getattr(self, "_vis_mac_hint_done", False):
            return
        self._vis_mac_hint_done = True
        from ..system.platform_support import cava_audio_hint
        hint = cava_audio_hint()
        if hint and not viz.user_input_settings().get("source"):
            self._notify(_t("[b]Visualizer on macOS:[/b] cava listens to the microphone, not to what plays. "
                            "To see the music: {}", rich_escape(hint)), seconds=12.0)

    def _vis_start_process(self) -> None:
        if not getattr(self, "_vis_on", False):
            return
        w, _ = self._vis_size()
        bars = viz.bar_count(w)
        proc = viz.CavaProcess(bars, viz.cava_fps(self._vis_fps()))
        if proc.start():
            self._vis_macos_audio_hint()
        else:
            self._vis_on = False
            self._notify(_t("[b]Visualizer:[/b] {}", rich_escape(proc.error or _t('cava failed'))), warn=True)
            try:
                self._vis_box.update(_t("[b]Visualizer unavailable:[/b] {}", rich_escape(proc.error or '')))
            except Exception:
                logger.debug("_vis_start_process: ignored exception", exc_info=True)
            return
        self._vis_proc = proc
        self._vis_width = w
        self._vis_set_timer(self._vis_frame_period())

    def _vis_set_timer(self, period: float) -> None:
        t = getattr(self, "_vis_timer", None)
        if t is not None:
            try: t.stop()
            except Exception: logger.debug("_vis_set_timer: ignored exception", exc_info=True)
        self._vis_period = period
        self._vis_timer = self.set_interval(period, self._vis_tick, pause=False)

    def _vis_tick(self) -> None:
        if not getattr(self, "_vis_on", False):
            return
        proc = getattr(self, "_vis_proc", None)
        if proc is None:
            return
        playing = bool(getattr(self, "_now_internal_is_playing", False))
        # Nothing plays: freeze cava (no CPU) and tick slowly; resume on play.
        if not playing:
            proc.pause()
            if self._vis_period != self.VIS_IDLE_TICK:
                self._vis_set_timer(self.VIS_IDLE_TICK)
        else:
            proc.resume()
            if self._vis_period != self._vis_frame_period():
                self._vis_set_timer(self._vis_frame_period())
        if not proc.alive():
            # Also when cava died without an error (killed from outside): the
            # last frame used to stay on screen for ever (C19a).
            self._vis_on = False
            self._notify(_t("[b]Visualizer stopped:[/b] {}", rich_escape(proc.error or _t('cava failed'))), warn=True)
            return
        w, h = self._vis_size()
        if abs(w - getattr(self, "_vis_width", w)) >= 4:
            # The panel was resized: restart cava with a bar count that fits.
            self._stop_visualizer_process()
            self._vis_start_process()
            return
        frame = proc.latest() or [0] * proc.bars
        top = self._vis_header_rows(w, h)
        rows = max(1, h - len(top))
        key = (viz.frame_key(frame, rows), w, h, self._vis_is_mirror(),
               tuple(t.plain for t in top))
        if key == getattr(self, "_vis_last_key", None):
            return
        self._vis_last_key = key
        bars = viz.render_bars(frame, rows=rows, width=w, accent=self._accent_hex(),
                               mirror=self._vis_is_mirror())
        # Exactly the box height, one row per Text (as the karaoke view): the
        # song header never moves, the bars take what is left.
        self._vis_rows = top + bars
        self._vis_header_count = len(top)
        self._vis_box.update(Group(*self._vis_rows), layout=False)
        self._vis_paints += 1

    VIS_MIN_BAR_ROWS = 4

    def _vis_header_rows(self, w: int, h: int):
        """The lyrics view's song header (same figlet title/artist, colours and
        narrow-terminal fallback), memoised per song and size, + a spacer."""
        title = self._vis_title(header=True)
        cache_key = (title, w, h)
        cached = getattr(self, "_vis_head_cache", None)
        if cached and cached[0] == cache_key:
            return cached[1]
        head = self._header_rows(big=True, title=title, width=w)
        if len(head) + 1 + self.VIS_MIN_BAR_ROWS > h:
            head = self._header_rows(big=False, title=title, width=w)
        rows = head + [Text("")]
        if len(rows) + self.VIS_MIN_BAR_ROWS > h:
            rows = head[:1]
        self._vis_head_cache = (cache_key, rows)
        return rows

    def _vis_title(self, header: bool = False) -> str:
        """"Song — Artist" of what plays (``header``: without the paused tag,
        so the big title does not re-render on play/pause)."""
        item = getattr(self, "_bar_last_track", None) or {}
        name = item.get("name") or ""
        artists = ", ".join(a.get("name", "") for a in (item.get("artists") or []) if isinstance(a, dict))
        if not name:
            return _t("Nothing playing")
        state = "" if header or getattr(self, "_now_internal_is_playing", False) else _t("  (paused)")
        return f"{name} — {artists}{state}" if artists else f"{name}{state}"

    def _stop_visualizer_process(self) -> None:
        t = getattr(self, "_vis_timer", None)
        if t is not None:
            try: t.stop()
            except Exception: logger.debug("_stop_visualizer_process: ignored exception", exc_info=True)
            self._vis_timer = None
        p = getattr(self, "_vis_proc", None)
        self._vis_proc = None
        if p is not None:
            try:
                p.stop()
            except Exception:
                logger.exception("stopping cava failed")

    def _stop_visualizer(self) -> None:
        """Idempotent: leave the visualizer (cava killed, timer stopped)."""
        self._stop_cover()      # every view change goes through here (_clear_right)
        if not getattr(self, "_vis_on", False) and getattr(self, "_vis_proc", None) is None:
            return
        self._vis_on = False
        self._stop_visualizer_process()
        self._vis_box = None
