"""Bottom border of the Now Playing frame: progress of a long job (Send to Navidrome, Import from
Spotify) with a spinner like the one of Search, and, since 2026-11-26, the status messages when the
key-hints bar is hidden (the default): one line, cut with «…» (the whole text goes to the log),
warnings in orange. With both, the message goes first and the job keeps its spinner after it.
With the key-hints bar shown, messages keep their own row (core._place_status_line).

Esc does NOT cancel a job any more (it used to win over the menus and cancelled imports by accident):
the job is cancelled with ``Ctrl+X`` (action ``cancel_job``)."""
from __future__ import annotations

from ..config import logger
from ..i18n import t as _t

SPIN = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"
CANCEL_KEY = "Ctrl+X"


class JobProgressMixin:
    _job_text = ""
    _job_spin_i = 0
    _job_timer = None
    _job_end_timer = None

    # -- drawing ---------------------------------------------------------- #
    def _job_paint(self) -> None:
        self._now_border_paint()

    def _now_border_paint(self) -> None:
        """Paint the border subtitle from the job (``_job_text`` while its timer runs) and the
        message (``_border_msg`` = (markup, warn) or None). Plain strings in, markup only from
        the message (it is the same markup the status line shows)."""
        try:
            w = self.query_one("#now_wrap")
        except Exception:
            return
        from textual.content import Content
        total = max(16, (getattr(getattr(self, "size", None), "width", 100) or 100) - 8)
        job_on = self._job_timer is not None
        msg = getattr(self, "_border_msg", None)
        w.set_class(bool(msg and msg[1]), "-msgwarn")
        w.set_class(bool(msg) and not job_on, "-msg")
        job = ""
        if job_on:
            text = " ".join(str(self._job_text).split())
            suffix = _t("{} cancel", CANCEL_KEY) if getattr(self, "_job_cancellable", True) else ""
            job = f"{SPIN[self._job_spin_i % len(SPIN)]} {text}" + (f" · {suffix}" if suffix else "")
        if not msg:
            if len(job) > total:
                job = job[:total - 1] + "…"
            # B08 (2026-11-27): Content, not str: a str is read as markup
            # («Song [Live].opus» lost its «[Live]», a «[/]» raised).
            w.border_subtitle = Content(job)
            return
        try:
            content = Content.from_markup(" ".join(str(msg[0]).split()))
        except Exception:
            content = Content(" ".join(str(msg[0]).split()))
        if job:
            # The message gets most of the line; the job at least its spinner.
            msg_room = max(10, min(content.cell_length, total * 2 // 3, total - 4))
            job_room = total - msg_room - 3
            job = job if len(job) <= job_room else (job[:max(1, job_room - 1)] + "…" if job_room > 8 else job[0])
        else:
            msg_room = total
        if content.cell_length > msg_room:
            if getattr(self, "_border_logged", None) != msg[0]:
                self._border_logged = msg[0]
                logger.info("message (cut on screen): %s", content.plain)
            content = content.truncate(msg_room, ellipsis=True)
        w.border_subtitle = Content.assemble(content, " · " if job else "", job) if job else content

    def _job_tick(self) -> None:
        if getattr(self, "_closing", False):
            return self._job_clear()
        self._job_spin_i = (self._job_spin_i + 1) % len(SPIN)
        self._job_paint()

    # -- API -------------------------------------------------------------- #
    def _job_cancelling(self) -> bool:
        """A cancel was already asked: the job is finishing (it makes the playlists with what arrived)."""
        # Only a job that is still alive: the event of a job that already ended stays set, and
        # it made the NEXT job (the other kind) show «Stopping…» without Ctrl+X from its start.
        ev = getattr(self, "_navidrome_cancel", None)
        if ev is not None and ev.is_set() and bool(getattr(self, "_navidrome_running_now", lambda: False)()):
            return True
        ev = getattr(self, "_import_cancel", None)
        return bool(ev is not None and ev.is_set() and getattr(self, "_import_running", False))

    def _job_busy_message(self) -> str:
        """What to say when something is started while a job is still alive."""
        if self._job_cancelling():
            return _t("[b]The job is stopping[/b]: it is finishing the playlists with what already arrived. "
                      "Try again in a few seconds.")
        return _t("[b]A Navidrome / import job is already running[/b] (Ctrl+X cancels it).")

    def _job_bar(self, text: str, *, cancellable: bool = True) -> None:
        """UI thread. Show/refresh the job line."""
        if self._job_cancelling():
            cancellable = False                    # the progress that keeps arriving must not re-offer Ctrl+X
            if not str(text).startswith(("Stopping", "Parando")):
                text = _t("Stopping: {}", text)
        self._job_text = text
        self._job_cancellable = cancellable
        self._job_cancel_end_timer()
        try:
            self.query_one("#now_wrap").add_class("-job")
        except Exception:
            return
        if self._job_timer is None:
            try:
                self._job_timer = self.set_interval(0.12, self._job_tick)
            except Exception:
                self._job_timer = None
        self._job_paint()

    def _job_bar_threadsafe(self, text: str, **kw) -> None:
        try:
            self.call_from_thread(lambda: self._job_bar(text, **kw))
        except Exception:
            if not getattr(self, "_closing", False):
                logger.debug("job bar update dropped")

    def _job_cancel_end_timer(self) -> None:
        t = self._job_end_timer
        if t is not None:
            try:
                t.stop()
            except Exception:
                logger.debug("job end timer stop failed")
            self._job_end_timer = None

    def _job_clear(self) -> None:
        """UI thread. Remove the job line (spinner stopped, border back as it was)."""
        self._job_cancel_end_timer()
        t, self._job_timer = self._job_timer, None
        if t is not None:
            try:
                t.stop()
            except Exception:
                logger.debug("job timer stop failed")
        try:
            self.query_one("#now_wrap").remove_class("-job")
        except Exception:
            pass
        self._now_border_paint()           # a message on the border stays
        # Mejora 2026-11-26: the «Cancel the job?» pop-up has nothing left to cancel: close it
        # (it stayed open and «Cancel job» did nothing). To revert: delete this block.
        try:
            from .playlist_dialogs import CancelJobScreen
            if isinstance(self.screen, CancelJobScreen) and not self._job_running():
                self.screen.dismiss(None)
        except Exception:
            logger.debug("closing the cancel pop-up after the job failed", exc_info=True)

    def _job_clear_threadsafe(self) -> None:
        try:
            self.call_from_thread(self._job_clear)
        except Exception:
            if not getattr(self, "_closing", False):
                logger.debug("job bar clear dropped")

    # -- Ctrl+X ----------------------------------------------------------- #
    def _job_running(self) -> bool:
        ev = getattr(self, "_navidrome_cancel", None)
        nav = bool(getattr(self, "_navidrome_running_now", lambda: False)()) and ev is not None and not ev.is_set()
        sp = bool(getattr(self, "_import_running", False)) and not getattr(self, "_import_cancel", None).is_set() \
            if getattr(self, "_import_cancel", None) is not None else False
        return nav or sp

    def action_cancel_job(self) -> None:
        """Ctrl+X: a pop-up asks first (like the delete / discard cards); only «Cancel job» stops it."""
        if not self._job_running():
            self._notify(self._job_busy_message() if self._job_cancelling() else _t("No import or upload is running."),
                         warn=self._job_cancelling())
            return
        from .playlist_dialogs import CancelJobScreen
        if isinstance(self.screen, CancelJobScreen):
            return
        self.push_screen(CancelJobScreen(), self._cancel_job_answer)

    def _cancel_job_answer(self, yes) -> None:
        if yes is not True:
            return
        for name in ("_cancel_spotify_import", "_cancel_navidrome_job"):
            fn = getattr(self, name, None)
            if callable(fn) and fn():
                return
