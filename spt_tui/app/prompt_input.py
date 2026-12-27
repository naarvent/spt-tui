"""Text prompts: Enter/typing in the app's inputs (playlist create/rename/delete, settings fields, filters) and saving what they set."""

from __future__ import annotations

import time
import threading
from textual.widgets import Input
from ..ui.keymap import esc as rich_escape  # Textual-safe: escapes every "[" (A5/C5)
from .. import config
from ..config import logger
from ..constants import WELCOME
from ..i18n import t as _t


def _secret_where(backend) -> str:
    """Words for where a secret went (shown after saving it in Settings)."""
    if backend == "file":
        return _t("in a private file (secrets.json, only you can read it: there is no system keyring here)")
    return _t("in the keyring")


# Answers that mean "yes" in the y/N prompts (a Spanish user types s / sí) (A12).
YES_ANSWERS = ("y", "yes", "s", "si", "sí")


class PromptInputMixin:
    """Input.Submitted / Input.Changed routing and the settings/secret savers it calls (part of CoreMixin)."""

    def on_input_submitted(self, event: Input.Submitted) -> None:
        if event.input is getattr(self, "help_filter", None):
            try:
                self.help_scroll.focus()       # keep the filter, read the result
            except Exception:
                logger.debug("on_input_submitted: ignored exception", exc_info=True)
            return
        if getattr(event.input, "_filter_table", None) is not None:
            self._leave_view_filter()
            return
        try:

            # Settings wizard — four numeric seek/volume fields followed by the
            # human-readable lyrics-cache size field. The numeric fields share one
            # parse+save; the size field parses MB/GB and finalises the wizard.
            _seek_fields = [
                ('seek_vol_down_input', 'seek_volume_down', _t('volume down percent'), 'seek_vol_up_input'),
                ('seek_vol_up_input', 'seek_volume_up', _t('volume up percent'), 'seek_track_input'),
                ('seek_track_input', 'seek_seconds_track', _t('track jump seconds'), 'seek_episode_input'),
                ('seek_episode_input', 'seek_seconds_episode', _t('episode jump seconds'), None),
            ]
            for attr, cfg_key, label, next_attr in _seek_fields:
                if getattr(self, attr, None) is not event.input:
                    continue
                if (event.value or "").strip():
                    if not self._save_seek_setting(event.value or "", cfg_key, label):
                        return
                    self._notify(_t("[b]Saved:[/b] {} = {}", label, (event.value or '').strip()))
                    event.input.placeholder = (event.value or "").strip()
                    event.input.value = ""
                nxt = getattr(self, next_attr, None) if next_attr else None
                if nxt is not None:
                    try: nxt.focus()
                    except Exception: logger.debug("on_input_submitted: ignored exception", exc_info=True)
                return

            if getattr(self, 'accent_input', None) is event.input:
                if (event.value or "").strip():
                    self._set_accent(event.value)
                return

            role = getattr(event.input, '_color_role', None)
            if role and event.input in (getattr(self, 'color_role_inputs', None) or {}).values():
                if (event.value or "").strip() and self._set_color_role(role, event.value):
                    event.input.placeholder = (event.value or "").strip().lower()
                    event.input.value = ""
                return

            if getattr(self, 'librespot_path_input', None) is event.input:
                self._set_librespot_path(event.value or "")
                return

            if getattr(self, 'yt_cookies_input', None) is event.input:
                self._set_youtube_cookies_source(event.value or "")
                return

            if getattr(self, 'matugen_path_input', None) is event.input:
                self._set_matugen_path(event.value or "")
                event.input.value = ""
                return

            if getattr(self, 'visualizer_fps_input', None) is event.input:
                self._save_visualizer_fps_setting(event.value or "")
                return

            if getattr(self, 'crossfade_input', None) is event.input:
                self._save_crossfade(event.value or "")
                return
            if getattr(self, 'discord_id_input', None) is event.input:
                self._save_discord_id(event.value or "")
                return
            if getattr(self, 'spotify_poll_playing_input', None) is event.input:
                self._save_spotify_poll(True, event.value or "")
                return
            if getattr(self, 'spotify_poll_idle_input', None) is event.input:
                self._save_spotify_poll(False, event.value or "")
                return

            if getattr(self, 'offline_cap_input', None) is event.input:
                self._save_offline_cap_setting(event.value or "")
                return

            if getattr(self, 'lyrics_cache_input', None) is event.input:
                if (event.value or "").strip() and self._save_lyrics_cache_setting(event.value or ""):
                    self._notify(_t("[b]Lyrics cache size saved.[/b]"))
                    event.input.value = ""
                return

            if self._settings_input_submitted(event):
                return

            if getattr(self, 'webdav_url_input', None) is event.input:
                self._save_plain_setting('webdav_url', (event.value or "").strip().rstrip('/'), needs_provider_switch=False)
                from ..navidrome.uploader import sends_password_in_clear
                if sends_password_in_clear(event.value):
                    self._notify(_t("[b]This WebDAV URL is plain http://[/b] on the internet: the password "
                                 "travels unencrypted. Use https://."), warn=True, seconds=10.0)
                self._focus_attr('webdav_user_input')
                return
            if getattr(self, 'webdav_user_input', None) is event.input:
                self._save_plain_setting('webdav_user', (event.value or "").strip(), needs_provider_switch=False)
                self._focus_attr('webdav_password_input')
                return
            if getattr(self, 'webdav_password_input', None) is event.input:
                self._save_webdav_password(event.value or "")
                return

            if getattr(self, 'subsonic_url_input', None) is event.input:
                self._save_plain_setting('subsonic_url', (event.value or "").strip().rstrip('/'))
                self._check_subsonic_url((event.value or "").strip().rstrip('/'))
                nxt = getattr(self, 'subsonic_user_input', None)
                if nxt is not None:
                    try: nxt.focus()
                    except Exception: logger.debug("on_input_submitted: ignored exception", exc_info=True)
                return
            if getattr(self, 'subsonic_user_input', None) is event.input:
                self._save_plain_setting('subsonic_user', (event.value or "").strip())
                nxt = getattr(self, 'subsonic_password_input', None)
                if nxt is not None:
                    try: nxt.focus()
                    except Exception: logger.debug("on_input_submitted: ignored exception", exc_info=True)
                return
            if getattr(self, 'jellyfin_url_input', None) is event.input:
                self._save_plain_setting('jellyfin_url', (event.value or "").strip().rstrip('/'))
                self._focus_attr('jellyfin_user_input')
                return
            if getattr(self, 'jellyfin_user_input', None) is event.input:
                self._save_plain_setting('jellyfin_user', (event.value or "").strip())
                self._focus_attr('jellyfin_password_input')
                return
            if getattr(self, 'jellyfin_password_input', None) is event.input:
                self._save_jellyfin_password(event.value or "", event.input)
                return
            if getattr(self, 'spicy_key_input', None) is event.input:
                self._save_spicy_key(event.value or "")
                return
            if getattr(self, 'scrobble_token_input', None) is event.input:
                self._save_scrobble_token(event.value or "")
                return
            if getattr(self, 'subsonic_password_input', None) is event.input:
                self._save_subsonic_password(event.value or "", event.input)
                return

            if event.input is not self.search_input and event.input is not getattr(self, 'import_input', None): return
            if getattr(self, 'import_input', None) is event.input:
                self._submit_import(event.value)
                return
            raw = event.value.strip()
            if not raw: return
            # Immediate on-submit feedback + synchronous token happen inside
            # _dispatch_search (UI thread); it then starts the search worker.
            self._dispatch_search(raw)
        except Exception:
            logger.exception("on_input_submitted error")

    # A jump longer than this is no "seek" (999999 s sent every song to its end, A-5).
    SEEK_SECONDS_MAX = 600

    def _persist_local_cfg(self) -> bool:
        """Write spt_config.json; False (and a warning) when it could not be
        written: the callers no longer say "saved" then (L3-6)."""
        fn = getattr(self, "_settings_save", None)
        if callable(fn):
            return bool(fn())
        try:
            return config.save_local_config(config.LOCAL_CFG) is not False
        except Exception:
            logger.exception("could not save the settings")
            return False

    def _save_seek_setting(self, value: str, cfg_key: str, label: str) -> bool:
        """Parse and persist one seek/volume numeric setting. False on bad input."""
        try:
            raw = str(value).strip()
            if not (raw.isascii() and raw.isdigit()):
                raise ValueError(value)      # "1_0", "²", "+5" (F3E-12)
            v = int(raw)
            if v < 1:
                # 0 was saved but every reader does `or 5`: saved 0, used 5 (A12).
                raise ValueError(value)
            if cfg_key.startswith("seek_seconds") and v > self.SEEK_SECONDS_MAX:
                self._notify(_t("[b]Too long for {}:[/b] use 1 to {} seconds.", label,
                                self.SEEK_SECONDS_MAX), warn=True)
                return False
            if cfg_key.startswith("seek_volume") and v > 100:
                self._notify(_t("[b]Too much for {}:[/b] use 1 to {} percent.", label, 100), warn=True)
                return False
        except (TypeError, ValueError):
            try:
                self._notify(_t("[b]Invalid number for {}.[/b]", label), warn=True)
            except Exception:
                logger.debug("_save_seek_setting: ignored exception", exc_info=True)
            return False
        try:
            if not isinstance(config.LOCAL_CFG, dict):
                config.LOCAL_CFG = {}
            config.LOCAL_CFG[cfg_key] = v
            return self._persist_local_cfg()
        except Exception:
            logger.exception('Could not save %s', cfg_key)
            return False

    # -- the playlist cards (playlist_dialogs.py) -------------------------- #
    def _still_at(self, kind: str, ident) -> bool:
        rv = getattr(self, "_right_view", None)
        return isinstance(rv, tuple) and len(rv) >= 2 and rv[0] == kind and rv[1] == ident

    def _back_to_sidebar_after_cancel(self) -> None:
        """A cancelled card gives the sidebar back when it was opened from one of
        its lists (Enter works there at once, the cursor stays). Opened over any
        other view, nothing moves."""
        try:
            # The list that has the focus (a mouse click does not move
            # section_idx); else the section the card was opened from.
            if self.focused is not None and self.focused in (self.lib_list, self.pl_list):
                which = "lib" if self.focused is self.lib_list else "pl"
                self.section_idx = self.section_order.index(which)
            elif self.focused is None:
                which = self.section_order[self.section_idx]
            else:
                return
            if which not in ("lib", "pl"):
                return
            self.level = self.LVL_SECTION_CONTENT
            self._update_section_highlight(which)
            lv = self.lib_list if which == "lib" else self.pl_list
            self._ensure_list_highlight(lv)
            lv.focus()
        except Exception:
            logger.debug("sidebar not restored after a cancel", exc_info=True)

    def _import_not_found(self, raw: str) -> bool:
        """A mistyped path was looked up as a playlist id: «That local playlist no longer exists»."""
        link = "://" in raw or raw.startswith("spotify:")
        path = raw.startswith(("/", "~", "./", "../")) or raw.lower().endswith(
            (".m3u8", ".m3u", ".json", ".csv", ".txt", ".zip"))
        if link or not (path or getattr(self.spotify, "name", "") == "local"):
            return False
        self._notify(_t("[b]Not found:[/b] {} is neither a playlist link nor a file on this computer.",
                        rich_escape(raw)), warn=True, seconds=8)
        return True

    def _submit_import(self, raw: str) -> None:
        """Library > Import Playlists: a link, id or file path was submitted (card or inline field)."""
        try:
            raw = (raw or "").strip()
            if not raw:
                self._notify(_t("[b]Empty input. Enter a playlist URI or ID.[/b]"))
                return

            try:
                # A path to a .json / .m3u8 / .csv / .txt playlist file.
                if self._import_file_dispatch(raw):
                    return
                if self._import_link_dispatch(raw):
                    return
            except Exception:
                logger.exception("import link dispatch failed")
            if self._import_not_found(raw):
                return

            # A9: the panel is painted here, on the UI thread, and the
            # worker repaints it only through call_from_thread and only
            # while it is still this view (it used to touch widgets
            # from the thread and stay on "Importing…" for ever).
            right = self._clear_right()
            right.update(_t("[b]Importing playlist…[/b]"))
            imp_tok = self._new_view_token("import_link", raw)

            def panel(text: str) -> None:
                try:
                    self.call_from_thread(self._safe_update_right, "import_link", raw, imp_tok, text)
                except Exception:
                    logger.debug("import panel update dropped", exc_info=True)

            def worker_import(vraw: str):
                try:
                    pl = vraw.strip()
                    pl_id = pl
                    try:
                        if 'open.spotify.com/playlist/' in pl:
                            pl_id = pl.split('open.spotify.com/playlist/')[-1].split('?')[0]
                        elif pl.startswith('spotify:playlist:'):
                            pl_id = pl.split(':')[-1]
                        else:
                            if '/playlist/' in pl:
                                pl_id = pl.rsplit('/playlist/', 1)[-1].split('?')[0]
                    except Exception:
                        logger.debug("worker_import: ignored exception", exc_info=True)

                    try:
                        sp = self.spotify.ensure()
                        pmeta = sp.playlist(pl_id)
                    except Exception as e:
                        logger.debug("_add_import: playlist fetch failed for %s: %s", pl_id, e)
                        pmeta = None
                        try:
                            sp_app = self.spotify.ensure_app()
                            pmeta = sp_app.playlist(pl_id)
                            logger.debug("_add_import: fetched playlist via app client for %s", pl_id)
                        except Exception as e_app:
                            logger.debug("_add_import: ensure_app.playlist failed for %s: %s", pl_id, e_app)

                        if not pmeta:
                            logger.exception("_add_import: could not resolve playlist %s", pl_id)
                            err_msg = rich_escape(str(e))
                            def paint_err():
                                self._notify(_t("[b]Could not get playlist:[/b] {}", err_msg), warn=True)
                            panel(_t("[b]Could not get playlist:[/b] {}", err_msg))
                            try:
                                self.call_from_thread(paint_err)
                            except Exception:
                                logger.debug("import error notice dropped", exc_info=True)
                            return

                    pl_id_real = pmeta.get('id') if pmeta else pl_id
                    pl_name = (pmeta.get('name') if pmeta else pl)

                    def _worker_follow(pid, pname):
                        try:
                            sp = self.spotify.ensure()
                            done = False
                            try:
                                if hasattr(sp, 'current_user_follow_playlist'):
                                    sp.current_user_follow_playlist(pid)
                                    done = True
                                elif hasattr(sp, 'user_playlist_follow'):
                                    sp.user_playlist_follow(pid)
                                    done = True
                                elif hasattr(sp, 'current_user_follow_playlists'):
                                    sp.current_user_follow_playlists([pid])
                                    done = True
                            except Exception:
                                logger.exception('Follow playlist failed')
                                done = False

                            if done:
                                try:
                                    threading.Thread(target=lambda: self._load_playlists(force=True), daemon=True).start()
                                except Exception:
                                    logger.debug("_worker_follow: ignored exception", exc_info=True)
                                panel(_t("[b]Playlist added to your library:[/b] {}", rich_escape(pname)))
                                try:
                                    self.call_from_thread(lambda: self._notify(_t("[b]Playlist added to your library:[/b] {}", rich_escape(pname))))
                                except Exception:
                                    logger.debug("_worker_follow: ignored exception", exc_info=True)
                            else:
                                panel(_t('[b]Could not add playlist to your library.[/b]'))
                                try:
                                    self.call_from_thread(lambda: self._notify(_t('[b]Could not add playlist to your library.[/b]'), warn=True))
                                except Exception:
                                    logger.debug("_worker_follow: ignored exception", exc_info=True)
                        except Exception:
                            logger.exception('worker_follow failed')

                    threading.Thread(target=_worker_follow, args=(pl_id_real, pl_name), daemon=True).start()
                except Exception:
                    logger.exception("worker_import failed")

            threading.Thread(target=worker_import, args=(raw,), daemon=True).start()
        except Exception:
            logger.exception("import_input submit failed")

    def _import_playlists_answer(self, raw) -> None:
        """ImportPlaylistsScreen closed: run the import, or say it was cancelled
        (on the status line: the view stays as it was)."""
        if not raw:
            self._notify(_t("[b]Import cancelled.[/b]"))
            self._back_to_sidebar_after_cancel()
            return
        self._new_view_token("import_input", "")
        self._clear_right()
        self.level = self.LVL_VIEW
        self._submit_import(raw)

    def _create_playlist_answer(self, res) -> None:
        """CreatePlaylistScreen closed: create it, or say it was cancelled."""
        if not isinstance(res, dict) or not res.get("name"):
            self._create_playlist_state = None
            self._notify(_t("[b]Playlist creation cancelled.[/b]"))
            self._back_to_sidebar_after_cancel()
            return
        self._create_playlist_state = {"name": res["name"], "public": bool(res.get("public")),
                                       "collaborative": bool(res.get("collaborative"))}
        self._run_create_playlist(str(res.get("description") or ""))

    def _delete_playlist_answer(self, ok, pending=None) -> None:
        """DeletePlaylistScreen closed: True = delete (both steps confirmed)."""
        pending = pending or getattr(self, "_pending_delete_playlist", None)
        self.__dict__.pop("_pending_delete_playlist", None)
        if not pending:
            return
        pl_id, pl_name = pending.get("id"), pending.get("name") or ""
        if ok is not True:
            self._notify(_t("[b]Deletion cancelled.[/b]"))
            self._back_to_sidebar_after_cancel()
            return
        self._notify(_t("[b]Deleting playlist:[/b] {} …", rich_escape(pl_name)))
        self._note_change_started("delete")

        def _back_if_still_here():
            # Only the view of the deleted playlist has nothing left to show.
            if self._still_at("playlist", pl_id):
                self._menu_after_change("delete")

        def _worker_del(pid, pname):
            try:
                sp = self.spotify.ensure()
                done = False
                try:
                    if hasattr(sp, 'current_user_unfollow_playlist'):
                        sp.current_user_unfollow_playlist(pid); done = True
                    elif hasattr(sp, 'user_playlist_unfollow'):
                        sp.user_playlist_unfollow(pid); done = True
                except Exception:
                    logger.exception('Playlist unfollow failed')
                if done:
                    try:
                        threading.Thread(target=lambda: self._load_playlists(force=True), daemon=True).start()
                    except Exception:
                        logger.debug("_worker_del: ignored exception", exc_info=True)
                    # Back to the menu AND say so (A12).
                    try:
                        self.call_from_thread(_back_if_still_here)
                        self.call_from_thread(lambda: self._notify(_t("[b]Playlist deleted:[/b] {}", rich_escape(pname))))
                    except Exception:
                        logger.debug("_worker_del: ignored exception", exc_info=True)
                else:
                    def failed():
                        self._notify(_t('[b]Could not delete playlist.[/b]'), warn=True)
                    try:
                        self.call_from_thread(failed)
                    except Exception:
                        logger.debug("_worker_del: ignored exception", exc_info=True)
            except Exception:
                logger.exception('Delete playlist worker failed')
        threading.Thread(target=_worker_del, args=(pl_id, pl_name), daemon=True).start()

    def _run_create_playlist(self, desc: str) -> None:
        """Create the playlist from ``self._create_playlist_state`` (worker thread)."""
        st = self._create_playlist_state or {}
        name = st.get("name")
        public = bool(st.get("public", False))
        collaborative = bool(st.get("collaborative", False))
        if public and collaborative:
            # Spotify only accepts a collaborative playlist that is private:
            # both "y" ended in "Failed to create playlist" (A12).
            public = False
            self._notify(_t("[b]Collaborative playlists are private:[/b] it is created as private."))
        # The view stays: everything is said on the status line.
        self._notify(_t("[b]Creating playlist:[/b] {} …", rich_escape(name)))

        def _worker_create(nm, pub, collab, dsc):
            try:
                pl = self.spotify.create_playlist(nm, public=pub, collaborative=collab, description=dsc)
                err = None if pl else getattr(self.spotify, '_last_create_error', None)
            except Exception:
                logger.exception('Create playlist worker failed')
                pl, err = None, None

            def _result():
                if pl:
                    self._notify(_t("[b]Playlist created:[/b] {}", rich_escape(pl.get('name', ''))))
                    threading.Thread(target=lambda: self._load_playlists(force=True), daemon=True).start()
                else:
                    self._notify(_t("[b]Failed to create playlist:[/b] {}", rich_escape(str(err))) if err
                                 else _t('[b]Failed to create playlist.[/b]'), warn=True, seconds=10.0)
            try:
                self.call_from_thread(_result)
            except Exception:
                if getattr(self, '_closing', False):
                    logger.debug("create-playlist result dropped during teardown")
                else:
                    logger.exception("create-playlist result: call_from_thread failed")

        threading.Thread(target=_worker_create, args=(name, public, collaborative, desc), daemon=True).start()
        # One by one: a missing one (no visibility step for this provider)
        # used to leave the next ones pointing at dead widgets (A12).
        for attr in ("create_name_input", "create_public_input", "create_collab_input", "create_desc_input"):
            self.__dict__.pop(attr, None)
        self._create_playlist_state = None


    def _save_visualizer_fps_setting(self, value: str) -> bool:
        """Settings > Visualizer FPS: integer within viz.MIN_FPS..MAX_FPS, saved as `visualizer_fps`
        and applied to a running visualizer at once. Empty keeps the current value."""
        from ..ui import visualizer as viz
        if not (value or "").strip():
            return True
        try:
            n = int(str(value).strip())
            if n != viz.UNLIMITED and not (viz.MIN_FPS <= n <= viz.MAX_FPS):
                raise ValueError(n)
        except (TypeError, ValueError):
            self._notify(_t("[b]Invalid FPS.[/b] Use a whole number between {} and {}, or 0 for no limit.",
                            viz.MIN_FPS, viz.MAX_FPS), warn=True)
            return False
        try:
            if not isinstance(config.LOCAL_CFG, dict):
                config.LOCAL_CFG = {}
            config.LOCAL_CFG['visualizer_fps'] = n
            saved = self._persist_local_cfg()
        except Exception:
            logger.exception('Could not save visualizer_fps')
            saved = False
        try:
            self._apply_visualizer_fps()
        except Exception:
            logger.exception('applying visualizer_fps failed')
        if not saved:
            return False          # applied for this session; the warning is already shown
        msg = _t("[b]Visualizer without an FPS limit.[/b]") if n == viz.UNLIMITED else _t("[b]Visualizer set to {} FPS.[/b]", n)
        try:
            from textual import constants as _tc
            if viz.screen_fps(n) > int(_tc.MAX_FPS):
                # Textual's own repaint cap is read once, at start (TEXTUAL_FPS; see __main__).
                msg += " " + _t("Restart the app to go above {} FPS on screen.", int(_tc.MAX_FPS))
        except Exception:
            logger.debug("textual fps cap unknown", exc_info=True)
        self._notify(msg, seconds=6.0)
        return True

    def _save_offline_cap_setting(self, value: str) -> bool:
        """Settings > Offline space: parse '1 GB', save `offline_max_bytes`
        and prune the active provider's copies to it right away."""
        from ..library import offline
        if not (value or "").strip():
            return True
        parsed = config.parse_size(value)
        if parsed is None or not (offline.OFFLINE_MIN_BYTES <= parsed <= offline.OFFLINE_MAX_BYTES_LIMIT):
            lo = config.format_size(offline.OFFLINE_MIN_BYTES)
            hi = config.format_size(offline.OFFLINE_MAX_BYTES_LIMIT)
            self._notify(_t("[b]Invalid offline space.[/b] Use a unit, between {} and {} (e.g. 1 GB).", lo, hi), warn=True)
            return False
        try:
            if not isinstance(config.LOCAL_CFG, dict):
                config.LOCAL_CFG = {}
            config.LOCAL_CFG[offline.CONFIG_KEY] = parsed
            saved = self._persist_local_cfg()
        except Exception:
            logger.exception('Could not save offline_max_bytes')
            saved = False
        if not saved:
            # The cap would not survive a restart: do not delete copies for it (L3-6).
            return False
        st = getattr(getattr(self, 'spotify', None), 'offline', None)
        size = config.format_size(parsed)
        if st is None:
            self._notify(_t("[b]Offline space set to {}.[/b]", size))
            return True

        def prune():
            # Deleting many big files must not freeze the interface (A-8).
            removed = []
            try:
                removed = st.prune(limit=parsed)
            except Exception:
                logger.exception('offline prune failed')

            def done():
                msg = _t("[b]Offline space set to {}.[/b]", size)
                if removed:
                    msg += _t(" Deleted {} older copies to fit.", len(removed))
                    try: self._repaint_offline_marks()
                    except Exception: logger.debug("_save_offline_cap_setting: ignored exception", exc_info=True)
                self._notify(msg)
            try:
                self.call_from_thread(done)
            except Exception:
                logger.debug("offline prune finished after the app closed", exc_info=True)
        threading.Thread(target=prune, name="spt-offline-prune", daemon=True).start()
        return True

    def _save_lyrics_cache_setting(self, value: str) -> bool:
        """Parse a human-readable lyrics-cache size ('200 MB', '1 GB') into bytes,
        validate the range, persist it and apply it to the live cap. Shows a clear
        error and returns False on invalid or out-of-range input."""
        parsed = config.parse_size(value)
        if parsed is None:
            try:
                self._notify(_t('[b]Invalid size for lyrics cache.[/b] Use a number with an explicit unit, e.g. 200 MB or 1 GB.'), warn=True)
            except Exception:
                logger.debug("_save_lyrics_cache_setting: ignored exception", exc_info=True)
            return False
        if parsed < config.LYRICS_CACHE_MIN_BYTES or parsed > config.LYRICS_CACHE_MAX_BYTES_LIMIT:
            lo = config.format_size(config.LYRICS_CACHE_MIN_BYTES)
            hi = config.format_size(config.LYRICS_CACHE_MAX_BYTES_LIMIT)
            try:
                self._notify(_t("[b]Lyrics cache size out of range.[/b] Enter a value between {} and {}.", lo, hi))
            except Exception:
                logger.debug("_save_lyrics_cache_setting: ignored exception", exc_info=True)
            return False
        try:
            if not isinstance(config.LOCAL_CFG, dict):
                config.LOCAL_CFG = {}
            config.LOCAL_CFG['lyrics_cache_max_bytes'] = parsed
            saved = self._persist_local_cfg()
        except Exception:
            logger.exception('Could not save lyrics_cache_max_bytes')
            saved = False
        # Apply immediately so the running session honours the new cap without a
        # restart (the persisted value is re-applied at startup in __init__).
        try:
            self._LYRICS_CACHE_MAX_BYTES = parsed
        except Exception:
            logger.debug("_save_lyrics_cache_setting: ignored exception", exc_info=True)
        return saved

    def _save_plain_flag(self, cfg_key: str, value: bool) -> bool:
        """Persist a boolean setting (unlike _save_plain_setting, False is a real value).
        True if it reached the file."""
        try:
            if not isinstance(config.LOCAL_CFG, dict):
                config.LOCAL_CFG = {}
            config.LOCAL_CFG[cfg_key] = value if isinstance(value, str) else bool(value)
            return self._persist_local_cfg()
        except Exception:
            logger.exception('Could not save %s', cfg_key)
            return False

    def _save_plain_setting(self, cfg_key: str, value: str, *, needs_provider_switch: bool = True) -> None:
        """Persist a non-secret string setting; an empty value keeps the old one."""
        if not value:
            return
        try:
            if not isinstance(config.LOCAL_CFG, dict):
                config.LOCAL_CFG = {}
            config.LOCAL_CFG[cfg_key] = value
            self._persist_local_cfg()
            if needs_provider_switch:
                self._provider_settings_changed = True
        except Exception:
            logger.exception('Could not save %s', cfg_key)

    def _check_subsonic_url(self, url: str) -> None:
        """Warn (in the background, never blocking) when the Server URL does not answer like Navidrome:
        the usual slip is the WebDAV port (:5000) instead of Navidrome's (:4533)."""
        if not url:
            return
        def work():
            from ..navidrome.navidrome import probe_server
            kind, _detail = probe_server(url)
            if kind in ("navidrome", "subsonic"):
                return
            if kind == "unreachable":
                msg = _t("[b]The Subsonic server does not answer at that address.[/b] Check the URL, the port "
                         "(Navidrome is usually :4533) and that the server is on.")
            else:
                msg = _t("[b]That address does not answer like Navidrome or Subsonic[/b] (is it the WebDAV one? "
                         "Navidrome is usually on port 4533). Libraries, playlists and imports will fail until it is right.")
            try:
                self.call_from_thread(lambda: self._notify(msg, warn=True, seconds=14.0))
            except Exception:
                logger.debug("subsonic url warning dropped", exc_info=True)
        threading.Thread(target=work, daemon=True).start()

    def _focus_attr(self, name: str) -> None:
        w = getattr(self, name, None)
        if w is not None:
            try: w.focus()
            except Exception: logger.debug("_focus_attr: ignored exception", exc_info=True)

    def _secret_in_background(self, store_fn, done_fn) -> None:
        """Store a secret off the UI thread (a locked keyring may wait for the user to
        unlock it: up to a minute), then run ``done_fn(backend)`` on the UI thread."""
        def work():
            try:
                backend = store_fn()
            except Exception:
                logger.exception("storing a secret failed")      # never log the value
                backend = None
            try:
                self.call_from_thread(done_fn, backend)
                refresh = getattr(self, "_settings_refresh", None)   # «Key: found» at once
                if backend and callable(refresh):
                    self.call_from_thread(refresh)
            except Exception:
                logger.debug("secret saved but the UI could not be told", exc_info=True)
        threading.Thread(target=work, name="spt-secret", daemon=True).start()

    NOT_SAVED_HINT = ("[b]The {} was NOT saved:[/b] no keyring, or it is locked / did not answer. "
                      "Unlock it and try again, or export {} instead.")

    def _save_webdav_password(self, value: str) -> None:
        """WebDAV password -> keyring (never spt_config.json). Empty keeps the current one."""
        if not value:
            return
        from ..privacy.secret_store import default_store
        from ..navidrome.uploader import webdav_account
        cfg = config.LOCAL_CFG if isinstance(config.LOCAL_CFG, dict) else {}
        url, user = cfg.get('webdav_url') or '', cfg.get('webdav_user') or ''
        if not url:
            self._notify(_t('[b]Set the WebDAV URL (and user) before the password.[/b]'), warn=True)
            return

        def done(backend):
            if backend is None:
                self._notify(_t(self.NOT_SAVED_HINT, _t("password"), "SPT_WEBDAV_PASSWORD"), warn=True, seconds=10.0)
                return
            try:
                self.webdav_password_input.value = ""
            except Exception:
                logger.debug("_save_webdav_password: ignored exception", exc_info=True)
            self._notify(_t("[b]WebDAV password saved {}.[/b]", _secret_where(backend)))
        self._secret_in_background(lambda: default_store().set(webdav_account(url, user), value), done)

    def _save_subsonic_password(self, value: str, input_widget=None) -> None:
        """Hand the Subsonic password to the keyring. It is never written to
        spt_config.json; without a keyring the user is told to use the env var."""
        if not value:
            return
        from ..privacy.secret_store import default_store
        from ..providers.subsonic import password_account
        cfg = config.LOCAL_CFG if isinstance(config.LOCAL_CFG, dict) else {}
        url, user = cfg.get('subsonic_url') or '', cfg.get('subsonic_user') or ''
        if not url or not user:
            try:
                self._notify(_t('[b]Set the Subsonic URL and user before the password.[/b]'), warn=True)
            except Exception:
                logger.debug("_save_subsonic_password: ignored exception", exc_info=True)
            return

        def done(backend):
            if backend is None:
                self._notify(_t(self.NOT_SAVED_HINT, _t("password"), "SPT_SUBSONIC_PASSWORD"), warn=True, seconds=10.0)
                return
            msg = _t("[b]Subsonic settings saved.[/b] Pick the provider again (P) to apply them.")
            if backend == "file":
                # One line: a second notice replaced this one at once and
                # "saved in a file, not the keyring" was never seen (D-18).
                msg = _t("[b]Subsonic password saved {}.[/b]", _secret_where(backend)) + " " + msg
            self._notify(msg, seconds=10.0 if backend == "file" else 7)
            self._provider_settings_changed = False
            if input_widget is not None:
                try:
                    input_widget.value = ""
                except Exception:
                    logger.debug("_save_subsonic_password: ignored exception", exc_info=True)
        self._secret_in_background(lambda: default_store().set(password_account(url, user), value), done)

    def _save_jellyfin_password(self, value: str, input_widget=None) -> None:
        """Hand the Jellyfin password to the keyring (never to spt_config.json)."""
        if not value:
            return
        from ..privacy.secret_store import default_store
        from ..providers.jellyfin import PASSWORD_ENV, password_account
        cfg = config.LOCAL_CFG if isinstance(config.LOCAL_CFG, dict) else {}
        url, user = cfg.get('jellyfin_url') or '', cfg.get('jellyfin_user') or ''
        if not url or not user:
            self._notify(_t('[b]Set the Jellyfin URL and user before the password.[/b]'), warn=True)
            return

        def done(backend):
            if backend is None:
                self._notify(_t(self.NOT_SAVED_HINT, _t("password"), PASSWORD_ENV), warn=True, seconds=10.0)
                return
            msg = _t("[b]Jellyfin settings saved.[/b] Pick the provider again (P) to apply them.")
            if backend == "file":
                msg = _t("[b]Jellyfin password saved {}.[/b]", _secret_where(backend)) + " " + msg
            self._notify(msg, seconds=10.0 if backend == "file" else 7)
            self._provider_settings_changed = False
            if input_widget is not None:
                try:
                    input_widget.value = ""
                except Exception:
                    logger.debug("_save_jellyfin_password: ignored exception", exc_info=True)
        self._secret_in_background(lambda: default_store().set(password_account(url, user), value), done)

    def _save_spicy_key(self, value: str) -> None:
        """Hand the Spicy Lyrics key to the keyring (never to spt_config.json) and make the
        lyrics service pick it up now. Empty input keeps the current key."""
        from ..lyrics import spicy_lyrics as sl
        value = (value or "").strip()
        if not value:
            return

        def done(backend):
            if backend is None:
                self._notify(_t(self.NOT_SAVED_HINT, _t("key"), sl.KEY_ENV), warn=True, seconds=10.0)
                return
            svc = getattr(self, '_spicy_svc', None)
            if svc is not None:
                svc._key, svc._key_checked = None, 0.0     # re-read the keyring on the next lookup
            try:
                self.spicy_key_input.value = ""
                self._set_spicy_key_status(_t('Key: found (keyring).'))
                self._notify(_t("[b]Spicy Lyrics key saved {}.[/b]", _secret_where(backend)))
            except Exception:
                logger.exception('spicy key saved but the Settings view could not be updated')
        self._secret_in_background(lambda: sl.store_key(value), done)

    def _save_scrobble_token(self, value: str) -> None:
        """Hand the ListenBrainz token to the keyring (never to spt_config.json)."""
        from ..integrations import scrobble as sc
        value = (value or "").strip()
        if not value:
            return

        def done(backend):
            if backend is None:
                self._notify(_t(self.NOT_SAVED_HINT, _t("token"), sc.TOKEN_ENV), warn=True, seconds=10.0)
                return
            # The scrobbler remembers "no token" / "token refused" for the session:
            # make it look the new token up (it kept not sending until a restart).
            scr = getattr(self, "_scrobbler", None)
            if scr is not None and hasattr(scr, "reset_client"):
                try:
                    scr.reset_client()
                except Exception:
                    logger.debug("scrobbler reset failed", exc_info=True)
            try:
                self.scrobble_token_input.value = ""
                self._set_scrobble_token_status(_t('Token: found ({}).', backend))
                self._notify(_t("[b]ListenBrainz token saved {}.[/b]", _secret_where(backend)))
            except Exception:
                logger.exception('scrobble token saved but the Settings view could not be updated')
        self._secret_in_background(lambda: sc.store_token(value), done)

    def _finish_settings(self) -> None:
        """Tear down the settings-wizard inputs and bounce back to the menu."""
        for a in ('seek_vol_down_input', 'seek_vol_up_input', 'seek_track_input',
                  'spotify_poll_playing_input', 'spotify_poll_idle_input', 'crossfade_input',
                  'seek_episode_input', 'lyrics_cache_input', 'provider_select',
                  'subsonic_url_input', 'subsonic_user_input', 'subsonic_password_input',
                  'jellyfin_url_input', 'jellyfin_user_input', 'jellyfin_password_input',
                  'webdav_url_input', 'webdav_user_input', 'webdav_password_input', 'navidrome_suffix_select', 'import_parallel_select', 'import_progressive_select', 'view_refresh_select',
                  'language_select', 'appearance_select', 'accent_select', 'accent_input', 'color_source_select', 'matugen_path_input', 'color_role_inputs', 'hints_select', 'header_select', 'mini_cover_select', 'images_select',
                  'offline_cap_input', 'visualizer_fps_input', 'visualizer_mode_select', 'spicy_select', 'spicy_key_status', 'spicy_key_input', 'ytdlp_select', 'ytdlp_status',
                  'gapless_select', 'normalize_select', 'resume_select', 'auto_radio_select', 'mpris_select', 'scrobble_select', 'scrobble_token_status', 'scrobble_token_input', 'keys_select',
                  'settings_nav', '_settings_pages', 'eq_select', 'speed_input', 'lastfm_status', 'lastfm_key_input',
                  'lastfm_secret_input', 'lastfm_select', 'history_select', 'search_all_select', 'discord_select', 'discord_id_input', 'scrobble_providers_select',
                  'music_dir_input', 'local_rescan_select', 'spotify_account_select', 'spotify_sync_select', 'copies_sync_select', 'local_player_select', 'export_dir_input',
                  'third_party_select', 'librespot_path_input', 'librespot_where_status', 'yt_cookies_input', 'yt_cookies_status',
                  'yt_cookies_select', '_yt_cookies_file_widgets', '_yt_cookie_profiles'):
            try: delattr(self, a)
            except Exception: logger.debug("_finish_settings: ignored exception", exc_info=True)
        msg = _t('[b]Settings saved![/b]')
        if getattr(self, '_provider_settings_changed', False):
            msg += _t('\nPick the provider again (P) to apply the new server settings.')
            self._provider_settings_changed = False
        self._clear_right().update(msg)
        mark = self._input_mark()
        shown = getattr(self, "_right_view", None)

        def _welcome_again():
            if self._input_mark() == mark:
                self._clear_right().update(WELCOME)
                self.level = self.LVL_SECTIONS
                self._focus_section_by_idx(0)
                return
            # Keys pressed during that second (Esc, the sidebar…): the focus, the
            # section and the cursor stay where they went (reported 2026-11-25);
            # only the "saved" message gives way, if nothing else took the panel.
            if getattr(self, "_right_view", None) is shown and not self._focus_in_right():
                self._clear_right().update(WELCOME)

        def _return():
            try:
                time.sleep(float(getattr(self, "SETTINGS_SAVED_BACK_S", 1.0)))
                self.call_from_thread(_welcome_again)
            except Exception:
                logger.debug("_return: ignored exception", exc_info=True)
        threading.Thread(target=_return, daemon=True).start()

    def on_input_changed(self, event: Input.Changed) -> None:
        if event.input is getattr(self, "help_filter", None):
            self._apply_help_filter(event.value or "")
            return
        if getattr(event.input, "_filter_table", None) is not None:
            self._schedule_view_filter(event.input, event.value or "")
            return
        if event.input is self.search_input:
            # The Input took the keys itself: "/" must not capture a later key
            # pressed somewhere else (D-1).
            self._search_capture_next = False
            txt = event.value or ""
            self.search_title.update(_t("Search: {}", rich_escape(txt)) if txt else _t("Search"))
