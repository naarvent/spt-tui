"""Settings screen contents: action_prompt_settings, the widgets of each Settings page and the Settings option-list handler."""

from __future__ import annotations

import os
import threading
from textual.widgets import Input, Static, OptionList
from ..ui.keymap import esc as rich_escape  # Textual-safe: escapes every "[" (A5/C5)
from .. import config
from ..config import logger
from ..i18n import t, translate_widget
from .form_lists import FormOptionList
from .settings_view import section
from ..i18n import t as _t


class SettingsFieldsMixin:
    """Builds the Settings pages and handles their option lists (part of LibraryMixin)."""

    def action_prompt_settings(self) -> None:
        """Settings: a category list and one page of fields per category
        (settings_view.py). Enter on a field saves it and stays; Esc goes back
        to the categories, then to the menu."""
        try:
            from textual.widgets.option_list import Option
            # §4.15: floating card (app/settings_float.py) leaves the view under it alone.
            floating = self._settings_floating()
            right = None
            if not floating:
                self._new_view_token('settings', '')
                right = self._clear_right()
            cfg = config.LOCAL_CFG if isinstance(config.LOCAL_CFG, dict) else {}

            # --- Current values ---
            def num(key, default):
                # A hand-edited "5s" used to raise here and Settings never opened (A12).
                try:
                    return int(cfg.get(key) or default)
                except (TypeError, ValueError, OverflowError):  # 1e999 in the JSON (F3E-11)
                    return default
            cur_vol_down = num('seek_volume_down', 5)
            cur_vol_up = num('seek_volume_up', 5)
            cur_track = num('seek_seconds_track', 5)
            cur_episode = num('seek_seconds_episode', 15)
            cur_cache_bytes = num('lyrics_cache_max_bytes', config.LYRICS_CACHE_DEFAULT_BYTES)
            cur_cache_h = config.format_size(cur_cache_bytes)
            gapless = cfg.get('gapless', True) is not False
            normalize_mode = str(cfg.get('normalize') or 'off').lower()
            resume_session = cfg.get('resume_session', True) is not False
            scrobble_on = cfg.get('scrobble', True) is not False

            # --- Input widgets (no ids to avoid DuplicateIds on re-open) ---
            self.seek_vol_down_input = Input(placeholder=str(cur_vol_down))
            self.seek_vol_up_input = Input(placeholder=str(cur_vol_up))
            self.seek_track_input = Input(placeholder=str(cur_track))
            self.seek_episode_input = Input(placeholder=str(cur_episode))
            self.lyrics_cache_input = Input(placeholder=cur_cache_h)

            # --- OptionList widgets for boolean/enum settings ---
            self.gapless_select = FormOptionList(
                Option('On (gapless playback)', id='on'),
                Option('Off', id='off'),
                classes='settings-provider-select')
            self.gapless_select.highlighted = 0 if gapless else 1

            self.normalize_select = FormOptionList(
                Option('Off', id='off'),
                Option('Track (per-track ReplayGain)', id='track'),
                Option('Album (album ReplayGain)', id='album'),
                Option('Dynamic (on-the-fly, for streams)', id='dynamic'),
                classes='settings-provider-select')
            self.crossfade_input = Input(placeholder=str(self._crossfade_current()))
            self.normalize_select.highlighted = ['off', 'track', 'album', 'dynamic'].index(normalize_mode) if normalize_mode in ('off', 'track', 'album', 'dynamic') else 0

            self.resume_select = FormOptionList(
                Option('On (resume queue and position)', id='on'),
                Option('Off', id='off'),
                classes='settings-provider-select')
            self.resume_select.highlighted = 0 if resume_session else 1

            self.auto_radio_select = FormOptionList(
                Option('Keep playing: a radio from the last song (default)', id='on'),
                Option('Stop', id='off'),
                classes='settings-provider-select')
            self.auto_radio_select.highlighted = 0 if self._auto_radio_enabled() else 1

            self.mpris_select = FormOptionList(
                Option('On (default)', id='on'),
                Option('Off', id='off'),
                classes='settings-provider-select')
            self.mpris_select.highlighted = 0 if self._mpris_enabled() else 1

            self.scrobble_select = FormOptionList(
                Option('On (scrobble to ListenBrainz)', id='on'),
                Option('Off', id='off'),
                classes='settings-provider-select')
            self.scrobble_select.highlighted = 0 if scrobble_on else 1

            # Scrobble token (keyring)
            self.scrobble_token_status = Static('Token: checking…', classes='settings-help settings-help-wide')
            self.scrobble_token_input = Input(placeholder='paste ListenBrainz token (empty = keep)', password=True)

            # Keys (link to key editor)
            self.keys_select = FormOptionList(
                Option('Open key editor', id='open_keys'),
                classes='settings-provider-select')

            # --- Build form sections ---
            parts = [
                # Playback steps
                section('Playback steps'),
                *self._settings_field('Volume step down', self.seek_vol_down_input,
                                      f'Percent per "-" press. Current: {cur_vol_down}%'),
                *self._settings_field('Volume step up', self.seek_vol_up_input,
                                      f'Percent per "+" press. Current: {cur_vol_up}%'),
                *self._settings_field('Track seek', self.seek_track_input,
                                      f'Seconds per Ctrl+←/→ on a song. Current: {cur_track}s'),
                *self._settings_field('Episode seek', self.seek_episode_input,
                                      f'Seconds per Ctrl+←/→ on a podcast episode. Current: {cur_episode}s'),

                # Audio
                section('Audio'),
                Static('Gapless playback keeps the audio device open between tracks; normalization evens out volume.',
                       classes='settings-help settings-help-wide'),
                self.gapless_select,
                Static('Normalization mode. Track/Album use ReplayGain tags; Dynamic works on streams without tags (YouTube).',
                       classes='settings-help settings-help-wide'),
                self.normalize_select,
                *self._settings_field('Crossfade', self.crossfade_input,
                                      f'Seconds the end of a song overlaps the next one, 0-12 (0 = off, '
                                      f'the default). Recommended: 4-8. Providers that play through mpv '
                                      f'(YouTube Music, Subsonic, Jellyfin, local files); Spotify has its own in the '
                                      f'Spotify app. Current: {self._crossfade_current()} s.'),

                # Session resume
                section('Session'),
                Static('Resume the last queue, track and position on startup (providers using mpv).',
                       classes='settings-help settings-help-wide'),
                self.resume_select,
                Static('When the queue ends: keep playing songs like the last one (a radio, as Spotify does), '
                       'or stop. Spotify\'s own Autoplay, if it is on in the Spotify app, takes over first.',
                       classes='settings-help settings-help-wide'),
                self.auto_radio_select,

                section('Media keys (MPRIS)'),
                Static('Shows the app to the system as a media player. Linux: the keyboard\'s media keys, playerctl '
                       '(player name spt_tui), waybar and other widgets see what plays and control it. Windows: the '
                       'media keys, the media box next to the volume one and the lock screen. macOS: the media keys, Control '
                       'Center\'s Now Playing and the lock screen (PyObjC, installed with the app). '
                       'If the Spotify desktop app is open too, you may see both players.',
                       classes='settings-help settings-help-wide'),
                self.mpris_select,

                # Scrobbling
                section('Scrobbling (ListenBrainz)'),
                Static('Send listens to ListenBrainz. Token is stored in the system keyring (never in config).',
                       classes='settings-help settings-help-wide'),
                self.scrobble_select,
                self.scrobble_token_status,
                *self._settings_field('ListenBrainz token', self.scrobble_token_input,
                                      'Get your token at https://listenbrainz.org/profile/ → API token. '
                                      'Stored in the keyring (no keyring: export SPT_LISTENBRAINZ_TOKEN).'),

                # Lyrics
                section('Lyrics'),
                *self._settings_field('Lyrics cache size', self.lyrics_cache_input,
                                      f'With a unit: "200 MB", "1 GB" (1 MB – 8 GB). Current: {cur_cache_h}.'),

                # Keys (link to key editor)
                section('Keybindings'),
                Static('Every key of the app can be changed: pick an action, press Enter, then the new key. '
                       'Clashes are refused, Backspace restores the default. Help (?) always shows the keys in use.',
                       classes='settings-help settings-help-wide'),
                self.keys_select,

                # Other sections (existing)
            ]
            parts += self._audio_extra_settings_widgets()
            parts += self._lastfm_settings_widgets()
            parts += self._history_settings_widgets()
            parts += self._spicy_settings_widgets()
            parts += self._visualizer_settings_widgets()
            parts += self._offline_settings_widgets()
            parts += self._ytdlp_settings_widgets()
            parts += self._upload_settings_widgets()
            parts += self._playlist_files_settings_widgets()
            parts += self._appearance_settings_widgets()
            parts += self._language_settings_widgets()
            parts += self._provider_settings_widgets()
            parts += self._spotify_account_settings_widgets()
            parts += self._spotify_sync_settings_widgets()
            parts += self._local_files_settings_widgets()
            parts += self._updates_settings_widgets()
            parts += self._privacy_settings_widgets()
            parts += self._third_party_settings_widgets()
            # One page per category, with the category list on the left
            # (spt_tui/app/settings_view.py).
            if floating:                                   # §4.15
                self._open_settings_float(parts)
            else:
                self._mount_settings_shell(right, parts)
                self.level = self.LVL_VIEW

            # Start async token check
            threading.Thread(target=self._scrobble_probe_token, daemon=True).start()
            return
        except Exception:
            logger.exception('action_prompt_settings failed')

    def on_option_list_option_selected(self, event: OptionList.OptionSelected) -> None:
        """Handle OptionList selections in Settings."""
        event.stop()
        opt_list = event.option_list
        opt_id = event.option.id

        # Key editor opener
        if opt_list is getattr(self, 'keys_select', None) and opt_id == 'open_keys':
            self.action_edit_keys()
            return

        # Audio: gapless
        if opt_list is getattr(self, 'gapless_select', None):
            self._save_plain_flag('gapless', opt_id == 'on')
            self._notify(f"[b]Gapless playback:[/b] {'on' if opt_id == 'on' else 'off'}")
            # Apply to running mpv
            if hasattr(self.spotify, 'apply_audio_settings'):
                try:
                    self.spotify.apply_audio_settings()
                except Exception:
                    logger.debug("on_option_list_option_selected: ignored exception", exc_info=True)
            return

        # Audio: normalize
        if opt_list is getattr(self, 'normalize_select', None):
            self._save_plain_setting('normalize', opt_id)
            self._notify(f"[b]Normalization:[/b] {opt_id}")
            if hasattr(self.spotify, 'apply_audio_settings'):
                try:
                    self.spotify.apply_audio_settings()
                except Exception:
                    logger.debug("on_option_list_option_selected: ignored exception", exc_info=True)
            return

        # Session resume
        if opt_list is getattr(self, 'resume_select', None):
            self._save_plain_flag('resume_session', opt_id == 'on')
            self._notify(f"[b]Resume session:[/b] {'on' if opt_id == 'on' else 'off'}")
            return

        if opt_list is getattr(self, 'mpris_select', None):
            self._save_plain_flag('mpris', opt_id == 'on')
            if opt_id == 'on':
                self._mpris_start()
                ok = getattr(self, '_mpris', None) is not None
                self._notify(_t("[b]Media keys:[/b] on") if ok else
                             _t("[b]Media keys:[/b] could not start (see the log)"), warn=not ok)
            else:
                self._mpris_stop()
                self._notify(_t("[b]Media keys:[/b] off"))
            return

        if opt_list is getattr(self, 'auto_radio_select', None):
            self._save_plain_flag('auto_radio', opt_id == 'on')
            self._notify(_t("[b]When the queue ends:[/b] {}",
                            _t("radio from the last song") if opt_id == 'on' else _t("stop")))
            return

        # Scrobbling
        if opt_list is getattr(self, 'scrobble_select', None):
            self._save_plain_flag('scrobble', opt_id == 'on')
            self._notify(f"[b]Scrobbling:[/b] {'on' if opt_id == 'on' else 'off'}")
            return

        # The rest of the Settings lists (Spicy Lyrics, visualizer, yt-dlp, appearance, accent,
        # hints, header, provider) are handled in ProviderSwitchMixin; the event still reaches it
        # after this handler, so repeating them here would run each action twice.

    def _scrobble_probe_token(self) -> None:
        """Check for ListenBrainz token and update status."""
        from ..integrations import scrobble as sc
        token, where = sc.resolve_token()
        if token:
            # Through the catalogue: the f-strings never matched it (F3E-20).
            text = _t("Token: found ({}).", _t('environment ') + sc.TOKEN_ENV if where == 'env' else _t('keyring'))
        else:
            text = _t("Token: not found. Get yours at https://listenbrainz.org/profile/ → API token")
        try:
            self.call_from_thread(self._set_scrobble_token_status, text)
        except Exception:
            logger.debug("_scrobble_probe_token: ignored exception", exc_info=True)

    def _set_scrobble_token_status(self, text: str) -> None:
        w = getattr(self, 'scrobble_token_status', None)
        if w is not None:              # also before it is mounted (a fast probe)
            w.update(rich_escape(text))

    def _spicy_settings_widgets(self) -> list:
        """Lyrics source with word-by-word times (Spicy Lyrics API). On by default; it only does
        something when the user has their own key (keyring or SPT_SPICY_LYRICS_KEY, never the JSON).
        The key is looked up off the UI thread; only whether it exists is shown, never its value."""
        from textual.widgets.option_list import Option
        from ..lyrics import spicy_lyrics as sl
        on = sl.enabled_in(config.LOCAL_CFG)
        self.spicy_select = FormOptionList(
            Option('Use Spicy Lyrics (word-by-word) when a key is found', id='on'),
            Option('Off · LRCLIB only', id='off'),
            classes='settings-provider-select')
        self.spicy_select.highlighted = 0 if on else 1
        self.spicy_key_status = Static('Key: checking…', classes='settings-help settings-help-wide')
        self.spicy_key_input = Input(placeholder='paste your key and press Enter (empty = keep)', password=True)

        def probe():
            key, where = sl.resolve_key()
            if key:
                text = f"Key: found ({_t('environment ') + sl.KEY_ENV if where == 'env' else _t('keyring')})."
            else:
                text = _t("Key: not found. ") + sl.key_hint()
            try:
                self.call_from_thread(self._set_spicy_key_status, text)
            except Exception:
                logger.debug("probe: ignored exception", exc_info=True)
        threading.Thread(target=probe, daemon=True).start()
        return [section('Word-by-word lyrics (Spicy Lyrics)'),
                Static('Word-by-word lyrics source (Spicy Lyrics API; needs your own free key). '
                       'Order: your files > Spicy Lyrics > LRCLIB. Pick one and press Enter.',
                       classes='settings-help settings-help-wide'),
                self.spicy_select, self.spicy_key_status,
                *self._settings_field('API key', self.spicy_key_input,
                                      'Stored in the system keyring, never in spt_config.json '
                                      '(no keyring: export SPT_SPICY_LYRICS_KEY). Free key: developers.spicylyrics.org')]

    def _set_spicy_key_status(self, text: str) -> None:
        w = getattr(self, 'spicy_key_status', None)
        if w is not None:
            # Also before it is mounted: a fast probe (no keyring) used to finish
            # first, its answer was dropped and the line stayed "checking…".
            w.update(rich_escape(text))

    def _visualizer_settings_widgets(self) -> list:
        """Visualizer: frame rate of the bars (`visualizer_fps`, 10-500 or 0 = no limit, default 30)."""
        from ..ui import visualizer as viz
        cur = self._vis_fps()
        self.visualizer_fps_input = Input(placeholder=f'{cur}')
        from textual.widgets.option_list import Option
        self.visualizer_mode_select = FormOptionList(
            Option('Mirrored · bass in the middle (default)', id='mirrored'),
            Option('Bars · plain bars', id='bars'),
            classes='settings-provider-select')
        self.visualizer_mode_select.highlighted = 0 if self._vis_default_mirror() else 1
        return [section('Visualizer'),
                *self._settings_field('Visualizer FPS', self.visualizer_fps_input,
                                      f'Frames per second of the bars, {viz.MIN_FPS}-{viz.MAX_FPS}, or 0 for no limit '
                                      f'(default {viz.DEFAULT_FPS}). Lower uses less CPU. Current: {cur or t("no limit")}. '
                                      'Enter saves and applies it.'),
                Static('Default visualizer mode when you press v. Shift+M still switches it while it is open. '
                       'Pick one and press Enter.', classes='settings-help settings-help-wide'),
                self.visualizer_mode_select]

    def _ytdlp_settings_widgets(self) -> list:
        """yt-dlp: installed vs latest version and an Update button. The versions are read off the
        UI thread (the CLI is run and PyPI asked, at most once a day)."""
        from textual.widgets.option_list import Option
        from ..youtube import ytdlp_update as yu
        inst = yu.detect_install()
        self.ytdlp_status = Static(f'Installed via: {rich_escape(inst.label)}. Versions: checking…',
                                   classes='settings-help settings-help-wide')
        self.ytdlp_select = FormOptionList(
            Option('Install or update yt-dlp and ytmusicapi now' if inst.kind == 'frozen'
                   else 'Install or update yt-dlp and yt-dlp-ejs now',
                   id='update'),
            Option('Check for a new version', id='check'),
            classes='settings-provider-select')
        threading.Thread(target=self._ytdlp_refresh_status, args=(False,), daemon=True).start()
        return [section('yt-dlp (YouTube Music playback and downloads)'),
                Static('YouTube changes often and yt-dlp is fixed upstream within days. Update it here; '
                       'it applies to the next track, no restart. Pick one and press Enter.',
                       classes='settings-help settings-help-wide'),
                self.ytdlp_select, self.ytdlp_status]

    def _ytdlp_refresh_status(self, force: bool) -> None:
        from ..youtube import ytdlp_update as yu
        inst = yu.detect_install()
        cur, latest = yu.installed_version(), yu.cached_latest(force=force)
        if cur is None:
            text = _t('yt-dlp is not installed.')
        elif latest and yu.is_newer(latest, cur):
            text = _t('Installed {}; {} is available (pick "Install or update…").', cur, latest)
        elif latest:
            text = _t('Installed {}: up to date.', cur)
        else:
            text = _t('Installed {} (could not check the latest version, offline?).', cur)
        if cur is not None:
            # The JavaScript runtime YouTube needs (spt_tui/youtube/ytdlp_opts.py): which one, or what is missing.
            from ..youtube import ytdlp_opts
            rt = ytdlp_opts.js_runtime()
            text += " " + (ytdlp_opts.missing_text() or _t('JavaScript runtime: {} (with yt-dlp-ejs).', rt))
        try:
            self.call_from_thread(self._set_ytdlp_status, _t("Installed via: {}. {}", inst.label, text))
        except Exception:
            logger.debug("_ytdlp_refresh_status: ignored exception", exc_info=True)

    def _set_ytdlp_status(self, text: str) -> None:
        w = getattr(self, 'ytdlp_status', None)
        if w is not None:              # also before it is mounted (a fast probe)
            w.update(rich_escape(text))

    def _ytdlp_update_worker(self) -> None:
        from ..youtube import ytdlp_update as yu
        res = yu.update()
        try:
            self.call_from_thread(self._notify, (_t('[b]yt-dlp:[/b] ') if res.ok else _t('[b]yt-dlp update failed:[/b] '))
                                  + rich_escape(res.message + (_t(" Now {}.", res.version) if res.ok and res.version else '')),
                                  warn=not res.ok)
        except Exception:
            logger.debug("_ytdlp_update_worker: ignored exception", exc_info=True)
        self._ytdlp_refresh_status(False)
        # The tools just arrived (the Windows app: yt-dlp and ytmusicapi in the data folder): a
        # YouTube Music provider that could not start without them is started again, no restart.
        prov = getattr(self, "spotify", None)
        if res.ok and getattr(prov, "name", "") == "ytmusic":
            why = getattr(prov, "unavailable_reason", None)
            try:
                missing = bool(why()) if callable(why) else False
            except Exception:
                missing = True
            if missing:
                try:
                    self.call_from_thread(self.switch_provider, "ytmusic")
                except Exception:
                    logger.debug("reloading YouTube Music after the install failed", exc_info=True)

    def _ytdlp_startup_check(self) -> None:
        """Tell the user once a day when a newer yt-dlp exists (only for providers that use it)."""
        from ..youtube import ytdlp_update as yu
        # SPT_YTDLP_CHECK=off: no daily GitHub request (the test runner sets it:
        # a new yt-dlp release turned this notice into a failing suite).
        if (os.getenv("SPT_YTDLP_CHECK") or "").strip().lower() in ("0", "off", "false", "no"):
            return
        cur, latest = yu.installed_version(), yu.cached_latest()
        if cur and latest and yu.is_newer(latest, cur):
            try:
                self.call_from_thread(self._notify, f'[b]yt-dlp {rich_escape(latest)} is available[/b] '
                                      f'(you have {rich_escape(cur)}). Settings > yt-dlp to update.', seconds=10)
            except Exception:
                logger.debug("_ytdlp_startup_check: ignored exception", exc_info=True)

    def _offline_settings_widgets(self) -> list:
        """Offline downloads: the size cap (only for providers that download)."""
        if not self._cap("can_download") or not hasattr(getattr(self, "spotify", None), "capabilities"):
            self.offline_cap_input = None
            return []
        from ..library import offline
        cur = config.format_size(offline.configured_limit())
        self.offline_cap_input = Input(placeholder=cur)
        where = ""
        try:
            st = getattr(self.spotify, "offline", None)
            if st is not None:
                where = _t(" Stored in {}.", st.root)
        except Exception:
            logger.debug("_offline_settings_widgets: ignored exception", exc_info=True)
        lo, hi = config.format_size(offline.OFFLINE_MIN_BYTES), config.format_size(offline.OFFLINE_MAX_BYTES_LIMIT)
        return [section('Offline downloads'),
                *self._settings_field('Offline space', self.offline_cap_input,
                                      f'With a unit: "500 MB", "1 GB" ({lo} – {hi}). Current: {cur}. '
                                      f'Older copies are deleted first when it is full.{where}')]

    def _upload_settings_widgets(self) -> list:
        """Upload to Navidrome (WebDAV): always shown (Settings shows everything); the upload
        itself (Library > Send to Navidrome / u) works with any active provider: it uses its own
        YouTube Music / Local files instances (app/upload.py)."""
        cfg = config.LOCAL_CFG if isinstance(config.LOCAL_CFG, dict) else {}
        cur_url, cur_user = cfg.get('webdav_url') or '', cfg.get('webdav_user') or ''
        self.webdav_url_input = Input(placeholder=cur_url or 'http://my-server:8080/music')
        self.webdav_user_input = Input(placeholder=cur_user or 'not set')
        self.webdav_password_input = Input(placeholder='leave empty to keep', password=True)
        from textual.widgets.option_list import Option
        from ..navidrome.navidrome_import import suffix_same_name_enabled
        self.navidrome_suffix_select = FormOptionList(
            Option('Same name, like the source (default)', id='same'),
            Option('Add « (2)», « (3)»… to the second one', id='suffix'),
            classes='settings-provider-select')
        self.navidrome_suffix_select.highlighted = 1 if suffix_same_name_enabled(cfg) else 0
        from ..navidrome.navidrome_import import parallel_downloads, PARALLEL_MAX
        self.import_parallel_select = FormOptionList(
            *[Option({1: 'One at a time', 2: '2 at once (default)', 3: '3 at once', 4: '4 at once'}[n], id=f'p{n}')
              for n in range(1, PARALLEL_MAX + 1)],
            classes='settings-provider-select')
        self.import_parallel_select.highlighted = parallel_downloads(cfg) - 1
        # §4.6: playlists filled while importing, and the open views refreshed while a job runs.
        from ..navidrome.navidrome_import import progressive_every, PROGRESSIVE_CHOICES
        from .live_refresh import refresh_every, REFRESH_CHOICES
        self.import_progressive_select = FormOptionList(
            *[Option('Only at the end' if n == 0 else
                     ({25: 'Every 25 songs', 50: 'Every 50 songs (default)', 100: 'Every 100 songs'}[n]),
                     id=f'g{n}') for n in PROGRESSIVE_CHOICES],
            classes='settings-provider-select')
        cur_p = progressive_every(cfg)
        self.import_progressive_select.highlighted = (PROGRESSIVE_CHOICES.index(cur_p)
                                                      if cur_p in PROGRESSIVE_CHOICES else 2)
        self.view_refresh_select = FormOptionList(
            *[Option('Off' if n == 0 else
                     ({30: 'Every 30 s', 60: 'Every 60 s (default)', 120: 'Every 2 min'}[n]),
                     id=f'r{n}') for n in REFRESH_CHOICES],
            classes='settings-provider-select')
        cur_r = refresh_every(cfg)
        self.view_refresh_select.highlighted = REFRESH_CHOICES.index(cur_r) if cur_r in REFRESH_CHOICES else 2
        return [section('Upload to Navidrome (WebDAV)'),
                Static('Navidrome has no upload of its own: the files go to a WebDAV server that exposes its '
                       'music folder (e.g. rclone serve webdav), and the Subsonic server above makes it rescan. '
                       'Library > Send to Navidrome (or u) uploads and imports.',
                       classes='settings-help settings-help-wide'),
                *self._settings_field('WebDAV URL', self.webdav_url_input,
                                      f'Folder that is Navidrome\'s music folder. Current: {cur_url or "not set"}'),
                *self._settings_field('WebDAV user', self.webdav_user_input,
                                      f'Empty if the server has no login. Current: {cur_user or "not set"}'),
                *self._settings_field('WebDAV password', self.webdav_password_input,
                                      'Stored in the system keyring, never in spt_config.json '
                                      '(no keyring: export SPT_WEBDAV_PASSWORD).'),
                Static('When two playlists from different sources share a name, the import keeps them apart. '
                       'By default both are called the same on the server; pick the second option to number the later ones.',
                       classes='settings-help settings-help-wide'),
                self.navidrome_suffix_select,
                Static('Downloads at once while importing (YouTube Music / yt-dlp). More is faster but asks '
                       'YouTube more; on a rate limit or a network error the import goes back to one at a time.',
                       classes='settings-help settings-help-wide'),
                self.import_parallel_select,
                Static('While importing, Navidrome rescans every N uploaded songs and those songs go into their '
                       'playlist (and get their star) at once, instead of all at the end. Fewer scans are '
                       'lighter for a small server; never two less than 3 minutes apart.',
                       classes='settings-help settings-help-wide'),
                self.import_progressive_select,
                Static('While an import or upload runs, with Navidrome active: the sidebar playlists and the open '
                       'playlist / Liked Songs refresh on their own (the cursor stays where it is).',
                       classes='settings-help settings-help-wide'),
                self.view_refresh_select]

    @staticmethod
    def _settings_field(label: str, widget, help_text: str) -> list:
        """A labelled form row with its short help line underneath."""
        from textual.containers import Horizontal
        translate_widget(widget)        # an Input's placeholder
        return [Horizontal(Static(rich_escape(t(label)), classes='settings-label'), widget,
                           classes='settings-row'),
                Static(rich_escape(t(help_text)), classes='settings-help')]

    def _mount_provider_settings(self, right) -> None:
        """Kept for callers that mount the provider block on its own."""
        for w in self._provider_settings_widgets():
            right.mount(w)

    def _appearance_settings_widgets(self) -> list:
        """Appearance: opaque (the spt-teal theme) or transparent (the terminal's own background shows
        through; only frames, text and the selection stay painted). Applies at once and is remembered."""
        from textual.widgets.option_list import Option
        cfg = config.LOCAL_CFG if isinstance(config.LOCAL_CFG, dict) else {}
        on = config.transparent_background(cfg)
        self.appearance_select = FormOptionList(
            Option('Opaque · spt-teal theme', id='opaque'),
            Option('Transparent · terminal background, only the frames (default)', id='transparent'),
            classes='settings-provider-select')
        self.appearance_select.highlighted = 1 if on else 0
        from ..ui.theming import PRESETS, normalize_color
        cur = normalize_color(cfg.get('accent_color') or '') or PRESETS['teal']
        self.accent_select = FormOptionList(
            *[Option(f'[{hexv}]●[/] {name}', id=name) for name, hexv in PRESETS.items()],
            classes='settings-provider-select')
        names = list(PRESETS)
        self.accent_select.highlighted = next((i for i, n in enumerate(names) if PRESETS[n] == cur), None)
        self.accent_input = Input(placeholder=cur)
        # §4.11: colour source (manual / Matugen) and one field per colour role.
        from ..ui.theming import ROLES, ROLE_LABELS, ROLES_KEY, SOURCE_KEY, MATUGEN_PATH_KEY
        from ..ui import matugen as _mat
        src = cfg.get(SOURCE_KEY) if cfg.get(SOURCE_KEY) in ('manual', 'matugen') else 'manual'
        self.color_source_select = FormOptionList(
            Option('Manual · the accent and the roles below (default)', id='manual'),
            Option('Matugen · follow the wallpaper (roles left on auto)', id='matugen'),
            classes='settings-provider-select')
        self.color_source_select.highlighted = 1 if src == 'matugen' else 0
        mpath = str(cfg.get(MATUGEN_PATH_KEY) or '')
        found = _mat.find(mpath)
        self.matugen_path_input = Input(placeholder=mpath or 'auto (usual places)')
        self._matugen_found_text = found or ''
        roles_cfg = cfg.get(ROLES_KEY) if isinstance(cfg.get(ROLES_KEY), dict) else {}
        self.color_role_inputs = {}
        for r in ROLES:
            inp = Input(placeholder=str(roles_cfg.get(r) or 'auto'))
            inp._color_role = r
            self.color_role_inputs[r] = inp
        self._color_role_labels = ROLE_LABELS
        hints_on = config.bar_shown('show_key_hints', cfg)
        self.hints_select = FormOptionList(
            Option('Show the key hints bar', id='show'),
            Option('Hide it', id='hide'),
            classes='settings-provider-select')
        self.hints_select.highlighted = 0 if hints_on else 1
        header_on = config.bar_shown('show_header', cfg)
        self.header_select = FormOptionList(
            Option('Show the title bar', id='show'),
            Option('Hide it (one more row for the content)', id='hide'),
            classes='settings-provider-select')
        self.header_select.highlighted = 0 if header_on else 1
        self.mini_cover_select = FormOptionList(
            Option('Show a small cover left of Now Playing', id='show'),
            Option('Hide it', id='hide'),
            classes='settings-provider-select')
        self.mini_cover_select.highlighted = 0 if cfg.get('mini_cover') is True else 1
        from ..system import terminal_caps
        img_mode = terminal_caps.config_mode(cfg)
        self.images_select = FormOptionList(
            Option('Auto · detect it (kitty graphics, Sixel, iTerm2)', id='auto'),
            Option('Always · also blocky covers where the terminal has no images', id='on'),
            Option('Never · no cover (the visualizer always works)', id='off'),
            classes='settings-provider-select')
        self.images_select.highlighted = terminal_caps.MODES.index(img_mode)
        img = terminal_caps.caps(refresh=True)
        img_now = t('Images here: {} ({}).', t('yes') if img.supported else t('no'), t(img.reason))
        if (os.environ.get(terminal_caps.ENV_KEY) or '').strip():
            img_now += ' ' + t('SPT_IMAGES is set and wins over this choice.')
        return [section('Appearance'),
                Static(f'Background: {"transparent" if on else "opaque"}. Choose one and press Enter; '
                       'it applies now. Transparent works best with a terminal that has opacity/blur.',
                       classes='settings-help settings-help-wide'),
                self.appearance_select,
                Static('Colour of the frames, titles and selection. Pick one and press Enter, or type '
                       'your own below.', classes='settings-help settings-help-wide'),
                self.accent_select,
                *self._settings_field('Custom colour', self.accent_input,
                                      f'Hex like #ff7eb6 (or a name above). Current: {cur}. Enter applies it.'),
                Static('Colour source. Matugen: the roles left on "auto" take the colours Matugen made from '
                       'the wallpaper, and change when it does.', classes='settings-help settings-help-wide'),
                self.color_source_select,
                *self._settings_field('Matugen file', self.matugen_path_input,
                                      t('Its JSON output (or pywal colors.json). Empty = look in the usual places.')
                                      + ' ' + (t('Found: {}', self._matugen_found_text) if self._matugen_found_text
                                               else t('None found yet.'))),
                Static('Colour roles: a name from the list above, a hex, or "auto" (from the accent, or '
                       'Matugen). Any colour is lightened if it would not read on the dark background.',
                       classes='settings-help settings-help-wide'),
                *[w for r, inp in self.color_role_inputs.items()
                  for w in self._settings_field(self._color_role_labels[r], inp,
                                                t('Current: {}. Enter applies it.', inp.placeholder))],
                Static('The bar at the bottom with the keys (q, esc, /, space…). Help (?) lists them all. '
                       'Off by default: messages then show on the bottom border of Now Playing.',
                       classes='settings-help settings-help-wide'),
                self.hints_select,
                Static('The title bar at the top ("spt-tui — provider"). '
                       'Pick one and press Enter; it applies now.',
                       classes='settings-help settings-help-wide'),
                self.header_select,
                Static('Small cover of the playing track at the left of the Now Playing bar '
                       '(3 rows tall; sharp in kitty/ghostty/wezterm, blocky elsewhere). `i` shows a bigger one with the name.',
                       classes='settings-help settings-help-wide'),
                self.mini_cover_select,
                Static(rich_escape(t('Images: the cover (i) and the small cover need a terminal '
                                     'that draws images. Auto asks the terminal; Always forces them on; Never hides them.')
                                   + ' ' + img_now),
                       classes='settings-help settings-help-wide'),
                self.images_select]

    def _jellyfin_settings_widgets(self, cfg: dict) -> list:
        url, user = cfg.get('jellyfin_url') or '', cfg.get('jellyfin_user') or ''
        self.jellyfin_url_input = Input(placeholder=url or 'http://192.168.1.10:8096')
        self.jellyfin_user_input = Input(placeholder=user or 'not set')
        self.jellyfin_password_input = Input(placeholder='leave empty to keep', password=True)
        return [section('Jellyfin'),
                *self._settings_field('Server URL', self.jellyfin_url_input, f'Current: {url or "not set"}'),
                *self._settings_field('User', self.jellyfin_user_input, f'Current: {user or "not set"}'),
                *self._settings_field('Password', self.jellyfin_password_input,
                                      'Stored in the system keyring, never in spt_config.json '
                                      '(no keyring: export SPT_JELLYFIN_PASSWORD). Then pick '
                                      'jellyfin above to apply.')]

    def _provider_settings_widgets(self) -> list:
        """Provider choice + Subsonic server fields, below the numeric wizard.

        The provider is a selectable list with each provider's readiness;
        picking one switches live (see provider_switch). The Subsonic fields
        are a separate mini-chain (URL -> user -> password): Enter on the
        lyrics-cache field still finishes the settings as before. An empty
        field keeps the current value. The password is handed to the keyring,
        never to the JSON config (see spt_tui.privacy.secret_store)."""
        from ..providers import resolve_provider_name
        from .provider_switch import build_provider_options, provider_statuses, env_warning_text
        cfg = config.LOCAL_CFG if isinstance(config.LOCAL_CFG, dict) else {}
        try:
            cur_provider = resolve_provider_name()
        except Exception:
            cur_provider = "spotify"
        cur_url = cfg.get('subsonic_url') or ''
        cur_user = cfg.get('subsonic_user') or ''
        active = getattr(getattr(self, 'spotify', None), 'name', None)
        active = active if isinstance(active, str) else cur_provider
        warn = env_warning_text()
        try:
            statuses = provider_statuses()
        except Exception:
            logger.exception('provider statuses failed')
            statuses = []
        self.provider_select = FormOptionList(*build_provider_options(active, statuses),
                                          classes="settings-provider-select")
        out = [section('Music provider'),
               Static(f'Active: {rich_escape(active)}. Choose one and press Enter to switch now '
                      '(no restart). Also P from any view.', classes='settings-help settings-help-wide')]
        if warn:
            out.append(Static(f'▲ {rich_escape(warn)}', classes='settings-warn'))
        out.append(self.provider_select)
        self.subsonic_url_input = Input(placeholder=cur_url or 'https://music.example.org')
        self.subsonic_user_input = Input(placeholder=cur_user or 'not set')
        self.subsonic_password_input = Input(placeholder='leave empty to keep', password=True)
        out += [section('Subsonic / Navidrome'),
                *self._settings_field('Server URL', self.subsonic_url_input,
                                      f'Current: {cur_url or "not set"}'),
                *self._settings_field('User', self.subsonic_user_input,
                                      f'Current: {cur_user or "not set"}'),
                *self._settings_field('Password', self.subsonic_password_input,
                                      'Stored in the system keyring, never in spt_config.json '
                                      '(no keyring: export SPT_SUBSONIC_PASSWORD). Then pick '
                                      'subsonic above to apply.')]
        out += self._jellyfin_settings_widgets(cfg)
        return out
