"""Export a playlist to a file, import one from a file, copy one to another
provider (spt_tui/library/playlist_io.py does the work; this is the UI around it).

- ``w``: export the highlighted / open playlist (or Liked Songs) as .json + .m3u8.
- ``W``: copy it to another provider (a picker asks which).
- Library > Import Playlists: a path to a .json / .m3u / .m3u8 / .csv / .txt file
  is imported as a new playlist of the active provider.
"""

from __future__ import annotations

import os
import threading
import time
from typing import List, Optional, Tuple

from .. import config
from ..spotify import playlist_copy
from ..ui.keymap import esc as rich_escape  # Textual-safe: escapes every "[" (A5/C5)
from textual.app import ComposeResult
from textual.containers import Vertical
from textual.screen import ModalScreen
from textual.widgets import ListView, OptionList, Static
from textual.widgets.option_list import Option

from ..library import playlist_io as pio
from .. import providers
from ..config import logger
from ..i18n import t as _t


class TransferTargetScreen(ModalScreen):
    """Which provider gets the copy. Dismisses with its name, or None."""

    BINDINGS = [("escape", "cancel", _t("Cancel"))]
    DEFAULT_CSS = """
    TransferTargetScreen { align: center middle; background: $background 70%; }
    #transfer_card { width: 84; max-width: 96%; height: auto; border: round $primary;
        border-title-color: $primary; border-title-style: bold; background: $surface; padding: 1 2; }
    #transfer_sub { color: $text-muted; padding-bottom: 1; }
    #transfer_options { height: auto; max-height: 14; border: round $panel-lighten-2;
        background: $surface; padding: 0 1; }
    #transfer_options:focus { border: round $primary; }
    #transfer_options > .option-list--option-highlighted { background: $primary 30%; }
    #transfer_hint { margin-top: 1; color: $text-muted; background: $panel; padding: 0 1; }
    """

    def __init__(self, playlist_name: str, count: int, targets: List[dict]):
        super().__init__()
        self._name, self._count, self._targets = playlist_name, count, targets

    def compose(self) -> ComposeResult:
        opts = []
        for st in self._targets:
            desc = rich_escape(_t(providers.PROVIDER_DESCRIPTIONS.get(st["name"], st["name"])))
            issue = f"\n   [$warning]{rich_escape('; '.join(st['issues']))}[/]" if st.get("issues") else ""
            opts.append(Option(f"[b]{rich_escape(st['name'])}[/b]  [$text-muted]{desc}[/]{issue}",
                               id=st["name"], disabled=not st.get("usable")))
        card = Vertical(
            Static(_t("Copy [b]{}[/b] ({} tracks) to another provider. Each song is looked up there by title "
                      "and artist; the original is not touched.", rich_escape(self._name), self._count),
                   id="transfer_sub"),
            OptionList(*opts, id="transfer_options"),
            Static(_t("↑↓ choose  ·  Enter copy  ·  Esc cancel"), id="transfer_hint"),
            id="transfer_card")
        card.border_title = _t("⇄ Copy playlist to…")
        yield card

    def on_mount(self) -> None:
        self.query_one("#transfer_options", OptionList).focus()

    def on_option_list_option_selected(self, event: OptionList.OptionSelected) -> None:
        event.stop()
        self.dismiss(event.option.id)

    def action_cancel(self) -> None:
        self.dismiss(None)



class TransferReviewScreen(ModalScreen):
    """Before a copied playlist is created: the songs that did not match well
    (doubtful, not found, or two source songs on the same track). Enter on one
    searches the target and lets you pick the right track; x skips it (or keeps
    it again); C creates the playlist; Esc cancels. Dismisses with the pairs, or None."""

    BINDINGS = [("escape", "cancel", _t("Cancel")), ("x", "skip", _t("Skip")),
                ("C", "create", _t("Create")), ("c", "create", _t("Create"))]
    DEFAULT_CSS = """
    TransferReviewScreen { align: center middle; background: $background 70%; }
    #review_card { width: 110; max-width: 96%; height: 86%; border: round $primary;
        border-title-color: $primary; border-title-style: bold; background: $surface; padding: 1 2; }
    #review_sub { color: $text-muted; padding-bottom: 1; }
    #review_list, #review_pick { height: 1fr; border: round $panel-lighten-2; background: $surface; padding: 0 1; }
    #review_list:focus, #review_pick:focus { border: round $primary; }
    #review_list > .option-list--option-highlighted, #review_pick > .option-list--option-highlighted { background: $primary 30%; }
    #review_hint { margin-top: 1; color: $text-muted; background: $panel; padding: 0 1; }
    """
    LABEL = {"doubtful": "doubtful", "not_found": "not found", "duplicate": "same track as another song"}

    def __init__(self, name: str, provider, pairs: List[dict]):
        super().__init__()
        self._name, self._prov, self._pairs = name, provider, pairs
        self._rows = [i for i, p in enumerate(pairs) if p["status"] != "ok"]
        self._picking: Optional[int] = None
        self._cands: List[dict] = []

    @staticmethod
    def _who(t: Optional[dict]) -> str:
        if not t:
            return "—"
        artists = t.get("artists") or []
        names = [a.get("name", "") if isinstance(a, dict) else str(a) for a in artists]
        return f"{t.get('name') or ''} — {', '.join(n for n in names if n)}"

    def _prompt(self, i: int) -> str:
        p = self._pairs[i]
        d = p["desc"]
        src = f"{d.get('name') or ''} — {', '.join(d.get('artists') or [])}"
        if p.get("skip"):
            state = "[$text-muted]" + rich_escape(_t("skipped")) + "[/]"
        else:
            tag = "$warning" if p["status"] != "picked" else "$success"
            state = (f"[{tag}]{rich_escape(_t(self.LABEL.get(p['status'], 'chosen by you')))}[/] → "
                     + rich_escape(self._who(p.get("track"))))
        return f"[b]{rich_escape(src)}[/b]\n   {state}"

    def compose(self) -> ComposeResult:
        card = Vertical(
            Static(_t("{} songs need a look before {} is created on {}.", len(self._rows), rich_escape(self._name),
                      rich_escape(_t(getattr(self._prov, "display_name", "") or self._prov.name))), id="review_sub"),
            OptionList(*[Option(self._prompt(i), id=str(i)) for i in self._rows], id="review_list"),
            Static(_t("Enter choose the right song · x skip / keep · C create the playlist · Esc cancel"),
                   id="review_hint"),
            id="review_card")
        card.border_title = _t("Check the copy")
        yield card

    def on_mount(self) -> None:
        self.query_one("#review_list", OptionList).focus()

    def _repaint(self, i: int) -> None:
        ol = self.query_one("#review_list", OptionList)
        try:
            ol.replace_option_prompt(str(i), self._prompt(i))
        except Exception:
            logger.debug("review repaint failed", exc_info=True)

    def _current(self) -> Optional[int]:
        ol = self.query_one("#review_list", OptionList)
        if ol.highlighted is None:
            return None
        return int(ol.get_option_at_index(ol.highlighted).id)

    def action_skip(self) -> None:
        if self._picking is not None:
            return
        i = self._current()
        if i is None:
            return
        self._pairs[i]["skip"] = not self._pairs[i].get("skip")
        self._repaint(i)

    def action_create(self) -> None:
        if self._picking is None:
            self.dismiss(self._pairs)

    def action_cancel(self) -> None:
        if self._picking is not None:
            self._close_pick()
            return
        self.dismiss(None)

    def on_option_list_option_selected(self, event: OptionList.OptionSelected) -> None:
        event.stop()
        if event.option_list.id == "review_list":
            self._open_pick(int(event.option.id))
        elif event.option_list.id == "review_pick":
            i = self._picking
            oid = event.option.id or ""
            if i is not None and oid.startswith("c"):
                t = self._cands[int(oid[1:])]
                self._pairs[i].update(track=t, status="picked", skip=False)
            elif i is not None and oid == "skip":
                self._pairs[i]["skip"] = True
            self._close_pick()
            if i is not None:
                self._repaint(i)

    def _open_pick(self, i: int) -> None:
        d = self._pairs[i]["desc"]
        self._picking = i
        pick = OptionList(Option(_t("Searching…"), disabled=True), id="review_pick")
        self.query_one("#review_list").display = False
        self.query_one("#review_card").mount(pick, before=self.query_one("#review_hint"))
        pick.focus()
        self.query_one("#review_hint", Static).update(_t("Enter use this song · Esc back"))
        query = " ".join([d.get("name") or ""] + list(d.get("artists") or [])[:1]).strip()

        def work() -> None:
            try:
                cands = pio._SearchAdapter(self._prov).import_search(query, "track", lax=True)[:12]
            except Exception as exc:
                logger.info("review search failed: %s", exc)
                cands = []
            try:                     # the screen may be gone by now (C11)
                self.app.call_from_thread(self._fill_pick, i, cands)
            except Exception:
                logger.debug("review search result dropped", exc_info=True)
        threading.Thread(target=work, name="spt-review-search", daemon=True).start()

    def _fill_pick(self, i: int, cands: List[dict]) -> None:
        if self._picking != i:
            return
        self._cands = [c for c in cands if isinstance(c, dict) and c.get("uri")]
        try:
            pick = self.query_one("#review_pick", OptionList)
        except Exception:
            return
        pick.clear_options()
        opts = [Option(rich_escape(self._who(c)) + (f"  [$text-muted]{rich_escape((c.get('album') or {}).get('name', '') if isinstance(c.get('album'), dict) else '')}[/]"),
                       id=f"c{k}") for k, c in enumerate(self._cands)]
        if not opts:
            opts = [Option(_t("Nothing found."), disabled=True)]
        pick.add_options(opts + [None, Option(_t("Skip this song"), id="skip")])
        pick.highlighted = 0 if self._cands else len(opts) + 1

    def _close_pick(self) -> None:
        self._picking = None
        try:
            self.query_one("#review_pick").remove()
        except Exception:
            pass
        self.query_one("#review_list").display = True
        self.query_one("#review_list").focus()
        self.query_one("#review_hint", Static).update(
            _t("Enter choose the right song · x skip / keep · C create the playlist · Esc cancel"))

PROVIDER_START_TIMEOUT = 30.0     # seconds, as provider_switch


class PlaylistIOMixin:
    _io_busy = False

    # ------------------------------------------------------------------ #
    # What is selected
    # ------------------------------------------------------------------ #
    def _io_target(self) -> Optional[Tuple[str, Optional[str], str]]:
        """``(kind, id, name)`` of the highlighted sidebar playlist, else of the
        open playlist / Liked Songs. None when there is neither."""
        focused = getattr(self, "focused", None)
        if isinstance(focused, ListView) and getattr(focused, "id", "") == "pl_list" \
                and focused.index is not None:
            data = getattr(focused.children[focused.index], "data", {}) or {}
            if data.get("id"):
                return "playlist", data["id"], data.get("name") or "playlist"
        rv = getattr(self, "_right_view", None) or ()
        kind = rv[0] if rv else ""
        if kind == "liked":
            return "liked", None, "Liked Songs"
        if kind == "playlist" and len(rv) > 1 and rv[1]:
            pid = rv[1]
            name = None
            lv = getattr(self, "pl_list", None)
            for child in (lv.children if lv is not None else []):
                d = getattr(child, "data", {}) or {}
                if d.get("id") == pid:
                    name = d.get("name")
                    break
            # Not in the sidebar (followed from the search...): the name is
            # looked up by the worker, never here on the UI thread (C10).
            return "playlist", pid, name
        return None

    def _io_name(self, prov, pid: Optional[str], name: Optional[str]) -> str:
        """Worker thread: the playlist's name when ``_io_target`` had none."""
        if name:
            return name
        try:
            return (prov.playlist(pid) or {}).get("name") or "playlist"
        except Exception:
            logger.debug("playlist name lookup failed", exc_info=True)
            return "playlist"

    def _io_say(self, message: str, **kw) -> None:
        if getattr(self, "_closing", False):
            return
        try:
            self.call_from_thread(lambda: self._notify(message, **kw))
        except Exception:
            logger.debug("playlist io: notice dropped")

    def _io_start(self) -> bool:
        if self._io_busy:
            self._notify(_t("[b]A playlist export / import is already running.[/b]"), warn=True)
            return False
        self._io_busy = True
        return True

    # ------------------------------------------------------------------ #
    # Export
    # ------------------------------------------------------------------ #
    # -- C: private copy of a followed playlist, kept up to date --------- #
    COPY_CONFIRM_S = 8.0

    def action_copy_playlist(self) -> None:
        prov = self.spotify
        if getattr(prov, "name", None) != "spotify":
            self._notify(_t("Copying playlists works with the Spotify source."), warn=True)
            return
        target = self._io_target()
        if target is None or target[0] != "playlist" or not target[1]:
            self._notify(_t("[b]Highlight a playlist[/b] to copy it or bring its copy up to date."), warn=True)
            return
        pid = target[1]
        source = playlist_copy.source_of(pid)
        if source is None:
            armed = getattr(self, "_copy_armed", None)
            if not armed or armed[0] != pid or time.monotonic() - armed[1] > self.COPY_CONFIRM_S:
                self._copy_armed = (pid, time.monotonic())
                self._notify(_t("Press the key again to copy this playlist (name, cover and songs) into a new "
                                "private playlist of yours."), seconds=self.COPY_CONFIRM_S)
                return
        self._copy_armed = None
        if not self._io_start():
            return
        self._notify(_t("[b]Copying…[/b]") if source is None else _t("[b]Syncing…[/b]"), sticky=True)

        def work() -> None:
            try:
                if source is not None:
                    added = playlist_copy.sync(prov, source)
                    self._io_say(_t("[b]Synced:[/b] {} new songs.", added), seconds=8)
                elif playlist_copy.is_own(prov, pid):
                    self._io_say(_t("That playlist is already yours."), warn=True, seconds=6)
                    return
                else:
                    res = playlist_copy.copy(prov, pid)
                    self._io_say(_t("[b]Copied {} songs[/b] to your private playlist «{}».", res["count"],
                                    rich_escape(res["name"])), seconds=10)
                self.call_from_thread(lambda: threading.Thread(
                    target=lambda: self._load_playlists(force=True), daemon=True).start())
            except Exception as exc:
                logger.exception("playlist copy / sync failed")
                self._io_say(_t("[b]Copy failed:[/b] {}", rich_escape(str(exc) or type(exc).__name__)),
                             warn=True, seconds=10)
            finally:
                self._io_busy = False
        threading.Thread(target=work, name="spt-playlist-copy", daemon=True).start()

    def _sync_playlist_copies(self) -> None:
        """Worker, at start (off unless turned on in Settings): add what is new to every copy."""
        cfg = config.LOCAL_CFG if isinstance(config.LOCAL_CFG, dict) else {}
        prov = self.spotify
        if cfg.get(playlist_copy.AUTO_KEY) is not True or getattr(prov, "name", None) != "spotify" \
                or not prov.has_cached_token():
            return
        added = playlist_copy.sync_all(prov)
        if added:
            self.call_from_thread(self._notify, _t("[b]Playlist copies synced:[/b] {} new songs.", added))

    def action_export_playlist(self) -> None:
        target = self._io_target()
        if target is None:
            self._notify(_t("[b]Highlight a playlist in the sidebar (or open one, or Liked Songs) to "
                         "export it.[/b]"), warn=True)
            return
        if not self._io_start():
            return
        kind, pid, name = target
        prov = self.spotify
        self._notify(_t("[b]Exporting[/b] {}…", rich_escape(name or _t("playlist"))), sticky=True)

        def work() -> None:
            try:
                if kind == "playlist" and getattr(prov, "name", None) == "spotify" \
                        and not playlist_copy.is_own(prov, pid):
                    # Developer Policy III.9: only the user's own data leaves Spotify.
                    self._io_say(_t("This playlist is somebody else's, so Spotify's rules do not allow exporting it. "
                                    "Press [b]C[/b] to copy it into a private playlist of yours."),
                                 warn=True, seconds=12)
                    return
                name_ = self._io_name(prov, pid, name)
                tracks = pio.fetch_playlist_tracks(prov, kind, pid)
                res = pio.export_playlist(name_, tracks, getattr(prov, "name", ""), playlist_id=pid or "")
                self._io_say(_t("[b]Exported {} tracks[/b] to {} (and .json)", res['count'], rich_escape(res['m3u'])),
                             seconds=10)
            except Exception as exc:
                logger.exception("playlist export failed")
                self._io_say(_t("[b]Export failed:[/b] {}", rich_escape(str(exc) or type(exc).__name__)),
                             warn=True, seconds=8)
            finally:
                self._io_busy = False
        threading.Thread(target=work, name="spt-export", daemon=True).start()

    # ------------------------------------------------------------------ #
    # Import from a file (Library > Import Playlists)
    # ------------------------------------------------------------------ #
    def _import_file_dispatch(self, raw: str) -> bool:
        """True when ``raw`` is a playlist file and its import was started."""
        # Quoted, shell-escaped ('…'\\''s…) or dropped (file://…%20…) paths: a dropped
        # file arrives as a URL and "%20" etc. must be decoded or a path with spaces
        # fell through to "follow a playlist" (C19c).
        from ..system import platform_support as plat
        path = plat.clean_path_input(raw or "")
        if not path or not os.path.splitext(path)[1].lower() in pio.READABLE or not os.path.isfile(path):
            return False
        if not self._require_cap("can_edit_playlists") or not self._io_start():
            return True
        prov = self.spotify
        self._notify(_t("[b]Reading the playlist file…[/b]"), sticky=True)

        def work() -> None:
            try:
                name, descriptions = pio.read_playlist_file(path)
                self._io_copy(prov, name, descriptions)
            except pio.PlaylistFileError as exc:
                self._io_say(f"[b]{rich_escape(str(exc))}[/b]", warn=True, seconds=9)
            except Exception as exc:
                logger.exception("playlist file import failed")
                self._io_say(_t("[b]Import failed:[/b] {}", rich_escape(str(exc) or type(exc).__name__)),
                             warn=True, seconds=8)
            finally:
                self._io_busy = False
        threading.Thread(target=work, name="spt-import-file", daemon=True).start()
        return True

    def _io_copy(self, prov, name: str, descriptions: List[dict]) -> None:
        """Worker thread: match ``descriptions`` on ``prov`` and create the playlist there."""
        total = len(descriptions)
        last = [0]

        def progress(i: int, n: int) -> None:
            if i - last[0] >= max(5, n // 20) or i == n:
                last[0] = i
                self._io_say(_t("[b]Matching[/b] {}: {}/{}", rich_escape(name), i, n), sticky=True)
        res = pio.resolve_tracks(prov, descriptions, on_progress=progress,
                                 should_stop=lambda: getattr(self, "_closing", False))
        if getattr(self, "_closing", False):
            return              # stopped half-way: never a playlist with half of the songs
        if not res["tracks"]:
            self._io_say(_t("[b]Nothing from {} was found on {}.[/b]", rich_escape(name), rich_escape(_t(getattr(prov, 'display_name', '') or prov.name))), warn=True, seconds=9)
            return
        pairs = res.get("pairs") or []
        if any(p["status"] != "ok" for p in pairs) and not getattr(self, "_closing", False):
            reviewed = self._io_review(prov, name, pairs)
            if reviewed is None:
                self._io_say(_t("[b]Copy of {} cancelled.[/b]", rich_escape(name)), seconds=6)
                return
            pairs = reviewed
            res["tracks"] = pio.tracks_from_pairs(pairs)
            res["matched"] = len(res["tracks"])
            res["not_found"] = [p["desc"] for p in pairs if not p.get("track") or p.get("skip")]
            res["doubtful"] = [p["desc"] for p in pairs if p["status"] in ("doubtful", "duplicate")
                               and p.get("track") and not p.get("skip")]
            if not res["tracks"]:
                self._io_say(_t("[b]Every song was skipped:[/b] nothing to create."), warn=True)
                return
        refused: List[str] = []
        pid = pio.create_playlist_from(prov, name, res["tracks"], left_out=refused)
        if not pid:
            self._io_say(_t("[b]The playlist could not be created.[/b]"), warn=True, seconds=8)
            return
        if refused:
            self._io_say(_t("[b]{}[/b] was created, but {} of its {} songs could not be added.",
                            rich_escape(name), len(refused), len(res["tracks"])), warn=True, seconds=12)
            if prov is self.spotify:
                self._load_playlists(True)
            return
        missing, doubt = len(res["not_found"]), len(res["doubtful"])
        tail = (_t(" · {} not found", missing) if missing else "") + (_t(" · {} doubtful", doubt) if doubt else "")
        if missing or doubt:
            try:
                from ..library.local_library import atomic_write_json
                report = os.path.join(pio.export_dir(), pio.safe_name(name) + ".import-report.json")
                os.makedirs(os.path.dirname(report), exist_ok=True)
                atomic_write_json(report, {"playlist": name, "provider": prov.name,
                                           "not_found": res["not_found"], "doubtful": res["doubtful"]}, indent=2)
                tail += _t(" (list: {})", rich_escape(report))
            except Exception:
                logger.exception("could not write the import report")
        self._io_say(_t("[b]{}:[/b] {}/{} tracks on {}{}", rich_escape(name), res['matched'], total, rich_escape(_t(getattr(prov, 'display_name', '') or prov.name)), tail),
                     warn=bool(missing), seconds=12)
        if prov is self.spotify:
            try:
                self._load_playlists(True)
            except Exception:
                logger.debug("playlist reload after import failed", exc_info=True)

    def _io_review(self, prov, name: str, pairs: List[dict]) -> Optional[List[dict]]:
        """Worker thread: show TransferReviewScreen and wait for it. The pairs back, or None."""
        done = threading.Event()
        box: List = [None]

        def show() -> None:
            self._clear_status_line()

            def back(result) -> None:
                box[0] = result
                done.set()
            self.push_screen(TransferReviewScreen(name, prov, pairs), back)
        try:
            self.call_from_thread(show)
        except Exception:
            return pairs                       # no UI (closing): keep the automatic matches
        while not done.wait(0.5):
            if getattr(self, "_closing", False):
                return None
        return box[0]

    # ------------------------------------------------------------------ #
    # Copy to another provider
    # ------------------------------------------------------------------ #
    def action_transfer_playlist(self) -> None:
        target = self._io_target()
        if target is None:
            self._notify(_t("[b]Highlight a playlist in the sidebar (or open one, or Liked Songs) to "
                         "copy it to another provider.[/b]"), warn=True)
            return
        if isinstance(self.screen, TransferTargetScreen) or not self._io_start():
            return
        kind, pid, name = target
        prov = self.spotify
        from .playlist_dialogs import open_reading

        def cancelled() -> None:
            self._io_busy = False
        reading = _t("[b]Reading[/b] {}…", rich_escape(name or _t("playlist")))
        card = open_reading(self, _t("⇄ Copy playlist to…"), reading, cancelled)
        if card is None:
            self._notify(reading, sticky=True)

        def answered(then) -> None:
            """The card (if any) gives way to ``then()``; nothing when it was cancelled."""
            try:
                self.call_from_thread(then if card is None else lambda: card.finish(then))
            except Exception:
                self._io_busy = False

        def failed(text: str, **kw) -> None:
            def say() -> None:
                self._io_busy = False
                self._notify(text, warn=True, **kw)
            answered(say)

        def work() -> None:
            nonlocal name
            try:
                name = self._io_name(prov, pid, name)
                tracks = pio.fetch_playlist_tracks(prov, kind, pid)
                described = [d for d in (pio.describe(t, prov.name) for t in tracks) if d]
                statuses = [providers.provider_status(n) for n in providers.PROVIDER_NAMES if n != prov.name]
            except Exception as exc:
                logger.exception("reading the playlist to copy failed")
                failed(_t("[b]Could not read the playlist:[/b] {}", rich_escape(str(exc) or type(exc).__name__)),
                       seconds=8)
                return
            if not described:
                failed(_t("[b]That playlist is empty.[/b]"))
                return

            def ask() -> None:
                self._clear_status_line()

                def chosen(dest: Optional[str]) -> None:
                    if not dest:
                        self._io_busy = False
                        return
                    threading.Thread(target=self._io_transfer, args=(dest, name, described),
                                     name="spt-transfer", daemon=True).start()
                self.push_screen(TransferTargetScreen(name, len(described), statuses), chosen)
            answered(ask)
        threading.Thread(target=work, name="spt-transfer-read", daemon=True).start()

    def _io_transfer(self, dest: str, name: str, described: List[dict]) -> None:
        other = None
        try:
            self._io_say(_t("[b]Connecting to {}…[/b]", rich_escape(dest)), sticky=True)
            # Bounded like a provider switch: a locked keyring that never
            # answered left _io_busy on and export/import/copy off until a
            # restart (C11).
            from ..privacy.secret_store import _with_timeout
            other = _with_timeout(lambda: providers.create_named(dest), PROVIDER_START_TIMEOUT)
            self._io_copy(other, name, described)
        except Exception as exc:
            logger.exception("playlist transfer to %s failed", dest)
            self._io_say(_t("[b]Copy to {} failed:[/b] {}", rich_escape(dest), rich_escape(str(exc) or type(exc).__name__)), warn=True, seconds=9)
        finally:
            self._io_busy = False
            if other is not None:
                try:
                    other.close()
                except Exception:
                    logger.debug("closing the transfer provider failed", exc_info=True)
