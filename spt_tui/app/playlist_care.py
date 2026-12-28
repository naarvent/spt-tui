"""D: check an own playlist (repeats, unavailable songs). U: put back the last song removed."""
from __future__ import annotations

import threading
import time

from ..config import logger
from ..i18n import t as _t
from ..library import playlist_io as pio
from ..spotify import playlist_copy, playlist_tools
from ..ui.keymap import esc as rich_escape

CONFIRM_S = 10.0


class PlaylistCareMixin:
    def action_check_playlist(self) -> None:
        prov = self.spotify
        target = self._io_target()
        if getattr(prov, "name", None) != "spotify" or target is None or target[0] != "playlist" or not target[1]:
            self._notify(_t("[b]Highlight one of your Spotify playlists[/b] to check it."), warn=True)
            return
        pid, name = target[1], target[2] or "playlist"
        armed = getattr(self, "_dups_armed", None)
        remove = bool(armed and armed[0] == pid and time.monotonic() - armed[1] <= CONFIRM_S)
        self._dups_armed = None
        if not self._io_start():
            return
        self._notify(_t("[b]Checking…[/b]"), sticky=True)

        def work() -> None:
            try:
                if not playlist_copy.is_own(prov, pid):
                    self._io_say(_t("Only your own playlists can be checked."), warn=True, seconds=6)
                    return
                if remove:
                    # A copy on disk first: the songs are removed and added back.
                    saved = pio.export_playlist(name, pio.fetch_playlist_tracks(prov, "playlist", pid), prov.name,
                                                playlist_id=pid)
                    taken: list = []
                    n = playlist_tools.remove_duplicates(prov, pid, taken)
                    if taken:
                        self._last_removed = (pid, taken)     # U puts them back
                    self._invalidate_playlist_cache(pid)
                    self._io_say(_t("[b]Removed {} repeats.[/b] Copy of how it was: {}", n,
                                    rich_escape(saved["json"])), seconds=12)
                    return
                rows = playlist_tools.entries(prov, pid)
                playlist_tools.mark_unavailable(prov, pid, rows)
                dups, missing = playlist_tools.check(rows)
                text = _t("{} repeated songs, {} unavailable.", len(dups), missing)
                if dups:
                    self._dups_armed = (pid, time.monotonic())
                    text += " " + _t("Press the key again to remove the repeats.")
                self._io_say(text, seconds=CONFIRM_S)
            except Exception as exc:
                logger.exception("playlist check failed")
                self._io_say(_t("[b]Check failed:[/b] {}", rich_escape(str(exc) or type(exc).__name__)),
                             warn=True, seconds=12)
            finally:
                self._io_busy = False
        threading.Thread(target=work, name="spt-playlist-check", daemon=True).start()

    def action_undo_remove(self) -> None:
        last = getattr(self, "_last_removed", None)
        if not last:
            self._notify(_t("Nothing to put back."), warn=True)
            return
        self._last_removed = None
        if len(last) == 2:                      # the repeats D removed: (uri, position), ascending
            pid, songs = last
        else:
            pid, uri, position = last
            songs = [(uri, position)]
        prov = self.spotify

        def work() -> None:
            done = 0
            try:
                sp = prov.ensure()
                for uri, position in songs:
                    kw = {"position": position} if position is not None else {}
                    sp.playlist_add_items(pid, [uri], **kw)
                    done += 1
                self._invalidate_playlist_cache(pid)
                self.call_from_thread(self._notify, _t("[b]Put back[/b] into the playlist."))
            except Exception:
                logger.exception("undo remove failed")
                self._last_removed = (pid, songs[done:])     # U again goes on from here
                self._invalidate_playlist_cache(pid)
                self.call_from_thread(self._notify, _t("[b]Could not put it back.[/b]"), warn=True)
        threading.Thread(target=work, name="spt-undo", daemon=True).start()
