"""'Import from Spotify' view: pick what to import, run it in the background.

Visible (Library menu entry and an entry in the provider picker) when the
active provider can take an import (``can_import_from_spotify``: YouTube
Music, local files). Three ways in (``ImportMethodScreen``): Exportify, a web
page that needs no Spotify app (spt_tui/spotify/exportify.py), the user's own
Spotify app, or Spotify's data export. Reading Spotify is read-only
(see spt_tui.spotify.spotify_import); the active provider is never touched.

``_sync_spotify_playlists``: optional (Settings > Providers), at start, the
playlists imported from the user's own account that changed in Spotify.
"""

from __future__ import annotations

import threading
import time
from typing import List, Optional

from textual.app import ComposeResult
from textual.containers import Vertical
from textual.screen import ModalScreen
from textual.widgets import OptionList, Static
from textual.widgets.option_list import Option

from ..ui.keymap import esc as rich_escape  # Textual-safe: escapes every "[" (A5/C5)

from .. import config
from ..spotify import spotify_import as si
from ..config import logger, warn_ignored
from ..i18n import t as _t

IMPORT_ENTRY = "Import from Spotify"
PICKER_IMPORT_ID = "__import_from_spotify__"
RECHECK_KEY = "recheck_old"


SYNC_KEY = "spotify_sync_on_start"


class ImportMethodScreen(ModalScreen):
    """How to bring the Spotify playlists over. Dismisses with "exportify", "app", "export" or None."""

    BINDINGS = [("escape", "cancel", _t("Cancel"))]
    DEFAULT_CSS = """
    ImportMethodScreen { align: center middle; background: $background 70%; }
    #method_card { width: 88; max-width: 96%; height: auto; max-height: 96%; border: round $primary;
        border-title-color: $primary; border-title-style: bold; background: $surface; padding: 1 2; }
    #method_options { height: auto; border: round $panel-lighten-2; background: $surface; padding: 0 1; }
    #method_options:focus { border: round $primary; }
    #method_options > .option-list--option-highlighted { background: $primary 30%; }
    #method_hint { margin-top: 1; color: $text-muted; background: $panel; padding: 0 1; }
    """

    def __init__(self, app_ready: bool):
        super().__init__()
        self._app_ready = app_ready

    def compose(self) -> ComposeResult:
        def opt(name: str, desc: str, oid: str) -> Option:
            return Option(f"[b]{rich_escape(name)}[/b]\n  [$text-muted]{rich_escape(desc)}[/]", id=oid)
        ways = [opt(_t("Quick, with the browser (Exportify)"),
                    _t("Any account, no Spotify app: sign in on a web page, press «Export All» and come back. "
                       "spt-tui picks the file up by itself."), "exportify"),
                opt(_t("With my Spotify app"),
                    _t("Reads your account directly; also liked songs, albums and artists.") if self._app_ready else
                    _t("Needs your own Spotify developer app (Premium accounts only)."), "app"),
                opt(_t("From Spotify's data export"),
                    _t("The ZIP Spotify mails you (Account › Privacy › Download your data; takes some days)."), "export")]
        if self._app_ready:
            ways[0], ways[1] = ways[1], ways[0]
        card = Vertical(OptionList(*ways, id="method_options"),
                        Static(_t("↑↓ choose  ·  Enter continue  ·  Esc cancel"), id="method_hint"), id="method_card")
        card.border_title = _t("⇪ Import from Spotify")
        yield card

    # A second Enter right after the one that opened it chose the first way, unseen.
    SETTLE_S = 0.25

    def on_mount(self) -> None:
        self._opened_at = time.monotonic()
        self.query_one("#method_options", OptionList).focus()

    def on_option_list_option_selected(self, event: OptionList.OptionSelected) -> None:
        event.stop()
        if time.monotonic() - self._opened_at < self.SETTLE_S:
            return
        self.dismiss(event.option.id)

    def action_cancel(self) -> None:
        self.dismiss(None)


class SpotifyImportMixin:
    # Overridable in tests: () -> read-only spotipy-like client.
    _spotify_reader_factory = staticmethod(si.default_spotify_reader)

    def _spotify_import_supported(self) -> bool:
        """The active provider explicitly supports it (objects without
        capabilities — test fakes, Spotify — do not)."""
        caps = getattr(getattr(self, "spotify", None), "capabilities", None)
        return bool(getattr(caps, "can_import_from_spotify", False) is True)

    # Overridable in tests: () -> a read-only Spotify client for links, with the user's OWN app
    # (spt_tui.spotify.spotify_link.official_reader; the anonymous scraper was removed on 2026-12-02).
    @staticmethod
    def _spotify_link_reader():
        from ..spotify.spotify_link import official_reader
        return official_reader()

    def _import_link_dispatch(self, raw: str) -> bool:
        """Library > Import Playlists: route what was pasted according to the active provider.
        Returns True when handled here; False lets the original flow (follow a playlist by id) run."""
        if self._spotify_import_supported():
            from ..spotify import spotify_export as se
            if se.looks_like_export(raw):
                self._import_from_export(raw, asked_now=True)
                return True
        kind, ref = si.classify_import_input(raw)
        name = getattr(getattr(self, "spotify", None), "name", "")
        if self._spotify_import_supported():                     # ytmusic: can copy Spotify playlists
            if kind == "spotify_playlist":
                self._import_playlist_from_link(ref)
                return True
            if kind == "spotify_other":
                self._notify(_t("[b]That is a Spotify {} link.[/b] Import Playlists takes playlist links; for albums or "
                                "artists use 'Import from Spotify' (needs your own Spotify developer app).", rich_escape(str(ref))), warn=True, seconds=9.0)
                return True
            return False
        if name == "spotify" and kind == "youtube":
            self._notify(_t("[b]That is a YouTube link.[/b] This provider adds Spotify playlists. Press P and "
                         "choose ytmusic to import YouTube Music playlists."), warn=True, seconds=9.0)
            return True
        return False

    def _import_playlist_from_link(self, pid: str) -> None:
        """Read a Spotify playlist by link (official Web API, the user's own app) and import it as a
        local playlist."""
        if getattr(self, "_import_running", False) or getattr(self, "_import_link_busy", False):
            self._notify(self._job_busy_message(), warn=True)
            return
        self._import_link_busy = True
        self._notify(_t("[b]Reading the Spotify playlist…[/b]"), sticky=True)
        rv0 = getattr(self, "_right_view", None)
        view0 = tuple(rv0[:3]) if isinstance(rv0, tuple) and len(rv0) >= 3 else None

        def failed(exc: Exception) -> None:
            self._import_link_busy = False
            logger.warning("import by link failed: %s: %s", type(exc).__name__, exc)
            self._notify(f"[b]{rich_escape(si.describe_link_error(exc))}[/b]", warn=True, seconds=10.0)

        asked = getattr(self, "spotify", None)

        def worker():
            from ..spotify.spotify_link import LinkSource
            try:
                src = LinkSource(self._spotify_link_reader())
                info = src.load(pid)
            except Exception as exc:
                try:
                    self.call_from_thread(failed, exc)
                except Exception:
                    logger.debug("link import error paint dropped")
                return

            def go() -> None:
                self._import_link_busy = False
                if self.spotify is not asked:
                    return              # P pressed while reading: the new provider did not ask for it
                key = f"pl:{info['id']}"
                self._import_playlists = {key: info}
                if info["partial"]:
                    self._notify(_t("[b]Only {} of {} songs could be read.[/b] Import it again later to complete it.", info['read'], info['total']), warn=True, seconds=8.0)
                elif info["skipped"]:
                    self._notify(_t("[b]{} songs read; {} items (podcast episodes or local files) are skipped.[/b]", info['read'], info['skipped']), seconds=6.0)
                # Reading can take seconds: if the user went elsewhere meanwhile, the
                # import still runs (status line) but does not take the panel (F3E-8).
                rv = getattr(self, "_right_view", None)
                here = view0 is not None and isinstance(rv, tuple) and tuple(rv[:3]) == view0
                self._start_spotify_import([key], source=src, take_panel=here)
            try:
                self.call_from_thread(go)
            except Exception:
                self._import_link_busy = False
                logger.debug("link import start dropped")
        threading.Thread(target=worker, daemon=True).start()

    def _import_from_export(self, path: str, reader=None, asked_now: bool = False) -> None:
        """Spotify's «Download your data» export (ZIP / folder / JSON) or Exportify's ZIP: a file on this
        computer, no Spotify API (spt_tui/spotify/spotify_export.py). Opens the same choice as Import from
        Spotify. ``reader``: builds the source when it is not one file at ``path`` (Exportify's CSVs)."""
        if getattr(self, "_import_running", False) or getattr(self, "_import_reading", False):
            self._notify(self._job_busy_message(), warn=True)
            return
        self._import_reading = True
        mark = self._input_mark()
        # Exportify's files (``reader``, or found by the watcher) come when they come: no window for them.
        card = self._import_reading_card(_t("[b]Reading your Spotify data export…[/b] (a file on this computer; "
                                            "nothing is sent to Spotify)")) if asked_now else None
        if card is None:
            self._notify(_t("[b]Reading your Spotify data export…[/b] (a file on this computer; nothing is sent to Spotify)"),
                         seconds=20.0)

        def worker():
            from ..spotify import spotify_export as se
            try:
                source = reader() if reader is not None else se.ExportSource.from_path(path)
                summary = source.summary()
            except Exception as exc:
                logger.warning("Spotify data export not read: %s", exc)
                msg = str(exc) if isinstance(exc, se.ExportError) else type(exc).__name__
                try:
                    self.call_from_thread(self._import_read, card, lambda: self._show_import_read_error(msg))
                except Exception:
                    warn_ignored()
                return
            try:
                self.call_from_thread(self._import_read, card, lambda: self._show_import_selection(
                    source, summary, mark if card is None else None, True))
            except Exception:
                logger.debug("import selection paint dropped")
        threading.Thread(target=worker, daemon=True).start()

    def _spotify_import_visible(self) -> bool:
        return self._spotify_import_supported()

    # ------------------------------------------------------------------ #
    # Exportify
    # ------------------------------------------------------------------ #
    def action_import_spotify_menu(self) -> None:
        """Library > Import from Spotify: ask which way, then go."""
        if getattr(self, "_import_running", False):
            self._notify(self._job_busy_message(), warn=True)
            return
        if not self._spotify_import_supported():
            self.action_import_from_spotify()         # says why not
            return

        if any(isinstance(s, ImportMethodScreen) for s in self.screen_stack):
            return

        def answer(way) -> None:
            if way == "exportify":
                from ..privacy import consent
                self._with_consent(consent.EXPORTIFY, self._start_exportify)
            elif way == "app":
                self.action_import_from_spotify()
            elif way == "export":
                self._open_import_playlists()
        self.push_screen(ImportMethodScreen(si.spotify_credentials_configured() and si.spotify_token_cached()), answer)

    def _start_exportify(self) -> None:
        """Open Exportify and wait, in a worker, for the file it saves."""
        from ..spotify import exportify
        folder = exportify.downloads_dir()
        if folder is None:
            self._notify(_t("[b]No Downloads folder found.[/b] Save Exportify's file and type its path in "
                            "Library › Import Playlists."), warn=True, seconds=12.0)
            self._open_url_in_browser(exportify.URL)
            return
        old = getattr(self, "_exportify_stop", None)
        if old is not None:
            old.set()                    # asked again: one watcher at a time
        stop = self._exportify_stop = threading.Event()
        watcher = exportify.DownloadWatcher(folder)      # before the page: what is there now is not it
        prov = self.spotify
        if self._open_url_in_browser(exportify.URL):
            self._notify(_t("[b]Exportify is open in your browser.[/b] Sign in and press «Export All» (or export just the "
                            "playlists you want). Waiting for the file in {}…", rich_escape(folder)), seconds=60.0)
        else:
            self._notify(_t("[b]Open this page:[/b] {} and press «Export All». Waiting for the file in {}…",
                            exportify.URL, rich_escape(folder)), warn=True, seconds=60.0)

        def over() -> bool:
            return stop.is_set() or bool(getattr(self, "_closing", False)) or self.spotify is not prov

        def worker() -> None:
            files = watcher.wait(over)
            if stop.is_set() or getattr(self, "_closing", False):
                return
            try:
                if files:
                    self.call_from_thread(self._import_exportify_files, files)
                elif self.spotify is prov:
                    self.call_from_thread(self._notify, _t("[b]No file from Exportify.[/b] Open Import from Spotify "
                                                           "again, or type its path in Library › Import Playlists."),
                                          warn=True)
            except Exception:
                logger.debug("exportify: result dropped (app closing?)", exc_info=True)
        threading.Thread(target=worker, daemon=True, name="spt-exportify").start()

    def _import_exportify_files(self, files: List[str]) -> None:
        from ..spotify.spotify_export import ExportSource
        zips = [f for f in files if f.lower().endswith(".zip")]
        self._import_from_export(zips[-1] if zips else "",
                                 None if zips else (lambda: ExportSource.from_csv(files)))

    # ------------------------------------------------------------------ #
    # Refresh at start (off by default)
    # ------------------------------------------------------------------ #
    SYNC_DELAY_S = 20.0                 # let the app start and the music resume first

    def _sync_spotify_playlists(self) -> None:
        """Worker: bring over what changed in the playlists imported from the user's own account. Never asks
        for a sign-in, and says nothing when nothing changed."""
        cfg = config.LOCAL_CFG if isinstance(config.LOCAL_CFG, dict) else {}
        if cfg.get(SYNC_KEY) is not True or not self._spotify_import_supported() \
                or not (si.spotify_credentials_configured() and si.spotify_token_cached()):
            return
        prov = self.spotify
        try:
            matcher = getattr(self, "_import_matcher_factory", lambda p: None)(prov) or si.TrackMatcher(prov)
            if not matcher.cache["playlists"]:
                return
            source = si.SpotifySource(self._spotify_reader_factory())
            changed = si.changed_playlists(source, matcher, prov.library)
        except Exception as exc:
            logger.warning("Spotify refresh at start skipped: %s", type(exc).__name__)
            return
        if not changed or self.spotify is not prov or getattr(self, "_closing", False):
            return
        logger.info("Spotify refresh at start: %d playlist(s) changed", len(changed))

        def go() -> None:
            self._start_spotify_import([], source=source, take_panel=False, selection=changed, sync=True)
        try:
            self.call_from_thread(go)
        except Exception:
            logger.debug("Spotify refresh dropped (app closing?)", exc_info=True)

    # ------------------------------------------------------------------ #
    def action_import_from_spotify(self) -> None:
        if getattr(self, "_import_running", False):
            self._notify(self._job_busy_message(), warn=True)
            return
        if not self._spotify_import_supported():
            self._notify(_t("[b]Import from Spotify works into YouTube Music's local library.[/b] "
                         "Press P and choose ytmusic first."), warn=True, seconds=8.0)
            return
        if not si.spotify_credentials_configured():
            self._notify(f"[b]{rich_escape(_t(si.NO_CREDENTIALS_HELP))}[/b]", warn=True, seconds=12.0)
            return
        if not si.spotify_token_cached():
            # Like create / delete / import playlists: the view stays, the
            # message goes to the status line (2026-11-26).
            self._notify(f"[b]{rich_escape(_t(si.NO_TOKEN_HELP))}[/b]", warn=True, seconds=12.0)
            return
        if getattr(self, "_import_reading", False):
            return
        self._import_reading = True
        mark = self._input_mark()
        card = self._import_reading_card(_t("Reading your Spotify library (it is only read)…"))
        if card is None:
            self._notify(_t("[b]Import from Spotify:[/b] reading your Spotify library (read-only)…"), seconds=30.0)

        def worker():
            try:
                source = si.SpotifySource(self._spotify_reader_factory())
                summary = source.summary()
            except Exception as exc:
                logger.exception("Spotify import: reading the library failed")
                msg = str(exc) or type(exc).__name__
                try:
                    self.call_from_thread(self._import_read, card, lambda: self._show_import_read_error(msg))
                except Exception:
                    warn_ignored()
                return
            try:
                # With the card open the keys pressed meanwhile went to it: nobody moved on.
                self.call_from_thread(self._import_read, card, lambda: self._show_import_selection(
                    source, summary, mark if card is None else None))
            except Exception:
                logger.debug("import selection paint dropped")
        threading.Thread(target=worker, daemon=True).start()

    def _import_reading_card(self, text: str):
        """The "reading…" card, or None (another card is open). Esc drops the answer."""
        def cancelled() -> None:
            self._import_reading = False
            self._notify(_t("[b]Import cancelled.[/b]"))
        from .playlist_dialogs import open_reading
        return open_reading(self, _t("⇪ Import from Spotify"), text, cancelled)

    @staticmethod
    def _import_read(card, then) -> None:
        """The library was read (or not): ``then()`` in the place of ``card``."""
        if card is None:
            then()
        else:
            card.finish(then)

    def _show_import_read_error(self, msg: str) -> None:
        """The status line only: the panel is never touched (C9, 2026-11-26)."""
        self._import_reading = False
        self._notify(_t("[b]Import from Spotify:[/b] could not read your Spotify library: {}", rich_escape(msg)),
                     warn=True, seconds=10.0)

    def _show_import_selection(self, source, summary: dict, mark=None, from_export: bool = False) -> None:
        self._import_reading = False
        # The library took its time: keys pressed meanwhile keep their place.
        moved = mark is not None and self._user_moved_on(mark)
        options = [(_t("Liked Songs ({})", summary.get('liked', 0)), "liked"),
                   (_t("Saved Albums ({})", summary.get('albums', 0)), "albums"),
                   (_t("Followed Artists ({})", summary.get('artists', 0)), "artists"),
                   # Not something to import: marked, the songs matched by an older
                   # version of the matching are searched again (P7, 2026-11-26).
                   (_t("↻ Also re-check songs matched by an older version (slower)"), RECHECK_KEY)]
        self._import_playlists = {}
        for p in summary.get("playlists") or []:
            key = f"pl:{p['id']}"
            self._import_playlists[key] = p
            # C5: the name is markup-escaped ("[Rock] mix", "[/]" are plain text).
            options.append((_t("Playlist: {} ({})", rich_escape(str(p.get('name') or '')), p.get('total', 0)), key))
        self._import_source = source
        if moved or len(getattr(self, "screen_stack", ()) or ()) > 1:
            # Keys pressed (or another window open) while it was reading: do not
            # open a window over them; the same key opens it again (fast now).
            self._notify(_t("[b]Your Spotify library is read.[/b] Open Import from Spotify again to choose."),
                         warn=True)
            return
        self._clear_status_line()
        into = rich_escape(_t(str(getattr(self.spotify, 'display_name', None) or 'this provider')))
        from .playlist_dialogs import ImportSpotifyScreen
        if from_export:
            scr = ImportSpotifyScreen(options, into, title=_t("⇪ Import your Spotify data export"),
                                      text=_t("A file on this computer: nothing is sent to Spotify. Each song is "
                                              "matched by search; doubtful matches are imported marked "
                                              "'(? check match)'."))
        else:
            scr = ImportSpotifyScreen(options, into)
        self.push_screen(scr, self._import_spotify_answer)
        self.import_selection = scr.selection
        self._import_start_button = scr.start_button

    def _import_spotify_answer(self, chosen) -> None:
        """ImportSpotifyScreen closed: start the import, or say it was cancelled."""
        self.__dict__.pop("import_selection", None)
        self.__dict__.pop("_import_start_button", None)
        if not chosen:
            self._notify(_t("[b]Import cancelled.[/b]"))
            self._back_to_sidebar_after_cancel()
            return
        if not [k for k in chosen if k != RECHECK_KEY]:
            self._notify(_t("[b]Mark what to re-check too[/b] (Liked Songs, a playlist…): only those songs are "
                            "searched again."), warn=True, seconds=9.0)
            return
        self._start_spotify_import(chosen)

    def _selection_from_keys(self, keys: List[str]) -> List[dict]:
        sel = []
        for k in keys:
            if k in ("liked", "albums", "artists"):
                sel.append({"kind": k})
            elif k.startswith("pl:"):
                p = (getattr(self, "_import_playlists", {}) or {}).get(k) or {}
                sel.append({"kind": "playlist", "id": k[3:], "name": p.get("name") or k[3:],
                            "snapshot": p.get("snapshot") or ""})
        # Playlists first, then the library sections (order of the list).
        return sel

    def _start_spotify_import(self, keys: List[str], source=None, take_panel: bool = True,
                              selection: Optional[List[dict]] = None, sync: bool = False) -> None:
        if getattr(self, "_import_running", False):
            # A double click before the repaint: one import only (A-7). B07
            # (2026-11-27): a playlist read by link (``source``) while another
            # import started says it was not imported instead of vanishing.
            if source is not None and not sync:
                self._notify(self._job_busy_message(), warn=True)
            return
        if sync and len(self.screen_stack) > 1:
            return      # the review card (or another) is open: its answers and this would undo each other
        running = getattr(self, "_navidrome_running_now", None)
        if callable(running) and running():
            # One long job at a time: both draw on the player's border and Ctrl+X stops one of them.
            if sync:
                return                  # the next start will do it
            self._notify(self._job_busy_message(), warn=True)
            return
        announce = take_panel and source is None
        recheck = RECHECK_KEY in (keys or [])
        source = source or getattr(self, "_import_source", None)
        selection = selection if selection is not None else self._selection_from_keys(keys)
        if source is None or not selection:
            return
        self._import_cancel = threading.Event()
        self._import_running = True
        prov = self.spotify
        if announce:        # the panel stays as it is (2026-11-26)
            self._notify(_t("[b]Importing from Spotify…[/b] Progress is on the bottom border of the player. Ctrl+X "
                            "cancels; a later import resumes from where it stopped."), seconds=10.0)

        def progress(msg: str) -> None:
            try:
                self._job_bar_threadsafe(msg)
            except Exception:
                warn_ignored()

        def worker():
            result = None
            try:
                importer = si.SpotifyImporter(source, prov, progress=progress, cancel=self._import_cancel,
                                              matcher=getattr(self, "_import_matcher_factory", lambda p: None)(prov),
                                              recheck_old=recheck, sync=sync)
                result = importer.run(selection)
            except Exception as exc:
                logger.exception("Spotify import failed")
                result = {"summary": {}, "cancelled": False, "aborted": str(exc), "report": None, "items": []}
            finally:
                if sync and result is not None:
                    result["sync"] = True
                self._import_running = False
                self._job_clear_threadsafe()
                try:
                    self._run_deferred_closes()     # a provider switched away from while this ran
                except Exception:
                    logger.exception("deferred provider close failed")
            try:
                self.call_from_thread(self._show_import_result, result)
            except Exception:
                logger.debug("import result paint dropped")
            try:
                self._load_playlists(force=True)
            except Exception:
                logger.exception("reloading playlists after import failed")
        threading.Thread(target=worker, daemon=True).start()

    def _cancel_spotify_import(self) -> bool:
        ev = getattr(self, "_import_cancel", None)
        if getattr(self, "_import_running", False) and ev is not None:
            ev.set()
            self._job_bar(_t("Cancelling the import… (what is done so far is kept)"), cancellable=False)
            return True
        return False

    def _show_import_result(self, result: dict) -> None:
        s = result.get("summary") or {}
        line = (_t("{} matched, {} doubtful, {} not found", s.get('matched', 0), s.get('doubtful', 0),
                   s.get('not_found', 0)) + (_t(", {} errors", s['errors']) if s.get("errors") else ""))
        if result.get("aborted"):
            head = _t("Import stopped: {}", result['aborted'])
        elif result.get("cancelled"):
            head = _t("Import cancelled (kept what was done; run it again to resume)")
        else:
            head = _t("Spotify playlists brought up to date") if result.get("sync") else _t("Import finished")
        report = result.get("report")
        # The status line only (the panel stays as it is, 2026-11-26); the
        # per-playlist detail is in the report.
        msg = f"[b]{rich_escape(head)}:[/b] {rich_escape(line)}"
        if report:
            msg += "  " + _t("Report (doubtful / not found): {}", rich_escape(str(report)))
        elif "report" in result:
            msg += "  " + _t("The report could not be written (is the disk full?).")
        self._notify(msg, warn=bool(result.get("aborted") or result.get("cancelled")), seconds=15.0)
        offer = getattr(self, "_offer_match_review", None)       # app/match_review.py
        if callable(offer):
            try:
                # After Ctrl+X / a network stop: only the pointer, no card popping up.
                offer(int(s.get("doubtful") or 0) + int(s.get("to_review") or 0),
                      open_card=not (result.get("cancelled") or result.get("aborted") or result.get("sync")))
            except Exception:
                logger.exception("offering the review of doubtful matches failed")
