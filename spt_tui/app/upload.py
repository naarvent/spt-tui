"""Library > Send to Navidrome (and its shortcut `u`): upload and import.

The Library entry (and `u`) opens the ``NavidromeScreen`` card; the action
chosen there runs here, in one background thread at a time, with progress on
the bottom border of the player and Ctrl+X to cancel (``_cancel_navidrome_job``,
after the «Cancel it?» pop-up):

* upload YouTube Music's downloads (what `u` used to do directly);
* upload the local music folder (Local files provider);
* import into Navidrome a playlist by link, YouTube Music's local library or
  the Spotify account (``spt_tui.navidrome.navidrome_import``).

The entry is always in Library, whatever the active provider (Spotify,
Subsonic, YouTube Music, Local files): the job uses its OWN YouTube Music /
Local files instances (``_navidrome_provider``), so it does not depend on
``self.spotify`` and a provider switch (P) does not stop it. What cannot be
done here (no yt-dlp, no music folder, no Spotify credentials) is a note in
the card, not an error.
"""
from __future__ import annotations

import json
import os
import threading
import time
from typing import List, Optional

from ..ui.keymap import esc as rich_escape  # Textual-safe: escapes every "[" (A5/C5)

from .. import config
from ..lyrics import lyrics_embed
from ..navidrome import uploader
from ..config import logger
from ..i18n import t as _t

NAVIDROME_ENTRY = "Send to Navidrome"
REPORT_FILE = "navidrome_import_report.json"
PREV_REPORT_FILE = "navidrome_import_report.prev.json"     # the one a retry replaced


def _shown_url(url: str) -> str:
    """The WebDAV URL without any user:password@ part."""
    from urllib.parse import urlsplit, urlunsplit
    try:
        u = urlsplit(url or "")
        host = u.hostname or ""
        if u.port:
            host += f":{u.port}"
        return urlunsplit((u.scheme, host, u.path, "", ""))
    except ValueError:
        return ""


class UploadMixin:
    # -- the job's own providers ------------------------------------------ #
    # Send to Navidrome does not depend on the active provider: it keeps its
    # OWN instances of YouTube Music (search, yt-dlp download, its downloads)
    # and Local files (the music folder), created on first use and kept until
    # the app closes. A provider switch (P) closes the active provider, never
    # these, so a job keeps running; the downloads index is shared
    # (offline.shared_store), so both instances see the same marks.
    def _navidrome_provider_factory(self, name: str):
        """Overridable in tests. Raises (ProviderError) with the reason when
        ``name`` cannot be used here."""
        from .. import providers
        return providers.create_named(name)

    def _navidrome_provider(self, name: str):
        """``(provider, None)`` or ``(None, reason)``: the job's own ``name``."""
        cache = getattr(self, "_navidrome_provs", None)
        if cache is None:
            cache = self._navidrome_provs = {}
        prov = cache.get(name)
        if prov is not None:
            return prov, None
        try:
            prov = self._navidrome_provider_factory(name)
        except Exception as exc:
            logger.info("Send to Navidrome: %s not available (%s)", name, exc)
            return None, str(exc) or type(exc).__name__
        cache[name] = prov
        return prov, None

    def _navidrome_close(self) -> None:
        """App exit: release the job's own providers (mpv is never started)."""
        provs = list((getattr(self, "_navidrome_provs", None) or {}).values())
        self._navidrome_provs = {}
        for prov in provs:
            try:
                prov.close()
            except Exception:
                logger.debug("closing a Send to Navidrome provider failed", exc_info=True)

    # -- visibility / opening -------------------------------------------- #
    def _navidrome_visible(self) -> bool:
        """Always: what can be done is decided inside the card."""
        return True

    @staticmethod
    def _can_import_with(prov) -> bool:
        """Imports need YouTube Music's search and download."""
        caps = getattr(prov, "capabilities", None)
        return (prov is not None and getattr(caps, "can_import_from_spotify", False) is True
                and getattr(caps, "can_download", False) is True
                and callable(getattr(prov, "download_track_to", None)))

    def action_upload_navidrome(self) -> None:
        """`u`: the same card as Library > Send to Navidrome, on «Upload my downloads»."""
        self._open_navidrome(focus="downloads")

    def _navidrome_running_now(self) -> bool:
        th = getattr(self, "_navidrome_thread", None)
        return th is not None and th.is_alive()

    def _navidrome_actions(self):
        """``(actions, notes)`` for the card, from the job's own providers."""
        actions, notes = [], []
        yt, yt_why = self._navidrome_provider("ytmusic")
        st = getattr(yt, "offline", None) if yt is not None else None
        if st is not None and getattr(st, "tag_files", False):
            try:
                n = len(st.not_uploaded())
            except Exception:
                n = 0
            actions.append(("downloads", _t("Upload my YouTube Music downloads ({} not sent yet)", n)))
        loc, loc_why = self._navidrome_provider("local")
        if loc is not None and callable(getattr(loc, "upload_tracks", None)):
            actions.append(("local", _t("Upload my local music folder")))
        else:
            notes.append(_t("Local music folder: {}", loc_why or _t("not available")))
        n_retry = self._retryable_count()
        if n_retry and self._can_import_with(yt):
            actions.append(("retry", _t("Retry only the {} songs that failed in the last import", n_retry)))
        if self._can_import_with(yt):
            actions.append(("link", _t("Import a playlist by link (YouTube Music or Spotify)")))
            actions.append(("ytlib", _t("Import from my YouTube Music library (playlists, likes, albums, artists)")))
            from ..spotify import spotify_import as si
            if si.spotify_credentials_configured():
                actions.append(("spotify", _t("Import from my Spotify account (playlists, Liked, albums, artists)")))
            else:
                notes.append(_t("Importing from a Spotify account needs Spotify credentials (switch to spotify with P "
                                "once); public Spotify playlists work by link."))
        elif yt is None:
            notes.append(_t("YouTube Music downloads and imports: {}", yt_why or _t("not available")))
        else:
            notes.append(_t("YouTube Music downloads and imports need yt-dlp (pip install \"spt-tui[ytmusic]\")."))
        return actions, notes

    def _open_navidrome(self, focus: str = "") -> None:
        if self._navidrome_running_now():
            self._notify(self._job_busy_message(), warn=True)
            return
        settings, why = uploader.load_settings(config.LOCAL_CFG)
        actions, notes = self._navidrome_actions()
        if not actions:
            why = why or _t("Nothing can be sent from this computer: see the notes below.")
        server = ""
        if settings is not None:
            server = _t("WebDAV: {} · rescan and playlists: {}", _shown_url(settings["url"]),
                        _t("yes") if settings.get("scan") else _t("no (set the Subsonic server in Settings)"))
        from ..navidrome.navidrome_import import delete_temp_enabled
        from .navidrome_card import NavidromeScreen
        self.push_screen(NavidromeScreen(actions, server=rich_escape(server), error=rich_escape(why or ""),
                                         note=rich_escape("\n".join(notes)),
                                         delete_temp=delete_temp_enabled(config.LOCAL_CFG),
                                         focus=focus),
                         self._navidrome_answer)

    def _navidrome_answer(self, res) -> None:
        if not isinstance(res, dict):
            return
        from ..navidrome.navidrome_import import DELETE_TEMP_KEY, delete_temp_enabled
        if bool(res.get("delete_temp")) != delete_temp_enabled(config.LOCAL_CFG):
            if not isinstance(config.LOCAL_CFG, dict):
                config.LOCAL_CFG = {}
            config.LOCAL_CFG[DELETE_TEMP_KEY] = bool(res.get("delete_temp"))
            config.save_local_config(config.LOCAL_CFG)
        settings, why = uploader.load_settings(config.LOCAL_CFG)
        if settings is None:
            self._notify(f"[b]{rich_escape(why)}[/b]", warn=True, seconds=9.0)
            return
        action = res.get("action")
        if action == "downloads":
            self._start_upload_downloads(settings)
        elif action == "local":
            self._start_upload_local(settings)
        elif action == "link":
            self._navidrome_link(res.get("link") or "", settings, bool(res.get("delete_temp")))
        elif action == "retry":
            self._start_navidrome_retry(settings, bool(res.get("delete_temp")))
        elif action == "ytlib":
            self._navidrome_ytlib(settings, bool(res.get("delete_temp")))
        elif action == "spotify":
            self._navidrome_spotify(settings, bool(res.get("delete_temp")))

    # -- the one background job ----------------------------------------- #
    def _say(self, text: str, **kw) -> None:
        """Status line from a worker thread."""
        try:
            self.call_from_thread(lambda: self._notify(text, **kw))
        except Exception:
            if not getattr(self, "_closing", False):
                logger.debug("navidrome: UI update dropped")

    def _navidrome_stop(self) -> bool:
        ev = getattr(self, "_navidrome_cancel", None)
        return bool(getattr(self, "_closing", False) or (ev is not None and ev.is_set()))

    def _run_navidrome_job(self, target, *args) -> bool:
        # One long job at a time (an Import from Spotify too): they share the progress on the
        # player's border and Ctrl+X; two at once cleared each other's progress.
        if self._navidrome_running_now() or getattr(self, "_import_running", False):
            self._notify(self._job_busy_message(), warn=True)
            return False
        self._navidrome_cancel = threading.Event()

        def run():
            try:
                target(*args)
            except Exception as exc:
                logger.exception("navidrome job crashed")
                self._say(_t("[b]Upload failed:[/b] {}", type(exc).__name__), warn=True, seconds=9.0)
            finally:
                self._job_clear_threadsafe()
        self._navidrome_thread = threading.Thread(target=run, name="spt-upload", daemon=True)
        self._navidrome_thread.start()
        try:
            self._start_live_refresh()       # §4.6: views refresh on their own while it runs
        except Exception:
            logger.debug("live refresh not started", exc_info=True)
        return True

    def _cancel_navidrome_job(self) -> bool:
        """Ctrl+X (confirmed) while a Navidrome job runs: stop it after the current song."""
        ev = getattr(self, "_navidrome_cancel", None)
        if self._navidrome_running_now() and ev is not None and not ev.is_set():
            ev.set()
            self._job_bar(_t("Stopping after this song… (what is on the server stays; run it again to resume)"),
                          cancellable=False)
            return True
        return False

    @staticmethod
    def _webdav(settings: dict):
        return uploader.WebDAVClient(settings["url"], settings["user"], settings["password"])

    @staticmethod
    def _scan_fn(settings: dict):
        sc = settings.get("scan")
        return (lambda: uploader.start_scan(sc["url"], sc["user"], sc["password"])) if sc else None

    # -- uploads ---------------------------------------------------------- #
    def _start_upload_downloads(self, settings: dict) -> None:
        prov, why = self._navidrome_provider("ytmusic")
        st = getattr(prov, "offline", None) if prov is not None else None
        if st is None or not getattr(st, "tag_files", False):
            self._notify(_t("[b]YouTube Music downloads are not available:[/b] {}",
                            rich_escape(why or _t("yt-dlp is not installed"))), warn=True)
            return
        pending = st.not_uploaded()
        if not pending and not st.ids():
            self._notify(_t("[b]You have no downloads yet.[/b] Download songs first (Library > Downloaded), "
                            "or use another option of this window."), warn=True, seconds=8.0)
            return
        # B19 (2026-12-02): with nothing pending the job still runs: it asks the server whether the
        # songs marked as sent are still there (a library deleted on the NAS was never sent again).
        if self._run_navidrome_job(self._upload_worker, prov, st, settings):
            self._job_bar(_t("Uploading {} song(s) to Navidrome…", len(pending)) if pending
                          else _t("Checking which songs Navidrome still has…"))

    def _start_upload_local(self, settings: dict) -> None:
        prov, why = self._navidrome_provider("local")
        if prov is None or not callable(getattr(prov, "upload_tracks", None)):
            self._notify(_t("[b]The local music folder is not available:[/b] {}",
                            rich_escape(why or _t("not available"))), warn=True)
            return
        if self._run_navidrome_job(self._upload_local_worker, prov, settings):
            self._job_bar(_t("Reading your music folder…"))

    def _upload_local_worker(self, prov, settings: dict) -> None:
        tracks = prov.upload_tracks(should_stop=self._navidrome_stop)
        if self._navidrome_stop():
            self._say(_t("[b]Upload cancelled.[/b]"), warn=True)
            return
        src = uploader.LocalUploadSource(tracks, uploader.UploadRegistry(settings["url"]))
        self._upload_worker(prov, src, settings,
                            nothing=_t("[b]Nothing to upload:[/b] every file of your music folder is already on Navidrome."))

    def _upload_worker(self, prov, st, settings: dict, nothing: str = "") -> None:
        say = self._say
        try:
            untagged = getattr(st, "untagged", None)
            pending_tags = len(untagged()) if callable(untagged) and getattr(st, "tag_files", False) else 0
            if pending_tags:
                # Older downloads are still bare .webm: tag/remux them first (lookups online),
                # otherwise the server could not read what we send.
                say(_t("[b]Preparing {} song(s)[/b] (tags and cover) before uploading…", pending_tags))
                backfill = getattr(prov, "offline_backfill", None)
                if callable(backfill):
                    last_prep = [0.0]

                    def prep(n, total):
                        if time.time() - last_prep[0] > 1.0:
                            last_prep[0] = time.time()
                            say(_t("[b]Preparing {}/{}[/b] (tags and cover, looked up online; slow the first time)…", n, total))
                    backfill(should_stop=self._navidrome_stop, progress=prep)
            client = self._webdav(settings)
            client.check()
            # B19: the «sent» marks are a cache; files deleted on the server are pending again.
            uploader.forget_missing(st, client, should_stop=self._navidrome_stop)
            if not st.not_uploaded():
                say(nothing or _t("[b]Nothing to upload:[/b] every download is already on Navidrome."))
                return
            scan = self._scan_fn(settings)
            last = [0.0]

            def progress(n, total, rel):
                if time.time() - last[0] > 1.5:
                    last[0] = time.time()
                    self._job_bar_threadsafe(_t("Uploading {}/{}: {}", n, total, rel))
            res = uploader.upload_pending(st, client, scan=scan, progress=progress, should_stop=self._navidrome_stop,
                                           lyrics=lyrics_embed.with_lyrics)
        except uploader.UploadError as exc:
            say(_t("[b]Upload failed:[/b] {}", rich_escape(str(exc))), warn=True, seconds=9.0)
            return
        except Exception as exc:
            logger.exception("upload crashed")
            say(_t("[b]Upload failed:[/b] {}", type(exc).__name__), warn=True, seconds=9.0)
            return
        msg = _t("[b]Upload finished:[/b] {} sent", res['uploaded'])
        if self._navidrome_stop() and not getattr(self, "_closing", False):
            msg = _t("[b]Upload cancelled:[/b] {} sent", res['uploaded'])
        if res["skipped"]:
            msg += _t(", {} already there", res['skipped'])
        if res.get("not_ready"):
            msg += _t(", {} not ready yet (could not tag them; press u again)", res['not_ready'])
        if res["failed"]:
            msg += _t(", {} failed ({})", len(res['failed']), rich_escape(res['failed'][0][1]))
        if scan is None and (res["uploaded"] or res["skipped"]):
            msg += _t(". Set the Subsonic server in Settings so Navidrome rescans by itself; otherwise rescan from its web")
        elif res["uploaded"] or res["skipped"]:
            msg += _t(", Navidrome is rescanning") if res["scanned"] else _t(", but Navidrome did not accept the rescan")
        say(msg + ".", warn=bool(res["failed"]) or bool(res.get("not_ready")) or (scan is not None and not res["scanned"]), seconds=9.0)

    # -- imports into Navidrome ------------------------------------------ #
    def _navidrome_link(self, raw: str, settings: dict, delete_temp: bool) -> None:
        from ..spotify import spotify_export as se
        from ..spotify import spotify_import as si
        if se.looks_like_export(raw):
            self._navidrome_export(raw, settings, delete_temp)
            return
        kind, ref = si.classify_import_input(raw)
        if kind == "youtube":
            from ..providers.ytmusic import parse_playlist_id
            pid = parse_playlist_id(raw)
            if not pid:
                self._notify(_t("[b]That YouTube link is not a playlist.[/b]"), warn=True)
                return
            self._start_navidrome_import([{"kind": "yt_playlist", "id": pid}], settings, delete_temp)
        elif kind == "spotify_playlist":
            self._start_navidrome_import([{"kind": "playlist", "id": ref}], settings, delete_temp, link=ref)
        elif kind == "spotify_other":
            self._notify(_t("[b]That is a Spotify {} link.[/b] Only playlist links can be imported; for albums or "
                            "artists use «Import from my Spotify account».", rich_escape(str(ref))), warn=True, seconds=9.0)
        else:
            self._notify(_t("[b]That is not a YouTube Music or Spotify playlist link[/b], nor a file with your Spotify "
                            "playlists (Spotify's data export or Exportify's ZIP)."), warn=True, seconds=9.0)

    def _navidrome_ytlib(self, settings: dict, delete_temp: bool) -> None:
        prov, why = self._navidrome_provider("ytmusic")
        if not self._can_import_with(prov):
            self._notify(_t("[b]Importing needs YouTube Music:[/b] {}", rich_escape(why or _t("yt-dlp is not installed"))),
                         warn=True)
            return
        try:
            n_liked = len((prov.saved_tracks(limit=None) or {}).get("items") or [])
            n_alb = len((prov.saved_albums(limit=None) or {}).get("items") or [])
            n_art = len((prov.followed_artists(limit=None) or {}).get("items") or [])
            pls = [p for p in (prov.user_playlists(limit=None) or {}).get("items") or [] if isinstance(p, dict)]
        except Exception as exc:
            logger.exception("Navidrome: reading the YouTube Music library failed")
            self._notify(_t("[b]Could not read the YouTube Music library:[/b] {}", type(exc).__name__), warn=True)
            return
        options = [(_t("Liked Songs ({})", n_liked), "yt_liked"),
                   (_t("Saved Albums ({})", n_alb), "yt_albums"),
                   (_t("Saved Artists ({}): starred if already on the server", n_art), "yt_artists")]
        self._navidrome_pls = {}
        for p in pls:
            key = f"ytpl:{p.get('id')}"
            self._navidrome_pls[key] = {"kind": "yt_playlist", "id": p.get("id"), "name": p.get("name") or ""}
            from .playlist_dialogs import playlist_track_count
            n = playlist_track_count(p)
            label = rich_escape(str(p.get("name") or ""))
            options.append((_t("Playlist: {} ({})", label, n) if n else _t("Playlist: {}", label), key))
        self._open_navidrome_selection(options, _t("From YouTube Music"), settings, delete_temp, source=None)

    def _navidrome_spotify(self, settings: dict, delete_temp: bool) -> None:
        from ..spotify import spotify_import as si
        if not si.spotify_token_cached():
            self._notify(f"[b]{rich_escape(_t(si.NO_TOKEN_HELP))}[/b]", warn=True, seconds=12.0)
            return
        self._navidrome_choose(lambda: si.SpotifySource(self._spotify_reader_factory()),
                               _t("From Spotify (matched on YouTube Music)"), settings, delete_temp)

    def _navidrome_export(self, path: str, settings: dict, delete_temp: bool) -> None:
        """Spotify's data export or Exportify's ZIP (spt_tui/spotify/spotify_export.py): no Spotify app nor
        request. The ids are the file's own, so a playlist sent before from the Spotify account is not
        recognised as the same one: said in the window."""
        from ..spotify.spotify_export import ExportSource
        prov, why = self._navidrome_provider("ytmusic")
        if not self._can_import_with(prov):
            self._notify(_t("[b]Importing needs YouTube Music:[/b] {}", rich_escape(why or _t("yt-dlp is not installed"))),
                         warn=True)
            return
        self._navidrome_choose(lambda: ExportSource.from_path(path),
                               _t("From a file with your Spotify playlists (matched on YouTube Music). A playlist you "
                                  "already sent from your account is created again."), settings, delete_temp)

    def _navidrome_choose(self, reader, step: str, settings: dict, delete_temp: bool) -> None:
        """Read a Spotify source in a worker (``reader()``) and open the window to choose from it."""
        from .playlist_dialogs import open_reading
        card = open_reading(self, _t("☁ Import into Navidrome"), _t("Reading your Spotify library (it is only read)…"),
                            lambda: self._notify(_t("[b]Import cancelled.[/b]")))
        if card is None:
            self._notify(_t("[b]Reading your Spotify library[/b] (read-only)…"), sticky=True)

        def worker():
            try:
                source = reader()
                summary = source.summary()
            except Exception as exc:
                logger.warning("Navidrome: reading Spotify failed", exc_info=True)
                if card is not None:
                    if card.over:
                        return
                    self.call_from_thread(card.finish)
                self._say(_t("[b]Could not read your Spotify library:[/b] {}", rich_escape(str(exc) or type(exc).__name__)),
                          warn=True, seconds=10.0)
                return

            def show():
                options = [(_t("Liked Songs ({})", summary.get('liked', 0)), "liked"),
                           (_t("Saved Albums ({})", summary.get('albums', 0)), "albums"),
                           (_t("Followed Artists ({}): starred if already on the server", summary.get('artists', 0)), "artists")]
                self._navidrome_pls = {}
                for p in summary.get("playlists") or []:
                    key = f"pl:{p['id']}"
                    self._navidrome_pls[key] = {"kind": "playlist", "id": p["id"], "name": p.get("name") or "",
                                                "snapshot": p.get("snapshot") or ""}
                    options.append((_t("Playlist: {} ({})", rich_escape(str(p.get('name') or '')), p.get('total', 0)), key))
                if len(getattr(self, "screen_stack", ()) or ()) > 1:
                    self._notify(_t("[b]Your Spotify library is read.[/b] Open Send to Navidrome again to choose."), warn=True)
                    return
                self._notify(_t("[b]Choose what to send[/b] in the window."))
                self._open_navidrome_selection(options, step, settings, delete_temp, source=source)
            try:
                self.call_from_thread(show if card is None else lambda: card.finish(show))
            except Exception:
                logger.debug("navidrome selection paint dropped")
        threading.Thread(target=worker, daemon=True).start()

    def _open_navidrome_selection(self, options, step: str, settings: dict, delete_temp: bool, source) -> None:
        from .playlist_dialogs import ImportSpotifyScreen
        scr = ImportSpotifyScreen(options, "Navidrome", title=_t("☁ Import into Navidrome"), step=step,
                                  text=_t("Each song is downloaded from YouTube Music (unless you already downloaded "
                                          "it or the server has it), uploaded, and the playlist is created on "
                                          "Navidrome. Long imports can be stopped with Ctrl+X and resumed later."))

        def answer(chosen):
            if not chosen:
                return
            sel = []
            for k in chosen:
                if k in getattr(self, "_navidrome_pls", {}):
                    sel.append(dict(self._navidrome_pls[k]))
                else:
                    sel.append({"kind": k})
            # Playlists first, then the library sections (as Import from Spotify); artists LAST: an
            # artist is only starred when the server has songs of theirs, so the songs go up first.
            sel.sort(key=lambda s: 0 if s["kind"] in ("playlist", "yt_playlist")
                     else (2 if s["kind"] in ("artists", "yt_artists") else 1))
            self._start_navidrome_import(sel, settings, delete_temp, source=source)
        self.push_screen(scr, answer)

    # Overridable in tests: the pieces of an import.
    def _navidrome_api_factory(self, settings: dict):
        sc = settings.get("scan")
        if not sc:
            return None
        from ..navidrome.navidrome import NavidromeAPI
        return NavidromeAPI(sc["url"], sc["user"], sc["password"])

    def _youtube_consents(self, then) -> bool:
        """An import into Navidrome finds the songs on YouTube Music, saves their audio and copies
        it to a server: three notices first (spt_tui/privacy/consent.py), the last one its own (copies of
        many songs at once). True when all were already accepted."""
        from ..privacy import consent
        keys = (consent.YTMUSIC, consent.YOUTUBE_DOWNLOADS, consent.YOUTUBE_TO_SERVER)
        if all(consent.accepted(k) for k in keys):
            return True
        ask = getattr(self, "_with_consent", None)
        if callable(ask):
            ask(keys[0], lambda: ask(keys[1], lambda: ask(keys[2], then)))
        return False

    def _start_navidrome_import(self, selection: List[dict], settings: dict, delete_temp: bool, *,
                                source=None, link: Optional[str] = None) -> None:
        if not self._youtube_consents(lambda: self._start_navidrome_import(
                selection, settings, delete_temp, source=source, link=link)):
            return
        prov, why = self._navidrome_provider("ytmusic")
        if not self._can_import_with(prov):
            self._notify(_t("[b]Importing needs YouTube Music:[/b] {}", rich_escape(why or _t("yt-dlp is not installed"))),
                         warn=True)
            return
        if self._run_navidrome_job(self._navidrome_import_worker, prov, selection, settings,
                                   delete_temp, source, link):
            self._job_bar(_t("Importing into Navidrome… (a later run resumes)"))

    @staticmethod
    def _read_navidrome_report() -> Optional[dict]:
        import os
        try:
            with open(os.path.join(config.CACHE_DIR, REPORT_FILE), encoding="utf-8") as fh:
                data = json.load(fh)
            return data if isinstance(data, dict) else None
        except (OSError, ValueError):
            return None

    def _retryable_count(self) -> int:
        from ..navidrome.navidrome_import import count_retryable
        return count_retryable(self._read_navidrome_report())

    def _start_navidrome_retry(self, settings: dict, delete_temp: bool) -> None:
        """Send again ONLY the songs that failed in the last import (the report keeps them)."""
        from ..navidrome.navidrome_import import retry_items
        items = retry_items(self._read_navidrome_report())
        if not items:
            self._notify(_t("[b]Nothing to retry:[/b] the last import has no failed songs."), warn=True)
            return
        if not self._youtube_consents(lambda: self._start_navidrome_retry(settings, delete_temp)):
            return
        prov, why = self._navidrome_provider("ytmusic")
        if not self._can_import_with(prov):
            self._notify(_t("[b]Importing needs YouTube Music:[/b] {}", rich_escape(why or _t("yt-dlp is not installed"))),
                         warn=True)
            return
        if self._run_navidrome_job(self._navidrome_import_worker, prov, [], settings, delete_temp, None, None, items):
            self._job_bar(_t("Retrying the failed songs… (Ctrl+X stops it)"))

    def _navidrome_import_worker(self, prov, selection, settings, delete_temp, source, link, retry=None) -> None:
        from ..navidrome.navidrome_import import (NavidromeImporter, suffix_same_name_enabled, parallel_downloads,
                                        progressive_every)
        if link:
            # A Spotify playlist by link: official Web API with the user's own app (as Import Playlists does).
            from ..spotify.spotify_link import LinkSource
            try:
                source = LinkSource(self._spotify_link_reader())
                info = source.load(link)
                selection = [{"kind": "playlist", "id": info["id"], "name": info.get("name") or ""}]
            except Exception as exc:
                from ..spotify import spotify_import as si
                self._say(f"[b]{rich_escape(si.describe_link_error(exc))}[/b]", warn=True, seconds=10.0)
                return
        last = [0.0]

        def progress(msg: str) -> None:
            if time.time() - last[0] > 0.7:
                last[0] = time.time()
                self._job_bar_threadsafe(msg)
        try:
            dav = self._webdav(settings)
            dav.check()
        except uploader.UploadError as exc:
            self._say(_t("[b]Upload failed:[/b] {}", rich_escape(str(exc))), warn=True, seconds=9.0)
            return
        sc = settings.get("scan") or {}
        from ..providers.subsonic import offline_store_for
        imp = NavidromeImporter(prov, dav, uploader.UploadRegistry(settings["url"]),
                                server_store=offline_store_for(sc.get("url") or "", sc.get("user") or ""),
                                api=self._navidrome_api_factory(settings), delete_temp=delete_temp,
                                source=source, progress=progress, cancel=self._navidrome_cancel,
                                suffix_same_name=suffix_same_name_enabled(config.LOCAL_CFG),
                                parallel=parallel_downloads(config.LOCAL_CFG),
                                progressive_every=progressive_every(config.LOCAL_CFG),
                                matcher=getattr(self, "_import_matcher_factory", lambda p: None)(prov))
        result = imp.run(selection, retry=retry)
        if retry is not None:
            result["retry"] = True
            # The report being retried is kept next to the new one (the new one only has what was
            # retried; the songs a stopped retry never reached are carried over by the importer).
            self._keep_previous_navidrome_report()
        self._write_navidrome_report(result)
        try:
            self.call_from_thread(self._show_navidrome_result, result)
        except Exception:
            logger.debug("navidrome result paint dropped")

    @staticmethod
    def _keep_previous_navidrome_report() -> Optional[str]:
        """Copy the current report to ``navidrome_import_report.prev.json`` (never raises)."""
        import os
        import shutil
        src = os.path.join(config.CACHE_DIR, REPORT_FILE)
        dst = os.path.join(config.CACHE_DIR, PREV_REPORT_FILE)
        try:
            if os.path.isfile(src):
                shutil.copyfile(src, dst)
                return dst
        except OSError:
            logger.warning("could not keep the previous Navidrome import report", exc_info=True)
        return None

    @staticmethod
    def _write_navidrome_report(result: dict) -> Optional[str]:
        import os
        from ..library.local_library import atomic_write_json
        path = os.path.join(config.CACHE_DIR, REPORT_FILE)
        try:
            data = dict(result, finished_at=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()))
            json.dumps(data)
            atomic_write_json(path, data, indent=1)
            result["report"] = path
            return path
        except Exception:
            logger.exception("could not write the Navidrome import report")
            return None

    _REFRESHABLE_VIEWS = ("playlist", "liked", "albums", "artists", "server")

    def _refresh_after_navidrome(self, result: dict) -> None:
        """UI thread. An import made playlists / stars on the server: reload what the app shows.
        With Navidrome as the active provider: forget its caches, reload the sidebar playlists and the
        open Library / playlist / liked view, and revalidate the hearts. With another provider active
        (the usual case: the import reads YouTube Music or Spotify) only the saved Navidrome list is
        dropped, so the next switch to it shows the new playlists."""
        s = result.get("summary") or {}
        if not any(it.get("result") for it in result.get("items") or []) and not s.get("uploaded"):
            return
        prov = getattr(self, "spotify", None)
        if getattr(prov, "name", "") != "subsonic":
            try:
                os.remove(os.path.join(config.CACHE_DIR, "playlists_cache_subsonic.json"))
            except OSError:
                pass
            return
        try:
            prov.invalidate_caches()
        except Exception:
            logger.debug("subsonic cache reset failed", exc_info=True)
        self._force_revalidate_likes_once = True
        threading.Thread(target=lambda: self._load_playlists(force=True), daemon=True).start()
        rv = getattr(self, "_right_view", None)
        if rv and (rv[0] in self._REFRESHABLE_VIEWS or str(rv[0]).startswith("server_")):
            try:
                self.action_refresh()
            except Exception:
                logger.debug("refresh after import failed", exc_info=True)

    def _show_navidrome_result(self, result: dict) -> None:
        try:
            self._refresh_after_navidrome(result)
        except Exception:
            logger.exception("refresh after the Navidrome import failed")
        s = result.get("summary") or {}
        if result.get("aborted"):
            head = _t("Navidrome import stopped: {}", result["aborted"])
        elif result.get("cancelled"):
            head = _t("Navidrome import cancelled (what is on the server stays; run it again to resume)")
        else:
            head = _t("Navidrome import finished")
        line = _t("{} uploaded ({} from your downloads), {} already there, {} not matched, {} failed",
                  s.get("uploaded", 0), s.get("from_downloads", 0), s.get("already", 0) + s.get("on_server", 0),
                  s.get("not_matched", 0), s.get("failed", 0) + s.get("not_ready", 0))
        if s.get("fail_reasons"):
            from ..youtube import download_reasons
            line += " (" + download_reasons.summarize(s["fail_reasons"]) + ")"
        if s.get("deleted_temp"):
            line += _t(", {} temporary copies deleted", s["deleted_temp"])
        if s.get("kept_in_downloads"):
            line += _t(", {} kept in YouTube Music's Downloaded", s["kept_in_downloads"])
        if s.get("in_server_downloads"):
            line += _t(", {} also in Navidrome's Downloaded (Subsonic, offline)", s["in_server_downloads"])
        if s.get("kept_temp"):
            line += _t(", {} kept in the temporary folder (Downloaded is full: raise the limit in Settings)", s["kept_temp"])
        if s.get("missing_on_server"):
            line += _t(", {} not found on the server yet (run it again after the scan)", s["missing_on_server"])
        from ..navidrome.navidrome_import import count_retryable
        n_retry = count_retryable(result)
        if n_retry:
            line += _t(" · {} songs can be retried: open Send to Navidrome (u) and choose Retry", n_retry)
        results = [f"{it.get('name')}: {it.get('result')}" for it in result.get("items") or [] if it.get("result")]
        if results:
            line += " · " + " · ".join(results[:3])
        self._notify(f"[b]{rich_escape(head)}:[/b] {rich_escape(line)}",
                     warn=bool(result.get("aborted") or result.get("cancelled") or s.get("failed")), seconds=15.0)
        self._offer_review_after_navidrome(result)

    def _offer_review_after_navidrome(self, result: dict) -> None:
        """S7 (2026-11-26): doubtful songs met by this run open the review card
        (as after Import from Spotify); after Ctrl+X / a stop only the pointer."""
        from .match_review import REVIEW_AFTER_NAVIDROME
        s = result.get("summary") or {}
        n = int(s.get("doubtful") or 0) + int(s.get("to_review") or 0)
        offer = getattr(self, "_offer_after_navidrome", None)
        if not n or not callable(offer):
            return
        try:
            offer(n, REVIEW_AFTER_NAVIDROME and not (result.get("cancelled") or result.get("aborted")))
        except Exception:
            logger.exception("offering the review of doubtful matches failed")
