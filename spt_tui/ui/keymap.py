"""Every key of the app in one table.

The same table feeds Textual's ``BINDINGS`` (``bindings()``), the Help view
(``help_markup()``), the key editor in Settings and the user's overrides, so a
key can never be documented one way and bound another.

User overrides live in ``<data>/keybindings.json``::

    {"next": "n,ctrl+right", "toggle_lyrics": "y", "toggle_mute": ""}

action name -> keys (comma separated or a list; ``""`` / ``null`` unbinds).
Key names are Textual's (``ctrl+s``, ``f5``, ``space``, ``question_mark`` or
the character itself: ``?``). Unknown actions and clashes are reported, never
fatal: the app must always start.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

from .. import config
from ..config import logger
from ..i18n import t
from ..i18n import t as _t

FILE_NAME = "keybindings.json"


@dataclass(frozen=True)
class KeyDef:
    action: str          # Textual action name; also the binding id and the JSON key
    keys: str            # default keys, comma separated
    label: str           # short text for the bottom bar
    help: str            # one line for the Help view
    section: str
    show: bool = True    # in the bottom bar
    fixed: bool = False  # part of the navigation model: listed, not remappable


S_NAV, S_PLAY, S_VIEWS, S_LIB, S_APP = "Navigation", "Playback", "Views", "Library & playlists", "App"
SECTIONS = (S_NAV, S_PLAY, S_VIEWS, S_LIB, S_APP)

KEYS: Tuple[KeyDef, ...] = (
    # --- Navigation ---------------------------------------------------------
    KeyDef("escape_to_menu", "escape", "Menu", "Back: cancel what is open, then return to the main menu", S_NAV, fixed=True),
    KeyDef("cursor_up", "up", "Up", "Move up", S_NAV, fixed=True),
    KeyDef("cursor_down", "down", "Down", "Move down", S_NAV, fixed=True),
    KeyDef("open", "enter", "Open/Play", "Open / play the highlighted item", S_NAV, fixed=True),
    KeyDef("focus_search", "/", "Search", "Search · on an open list, filter its rows", S_NAV),
    KeyDef("toggle_sidebar", "ctrl+b", "Sidebar", "Hide / show the left sidebar", S_NAV),
    KeyDef("refresh", "ctrl+r", "Refresh", "Reload the open view", S_NAV),
    # --- Playback -----------------------------------------------------------
    KeyDef("play_pause", "space", "Play/Pause", "Play / pause", S_PLAY),
    KeyDef("mini_mode", "V", "Mini mode", "Only the player bar", S_PLAY),
    KeyDef("sleep_timer", "T", "Sleep timer", "Stop the music after 15, 30, 60 or 90 minutes", S_PLAY),
    KeyDef("next", "n", "Next", "Next track", S_PLAY),
    KeyDef("prev_logic", "p", "Prev/Restart", "Previous track (restarts the current one first)", S_PLAY),
    KeyDef("seek_back", "ctrl+left", "Seek -", "Seek back (seconds set in Settings)", S_PLAY),
    KeyDef("seek_fwd", "ctrl+right", "Seek +", "Seek forward", S_PLAY),
    KeyDef("volume_down", "-", "Vol -", "Volume down", S_PLAY),
    KeyDef("volume_up", "+", "Vol +", "Volume up", S_PLAY),
    KeyDef("toggle_mute", "m", "Mute", "Mute / unmute", S_PLAY),
    KeyDef("toggle_repeat", "r", "Repeat", "Repeat: off → list → track", S_PLAY),
    KeyDef("toggle_shuffle", "ctrl+s", "Shuffle", "Shuffle on / off", S_PLAY),
    KeyDef("eq_next", "e,E", "EQ", "Equalizer: next preset (mpv providers)", S_PLAY, show=False),
    KeyDef("speed_down", "comma", "Speed -", "Playback speed down 0.05×", S_PLAY, show=False),
    KeyDef("speed_up", "full_stop", "Speed +", "Playback speed up 0.05×", S_PLAY, show=False),
    KeyDef("speed_reset", "equals_sign", "Speed 1×", "Playback speed back to 1×", S_PLAY, show=False),
    KeyDef("queue_track", "c", "Queue", "Add the highlighted track to the queue (plays next)", S_PLAY),
    KeyDef("start_radio", "R", "Radio", "Radio from the highlighted track, artist or playlist", S_PLAY),
    # --- Views --------------------------------------------------------------
    KeyDef("open_queue", "ctrl+c", "Queue", "Queue view", S_VIEWS),
    KeyDef("toggle_lyrics", "l", "Lyrics", "Lyrics (synced when available)", S_VIEWS),
    KeyDef("lyrics_mode", "k", "Karaoke", "Lyrics: line by line ⇄ karaoke (word by word)", S_VIEWS, show=False),
    KeyDef("lyrics_offset_down", "left_square_bracket", "Lyrics -0.25s", "Lyrics: shift 0.25 s earlier for this song", S_VIEWS, show=False),
    KeyDef("lyrics_offset_up", "right_square_bracket", "Lyrics +0.25s", "Lyrics: shift 0.25 s later", S_VIEWS, show=False),
    KeyDef("lyrics_offset_down_big", "left_curly_bracket", "Lyrics -1s", "Lyrics: shift 1 s earlier", S_VIEWS, show=False),
    KeyDef("lyrics_offset_up_big", "right_curly_bracket", "Lyrics +1s", "Lyrics: shift 1 s later", S_VIEWS, show=False),
    KeyDef("queue_move_up", "shift+up", "Move up", "Move the highlighted song (Queue, own playlist), playlist or Library entry up", S_VIEWS, show=False),
    KeyDef("queue_move_down", "shift+down", "Move down", "Move the highlighted song (Queue, own playlist), playlist or Library entry down", S_VIEWS, show=False),
    KeyDef("queue_remove", "delete", "Remove", "Queue view: remove the highlighted song", S_VIEWS, show=False),
    KeyDef("queue_save", "A", "Save queue", "Queue view: save the queue as a new playlist", S_VIEWS, show=False),
    KeyDef("lyrics_save", "L", "Save lyrics", "Lyrics: save them with the offset applied as your own .lrc", S_VIEWS, show=False),
    KeyDef("toggle_visualizer", "v", "Visualizer", "Visualizer (cava, real system audio)", S_VIEWS),
    KeyDef("visualizer_mirror", "M", "Mirror", "Visualizer: mirrored ⇄ plain bars", S_VIEWS, show=False),
    KeyDef("toggle_cover", "i", "Cover", "Cover art of what is playing, full panel", S_VIEWS),
    KeyDef("show_stats", "y", "Stats", "Listening stats: your local history, top tracks and artists", S_VIEWS, show=False),
    KeyDef("manage_devices", "d", "Devices", "Devices (transfer playback)", S_VIEWS),
    KeyDef("server_browse", "b", "Server browse", "Server Library: next view", S_VIEWS),
    # --- Library & playlists -------------------------------------------------
    KeyDef("toggle_favorite", "f", "Favorite", "Like / unlike · save or follow an album, artist, playlist", S_LIB),
    KeyDef("add_to_playlist", "ctrl+shift+p", "Add to Playlist", "Add the track (or a whole album / playlist) to a playlist", S_LIB),
    KeyDef("save_to_playlist", "F", "Save to…", "Save the song playing (or the highlighted one) to a playlist you choose", S_LIB),
    KeyDef("copy_playlist", "C", "Copy / sync", "Copy somebody else's playlist into a private one of yours, or bring a copy up to date", S_LIB),
    KeyDef("check_playlist", "D", "Check playlist", "Repeated and unavailable songs of your playlist (again: remove the repeats)", S_LIB),
    KeyDef("undo_remove", "U", "Undo remove", "Put back the last song removed from a playlist", S_LIB),
    KeyDef("open_in_spotify", "Z", "Open in Spotify", "Open the highlighted item (or the song playing) in Spotify", S_LIB),
    KeyDef("toggle_multi_add", "ctrl+l", "Multi-Add", "Multi-Add: mark songs of the list (Enter, Shift+↑↓, a, i, u) and add them to a playlist", S_LIB),
    KeyDef("sort_playlist", "s", "Sort", "Sort the open list (next column)", S_LIB),
    KeyDef("reverse_playlist_sort", "S", "Sort ↑↓", "Reverse the sort", S_LIB),
    KeyDef("delete", "ctrl+d", "Delete", "Delete the playlist / remove the item", S_LIB),
    KeyDef("edit_playlist", "ctrl+e", "Edit playlist", "Edit the highlighted sidebar playlist: name, description, public, collaborative (what the service allows)", S_LIB),
    KeyDef("prompt_import_playlists", "ctrl+t", "Import Playlist", "Import playlists", S_LIB),
    KeyDef("export_playlist", "w", "Export", "Export the highlighted / open playlist to .m3u8 and .json", S_LIB, show=False),
    KeyDef("transfer_playlist", "W", "Copy to…", "Copy the playlist to another provider (songs matched by search)", S_LIB, show=False),
    KeyDef("toggle_offline", "o", "Offline", "Download the highlighted song (again: delete the copy)", S_LIB),
    KeyDef("download_all", "O", "Download all", "Download every song of the open list", S_LIB),
    KeyDef("upload_navidrome", "u", "Send to Navidrome", "Open Send to Navidrome: upload songs and import playlists (WebDAV)", S_LIB),
    KeyDef("review_match", "g", "Check match", "Check how the highlighted song was matched when imported from Spotify (search again, choose another)", S_LIB, show=False),
    # --- App ----------------------------------------------------------------
    KeyDef("cancel_job", "ctrl+x", "Cancel job", "Cancel the running import / upload to Navidrome (what is done stays)", S_APP, show=False),
    KeyDef("choose_provider", "P", "Provider", "Music provider: Spotify, YouTube Music, Subsonic, Jellyfin, local files", S_APP),
    KeyDef("edit_keys", "ctrl+k", "Keys", "Change the keys (key editor)", S_APP, show=False),
    KeyDef("prompt_settings", "<", "Settings", "Settings", S_APP),
    KeyDef("help", "?,f1", "Help", "This help", S_APP),
    KeyDef("quit", "ctrl+q", "Quit", "Quit", S_APP, fixed=True),
)

BY_ACTION: Dict[str, KeyDef] = {k.action: k for k in KEYS}

# Keys the navigation model owns: an override that takes one of them would lock
# the user out of the interface.
RESERVED = frozenset({"escape", "enter", "up", "down", "left", "right", "tab", "shift+tab",
                      "ctrl+q", "ctrl+a", "ctrl+o", "ctrl+p", "backspace"})

# What is printed for a key (Help, the editor). Textual's names -> what is on the keycap.
_NAMES = {
    "question_mark": "?", "slash": "/", "minus": "-", "plus": "+", "less_than_sign": "<",
    "greater_than_sign": ">", "left_square_bracket": "[", "right_square_bracket": "]",
    "left_curly_bracket": "{", "right_curly_bracket": "}", "full_stop": ".", "comma": ",",
    "semicolon": ";", "colon": ":", "apostrophe": "'", "quotation_mark": '"', "equals_sign": "=",
    "underscore": "_", "asterisk": "*", "number_sign": "#", "at": "@", "exclamation_mark": "!",
    "ampersand": "&", "percent_sign": "%", "dollar_sign": "$", "circumflex_accent": "^",
    "grave_accent": "`", "tilde": "~", "vertical_line": "|", "backslash": "\\",
    "left_parenthesis": "(", "right_parenthesis": ")",
    "space": "Space", "enter": "Enter", "escape": "Esc", "tab": "Tab", "backspace": "Backspace",
    "delete": "Del", "insert": "Ins", "home": "Home", "end": "End", "pageup": "PgUp",
    "pagedown": "PgDn", "up": "↑", "down": "↓", "left": "←", "right": "→",
}
_CHARS = {v: k for k, v in _NAMES.items() if len(v) == 1}


def esc(text) -> str:
    """Escape ``text`` for Textual markup. ``rich.markup.escape`` is not enough:
    it leaves a lone ``[`` alone, and Textual then reads ``[   [/]`` as a tag, so
    the ``[`` key painted its whole Help row in the key colour."""
    out = str(text).replace("[", "\\[")
    if out.endswith("\\"):
        # A final backslash escapes the closing tag that follows ("Mix\\" + "[/b]"
        # showed "[/b]"); doubling it does not help in Textual, a zero-width space
        # does (R-2).
        out += "\u200b"
    return out


def display_key(key: str) -> str:
    """``ctrl+shift+p`` -> ``Ctrl+Shift+P``; ``question_mark`` -> ``?``; ``R`` -> ``Shift+R``; a bare ``d`` stays ``d``."""
    key = (key or "").strip()
    if not key:
        return ""
    parts = key.split("+") if key != "+" else ["+"]
    if key.endswith("++"):
        parts = key[:-2].split("+") + ["+"]
    mods, base = parts[:-1], parts[-1]
    # macOS keyboards call Alt "Option" (platform_support.modifier_label).
    from ..system.platform_support import modifier_label
    out = [modifier_label(m) for m in mods]
    if base in _NAMES:
        out.append(_NAMES[base])
    elif len(base) == 1 and base.isalpha():
        if base.isupper() and not mods:
            out.append("Shift")
        out.append(base.upper() if mods or base.isupper() else base)
    elif base.startswith("f") and base[1:].isdigit():
        out.append(base.upper())
    else:
        out.append(base)
    return "+".join(out)


def display_keys(keys: str) -> str:
    return " / ".join(display_key(k) for k in split_keys(keys)) or "—"


def split_keys(keys) -> List[str]:
    if keys is None:
        return []
    if isinstance(keys, (list, tuple)):
        items = [str(k) for k in keys]
    else:
        text = str(keys)
        # "," itself can be a key: written as "comma" in the file.
        items = text.split(",")
    return [k.strip() for k in items if k and k.strip()]


def normalize_key(key: str) -> str:
    """One spelling per key so clashes are found: ``?`` == ``question_mark``,
    modifiers lower-case and in Textual's order."""
    key = (key or "").strip()
    if not key:
        return ""
    if key == "+":
        return "plus"
    parts = key[:-2].split("+") + ["plus"] if key.endswith("++") else key.split("+")
    mods = sorted({m.strip().lower() for m in parts[:-1] if m.strip()},
                  key=lambda m: ("ctrl", "alt", "meta", "super", "hyper", "shift").index(m)
                  if m in ("ctrl", "alt", "meta", "super", "hyper", "shift") else 9)
    base = parts[-1].strip()
    if base in _CHARS:
        base = _CHARS[base]
    elif mods == ["shift"] and len(base) == 1 and base.isalpha():
        return base.upper()           # "shift+a" is what Textual sends as "A" (A-4)
    elif len(base) > 1 or mods:
        base = base.lower()           # "R" alone is Shift+R; with a modifier Textual sends lower case
    return "+".join(mods + [base])


_MODS = ("ctrl", "alt", "meta", "super", "hyper", "shift")
_BASE_NAMES: Optional[frozenset] = None


def known_key(key: str) -> bool:
    """Whether a normalized key is one a terminal can send: a character, a name
    Textual knows ("pageup", "f5", "full_stop"…) with known modifiers. A typo
    such as "ctl+x" left the action without a key and no word (F3B-12)."""
    global _BASE_NAMES
    if not key:
        return False
    if _BASE_NAMES is None:
        names = set(_NAMES)
        try:
            from textual.keys import Keys
            for k in Keys:
                names.add(str(k.value).rsplit("+", 1)[-1])
        except Exception:
            pass
        _BASE_NAMES = frozenset(names)
    parts = key.split("+")
    base, mods = parts[-1], parts[:-1]
    if any(m not in _MODS for m in mods):
        return False
    if len(base) == 1:
        return True
    return base in _BASE_NAMES or (base[:1] == "f" and base[1:].isdigit() and 1 <= int(base[1:]) <= 24)


def file_path() -> str:
    return os.path.join(config.CACHE_DIR, FILE_NAME)


class Keymap:
    """Defaults + the user's overrides. ``problems`` lists what was ignored."""

    def __init__(self, overrides: Optional[dict] = None):
        self.overrides: Dict[str, str] = {}
        self.problems: List[str] = []
        self._apply(overrides or {})

    # -- loading --------------------------------------------------------- #
    @classmethod
    def load(cls, path: Optional[str] = None) -> "Keymap":
        path = path or file_path()
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
        except FileNotFoundError:
            return cls()
        except (OSError, ValueError) as exc:
            km = cls()
            km.problems.append(_t("{} could not be read ({}): using the default keys.", FILE_NAME, type(exc).__name__))
            logger.warning("keybindings: %s unreadable (%s); a copy is kept as .bad", path, exc)
            try:
                import shutil
                shutil.copy2(path, path + ".bad")
            except OSError:
                pass
            return km
        if not isinstance(data, dict):
            km = cls()
            km.problems.append(_t("{} must be an object of action: keys. Using the default keys.", FILE_NAME))
            return km
        return cls(data)

    def _apply(self, data: dict) -> None:
        for action, value in data.items():
            if str(action).startswith("_"):
                continue                      # "_comment" and friends
            kd = BY_ACTION.get(action)
            if kd is None:
                self.problems.append(_t("Unknown action '{}' ignored.", action))
                continue
            if kd.fixed:
                self.problems.append(_t("'{}' is part of the navigation and cannot be changed.", action))
                continue
            if value is not None and not isinstance(value, (str, list, tuple)):
                # A number / object written by hand: keep the default, and say so (A-4).
                self.problems.append(_t("'{}' has an invalid value: using its default keys.", action))
                continue
            keys = [normalize_key(k) for k in split_keys(value)]
            unknown = [k for k in keys if not known_key(k)]
            if unknown:
                self.problems.append(_t("'{}': unknown key {} ignored.", action, ", ".join(unknown)))
                keys = [k for k in keys if known_key(k)]
                if not keys:
                    continue                  # nothing usable: the action keeps its default keys
            if not keys and str(value or "").strip():
                # "," or " , " is not "no key": the comma is written "comma" (A-4).
                # An empty "" stays silent: it is how Settings saves "no key".
                self.problems.append(_t("'{}' has no valid key ({}): left without a key.", action, str(value)))
            bad = [k for k in keys if k in RESERVED]
            if bad:
                self.problems.append(_t("{} is reserved for navigation (ignored for '{}').", display_key(bad[0]), action))
                keys = [k for k in keys if k not in RESERVED]
                if not keys:
                    continue
            self.overrides[action] = ",".join(dict.fromkeys(keys))
        # A key given to two actions: the one the user set wins over a default;
        # between two user settings the first keeps it.
        owner: Dict[str, str] = {}
        for action in list(self.overrides):
            kept = []
            for k in split_keys(self.overrides[action]):
                if k in owner:
                    self.problems.append(_t("{} is already '{}' (ignored for '{}').", display_key(k), owner[k], action))
                else:
                    owner[k] = action
                    kept.append(k)
            if kept or not split_keys(self.overrides[action]):
                self.overrides[action] = ",".join(kept)
            else:
                del self.overrides[action]     # every key clashed: keep its default
        self._owner = owner

    # -- reading --------------------------------------------------------- #
    def keys_for(self, action: str) -> str:
        """Effective keys: the override, or the defaults minus any key the user
        gave to another action."""
        if action in self.overrides:
            return self.overrides[action]
        kd = BY_ACTION.get(action)
        if kd is None:
            return ""
        taken = getattr(self, "_owner", {})
        return ",".join(k for k in split_keys(kd.keys) if normalize_key(k) not in taken)

    def is_default(self, action: str) -> bool:
        return action not in self.overrides

    def owner_of(self, key: str, *, skip: Optional[str] = None) -> Optional[str]:
        """Action that currently answers to ``key`` (other than ``skip``)."""
        nk = normalize_key(key)
        for kd in KEYS:
            if kd.action == skip:
                continue
            if nk in (normalize_key(k) for k in split_keys(self.keys_for(kd.action))):
                return kd.action
        return None

    # -- editing --------------------------------------------------------- #
    def set(self, action: str, keys) -> Optional[str]:
        """Bind ``action`` to ``keys``. Returns the reason it was refused, or None."""
        kd = BY_ACTION.get(action)
        if kd is None:
            return _t("Unknown action '{}'.", action)
        if kd.fixed:
            return _t("This key is part of the navigation and cannot be changed.")
        norm = [normalize_key(k) for k in split_keys(keys)]
        for k in norm:
            if k in RESERVED:
                return _t("{} is reserved for navigation.", display_key(k))
            other = self.owner_of(k, skip=action)
            if other:
                return _t("{} is already used by “{}”.", display_key(k), t(BY_ACTION[other].label))
        data = dict(self.overrides)
        data[action] = ",".join(dict.fromkeys(norm))
        self._rebuild(data)
        return None

    def reset(self, action: Optional[str] = None) -> None:
        data = {} if action is None else {a: v for a, v in self.overrides.items() if a != action}
        self._rebuild(data)

    def _rebuild(self, data: dict) -> None:
        self.overrides, self.problems = {}, []
        self._apply(data)

    def save(self, path: Optional[str] = None) -> bool:
        from ..library.local_library import atomic_write_json
        path = path or file_path()
        try:
            if not self.overrides:
                if os.path.exists(path):
                    os.remove(path)
                return True
            atomic_write_json(path, dict(sorted(self.overrides.items())), indent=2)
            return True
        except OSError:
            logger.exception("could not save %s", path)
            return False


# ---------------------------------------------------------------------- #
# Textual bindings and the Help text
# ---------------------------------------------------------------------- #
def hidden_actions() -> frozenset:
    """Actions that cannot work in this terminal (no images: the cover view): kept bound, so
    the key says why, but out of the bottom bar and Help. Empty when unsure."""
    try:
        from ..system import terminal_caps
        return frozenset() if terminal_caps.images_ok() else frozenset(terminal_caps.GATED_ACTIONS)
    except Exception:
        return frozenset()


def bindings() -> list:
    """The default ``BINDINGS`` (each with ``id`` = action so ``set_keymap`` can remap it)."""
    from textual.binding import Binding
    out = []
    for kd in KEYS:
        out.append(Binding(kd.keys, kd.action, t(kd.label), show=kd.show, id=kd.action))
    return out


FIXED_HELP: Tuple[Tuple[str, str], ...] = (
    ("Tab / Shift+Tab", "Cycle focus: Search, Help, Library, Playlists, content"),
    ("← / →", "Move between the sidebar and the content"),
    ("j / k", "Down / up in the sidebar sections"),
    ("Ctrl+A", "Multi-Add: select / deselect every row"),
)

# (keys, text) rows of the Search section of Help.
SEARCH_HELP: Tuple[Tuple[str, str], ...] = (
    ("/TRK / /ART / /ALB", "Start a search with a prefix for one full-size list: songs, artists, albums"),
    ("/PLY / /PDC / /EPS", "…playlists, podcasts, episodes"),
    ("Tab / ↑ ↓ ← →", "Without a prefix the results open in four panels: choose one, Enter goes into it, ← / → comes back out"),
)


def help_rows(keymap: Optional[Keymap] = None, query: str = "") -> List[tuple]:
    """``[(section, [(keys, text, changed)])]``, filtered by ``query`` (keys or text)."""
    km = keymap or Keymap()
    q = (query or "").strip().lower()
    hidden = hidden_actions()
    out = []
    for section in SECTIONS:
        rows = []
        for kd in KEYS:
            if kd.section != section or kd.action in hidden:
                continue
            shown = display_keys(km.keys_for(kd.action))
            text = t(kd.help)
            if q and q not in text.lower() and q not in kd.help.lower() and q not in shown.lower() \
                    and q not in kd.label.lower() and q not in t(kd.label).lower():
                continue
            rows.append((shown, text, not km.is_default(kd.action)))
        if section == S_NAV:
            for keys, text in FIXED_HELP:
                text = t(text)
                if not q or q in text.lower() or q in keys.lower():
                    rows.append((keys, text, False))
        if rows:
            out.append((t(section), rows))
    return out


def _keycaps(keys: str, plain: bool = False) -> Tuple[str, int]:
    """``(markup, printed width)`` of a key cell: every key is its own cap, so
    a key can never be mistaken for part of the description. ``plain`` (the
    transparent appearance, where no background may be painted): bold coloured
    keys instead of filled caps, same widths."""
    caps = [k.strip() for k in keys.split(" / ") if k.strip()]
    style = "b $primary" if plain else "b $background on $primary"
    markup = " ".join(f"[{style}] {esc(k)} [/]" for k in caps)
    return markup, sum(len(k) + 2 for k in caps) + max(0, len(caps) - 1)


def _wrap(text: str, width: int) -> List[str]:
    import textwrap
    return textwrap.wrap(text, max(16, width)) or [""]


def help_markup(keymap: Optional[Keymap] = None, query: str = "", *, log_path: str = "",
                keys_file: str = "", width: int = 0, plain: bool = False) -> str:
    """Textual markup of the Help view: a key column (one cap per key) and a
    description column, per section. With ``width`` (the columns available)
    long descriptions wrap inside their own column instead of running under
    the keys."""
    sections = help_rows(keymap, query)
    q = (query or "").strip().lower()
    search_rows = [(k, txt) for k, txt in ((k, t(raw)) for k, raw in SEARCH_HELP)
                   if not q or q in txt.lower() or q in k.lower()]
    if search_rows:
        sections = sections + [(t("Search"), [(k, txt, False) for k, txt in search_rows])]
    key_w = max([_keycaps(k)[1] for _, rows in sections for k, _, _ in rows] + [8])
    text_w = (width - key_w - 5) if width else 0
    head = "b u $secondary" if plain else "b $secondary on $panel"
    lines: List[str] = []
    for section, rows in sections:
        lines.append(f"[{head}] {esc(section.upper())} [/]")
        lines.append("")
        for keys, text, changed in rows:
            caps, used = _keycaps(keys, plain)
            mark = " [b $warning]•[/]" if changed else ""
            if text_w and text_w < 16:
                # Too narrow for two columns (80x24 with the sidebar): the key on its own
                # line and the description under it, wrapped to the whole width. Two columns
                # here made Textual re-wrap the lines and spill words to the left margin.
                chunks = _wrap(text, max(8, width - 6))
                lines.append(f"  {caps}{mark}")
                lines.extend(f"    {esc(more)}" for more in chunks)
                continue
            chunks = _wrap(text, text_w) if text_w else [text]
            lines.append(f"  {caps}{' ' * (key_w - used + 2)}{esc(chunks[0])}{mark if len(chunks) == 1 else ''}")
            for i, more in enumerate(chunks[1:], 2):
                lines.append(f"  {' ' * (key_w + 2)}{esc(more)}{mark if i == len(chunks) else ''}")
        lines.append("")
    if not sections and q:
        lines.insert(0, _t("Nothing matches “{}”.\n", esc(query)))
    if not q:
        lines.append(_t("[{}] YOUR KEYS [/]", head))
        lines.append("")
        note = (_t("[b $warning]•[/] marks a key you changed. Change any key in Settings > Keys (or press {})",
                   _keycaps(display_keys((keymap or Keymap()).keys_for("edit_keys")) or "—", plain)[0])
                + (_t(", or edit {}", esc(keys_file)) if keys_file else "") + ".")
        lines.append("  " + note)
        if hidden_actions():
            lines.append("  " + _t("The cover key is hidden: this terminal cannot show images "
                                   "(Settings > Appearance > Images)."))
        if log_path:
            lines.append("  " + _t("Log: {}", esc(log_path)))       # F3B-22
    return "\n".join(lines)


def apply_to_app(app, keymap: Keymap) -> None:
    """Rebind the running app. Not ``App.set_keymap``: that cannot unbind an
    action (an empty key list is ignored), and an unbound action must also
    leave the bottom bar."""
    from textual.binding import Binding, BindingsMap
    kept = []
    merged = getattr(type(app), "_merged_bindings", None)       # private Textual attribute
    if merged is None:                                          # a Textual that renamed it: keep the defaults
        logger.warning("keybindings: this Textual has no _merged_bindings; custom keys are not applied")
        return
    for blist in merged.key_to_bindings.values():
        for b in blist:
            kd = BY_ACTION.get(b.id or "")
            if kd is None or kd.fixed:
                kept.append(b)
    mine = []
    hidden = hidden_actions()
    for kd in KEYS:
        if kd.fixed:
            continue
        keys = keymap.keys_for(kd.action)
        if keys:
            mine.append(Binding(keys, kd.action, t(kd.label), show=kd.show and kd.action not in hidden,
                                id=kd.action))
    # The command palette's key is added to the running app by App.__init__, not to the class.
    have = {b.action for b in kept}
    for blist in app._bindings.key_to_bindings.values():
        kept += [b for b in blist if b.action in ("command_palette", "app.command_palette")
                 and b.action not in have]
    app._bindings = BindingsMap(kept + mine)
    try:
        app.refresh_bindings()
    except Exception:
        logger.debug("refresh_bindings failed", exc_info=True)
