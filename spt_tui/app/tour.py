"""A hands-on tour: a small practice player with made-up songs, driven by the user's real keys.
Offered once to new users and always in the command palette (Ctrl+P). Nothing in it touches the
music source, the account or what is playing."""
from __future__ import annotations

import os
import time
from typing import List, NamedTuple, Optional

from rich.cells import cell_len, set_cell_size
from textual.app import ComposeResult
from textual.containers import Horizontal
from textual.widgets import Button, Static

from .. import config
from ..constants import GLYPHS
from ..i18n import t as _t
from ..ui import keymap as km
from .playlist_dialogs import CardScreen

SONGS = (("Rainy Window", "Paper Boats"), ("Night Bus", "The Lamplighters"),
         ("Rain Again", "Paper Boats"), ("Coffee at Six", "Marta Gris"), ("Long Way Home", "Northbound"))
LISTS = ("Evening walk", "Focus")       # made-up playlists; the first one holds SONGS
SONG_S = 180


class Step(NamedTuple):
    id: str
    action: str          # the key map action it teaches ("" = the fixed keys); without a key it is left out
    text: str            # {} = the key
    done: str


STEPS = (
    Step("open", "", "Move with ↑ ↓ and press Enter to open the playlist «Evening walk».",
         "That is how every list opens."),
    Step("play", "", "Choose a song with ↑ ↓ and press Enter to play it.",
         "It plays, and the rest of the list follows."),
    Step("pause", "play_pause", "Pause the music with {}.", "Paused. The same key goes on."),
    Step("next", "next", "Skip to the next song with {}.", "Next song."),
    Step("like", "toggle_favorite", "Like the highlighted song with {}.", "It has a heart now: it goes to Liked Songs."),
    Step("queue", "queue_track", "Put the highlighted song in the queue with {}.", "It will play next."),
    Step("search", "focus_search", "Press {}, type «rain» and press Enter to search.", "Those are the results."),
    Step("back", "", "Go back with Esc.", "Esc always takes you one step back."),
    Step("save", "save_to_playlist", "Save the song playing to a playlist: press {}, choose one and press Enter.",
         "Saved."),
)


class Practice(Static, can_focus=True):
    """The practice player. Tells the screen what the user has just done (``TourScreen.did``)."""

    DEFAULT_CSS = """
    Practice { height: 10; border: round $panel-lighten-2; padding: 0 1; }
    Practice:focus { border: round $primary; }
    """

    def __init__(self) -> None:
        super().__init__("", id="tour_practice")
        self.view = "lists"             # lists | songs | results | save
        self.back_to = "lists"
        self.typing: Optional[str] = None
        self.found: List[int] = []
        self.cursor = 0
        self.playing: Optional[int] = None
        self.paused = False
        self.queue: List[int] = []
        self.liked: set = set()
        self.pos = 0.0
        self._at = time.monotonic()

    def on_mount(self) -> None:
        self.border_title = _t("Practice (made-up songs)")
        self.set_interval(0.5, self._tick)
        self.paint()

    def on_resize(self) -> None:
        self.paint()

    # -- what is on the practice screen ------------------------------------- #
    def rows(self) -> list:
        if self.view in ("lists", "save"):
            return list(LISTS)
        return self.found if self.view == "results" else list(range(len(SONGS)))

    def show(self, view: str) -> None:
        if view in ("results", "save") and self.view in ("lists", "songs"):
            self.back_to = self.view
        self.view, self.cursor = view, 0

    def song(self) -> Optional[int]:
        """The highlighted song, if the list is one of songs."""
        rows = self.rows()
        return rows[self.cursor] if self.view in ("songs", "results") and self.cursor < len(rows) else None

    def play(self, song: int) -> None:
        self.playing, self.paused, self.pos = song, False, 0.0

    def skip(self) -> None:
        if self.playing is not None:
            self.play(self.queue.pop(0) if self.queue else (self.playing + 1) % len(SONGS))

    def _tick(self) -> None:
        now = time.monotonic()
        if self.playing is not None and not self.paused:
            self.pos += now - self._at
            if self.pos >= SONG_S:
                self.skip()
            self.paint()
        self._at = now

    def paint(self) -> None:
        width = max(20, self.content_size.width or 60)
        titles = {"lists": _t("Playlists"), "songs": LISTS[0], "results": _t("Results"), "save": _t("Save to…")}
        if self.typing is not None:
            lines = [f"[b $primary]/[/] {km.esc(self.typing)}[reverse] [/reverse]"]
        else:
            lines = [f"[b $secondary]{km.esc(titles[self.view])}[/]"]
        rows = self.rows()
        for i, row in enumerate(rows):
            mark = "   "
            if isinstance(row, int):
                text = "  ".join(SONGS[row])
                if row == self.playing:
                    mark = GLYPHS["play"].ljust(2) + " "
                heart = GLYPHS["heart"] if row in self.liked else " "
                mark += heart + " " * (3 - cell_len(heart))
            else:
                text = row
            line = km.esc(set_cell_size(mark + text, width))
            lines.append(f"[b $background on $primary]{line}[/]" if i == self.cursor and self.typing is None else line)
        if not rows:
            lines.append(_t("No results."))
        lines = (lines + [""] * 6)[:6]
        if self.playing is None:
            lines.append(f"[$text-muted]{_t('Nothing is playing yet.')}[/]")
            lines.append("")
        else:
            state = GLYPHS["pause"] if self.paused else GLYPHS["play"]
            extra = "  " + _t("(queue: {})", len(self.queue)) if self.queue else ""
            lines.append(f"{km.esc(state)} [b]{km.esc(SONGS[self.playing][0])}[/b] — "
                         f"{km.esc(SONGS[self.playing][1])}{km.esc(extra)}")
            full = int(width * min(1.0, self.pos / SONG_S))
            lines.append(f"[$primary]{'━' * full}[/][$panel-lighten-2]{'━' * (width - full)}[/]")
        self.update("\n".join(lines))

    # -- keys ---------------------------------------------------------------- #
    def on_key(self, event) -> None:
        key = event.key
        if key in ("tab", "shift+tab"):
            return
        event.stop()
        event.prevent_default()
        did = self._typed(event) if self.typing is not None else self._pressed(key)
        self.paint()
        if did == "leave":
            self.screen.dismiss(None)
        elif did:
            self.screen.did(did)

    def _typed(self, event) -> str:
        if event.key == "escape":
            self.typing = None
        elif event.key == "backspace":
            self.typing = (self.typing or "")[:-1]
        elif event.key == "enter":
            word = (self.typing or "").strip().lower()
            if word:
                self.typing = None
                self.found = [i for i, s in enumerate(SONGS) if word in " ".join(s).lower()]
                self.show("results")
                return "search" if self.found else "nothing_found"
        elif event.is_printable and event.character and len(self.typing or "") < 30:
            self.typing = (self.typing or "") + event.character
        return ""

    def _pressed(self, key: str) -> str:
        if key in ("up", "down"):
            self.cursor = max(0, min(len(self.rows()) - 1, self.cursor + (1 if key == "down" else -1)))
            return ""
        if key == "enter":
            return self._enter()
        if key == "escape":
            if self.view == "lists":
                return "leave"
            self.show("lists" if self.view == "songs" else self.back_to)
            return "back"
        action = self.screen.action_of(key)
        song = self.song()
        if action == "focus_search":
            self.typing = ""
        elif action == "play_pause" and self.playing is not None:
            self.paused = not self.paused
            return "pause" if self.paused else ""
        elif action == "next" and self.playing is not None:
            self.skip()
            return "next"
        elif action == "toggle_favorite" and song is not None:
            self.liked ^= {song}
            return "like" if song in self.liked else ""
        elif action == "queue_track" and song is not None:
            self.queue.append(song)
            return "queue"
        elif action == "save_to_playlist" and (song is not None or self.playing is not None):
            self.show("save")
        else:
            return "other"
        return ""

    def _enter(self) -> str:
        song = self.song()
        if self.view == "lists":
            if self.cursor != 0:
                return "empty_list"
            self.show("songs")
            return "open"
        if self.view == "save":
            self.show(self.back_to)
            return "save"
        if song is not None:
            self.play(song)
            return "play"
        return ""


class TourScreen(CardScreen):
    DEFAULT_CSS = """
    TourScreen .card { width: 76; }
    TourScreen #tour_said { color: $success; }
    TourScreen.-short .card-keys { display: none; }
    TourScreen.-short .card-buttons, TourScreen.-short #tour_text { margin: 0; }
    """

    def __init__(self) -> None:
        super().__init__()
        self.page = 0
        self.steps: List[Step] = list(STEPS)
        self.practice = Practice()

    def _keymap(self) -> km.Keymap:
        return getattr(self.app, "keymap", None) or km.Keymap()

    def _key(self, action: str) -> str:
        """The first key of ``action`` as it is printed, "" without one."""
        keys = km.split_keys(self._keymap().keys_for(action))
        return km.display_key(keys[0]) if keys else ""

    def action_of(self, key: str) -> str:
        return self._keymap().owner_of(key) or ""

    def compose(self) -> ComposeResult:
        self.steps = [s for s in STEPS if not s.action or self._key(s.action)]
        yield self._card(
            _t("Quick tour"),
            Static("", classes="card-text", id="tour_text"),
            Static("", classes="card-help", id="tour_said"),
            self.practice,
            Horizontal(Button(_t("Close"), id="tour_skip", compact=True),
                       Button(_t("Skip step"), id="tour_next", compact=True),
                       classes="card-buttons"),
            Static(_t("Your real keys, on made-up songs: nothing here touches your music. Tab: buttons."),
                   classes="card-keys"))

    def on_mount(self) -> None:
        self._show_step()
        self.practice.focus()

    def on_resize(self, event) -> None:
        self.set_class(event.size.height < 27, "-short")     # the instruction must stay in view

    # -- steps ---------------------------------------------------------------- #
    def _show_step(self, said: str = "") -> None:
        n = len(self.steps)
        if self.page < n:
            step = self.steps[self.page]
            text = f"[b $primary]{self.page + 1}/{n}[/]  " + _t(step.text, f"[b]{km.esc(self._key(step.action))}[/b]")
        else:
            text = self._ending()
            button = self.query_one("#tour_next", Button)
            button.label = _t("Done")
            self.query_one("#tour_skip", Button).display = False
            button.focus()
        self.query_one("#tour_text", Static).update(text)
        self._say(said)

    def _say(self, text: str) -> None:
        line = self.query_one("#tour_said", Static)
        line.update(text)
        short = self.has_class("-short")            # no room: on the frame of the player
        line.display = bool(text) and not short
        self.practice.border_subtitle = text if short else ""

    def _ending(self) -> str:
        also = [(a, _t(what)) for a, what in (
            ("choose_provider", "change the music source"), ("manage_devices", "devices"),
            ("prompt_settings", "Settings"), ("help", "every key"))]
        keys = " · ".join(f"[b]{km.esc(self._key(a))}[/b] {km.esc(what)}" for a, what in also if self._key(a))
        return (_t("[b]That is all you need to start.[/b] Keep trying things here if you like, or press Done.")
                + f"\n{keys} · [b]Ctrl+P[/b] {_t('find any action')}")

    def did(self, what: str) -> None:
        """The user did ``what`` in the practice player."""
        if self.page >= len(self.steps):
            return
        step = self.steps[self.page]
        if what == step.id:
            self.page += 1
            self._show_step("✓ " + _t(step.done))
        elif what == "nothing_found":
            self._say(_t("No song with that. Try «rain»."))
        elif what == "empty_list":
            self._say(_t("That one is empty here: open «Evening walk»."))
        elif what == "other":
            self._say(_t("That key does something else in spt-tui. Here, follow the line above."))
        else:
            self._say("")

    def _skip_step(self) -> None:
        """Leave the practice player as if the step had been done, so the next one can be."""
        p, step = self.practice, self.steps[self.page].id
        p.typing = None
        if step == "search":
            p.found = [0, 2]
            p.show("results")
        elif p.view != "songs":
            p.show("songs")
        if step != "open" and p.playing is None:
            p.play(0)
        p.paint()
        self.page += 1
        self._show_step()
        if self.page < len(self.steps):
            p.focus()

    def on_button_pressed(self, event: Button.Pressed) -> None:
        event.stop()
        if event.button.id == "tour_next" and self.page < len(self.steps):
            self._skip_step()
            return
        self.dismiss(None)

    def _nav_key(self, key: str) -> bool:
        if key == "up" and isinstance(self.focused, Button):
            self.practice.focus()
            return True
        return super()._nav_key(key)

    def action_cancel(self) -> None:
        self.dismiss(None)


def offer_tour_once(app) -> None:
    """New installs only (no settings file yet), once."""
    cfg = config.LOCAL_CFG if isinstance(config.LOCAL_CFG, dict) else {}
    if config.CONFIG_LOADED or cfg.get("tour_seen") or os.environ.get("SPT_NO_TOUR"):
        return
    cfg["tour_seen"] = True
    config.LOCAL_CFG = cfg
    config.save_local_config(cfg)
    app.push_screen(TourScreen())
