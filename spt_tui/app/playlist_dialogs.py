"""Create / edit / delete a playlist: centred cards like the first-run screen.

They used to be loose text and a bare ``Input`` in the right panel ("Public?
(y/N)", "Type the playlist name exactly…"). Now each one is a modal card with
the look and the keys of ``setup_screen.SpotifySetupScreen`` (the sign-in
screen): a title on the frame, a bold step line, labelled fields, the choices as
buttons (the selected one with ● and the primary colour), an error line, the
buttons and a keys line at the bottom.

Keys (``card_nav.CardNav``, shared with the sign-in screen): in a text field
Enter goes to the next field and, on the last one, does the main button; on a
button Enter or Space presses it (a choice is chosen, the focus stays); ↑↓ go
to the row above / below keeping the column, ←→ move inside a row of buttons
(in a text field they move the cursor), nothing wraps at the ends; Tab /
Shift+Tab follow the focus chain; Esc cancels. Delete has a second step, "Are
you sure?", with "No" focused; y / s (or the Delete key of the keymap, Ctrl+D
by default, pressed again) say yes, n says no.

The screens only ask; the app does the work in its callbacks
(``library.action_prompt_create_playlist``, ``track_edit.action_delete``,
``library.action_edit_playlist``).
"""
from __future__ import annotations

import time

from typing import Iterable, Optional

from textual.app import ComposeResult
from textual.containers import Horizontal, Vertical, VerticalScroll
from rich.segment import Segment
from rich.style import Style as RichStyle
from textual.screen import ModalScreen
from textual.strip import Strip
from textual.widgets import Button, Input, LoadingIndicator, SelectionList, Static

from ..config import logger
from ..i18n import t as _t
from ..library.local_library import LOCAL_PLAYLIST_PREFIX
from ..ui.keymap import esc as rich_escape
from .card_nav import CardNav
from .card_style import CARD_CLASS, FitButtons, card_css, hide_empty_lines, set_line

# The y/N answers the old prompts took (a Spanish user types s / sí).
YES_KEYS = ("y", "s")
NO_KEYS = ("n",)

# The keys lines at the bottom of each card (English source; ``_t`` at use).
# They describe card_nav.CardNav plus each card's own Enter / y / n.
KEYS_CREATE_VIS = ("Enter in a text field: next / create · Enter or Space on an option: choose · "
                   "↑↓ rows · ←→ options · Tab move · Esc cancel")
KEYS_CREATE_DESC = "Enter next field / create · ↑↓ Tab move · ←→ buttons · Esc cancel"
KEYS_CREATE_NAME = "Enter create · ↑↓ Tab move · ←→ buttons · Esc cancel"
KEYS_IMPORT = "Enter import · ↑↓ Tab move · ←→ buttons · Esc cancel"
KEYS_IMPORT_SPOTIFY = "Space marks · ↑↓ move · Tab to the buttons · Enter on «Import selected» starts · Esc cancel"
KEYS_DELETE_1 = "Enter continue · ↑↓ Tab move · ←→ buttons · Esc cancel"
KEYS_DELETE_2 = "Enter or Space press · ←→ move · y yes · n / Esc no"
KEYS_DELETE_2_KEY = "Enter or Space press · ←→ move · y or {} yes · n / Esc no"
KEYS_DISCARD = "Enter or Space press · ←→ move · Esc keep editing"
KEYS_CANCEL_JOB = "Enter or Space press · ←→ move · Esc keep it running"


def context_text(name: str, n=None) -> str:
    """«Name» · 1 track / «Name» · 176 tracks; just «Name» when the count is
    not known (never a made-up number). Rich-escaped."""
    shown = rich_escape(name or "")
    if isinstance(n, bool) or not isinstance(n, int) or n < 0:
        return "«" + shown + "»"
    return _t("«{}» · 1 track", shown) if n == 1 else _t("«{}» · {} tracks", shown, n)


def playlist_track_count(entry) -> Optional[int]:
    """Track count of a ``user_playlists`` item, or None when unknown (no
    field, or the scraper's ``_total_known`` False). No network."""
    if not isinstance(entry, dict):
        return None
    for key in ("tracks", "items"):
        box = entry.get(key)
        if isinstance(box, dict):
            if box.get("_total_known") is False:
                return None
            n = box.get("total")
            if isinstance(n, int) and not isinstance(n, bool) and n >= 0:
                return n
    return None


def delete_effect(provider: str, entry=None, display_name: str = "", playlist_id: str = "") -> str:
    """What "delete" really does with this provider (English source, already
    translated). Spotify unfollows; a local playlist is deleted from the local
    library; a playlist YouTube Music only follows is forgotten here; Subsonic
    deletes it on the server."""
    entry = entry if isinstance(entry, dict) else {}
    pid = str(playlist_id or entry.get("id") or "")
    # The disk cache keeps only name / id / uri: the "local:" id still says it.
    if entry.get("_local") or pid.startswith(LOCAL_PLAYLIST_PREFIX):
        return _t("It is deleted from the local library. This cannot be undone.")
    if provider == "spotify":
        return _t("On Spotify, deleting a playlist unfollows it: it leaves your library. "
                  "You can follow it again, and one of your own can be restored for a while "
                  "from your account on the Spotify website.")
    if provider == "ytmusic":
        return _t("Only this app forgets it: the playlist stays on YouTube Music and you can import it again.")
    if provider in ("subsonic", "jellyfin"):
        return _t("It is deleted on the server ({}). This cannot be undone from here.",
                  display_name or "Subsonic")
    if provider == "local":
        return _t("It is deleted from the local library. This cannot be undone.")
    return _t("Check with your music service whether it can be recovered.")


class CardScreen(FitButtons, CardNav, ModalScreen):
    """A centred card with the sign-in screen's look (setup_screen.py: same
    width, frame, colours, spacing). Subclasses yield ``self._card(...)``."""

    BINDINGS = [("escape", "cancel", _t("Cancel"))]
    DEFAULT_CLASSES = CARD_CLASS
    DEFAULT_CSS = card_css("CardScreen")

    def _card(self, title: str, *parts, subtitle: str = "", card_id: Optional[str] = None,
              body_id: Optional[str] = None) -> Vertical:
        # The body scrolls (mouse wheel; the focused field is scrolled into
        # view) but is no Tab stop of its own (Opus E review).
        body = VerticalScroll(*parts, classes="card-body", id=body_id)
        body.can_focus = False
        card = Vertical(body, classes="card", id=card_id)
        card.border_title = title
        if subtitle:
            card.border_subtitle = subtitle
        return card

    @staticmethod
    def _row(label: str, *widgets) -> Horizontal:
        return Horizontal(Static(label, classes="card-label"), *widgets, classes="card-row")

    def _set_error(self, text: str) -> None:
        try:
            w = self.query_one(".card-error", Static)
            w.update(("▲ " + text) if text else "")
            w.display = bool(text)
        except Exception:
            logger.debug("card: error line not updated", exc_info=True)

    def on_mount(self) -> None:
        # Textual also runs the subclasses' on_mount (it walks the MRO): the
        # fields already hold their starting values here.
        self._remember_inputs()
        hide_empty_lines(self, ".card-error, .card-status, #cp_note")
        self._fit_buttons_soon()

    def _remember_inputs(self) -> None:
        self._input_defaults = remember_inputs(self)

    def _typed_something(self) -> bool:
        return typed_something(self, getattr(self, "_input_defaults", {}))

    def action_cancel(self) -> None:
        """Esc: closes at once; with something typed, asks first (Opus E)."""
        if self._typed_something():
            ask_discard(self, lambda: self.dismiss(None))
            return
        self.dismiss(None)


def remember_inputs(screen) -> dict:
    """The starting value of each Input of ``screen`` (to tell typed text)."""
    return {w: (w.value or "").strip() for w in screen.query(Input)}


def typed_something(screen, defaults: dict) -> bool:
    """True when a visible Input holds text that was not there at the start."""
    for w in screen.query(Input):
        if not w.display or not all(getattr(p, "display", True) for p in w.ancestors_with_self if p is not screen):
            continue
        if (w.value or "").strip() != defaults.get(w, ""):
            return True
    return False


def ask_discard(screen, on_discard) -> None:
    """Push the "are you sure you want to leave?" card (Keep editing focused). Discard runs
    ``on_discard``; keeping puts the focus back where it was."""
    if isinstance(screen.app.screen, DiscardTypedScreen):
        return
    before = screen.focused

    def done(discard) -> None:
        if discard is True:
            on_discard()
            return
        try:
            if before is not None and before.is_attached:
                before.focus()
        except Exception:
            logger.debug("discard: focus not restored", exc_info=True)
    screen.app.push_screen(DiscardTypedScreen(), done)


def _choice_label(text: str, on: bool) -> str:
    return ("● " if on else "") + text


class CreatePlaylistScreen(CardScreen):
    """Name, then (when the provider keeps them) description, visibility and
    collaborative. Dismisses with ``{"name", "description", "public",
    "collaborative"}`` or None."""

    def __init__(self, where: str, *, visibility: bool = True, description: bool = True, name: str = ""):
        super().__init__()
        self._where = where
        self._has_vis = bool(visibility)
        self._has_desc = bool(description)
        self._name0 = name
        self._has_col = bool(visibility)   # Edit on Subsonic: public, no collaborative
        self._desc0 = ""
        self.public = False            # the old prompts' default: N (private)
        self.collaborative = False

    def compose(self) -> ComposeResult:
        self.name_input = Input(value=self._name0, placeholder=_t("Playlist name…"), id="cp_name", compact=True)
        parts = [Static(self._step_text(), classes="card-step"),
                 self._row(_t("Name"), self.name_input)]
        self.desc_input: Optional[Input] = None
        if self._has_desc:
            self.desc_input = Input(value=self._desc0, placeholder=_t("Optional"), id="cp_desc", compact=True)
            parts.append(self._row(_t("Description"), self.desc_input))
        if self._has_vis:
            parts.append(self._row(_t("Visibility"),
                                   Button(_choice_label(_t("Private"), True), id="cp_vis_private", variant="primary", compact=True),
                                   Button(_t("Public"), id="cp_vis_public", compact=True)))
        if self._has_col:
            parts.append(self._row(_t("Collaborative"),
                                   Button(_choice_label(_t("No"), True), id="cp_col_no", variant="primary", compact=True),
                                   Button(_t("Yes"), id="cp_col_yes", compact=True)))
            parts.append(Static("", id="cp_note", classes="card-muted"))
        parts.append(Static("", classes="card-error"))
        parts.append(Horizontal(Button(self._ok_label(), variant="primary", id="cp_create", compact=True),
                                Button(_t("Cancel"), id="cp_cancel", compact=True), classes="card-buttons"))
        parts.append(Static(self.keys_text(), classes="card-keys"))
        yield self._card(self._title_text(), *parts)

    # Overridden by EditPlaylistScreen (same card, other words).
    def _step_text(self) -> str:
        return _t("New playlist {}", rich_escape(self._where))

    def _ok_label(self) -> str:
        return _t("Create")

    def _title_text(self) -> str:
        return _t("♫ Create playlist")

    def keys_text(self) -> str:
        """The keys line, for the fields this card has (tests compare it)."""
        if self._has_vis:
            return _t(KEYS_CREATE_VIS)
        return _t(KEYS_CREATE_DESC if self._has_desc else KEYS_CREATE_NAME)

    def on_mount(self) -> None:
        self.name_input.focus()

    def _choices(self) -> tuple:
        return (bool(self.public), bool(self.collaborative))

    def _typed_something(self) -> bool:
        """Esc / Cancel ask first after any change, the options too."""
        start = getattr(self, "_choices0", None)
        return super()._typed_something() or (start is not None and self._choices() != start)

    def _remember_inputs(self) -> None:
        super()._remember_inputs()
        self._choices0 = self._choices()

    def _paint_choices(self) -> None:
        pairs = (("cp_vis_private", _t("Private"), not self.public), ("cp_vis_public", _t("Public"), self.public),
                 ("cp_col_no", _t("No"), not self.collaborative), ("cp_col_yes", _t("Yes"), self.collaborative))
        for bid, text, on in pairs:
            try:
                b = self.query_one(f"#{bid}", Button)
            except Exception:
                continue
            b.label = _choice_label(text, on)
            b.variant = "primary" if on else "default"
        try:
            note = self.query_one("#cp_note", Static)
            set_line(note, _t("Collaborative playlists are always private (Spotify's rule).")
                     if self.collaborative else "")
        except Exception:
            pass

    def on_button_pressed(self, event: Button.Pressed) -> None:
        event.stop()
        bid = event.button.id or ""
        if bid == "cp_create":
            self._submit()
        elif bid == "cp_cancel":
            self.action_cancel()
        elif bid in ("cp_vis_private", "cp_vis_public"):
            self.public = bid == "cp_vis_public"
            if self.public:
                self.collaborative = False
            self._paint_choices()
        elif bid in ("cp_col_no", "cp_col_yes"):
            self.collaborative = bid == "cp_col_yes"
            if self.collaborative:
                self.public = False
            self._paint_choices()

    def on_input_submitted(self, event: Input.Submitted) -> None:
        event.stop()
        if event.input is self.name_input and not (event.value or "").strip():
            self._set_error(_t("The playlist needs a name."))
            return
        if event.input is self.name_input and self.desc_input is not None:
            self.desc_input.focus()
            return
        self._submit()

    def _submit(self) -> None:
        name = (self.name_input.value or "").strip()
        if not name:
            self._set_error(_t("The playlist needs a name."))
            self.name_input.focus()
            return
        desc = (self.desc_input.value or "").strip() if self.desc_input is not None else ""
        self.dismiss({"name": name, "description": desc,
                      "public": bool(self.public and not self.collaborative),
                      "collaborative": bool(self.collaborative)})


KEYS_EDIT_VIS = ("Enter in a text field: next / save · Enter or Space on an option: choose · "
                 "↑↓ rows · ←→ options · Tab move · Esc cancel")
KEYS_EDIT = "Enter next field / save · ↑↓ Tab move · ←→ buttons · Esc cancel"


class EditPlaylistScreen(CreatePlaylistScreen):
    """Edit playlist (Ctrl+E): the Create card with the current values and only
    the fields the provider keeps (``fields`` of ``playlist_edit_spec``).
    Dismisses with the CHANGED values only (``{"name": …, "public": …}``), or
    None. Collaborative forces private, as when creating."""

    def __init__(self, where: str, fields, values: dict):
        fields = set(fields or ())
        super().__init__(where, visibility="public" in fields, description="description" in fields,
                         name=str((values or {}).get("name") or ""))
        self._has_col = "collaborative" in fields
        self._values = dict(values or {})
        self._desc0 = str(self._values.get("description") or "")
        self.public = bool(self._values.get("public"))
        self.collaborative = bool(self._values.get("collaborative")) and self._has_col
        if self.collaborative:
            self.public = False

    def _step_text(self) -> str:
        return _t("Edit «{}» {}", rich_escape(str(self._values.get("name") or "")), rich_escape(self._where))

    def _ok_label(self) -> str:
        return _t("Save")

    def _title_text(self) -> str:
        return _t("✎ Edit playlist")

    def keys_text(self) -> str:
        return _t(KEYS_EDIT_VIS if self._has_vis else KEYS_EDIT)

    def on_mount(self) -> None:
        self._paint_choices()
        self.name_input.focus()

    def _changes(self) -> dict:
        new = {"name": (self.name_input.value or "").strip()}
        if self.desc_input is not None:
            new["description"] = (self.desc_input.value or "").strip()
        if self._has_vis:
            new["public"] = bool(self.public and not self.collaborative)
        if self._has_col:
            new["collaborative"] = bool(self.collaborative)
        old = {"name": str(self._values.get("name") or "").strip(),
               "description": str(self._values.get("description") or "").strip(),
               "public": bool(self._values.get("public")), "collaborative": bool(self._values.get("collaborative"))}
        return {k: v for k, v in new.items() if v != old[k]}

    def _submit(self) -> None:
        if not (self.name_input.value or "").strip():
            self._set_error(_t("The playlist needs a name."))
            self.name_input.focus()
            return
        changes = self._changes()
        if not changes:
            self._set_error(_t("Nothing has changed: edit a field, or Esc to cancel."))
            return
        self.dismiss(changes)


class ImportPlaylistsScreen(CardScreen):
    """Library > Import Playlists: one field (link, id or file path) in the same
    card as Create playlist. ``text`` is the provider's help (first line = title,
    last line = "press Enter", which the keys line replaces). Dismisses with
    the typed string, or None."""

    def __init__(self, text: str, placeholder: str):
        super().__init__()
        lines = (text or "").split("\n")
        self._title = lines[0] if lines else ""
        self._help = "\n".join(lines[1:-1] if len(lines) > 2 else lines[1:])
        self._placeholder = placeholder

    def compose(self) -> ComposeResult:
        self.link_input = Input(placeholder=self._placeholder, id="ip_link", compact=True)
        parts = [Static(self._title.replace("[b]", "").replace("[/b]", ""), classes="card-step")]
        if self._help.strip():
            parts.append(Static(self._help, classes="card-text"))
        parts += [self._row(_t("Link or file"), self.link_input),
                  Static("", classes="card-error"),
                  Horizontal(Button(_t("Import"), variant="primary", id="ip_ok", compact=True),
                             Button(_t("Cancel"), id="ip_cancel", compact=True), classes="card-buttons"),
                  Static(_t(KEYS_IMPORT), classes="card-keys")]
        yield self._card(_t("♫ Import playlists"), *parts)

    def on_mount(self) -> None:
        self.link_input.focus()

    def _submit(self) -> None:
        raw = (self.link_input.value or "").strip()
        if not raw:
            self._set_error(_t("Type or paste a playlist link or a file path."))
            self.link_input.focus()
            return
        self.dismiss(raw)

    def on_input_submitted(self, event: Input.Submitted) -> None:
        event.stop()
        self._submit()

    def on_button_pressed(self, event: Button.Pressed) -> None:
        event.stop()
        if event.button.id == "ip_ok":
            self._submit()
        else:
            self.dismiss(None)


class MarkSelectionList(SelectionList):
    """A SelectionList whose marks look like Multi-Add's: «·» (dim) when off,
    «●» in the accent colour when on (``x`` with SPT_TUI_ASCII), not Textual's
    ▐X▌ button."""

    def _get_left_gutter_width(self) -> int:
        return 2

    def render_line(self, y: int) -> Strip:
        from textual.widgets import OptionList
        from textual.widgets.option_list import OptionDoesNotExist
        line = OptionList.render_line(self, y)
        try:
            opt = self.get_option_at_index(self.scroll_offset[1] + y)
        except OptionDoesNotExist:
            return line
        from ..constants import USE_ASCII
        on = opt.value in self._selected
        base = next(iter(line)).style if len(line) else None
        try:
            accent = self.app._accent_hex()
        except Exception:
            accent = "#27e1c1"
        st = (RichStyle(bold=True, color=accent) if on else RichStyle(dim=True))
        if base is not None and base.bgcolor is not None:
            st = RichStyle(bgcolor=base.bgcolor) + st
        mark = ("x" if USE_ASCII else "●") if on else "·"
        gap = Segment(" ", base) if base is not None else Segment(" ")
        return Strip([Segment(mark, st), gap, *line])


class ReadingScreen(CardScreen):
    """Shown at once while a slow library is read, in the place of the card that follows: only a
    line on the status bar looked like Enter had done nothing, and the keys pressed meanwhile kept
    the next card from opening. Any key but Esc is ignored."""

    def __init__(self, title: str, text: str, on_cancel=None):
        super().__init__()
        self._title = title
        self._text = text
        self._on_cancel = on_cancel
        self._key_at = 0.0
        self.over = False               # cancelled or finished: a late answer is not for it

    def compose(self) -> ComposeResult:
        yield self._card(self._title, Static(self._text, classes="card-text"),
                         LoadingIndicator(id="reading_dots"),
                         Static(_t("Esc cancel"), classes="card-keys"))

    def on_mount(self) -> None:
        dots = self.query_one("#reading_dots")
        dots.styles.height = 1
        dots.styles.margin = (1, 0)
        # A quick answer goes straight to the next card, without a window that flashes by.
        card = self.query_one(".card")
        card.visible = False
        self.set_timer(0.15, lambda: setattr(card, "visible", True))

    def action_cancel(self) -> None:
        if self.over:
            return
        self.over = True
        self.dismiss(None)
        if self._on_cancel is not None:
            self._on_cancel()

    QUIET_S = 0.4

    def on_key(self, event) -> None:
        self._key_at = time.monotonic()

    def finish(self, then=None) -> None:
        """Close it and, in the same repaint, open what follows (``then()``)."""
        if self.over:
            return
        app = self.app
        # Another card over it (a tiny window), or somebody still pressing Enter, who would choose
        # something in the next card without seeing it: wait.
        if app.screen is not self or time.monotonic() - self._key_at < self.QUIET_S:
            if self in app.screen_stack:
                app.set_timer(0.2, lambda: self.finish(then))
            return
        self.over = True
        with app.batch_update():
            app.pop_screen()
            if then is not None:
                then()


def open_reading(app, title: str, text: str, on_cancel=None) -> Optional[ReadingScreen]:
    """The card, or None when another one is open (the status line has to do)."""
    if len(getattr(app, "screen_stack", ()) or ()) != 1:
        return None
    card = ReadingScreen(title, text, on_cancel)
    app.push_screen(card)
    return card


class ImportSpotifyScreen(CardScreen):
    """Library > Import from Spotify: what to bring over, in the same card as
    Create playlist. ``options`` are ``(label, key)``; dismisses with the list
    of marked keys (never empty) or None."""

    def __init__(self, options, into: str, *, title: str = "", step: str = "", text: str = "",
                 subtitle: Optional[str] = None):
        super().__init__()
        self._subtitle = subtitle
        self._into = into
        # Send to Navidrome reuses this card with its own title and lines
        # (already translated); the defaults are Import from Spotify's.
        self._title = title
        self._step = step
        self._text = text
        self.selection = MarkSelectionList(*list(options), classes="import-selection")
        self.start_button = Button(_t("Import selected"), variant="primary", id="is_ok", compact=True)

    def compose(self) -> ComposeResult:
        yield self._card(
            self._title or _t("⇪ Import from Spotify"),
            Static(self._step or _t("Into {}'s local library", rich_escape(self._into)), classes="card-step"),
            Static(self._text or _t("Spotify is only read, never changed. Each song is matched by search; doubtful "
                                    "matches are imported marked '(? check match)'."), classes="card-text"),
            self.selection,
            Static("", classes="card-error"),
            Horizontal(self.start_button, Button(_t("Cancel"), id="is_cancel", compact=True), classes="card-buttons"),
            Static(_t(KEYS_IMPORT_SPOTIFY), classes="card-keys"),
            # Spotify's Developer Policy (III.9) allows moving a user's OWN data and playlists' metadata.
            subtitle=self._subtitle if self._subtitle is not None else _t("your own data only"))

    # Rows the card needs besides the list (borders, title, step, text, error line, buttons,
    # key hint): a fixed 16-row list pushed the buttons off a 20-row terminal.
    _LIST_OVERHEAD = 14

    def _fit_list(self) -> None:
        """A first guess from the terminal height, then (after the layout) the list gives up
        exactly the rows the body overflows by: a long step/text line wraps to more rows than
        the constant counts, and the key hint used to end up cut off at 70x20."""
        try:
            room = self.app.size.height - self._LIST_OVERHEAD
            self.selection.styles.max_height = max(3, min(16, room))
        except Exception:
            pass
        self.call_after_refresh(self._fit_list_measured)

    def _fit_list_measured(self) -> None:
        try:
            body = self.query_one(".card-body")
            over = body.virtual_size.height - body.size.height
            if over > 0:
                cur = self.selection.outer_size.height
                self.selection.styles.max_height = max(3, cur - over)
        except Exception:
            logger.debug("import card: list not fitted", exc_info=True)

    def on_mount(self) -> None:
        self._fit_list()
        self.selection.focus()

    def on_resize(self, event) -> None:
        self._fit_list()

    def _nav_key(self, key: str) -> bool:
        """The list moves itself; only at its ends do ↑↓ leave it (↓ to the buttons)."""
        cur = self.focused
        if cur is self.selection:
            if key == "down" and self.selection.highlighted in (None, self.selection.option_count - 1):
                self.start_button.focus()
                return True
            if key == "up" and self.selection.highlighted in (None, 0):
                return True                   # no wrap to the last item
            return False
        if key == "up" and isinstance(cur, Button):
            self.selection.focus()            # the buttons' row is under the list
            return True
        return super()._nav_key(key)

    def _submit(self) -> None:
        chosen = list(self.selection.selected or [])
        if not chosen:
            self._set_error(_t("Mark at least one item (Space) to import."))
            self.selection.focus()
            return
        self.dismiss(chosen)

    def on_button_pressed(self, event: Button.Pressed) -> None:
        event.stop()
        if event.button.id == "is_ok":
            self._submit()
        else:
            self.dismiss(None)


class DeletePlaylistScreen(CardScreen):
    """Two steps: type the playlist's name, then "Are you sure?" (No focused).
    Dismisses with True (delete) or None."""

    def __init__(self, name: str, where: str = "", *, confirm_keys: Iterable[str] = (),
                 tracks: Optional[int] = None, effect: str = ""):
        super().__init__()
        self._name = name or ""
        self._where = where
        self._confirm_keys = {k for k in confirm_keys if k}
        self._tracks = tracks
        self._effect = effect or ""
        self.stage = "name"

    def keys_text(self, stage: str) -> str:
        if stage == "name":
            return _t(KEYS_DELETE_1)
        if self._confirm_keys:
            from ..ui.keymap import display_key
            shown = " / ".join(display_key(k) for k in sorted(self._confirm_keys))
            return _t(KEYS_DELETE_2_KEY, shown)
        return _t(KEYS_DELETE_2)

    def _context_line(self, idw: str) -> Static:
        """«Name» · 176 tracks (the count only when known)."""
        return Static(context_text(self._name, self._tracks), id=idw, classes="card-text card-context")

    def compose(self) -> ComposeResult:
        self.name_input = Input(placeholder=_t("Type: {}", self._name), id="dp_name", compact=True)
        what = _t("This removes «{}» from your library {}.", rich_escape(self._name), rich_escape(self._where)) \
            if self._where else _t("This removes «{}» from your library.", rich_escape(self._name))
        step1 = Vertical(
            Static(_t("Step 1 of 2 · Type its name"), classes="card-step"),
            self._context_line("dp_ctx1"),
            Static(what, classes="card-text"),
            Static(_t("Type the playlist's name exactly to go on:"), classes="card-text"),
            self.name_input,
            Static("", classes="card-error"),
            Horizontal(Button(_t("Continue"), variant="primary", id="dp_next", compact=True),
                       Button(_t("Cancel"), id="dp_cancel", compact=True), classes="card-buttons"),
            Static(self.keys_text("name"), classes="card-keys"),
            id="dp_step1")
        step1.styles.height = "auto"
        step2 = Vertical(
            Static(_t("Step 2 of 2 · Are you sure?"), classes="card-step"),
            self._context_line("dp_ctx2"),
            Static(_t("Do you really want to delete «{}»?", rich_escape(self._name)), classes="card-warn"),
            Static(rich_escape(self._effect), id="dp_effect", classes="card-text"),
            Horizontal(Button(_t("No, keep it"), variant="primary", id="dp_no", compact=True),
                       Button(_t("Yes, delete it"), variant="error", id="dp_yes", compact=True), classes="card-buttons"),
            Static(self.keys_text("confirm"), classes="card-keys"),
            id="dp_step2")
        step2.styles.height = "auto"
        step2.display = False
        yield self._card(_t("✖ Delete playlist"), step1, step2)

    def on_mount(self) -> None:
        self.query_one("#dp_effect").display = bool(self._effect)
        self.name_input.focus()

    def _go_confirm(self) -> None:
        typed = (self.name_input.value or "").strip()
        if typed != self._name.strip():
            self._set_error(_t("The name does not match: type «{}» exactly.", rich_escape(self._name)))
            self.name_input.focus()
            return
        self.stage = "confirm"
        self.query_one("#dp_step1").display = False
        self.query_one("#dp_step2").display = True
        self.query_one("#dp_no", Button).focus()

    def on_input_submitted(self, event: Input.Submitted) -> None:
        event.stop()
        self._go_confirm()

    def on_button_pressed(self, event: Button.Pressed) -> None:
        event.stop()
        bid = event.button.id or ""
        if bid == "dp_next":
            self._go_confirm()
        elif bid == "dp_yes":
            self.dismiss(True)
        else:
            self.dismiss(None)

    def on_key(self, event) -> None:
        if self.stage == "confirm":
            key = getattr(event, "key", "")
            if key in YES_KEYS or key in self._confirm_keys:
                event.stop()
                event.prevent_default()
                self.dismiss(True)
                return
            if key in NO_KEYS:
                event.stop()
                event.prevent_default()
                self.dismiss(None)
                return
        # The arrows / Space: CardNav.on_key, which Textual runs next (MRO).

    def action_cancel(self) -> None:
        # At step 2 Esc means "No, keep it": nothing typed is lost there.
        if self.stage == "confirm":
            self.dismiss(None)
            return
        super().action_cancel()


class DiscardTypedScreen(CardScreen):
    """Esc on a card with unsaved changes: "Are you sure you want to leave?". The safe
    answer, Keep editing, is focused; Esc here also keeps editing. Dismisses
    with True (discard) or None."""

    DEFAULT_CSS = """
    DiscardTypedScreen .card { width: 60; }
    """

    def compose(self) -> ComposeResult:
        yield self._card(
            _t("Discard?"),
            Static(_t("Are you sure you want to leave? Your changes will not be saved."), classes="card-warn"),
            Horizontal(Button(_t("Keep editing"), variant="primary", id="dt_keep", compact=True),
                       Button(_t("Discard"), variant="error", id="dt_discard", compact=True), classes="card-buttons"),
            Static(_t(KEYS_DISCARD), classes="card-keys"))

    def on_mount(self) -> None:
        self.query_one("#dt_keep", Button).focus()

    def on_button_pressed(self, event: Button.Pressed) -> None:
        event.stop()
        self.dismiss(True if event.button.id == "dt_discard" else None)

    def action_cancel(self) -> None:
        self.dismiss(None)


class CancelJobScreen(CardScreen):
    """Ctrl+X while an import / upload runs: "Cancel it?". The safe answer, Keep going, is focused;
    Esc keeps it running too. Dismisses with True (cancel) or None."""

    DEFAULT_CSS = """
    CancelJobScreen .card { width: 64; }
    """

    def __init__(self, what: str = "") -> None:
        super().__init__()
        self._what = what

    def compose(self) -> ComposeResult:
        yield self._card(
            _t("Cancel the job?"),
            Static(_t("Stop the running import / upload?"), classes="card-warn"),
            Static(_t("What already arrived stays (on the server or in your library) and the playlists "
                      "are made with it. A later run resumes where this one stopped."), classes="card-help"),
            Horizontal(Button(_t("Keep going"), variant="primary", id="cj_keep", compact=True),
                       Button(_t("Cancel job"), variant="error", id="cj_cancel", compact=True), classes="card-buttons"),
            Static(_t(KEYS_CANCEL_JOB), classes="card-keys"))

    def on_mount(self) -> None:
        self.query_one("#cj_keep", Button).focus()

    def on_button_pressed(self, event: Button.Pressed) -> None:
        event.stop()
        self.dismiss(True if event.button.id == "cj_cancel" else None)

    def action_cancel(self) -> None:
        self.dismiss(None)


KEYS_BULK_ADD = "Enter or Space press · ←→ move · Esc cancel"


class ConfirmBulkAddScreen(CardScreen):
    """«Add N tracks from <album / playlist>?» before the playlist picker (a
    big container). A card, so the view under it stays as it is (2026-11-26;
    it used to take the right panel). Dismisses with True (choose a playlist)
    or None."""

    DEFAULT_CSS = """
    ConfirmBulkAddScreen .card { width: 60; }
    """

    def __init__(self, count: int, label: str) -> None:
        super().__init__()
        self._count, self._label = count, label

    def compose(self) -> ComposeResult:
        yield self._card(
            _t("Add to playlist"),
            Static(_t("Add {} tracks from {}?", self._count, rich_escape(self._label)), classes="card-step"),
            Horizontal(Button(_t("Choose a playlist"), variant="primary", id="ba_ok", compact=True),
                       Button(_t("Cancel"), id="ba_cancel", compact=True), classes="card-buttons"),
            Static(_t(KEYS_BULK_ADD), classes="card-keys"))

    def on_mount(self) -> None:
        self.query_one("#ba_ok", Button).focus()

    def on_button_pressed(self, event: Button.Pressed) -> None:
        event.stop()
        self.dismiss(True if event.button.id == "ba_ok" else None)

    def action_cancel(self) -> None:
        self.dismiss(None)
