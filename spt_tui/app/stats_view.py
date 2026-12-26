"""Library > Listening Stats: what the local history (spt_tui/library/history.py) says.

A scrollable text view: a tab bar with the periods, the totals as big numbers,
streaks and averages, the last 14 days and the hours of the day as bar charts,
the days of the week, the providers and the top tracks / artists / albums.
``←`` / ``→`` (or ``1``-``4``) change the period and never leave the view.
Everything is computed from ``history.jsonl``; nothing is fetched or sent.
"""

from __future__ import annotations

import threading
from typing import List, Tuple

from textual.widgets import Static

from ..library import history
from ..config import logger
from ..i18n import t
from ..ui.keymap import esc
from ..ui.widgets import HelpScroll

STATS_ENTRY = "Listening Stats"
_BLOCKS = " ▁▂▃▄▅▆▇█"
_WEEKDAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
_BAR_W = 16
STATS_MAX_W = 128     # wider panels centre a block this wide (see #stats_text in the app CSS)


def fmt_time(ms: int) -> str:
    minutes = int(ms // 60000)
    h, m = divmod(minutes, 60)
    if h >= 48:
        return f"{h // 24} d {h % 24} h"
    return f"{h} h {m:02d} min" if h else f"{m} min"


def spark(values: List[int]) -> str:
    top = max(values) if values else 0
    if top <= 0:
        return _BLOCKS[1] * len(values)
    return "".join(_BLOCKS[max(1, round(v / top * 8))] if v else _BLOCKS[0] for v in values)


def _bar(n: int, top: int, width: int = _BAR_W) -> str:
    return "█" * max(1, round(n / top * width)) if top > 0 and n > 0 else ""


def _label(row: dict, field: str) -> str:
    """A name of a top row; "Unknown artist" (a song with no artist) in the UI
    language (history flags it with ``<field>_unknown``, F3B-22)."""
    text = str(row.get(field) or "")
    return t(text) if row.get(f"{field}_unknown") else text


def _clip(text: str, width: int) -> str:
    return text if len(text) <= width else text[: max(1, width - 1)] + "…"


def _columns(values: List[int], rows: int = 4, col_w: int = 2, gap: int = 1) -> List[str]:
    """A vertical bar chart ``rows`` lines tall (top line first), eighths precise."""
    top = max(values) if values else 0
    lines = []
    for row in range(rows, 0, -1):
        cells = []
        for v in values:
            eighths = round(v / top * rows * 8) if top > 0 else 0
            if v and eighths == 0:
                eighths = 1
            fill = max(0, min(8, eighths - (row - 1) * 8))
            cells.append(_BLOCKS[fill] * col_w)
        lines.append((" " * gap).join(cells))
    return lines


def _cell_len(markup: str) -> int:
    from textual.content import Content
    return Content.from_markup(markup).cell_length


def _side(left: List[str], right: List[str], left_w: int, gap: int = 3) -> List[str]:
    """Two blocks of markup lines next to each other (``left`` padded to ``left_w`` cells)."""
    out = []
    for i in range(max(len(left), len(right))):
        a = left[i] if i < len(left) else ""
        b = right[i] if i < len(right) else ""
        out.append((a + " " * max(0, left_w - _cell_len(a)) + " " * gap + b) if b else a)
    return out


def _tiles(cards: List[Tuple[str, str]], width: int) -> List[str]:
    """The totals as framed tiles (value on top, label under it), wrapped to ``width``."""
    rows: List[List[Tuple[str, str, int]]] = [[]]
    used = 0
    for value, label in cards:
        label = t(label)
        w = max(len(value), len(label)) + 4
        if rows[-1] and used + w + 1 > width - 2:
            rows.append([]); used = 0
        rows[-1].append((value, label, w)); used += w + 1
    out: List[str] = []
    for row in rows:
        top = mid = low = bot = "  "
        for value, label, w in row:
            inner = w - 2
            top += f"[$text-muted]╭{'─' * inner}╮[/] "
            mid += f"[$text-muted]│[/][b $primary]{esc(value.center(inner))}[/][$text-muted]│[/] "
            low += f"[$text-muted]│{esc(label.center(inner))}│[/] "
            bot += f"[$text-muted]╰{'─' * inner}╯[/] "
        out += [top.rstrip(), mid.rstrip(), low.rstrip(), bot.rstrip()]
    return out


def _title(text: str, width: int) -> str:
    text = t(text)
    rule = "─" * max(2, width - len(text) - 3)
    return f"[b $secondary]{esc(text)}[/] [$text-muted]{rule}[/]"


def tabs_markup(period: str, width: int = 0) -> str:
    """The period tabs. When they do not fit, only the active one keeps its name."""
    labels = [t(lab) for _k, lab, _d in history.PERIODS]
    full = not width or sum(len(lab) + 5 for lab in labels) + 1 <= width
    parts = []
    for i, ((k, _lab, _d), lab) in enumerate(zip(history.PERIODS, labels), 1):
        lab = esc(lab)
        if k == period:
            parts.append(f"[b $background on $primary] {i} {lab} [/]")
        else:
            parts.append(f"[$text-muted] {i} {lab} [/]" if full else f"[$text-muted] {i} [/]")
    return "[$text-muted]‹[/]" + "[$text-muted]│[/]".join(parts) + "[$text-muted]›[/]"


def _days_word(n: int) -> str:
    return f"{n} {t('day') if n == 1 else t('days')}"


def stats_markup(st: dict, width: int = 80) -> str:
    """The whole view as Textual markup."""
    avail = int(width or 80)
    width = max(50, avail)
    out = [tabs_markup(st.get("period") or "", width), ""]
    plays = int(st.get("plays") or 0)
    if not plays:
        # Wrapped to the block's width: one unwrapped line made #stats_text (width: auto)
        # wider than the panel, so the empty view was cut off on the right and not centred.
        import textwrap
        note = t("A track counts once you have heard half of it (or four minutes), "
                 "whichever provider plays it. The history stays on this computer "
                 "(history.jsonl in the data folder); turn it off in "
                 "Settings > Scrobbling & stats.")
        wrap_w = min(max(20, avail), 72)     # the real width: a narrow panel cut the 50-column floor
        out += [f"[b]{esc(t('Nothing played in this period yet.'))}[/b]", ""]
        out += ["[$text-muted]" + esc(line) + "[/]" for line in textwrap.wrap(note, wrap_w)]
        return "\n".join(out)

    # --- totals ---------------------------------------------------------- #
    out.append(_title("Overview", width))
    out += _tiles([(str(plays), "plays"), (fmt_time(st.get("total_ms") or 0), "listened"),
                   (str(st.get("unique_tracks") or 0), "tracks"),
                   (str(st.get("unique_artists") or 0), "artists"),
                   (str(st.get("active_days") or 0), "days with music")], width)
    facts = []
    active = int(st.get("active_days") or 0)
    if active:
        facts.append(f"[b]{plays / active:.1f}[/b] {esc(t('plays'))} {esc(t('per active day'))}")
    if st.get("streak"):
        facts.append(f"{esc(t('current streak'))} [b]{esc(_days_word(int(st['streak'])))}[/b]")
    if st.get("best_streak"):
        facts.append(f"{esc(t('best streak'))} [b]{esc(_days_word(int(st['best_streak'])))}[/b]")
    if facts and width >= 84:
        out.append("  " + "  [$text-muted]·[/]  ".join(facts))
    else:
        out += ["  " + f for f in facts]
    for key, label in (("top_tracks", "top track"), ("top_artists", "top artist")):
        rows = st.get(key) or []
        if rows:
            share = round(rows[0]["plays"] / plays * 100)
            out.append(f"  [$text-muted]{esc(t(label))}[/] [b]{esc(_clip(_label(rows[0], 'name'), max(10, min(44, width - 46))))}[/b]"
                       f" [$text-muted]· {share}% {esc(t('of your plays'))}[/]")
    out.append("")

    # --- last 14 days / hours ------------------------------------------- #
    days = st.get("days") or []
    if days and any(n for _d, n in days):
        counts = [n for _d, n in days]
        best = max(range(len(days)), key=lambda i: counts[i])
        out.append(_title("Last 14 days", width))
        col_w = max(2, min(5, (width - 4) // len(days) - 1))
        tall = 6 if width >= 100 else 4
        lines = _columns(counts, rows=tall, col_w=col_w)
        cell = col_w + 1
        for ln in lines:
            # the best day in the accent colour, the rest in the primary one
            a, b = best * cell, best * cell + col_w
            out.append(f"  [$primary]{ln[:a]}[/][$accent]{ln[a:b]}[/][$primary]{ln[b:]}[/]")
        labels = []
        for i, (d, _n) in enumerate(days):
            lab = d[8:10].center(col_w) if col_w >= 2 else d[9:10]
            labels.append(f"[b $accent]{lab}[/]" if i == len(days) - 1 else f"[$text-muted]{lab}[/]")
        out.append("  " + " ".join(labels))
        out.append(f"  [$text-muted]{esc(t('best day'))}[/] [b $accent]{esc(days[best][0][8:10])}/{esc(days[best][0][5:7])}[/]"
                   f" [$text-muted]· {counts[best]} {esc(t('plays'))}[/]")
        out.append("")
    hours = st.get("hours") or []
    if any(hours):
        peak = max(range(24), key=lambda h: hours[h])
        col_w = max(1, min(3, (width - 4) // 24 - 1))
        gap = 1 if width >= 52 else 0
        out.append(_title("Hours of the day", width))
        cell = col_w + gap
        for ln in _columns(hours, rows=5 if width >= 100 else 4, col_w=col_w, gap=gap):
            a, b = peak * cell, peak * cell + col_w
            out.append(f"  [$primary]{ln[:a]}[/][$accent]{ln[a:b]}[/][$primary]{ln[b:]}[/]")
        step = 3 if cell * 3 >= 3 else 6
        marks = "".join(f"{h:02d}".ljust(cell * step) for h in range(0, 24, step)).rstrip()
        out.append("  [$text-muted]" + marks + "[/]")
        out.append(f"  [$text-muted]{esc(t('you listen most around'))} {peak:02d}:00[/]")
        out.append("")

    # --- days of the week / providers ------------------------------------ #
    weekdays = st.get("weekdays") or []
    provs = st.get("providers") or []
    two = width >= 110
    half = (width - 3) // 2 if two else width
    left: List[str] = []
    right: List[str] = []
    if any(weekdays):
        left.append(_title("Days of the week", half))
        top = max(weekdays)
        bw = max(10, min(40, half - 14))
        best_wd = max(range(7), key=lambda i: weekdays[i])
        for i, (name, n) in enumerate(zip(_WEEKDAYS, weekdays)):
            col = "$accent" if i == best_wd else "$primary"
            left.append(f"  [$text-muted]{esc(t(name).ljust(4))}[/][{col}]{_bar(n, top, bw).ljust(bw)}[/] {n:>4}")
    if len(provs) > 1:
        right.append(_title("Providers", half))
        top = provs[0][1]
        name_w = max(len(str(name)) for name, _n in provs) + 2
        bw = max(8, min(40, half - name_w - 14))
        for name, n in provs:
            right.append(f"  {esc(str(name).ljust(name_w))}[$primary]{_bar(n, top, bw).ljust(bw)}[/] {n:>4}"
                         f" [$text-muted]{round(n / plays * 100):>3}%[/]")
    if two and left and right:
        out += _side(left, right, half) + [""]
    else:
        for block in (left, right):
            if block:
                out += block + [""]

    # --- tops ------------------------------------------------------------ #
    def section(title: str, rows: List[dict], sub: str, w: int) -> List[str]:
        if not rows:
            return []
        show_time = w >= 64
        name_w = max(18, min(40, w - 62)) if show_time else max(12, w - 30)
        sub_w = max(0, min(28, w - name_w - 44))
        bar_w = _BAR_W if w >= 64 else 8
        lines = [_title(title, w)]
        top = rows[0]["plays"]
        for i, r in enumerate(rows, 1):
            name = _clip(_label(r, "name"), name_w)
            rank = f"[b $accent]{i:>2}[/]" if i == 1 else (f"[b $primary]{i:>2}[/]" if i <= 3 else f"[$text-muted]{i:>2}[/]")
            time_txt = fmt_time(r["ms"]) if show_time and r.get("ms") else ""
            extra = ""
            if sub and sub_w >= 8 and r.get(sub):
                extra = f"  [$text-muted]{esc(_clip(_label(r, sub), sub_w))}[/]"
            lines.append(f"  {rank} [b]{esc(name.ljust(name_w))}[/] "
                         f"[$primary]{_bar(r['plays'], top, bar_w).ljust(bar_w)}[/] {r['plays']:>4}"
                         + (f" [$text-muted]{esc(time_txt.rjust(11))}[/]" if show_time else "") + extra)
        return lines

    out += section("Top tracks", st.get("top_tracks") or [], "artist", width) + [""]
    if width >= 120:
        half = (width - 3) // 2
        a = section("Top artists", st.get("top_artists") or [], "", half)
        b = section("Top albums", st.get("top_albums") or [], "", half)
        out += (_side(a, b, half) if a and b else (a or b)) + [""]
    else:
        out += section("Top artists", st.get("top_artists") or [], "", width) + [""]
        out += section("Top albums", st.get("top_albums") or [], "artist", width) + [""]
    return "\n".join(ln for ln in out).rstrip("\n")


class StatsScroll(HelpScroll):
    """The stats text; 1-4 pick the period (handled here so they win over the app keys)."""

    BINDINGS = [(str(i), f"period({i})", lab) for i, (_k, lab, _d) in enumerate(history.PERIODS, 1)]

    def action_period(self, index: int) -> None:
        self.app._stats_set_period(history.PERIODS[int(index) - 1][0])

    def on_resize(self, event) -> None:
        # The charts and the top lists are laid out for a width: repaint.
        try:
            self.app._stats_repaint()
        except Exception:
            logger.debug("stats: repaint on resize failed", exc_info=True)


class StatsMixin:
    _stats_period = "week"
    _stats_last = None

    def action_show_stats(self) -> None:
        self._open_stats()

    def _open_stats(self) -> None:
        self._leave_lyrics_mode()
        right = self._clear_right()
        # Through _new_view_token: it also drops an armed "Ctrl+D again" notice (F3E-7).
        self._new_view_token("stats", self._stats_period)
        try:
            right.add_class("table-view")
            right.border_title = t("Listening Stats  (←→ / 1-4 period · ↑↓ scroll · Esc close)")
        except Exception:
            logger.debug("_open_stats: frame not styled", exc_info=True)
        self._stats_last = None
        self.stats_scroll = StatsScroll(
            Static(tabs_markup(self._stats_period, 60) + f"\n\n[$text-muted]{esc(t('Reading your history…'))}[/]",
                   markup=True, id="stats_text"), id="stats_scroll")
        self._mount_in_right(right, self.stats_scroll, after_mount=self._stats_mounted)
        self.level = self.LVL_VIEW

    def _stats_mounted(self) -> None:
        try:
            self.stats_scroll.focus()
        except Exception:
            logger.debug("stats view: could not focus", exc_info=True)
        self._stats_load()

    def _stats_focused(self, widget) -> bool:
        """True when ``widget`` is the stats view (or inside it)."""
        sc = getattr(self, "stats_scroll", None)
        if sc is None or not sc.is_attached:
            return False
        node = widget
        while node is not None:
            if node is sc:
                return True
            node = getattr(node, "parent", None)
        return False

    def _stats_step_period(self, step: int) -> None:
        """← / →: the previous / next period, wrapping around."""
        keys = [k for k, _lab, _d in history.PERIODS]
        cur = keys.index(self._stats_period) if self._stats_period in keys else 0
        self._stats_set_period(keys[(cur + step) % len(keys)])

    def _stats_set_period(self, period: str) -> None:
        if period == self._stats_period and self._stats_last is not None:
            return
        self._stats_period = period
        try:
            # The tab moves at once; the numbers follow when they are read.
            sc = self.stats_scroll
            sc.query_one("#stats_text", Static).update(
                tabs_markup(period, min(STATS_MAX_W, max(50, int(sc.size.width or 80) - 3))) + f"\n\n[$text-muted]{esc(t('Reading your history…'))}[/]")
            sc.scroll_home(animate=False)
        except Exception:
            logger.debug("stats: tab not repainted", exc_info=True)
        self._stats_load()

    def _stats_load(self) -> None:
        period = self._stats_period

        def work() -> None:
            try:
                st = history.period_stats(period)
            except Exception as exc:
                logger.exception("stats: could not read the history")
                try:                         # not "Reading your history…" for ever (C12)
                    self.call_from_thread(self._stats_failed, period, str(exc) or type(exc).__name__)
                except Exception:
                    logger.debug("stats: UI update dropped")
                return
            try:
                self.call_from_thread(self._stats_show, st)
            except Exception:
                logger.debug("stats: UI update dropped")
        threading.Thread(target=work, name="spt-stats", daemon=True).start()

    def _stats_failed(self, period: str, reason: str) -> None:
        sc = getattr(self, "stats_scroll", None)
        if sc is None or not sc.is_attached or period != self._stats_period:
            return
        try:
            width = min(STATS_MAX_W, max(50, int(sc.size.width or 80) - 3))
            sc.query_one("#stats_text", Static).update(
                tabs_markup(period, width) + "\n\n" + t("[b]Could not read your history:[/b] {}", esc(reason)))
        except Exception:
            logger.debug("stats: error paint failed", exc_info=True)

    def _stats_show(self, st: dict) -> None:
        sc = getattr(self, "stats_scroll", None)
        if sc is None or not sc.is_attached or st.get("period") != self._stats_period:
            return
        self._stats_last = st
        self._stats_repaint()

    def _stats_repaint(self) -> None:
        sc = getattr(self, "stats_scroll", None)
        st = self._stats_last
        if sc is None or not sc.is_attached or not st:
            return
        try:
            width = min(STATS_MAX_W, max(50, int(sc.size.width or 80) - 3))
            sc.query_one("#stats_text", Static).update(stats_markup(st, width))
        except Exception:
            logger.exception("stats: could not paint")
