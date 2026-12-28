"""Review doubtful matches: a card that asks, song by song (2026-11-26).

The Spotify import (and Send to Navidrome, which reads the same match cache)
imports a doubtful match marked "(? check match)": a live / remix / sped up
version when the studio one is not on YouTube Music, a length 10-15 s off, a
title in another script (夜に駆ける / Yoru ni Kakeru), a video without a length…
They are asked in a card (like the delete one), not highlighted in red. So:

* the import never stops to ask (it runs on a worker thread, Ctrl+X still
  cancels it, the progressive import keeps going): the questions are asked
  **when it finishes** — the card opens by itself if nothing else is on screen
  and no text field has the focus (``REVIEW_OPENS_ITSELF``), else the status
  line says where to find it (Library › Review doubtful matches, shown while
  there is something to review);
* one song per page: the Spotify song (title, artists, album, length) and the
  imported candidate + the next best ones kept in the cache, each with its
  length, the difference, the kind (official song / official video / upload)
  and the score;
* Enter uses the highlighted one, ``n`` none of these (removed from the
  library), ``s`` skips (stays marked, asked again next time), ``r`` searches
  again (the newest matching, without touching the cache until you choose),
  Esc leaves the rest for later. Every answer is saved at once (cache +
  library), so Esc / closing the app loses nothing, and a decided song is
  never asked again.

Neutral colours (the card's step / text / muted lines and normal buttons),
not the red of Delete: nothing here is destructive beyond the one song.

Revert: drop ``MatchReviewMixin`` from ``SptPy`` (app/__init__.py), the
``REVIEW_ENTRY`` lines in core._visible_library_items / library handlers, and
the ``_offer_match_review`` call in spotify_import_view._show_import_result.
"""
from __future__ import annotations

import threading
from typing import Callable, List, Optional

from rich.text import Text
from textual.app import ComposeResult
from textual.containers import Horizontal
from textual.widgets import Button, Input, OptionList, Static
from textual.widgets.option_list import Option

from ..spotify import spotify_import as si
from ..config import logger
from ..i18n import t as _t
from ..ui.keymap import esc as rich_escape
from .card_style import set_line
from .playlist_dialogs import NO_KEYS, YES_KEYS, CardScreen

REVIEW_ENTRY = "Review doubtful matches"
NO_DATA = ("{} doubtful match(es) cannot be reviewed (the Spotify song's data is missing): sign in to "
           "Spotify and open this again, or import again the list they are in.")
NO_DATA_SHORT = "{} without data: import again"      # in the card's frame: no row to spare at 70x20
# The card opens by itself at the end of an import with doubtful songs (only
# when nothing else is on screen and no text field has the focus). False =
# only the status line points to Library › Review doubtful matches.
REVIEW_OPENS_ITSELF = True
# Candidates shown per song: the imported one + the next best.
REVIEW_OPTIONS = 4
# S7: Send to Navidrome / Import also opens the card at its end (same rules).
# False = only the status line points to Library › Review doubtful matches.
REVIEW_AFTER_NAVIDROME = True
NAVIDROME_WAIT_TRIES = 25          # x 0.2 s for the job's thread to end

KEYS_REVIEW = "Enter use the highlighted · n none of these · s skip · r search again · Esc later"

KIND_LABELS = {"song": "official song", "official_video": "official video", "upload": "upload"}


def fmt_len(ms) -> str:
    try:
        s = int(ms or 0) // 1000
    except (TypeError, ValueError):
        s = 0
    return f"{s // 60}:{s % 60:02d}" if s else "?:??"


def fmt_diff(src_ms, cand_ms) -> str:
    """"same length" / "+12 s" / "-3 s" / "no length" (the candidate's
    length against the Spotify song's)."""
    try:
        a, b = int(src_ms or 0), int(cand_ms or 0)
    except (TypeError, ValueError):
        a = b = 0
    if not a or not b:
        return _t("no length")
    d = round((b - a) / 1000)
    if abs(d) <= 1:
        return _t("same length")
    return _t("{} s", f"{d:+d}")


def _artists(names) -> str:
    out = []
    for a in names or []:
        n = a.get("name") if isinstance(a, dict) else a
        if n:
            out.append(str(n))
    return ", ".join(out)


def candidate_prompt(src: dict, track: dict, score, imported: bool, discarded: bool = False) -> Text:
    """Two lines: «Title — Artists»  /  «Album · 3:47 (+2 s) · official song · 70 %».
    A discarded offer (more than 15 s apart, S2) starts with «✕ discarded ·»
    and is dimmed: it is never used without a second Enter."""
    title = str(track.get("name") or track.get("id") or "?")
    line1 = Text("✕ " + _t("discarded") + " · ", style="bold") if discarded else Text("")
    line1.append(title, style="dim bold" if discarded else "bold")
    art = _artists(track.get("artists"))
    if art:
        line1.append(" — " + art)
    if imported:
        line1.append("  " + _t("(imported)"), style="italic")
    alb = track.get("album")
    alb = (alb.get("name") if isinstance(alb, dict) else alb) or ""
    bits = [b for b in (str(alb),
                        f"{fmt_len(track.get('duration_ms'))} ({fmt_diff(src.get('duration_ms'), track.get('duration_ms'))})",
                        _t(KIND_LABELS.get(str(track.get("kind") or ""), "")) if track.get("kind") in KIND_LABELS else "",
                        f"{round(float(score or 0) * 100)} %") if b]
    line1.append("\n   " + " · ".join(bits), style="dim")
    return line1


def review_item(sid: str, e: dict) -> dict:
    """One cache entry as the card takes it: the imported song + the next
    best ones, then (S2) the discarded offers; and why it is doubtful (S6)."""
    track = e.get("track") or None
    opts: List[dict] = [{"track": track, "score": e.get("score")}] if track else []
    for a in e.get("alternatives") or []:
        if isinstance(a, dict) and a.get("track") and a["track"].get("id") != (track or {}).get("id"):
            opts.append({"track": a["track"], "score": a.get("score")})
    opts = opts[:REVIEW_OPTIONS]
    have = {(o["track"] or {}).get("id") for o in opts}
    if si.OFFER_DISCARDED:
        for d in e.get("discarded") or []:
            if isinstance(d, dict) and d.get("track") and d["track"].get("id") not in have:
                opts.append({"track": d["track"], "score": d.get("score"), "discarded": True})
                have.add(d["track"].get("id"))
    src = dict(e.get("src") or {})
    return {"sid": sid, "src": src, "imported_id": (track or {}).get("id"), "options": opts,
            "reasons": si.doubt_reasons(src, track, e) if src.get("name") else []}


def review_items(cache: dict) -> List[dict]:
    """The pending doubtful songs as the card takes them."""
    return [review_item(sid, e) for sid, e in si.pending_doubtful(cache)]


class ReviewOptionList(OptionList):
    """One click only highlights (a stray click must not decide a song);
    a double click, Enter or «Use it» uses it."""

    async def _on_click(self, event) -> None:
        event.prevent_default()        # Textual would run OptionList._on_click too (MRO): it selects
        clicked = event.style.meta.get("option")
        if clicked is None or self._options[clicked].disabled:
            return
        self.highlighted = clicked
        if int(getattr(event, "chain", 1) or 1) >= 2:
            self.action_select()


class ReviewMatchesScreen(CardScreen):
    """One doubtful song per page. ``decide(sid, track_or_None, score)`` saves
    an answer (UI thread, quick); ``research(src) -> [(score, track)]`` runs on
    a worker thread (None: "search again" not available here). Dismisses with
    ``{"chosen", "none", "skipped", "left"}`` counts."""

    DEFAULT_CSS = """
    ReviewMatchesScreen .review-list { height: auto; max-height: 12; border: none; padding: 0;
        background: $boost; margin-bottom: 1; }
    ReviewMatchesScreen .review-list:focus { border: none; }
    ReviewMatchesScreen .rv-reason { text-style: italic; height: auto; max-height: 2; }
    """
    # Rows the card needs besides the list (frame, padding, step, album line,
    # status, buttons, keys): the list gives up the rest at 70x20.
    _LIST_OVERHEAD = 16

    def __init__(self, items: List[dict], *, decide: Callable, research: Optional[Callable] = None,
                 research_note: str = "", auto_research: bool = False, no_data: int = 0):
        super().__init__()
        self._auto_research = bool(auto_research)
        # (song index, option index) of a discarded offer waiting for its
        # second Enter (S2: never used by a stray key or click).
        self._armed: Optional[tuple] = None
        self.items = list(items)
        self._decide = decide
        self._research = research
        self._research_note = research_note
        self._no_data = int(no_data)          # doubtful songs left out of ``items``
        self.index = 0
        self.counts = {"chosen": 0, "none": 0, "skipped": 0, "left": 0}
        self._busy = False
        self.options = ReviewOptionList(classes="review-list", id="rv_list")

    # -- layout ----------------------------------------------------------- #
    def compose(self) -> ComposeResult:
        yield self._card(
            _t("? Check doubtful match"),
            Static("", id="rv_song", classes="card-step"),
            Static("", id="rv_album", classes="card-muted"),
            Static("", id="rv_reason", classes="card-muted rv-reason"),
            Static(_t("Which one is the same song?"), id="rv_question", classes="card-text"),
            self.options,
            Static("", id="rv_status", classes="card-muted"),
            Horizontal(Button(_t("Use it"), variant="primary", id="rv_use", compact=True),
                       Button(_t("No match"), id="rv_none", compact=True),
                       Button(_t("Skip"), id="rv_skip", compact=True),
                       Button(_t("Later"), id="rv_later", compact=True), classes="card-buttons"),
            Static(_t(KEYS_REVIEW), classes="card-keys"))

    def on_mount(self) -> None:
        self._show()
        self._fit_list()
        self.options.focus()
        if self._auto_research and self._research is not None:
            self.search_again()

    def on_resize(self, event) -> None:
        self._fit_list()
        self._fit_buttons_soon()

    def _fit_list(self) -> None:
        try:
            room = self.app.size.height - self._LIST_OVERHEAD
            self.options.styles.max_height = max(3, min(12, room))
        except Exception:
            pass
        self.call_after_refresh(self._fit_list_measured)

    def _fit_list_measured(self) -> None:
        try:
            body = self.query_one(".card-body")
            over = body.virtual_size.height - body.size.height
            if over > 0:
                cur = self.options.outer_size.height
                self.options.styles.max_height = max(3, cur - over)
        except Exception:
            logger.debug("review card: list not fitted", exc_info=True)

    @property
    def current(self) -> Optional[dict]:
        return self.items[self.index] if 0 <= self.index < len(self.items) else None

    def _show(self) -> None:
        it = self.current
        if it is None:
            return
        src = it.get("src") or {}
        card = self.query_one(".card")
        card.border_subtitle = " · ".join(
            [f"{self.index + 1} / {len(self.items)}"] + ([_t(NO_DATA_SHORT, self._no_data)] if self._no_data else []))
        name = src.get("name") or _t("(unknown Spotify song)")
        art = _artists(src.get("artists"))
        self.query_one("#rv_song", Static).update(
            _t("Spotify: {}", rich_escape(str(name)) + (" — " + rich_escape(art) if art else "")))
        alb = src.get("album") or ""
        self.query_one("#rv_album", Static).update(
            rich_escape(" · ".join(b for b in (str(alb), fmt_len(src.get("duration_ms"))) if b)))
        reasons = it.get("reasons") or []
        set_line(self.query_one("#rv_reason", Static),
                 rich_escape(_t("Why: {}", " · ".join(reasons[:3]))) if reasons else "")
        self.query_one("#rv_question", Static).update(
            _t("Not imported: only found with another length. Use one anyway?") if not it.get("imported_id")
            else _t("Which one is the same song?"))
        self._armed = None
        self.options.clear_options()
        for n, o in enumerate(it["options"]):
            tr = o.get("track") or {}
            self.options.add_option(Option(candidate_prompt(src, tr, o.get("score"),
                                                           tr.get("id") == it.get("imported_id"),
                                                           bool(o.get("discarded"))), id=f"o{n}"))
        self.options.highlighted = 0 if it["options"] else None
        set_line(self.query_one("#rv_status", Static), "" if self._research else self._research_note)
        self._fit_list()

    def _status(self, text: str) -> None:
        set_line(self.query_one("#rv_status", Static), text)

    # -- answers ---------------------------------------------------------- #
    def _next(self) -> None:
        self.index += 1
        if self.index >= len(self.items):
            self._finish()
            return
        self._show()
        self.options.focus()

    def _finish(self) -> None:
        self.counts["left"] = max(0, len(self.items) - self.index)
        self.dismiss(dict(self.counts))

    def use_highlighted(self) -> None:
        it, h = self.current, self.options.highlighted
        if self._busy or it is None or h is None or not (0 <= h < len(it["options"])):
            return
        o = it["options"][h]
        if o.get("discarded") and self._armed != (self.index, h):
            self._armed = (self.index, h)
            self._status(_t("[b]Discarded:[/b] {} from the Spotify song. Press Enter again to use it anyway.",
                            fmt_diff((it.get("src") or {}).get("duration_ms"), (o.get("track") or {}).get("duration_ms"))))
            return
        self._armed = None
        if not self._save(it, o.get("track"), o.get("score")):
            return
        self.counts["chosen"] += 1
        self._next()

    def use_none(self) -> None:
        it = self.current
        if self._busy or it is None:
            return
        if not self._save(it, None, None):
            return
        self.counts["none"] += 1
        self._next()

    def skip(self) -> None:
        if self._busy or self.current is None:
            return
        self.counts["skipped"] += 1
        self._next()

    def _save(self, it: dict, track, score) -> bool:
        """B02 (2026-11-27): False (and a status line) when the answer could
        not be saved: the card stays on the song instead of counting it."""
        try:
            self._decide(it["sid"], track, score)
            return True
        except Exception as exc:
            logger.exception("review: saving an answer failed")
            self._status(_t("[b]Not saved[/b] ({}): try again, or Esc to leave it for later.", type(exc).__name__))
            return False

    def search_again(self) -> None:
        it = self.current
        if self._busy or it is None:
            return
        if self._research is None:
            self._status(self._research_note or _t("Searching again needs YouTube Music."))
            return
        if not it.get("src", {}).get("name"):
            self._status(_t("This song was imported by an older version: import it again to search."))
            return
        self._busy = True
        self._status(_t("Searching again…"))
        idx = self.index

        def work() -> None:
            try:
                got = self._research(dict(it["src"]))
                # [(score, track)] or ([(score, track)], [discarded offers])
                ranked = got if isinstance(got, tuple) else list(got or [])
                err = None
            except Exception as exc:
                ranked, err = [], exc
            try:
                self.app.call_from_thread(self._researched, idx, ranked, err)
            except Exception:
                logger.debug("review: search result dropped", exc_info=True)
        threading.Thread(target=work, daemon=True).start()

    def _researched(self, idx: int, ranked, err) -> None:
        self._busy = False
        if idx != self.index or self.current is None:
            return
        if err is not None:
            self._status(_t("The search failed ({}); try again later.", type(err).__name__))
            return
        it = self.current
        imported = next((o for o in it["options"] if (o.get("track") or {}).get("id") == it.get("imported_id")), None)
        discarded: list = []
        if isinstance(ranked, tuple):          # (ranked, discarded offers)
            ranked, discarded = list(ranked[0] or []), list(ranked[1] or [])
        opts = [{"track": si._min_track(c), "score": sc} for sc, c in ranked]
        ids = [o["track"].get("id") for o in opts]
        if imported is not None and it.get("imported_id") not in ids:
            # B01 (2026-11-27): cut the fresh ones first, so the imported
            # one is never the candidate that falls off the card.
            opts = opts[:REVIEW_OPTIONS - 1] + [imported]
        opts = opts[:REVIEW_OPTIONS]
        ids = [(o.get("track") or {}).get("id") for o in opts]
        if si.OFFER_DISCARDED:
            for sc, c in discarded:
                if c.get("id") not in ids:
                    opts.append({"track": si._min_track(c), "score": sc, "discarded": True})
                    ids.append(c.get("id"))
        it["options"] = opts if opts else it["options"]
        self._show()
        self._status(_t("Searched again: {} candidate(s).", len(opts)) if opts
                     else _t("Nothing new found."))
        self.options.focus()

    # -- keys ------------------------------------------------------------- #
    def on_option_list_option_highlighted(self, event: OptionList.OptionHighlighted) -> None:
        if self._armed is not None and self._armed != (self.index, event.option_index):
            self._armed = None             # moved away: a discarded one needs its two Enters again
            self._status("")

    def on_option_list_option_selected(self, event: OptionList.OptionSelected) -> None:
        event.stop()
        self.use_highlighted()

    def on_button_pressed(self, event: Button.Pressed) -> None:
        event.stop()
        bid = event.button.id or ""
        if bid == "rv_use":
            self.use_highlighted()
        elif bid == "rv_none":
            self.use_none()
        elif bid == "rv_skip":
            self.skip()
        else:
            self._finish()

    def _nav_key(self, key: str) -> bool:
        """The list moves itself; at its last row ↓ goes to the buttons."""
        cur = self.focused
        if cur is self.options:
            n = self.options.option_count
            if key == "down" and self.options.highlighted in (None, n - 1):
                self.query_one("#rv_use", Button).focus()
                return True
            if key == "up" and self.options.highlighted in (None, 0):
                return True
            return False
        if key == "up" and isinstance(cur, Button):
            self.options.focus()
            return True
        return super()._nav_key(key)

    def on_key(self, event) -> None:
        key = getattr(event, "key", "")
        if isinstance(self.focused, Input):
            return
        handler = {"n": self.use_none, "s": self.skip, "r": self.search_again}.get(key)
        if handler is not None:
            event.stop()
            event.prevent_default()
            handler()
            return
        # Arrows / Space: CardNav.on_key, which Textual runs next (MRO).

    def action_cancel(self) -> None:
        """Esc: later (every answer given so far is already saved)."""
        self._finish()


class ServerDeleteScreen(CardScreen):
    """T1 (2026-11-26): «Delete the old copies from the Navidrome server?»
    Lists the files (only ones this app uploaded, see navidrome_delete);
    «No, keep them» has the focus; Esc / n = no. Dismisses with True or None."""

    SHOWN = 4

    def __init__(self, paths: List[str]):
        super().__init__()
        self.paths = list(paths)

    def compose(self) -> ComposeResult:
        shown = [rich_escape(p) for p in self.paths[:self.SHOWN]]
        if len(self.paths) > self.SHOWN:
            shown.append(_t("… and {} more", len(self.paths) - self.SHOWN))
        yield self._card(
            _t("✖ Delete from the Navidrome server"),
            Static(_t("You replaced {} song(s) an import had uploaded. Delete the old copy from the server?",
                      len(self.paths)), classes="card-warn"),
            Static("\n".join(shown), id="sd_paths", classes="card-muted"),
            Static(_t("Only these files. Navidrome drops them at its next scan. Logged in navidrome_deleted.json."),
                   classes="card-text"),
            Horizontal(Button(_t("No, keep them"), variant="primary", id="sd_no", compact=True),
                       Button(_t("Yes, delete"), variant="error", id="sd_yes", compact=True), classes="card-buttons"),
            Static(_t("Enter press · ←→ move · y yes · n / Esc no"), classes="card-keys"))

    def on_mount(self) -> None:
        self.query_one("#sd_no", Button).focus()

    def on_button_pressed(self, event: Button.Pressed) -> None:
        event.stop()
        self.dismiss(True if event.button.id == "sd_yes" else None)

    def on_key(self, event) -> None:
        key = getattr(event, "key", "")
        if key in YES_KEYS or key in NO_KEYS:
            event.stop()
            event.prevent_default()
            self.dismiss(True if key in YES_KEYS else None)

    def action_cancel(self) -> None:
        self.dismiss(None)


class MatchReviewMixin:
    """Library › Review doubtful matches, and the offer at the end of an import."""

    def _review_entry_visible(self) -> bool:
        try:
            path = si.cache_path_for(self._review_cache_provider())
            # Also with only unreviewable ones: the entry is where that is said.
            return si.pending_count(path) + si.unreviewable_count(path) > 0
        except Exception:
            return False

    def _review_cache_provider(self):
        """Whose match cache the review reads: the active target when it is local files."""
        prov = getattr(self, "spotify", None)
        return prov if getattr(prov, "name", "") == "local" else None

    def _review_library(self, prov):
        """The local library the imports wrote to: the active target's own (YouTube Music, local
        files), else YouTube Music's (Send to Navidrome)."""
        if getattr(prov, "name", "") in ("ytmusic", "local") and getattr(prov, "library", None) is not None:
            return prov.library
        from ..library.local_library import shared_library
        return shared_library("ytmusic")

    def _review_search_provider(self):
        """The provider that can search again: the active one when it is
        YouTube Music, else Send to Navidrome's own (created on first use)."""
        prov = getattr(self, "spotify", None)
        if callable(getattr(prov, "import_search", None)):
            return prov
        getter = getattr(self, "_navidrome_provider", None)
        if callable(getter):
            p, _why = getter("ytmusic")
            if callable(getattr(p, "import_search", None)):
                return p
        return None

    _review_fetching = False

    def _review_fetch_data(self, matcher) -> bool:
        """Read from Spotify the data the doubtful songs lack, then open the review. False: not
        signed in to Spotify, nothing started."""
        if not (si.spotify_credentials_configured() and si.spotify_token_cached()):
            return False
        self._review_fetching = True

        def done() -> None:
            self._review_fetching = False
            self.action_review_matches(fetch=False)

        def work() -> None:
            try:
                si.fetch_source_data(matcher, self._spotify_reader_factory())
            except Exception as exc:
                logger.warning("review: Spotify not available (%s)", type(exc).__name__)
            try:
                self.call_from_thread(done)
            except Exception:
                self._review_fetching = False
                logger.debug("review: result dropped (app closing?)", exc_info=True)
        threading.Thread(target=work, name="spt-review-data", daemon=True).start()
        return True

    def action_review_matches(self, fetch: bool = True) -> None:
        if self._review_fetching:
            return
        if getattr(self, "_import_running", False) or (
                callable(getattr(self, "_navidrome_running_now", None)) and self._navidrome_running_now()):
            self._notify(_t("[b]An import is running.[/b] Review the doubtful matches when it finishes."), warn=True)
            return
        if isinstance(getattr(self, "screen", None), ReviewMatchesScreen):
            return
        factory = getattr(self, "_import_matcher_factory", None)
        matcher = (factory(None) if callable(factory) else None) or si.TrackMatcher(None, cache_path=si.cache_path_for(self._review_cache_provider()))
        items = review_items(matcher.cache)
        no_data = len(si.unreviewable_doubtful(matcher.cache))
        if no_data and fetch and self._review_fetch_data(matcher):
            return
        if not items:
            if no_data:
                self._notify(_t(NO_DATA, no_data), warn=True, seconds=12.0)
            else:
                self._notify(_t("[b]No doubtful matches to review.[/b]"))
            self._refresh_library_items_safe()
            return
        self._open_review(matcher, items, no_data=no_data)

    def _open_review(self, matcher, items: List[dict], *, only_doubtful: bool = True,
                     auto_research: bool = False, no_data: int = 0) -> None:
        prov = getattr(self, "spotify", None)
        library = self._review_library(prov)

        replaced: List[str] = []        # video ids swapped away (T1: offer to delete them from Navidrome)

        def decide(sid, track, score) -> None:
            old = ((matcher.cache["tracks"].get(sid) or {}).get("track") or {}).get("id")
            si.resolve_doubtful(matcher, library, sid, track, score, only_doubtful=only_doubtful)
            if old and old != (track or {}).get("id") and old not in replaced:
                replaced.append(old)

        search_prov = self._review_search_provider()
        research = None
        if search_prov is not None:
            searcher = si.TrackMatcher(search_prov, cache_path=matcher.cache_path)

            def research(src):
                return searcher.search_ranked(src, with_discarded=True)
        scr = ReviewMatchesScreen(items, decide=decide, research=research,
                                  research_note=_t("Searching again needs YouTube Music."),
                                  auto_research=auto_research, no_data=no_data)
        self.push_screen(scr, lambda counts: self._review_done(counts, matcher, replaced))

    # -- S8: one song of the list, on demand ------------------------------ #
    def _review_track_id(self) -> str:
        """The id of the highlighted song of a track table (YouTube Music video id)."""
        from textual.widgets import DataTable
        focused = getattr(self, "focused", None)
        if not isinstance(focused, DataTable):
            return ""
        try:
            row = self._get_cursor_row(focused)
        except Exception:
            row = None
        if row is None:
            return ""
        rtype = getattr(focused, "row_to_type", {}).get(row)
        if rtype not in (None, "track", "single"):
            return ""
        raw = str(getattr(focused, "row_to_id", {}).get(row) or getattr(focused, "row_to_uri", {}).get(row) or "")
        return raw.rsplit(":", 1)[-1] if raw.startswith("ytmusic:") else raw

    def action_review_match(self) -> None:
        """g on a song imported from Spotify: open the review card for it and
        search again (S8). Decisions are saved as in the card (the copy in
        Liked Songs / imported playlists is swapped, even if it was matched)."""
        if getattr(self, "_import_running", False) or (
                callable(getattr(self, "_navidrome_running_now", None)) and self._navidrome_running_now()):
            self._notify(_t("[b]An import is running.[/b] Review the doubtful matches when it finishes."), warn=True)
            return
        if isinstance(getattr(self, "screen", None), ReviewMatchesScreen):
            return
        tid = self._review_track_id()
        if not tid:
            self._notify(_t("[b]Check match:[/b] highlight a song of a list first."), warn=True)
            return
        factory = getattr(self, "_import_matcher_factory", None)
        matcher = (factory(None) if callable(factory) else None) or si.TrackMatcher(None, cache_path=si.cache_path_for(self._review_cache_provider()))
        hit = si.entry_for_track(matcher.cache, tid)
        if hit is None:
            self._notify(_t("[b]Check match:[/b] this song was not imported from Spotify."), warn=True)
            return
        sid, e = hit
        self._open_review(matcher, [review_item(sid, e)], only_doubtful=False,
                          auto_research=bool((e.get("src") or {}).get("name")))

    def _review_done(self, counts, matcher=None, replaced=None) -> None:
        counts = counts or {}
        self._notify(_t("[b]Doubtful matches:[/b] {} chosen, {} none, {} skipped, {} left for later.",
                        counts.get("chosen", 0), counts.get("none", 0), counts.get("skipped", 0),
                        counts.get("left", 0)), seconds=8.0)
        self._refresh_library_items_safe()
        if counts.get("chosen") or counts.get("none"):
            try:
                self._load_playlists(force=True)
            except Exception:
                logger.debug("review: playlists not reloaded", exc_info=True)
        if matcher is not None and replaced:
            try:
                self._offer_server_delete(matcher, list(replaced))
            except Exception:
                logger.exception("review: the Navidrome delete offer failed")

    # -- T1: delete the replaced copies from Navidrome --------------------- #
    def _server_delete_settings(self):
        """WebDAV settings (None when Send to Navidrome is not set up)."""
        from .. import config
        from ..navidrome import uploader
        settings, _why = uploader.load_settings(config.LOCAL_CFG)
        return settings

    def _server_delete_client(self, settings: dict):
        from ..navidrome import uploader
        return uploader.WebDAVClient(settings["url"], settings["user"], settings["password"])

    def _offer_server_delete(self, matcher, old_ids: List[str]) -> None:
        from .. import config
        from ..navidrome import navidrome_delete as nd, uploader
        if not nd.offer_enabled(config.LOCAL_CFG):
            return
        settings = self._server_delete_settings()
        if not settings:
            return
        registry = uploader.UploadRegistry(settings["url"])
        cands = nd.candidates(registry, old_ids, in_use=lambda vid: matcher.id_in_use(vid))
        if not cands:
            return

        def answer(yes) -> None:
            if not yes:
                self._notify(_t("[b]Navidrome:[/b] the old copies stay on the server."))
                return
            if callable(getattr(self, "_navidrome_running_now", None)) and self._navidrome_running_now():
                self._notify(_t("[b]Navidrome:[/b] a job is running; nothing was deleted."), warn=True)
                return

            def work() -> None:
                try:
                    res = nd.delete_copies(self._server_delete_client(settings), registry, [k for k, _p in cands])
                    msg, warn = nd.summary_text(res), bool(res.get("failed"))
                except Exception as exc:
                    logger.exception("navidrome delete crashed")
                    msg, warn = _t("Deleting failed ({}).", type(exc).__name__), True
                try:
                    self.call_from_thread(self._notify, "[b]Navidrome:[/b] " + rich_escape(msg), warn=warn,
                                          seconds=12.0)
                except Exception:
                    logger.debug("navidrome delete result dropped", exc_info=True)
            # B09 (2026-11-27): as one of Send to Navidrome's jobs, so no import
            # starts (and saves its older copy of the registry) while it deletes.
            runner = getattr(self, "_run_navidrome_job", None)
            if callable(runner):
                if runner(work):
                    self._job_bar(_t("Deleting {} old copy(ies) from Navidrome…", len(cands)))
            else:
                threading.Thread(target=work, name="spt-nd-delete", daemon=True).start()
        self.push_screen(ServerDeleteScreen([p for _k, p in cands]), answer)

    def _refresh_library_items_safe(self) -> None:
        try:
            self._refresh_library_items(force=True)
        except Exception:
            logger.debug("review: library menu not refreshed", exc_info=True)

    def _offer_after_navidrome(self, doubtful: int, open_card: bool, tries: int = 0) -> None:
        """S7: the end of Send to Navidrome / Import, like YouTube Music's. The
        result is painted while its worker thread is still finishing: wait for
        it (a few tenths of a second), so the card is not refused as "an import
        is running"."""
        running = callable(getattr(self, "_navidrome_running_now", None)) and self._navidrome_running_now()
        if running and tries < NAVIDROME_WAIT_TRIES:
            try:
                self.set_timer(0.2, lambda: self._offer_after_navidrome(doubtful, open_card, tries + 1))
                return
            except Exception:
                logger.debug("review: wait for the Navidrome job not scheduled", exc_info=True)
        self._offer_match_review(doubtful, open_card=open_card and not running)

    def _offer_match_review(self, doubtful: int, open_card: bool = True) -> None:
        """End of an import with doubtful songs: open the card, or say where it is."""
        self._refresh_library_items_safe()
        if doubtful <= 0:
            return
        alone = len(getattr(self, "screen_stack", ()) or ()) <= 1
        typing = isinstance(getattr(self, "focused", None), Input)
        if REVIEW_OPENS_ITSELF and open_card and alone and not typing:
            self.action_review_matches()
        else:
            self._notify(_t("[b]{} doubtful match(es)[/b] to check: Library › Review doubtful matches.", doubtful),
                         seconds=12.0)
