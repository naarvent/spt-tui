"""App core: layout, mounting, top-level event routing."""

from __future__ import annotations

import asyncio
import os
import time
import threading
from typing import Dict, List, Optional, Tuple

from textual.app import ComposeResult
from textual.containers import Container, Vertical
from textual.widgets import Header, Footer, Input, Static, ListView, ListItem, Label, DataTable
from .tour import offer_tour_once
from ..ui.keymap import esc as rich_escape  # Textual-safe: escapes every "[" (A5/C5)
from rich.text import Text

try:
    import requests
except Exception:
    requests = None
try:
    import pyfiglet
except Exception:
    pyfiglet = None

from .. import config
from ..config import logger
from ..i18n import t
from ..constants import LIBRARY_ITEMS, build_welcome
from ..providers import create_provider, CAPABILITY_LABELS
from ..playback.local_player import LOCAL_START_SENTINEL
from ..playback.soloist import make_local_player
from ..ui.widgets import ContentPanel
from ..i18n import t as _t
from .prompt_input import PromptInputMixin, YES_ANSWERS  # noqa: F401  (YES_ANSWERS re-exported: tests read core.YES_ANSWERS)
from .help_keys import HelpKeysMixin
from .welcome import WelcomeMixin
from .device_select import DeviceSelectMixin


# The sign-in screen's button that opens the provider list instead of signing in.
CHOOSE_PROVIDER = "choose"


class CoreMixin(DeviceSelectMixin, WelcomeMixin, HelpKeysMixin, PromptInputMixin):
    def __init__(self):
        super().__init__()
        # The CSS refers to the theme's own variables ($spt-dim...), so the theme must be there
        # BEFORE the stylesheet is first parsed (on_mount is too late).
        try:
            from . import SPT_THEME
            from ..ui.theming import normalize_color, DEFAULT_ACCENT
            self.register_theme(SPT_THEME)
            self.theme = SPT_THEME.name
            _cfg = config.LOCAL_CFG if isinstance(config.LOCAL_CFG, dict) else {}
            _acc = normalize_color(_cfg.get("accent_color") or "")
            from ..ui.theming import ROLES_KEY, SOURCE_KEY
            if (_acc and _acc != DEFAULT_ACCENT) or _cfg.get(ROLES_KEY) or _cfg.get(SOURCE_KEY) == "matugen":
                self._apply_colors()
        except Exception:
            logger.exception("could not set the SPT theme at start")
        # The active music provider (Spotify by default; see spt_tui.providers).
        # It keeps the historical attribute name `spotify` because every view
        # (and every test fake) talks to it through `self.spotify`; `provider`
        # is the same object under its new name.
        self.spotify, self._provider_notice = create_provider()
        self.local_player = None
        if self._cap("supports_local_player"):
            try:
                self.local_player = make_local_player(
                    self.spotify, open_url=getattr(self, "_open_url_in_browser", None),
                    on_event=getattr(self, "_local_player_event", None))
            except Exception:
                logger.exception("LocalPlayer init failed")
                self.local_player = None
        try:
            self._auto_load_playlists = os.getenv('SPT_AUTO_LOAD_PLAYLISTS', '0') == '1'
        except Exception:
            self._auto_load_playlists = False
        self._allow_auto_revalidate_likes = False
        self._force_revalidate_likes_once = False

        self.playlists_cache: List[Dict] = []

        self._create_playlist_state: Optional[dict] = None

        self._last_right_focus = None
        self._local_queue: List[Dict] = []
        self._play_context: Optional[Dict] = None   # {"name", "source"} of what was played last (queue view)
        self.repeat_state_cycle = ["off", "context", "track"]
        self.repeat_idx = 0

        self._lyrics_on = False
        self._lyrics_lines: List[Tuple[int, str]] = []
        self._lyrics_title = ""
        self._lyrics_interval = None
        self._lyrics_timer = None
        self._lyrics_track_id: Optional[str] = None
        self.lyrics_box: Optional[Static] = None

        # Honour a persisted lyrics-cache size cap (bytes) if the user set one;
        # otherwise the class default (_LYRICS_CACHE_MAX_BYTES) stands.
        try:
            _cap = config.LOCAL_CFG.get('lyrics_cache_max_bytes') if isinstance(config.LOCAL_CFG, dict) else None
            if isinstance(_cap, int) and _cap > 0:
                self._LYRICS_CACHE_MAX_BYTES = _cap
        except Exception:
            logger.debug("__init__: ignored exception", exc_info=True)

        self._now_interval = None
        self._now_sync_interval = None
        self._now_tick_interval = None
        self._now_internal_track_id: Optional[str] = None
        self._now_internal_pos_ms: int = 0
        self._now_internal_dur_ms: int = 0
        self._now_internal_is_playing: bool = False
        self._now_internal_last_wall_ms: float = 0.0
        self.np_title: Optional[Static] = None
        self.np_bar_full: Optional[Static] = None
        self.np_times: Optional[Static] = None

        self._now_worker_lock = threading.Lock()

        self._queue_interval = None

        self.level = self.LVL_SECTIONS
        self.section_order = ["search", "lib", "pl"]
        self.section_idx = 0
        self.pl_index = 0
        self._suppress_first_selection = False

        self._right_view = None
        self._view_counter = 0
        self._pending_container_add: Optional[dict] = None
        self._help_on: bool = False
        # Armed track removal awaiting confirmation, and the status line's
        # pending clear timer (see _notify).
        self._pending_remove_track: Optional[Dict] = None
        self._status_timer = None
        # Welcome is what compose() shows first; on_resize keeps it responsive.
        self._welcome_on: bool = True
        self._welcome_variant: str = "large"

    def compose(self) -> ComposeResult:
        self.right_panel = ContentPanel(Text(build_welcome("minimal")), id="right")

        self.search_input = Input(placeholder=_t("Type to search songs, artists, albums…"), id="search_input")
        try:
            self.search_input.password = False
            self.search_input.cursor_blink = True
        except Exception:
            logger.debug("compose: ignored exception", exc_info=True)

        lib_items = []
        for txt in self._visible_library_items():
            li = ListItem(Label(t(txt)))
            li.data = {"type": "library", "name": txt}
            lib_items.append(li)
        self.lib_list = ListView(*lib_items, id="lib_list")
        self.pl_list = ListView(id="pl_list")

        yield Header(show_clock=False)

        with Container(id="grid"):
            with Container(id="top_bar"):
                with Container(id="search_wrap", classes="section"):
                    yield Static(_t("Search"), id="search_title", classes="title")
                    yield self.search_input
                with Container(id="help_wrap", classes="section"):
                    yield Static(_t("Help [b]?[/b]"), id="help_box")

            with Container(id="left_col"):
                yield Vertical(Static(_t("Library"), classes="title"), self.lib_list,
                               id="section_lib", classes="section")
                yield Vertical(Static(_t("Playlists"), classes="title"), self.pl_list,
                               id="section_pl", classes="section")

            yield self.right_panel

            with Container(id="now_wrap"):
                self.np_title = Static(_t("[dim]Now Playing: —[/dim]"), id="np_title")
                yield self.np_title
                with Container(id="now_row_bar"):
                    self.np_bar_full = Static("-" * 30, id="np_bar_full", markup=False)
                    yield self.np_bar_full
                self.np_times = Static("--:--", id="np_times")
                yield self.np_times

        # Transient feedback, on the overlay layer (see the CSS): a message
        # written into #right sits behind a mounted content table and is never
        # seen, which is exactly when most messages fire.
        self.status_line = Static("", id="status_line")
        yield self.status_line

        yield Footer(show_command_palette=False)

    # ------------------------------------------------------------------ #
    # Spotify sign-in (one modal screen: app/setup_screen.py)
    # ------------------------------------------------------------------ #
    def _start_now_bar_timers(self) -> None:
        try:
            if self._now_sync_interval is None:
                self._now_sync_interval = self.set_interval(1.5, self._sync_playback, pause=False)
            if self._now_tick_interval is None:
                self._now_tick_interval = self.set_interval(0.5, self._update_now_bar, pause=False)
        except Exception:
            if self._now_interval is None:
                self._now_interval = self.set_interval(1.5, self._update_now_bar, pause=False)

    def _spotify_terms_refused(self) -> None:
        """Terms not accepted: the saved Spotify session is dropped, so nothing runs against it."""
        from ..providers.spotify import CACHE_PATH
        try:
            os.remove(CACHE_PATH)
        except FileNotFoundError:
            pass
        except OSError:
            logger.warning("could not delete the Spotify token", exc_info=True)
        forget = getattr(self.spotify, "forget_sign_in", None)
        if callable(forget):
            forget()
        self._open_spotify_setup(_t("Without accepting the terms Spotify stays signed out."))

    def _open_spotify_setup(self, note: str = "") -> bool:
        """Open the sign-in screen, always at step 1 (credentials, prefilled with
        the saved ones and Continue focused). Step 2 (the browser) only comes
        after step 1 in the same screen: opening straight at step 2 because a
        Client ID was saved showed "Allow access" after a sign-out (Settings >
        Privacy deletes the token, never the settings), with no way to see or
        check the credentials first. False if it is already open."""
        from .setup_screen import SpotifySetupScreen
        if isinstance(self.screen, SpotifySetupScreen):
            return False
        stage = "credentials"
        alternatives = [(CHOOSE_PROVIDER, "Use another provider")]
        # From Settings > Spotify account with another provider active, self.spotify
        # is not a Spotify client (its prepare_authorize_url() is None and the screen
        # looped on "Those credentials did not work"): sign in with a Spotify one.
        client = self.spotify
        self._setup_for_active = getattr(client, "name", None) == "spotify"
        if not self._setup_for_active:
            try:
                from ..providers.spotify import SpotifyProvider
                client = SpotifyProvider()
            except Exception:
                logger.exception("could not create a Spotify client for the sign-in screen")
                return False
        try:
            self.push_screen(SpotifySetupScreen(client, stage=stage, note=note,
                                                open_url=self._open_url_in_browser,
                                                alternatives=alternatives),
                             self._on_spotify_setup_done)
            return True
        except Exception:
            logger.exception("could not open the Spotify sign-in screen")
            return False

    def _on_spotify_setup_done(self, result) -> None:
        if not getattr(self, "_setup_for_active", True):
            # Signed in (or not) while another provider plays: nothing of the active
            # one changes; Spotify is ready for when the user switches to it.
            if result == ("provider", CHOOSE_PROVIDER):
                self.action_choose_provider()
            elif isinstance(result, tuple) and len(result) == 2 and result[0] == "provider":
                self.switch_provider(result[1])
            elif result == "authorized":
                self._notify(_t("[b]Signed in to Spotify.[/b] Press [b]P[/b] to switch to it."))
            return
        self._defer_now = False
        if result == "authorized":
            self._notify("[b]Signed in to Spotify.[/b]")
            try:
                self._start_now_bar_timers()
            except Exception:
                logger.exception("Could not start NOW BAR interval after auth")
            try:
                self._go_to_menu()
            except Exception:
                logger.exception("Could not navigate to main menu after auth")
            try:
                threading.Thread(target=lambda: self._load_playlists(force=True), daemon=True).start()
            except Exception:
                logger.exception("Could not start playlist loader after auth")
            return
        choose = result == ("provider", CHOOSE_PROVIDER)
        if not choose and isinstance(result, tuple) and len(result) == 2 and result[0] == "provider":
            self.switch_provider(result[1])
            return
        # Closed without signing in: no token, so no playback polling (it would only
        # fail every 1.5 s); the timers start once signed in, as after a switch.
        try:
            has_token = bool(self.spotify.has_cached_token())
        except Exception:
            has_token = False
        if has_token:
            try:
                self._start_now_bar_timers()
            except Exception:
                logger.exception("Could not start NOW BAR interval")
        self._notify("[b]Not signed in to Spotify.[/b] Press [b]<[/b] (Settings) to connect, "
                     "or [b]P[/b] to pick another provider.", sticky=True)
        if choose:
            self.action_choose_provider()

    def _apply_title_bar(self, on: bool) -> None:
        """Show / hide the title bar at the top ("spt-tui — <provider>"),
        Settings > Appearance. Only its display changes: the Header widget stays mounted, so
        provider switches keep updating ``sub_title`` and it comes back right. The grid takes
        the freed row by itself (it is ``height: 1fr``)."""
        try:
            self.query_one(Header).display = bool(on)
        except Exception:
            logger.exception("could not toggle the title bar")
        # The karaoke view lays out to its box: repaint at the new size.
        try:
            if getattr(self, "_lyrics_on", False):
                self._lyrics_frame = None
                self.call_after_refresh(self._update_lyrics_highlight)
        except Exception:
            logger.debug("_apply_title_bar: ignored exception", exc_info=True)

    def _apply_key_hints(self, on: bool) -> None:
        """Show / hide the bottom bar with the key hints (Settings > Appearance)."""
        try:
            self.query_one(Footer).display = bool(on)
        except Exception:
            logger.exception("could not toggle the key hints bar")
        self._place_status_line()      # a message on screen moves off / onto the key-hints row

    def _apply_transparency(self, on: bool) -> None:
        """Transparent look (Settings > Appearance). ``ansi_color`` lets ``ansi_default`` through to the
        terminal's own background; the `-transparent` class switches the CSS rules in TRANSPARENT_CSS.
        Off goes back to the theme's colours (``ansi_color=None`` = what the theme says)."""
        try:
            self.ansi_color = True if on else None
            self.set_class(bool(on), "-transparent")
            self.refresh(layout=True)
        except Exception:
            logger.exception("could not apply the transparent background")

    def _set_accent(self, text: str) -> bool:
        """Settings > Appearance: apply a preset name or a hex colour, save it. False if invalid."""
        from ..ui.theming import normalize_color, DEFAULT_ACCENT
        color = normalize_color(text or "")
        if color is None:
            self._notify(_t('[b]Not a colour.[/b] Use a hex like #ff7eb6 or a name from the list.'), warn=True)
            return False
        self._apply_accent(None if color == DEFAULT_ACCENT else color)
        if self._save_plain_flag("accent_color", color) is not False:   # else it warned (L3-6)
            self._notify(_t("[b]Colour: {}[/b]", color))
        return True

    def _set_color_role(self, role: str, text: str) -> bool:
        """Settings > Appearance: one colour role (name, hex or "auto"), saved and applied."""
        from ..ui import theming
        v = theming.parse_role_value(text)
        if v is None:
            self._notify(_t('[b]Not a colour.[/b] Use a hex like #ff7eb6, a name from the list, or auto.'), warn=True)
            return False
        cfg = config.LOCAL_CFG if isinstance(config.LOCAL_CFG, dict) else {}
        roles = dict(cfg.get(theming.ROLES_KEY) or {}) if isinstance(cfg.get(theming.ROLES_KEY), dict) else {}
        if v == "auto":
            roles.pop(role, None)
        else:
            roles[role] = v
        if not isinstance(config.LOCAL_CFG, dict):
            config.LOCAL_CFG = {}
        config.LOCAL_CFG[theming.ROLES_KEY] = roles
        self._persist_local_cfg()
        self._apply_colors()
        used = theming.role(role)
        shown = _t("auto") if v == "auto" else v
        note = "" if v == "auto" or used == v else _t(" (lightened to {} to stay readable)", used)
        label = _t(theming.ROLE_LABELS.get(role, role))
        self._notify(f"[b]{rich_escape(label)}:[/b] {rich_escape(shown)}" + note)
        return True

    def _set_color_source(self, source: str) -> None:
        from ..ui import theming, matugen
        source = "matugen" if source == "matugen" else "manual"
        if not isinstance(config.LOCAL_CFG, dict):
            config.LOCAL_CFG = {}
        config.LOCAL_CFG[theming.SOURCE_KEY] = source
        self._persist_local_cfg()
        self._apply_colors()
        self._matugen_watch()
        if source == "matugen":
            path = matugen.find(str(config.LOCAL_CFG.get(theming.MATUGEN_PATH_KEY) or ""))
            if path and matugen.read(path):
                self._notify(_t("[b]Colours from Matugen:[/b] {}", rich_escape(path)))
            else:
                self._notify(_t("[b]Matugen:[/b] no colour file found; set its path below "
                                "(the colours stay as they were)."), warn=True)
        else:
            self._notify(_t("[b]Colours:[/b] manual"))

    def _set_matugen_path(self, text: str) -> None:
        from ..ui import theming, matugen
        if not isinstance(config.LOCAL_CFG, dict):
            config.LOCAL_CFG = {}
        config.LOCAL_CFG[theming.MATUGEN_PATH_KEY] = (text or "").strip()
        self._persist_local_cfg()
        path = matugen.find((text or "").strip())
        if config.LOCAL_CFG.get(theming.SOURCE_KEY) == "matugen":
            self._apply_colors()
        if path and matugen.read(path):
            self._notify(_t("[b]Matugen file:[/b] {}", rich_escape(path)))
        else:
            self._notify(_t("[b]Matugen:[/b] no readable colour file there."), warn=True)

    def _apply_accent(self, accent=None) -> None:
        """Re-colour the whole UI from one accent colour (None = the original teal), keeping the
        colour roles and the Matugen source of Settings > Appearance (§4.11)."""
        self._apply_colors(accent=accent, use_cfg_accent=False)

    def _apply_colors(self, accent=None, use_cfg_accent: bool = True) -> None:
        """Theme + colour roles from spt_config.json (§4.11): ``accent_color``, ``color_roles``
        ({role: name | hex | "auto"}) and ``color_source`` ("manual" / "matugen", file in
        ``matugen_path`` or the usual places). The theme is registered under an alternating
        name so Textual sees a change and re-reads the CSS; the role colours used in Python
        (heart, playing row, lyrics) are published through ``theming.set_active_roles``."""
        try:
            from ..ui import theming, matugen
            cfg = config.LOCAL_CFG if isinstance(config.LOCAL_CFG, dict) else {}
            if use_cfg_accent:
                accent = theming.normalize_color(cfg.get("accent_color") or "")
            roles_cfg = cfg.get(theming.ROLES_KEY) if isinstance(cfg.get(theming.ROLES_KEY), dict) else {}
            mat = None
            if cfg.get(theming.SOURCE_KEY) == "matugen":
                path = matugen.find(str(cfg.get(theming.MATUGEN_PATH_KEY) or ""))
                self._matugen_file = path
                self._matugen_mtime = matugen.mtime(path)
                mat = matugen.read(path) or None
                if mat is None:
                    logger.info("matugen source on, but no colours found (%s)", path or "no file")
            roles = theming.resolve_roles(accent, roles_cfg, mat)
            theming.set_active_roles(roles)
            self._accent_flip = not getattr(self, "_accent_flip", False)
            theme = theming.build_theme_roles("spt-a" if self._accent_flip else "spt-b", accent, roles)
            self.register_theme(theme)
            self.theme = theme.name
            self._repaint_role_colours()
        except Exception:
            logger.exception("could not apply the colours")

    def _repaint_role_colours(self) -> None:
        """Rows already painted keep the heart / playing colour they were built with: repaint
        the visible track tables (only when mounted)."""
        if not getattr(self, "is_running", False):
            return
        try:
            from textual.widgets import DataTable
            for table in list(self.query(DataTable)):
                if getattr(table, "id", "") == "tracks_table" and isinstance(getattr(table, "_model_rows", None), list):
                    self._repaint_rows_from_model(table)
        except Exception:
            logger.debug("role colours: table repaint skipped", exc_info=True)

    MATUGEN_POLL_S = 5.0

    def _matugen_watch(self) -> None:
        """While the colour source is Matugen: a stat of its file every few seconds;
        a new modification time re-applies the colours (no repaint otherwise)."""
        from ..ui import theming
        cfg = config.LOCAL_CFG if isinstance(config.LOCAL_CFG, dict) else {}
        on = cfg.get(theming.SOURCE_KEY) == "matugen"
        timer = getattr(self, "_matugen_timer", None)
        if on and timer is None:
            self._matugen_timer = self.set_interval(self.MATUGEN_POLL_S, self._matugen_tick)
        elif not on and timer is not None:
            try:
                timer.stop()
            except Exception:
                logger.debug("matugen timer stop failed", exc_info=True)
            self._matugen_timer = None

    def _matugen_tick(self) -> None:
        from ..ui import theming, matugen
        cfg = config.LOCAL_CFG if isinstance(config.LOCAL_CFG, dict) else {}
        if cfg.get(theming.SOURCE_KEY) != "matugen":
            return
        path = matugen.find(str(cfg.get(theming.MATUGEN_PATH_KEY) or ""))
        mt = matugen.mtime(path)
        if path != getattr(self, "_matugen_file", None) or mt != getattr(self, "_matugen_mtime", None):
            logger.info("matugen colours changed (%s): re-applying", path)
            self._apply_colors()

    def _accent_hex(self) -> str:
        """The current primary colour, for Rich markup built in Python."""
        try:
            return self.current_theme.primary or "#27e1c1"
        except Exception:
            return "#27e1c1"

    def _secret_migration_startup(self) -> None:
        try:
            used = config.migrate_secret_to_keyring()
        except Exception:
            logger.exception("secret migration failed")
            return
        if used:
            self._notify_from_thread(_t("[b]Spotify client secret moved to the system keyring[/b] "
                                        "({}); spt_config.json no longer has it.", used), seconds=8)

    def on_mount(self) -> None:
        try:
            self._load_keymap()
        except Exception:
            logger.exception("could not load the key bindings")
        try:
            self._matugen_watch()          # §4.11: only with the colour source "matugen"
        except Exception:
            logger.exception("matugen watch could not start")
        self._session_restore()
        try:
            self._mpris_start()
        except Exception:
            logger.exception("mpris start failed")
        try:
            self._scrobble_flush_pending()
        except Exception:
            logger.exception("scrobble flush at start failed")
        try:
            cfg = config.LOCAL_CFG if isinstance(config.LOCAL_CFG, dict) else {}
            if config.transparent_background(cfg):
                self._apply_transparency(True)
            # Both bars are off by default since 2026-11-26 (config.bar_shown).
            if not config.bar_shown("show_key_hints", cfg):
                self._apply_key_hints(False)
            if not config.bar_shown("show_header", cfg):
                self._apply_title_bar(False)
            if cfg.get("mini_cover") is True:
                self._apply_mini_cover(True)
        except Exception:
            logger.exception("could not read transparent_background")
        try:
            from ..privacy import consent
            if self._current_provider_name() == "ytmusic" and not consent.accepted(consent.YTMUSIC):
                # Started on YouTube Music without its notice accepted (an install from before
                # 2026-12-02, or a hand-edited config): ask now; Cancel opens the provider picker.
                self.call_after_refresh(lambda: self._with_consent(
                    consent.YTMUSIC, lambda: self.switch_provider("ytmusic"),
                    on_cancel=self.action_choose_provider))
        except Exception:
            logger.exception("consent check at start failed")
        # The first paint used the biggest welcome whatever the window: pick the one that fits.
        try:
            self.call_after_refresh(lambda: self._paint_welcome(only_if_changed=False))
        except Exception:
            logger.exception("initial welcome paint failed")
        try:
            # New spt-tui version: async, short timeout, silent offline.
            threading.Thread(target=self._update_startup_check, name="spt-update-check", daemon=True).start()
        except Exception:
            logger.exception("update check failed to start")
        try:
            # A client secret saved in clear text when there was no keyring moves
            # to the keyring once there is one (D-3). Worker: it may ask to unlock.
            if isinstance(config.LOCAL_CFG, dict) and config.LOCAL_CFG.get("client_secret"):
                threading.Thread(target=self._secret_migration_startup, name="spt-secret-migrate",
                                 daemon=True).start()
            elif isinstance(config.LOCAL_CFG, dict) and config.LOCAL_CFG.get("client_secret_store") == "keyring":
                # Read the keyring here, off the UI thread: Settings and the
                # sign-in form read it later and waited up to 16 s (F3B-17).
                threading.Thread(target=config.warm_client_secret, name="spt-secret-warm",
                                 daemon=True).start()
        except Exception:
            logger.exception("secret migration failed to start")
        try:
            if self._current_provider_name() in ("ytmusic", "subsonic"):
                threading.Thread(target=self._ytdlp_startup_check, daemon=True).start()
        except Exception:
            logger.exception("yt-dlp startup check failed to start")
        try:
            # Optional: refresh the playlists imported from the user's Spotify account.
            self.set_timer(self.SYNC_DELAY_S, lambda: threading.Thread(
                target=self._sync_spotify_playlists, name="spt-spotify-sync", daemon=True).start())
            self.call_after_refresh(lambda: offer_tour_once(self))
            self.set_timer(self.SYNC_DELAY_S, lambda: threading.Thread(
                target=self._sync_playlist_copies, name="spt-copies-sync", daemon=True).start())
        except Exception:
            logger.exception("Spotify refresh failed to start")
        self.section_search = self.query_one("#search_wrap")
        self.section_lib = self.query_one("#section_lib")
        self.section_pl = self.query_one("#section_pl")
        self.search_title = self.query_one("#search_title", Static)

        try:
            left_col = self.query_one("#left_col"); left_col.can_focus = True
        except Exception: logger.debug("on_mount: ignored exception", exc_info=True)

        try:
            if not self.spotify.has_cached_token():
                # Timers start when the sign-in screen closes (_on_spotify_setup_done).
                self._defer_now = True
                # A token from before the app asked for a permission (e.g.
                # playlist-modify-* for F): say why the sign-in comes back.
                missing = []
                try:
                    fn = getattr(self.spotify, "missing_scopes", None)
                    missing = fn() if callable(fn) else []
                except Exception:
                    logger.debug("missing_scopes failed", exc_info=True)
                if missing:
                    logger.info("spotify token lacks scopes %s: asking to authorize again", missing)
                    note = _t("This version needs new Spotify permissions ({}). Authorize again; "
                              "nothing else changes.", ", ".join(missing))
                    self.call_after_refresh(lambda: self._open_spotify_setup(note))
                else:
                    self.call_after_refresh(self._open_spotify_setup)
            else:
                # A8: the single startup loader below covers SPT_AUTO_LOAD_PLAYLISTS too.
                self._defer_now = False
                if getattr(self.spotify, "name", None) == "spotify":
                    # Signed in before the terms existed: asked once.
                    self.call_after_refresh(lambda: self._with_consent(
                        consent.SPOTIFY_TERMS, lambda: None, self._spotify_terms_refused))
        except Exception:
            logger.exception("on_mount overall failed")
            if getattr(self, '_auto_load_playlists', False):
                threading.Thread(target=self._load_playlists, daemon=True).start()
            self._defer_now = False
        if getattr(config, "CONFIG_UNREADABLE", False):
            if getattr(config, "CONFIG_LOAD_FAILED", False):
                msg = _t("[b]spt_config.json could not be read[/b]: using default settings; "
                         "changes will not be saved this session so the file is not overwritten.")
            else:
                msg = _t("[b]spt_config.json could not be read[/b]: using default settings. "
                         "The old file was kept as spt_config.json.bad.")
            self.call_after_refresh(lambda: self._notify(msg, warn=True, seconds=15))
        self._focus_section_by_idx(0)
        try: self.search_input.blur()
        except Exception: logger.debug("on_mount: ignored exception", exc_info=True)
        try:
            left_col = self.query_one("#left_col"); self.set_focus(left_col)
        except Exception: self.focus()

        try:

            if not getattr(self, "_defer_now", False):
                try:
                    if self._now_sync_interval is None:
                        self._now_sync_interval = self.set_interval(1.5, self._sync_playback, pause=False)
                    if self._now_tick_interval is None:
                        self._now_tick_interval = self.set_interval(0.5, self._update_now_bar, pause=False)
                except Exception:
                    if self._now_interval is None:
                        self._now_interval = self.set_interval(1.5, self._update_now_bar, pause=False)
        except Exception:
            logger.exception("Could not start NOW BAR interval")
        try:
            # Instant paint from the on-disk cache while the network refresh runs.
            self.paint_playlists_from_disk()
        except Exception:
            logger.exception("paint_playlists_from_disk failed")
        try:
            # A8: ONE startup loader (it used to be three in parallel, each paging
            # every playlist): load, and retry only when the load failed — a
            # confirmed empty library is an answer, not a failure.
            first = bool(config.CONFIG_LOADED or self.spotify.has_cached_token())

            def _playlist_retry_worker():
                try:
                    for i in range(8):
                        # Stop early if the app is shutting down.
                        if getattr(self, '_closing', False):
                            break
                        # Give up only if there is genuinely no token to use;
                        # an expired-but-refreshable one is fine (ensure()
                        # refreshes it). The first pass always runs (paints the
                        # empty list without a token, as before).
                        try:
                            if i and not self.spotify.has_cached_token():
                                break
                        except Exception:
                            logger.debug("_playlist_retry_worker: ignored exception", exc_info=True)
                        try:
                            if self._load_playlists(force=True):
                                break
                        except Exception:
                            logger.exception("_playlist_retry_worker: _load_playlists call failed")
                        if getattr(self, 'playlists_cache', None):
                            break
                        time.sleep(1.5)
                except Exception:
                    logger.exception("_playlist_retry_worker failed")

            if first:
                threading.Thread(target=_playlist_retry_worker, daemon=True).start()
        except Exception:
            logger.exception("Could not start playlist retry worker")

        self._start_local_player()
        self._start_provider_checks()

    # ------------------------------------------------------------------ #
    # Active provider and its capabilities
    # ------------------------------------------------------------------ #
    @property
    def provider(self):
        """The active music provider (same object as ``self.spotify``)."""
        return self.spotify

    def _cap(self, name: str) -> bool:
        """Whether the active provider supports capability ``name``. Objects
        without a ``capabilities`` attribute (older code, test fakes) are
        treated as fully capable, which is the historical behaviour."""
        caps = getattr(getattr(self, "spotify", None), "capabilities", None)
        if caps is None:
            return True
        val = getattr(caps, name, True)
        return val if isinstance(val, bool) else True

    def _unsupported_message(self, name: str) -> str:
        prov = getattr(self, "spotify", None)
        fn = getattr(prov, "unsupported_message", None)
        if callable(fn):
            try:
                msg = fn(name)
                if isinstance(msg, str) and msg:
                    return msg
            except Exception:
                logger.exception("unsupported_message failed")
        return _t("{} is not available with this provider.", _t(CAPABILITY_LABELS.get(name, name)))

    def _require_cap(self, name: str) -> bool:
        """Gate an action on a capability: True if supported, otherwise show
        why on the status line (instead of a failing API call) and return False."""
        if self._cap(name):
            return True
        try:
            self._notify(f"[b]{rich_escape(self._unsupported_message(name))}[/b]", warn=True)
        except Exception:
            logger.exception("could not show the capability notice")
        return False

    # Library entries that only exist for some providers.
    _LIBRARY_ITEM_CAPS = {
        "Saved Podcasts": "can_podcasts",
        "Saved Episodes": "can_podcasts",
        "Saved Artists": "can_follow_artists",
        "Import Playlists": "can_import_playlists",
    }

    _LIBRARY_ACTIONS = ("Create Playlist", "Import Playlists")

    def _visible_library_items(self) -> List[str]:
        """The Library menu for the active provider: podcast entries only
        where podcasts exist (Spotify), Import only where playlists can be
        imported. Providers without capabilities (test fakes) see them all."""
        names = [name for name in LIBRARY_ITEMS
                 if self._cap(self._LIBRARY_ITEM_CAPS.get(name, "can_browse_library"))]
        # Order: [Server] · what you browse · Downloaded · Statistics · the
        # actions that add playlists (Create / Import Playlists / Import from Spotify).
        actions = [n for n in names if n in self._LIBRARY_ACTIONS]
        names = [n for n in names if n not in self._LIBRARY_ACTIONS]
        caps = getattr(getattr(self, "spotify", None), "capabilities", None)
        if caps is not None and getattr(caps, "can_browse_server", False) is True:
            from .server_library import SERVER_ENTRY
            names.insert(0, SERVER_ENTRY)
        # Library > Downloaded: only for a provider that really says it can
        # download (test fakes without capabilities do not get it).
        if caps is not None and getattr(caps, "can_download", False) is True:
            from .offline import DOWNLOADED_ENTRY
            names.append(DOWNLOADED_ENTRY)
        from ..library import history as _history
        if _history.enabled():
            from .stats_view import STATS_ENTRY
            names.append(STATS_ENTRY)
        names += actions
        try:
            from .spotify_import_view import IMPORT_ENTRY
            if self._spotify_import_visible():
                names.append(IMPORT_ENTRY)
        except Exception:
            logger.exception("import entry visibility check failed")
        try:
            # Only while some doubtful match waits for an answer (2026-11-26).
            from .match_review import REVIEW_ENTRY
            visible = getattr(self, "_review_entry_visible", None)
            if callable(visible) and visible():
                names.append(REVIEW_ENTRY)
        except Exception:
            logger.exception("review entry visibility check failed")
        # Send to Navidrome: last, with the other actions; with ANY provider
        # (the card works out what can be done, app/upload.py).
        try:
            from .upload import NAVIDROME_ENTRY
            if self._navidrome_visible():
                names.append(NAVIDROME_ENTRY)
        except Exception:
            logger.exception("navidrome entry visibility check failed")
        apply = getattr(self, "_apply_library_order", None)       # §4.13 (Shift+↑/↓)
        return apply(names) if callable(apply) else names

    def _refresh_library_items(self, force: bool = False) -> None:
        lv = getattr(self, "lib_list", None)
        if lv is None:
            return
        try:
            names = self._visible_library_items()
            current = [(getattr(li, "data", {}) or {}).get("name") for li in lv.children]
            if current == names and not force:
                return
            lv.clear()
            from .server_library import SERVER_ENTRY, entry_label
            for txt in names:
                li = ListItem(Label(entry_label(self.spotify) if txt == SERVER_ENTRY else t(txt)))
                li.data = {"type": "library", "name": txt}
                lv.append(li)
        except Exception:
            logger.exception("could not refresh the Library menu")

    def _start_provider_checks(self) -> None:
        """Detect account limits (e.g. Spotify Free) off the UI thread, then
        surface the degraded-mode / fallback notice on the status line."""
        prov = getattr(self, "spotify", None)
        try:
            name = getattr(prov, "display_name", None)
            if isinstance(name, str) and name and name != "Spotify":
                self.sub_title = t(name)
        except Exception:
            logger.debug("_start_provider_checks: ignored exception", exc_info=True)

        def worker():
            refresh = getattr(prov, "refresh_account", None)
            if callable(refresh):
                try:
                    if not callable(getattr(prov, "has_cached_token", None)) or prov.has_cached_token():
                        refresh()
                except Exception:
                    logger.exception("provider refresh_account failed")
            parts = []
            fallback = getattr(self, "_provider_notice", None)
            if fallback:
                parts.append(str(fallback))
            notice_fn = getattr(prov, "status_notice", None)
            if callable(notice_fn):
                try:
                    n = notice_fn()
                    if isinstance(n, str) and n:
                        parts.append(n)
                except Exception:
                    logger.exception("provider status_notice failed")
            if not parts or getattr(self, "_closing", False):
                return
            if prov is not getattr(self, "spotify", None):
                return            # switched meanwhile: the old provider's notice (D-11)
            msg = " ".join(parts)
            self._provider_status_message = msg
            try:
                self.call_from_thread(
                    self._notify, f"[b]{rich_escape(msg)}[/b]", warn=True, seconds=12.0)
            except Exception:
                logger.debug("provider notice dropped (app not running)")
        try:
            threading.Thread(target=worker, daemon=True).start()
        except Exception:
            logger.exception("Could not start provider checks")

    def set_interval(self, *args, **kwargs):
        """Every periodic timer goes through here so teardown can stop them all,
        whichever view created them (a timer left pending is what printed
        'Task was destroyed but it is pending' on exit)."""
        timer = super().set_interval(*args, **kwargs)
        reg = self.__dict__.setdefault("_all_timers", [])
        if len(reg) > 64:
            # Views recreate their timers: forget the ones already stopped.
            reg[:] = [t for t in reg if getattr(t, "_task", None) is not None
                      and not t._task.done()]
        reg.append(timer)
        return timer

    def _stop_all_intervals(self) -> None:
        """Stop and drop every periodic timer. Idempotent: safe to call more
        than once (e.g. teardown running twice)."""
        for timer in self.__dict__.pop("_all_timers", []):
            try:
                timer.stop()
            except Exception:
                logger.debug("stopping a timer during teardown failed")
        for attr in ("_now_sync_interval", "_now_tick_interval", "_now_interval",
                     "_devices_interval", "_queue_interval", "_lyrics_interval",
                     "_spin_timer", "_search_pulse_timer", "_cover_timer",
                     "_vis_timer", "_mini_timer"):
            if getattr(self, attr, None) is not None:
                setattr(self, attr, None)
        # One-shot, but it fires into the widget tree just the same.
        self._cancel_status_timer()

    def on_unmount(self) -> None:
        """Application teardown. Textual has already flagged the app as closing
        by this point; we mirror it on `_closing` (which background workers read)
        and stop every timer so no worker paints into a torn-down app."""
        self._closing = True
        # Each on its own: a Discord failure used to skip stopping MPRIS
        # (its D-Bus name stayed) and closing the * search providers (A12).
        for attr in ("_discord_reset", "_mpris_stop", "_unified_close", "_navidrome_close"):
            fn = getattr(self, attr, None)
            if callable(fn):
                try:
                    fn()
                except Exception:
                    logger.debug("%s at exit failed", attr, exc_info=True)
        try:
            self._session_save(force=True)
        except Exception:
            logger.exception("saving the session during teardown failed")
        self._stop_all_intervals()
        stop = getattr(self, "_stop_visualizer", None)
        if callable(stop):
            try: stop()
            except Exception: logger.exception("stopping cava during teardown failed")
        lp = getattr(self, "local_player", None)
        if lp is not None:
            try:
                lp.stop()
            except Exception:
                logger.exception("Stopping local player during teardown failed")
        # Providers may own subprocesses (mpv) or sockets: release them.
        close = getattr(getattr(self, "spotify", None), "close", None)
        if callable(close):
            try:
                close()
            except Exception:
                logger.exception("Closing the provider during teardown failed")

    # How long a message stays up. Long enough to read, short enough not to sit
    # over the now-playing bar.
    STATUS_SECONDS = 4.0

    def _notify(self, message: str, *, warn: bool = False, seconds: float | None = None,
                sticky: bool = False) -> None:
        """Show a transient message on the status line.

        Feedback must never go through ``right_panel.update``: while a content
        table is mounted the panel's own content is covered by it, so the
        message is invisible — and that is precisely when most of these fire
        ("no row selected", "track removed", …). Safe to call before the widget
        exists (startup) and during teardown; it just does nothing then.
        """
        line = getattr(self, "status_line", None)
        if line is None or getattr(self, "_closing", False):
            return
        if not warn and time.monotonic() < float(getattr(self, "_save_warn_until", 0.0) or 0.0):
            return      # "could not save the settings" was just shown: keep it (L3-6)
        try:
            # A newer message supersedes the previous one, and its timer must be
            # cancelled or it would clear the new message early.
            self._cancel_status_timer()
            text = t(message)
            # On the Now Playing border (no key-hints bar) a warning still up is not lost under a
            # plain message: it comes back after it (at most 3 waiting, no repeats).
            prev = getattr(self, "_status_markup", "") or ""
            if (prev and getattr(self, "_status_warn", False) and not warn and prev != text
                    and not self._status_footer_shown()):
                pending = getattr(self, "_status_pending", None) or []
                if prev not in pending:
                    pending = (pending + [prev])[-3:]
                self._status_pending = pending
            line.update(text)
            line.set_class(bool(warn), "-warn")
            self._status_markup = text
            self._status_warn = bool(warn)
            self._place_status_line()
            if sticky:
                # A mode indicator (multi-add): it stays until the mode ends.
                return
            secs = self.STATUS_SECONDS if seconds is None else float(seconds)
            self._status_timer = self.set_timer(secs, self._status_expired)
        except Exception:
            logger.exception("could not show status message")

    def _status_footer_shown(self) -> bool:
        try:
            return bool(self.query_one(Footer).display)
        except Exception:
            return False

    def _place_status_line(self) -> None:
        """Where the message goes (CSS in app/__init__.py): over the key-hints row when that bar
        is shown and the message fits in one row (nothing moves), else a row of its own under
        the player only while it is shown (never over the Now Playing frame)."""
        line = getattr(self, "status_line", None)
        if line is None:
            return
        markup = getattr(self, "_status_markup", "") or ""
        footer = self._status_footer_shown()
        # No key-hints bar (the default since 2026-11-26): the message goes on the bottom border
        # of Now Playing, like the job progress, and takes no row.
        self._border_msg = (markup, bool(getattr(self, "_status_warn", False))) if markup and not footer else None
        card = getattr(self, "_settings_card_message", None)     # the floating Settings frame (§4.15)
        if callable(card):
            card(markup, bool(getattr(self, "_status_warn", False)))
        line.set_class(bool(markup) and footer, "-shown")
        paint = getattr(self, "_now_border_paint", None)
        if callable(paint):
            paint()
        try:
            from rich.text import Text
            n = Text.from_markup(markup).cell_len
        except Exception:
            n = len(markup)
        width = max(10, int(getattr(getattr(self, "size", None), "width", 0) or 80) - 2)
        line.set_class(footer and n <= width, "-over")

    def _cancel_status_timer(self) -> None:
        timer = getattr(self, "_status_timer", None)
        if timer is not None:
            try:
                timer.stop()
            except Exception:
                logger.debug("stopping the status timer failed")
            self._status_timer = None

    def _clear_status_line(self) -> None:
        # Stopped, not just forgotten: a live timer would fire later and wipe the
        # NEXT message (seen with the floating Settings frame, 2026-11-26).
        self._cancel_status_timer()
        self._status_pending = []      # an explicit clear drops the waiting warnings too
        line = getattr(self, "status_line", None)
        if line is None:
            return
        try:
            line.remove_class("-shown")
            line.remove_class("-warn")
            line.update("")
            self._status_markup = ""
            self._status_warn = False
            self._place_status_line()
        except Exception:
            logger.debug("clearing the status line failed")

    def _status_expired(self) -> None:
        """Timer end of a message: clear it, then show the next waiting warning, if any."""
        pending = getattr(self, "_status_pending", None) or []
        self._status_pending = []
        self._clear_status_line()
        if pending and not getattr(self, "_closing", False):
            self._notify(pending[0], warn=True)
            self._status_pending = pending[1:]

    def _clear_right(self):
        # Whatever takes the panel, the visualizer's cava must not keep running.
        stop = getattr(self, "_stop_visualizer", None)
        if callable(stop):
            try: stop()
            except Exception: logger.exception("stopping the visualizer failed")
        right: Static = self.right_panel
        # Any view taking over the right panel is no longer the welcome screen,
        # so on_resize must stop re-rendering the welcome into it.
        self._welcome_on = False
        # Any right-panel takeover (results, menu, a new search) ends the
        # "searching" state, so the taking-longer watchdog must not repaint.
        self._searching_token = None
        right.update("")
        # A content table borrows #right's frame (title + no padding); reset both
        # so the next view (Welcome, lyrics, the search grid, …) is unaffected.
        try:
            right.remove_class("table-view")
            right.border_title = ""
        except Exception:
            logger.debug("_clear_right: ignored exception", exc_info=True)
        # Widget.remove() is asynchronous; remember the pending removals so a
        # same-id view mounted right after can wait for them (_mount_in_right).
        self._right_epoch = getattr(self, "_right_epoch", 0) + 1
        self._right_removals = [w.remove() for w in list(right.children)]
        return right

    def _mount_in_right(self, right, widget, after_mount=None) -> None:
        """Mount a content widget into #right, then run ``after_mount``.

        _clear_right() only schedules the removal of the old children. If one
        with the same id (e.g. the previous #tracks_table) is still in the DOM,
        mounting now raises DuplicateIds after Textual has already appended the
        new widget to the node list: a never-started zombie that keeps the old
        rows on screen and stalls every wait-for-idle. In that case mount once
        the pending removals finish, unless another view took #right meanwhile.
        """
        wid = getattr(widget, "id", None)
        if not wid or not any(getattr(c, "id", None) == wid for c in right.children):
            right.mount(widget)
            if after_mount is not None:
                after_mount()
            return
        epoch = getattr(self, "_right_epoch", 0)
        removals = list(getattr(self, "_right_removals", None) or [])

        async def _mount_when_removed():
            for r in removals:
                try:
                    await r
                except Exception:
                    logger.debug("waiting for a #right removal failed")
            if getattr(self, "_right_epoch", 0) != epoch or widget.is_attached:
                return  # superseded by a newer view (or already mounted)
            try:
                right.mount(widget)
                if after_mount is not None:
                    after_mount()
            except Exception:
                logger.exception("deferred #right mount failed")

        self._right_mount_task = asyncio.ensure_future(_mount_when_removed())

    def on_resize(self, event) -> None:
        # Below the minimum size a notice replaces the broken layout (too_small.py).
        try:
            self._check_too_small(event.size)
        except Exception:
            logger.debug("too-small check failed", exc_info=True)
        # A message on the Now Playing border is cut to the window width: cut it again.
        if getattr(self, "_border_msg", None):
            self.call_after_refresh(self._place_status_line)
        # While the welcome is showing, re-render its responsive variant (only when
        # the variant changes, so resizing never flickers it). Use event.size:
        # self.size still holds the pre-resize value at this point.
        if getattr(self, "_help_on", False):
            # Help wraps its descriptions to the panel width: lay it out again.
            try:
                box = getattr(self, "help_filter", None)
                query = box.value if box is not None and box.is_attached else ""
                self.call_after_refresh(lambda: self._apply_help_filter(query, keep_scroll=True) if self._help_on else None)
            except Exception:
                logger.debug("help resize repaint failed", exc_info=True)
        if getattr(self, "_welcome_on", False):
            # The panel's real size is only right after the layout pass.
            try:
                self.call_after_refresh(lambda: self._welcome_on and self._paint_welcome(only_if_changed=True))
            except Exception:
                logger.exception("welcome resize repaint failed")
            return
        # A visible result table re-fits its columns from ContentPanel.on_resize,
        # not here: at this point the right panel's content_size still holds its
        # pre-resize value, so the columns would be sized to the old width.
        # The combined-search 2x2 dashboard reflows (2x2 <-> stacked) and resizes
        # its panel columns on its own. Defer to after the refresh for the same
        # content_size reason.
        try:
            if len(self.query("#search_grid")) > 0:
                self.call_after_refresh(self._relayout_search_grid)
        except Exception:
            logger.exception("search grid resize failed")

    def action_refresh(self) -> None:
        try:
            # In the lyrics view, Ctrl+R forces a fresh LRCLIB fetch and ignores
            # any cached negative ('not found') entry for this song.
            if getattr(self, '_lyrics_on', False):
                try:
                    self._start_lyrics_load(force=True)
                except Exception:
                    logger.exception("action_refresh: lyrics reload failed")
                return

            rv = getattr(self, "_right_view", None)

            # The devices view carries no view token (it leaves _right_view stale),
            # so detect it by its mounted table before the rv-based routing.
            try:
                if len(self.query("#devices_table")) > 0:
                    self._refresh_devices_table(); return
            except Exception:
                logger.debug("action_refresh: ignored exception", exc_info=True)

            # CONTEXTUAL priority: refresh the active right-hand view first. Leftover
            # text in the search box must never turn Ctrl+R into a search.
            if rv:
                kind = rv[0]
                if kind == 'playlist':
                    pdata = rv[3] if len(rv) > 3 and rv[3] else None
                    if pdata is None:
                        pdata = next((p for p in (self.playlists_cache or []) if p.get('id') == rv[1]), None)
                    if pdata:
                        # On the UI thread: it starts its own worker, and its
                        # set_timer() needs the event loop (a plain thread died).
                        # Ctrl+R = full download, never the snapshot shortcut (P1).
                        self._pl_force_reload = True
                        self._open_playlist_table(pdata)
                    return
                if kind == 'liked':
                    self._lib_force_reload = True
                    self._open_liked_table(); return
                if kind == 'recent':
                    # Runs on the UI thread: its setup (token + clear + loading)
                    # is light and must clear on the UI thread; the fetch is on
                    # its own inner worker.
                    self._open_recently_table(); return
                if kind == 'albums':
                    self._open_saved_albums(); return
                if kind == 'podcasts':
                    self._open_saved_podcasts(); return
                if kind == 'episodes':
                    self._open_saved_episodes(); return
                if kind == 'artists':
                    self._open_saved_artists(); return
                if kind == 'album' and len(rv) > 3 and rv[3]:
                    self._open_album_table(rv[3], push_stack=False); return
                if kind == 'artist' and len(rv) > 3 and rv[3]:
                    self._open_artist_table(rv[3], push_stack=False); return
                if kind == 'podcast' and len(rv) > 3 and rv[3]:
                    self._open_podcast_table(rv[3], push_stack=False); return
                if kind == 'downloaded':
                    self._open_downloaded_table(push_stack=False); return
                if kind == 'server' or kind.startswith('server_'):
                    if kind == 'server_genre' and len(rv) > 1 and rv[1]:
                        self._open_server_genre(rv[1], push_stack=False)
                    else:
                        self._open_server_library(push_stack=False)
                    return
                if kind == 'radio' and len(rv) > 3 and rv[3]:
                    self._open_radio_view(rv[3], push_stack=False); return
                if kind == 'queue':
                    self._refresh_queue_table(); return
                if kind == 'search':
                    q = rv[1]
                    if q:
                        self._dispatch_search(q); return

            # Search only repeats when the user is genuinely in Search context (the
            # input is focused). Text alone in the box does NOT trigger a search.
            try:
                focused = getattr(self, 'focused', None)
            except Exception:
                focused = None
            si = getattr(self, 'search_input', None)
            if si is not None and focused is si:
                raw = (si.value or "").strip()
                if raw:
                    self._dispatch_search(raw); return

            # Welcome / no applicable view: refresh only the playlists menu list.
            self._force_revalidate_likes_once = True
            threading.Thread(target=lambda: self._load_playlists(force=True), daemon=True).start()
        except Exception:
            logger.exception("action_refresh failed")

    def on_list_view_selected(self, event: ListView.Selected) -> None:
        sender: ListView = event.list_view
        # The lyrics view and the Visualizer have no focusable widget: the focus stays in the sidebar
        # list while level == LVL_VIEW, and a click/Enter there must still open the item. (With any
        # other view open, a click that merely focuses the list is ignored, as before.)
        side_view = (getattr(self, '_lyrics_on', False) or getattr(self, '_vis_on', False)) \
            and sender.id in ("pl_list", "lib_list")
        if self.level != self.LVL_SECTION_CONTENT and not side_view:
            return
        if self._suppress_first_selection:
            self._suppress_first_selection = False; return
        # Enter on a sidebar list runs action_open (on_key) AND the ListView's
        # own Selected: the same item opened twice, two loaders (D-2).
        last = getattr(self, "_sidebar_opened", None)
        if last and last[0] == sender.id and last[1] == event.index and time.monotonic() - last[2] < 0.8:
            self._sidebar_opened = None
            return
        self._leave_lyrics_mode()
        if sender.id == "pl_list" and event.index is not None:
            li: ListItem = sender.children[event.index]
            pdata = getattr(li, "data", {})
            if pdata.get("type") == "playlist":
                self._open_playlist_table(pdata)
        elif sender.id == "lib_list" and event.index is not None:
            li: ListItem = sender.children[event.index]
            name = (getattr(li, "data", {}) or {}).get("name", "")
            self._open_library_item(name)

    def on_data_table_row_selected(self, event: DataTable.RowSelected) -> None:
        table: DataTable = event.data_table
        if table.id in ("search_table", "songs_table", "artists_table", "albums_table",
                        "playlists_table") and hasattr(table, "row_to_type"):
            # A click on a result opens it like Enter does (it did nothing, D-12).
            # The Enter key already ran action_open: not twice.
            if time.monotonic() - float(getattr(self, "_enter_key_at", 0.0) or 0.0) < 0.5:
                return
            try:
                if self.focused is not table:
                    table.focus()                         # applied on the next turn
                    self.call_after_refresh(self.action_open)
                else:
                    self.action_open()
            except Exception:
                logger.exception("opening a clicked result failed")
            return
        if table.id == "tracks_table" and hasattr(table, "row_to_uri"):
            self._play_row(event.row_key, table)
        elif table.id == "queue_table":
            self._play_queue_row(event.row_key, table)
        elif table.id == "devices_table" and hasattr(table, "row_to_device"):
            dev_id = self._resolve_device_id(table, event.row_key)
            if dev_id:
                self._select_device(dev_id)
                if dev_id == LOCAL_START_SENTINEL:      # that one may open a card: stay in Devices
                    return      # with the card up, query_one('#left_col') below raises
                self._back_one_level()

            left_col = self.query_one('#left_col')
            try:
                if self.level == self.LVL_SECTION_CONTENT:
                    which = self.section_order[self.section_idx] if hasattr(self, 'section_order') else None
                    if which == 'pl' and getattr(self, 'pl_list', None):
                        try: self.pl_list.focus()
                        except Exception: logger.debug("on_data_table_row_selected: ignored exception", exc_info=True)
                    elif which == 'lib' and getattr(self, 'lib_list', None):
                        try: self.lib_list.focus()
                        except Exception: logger.debug("on_data_table_row_selected: ignored exception", exc_info=True)
                    else:
                        try: left_col.focus()
                        except Exception: logger.debug("on_data_table_row_selected: ignored exception", exc_info=True)
                else:
                    try: left_col.focus()
                    except Exception: logger.debug("on_data_table_row_selected: ignored exception", exc_info=True)
            except Exception:
                try: left_col.focus()
                except Exception: logger.debug("on_data_table_row_selected: ignored exception", exc_info=True)
