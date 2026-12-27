"""Devices view (d key): list Spotify Connect devices and the local player, and keep the table refreshed while it is open."""

from __future__ import annotations

import threading
from textual.widgets import DataTable
from textual.css.query import NoMatches
from ..i18n import t as _t
from ..config import logger
from ..constants import GLYPHS
from ..playback.local_player import LOCAL_START_SENTINEL
from .local_player_setup import player_state


class DevicesViewMixin:
    """Devices table (part of QueueDevicesMixin)."""

    def action_manage_devices(self):
        req = getattr(self, "_require_cap", None)
        if callable(req) and not req("can_list_devices"):
            return
        self._leave_lyrics_mode()
        try:
            if getattr(self, 'level', None) == self.LVL_VIEW:
                try:
                    tbl = self.query_one('#devices_table', DataTable)
                except NoMatches:
                    tbl = None
                if tbl is not None:
                    try:
                        self._go_to_menu()
                        return
                    except Exception:
                        logger.debug("action_manage_devices: ignored exception", exc_info=True)

        except Exception:
            logger.debug("action_manage_devices: ignored exception", exc_info=True)

        self._open_devices_view()
        try:
            if getattr(self, "_devices_interval", None) is None:
                self._devices_interval = self.set_interval(5.0, self._refresh_devices_table, pause=False)
        except Exception:
            logger.exception("Device refresh could not be activated")
        self.level = self.LVL_VIEW

    def _open_devices_view(self):
        right = self._clear_right()
        # _clear_right() is removing any #devices_table already on screen: never reuse it (the
        # panel ended up empty), mount a new one once that removal is done (_mount_in_right).
        table = self._create_table_with_full_width(
            ["", "Name", "Type"], ["mark", "title", "device_type"],
            widget_id="devices_table", fields_attr="_device_fields")
        # Same frame as an open playlist or the Queue: the table borrows #right's
        # border and title, no "Devices" box inside the panel.
        table._model_rows = []
        self.right_panel.add_class("table-view")
        table._view_title = _t("Devices  (Enter: transfer playback)")
        self._refresh_table_title(table)

        def ready():
            try: table.focus()
            except Exception: logger.debug("ready: ignored exception", exc_info=True)
            self._refresh_devices_table()
        self._mount_in_right(right, table, after_mount=ready)

    def _populate_devices_table(self, table: DataTable, devs):
        """Model rows for the devices (+ the local player's start row), painted
        through _repaint_rows_from_model: the cursor survives the 5 s refresh
        and the "/" filter applies. row_to_device is keyed by model index."""
        rows = list(devs or [])
        entries = []  # (mark, name, type, device_id)

        # The local player always has a row (unless turned off with local_player_enabled): the real device
        # once Spotify lists it, else one of ours, which leads to whatever it still needs.
        lp = getattr(self, "local_player", None)
        if lp is not None and getattr(lp, "_enabled", True) \
                and lp.device_name not in {d.get("name") for d in rows}:
            if lp.is_running():
                label = _t("{} (starting…)", lp.device_name)
            elif player_state(lp) == "ready":
                label = _t("{} (start)", lp.device_name)
            else:
                label = _t("{} (set up)", lp.device_name)
            entries.append((GLYPHS["dot_off"], label, "local", LOCAL_START_SENTINEL))

        for d in rows:
            active = GLYPHS["dot_on"] if d.get("is_active") else GLYPHS["dot_off"]
            entries.append((active, d.get("name", _t("(no name)")), d.get("type", ""), d.get("id")))

        table._model_rows = [{"mark": mark, "title": name, "artist": dtype, "device_type": dtype,
                              "_device": dev_id, "type": "device"}
                             for mark, name, dtype, dev_id in entries]
        table.row_to_device = {i: r["_device"] for i, r in enumerate(table._model_rows)}
        repaint = getattr(self, "_repaint_rows_from_model", None)
        if callable(repaint):
            repaint(table)
        else:                       # bare mixin (unit tests): plain rows
            table.clear()
            for i, r in enumerate(table._model_rows):
                table.add_row(r["mark"], r["title"], _t(r["device_type"]), key=i)
        n = sum(1 for r in table._model_rows if r["_device"] != LOCAL_START_SENTINEL)
        table._view_title = _t("Devices · {}  (Enter: transfer playback)", n)
        retitle = getattr(self, "_refresh_table_title", None)
        if callable(retitle):
            retitle(table)

    def _stop_devices_interval(self):
        """Pause and drop the devices refresh interval (idempotent). Single exit
        point so every route that leaves the devices view stops the polling."""
        it = getattr(self, "_devices_interval", None)
        if it is not None:
            self._drop_timer(it)
            self._devices_interval = None

    def _refresh_devices_table(self):
        # Runs on the event-loop thread (set_interval callback). If the devices
        # view is no longer mounted, stop the interval here so no further
        # devices() network call is issued (P3: the interval used to keep firing
        # after the view was left via _back_one_level).
        # A modal on top hides the table from query_one: the view is still there,
        # so keep the interval and try again on the next tick.
        if len(getattr(self, "screen_stack", ())) > 1:
            return
        try:
            self.query_one("#devices_table", DataTable)
        except NoMatches:
            self._stop_devices_interval()
            return
        # devices() is a network call; fetch off-thread then paint on the main one.
        def worker():
            try:
                devs = self.spotify.devices()
            except Exception:
                logger.exception("Error fetching devices")
                devs = None                 # the local player's row does not depend on Spotify's answer
            def paint():
                try:
                    table = self.query_one("#devices_table", DataTable)
                except NoMatches:
                    return
                if devs is None:
                    if getattr(table, "_model_rows", None):
                        return              # keep the last list
                self._populate_devices_table(table, devs or [])
            try:
                self.call_from_thread(paint)
            except Exception:
                logger.exception("devices paint scheduling failed")
        threading.Thread(target=worker, daemon=True).start()
