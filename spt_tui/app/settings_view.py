"""Settings: categories on the left, the fields of one category on the right.

The old Settings was a single long form: reaching "Appearance" meant walking
through every field above it, and Enter on some fields closed the whole view.
Now:

- the left list holds the categories; moving on it shows that category at once;
- Enter or → goes into its fields, Esc comes back to the list, Esc again closes;
- Enter on a field saves that field and stays where it is.

The fields themselves are still built by the ``_*_settings_widgets`` methods
(library.py and friends), each starting with a ``settings-section`` header;
``_mount_settings_shell`` groups those sections into categories. The sections
added here: equalizer and speed, Last.fm, listening history, local files,
Spotify account and playlist files.
"""

from __future__ import annotations

import os
import threading
from typing import Optional, Tuple

from ..ui.keymap import esc as rich_escape  # Textual-safe: escapes every "[" (A5/C5)
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.widgets import Input, OptionList, Static
from textual.widgets.option_list import Option

from .. import config
from ..config import logger
from ..i18n import LANGUAGES, language, set_language, t, translate_widget
from .form_lists import FormOptionList, FormSelectionList
from ..i18n import t as _t

# (category, icon, what it holds, [section titles that belong to it])
CATEGORIES: Tuple[Tuple[str, str, str, Tuple[str, ...]], ...] = (
    ("Playback", "▶", "Steps, resume session, media keys", ("Playback steps", "Session", "Media keys (MPRIS)")),
    ("Audio", "♪", "Gapless, equalizer, speed",
     ("Audio", "Equalizer and speed")),
    ("Lyrics", "¶", "Cache, word by word", ("Lyrics", "Word-by-word lyrics (Spicy Lyrics)")),
    ("Appearance", "◐", "Theme, accent, language", ("Appearance", "Language", "Visualizer")),
    ("Providers", "♫", "Source, accounts, folder",
     ("Music provider", "Search", "Spotify account", "Imported Spotify playlists", "Spotify requests", "Subsonic / Navidrome", "Jellyfin", "Local files")),
    ("Downloads & files", "↓", "Offline, yt-dlp, exports",
     ("Offline downloads", "yt-dlp (YouTube Music playback and downloads)",
      "Upload to Navidrome (WebDAV)", "Playlist files")),
    ("Scrobbling & stats", "≋", "ListenBrainz, Last.fm, Discord",
     ("Scrobbling (ListenBrainz)", "Last.fm", "Listening history", "Discord")),
    ("Updates & privacy", "⟳", "New versions, local data", ("Updates", "Privacy")),
    ("Third-party tools", "⚠", "YouTube Music, librespot, Last.fm", ("Third-party tools",)),
    ("Keys", "⌨", "Change any key", ("Keybindings",)),
)
_SECTION_TO_CAT = {title: cat for cat, _i, _d, titles in CATEGORIES for title in titles}


def _nav_label(icon: str, name: str):
    """A category of the Settings list: the icon in its own column, so a long (translated) name
    that wraps keeps its indent («Actualizaciones y / privacidad») instead of going under the icon."""
    from rich.table import Table
    from rich.text import Text

    class _Label(Table):
        def __str__(self) -> str:          # what the option says, as before (tests, logs)
            return f"{icon}  {name}"
    g = _Label.grid(padding=(0, 1))
    g.add_column(width=2, no_wrap=True)
    g.add_column(ratio=1)
    g.add_row(Text(icon), Text(name))
    return g
SCROBBLE_CHOICES = (("ytmusic", "YouTube Music"), ("local", "Local files"),
                    ("subsonic", "Subsonic / Navidrome"), ("jellyfin", "Jellyfin"), ("spotify", "Spotify"))


class SettingsNav(OptionList):
    """The category list. → / Enter go into the fields of the highlighted one."""

    BINDINGS = [("right", "enter_page", t("Fields")), ("enter", "enter_page", t("Fields"))]

    def action_enter_page(self) -> None:
        self.app._settings_enter_page()

    # In a tight panel (.settings-shell.-tight) one pane shows at a time: the category
    # list while it has the focus, the page otherwise (2026-11-25 accessibility pass).
    def on_focus(self, event) -> None:
        if self.parent is not None:
            self.parent.add_class("-nav-focus")

    def on_blur(self, event) -> None:
        if self.parent is not None:
            self.parent.remove_class("-nav-focus")


def _section_title(widget) -> Optional[str]:
    if isinstance(widget, Static) and widget.has_class("settings-section"):
        return str(getattr(widget, "_spt_title", "") or "")
    return None


def section(title: str) -> Static:
    """A section header that remembers its plain title (used to group pages)."""
    w = Static(rich_escape(t(title)), classes="settings-section")
    w._spt_title = title
    return w


class SettingsMixin:
    _settings_cat = CATEGORIES[0][0]

    # ------------------------------------------------------------------ #
    # Layout
    # ------------------------------------------------------------------ #
    def _mount_settings_shell(self, right, parts: list):
        """Group ``parts`` (flat: header, widgets, header, widgets…) into one
        page per category and mount the two panes."""
        pages = {cat: [] for cat, _i, _d, _t in CATEGORIES}
        current = CATEGORIES[0][0]
        for w in parts:
            title = _section_title(w)
            if title is None and isinstance(w, Static) and w.has_class("settings-section"):
                # A header built without section(): its text is its title.
                title = str(getattr(w, "renderable", "") or getattr(w, "content", "") or "")
            if title is not None:
                current = _SECTION_TO_CAT.get(title, current)
            pages[current].append(w)
        # Translate what the pages show (texts, option rows, placeholders); the
        # grouping above keeps using the English section titles.
        for w in parts:
            if isinstance(w, Static) and w.has_class("settings-section"):
                continue                    # section() already shows the translated title
            translate_widget(w)
        self._settings_pages = {}
        page_widgets = []
        for cat, icon, desc, _titles in CATEGORIES:
            if not pages[cat]:
                continue
            # Page header: the category as a title, its summary underneath.
            head = [Static(f"{icon}  {rich_escape(t(cat))}", classes="settings-page-title"),
                    Static(rich_escape(t(desc)), classes="settings-page-desc")]
            page = VerticalScroll(*head, *pages[cat], classes="settings-form settings-page")
            page.display = False
            self._settings_pages[cat] = page
            page_widgets.append(page)
        cats = [c for c in CATEGORIES if c[0] in self._settings_pages]
        self.settings_nav = SettingsNav(
            *[Option(_nav_label(icon, t(cat)), id=cat)
              for cat, icon, desc, _builder in cats], classes="settings-nav")
        shell = Horizontal(self.settings_nav, Vertical(*page_widgets, classes="settings-pages"),
                           classes="settings-shell")
        try:
            right.add_class("table-view")
            right.border_title = t("⚙ Settings  (↑↓ category · Enter/→ fields · ← categories · Esc back)")
            self._settings_apply_width(shell, right)
            shell.add_class("-nav-focus")
        except Exception:
            logger.debug("settings shell: could not style the frame", exc_info=True)
        mounted = right.mount(shell)
        names = [c[0] for c in cats]
        start = self._settings_cat if self._settings_cat in names else names[0]
        self.settings_nav.highlighted = names.index(start)
        self._settings_show(start)
        self.settings_nav.focus()
        nav = self.settings_nav
        self.call_after_refresh(lambda: nav.focus() if nav.is_attached else None)
        return mounted

    def _settings_apply_width(self, shell, right=None, width: int = 0) -> None:
        """-narrow / -tight from the right panel's width. Also called when the terminal is
        resized with Settings open (before, the layout stayed as built)."""
        right = right if right is not None else getattr(self, "right_panel", None)
        width = width or int(getattr(getattr(right, "content_size", None), "width", 0) or 0) \
            or (int(self.size.width) - 44)
        shell.set_class(width < 96, "-narrow")
        # Under 70 columns the page got ~16 columns next to the list (one word per line):
        # show one pane at a time instead (see SettingsNav.on_focus / on_blur).
        shell.set_class(0 < width < 70, "-tight")

    def _settings_relayout(self, width: int = 0) -> None:
        """After a terminal resize: re-evaluate the Settings layout if it is open."""
        try:
            for shell in self.query(".settings-shell"):
                self._settings_apply_width(shell, width=width)
        except Exception:
            logger.debug("settings relayout failed", exc_info=True)

    def _settings_show(self, cat: str) -> None:
        pages = getattr(self, "_settings_pages", None) or {}
        if cat not in pages:
            return
        self._settings_cat = cat
        for name, page in pages.items():
            page.display = name == cat

    def _settings_page_fields(self, cat: Optional[str] = None) -> list:
        page = (getattr(self, "_settings_pages", None) or {}).get(cat or self._settings_cat)
        if page is None:
            return []
        from textual.widgets import Button
        return [w for w in page.query("*")
                if isinstance(w, (Input, OptionList, Button)) and getattr(w, "focusable", False)]

    def _settings_enter_page(self) -> None:
        if self._settings_cat == "Keys":
            self.action_edit_keys()         # nothing to tab through: open the editor
            return
        fields = self._settings_page_fields()
        if fields:
            nav = getattr(self, "settings_nav", None)
            if nav is not None and nav.parent is not None:
                nav.parent.remove_class("-nav-focus")   # a tight shell shows the page now
            fields[0].focus()

    def _settings_open(self) -> bool:
        nav = getattr(self, "settings_nav", None)
        return nav is not None and nav.is_attached

    def _settings_back_to_nav(self) -> bool:
        """Esc inside a page: back to the category list. False when the focus
        is already there (the next Esc closes Settings)."""
        if not self._settings_open():
            return False
        nav = self.settings_nav
        if self.focused is nav or self.focused is None:
            return False
        node = self.focused
        while node is not None and node is not nav.parent:
            node = node.parent
        if node is None:
            return False                     # the focus is in the sidebar / search
        if nav.parent is not None:
            nav.parent.add_class("-nav-focus")   # a tight shell hides the list while in a page
        nav.focus()
        return True

    def on_option_list_option_highlighted(self, event: OptionList.OptionHighlighted) -> None:
        if event.option_list is getattr(self, "settings_nav", None) and event.option.id:
            self._settings_show(event.option.id)

    # ------------------------------------------------------------------ #
    # Sections added by the rewrite
    # ------------------------------------------------------------------ #
    def _audio_extra_settings_widgets(self) -> list:
        from ..players.mpv import EQ_PRESETS, EQ_BANDS, audio_settings, eq_gains
        st = audio_settings()
        names = list(EQ_PRESETS) + (["custom"] if st["eq_bands"] else [])

        def row(name: str) -> Option:
            gains = eq_gains(name, st["eq_bands"])
            shape = "".join(" ▁▂▃▄▅▆▇█"[max(0, min(8, round((g + 12) / 3)))] for g in gains)
            return Option(f"{rich_escape(name.ljust(15))} [$primary]{shape}[/]", id=name)
        self.eq_select = FormOptionList(*[row(n) for n in names], classes="settings-provider-select")
        self.eq_select.highlighted = names.index(st["eq"]) if st["eq"] in names else 0
        self.speed_input = Input(placeholder=f"{st['speed']:g}")
        mpv_note = "" if callable(getattr(getattr(self, "spotify", None), "apply_audio_settings", None)) \
            else _t(" The active provider plays on its own device: these apply to YouTube Music, Subsonic, Jellyfin and local files.")
        return [section("Equalizer and speed"),
                Static("Ten-band equalizer preset (bars: " + " ".join(
                    f"{f // 1000}k" if f >= 1000 else str(f) for f in EQ_BANDS) + " Hz). "
                    "Enter applies it at once; the key E cycles presets from anywhere."
                    + mpv_note + " Your own curve: \"eq_bands\" (ten dB values) in spt_config.json.",
                    classes="settings-help settings-help-wide"),
                self.eq_select,
                *self._settings_field("Speed", self.speed_input,
                                      f"0.5 to 2 (1 = normal; the pitch is kept). Current: {st['speed']:g}×. "
                                      "Keys , and . change it by 0.05, = resets it.")]

    def _language_settings_widgets(self) -> list:
        """Appearance > Language: English or Spanish (spt_tui/i18n.py)."""
        codes = [code for code, _name in LANGUAGES]
        self.language_select = FormOptionList(
            *[Option(name, id=code) for code, name in LANGUAGES], classes="settings-provider-select")
        self.language_select.highlighted = codes.index(language()) if language() in codes else 0
        return [section("Language"),
                Static("Interface language. Pick one and press Enter; menus and Settings change now, "
                       "the key hints at the bottom after a restart.",
                       classes="settings-help settings-help-wide"),
                self.language_select]

    def _relabel_chrome(self) -> None:
        """Repaint the fixed frame texts (sidebar titles, search bar, Help box) in the active language."""
        for selector, text in (("#search_title", "Search"), ("#help_box", "Help [b]?[/b]"),
                               ("#section_lib .title", "Library"), ("#section_pl .title", "Playlists")):
            try:
                self.query_one(selector, Static).update(t(text))
            except Exception:
                logger.debug("_relabel_chrome: %s not repainted", selector, exc_info=True)
        try:
            self.search_input.placeholder = t("Type to search songs, artists, albums…")
        except Exception:
            logger.debug("_relabel_chrome: search placeholder not repainted", exc_info=True)

    def _set_language(self, code: str) -> None:
        if code == language():
            return
        set_language(code)
        self._save_plain_flag("language", language())
        try:
            self._refresh_library_items(force=True)
        except Exception:
            logger.debug("library menu not refreshed", exc_info=True)
        self._relabel_chrome()
        name = dict(LANGUAGES).get(language(), language())
        def reopen() -> None:
            try:
                # Rebuild Settings in the new language, back on the same page.
                if self._settings_open():
                    self.action_prompt_settings()
            except Exception:
                logger.exception("could not reopen Settings after the language change")
            self._notify(f"[b]Language:[/b] {rich_escape(name)}")
        self.call_after_refresh(reopen)

    def _lastfm_settings_widgets(self) -> list:
        self.lastfm_status = Static("Last.fm: checking…", classes="settings-help settings-help-wide")
        self.lastfm_key_input = Input(placeholder="API key (empty = keep)")
        self.lastfm_secret_input = Input(placeholder="Shared secret (empty = keep)", password=True)
        self.lastfm_select = FormOptionList(
            Option("1 · Open Last.fm in the browser to allow access", id="connect"),
            Option("2 · I allowed it: finish connecting", id="finish"),
            classes="settings-provider-select")
        threading.Thread(target=self._lastfm_probe, daemon=True).start()
        return [section("Last.fm"),
                Static("Scrobbles go to Last.fm as well when it is connected. Create an API account at "
                       "https://www.last.fm/api/account/create (any name, no callback URL) and copy its "
                       "API key and shared secret here; then run the two steps below. Everything is kept "
                       "in the system keyring.", classes="settings-help settings-help-wide"),
                self.lastfm_status,
                *self._settings_field("API key", self.lastfm_key_input, "From your Last.fm API account."),
                *self._settings_field("Shared secret", self.lastfm_secret_input, "Same page, below the key."),
                self.lastfm_select]

    def _spotify_sync_settings_widgets(self) -> list:
        from .spotify_import_view import SYNC_KEY
        cfg = config.LOCAL_CFG if isinstance(config.LOCAL_CFG, dict) else {}
        self.spotify_sync_select = FormOptionList(
            Option("Off (import them again by hand)", id="off"),
            Option("On (at every start, only the ones that changed)", id="on"), classes="settings-provider-select")
        self.spotify_sync_select.highlighted = 1 if cfg.get(SYNC_KEY) is True else 0
        self.copies_sync_select = FormOptionList(
            Option(_t("Off (press C on a copy to sync it)"), id="off"),
            Option(_t("On (at every start)"), id="on"), classes="settings-provider-select")
        self.copies_sync_select.highlighted = 1 if cfg.get("sync_copies_on_start") is True else 0
        return [section("Playlist copies"),
                Static(_t("Copies of other people's playlists (key C): add their new songs to your copy."),
                       classes="settings-help settings-help-wide"),
                self.copies_sync_select,
                section("Imported Spotify playlists"),
                Static("Keep the playlists you imported into YouTube Music or Local files in step with Spotify. Only your "
                       "own playlists, with your own Spotify app signed in. Songs you added to the copy stay.",
                       classes="settings-help settings-help-wide"),
                self.spotify_sync_select]

    def _history_settings_widgets(self) -> list:
        from ..library import history
        from ..integrations import scrobble
        cfg = config.LOCAL_CFG if isinstance(config.LOCAL_CFG, dict) else {}
        self.history_select = FormOptionList(
            Option("On (keep a local history: Library > Listening Stats, key Y)", id="on"),
            Option("Off", id="off"), classes="settings-provider-select")
        self.history_select.highlighted = 0 if history.enabled(cfg) else 1
        chosen = set(scrobble.providers_enabled(cfg))
        self.scrobble_providers_select = FormSelectionList(
            *[(label, name, name in chosen) for name, label in SCROBBLE_CHOICES],
            classes="settings-provider-select")
        return [section("Listening history"),
                Static("The history never leaves this computer (history.jsonl in the data folder) and "
                       "counts every provider.", classes="settings-help settings-help-wide"),
                self.history_select,
                Static("Which providers scrobble to ListenBrainz / Last.fm (Space toggles). Spotify is off "
                       "by default: Spotify can scrobble by itself and you would get every play twice.",
                       classes="settings-help settings-help-wide"),
                self.scrobble_providers_select,
                *self._discord_settings_widgets()]

    # ------------------------------------------------------------------ #
    # Discord Rich Presence (spt_tui/integrations/discord_rpc.py)
    # ------------------------------------------------------------------ #
    def _discord_cfg(self) -> tuple:
        cfg = config.LOCAL_CFG if isinstance(config.LOCAL_CFG, dict) else {}
        app_id = str(cfg.get("discord_app_id") or "").strip()
        return bool(cfg.get("discord", False)) and bool(app_id), app_id

    def _discord_settings_widgets(self) -> list:
        on, app_id = self._discord_cfg()
        cfg = config.LOCAL_CFG if isinstance(config.LOCAL_CFG, dict) else {}
        self.discord_select = FormOptionList(
            Option("On (show what you listen to on your Discord profile)", id="on"),
            Option("Off", id="off"), classes="settings-provider-select")
        self.discord_select.highlighted = 0 if cfg.get("discord", False) else 1
        self.discord_id_input = Input(placeholder=app_id or t("Application ID (numbers)"))
        return [section("Discord"),
                Static("Shows \"Listening to …\" with the song, the artist, the cover and the time on your "
                       "Discord profile while the Discord app is open. Discord needs an application of yours "
                       "(free, one minute): 1. open https://discord.com/developers/applications → New "
                       "Application, name it as you want it shown (e.g. spt-tui); 2. copy its "
                       "Application ID here; 3. turn it on below.",
                       classes="settings-help settings-help-wide"),
                *self._settings_field("Application ID", self.discord_id_input,
                                      f"Current: {app_id or 'not set'}. Not a secret; Enter saves it."),
                self.discord_select]

    def _settings_save(self) -> bool:
        """Write spt_config.json. On failure (disk full, permissions) warn and
        return False: the success notices used to appear anyway (B12)."""
        try:
            ok = config.save_local_config(config.LOCAL_CFG)
        except Exception:
            logger.exception("could not save the settings")
            ok = False
        if ok is False:
            self._notify(_t("[b]Could not save the settings file[/b] (spt_config.json): the change only "
                            "lasts until you quit. See the log."), warn=True, seconds=8)
            # The caller's own "saved" notice right after must not cover it (L3-6).
            import time as _time
            self._save_warn_until = _time.monotonic() + 0.5
            return False
        return True

    def _save_discord_id(self, value: str) -> bool:
        v = (value or "").strip()
        if not v:
            return True
        if not (v.isascii() and v.isdigit()) or not (15 <= len(v) <= 22):
            self._notify(_t("[b]That is not an Application ID[/b]: it is a long number from the Discord "
                            "developer portal."), warn=True)
            return False
        if not isinstance(config.LOCAL_CFG, dict):
            config.LOCAL_CFG = {}
        config.LOCAL_CFG["discord_app_id"] = v
        saved = self._settings_save()
        self._discord_reset()
        if not saved:
            return True
        self._notify(_t("[b]Discord application saved.[/b]") + (
            "" if config.LOCAL_CFG.get("discord") else " " + _t("Turn it on below.")))
        return True

    def _discord_reset(self) -> None:
        """The id or the switch changed: drop the client (cleared on Discord); the next tick makes a new one."""
        rp = getattr(self, "_discord", None)
        self._discord = None
        if rp is not None:
            try:
                # At exit, a moment for the worker to clear the presence (L4-16).
                rp.close(wait=0.5 if getattr(self, "_closing", False) else 0.0)
            except Exception:
                logger.debug("discord close failed", exc_info=True)

    def _discord_tick(self, prov, item, pos_ms, dur_ms, is_playing) -> None:
        """Fed from the playback poll (session_view._scrobble_tick); never blocks."""
        on, app_id = self._discord_cfg()
        rp = getattr(self, "_discord", None)
        if not on:
            if rp is not None:
                self._discord_reset()
            return
        if rp is None or rp.app_id != app_id:
            from ..integrations.discord_rpc import DiscordPresence
            if rp is not None:
                rp.close()
            rp = self._discord = DiscordPresence(app_id)
        rp.update(item, pos_ms, dur_ms, is_playing, getattr(prov, "display_name", "") or "")

    def _local_files_settings_widgets(self) -> list:
        from ..providers.local_files import music_dirs
        dirs = music_dirs()
        self.music_dir_input = Input(placeholder=os.pathsep.join(dirs))
        self.local_rescan_select = FormOptionList(
            Option("Rescan the music folder now", id="rescan"), classes="settings-provider-select")
        found = [d for d in dirs if os.path.isdir(d)]
        state = t("found") if found else t("not found")
        return [section("Local files"),
                *self._settings_field("Music folder", self.music_dir_input,
                                      f"Current: {os.pathsep.join(dirs)} ({state}). Several folders: separate "
                                      f"them with '{os.pathsep}'. Then choose the provider 'local' above."),
                self.local_rescan_select]

    def _spotify_account_settings_widgets(self) -> list:
        cid = config.CLIENT_ID or ""
        shown = (cid[:4] + "…" + cid[-4:]) if len(cid) > 10 else (_t("set") if cid else "not set")
        flow = _t("client secret") if config.CLIENT_SECRET else _t("PKCE (no secret stored)")
        self.spotify_account_select = FormOptionList(
            Option("Change the Spotify credentials / sign in again", id="setup"),
            classes="settings-provider-select")
        return [section("Spotify account"),
                Static(f"Client ID: {rich_escape(shown)} · sign-in: {flow if cid else _t('not set up')}. "
                       "Leave the client secret empty there to sign in with PKCE.",
                       classes="settings-help settings-help-wide"),
                self.spotify_account_select,
                *self._spotify_poll_settings_widgets(),
                *self._search_settings_widgets()]

    def _search_settings_widgets(self) -> list:
        self.search_all_select = FormOptionList(
            Option("Only the active provider (default; start with * to search everywhere)", id="off"),
            Option("Every provider at once", id="on"), classes="settings-provider-select")
        self.search_all_select.highlighted = 1 if self._search_all_default() else 0
        return [section("Search"),
                Static("Start a search with * (e.g. * daft punk) to look for songs in every provider you have "
                       "set up at once; each result says where it is, and playing one from another provider "
                       "switches to it. Or make it the default here.",
                       classes="settings-help settings-help-wide"),
                self.search_all_select]

    def _spotify_poll_settings_widgets(self) -> list:
        """How often Spotify is asked what is playing (app/playback.py _sync_due)."""
        cur_p = self._poll_interval(True)
        cur_i = self._poll_interval(False)
        lo_p, hi_p = self.POLL_PLAYING_RANGE
        lo_i, hi_i = self.POLL_IDLE_RANGE
        self.spotify_poll_playing_input = Input(placeholder=f"{cur_p:g}")
        self.spotify_poll_idle_input = Input(placeholder=f"{cur_i:g}")
        return [section("Spotify requests"),
                Static("Spotify limits how many requests an app may send; going over it pauses the app's "
                       "updates for a while. The bar and the lyrics keep moving on their own between checks: "
                       "these values only decide how soon you see changes made somewhere else (your phone, "
                       "another app). After your own play / skip / seek, and when a song ends, the app "
                       "checks right away whatever you set here.",
                       classes="settings-help settings-help-wide"),
                *self._settings_field("While playing", self.spotify_poll_playing_input,
                                      f"Seconds between checks while music plays, {lo_p}-{hi_p} "
                                      f"(default {self.SYNC_REMOTE_PLAYING:g}). Recommended: 5-10. "
                                      f"Below 3 you may hit the limit. Current: {cur_p:g} s."),
                *self._settings_field("While paused", self.spotify_poll_idle_input,
                                      f"Seconds between checks when paused or nothing plays, {lo_i}-{hi_i} "
                                      f"(default {self.SYNC_REMOTE_IDLE:g}). Recommended: 15-30; raise it "
                                      f"if Spotify warns about too many requests. Current: {cur_i:g} s.")]

    def _crossfade_current(self) -> int:
        from ..playback.crossfade import clamp_seconds
        cfg = config.LOCAL_CFG if isinstance(config.LOCAL_CFG, dict) else {}
        return clamp_seconds(cfg.get("crossfade_s", 0))

    def _save_crossfade(self, value: str) -> bool:
        """Settings > Audio > Crossfade: whole seconds 0-12 (`crossfade_s`)."""
        from ..playback.crossfade import MIN_S, MAX_S
        if not (value or "").strip():
            return True
        try:
            n = int(str(value).strip())
            if not (MIN_S <= n <= MAX_S):
                raise ValueError(n)
        except (TypeError, ValueError):
            self._notify(_t("[b]Invalid crossfade.[/b] Use whole seconds between {} and {} (0 = off).", MIN_S, MAX_S),
                         warn=True)
            return False
        if not isinstance(config.LOCAL_CFG, dict):
            config.LOCAL_CFG = {}
        config.LOCAL_CFG["crossfade_s"] = n
        saved = self._settings_save()
        apply = getattr(getattr(self, "spotify", None), "apply_audio_settings", None)
        if callable(apply):
            try:
                apply()
            except Exception:
                logger.debug("apply_audio_settings failed", exc_info=True)
        if saved:
            self._notify(_t("[b]Crossfade:[/b] off") if n == 0 else _t("[b]Crossfade:[/b] {} s", n))
        return True

    def _save_spotify_poll(self, playing: bool, value: str) -> bool:
        """Settings > Spotify requests: save `spotify_poll_playing` / `spotify_poll_idle`."""
        if not (value or "").strip():
            return True
        lo, hi = self.POLL_PLAYING_RANGE if playing else self.POLL_IDLE_RANGE
        try:
            n = float(str(value).strip().replace(",", "."))
            if not (lo <= n <= hi):
                raise ValueError(n)
        except (TypeError, ValueError):
            self._notify(_t("[b]Invalid interval.[/b] Use seconds between {} and {}.", lo, hi), warn=True)
            return False
        n = int(n) if n == int(n) else round(n, 1)
        if not isinstance(config.LOCAL_CFG, dict):
            config.LOCAL_CFG = {}
        config.LOCAL_CFG["spotify_poll_playing" if playing else "spotify_poll_idle"] = n
        if not self._settings_save():
            return True
        self._notify(_t("[b]Spotify is checked every {} s while playing.[/b]", n) if playing
                     else _t("[b]Spotify is checked every {} s while paused.[/b]", n))
        return True

    def _playlist_files_settings_widgets(self) -> list:
        from ..library import playlist_io as pio
        self.export_dir_input = Input(placeholder=pio.export_dir())
        return [section("Playlist files"),
                *self._settings_field("Export folder", self.export_dir_input,
                                      f"Where exported playlists go (key W: .m3u8 + .json; Shift+W copies a playlist to another provider). Current: {pio.export_dir()}. "
                                      "To import a file, type its path in Library > Import Playlists.")]

    # ------------------------------------------------------------------ #
    # Handlers
    # ------------------------------------------------------------------ #
    def _settings_input_submitted(self, event) -> bool:
        """Inputs added by this module. True when the event was one of them."""
        box, value = event.input, (event.value or "").strip()
        if box is getattr(self, "speed_input", None):
            if value:
                try:
                    v = float(value.replace(",", ".").rstrip("x×"))
                    if v != v or v in (float("inf"), float("-inf")):
                        raise ValueError(value)      # "nan" became 2x (F3E-12)
                except ValueError:
                    self._notify("[b]Speed must be a number between 0.5 and 2.[/b]", warn=True)
                    return True
                from ..players.mpv import clamp_speed
                v = clamp_speed(v)
                if self._set_audio_setting("speed", v):
                    self._notify(_t("[b]Speed:[/b] {}×", f"{v:g}"))
                box.value = ""
                box.placeholder = f"{v:g}"
            return True
        if box is getattr(self, "music_dir_input", None):
            if value:
                # Quoted / escaped / dropped paths and folders with an apostrophe ("someone's music").
                from ..system import platform_support as plat
                dirs = [os.path.abspath(p) for p in plat.split_path_list(value)]
                missing = [d for d in dirs if not os.path.isdir(d)]
                if missing or not dirs:
                    self._notify(_t("[b]Not a folder:[/b] {}", rich_escape(missing[0] if missing else value)), warn=True, seconds=7)
                    return True
                if not isinstance(config.LOCAL_CFG, dict):
                    config.LOCAL_CFG = {}
                config.LOCAL_CFG["music_dirs"] = dirs
                self._unified_forget("local")
                box.value = ""
                box.placeholder = os.pathsep.join(dirs)
                if not self._settings_save():
                    return True        # it said why; no "saved" over it (F3E-12)
                self._notify("[b]Music folder saved.[/b] Choose the provider 'local' (P) to use it.", seconds=7)
            return True
        if box is getattr(self, "export_dir_input", None):
            if value:
                from ..system import platform_support as plat
                path = os.path.abspath(plat.clean_path_input(value) or value)
                try:
                    os.makedirs(path, exist_ok=True)
                except OSError as exc:
                    self._notify(_t("[b]Cannot use that folder:[/b] {}", rich_escape(exc.strerror or str(exc))), warn=True)
                    return True
                self._save_plain_setting("export_dir", path, needs_provider_switch=False)
                box.value = ""
                box.placeholder = path
                self._notify(_t("[b]Playlists will be exported to[/b] {}", rich_escape(path)))
            return True
        for attr, name, nxt in (("lastfm_key_input", "key", "lastfm_secret_input"),
                                ("lastfm_secret_input", "secret", "lastfm_select")):
            if box is getattr(self, attr, None):
                if value:
                    box.value = ""
                    threading.Thread(target=self._lastfm_store, args=(name, value), daemon=True).start()
                self._focus_attr(nxt)
                return True
        return False

    def on_option_list_option_selected(self, event: OptionList.OptionSelected) -> None:
        ol, oid = event.option_list, event.option.id
        if ol is getattr(self, "eq_select", None):
            if self._set_audio_setting("eq_preset", oid):
                self._notify(f"[b]Equalizer:[/b] {rich_escape(str(oid))}")
        elif ol is getattr(self, "history_select", None):
            self._save_plain_flag("history", oid == "on")
            self._notify(f"[b]Listening history:[/b] {'on' if oid == 'on' else 'off'}")
            try:
                self._refresh_library_items()
            except Exception:
                logger.debug("library menu not refreshed", exc_info=True)
        elif ol is getattr(self, "copies_sync_select", None):
            self._save_plain_flag("sync_copies_on_start", oid == "on")
            self._notify(_t("[b]Playlist copies:[/b] synced at start") if oid == "on"
                         else _t("[b]Playlist copies:[/b] synced by hand"))
        elif ol is getattr(self, "spotify_sync_select", None):
            from .spotify_import_view import SYNC_KEY
            if self._save_plain_flag(SYNC_KEY, oid == "on") is not False:
                self._notify(_t("[b]Imported Spotify playlists:[/b] refreshed at every start") if oid == "on"
                             else _t("[b]Imported Spotify playlists:[/b] not refreshed"))
        elif ol is getattr(self, "search_all_select", None):
            self._save_plain_flag("search_all", oid == "on")
            self._notify(_t("[b]Search:[/b] every provider") if oid == "on" else _t("[b]Search:[/b] active provider"))
        elif ol is getattr(self, "discord_select", None):
            self._save_plain_flag("discord", oid == "on")
            self._discord_reset()
            on, app_id = self._discord_cfg()
            if oid == "on" and not app_id:
                self._notify(_t("[b]Discord:[/b] paste your Application ID above first."), warn=True)
            else:
                self._notify(_t("[b]Discord:[/b] on") if oid == "on" else _t("[b]Discord:[/b] off"))
        elif ol is getattr(self, "language_select", None):
            self._set_language(str(oid))
        elif ol is getattr(self, "local_rescan_select", None):
            self._local_rescan()
        elif ol is getattr(self, "spotify_account_select", None):
            self._open_spotify_setup()
        elif ol is getattr(self, "lastfm_select", None):
            threading.Thread(target=self._lastfm_connect if oid == "connect" else self._lastfm_finish,
                             daemon=True).start()

    def on_selection_list_selected_changed(self, event) -> None:
        sl = getattr(self, "scrobble_providers_select", None)
        if sl is None or event.selection_list is not sl:
            return
        self._save_plain_flag("scrobble_providers", "")
        config.LOCAL_CFG["scrobble_providers"] = [str(v) for v in sl.selected]
        self._settings_save()

    def _local_rescan(self) -> None:
        prov = self.spotify
        rescan = getattr(prov, "rescan", None)
        if not callable(rescan):
            self._notify("[b]Choose the provider 'local' first[/b] (P): the folder is scanned when it starts.",
                         warn=True, seconds=7)
            return
        self._notify("[b]Scanning the music folder…[/b]", sticky=True)

        def work() -> None:
            try:
                n = rescan()
                self._notify_from_thread(f"[b]{n} tracks[/b] in the music folder.")
            except Exception as exc:
                logger.exception("rescan failed")
                self._notify_from_thread(f"[b]Scan failed:[/b] {rich_escape(str(exc))}", warn=True)
        threading.Thread(target=work, name="spt-rescan", daemon=True).start()

    # -- Last.fm ---------------------------------------------------------- #
    def _lastfm_set_status(self, text: str) -> None:
        def paint() -> None:
            w = getattr(self, "lastfm_status", None)
            if w is not None:          # also before it is mounted (a fast probe)
                w.update(rich_escape(text))
        try:
            self.call_from_thread(paint)
        except Exception:
            logger.debug("lastfm status dropped")

    def _lastfm_probe(self) -> None:
        from ..integrations import lastfm
        c = lastfm.credentials()
        if c["session"] and c["key"] and c["secret"]:
            self._lastfm_set_status(_t("Last.fm: connected{}.", _t(' as ') + c['user'] if c['user'] else ''))
        elif c["key"] and c["secret"]:
            self._lastfm_set_status(_t("Last.fm: API key saved, not connected yet (run steps 1 and 2)."))
        else:
            self._lastfm_set_status(_t("Last.fm: not set up."))

    def _lastfm_store(self, name: str, value: str) -> None:
        from ..integrations import lastfm
        backend = lastfm.store_credential(name, value)
        if backend:
            self._notify_from_thread(_t("[b]Last.fm {} saved[/b] ({}).", ('API key' if name == 'key' else 'secret'), backend))
        else:
            self._notify_from_thread("[b]Could not save it:[/b] no keyring available.", warn=True, seconds=8)
        self._lastfm_probe()

    def _lastfm_client(self):
        from ..integrations import lastfm
        c = lastfm.credentials()
        if not (c["key"] and c["secret"]):
            self._notify_from_thread("[b]Save the Last.fm API key and secret first.[/b]", warn=True)
            return None
        return lastfm.LastfmClient(c["key"], c["secret"], c["session"])

    def _lastfm_connect(self) -> None:
        from ..integrations.scrobble import ScrobbleError
        client = self._lastfm_client()
        if client is None:
            return
        try:
            token = client.request_token()
        except ScrobbleError as exc:
            self._notify_from_thread(f"[b]Last.fm:[/b] {rich_escape(str(exc))}", warn=True, seconds=8)
            return
        self._lastfm_token = token
        url = client.auth_url(token)
        try:
            self.call_from_thread(self._open_url_in_browser, url)
        except Exception:
            logger.debug("could not open the browser", exc_info=True)
        self._lastfm_set_status(_t("Allow access in the browser ({}), then run step 2.", url))

    def _lastfm_finish(self) -> None:
        from ..integrations import lastfm
        from ..integrations.scrobble import ScrobbleError
        token = getattr(self, "_lastfm_token", None)
        client = self._lastfm_client()
        if client is None:
            return
        if not token:
            self._notify_from_thread("[b]Run step 1 first.[/b]", warn=True)
            return
        try:
            sk, user = client.fetch_session(token)
        except ScrobbleError as exc:
            self._notify_from_thread(_t("[b]Last.fm did not confirm it:[/b] {} (allow access in the browser first).", rich_escape(str(exc))), warn=True, seconds=9)
            return
        if not sk or not lastfm.store_credential("session", sk):
            self._notify_from_thread("[b]Could not save the Last.fm session.[/b]", warn=True)
            return
        if user:
            lastfm.store_credential("user", user)
        self._lastfm_token = None
        sc = getattr(self, "_lastfm_scrobbler", None)
        if sc is not None:
            sc.reset_client()
        self._notify_from_thread(f"[b]Last.fm connected[/b]{_t(' as ') + rich_escape(user) if user else ''}.")
        self._lastfm_probe()
