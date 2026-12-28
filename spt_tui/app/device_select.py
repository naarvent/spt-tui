"""Playback device selection (devices_table rows) and the built-in local player (librespot) start-up and status."""

from __future__ import annotations

import time
import threading
from ..ui.keymap import esc as rich_escape  # Textual-safe: escapes every "[" (A5/C5)
from ..config import logger
from ..constants import GLYPHS
from ..playback.local_player import LOCAL_START_SENTINEL
from ..i18n import t as _t
from .local_player_setup import LocalPlayerSetupMixin


class DeviceSelectMixin(LocalPlayerSetupMixin):
    """Choosing the playback device and starting/reporting the local player (part of CoreMixin)."""

    def _start_local_player(self) -> None:
        """Kick off the polite local-player autostart on a daemon thread so the
        UI thread is never blocked by spawn / device-poll / get_playback."""
        lp = getattr(self, "local_player", None)
        if lp is None:
            return
        try:
            threading.Thread(target=lp.maybe_autostart, daemon=True).start()
        except Exception:
            logger.exception("Could not start local player autostart thread")

    def _resolve_device_id(self, table, row_key):
        """Device id for a ``devices_table`` selection.

        Textual hands `RowSelected` a `RowKey` object, not the plain int we
        passed as ``key=``, and `RowKey` does not compare equal to that int — so
        the direct ``row_to_device.get(event.row_key)`` always missed and Enter
        did nothing. Normalise the same way `_play_row` does for the tracks
        table: exact hit, then match by string, then the cursor row.
        """
        mapping = getattr(table, "row_to_device", None) or {}
        dev_id = mapping.get(row_key)
        if dev_id is not None:
            return dev_id
        raw = getattr(row_key, "value", row_key)
        for k, v in mapping.items():
            if str(k) == str(raw):
                return v
        getter = getattr(self, "_get_cursor_row", None)
        if getter is not None:
            row = getter(table)
            if row is not None:
                return mapping.get(row)
        return None

    def _activate_local_player(self) -> None:
        """Start the local player, reporting failure on the status line.

        librespot can die the moment it starts — its OAuth callback port already
        taken, no usable audio backend — and staying silent about that makes the
        Devices row look like it simply does nothing.
        """
        lp = getattr(self, "local_player", None)
        if lp is None:
            return
        self._local_auth_reported = False
        left = lp.days_left() if getattr(lp, "kind", "") == "soloist" else None
        if left is not None and 0 <= left <= 7:
            self.call_from_thread(self._notify, _t("This Soloist version stops working in {} days: get the "
                                                  "new one.", left), warn=True, seconds=10.0)
        try:
            dev_id = lp.start_and_activate()
        except Exception:
            logger.exception("local player activation failed")
            dev_id = None
        if dev_id:
            self._confirm_device(dev_id, getattr(lp, "device_name", ""))
            return
        if self._local_auth_reported:
            return                          # the sign-in already said what happened
        detail = getattr(lp, "last_error", None)
        msg = _t("[b]Local player did not start.[/b] ")
        msg += rich_escape(detail) if detail else _t("See the log for its output.")
        try:
            self.call_from_thread(self._notify, msg, warn=True)
        except Exception:
            logger.warning("could not report the local player failure: %s", detail)

    def _local_player_event(self, kind: str, data: dict) -> None:
        """LocalPlayer (worker thread) -> status line. The authorisation wait is
        a sticky line until it succeeds, times out or librespot dies."""
        name = getattr(getattr(self, "local_player", None), "device_name", "spt-tui Local")
        self._local_auth_reported = kind in ("auth_timeout", "auth_failed")

        def show():
            url = (data or {}).get("url") or ""
            short = (url[:60] + "…") if len(url) > 61 else url
            if kind == "pair":
                self._notify(_t("[b]Once only:[/b] open Spotify on this computer or your phone (same network), "
                                "open its devices and choose [b]{}[/b]. Waiting…", rich_escape(name)), sticky=True)
            elif kind == "auth_url":
                if data.get("opened"):
                    self._notify(_t("[b]Authorize {} in your browser[/b] (link opened). Waiting…  [dim]{} — full link in the "
                                    "log[/dim]", rich_escape(name), rich_escape(short)), sticky=True)
                else:
                    err = data.get("error") or getattr(self, "_last_open_error", None) or _t("no browser could be started")
                    self._notify(_t("[b]Could not open the browser[/b] ({}). Open this link to authorize {}: {}  [dim](also "
                                    "in the log)[/dim]", rich_escape(str(err)), rich_escape(name), rich_escape(url)),
                                 warn=True, sticky=True)
            elif kind == "auth_ok":
                self._clear_status_line()       # «open this link» must not come back
                self._notify(_t("[b]{} authorized.[/b] Starting the device…", rich_escape(name)))
            elif kind == "auth_timeout":
                self._notify(_t("[b]{} was not authorized[/b] within {} s. Open Devices (d) and choose it again to retry.", rich_escape(name), data.get('seconds', 120)), warn=True, seconds=10.0)
            elif kind == "auth_failed":
                self._notify(_t("[b]{} stopped before authorizing:[/b] {}", rich_escape(name), rich_escape(str(data.get('reason') or ''))), warn=True, seconds=10.0)
        try:
            self.call_from_thread(show)
        except Exception:
            # Already on the UI thread (tests) or closing.
            try:
                show()
            except Exception:
                logger.debug("local player event dropped: %s", kind)

    # Enter in Devices fires both action_open and DataTable.RowSelected.
    _DEVICE_SELECT_DEBOUNCE_S = 0.8

    def _select_device(self, dev_id) -> None:
        """Route a Devices-view selection. The synthetic sentinel row starts and
        activates the local librespot player; any real id transfers to it."""
        if not dev_id:
            return
        if not self._require_cap("can_list_devices"):
            return
        now = time.monotonic()
        last = getattr(self, "_last_device_select", None)
        if last and last[0] == dev_id and now - last[1] < self._DEVICE_SELECT_DEBOUNCE_S:
            return
        self._last_device_select = (dev_id, now)
        if dev_id == LOCAL_START_SENTINEL:
            self._open_local_player()
            return
        name = self._show_device_chosen(dev_id)
        def worker():
            # A6: a failed transfer (device gone: 404, 429, network) is told and logged.
            try:
                self.spotify.transfer(dev_id, force_play=True)
            except Exception as exc:
                logger.exception("device transfer failed")
                self._notify_from_thread(
                    _t("[b]Could not switch to that device:[/b] {}", rich_escape(str(exc)[:200])), warn=True)
                self._from_worker(lambda: self._refresh_devices_table())
                return
            self._confirm_device(dev_id, name)
        threading.Thread(target=worker, daemon=True).start()

    # Spotify answers "nothing is playing" for a moment after a transfer. Without asking again soon, the next
    # look at an idle player was up to 15 s away (SYNC_REMOTE_IDLE): the song sounded and spt showed nothing.
    _DEVICE_CONFIRM_WAITS_S = (0.4, 0.7, 1.0, 1.5, 2.0, 3.0)

    def _show_device_chosen(self, dev_id) -> str:
        """At once: say where the music is going and move the mark there. Returns the device's name."""
        name = ""
        try:
            table = next(iter(self.query("#devices_table")), None)
            for r in getattr(table, "_model_rows", None) or []:
                if r.get("_device") == dev_id:
                    name = str(r.get("title") or "")
            if name:
                for r in table._model_rows:
                    r["mark"] = GLYPHS["dot_on"] if r.get("_device") == dev_id else GLYPHS["dot_off"]
                self._repaint_rows_from_model(table)
            self._notify(_t("Switching to [b]{}[/b]…", rich_escape(name or _t("that device"))), seconds=10)
        except Exception:
            logger.debug("device choice not shown", exc_info=True)
        return name

    def _from_worker(self, fn, *args, **kwargs) -> None:
        try:
            self.call_from_thread(fn, *args, **kwargs)
        except Exception:
            logger.debug("device change: UI not updated", exc_info=True)

    def _confirm_device(self, dev_id, name: str) -> None:
        """Worker thread, after a transfer: look until Spotify says that device is playing (a few requests,
        spaced), then bring the playing bar and the Devices list up to date."""
        prov = getattr(self, "spotify", None)
        ask = getattr(prov, "get_playback", None)
        if not callable(ask):
            return
        self._device_confirm_seq = seq = int(getattr(self, "_device_confirm_seq", 0)) + 1
        there = playing = False
        for wait in self._DEVICE_CONFIRM_WAITS_S:
            time.sleep(wait)
            if (getattr(self, "_closing", False) or prov is not self.spotify
                    or seq != self._device_confirm_seq):
                return                      # closing, another provider, or another device chosen since
            left = getattr(prov, "rate_limit_left", None)
            if callable(left) and float(left() or 0) > 0:
                break
            pb = ask() or {}
            there = (pb.get("device") or {}).get("id") == dev_id
            playing = there and bool(pb.get("is_playing"))
            if playing:
                break
        try:
            self._sync_playback(force=True)
        except Exception:
            logger.debug("device change: sync failed", exc_info=True)
        self._from_worker(lambda: self._refresh_devices_table())
        who = rich_escape(name or _t("that device"))
        if playing:
            self._from_worker(self._notify, _t("Playing on [b]{}[/b]", who))
        elif there:
            self._from_worker(self._notify, _t("[b]{}[/b] is the active device. Nothing is playing: choose a song.", who))
        else:
            self._from_worker(self._notify, _t("Spotify has not confirmed [b]{}[/b] yet.", who), warn=True)
