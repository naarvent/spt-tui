"""Provider picker and live provider switching.

* ``P`` (from any view) opens :class:`ProviderPickerScreen`, a modal list of
  the providers with their readiness ("available", "missing mpv"...). Settings
  embeds the same list (``self.provider_select``).
* Picking one calls :meth:`ProviderSwitchMixin.switch_provider`, which swaps
  the provider **without a restart**: the new provider is created first (if
  that fails nothing changes), then the current one's resources are released
  (mpv, sockets, librespot), session state is reset (caches, views, queue,
  playback state) and the active view is reloaded. A failure after the old
  provider was closed rolls back to a fresh instance of the previous one.
* The choice is saved to ``spt_config.json`` — unless ``SPT_PROVIDER`` is set:
  the environment wins at startup, so the switch then applies to this session
  only, and the picker says so.
"""

from __future__ import annotations

import threading
from typing import List, Optional

from ..ui.keymap import esc as rich_escape  # Textual-safe: escapes every "[" (A5/C5)
from textual.app import ComposeResult
from textual.containers import Vertical
from textual.screen import ModalScreen
from textual.widgets import OptionList, Static
from textual.widgets.option_list import Option

from ..i18n import t as _t
from .. import providers
from ..config import logger
from ..playback.soloist import make_local_player


def provider_statuses(**kw) -> List[dict]:
    out = []
    for name in providers.PROVIDER_NAMES:
        try:
            out.append(providers.provider_status(name, **kw))
        except Exception:
            logger.exception("provider_status(%s) failed", name)
            out.append({"name": name, "usable": True, "issues": [_t("status unknown")]})
    return out


def status_label(st: dict) -> str:
    if not st.get("issues"):
        return _t("available")
    return ("" if st.get("usable", True) else _t("unavailable: ")) + ", ".join(st["issues"])


def status_markup(st: dict) -> str:
    """Status in theme colours: green available, amber something missing
    (still usable), red cannot start. Textual markup ($variables)."""
    label = rich_escape(status_label(st))
    if not st.get("issues"):
        return f"[$success]✓ {label}[/]"
    if st.get("usable", True):
        return f"[$warning]▲ {label}[/]"
    return f"[$error]✗ {label}[/]"


def _consent_line(name: str) -> str:
    """A provider that runs on third-party tools says so in the list (spt_tui/privacy/consent.py)."""
    from ..privacy import consent
    if name == "ytmusic" and not consent.accepted(consent.YTMUSIC):
        return _t("[$warning]⚠ third-party tools: you accept their notice before the first use[/]")
    return ""


def build_provider_options(current: Optional[str], statuses: List[dict]) -> list:
    """Options for the provider list (picker and Settings): a mark for the
    active provider (● / ○), its name and description, and the coloured
    readiness on the second line. Entries are separated by a rule."""
    opts: list = []
    for st in statuses:
        name = st["name"]
        is_active = name == current
        mark = "[$primary]●[/]" if is_active else "[$text-muted]○[/]"
        desc = rich_escape(_t(providers.PROVIDER_DESCRIPTIONS.get(name, name)))
        active = _t("  [b $background on $primary] ACTIVE [/]") if is_active else ""
        prompt = (f"{mark} [b]{rich_escape(name)}[/b]  [$text-muted]{desc}[/]{active}\n"
                  f"   {status_markup(st)}")
        notice = _consent_line(name)
        if notice:
            prompt += f"\n   {notice}"
        if opts:
            opts.append(None)   # separator line
        opts.append(Option(prompt, id=name))
    return opts


def env_warning_text() -> Optional[str]:
    env = providers.env_override()
    if not env:
        return None
    return (_t("SPT_PROVIDER={} is set: it decides the provider at startup, so a change here applies to "
               "this session only and is not saved.", env))


class ProviderPickerScreen(ModalScreen):
    """Modal list of providers. Dismisses with the chosen name, or None."""

    BINDINGS = [("escape", "cancel", _t("Cancel"))]
    DEFAULT_CSS = """
    ProviderPickerScreen { align: center middle; background: $background 70%; }
    #provider_picker { width: 92; max-width: 96%; height: auto; max-height: 94%;
        border: round $primary; border-title-color: $primary; border-title-style: bold;
        background: $surface; padding: 1 2; }
    #provider_picker_sub { color: $text-muted; padding-bottom: 1; }
    #provider_picker_env { color: $warning; padding-bottom: 1; }
    #provider_options { height: auto; max-height: 20; border: round $panel-lighten-2;
        background: $surface; padding: 0 1; }
    #provider_options:focus { border: round $primary; }
    #provider_options > .option-list--option-highlighted { background: $primary 22%; }
    #provider_options:focus > .option-list--option-highlighted { background: $primary 30%; }
    #provider_picker_hint { margin-top: 1; color: $text-muted; background: $panel; padding: 0 1; }
    """

    def __init__(self, current: Optional[str], statuses: List[dict], *, offer_import: bool = False):
        super().__init__()
        self._current = current
        self._statuses = statuses
        self._offer_import = offer_import

    def compose(self) -> ComposeResult:
        box = Vertical(id="provider_picker")
        box.border_title = _t("♫ Music provider")
        with box:
            yield Static(_t("Where spt-tui searches, keeps your library and plays. Switching is "
                         "instant and keeps each provider's library."), id="provider_picker_sub")
            warn = env_warning_text()
            if warn:
                yield Static("▲ " + rich_escape(warn), id="provider_picker_env")
            opts = build_provider_options(self._current, self._statuses)
            if self._offer_import:
                from .spotify_import_view import PICKER_IMPORT_ID
                opts += [None, Option(_t("[$accent]⇪[/] [b]Import from Spotify…[/b]  [$text-muted]copy your "
                                      "Spotify playlists, likes, albums and artists into this "
                                      "provider's local library (read-only on Spotify)[/]"),
                                      id=PICKER_IMPORT_ID)]
            yield OptionList(*opts, id="provider_options")
            yield Static(_t("↑↓ choose  ·  Enter apply  ·  Esc close"), id="provider_picker_hint")

    def on_mount(self) -> None:
        ol = self.query_one("#provider_options", OptionList)
        ids = [ol.get_option_at_index(i).id for i in range(ol.option_count)]
        if self._current in ids:
            ol.highlighted = ids.index(self._current)
        ol.focus()

    def on_option_list_option_selected(self, event: OptionList.OptionSelected) -> None:
        event.stop()
        self.dismiss(event.option.id)

    def action_cancel(self) -> None:
        self.dismiss(None)


class ProviderSwitchMixin:
    # ------------------------------------------------------------------ #
    # Picker
    # ------------------------------------------------------------------ #
    def _current_provider_name(self) -> Optional[str]:
        name = getattr(getattr(self, "spotify", None), "name", None)
        return name if isinstance(name, str) else None

    def action_choose_provider(self) -> None:
        """Open the provider picker (statuses are probed off the UI thread:
        the Subsonic check may ask the keyring)."""
        if getattr(self, "_picker_opening", False) or isinstance(self.screen, ProviderPickerScreen):
            return
        self._picker_opening = True

        def worker():
            try:
                statuses = provider_statuses()
            except Exception:
                logger.exception("provider statuses failed")
                statuses = [{"name": n, "usable": True, "issues": []} for n in providers.PROVIDER_NAMES]

            def show():
                self._picker_opening = False
                try:
                    self.push_screen(ProviderPickerScreen(self._current_provider_name(), statuses,
                                                          offer_import=self._spotify_import_visible()),
                                     self._on_provider_picked)
                except Exception:
                    logger.exception("could not open the provider picker")
            try:
                self.call_from_thread(show)
            except Exception:
                self._picker_opening = False
        threading.Thread(target=worker, daemon=True).start()

    def _on_provider_picked(self, name: Optional[str]) -> None:
        from .spotify_import_view import PICKER_IMPORT_ID
        if name == PICKER_IMPORT_ID:
            self.action_import_spotify_menu()
        elif name:
            self.switch_provider(name)

    def on_option_list_option_selected(self, event: OptionList.OptionSelected) -> None:
        if event.option_list is getattr(self, "appearance_select", None):
            event.stop()
            on = event.option.id == "transparent"
            self._save_plain_flag("transparent_background", on)
            self._apply_transparency(on)
            self._notify(_t("[b]Background: {}[/b]", ('transparent' if on else 'opaque')))
            return
        if event.option_list is getattr(self, "ytdlp_select", None):
            event.stop()
            if event.option.id == "update":
                from ..privacy import consent

                def go() -> None:
                    self._notify(_t("[b]yt-dlp:[/b] updating…"))
                    threading.Thread(target=self._ytdlp_update_worker, daemon=True).start()
                # Fetching third-party tools: only for someone who turned YouTube Music on.
                self._with_consent(consent.YTMUSIC, go)
            else:
                threading.Thread(target=self._ytdlp_refresh_status, args=(True,), daemon=True).start()
            return
        if event.option_list is getattr(self, "spicy_select", None):
            event.stop()
            on = event.option.id == "on"
            self._save_plain_flag("spicy_lyrics", on)
            self._notify(_t("[b]Spicy Lyrics:[/b] {}", _t('on (used when a key is found)') if on else _t('off, LRCLIB only')))
            return
        if event.option_list is getattr(self, "visualizer_mode_select", None):
            event.stop()
            mirrored = event.option.id == "mirrored"
            self._save_plain_flag("visualizer_mode", "mirrored" if mirrored else "bars")
            self._apply_visualizer_mode(mirrored)
            self._notify(_t("[b]Visualizer default:[/b] {}", 'mirrored' if mirrored else 'bars'))
            return
        if event.option_list is getattr(self, "navidrome_suffix_select", None):
            event.stop()
            from ..navidrome.navidrome_import import SUFFIX_KEY
            on = event.option.id == "suffix"
            self._save_plain_flag(SUFFIX_KEY, on)
            self._notify(_t("[b]Same-name playlists:[/b] {}", _t("numbered « (2)», « (3)»…") if on else _t("same name")))
            return
        if event.option_list is getattr(self, "color_source_select", None):
            event.stop()
            self._set_color_source(event.option.id)
            return
        if event.option_list in (getattr(self, "import_progressive_select", None),
                                 getattr(self, "view_refresh_select", None)):
            event.stop()
            from .. import config as _cfg
            from ..navidrome.navidrome_import import PROGRESSIVE_KEY
            from .live_refresh import REFRESH_KEY
            prog = event.option_list is getattr(self, "import_progressive_select", None)
            try:
                n = max(0, int(str(event.option.id or "")[1:]))
            except ValueError:
                n = 50 if prog else 60
            if not isinstance(_cfg.LOCAL_CFG, dict):
                _cfg.LOCAL_CFG = {}
            _cfg.LOCAL_CFG[PROGRESSIVE_KEY if prog else REFRESH_KEY] = n
            self._persist_local_cfg()
            if prog:
                self._notify(_t("[b]Playlists while importing:[/b] {}",
                                _t("only at the end") if n == 0 else _t("every {} songs", n)))
            else:
                self._notify(_t("[b]Refresh during jobs:[/b] {}", _t("off") if n == 0 else _t("every {} s", n)))
            return
        if event.option_list is getattr(self, "import_parallel_select", None):
            event.stop()
            from ..navidrome.navidrome_import import PARALLEL_KEY, PARALLEL_MAX
            try:
                n = max(1, min(PARALLEL_MAX, int(str(event.option.id or "p2")[1:])))
            except ValueError:
                n = 2
            from .. import config as _cfg
            if not isinstance(_cfg.LOCAL_CFG, dict):
                _cfg.LOCAL_CFG = {}
            _cfg.LOCAL_CFG[PARALLEL_KEY] = n
            self._persist_local_cfg()
            self._notify(_t("[b]Downloads at once (import):[/b] {}", n))
            return
        if event.option_list is getattr(self, "header_select", None):
            event.stop()
            on = event.option.id == "show"
            self._save_plain_flag("show_header", on)
            self._apply_title_bar(on)
            return
        if event.option_list is getattr(self, "mini_cover_select", None):
            event.stop()
            on = event.option.id == "show"
            self._save_plain_flag("mini_cover", on)
            self._apply_mini_cover(on)
            if on and not self._images_allowed(quiet=True):
                # Remembered for a terminal with images; here it stays hidden (terminal_caps).
                from ..system import terminal_caps
                self._notify(_t("[b]Small cover:[/b] saved, but it stays hidden here.") + " "
                             + terminal_caps.blocked_notice(), warn=True, seconds=9.0)
            return
        if event.option_list is getattr(self, "images_select", None):
            event.stop()
            from ..system import terminal_caps
            mode = event.option.id if event.option.id in terminal_caps.MODES else "auto"
            self._save_plain_flag(terminal_caps.CFG_KEY, mode)
            self._apply_images_mode()
            img = terminal_caps.caps()
            self._notify(_t("[b]Images:[/b] {} · {}", _t({"auto": "auto", "on": "always", "off": "never"}[mode]),
                            _t("on") if img.supported else _t("off")),
                         warn=not img.supported and mode != "off")
            return
        if event.option_list is getattr(self, "hints_select", None):
            event.stop()
            on = event.option.id == "show"
            self._save_plain_flag("show_key_hints", on)
            self._apply_key_hints(on)
            return
        if event.option_list is getattr(self, "accent_select", None):
            event.stop()
            self._set_accent(event.option.id)
            return
        # The provider list embedded in Settings.
        if event.option_list is getattr(self, "provider_select", None):
            event.stop()
            self.switch_provider(event.option.id)

    # ------------------------------------------------------------------ #
    # Live switch
    # ------------------------------------------------------------------ #
    def switch_provider(self, name: str) -> None:
        """Swap the active provider at runtime (worker thread + UI-thread
        install). Picking the active provider reloads it (e.g. after editing
        the Subsonic server settings)."""
        canon = providers.normalize_provider_name(name)
        if not canon:
            self._notify(_t("[b]Unknown provider:[/b] {}", rich_escape(str(name))), warn=True)
            return
        if getattr(self, "_switching_provider", False):
            self._notify(_t("[b]A provider switch is already in progress.[/b]"), warn=True)
            return
        from ..privacy import consent
        if canon == "spotify" and not consent.accepted(consent.SPOTIFY_TERMS):
            ask = getattr(self, "_with_consent", None)
            if callable(ask):
                ask(consent.SPOTIFY_TERMS, lambda: self.switch_provider(name))
                return
        if canon == "ytmusic" and not consent.accepted(consent.YTMUSIC):
            # A third-party tool: the notice first; the switch runs only after «I accept».
            ask = getattr(self, "_with_consent", None)
            if callable(ask):
                ask(consent.YTMUSIC, lambda: self.switch_provider(name))
            return
        # A Spotify import does NOT block the switch either: it keeps working on the provider it
        # started with, and that provider is closed when the import ends (_close_after_import).
        # A Send to Navidrome job does NOT block the switch: it runs on its own
        # YouTube Music / Local files instances (app/upload.py), never on the
        # provider closed below.
        self._switching_provider = True
        self._note_change_started("provider")
        self._notify(_t("[b]Switching to {}…[/b]", rich_escape(canon)), sticky=True)
        threading.Thread(target=self._switch_provider_worker, args=(canon,), daemon=True).start()

    _deferred_lock = threading.Lock()

    def _close_after_import(self, prov) -> None:
        """Close ``prov`` when the running Spotify import ends (the import worker calls
        ``_run_deferred_closes``). If the import ended in the meantime (the switch checked
        ``_import_running`` just before the import's own last step), close it now: it was
        left open for good (its mpv / librespot running)."""
        with self._deferred_lock:
            self.__dict__.setdefault("_deferred_closes", []).append(prov)
        if not getattr(self, "_import_running", False):
            self._run_deferred_closes()

    def _run_deferred_closes(self) -> None:
        with self._deferred_lock:
            pending, self._deferred_closes = list(self.__dict__.get("_deferred_closes") or []), []
        for prov in pending:
            if prov is getattr(self, "spotify", None):
                continue                # switched back to it meanwhile: it is in use
            try:
                self._close_provider_resources(prov)
            except Exception:
                logger.exception("closing a provider after the import failed")

    def _ui(self, fn, *args, **kw):
        """Run on the UI thread and return its result (re-raising its error)."""
        return self.call_from_thread(fn, *args, **kw)

    def _switch_provider_worker(self, canon: str) -> None:
        old = getattr(self, "spotify", None)
        old_name = self._current_provider_name()
        rv = getattr(self, "_right_view", None)
        try:
            # 1) Create the new provider first: if it cannot start, nothing has
            #    been touched and the current one simply stays.
            try:
                # Bounded: a keyring / network call that never answers used to leave
                # "Switching to…" on screen for ever with the switch flag stuck on.
                from ..privacy.secret_store import _with_timeout
                new = _with_timeout(lambda: providers.create_named(canon), 30.0)
            except TimeoutError:
                logger.warning("provider switch to %s timed out while creating it", canon)
                self._ui(self._notify,
                         _t("[b]Could not switch to {}:[/b] it did not answer in 30 s (a locked keyring or an "
                            "unreachable server). Staying on {}.", rich_escape(canon), rich_escape(str(old_name))), warn=True, seconds=12.0)
                return
            except Exception as exc:
                logger.warning("provider switch to %s refused: %s", canon, exc)
                self._ui(self._notify,
                         _t("[b]Could not switch to {}:[/b] {} Staying on {}.", rich_escape(canon), rich_escape(str(exc)), rich_escape(str(old_name))), warn=True, seconds=10.0)
                return
            # 2) Stop what the old provider is playing (a Spotify device keeps
            #    playing otherwise), then release it (mpv, sockets, librespot).
            self._session_save(force=True, prov=old)
            pause_warning = self._pause_outgoing(old)
            # The old player goes now: a close deferred by an import must not find the new one.
            self._stop_local_player(old)
            if getattr(self, "_import_running", False) and old is not None:
                self._close_after_import(old)       # the import still uses it
            else:
                self._close_provider_resources(old)
            # 3) Install it, reset state and reload the view.
            try:
                self._ui(self._install_provider, new, rv)
            except Exception as exc:
                logger.exception("installing provider %s failed; rolling back", canon)
                # Also the librespot the half-installed provider may have started:
                # the rollback install replaces self.local_player and that one was
                # left running, orphaned (D-7).
                self._close_provider_resources(new)
                restored = None
                if old_name:
                    try:
                        restored = providers.create_named(old_name)
                    except Exception:
                        logger.exception("re-creating %s for the rollback failed", old_name)
                if restored is None:
                    restored = old
                try:
                    self._ui(self._install_provider, restored, rv)
                except Exception:
                    logger.exception("rollback install failed")
                    self.spotify = restored
                self._ui(self._notify,
                         _t("[b]Switch to {} failed:[/b] {} Restored {}.", rich_escape(canon), rich_escape(str(exc)), rich_escape(str(old_name))), warn=True, seconds=10.0)
                return
            # 4) Persist (unless SPT_PROVIDER forces the startup choice).
            label = _t(getattr(new, "display_name", canon))
            if providers.env_override():
                msg = (_t("[b]Provider: {}[/b] (this session only: SPT_PROVIDER is set, so the choice is not saved)", rich_escape(label)))
            else:
                if providers.save_provider_choice(canon):
                    msg = _t("[b]Provider: {}[/b] (saved)", rich_escape(label))
                else:
                    msg = _t("[b]Provider: {}[/b] (this session only: the settings file could not be written)",
                             rich_escape(label))
            if pause_warning:
                msg += f" — {pause_warning}"
            self._ui(self._notify, msg, warn=bool(pause_warning),
                     seconds=10.0 if pause_warning else 6.0)
        except Exception:
            logger.exception("provider switch failed")
        finally:
            self._switching_provider = False
            # A song from unified search waits for THIS switch only: if it did not
            # end on that provider (refused, timed out, rolled back), forget it, or a
            # later manual switch would play it out of the blue.
            want = getattr(self, "_unified_pending_play", None)
            if want and self._current_provider_name() != want.get("provider"):
                self._unified_pending_play = None

    def _pause_outgoing(self, prov) -> Optional[str]:
        """Pause the outgoing provider if it is playing. mpv is stopped by
        close() anyway; a remote Spotify device needs an explicit pause, which
        a Free account (or a vanished device) cannot do: then say so."""
        try:
            pb = prov.get_playback() or {}
        except Exception:
            logger.exception("get_playback of the outgoing provider failed")
            pb = {}
        if not pb.get("is_playing"):
            return None
        caps = getattr(prov, "capabilities", None)
        can = bool(getattr(caps, "can_control_playback", True)) if caps is not None else True
        ok = False
        if can:
            try:
                ok = prov.pause() is not False
            except Exception:
                logger.exception("pausing the outgoing provider failed")
                ok = False
        if ok:
            return None
        # Returned, not shown: it is appended to the final "Provider: …"
        # message, which would otherwise overwrite it a moment later.
        label = _t(getattr(prov, "display_name", "the previous provider"))
        return (_t("[b]could not pause {}[/b]: it may still be playing on its device", rich_escape(str(label))))

    def _stop_local_player(self, prov) -> None:
        """Stop and forget the local player if it plays for ``prov``."""
        lp = getattr(self, "local_player", None)
        if lp is not None and getattr(lp, "_spotify", prov) is prov:
            try:
                lp.stop()
            except Exception:
                logger.exception("stopping librespot during provider switch failed")
            self.local_player = None

    def _close_provider_resources(self, prov) -> None:
        self._stop_local_player(prov)
        close = getattr(prov, "close", None)
        if callable(close):
            try:
                close()
            except Exception:
                logger.exception("closing the previous provider failed")

    def _reset_provider_state(self) -> None:
        """Forget everything that belongs to the previous provider."""
        self.playlists_cache = []
        # The list painted next comes from the NEW provider's disk cache: not fresh,
        # so the first menu visit loads it for real (_load_playlists_if_stale).
        self._playlists_loaded_mono = 0.0
        self._playlist_cache = {}
        self._lib_cache = {}
        self._local_queue = []
        self._play_context = None
        # A Spotify queue edit still waiting to be applied belongs to the old
        # provider: its timer must not rebuild it on the new one.
        timer = getattr(self, "_spq_timer", None)
        if timer is not None:
            timer.stop()
            self._spq_timer = None
            self._spq_items = None
            self._spq_editing = False
        # Invalidate in-flight playlist loads of the old provider.
        self._bump_playlists_gen()
        self._sync_seq = int(getattr(self, "_sync_seq", 0)) + 1
        self._bar_last_track = None
        self._pb_last_seen = None
        self._now_internal_track_id = None
        self._now_internal_pos_ms = 0
        self._now_internal_dur_ms = 0
        self._now_internal_is_playing = False
        self._now_shuffle = False
        self._now_repeat_state = "off"
        self.repeat_idx = 0
        self._last_played = None
        self._lyrics_track_id = None
        # Poll / hold state of the old provider (D-6): a backoff of a provider
        # that was down kept the new one unpolled for up to 30 s, and its
        # "offline" flag made a spurious "Back online" appear.
        self._sync_skip_until = 0.0
        self._sync_offline = False
        self._pb_empty_since = None
        self._pb_uncertain = False
        self._mode_hold_until = 0.0
        self._volume_hold_until = 0.0
        for attr in ("_pending_container_add",
                     "_pending_remove_track"):
            setattr(self, attr, None)
        try:
            self._leave_lyrics_mode()
        except Exception:
            logger.debug("_reset_provider_state: ignored exception", exc_info=True)
        try:
            self.pl_list.clear()
        except Exception:
            logger.debug("_reset_provider_state: ignored exception", exc_info=True)

    def _install_provider(self, prov, rv=None) -> None:
        """UI thread: make ``prov`` active and reload. Raises on failure (the
        worker then rolls back)."""
        self.spotify = prov
        self._provider_notice = None
        self._provider_status_message = None
        self._reset_provider_state()
        if self._cap("supports_local_player"):
            try:
                self.local_player = make_local_player(
                    prov, open_url=getattr(self, "_open_url_in_browser", None),
                    on_event=getattr(self, "_local_player_event", None))
                self._start_local_player()
            except Exception:
                logger.exception("LocalPlayer init after switch failed")
                self.local_player = None
        name = getattr(prov, "display_name", None)
        self.sub_title = _t(name) if isinstance(name, str) and name != "Spotify" else ""
        self._refresh_library_items()
        self._session_last_key = "unset"
        self._session_restore()
        try:
            self._update_now_bar()   # repaint "Now Playing: —" right away
        except Exception:
            logger.exception("now-bar repaint after switch failed")
        self._reload_after_switch(rv)
        self._start_provider_checks()

    # Library views that make sense to reopen on any provider that has them.
    _RELOADABLE = {
        "liked": ("_open_liked_table", "can_browse_library"),
        "recent": ("_open_recently_table", "can_browse_library"),
        "albums": ("_open_saved_albums", "can_browse_library"),
        "artists": ("_open_saved_artists", "can_follow_artists"),
        "podcasts": ("_open_saved_podcasts", "can_podcasts"),
        "episodes": ("_open_saved_episodes", "can_podcasts"),
    }

    def _reload_after_switch(self, rv) -> None:
        kind = rv[0] if rv else None
        # The unified search may hold its own instance of the new provider: drop it
        # (one mpv / one client per provider).
        cache = getattr(self, "_unified_cache", None) or {}
        stale = cache.pop(getattr(self.spotify, "name", None), None)
        if stale is not None:
            try:
                stale.close()
            except Exception:
                logger.debug("closing the search copy of the provider failed", exc_info=True)
        if getattr(self, "_unified_pending_play", None):
            self._unified_after_switch()
            rv = None
            kind = None
        # Back to the menu: clears the right panel, stops view timers and starts
        # the playlist load from the new provider.
        try:
            self.paint_playlists_from_disk()
        except Exception:
            logger.exception("paint_playlists_from_disk after switch failed")
        self._menu_after_change("provider")
        if self._now_sync_interval is None and self.spotify.has_cached_token():
            try:
                self._now_sync_interval = self.set_interval(1.5, self._sync_playback, pause=False)
                self._now_tick_interval = self.set_interval(0.5, self._update_now_bar, pause=False)
                self._defer_now = False
            except Exception:
                logger.exception("could not start the now-playing timers after switch")
        if not self.spotify.has_cached_token():
            self._open_spotify_setup()
            return
        # Reload the view the user was looking at, where it exists for the new
        # provider. Item views (a playlist, album...) belong to the old one.
        # A failing view must not roll back a switch that worked (D-7).
        try:
            if kind == "search" and len(rv) > 1 and rv[1]:
                self._dispatch_search(rv[1])
            elif kind in self._RELOADABLE:
                opener, cap = self._RELOADABLE[kind]
                if self._cap(cap):
                    getattr(self, opener)()
        except Exception:
            logger.exception("re-opening the %s view after the switch failed", kind)
