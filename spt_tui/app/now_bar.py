"""Now Playing bar and lyrics header rendering: title/artist line, ASCII-art banner, mode badges and the progress bar."""

from __future__ import annotations

import threading
from typing import List, Optional
from textual.widgets import Static
from ..ui.keymap import esc as rich_escape  # Textual-safe: escapes every "[" (A5/C5)
from rich.text import Text
from rich.cells import cell_len
try:
    import pyfiglet
except Exception:
    pyfiglet = None
from ..config import logger
from ..constants import USE_ASCII
from ..providers.spotify_fmt import SpotifyFmt
from ..i18n import t as _t
from ..ui.widgets import update_if_changed
from textual.css.query import QueryError
from textual.app import ScreenStackError


def _np_update(widget, text: str) -> None:
    """Now Playing line: rewritten only when its text changed (the 0.5 s tick
    repainted the three lines, ~800 bytes to the terminal twice a second, even
    with nothing playing)."""
    update_if_changed(widget, text)


class NowBarMixin:
    """Header and Now Playing bar painting (part of PlaybackMixin)."""

    # Only draw the ASCII-art artist banner when the panel is at least this
    # big; below it we fall back to the plain one-line header.
    _LYRICS_ART_MIN_W = 72
    _LYRICS_ART_MIN_H = 26
    _LYRICS_ART_MAX_CHARS = 16

    def _lyrics_panel_width(self) -> int:
        """Content width (columns) available for the lyrics text."""
        for widget_getter in (
            lambda: getattr(self, "lyrics_box", None),
            lambda: self.query_one("#right"),
        ):
            try:
                widget = widget_getter()
                if widget is not None:
                    cs = getattr(widget, "content_size", None)
                    w = int(getattr(cs, "width", 0) or 0) if cs else 0
                    if w > 0:
                        return w
            except Exception:
                logger.debug("_lyrics_panel_width: ignored exception", exc_info=True)
        try:
            return max(10, int(getattr(self.size, "width", 80) or 80) - 44)
        except Exception:
            return 60

    def _header_parts(self, big: bool = True, title: Optional[str] = None,
                      width: Optional[int] = None):
        """What the song header is made of, as ``[("art", lines, colour) |
        ("line", markup), ...]``: figlet title / artist blocks (each one a
        rectangle: all its lines the same width, NOT yet positioned) when
        there is room, one plain line otherwise. ``title`` is "Song — Artist";
        by default the lyrics view's current one. Single source for the string
        header (``_render_header``) and the row header (``_header_rows``)."""
        title = (self._lyrics_title if title is None else title) or ""
        name = title
        artists = ""
        if " — " in title:
            try:
                name, artists = title.split(" — ", 1)
            except Exception:
                name, artists = title, ""
        artist_main = (artists or name or "").split(",")[0].strip()
        song = name.strip()

        w = int(width) if width else self._lyrics_panel_width()
        try:
            h = int(getattr(self.size, "height", 0) or 0)
        except Exception:
            h = 0

        if big and pyfiglet is not None and w >= self._LYRICS_ART_MIN_W and h >= self._LYRICS_ART_MIN_H:
            # Song title in ASCII art (primary); artist in art too when the
            # title is short enough and there is vertical room, else as a line.
            title_art = self._ascii_art_block(song, w) if song else None
            artist_art = self._ascii_art_block(artist_main, w) if artist_main else None

            def _nlines(a):
                return len(a) if a else 0

            # Keep ~14 lines free for the lyrics themselves.
            room_for_both = (
                title_art and artist_art
                and (_nlines(title_art) + _nlines(artist_art)) <= max(0, h - 14)
            )
            acc = self._accent_hex()
            from ..ui.theming import role as _role
            big = _role("lyrics")          # colour role "lyrics" (§4.11; the yellow by default)
            if room_for_both:
                return [("art", title_art, big), ("art", artist_art, acc)]
            if title_art:
                sub = [("line", f"[dim]{rich_escape(artist_main)}[/dim]")] if artist_main else []
                return [("art", title_art, big)] + sub
            if artist_art:
                sub = [("line", f"[dim]{rich_escape(song)}[/dim]")] if song else []
                return [("art", artist_art, acc)] + sub

        # Fallback (small terminal or no pyfiglet): plain one-line header.
        disp = title or artist_main
        return [("line", f"[b][underline]{rich_escape(disp)}[/underline][/b]")]

    @staticmethod
    def _art_shift(lines, width: int) -> int:
        """Left offset that centres the rectangle ``lines`` in ``width``."""
        return max(0, (int(width) - max((cell_len(ln) for ln in lines), default=0)) // 2)

    def _render_header(self, big: bool = True, title: Optional[str] = None,
                       width: Optional[int] = None) -> str:
        """The song header of the lyrics view (also the Visualizer's) as
        markup: figlet title / artist when there is room, one line otherwise.
        ``title`` is "Song — Artist"; by default the lyrics view's current one."""
        w = int(width) if width else self._lyrics_panel_width()
        out = []
        art = False
        for part in self._header_parts(big, title, width):
            if part[0] == "art":
                art = True
                _, lines, colour = part
                shift = self._art_shift(lines, w)
                body = "\n".join(rich_escape(" " * shift + ln + " " * max(0, w - shift - cell_len(ln)))
                                 for ln in lines)
                out.append(f"[b][{colour}]{body}[/{colour}][/b]")
            else:
                out.append(part[1])
        return "\n".join(out) + ("\n" if art else "")

    def _header_rows(self, big: bool = True, title: Optional[str] = None,
                     width: Optional[int] = None):
        """The header as one no-wrap, cropped ``Text`` per row, for the fixed
        frames (karaoke, visualizer). Each figlet block is centred AS A UNIT on
        ``width`` (every row gets the same left offset, written as real spaces
        and with ``justify="left"``): Rich's own ``justify="center"`` strips the
        trailing spaces of every row and re-centres it, which moved each row by
        a different amount and the whole block off-centre. Plain lines (the
        small-terminal fallback, the artist sub-line) are centred by Rich."""
        from rich.text import Text
        w = int(width) if width else self._lyrics_panel_width()
        rows = []
        for part in self._header_parts(big, title, width):
            if part[0] == "art":
                _, lines, colour = part
                shift = self._art_shift(lines, w)
                for ln in lines:
                    t = Text(" " * shift + ln + " " * max(0, w - shift - cell_len(ln)),
                             style=f"bold {colour}", justify="left", no_wrap=True, overflow="crop")
                    rows.append(t)
            else:
                t = Text.from_markup(part[1])
                t.justify, t.no_wrap, t.overflow = "center", True, "crop"
                rows.append(t)
        return rows

    def _ascii_art_block(self, text: str, width: int) -> Optional[List[str]]:
        """Figlet art of ``text`` as a RECTANGLE: trailing blanks trimmed to
        measure it, then every line padded on the right to the widest one (not
        positioned: callers centre the whole block). None if it won't fit.

        Memoised by (text, width): building a Figlet costs ~2 ms and the
        lyrics view asks for the same header on every tick (10 Hz in karaoke).
        """
        cache = getattr(self, "_figlet_cache", None)
        if cache is None:
            cache = self._figlet_cache = {}
        key = (text, int(width))
        if key in cache:
            return cache[key]
        out = self._ascii_art_uncached(text, width)
        if len(cache) > 64:
            cache.clear()
        cache[key] = out
        return out

    def _ascii_art_uncached(self, text: str, width: int) -> Optional[List[str]]:
        try:
            try:
                fig = pyfiglet.Figlet(font="small", width=max(20, width))
            except Exception:
                fig = pyfiglet.Figlet(width=max(20, width))
            raw = fig.renderText(text)
        except Exception:
            logger.exception("pyfiglet render failed")
            return None
        lines = [ln.rstrip() for ln in raw.split("\n")]
        while lines and not lines[0].strip():
            lines.pop(0)
        while lines and not lines[-1].strip():
            lines.pop()
        if not lines:
            return None
        block_w = max(cell_len(ln) for ln in lines)
        if block_w > width:
            return None  # too wide -> caller falls back to plain header
        return [ln + " " * (block_w - cell_len(ln)) for ln in lines]

    def _np_line_width(self, bar_right_len: int = 0, avail: int = 0) -> int:
        """Cells available on the Now Playing title line: the title widget's
        own content width; before layout, the bar's width; last, a guess."""
        try:
            cs = getattr(self.query_one("#np_title", Static), "content_size", None)
            w = int(getattr(cs, "width", 0) or 0) if cs is not None else 0
            if w > 0:
                return w
        except (QueryError, ScreenStackError):
            logger.debug("_np_line_width: ignored exception", exc_info=True)
        if bar_right_len > 0:
            return int(bar_right_len)
        return max(24, int(avail or 0))

    @staticmethod
    def _fit_cells(text: str, width: int) -> str:
        """``text`` cut to ``width`` terminal cells, ending in "…" if cut."""
        s = str(text or "")
        width = max(1, int(width))
        if cell_len(s) <= width:
            return s
        out, used = [], 0
        for ch in s:
            w = cell_len(ch)
            if used + w > width - 1:
                break
            out.append(ch); used += w
        return "".join(out).rstrip() + "…"

    @staticmethod
    def _np_mode_indicators(repeat_state: str, shuffle_on: bool):
        """Repeat / Shuffle indicators for the Now Playing line: (plain text for measuring,
        markup for painting). Active = bold, inactive = dim; repeat-one carries a small ¹."""
        if USE_ASCII:
            rep = {'track': 'one', 'context': 'all'}.get(repeat_state, 'off')
            shf = 'on' if shuffle_on else 'off'
        else:
            rep = {'track': '↻¹', 'context': '↻'}.get(repeat_state, '↻')
            shf = '⇄'
        rep_on = repeat_state in ('track', 'context')
        def tag(txt, on):
            return f"[b]{txt}[/b]" if on else f"[dim]{txt}[/dim]"
        plain = _t("Repeat: {}  Shuffle: {}", rep, shf)
        markup = _t("Repeat: {}  Shuffle: {}", tag(rep, rep_on), tag(shf, shuffle_on))
        return plain, markup

    def _rate_limit_badge(self):
        """(plain, markup) shown before Repeat/Shuffle while Spotify's 429 cooldown
        runs (spt_tui/providers/spotify.py note_rate_limited), so a quiet bar does
        not look like a hang; ("", "") otherwise."""
        left = getattr(getattr(self, "spotify", None), "rate_limit_left", None)
        try:
            secs = int(round(float(left()))) if callable(left) else 0
        except Exception:
            secs = 0
        if secs <= 0:
            return "", ""
        txt = _t("Spotify paused {} s", secs)
        icon = "!" if USE_ASCII else "⧗"
        return f"{icon} {txt}  ", f"[$warning]{icon} {rich_escape(txt)}[/]  "

    def _np_full_bar_width(self) -> int:
        try:
            bar = self.query_one("#np_bar_full", Static)
            cs = getattr(bar, "content_size", None)
            if cs is not None:
                w = int(getattr(cs, "width", 0) or 0)
            else:
                w = int(getattr(bar.size, "width", 0) or 0)
            if w > 0: return max(1, w)
        except (QueryError, ScreenStackError): logger.debug("_np_full_bar_width: ignored exception", exc_info=True)
        try:
            scr_w = int(getattr(self.size, "width", 100) or 100)
        except Exception:
            scr_w = 100
        return max(10, scr_w - 20)

    def _progress_components(self, pos_ms: int, dur_ms: int, width: int) -> tuple[str, str, str]:
        width = max(1, int(width))
        if dur_ms <= 0:
            left, right = "0:00", "0:00"
            empty = "-" if USE_ASCII else "░"
            return left, (empty * width)[:width], right
        frac = max(0.0, min(1.0, float(pos_ms) / float(dur_ms)))
        filled = max(0, min(width, int(round(frac * width))))
        fill  = "#" if USE_ASCII else "█"
        empty = "-" if USE_ASCII else "░"
        inside = (fill * filled) + (empty * (width - filled))
        if len(inside) != width:
            inside = (inside + empty * width)[:width]
        left = SpotifyFmt.fmt_duration(pos_ms)
        right = SpotifyFmt.fmt_duration(dur_ms)
        return left, inside, right

    def _update_now_bar(self) -> None:

        lock = getattr(self, "_now_worker_lock", None)
        if lock is None:
            self._now_worker_lock = threading.Lock(); lock = self._now_worker_lock

        if not lock.acquire(blocking=False):
            return

        def _now_worker():
            try:
                # Paint from cached state only. The authoritative network refresh
                # lives in _sync_playback (1.5s); this 0.5s tick must never do I/O
                # (it used to call get_playback() every tick — redundant traffic).
                try:
                    item = getattr(self, '_bar_last_track', None)
                    dur_ms = int(getattr(self, '_now_internal_dur_ms', 0) or 0)
                    is_playing = bool(getattr(self, '_now_internal_is_playing', False))
                    pos_ms = self._cached_pos_ms()
                except Exception:
                    logger.exception("Error computing internal now-bar state")
                    item, pos_ms, dur_ms, is_playing = None, 0, 0, False

                def paint():
                    try:
                        # The separators next to the covers (cover view, Now
                        # Playing) are lit only while something plays.
                        try:
                            if self.has_class("-playing") != is_playing:
                                self.set_class(is_playing, "-playing")
                        except Exception:
                            logger.debug("paint: -playing class", exc_info=True)
                        feed = getattr(self, "_mpris_feed", None)
                        if callable(feed):
                            try:
                                feed(item, pos_ms, dur_ms, is_playing)
                            except Exception:
                                logger.debug("paint: mpris feed", exc_info=True)
                        try:
                            w = int(getattr(self.size, "width", 100) or 100)
                        except Exception:
                            w = 100
                        avail = max(24, w - 20)
                        try:
                            bar_width = int(self._np_full_bar_width() or 0)
                        except Exception:
                            bar_width = 0
                        bar_right_len = max(0, bar_width)
                        if item:
                            name = (item.get("name") or item.get("title") or
                                    (item.get("track") or {}).get("name") or
                                    (item.get("episode") or {}).get("name") or _t("(no title)"))

                            artists = ""
                            try:
                                if (item.get("type") or "").lower() == "episode":
                                    show = (item.get("show") or {})
                                    artists = show.get("name") or item.get("publisher") or ""
                                else:
                                    if item.get("artists"):
                                        artists = ", ".join(a.get("name", "") for a in item.get("artists", []) if a)
                                    else:
                                        tr = item.get("track") or item.get("episode") or {}
                                        if tr.get("artists"):
                                            artists = ", ".join(a.get("name", "") for a in tr.get("artists", []) if a)
                            except Exception:
                                artists = ""

                            raw_title = _t("Now Playing: {}", name)
                            if artists:
                                raw_title = _t("Now Playing: {} — {}", name, artists)
                            repeat_state = getattr(self, '_now_repeat_state', 'off') or 'off'
                            shuffle_on = bool(getattr(self, '_now_shuffle', False))
                            labeled, labeled_markup = self._np_mode_indicators(repeat_state, shuffle_on)
                            badge, badge_markup = self._rate_limit_badge()
                            if badge:
                                labeled, labeled_markup = badge + labeled, badge_markup + labeled_markup
                            if getattr(self.spotify, "name", None) == "spotify":
                                # Attribution (Developer Policy II.4.1): who supplies the song.
                                labeled, labeled_markup = "Spotify  " + labeled, "[b]Spotify[/b]  " + labeled_markup

                            # The indicators sit flush with the right edge of the
                            # line, which is the same edge as the progress bar's
                            # closing "]" and the total time. Measured in terminal
                            # cells (not len(): wide glyphs), with the title cut
                            # with "…" so it never pushes the indicators.
                            line_w = self._np_line_width(bar_right_len, avail)
                            icon_len = cell_len(labeled)
                            ell = self._fit_cells(raw_title, max(1, line_w - icon_len - 1))
                            pad = max(1, line_w - cell_len(ell) - icon_len)
                            title_line = f"[b]{rich_escape(ell)}[/b]" + (" " * pad) + labeled_markup
                        else:
                            title_line = _t("[dim]Now Playing: —[/dim]")
                        if getattr(self, "np_title", None) is not None:
                            _np_update(self.np_title, title_line)

                        bar_width = self._np_full_bar_width()
                        if dur_ms > 0:
                            _, bar_str, _ = self._progress_components(pos_ms, dur_ms, bar_width)
                        else:
                            empty = "-" if USE_ASCII else "░"
                            bar_str = empty * bar_width
                        if getattr(self, "np_bar_full", None) is not None:
                            try:
                                _np_update(self.np_bar_full, str(bar_str))
                            except Exception:
                                try:
                                    self.np_bar_full.update(Text(bar_str))
                                except Exception:
                                    logger.exception("NowBar paint: failed to update np_bar_full")

                        left_time  = SpotifyFmt.fmt_duration(pos_ms) if dur_ms > 0 else "--:--"
                        right_time = SpotifyFmt.fmt_duration(dur_ms) if dur_ms > 0 else "--:--"
                        line_width = len(bar_str) if bar_str else max(20, w - 20)
                        spaces = max(1, line_width - len(left_time) - len(right_time))
                        times_line = left_time + (" " * spaces) + right_time
                        if getattr(self, "np_times", None) is not None:
                            try:
                                _np_update(self.np_times, str(times_line))
                            except Exception:
                                try:
                                    self.np_times.update(Text(times_line))
                                except Exception:
                                    logger.exception("NowBar paint: failed to update np_times")

                        try:
                            wrap = self.query_one("#now_wrap")
                            if is_playing and dur_ms > 0: wrap.add_class("-playing")
                            else: wrap.remove_class("-playing")
                        except (QueryError, ScreenStackError): logger.debug("paint: ignored exception", exc_info=True)
                    except Exception:
                        logger.exception("The bottom bar could not be painted (Now Playing)")

                try:
                    if inline:
                        paint()
                    else:
                        self.call_from_thread(paint)
                except Exception:
                    if getattr(self, '_closing', False):
                        logger.debug("now-bar paint dropped during teardown")
                    else:
                        logger.exception("now-bar paint: call_from_thread failed")
            finally:
                try:
                    lock.release()
                except Exception:
                    logger.debug("paint: ignored exception", exc_info=True)

        # This only reads cached state (no I/O): from the UI thread (the 0.5 s
        # tick) it paints right here. A thread per tick was 2 threads/s for nothing.
        inline = threading.get_ident() == getattr(self, "_thread_id", None)
        if inline:
            _now_worker()
            return
        try:
            threading.Thread(target=_now_worker, daemon=True).start()
        except Exception:
            # No thread (limit / memory): the lock would stay taken and the bar
            # never update again (L3-11).
            lock.release()
            logger.exception("now-bar worker could not start")
