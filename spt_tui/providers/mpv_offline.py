"""Offline copies for mpv-backed providers: download a track to the offline store, tag it, list/remove/backfill the stored copies."""

from __future__ import annotations

import os
from typing import List, Optional
from ..config import logger
from .base import ProviderError, ProviderUnsupported
from ..i18n import t as _t


class MpvOfflineMixin:
    """Offline download/store methods of MpvBackedProvider (part of MpvBackedProvider)."""

    # ------------------------------------------------------------------ #
    # Offline copies
    # ------------------------------------------------------------------ #
    def _offline_path(self, track: dict) -> Optional[str]:
        st = self.offline
        if st is None or not isinstance(track, dict) or not track.get("id"):
            return None
        try:
            return st.path_for(track["id"])
        except Exception:
            logger.exception("%s: offline lookup failed", self.name)
            return None

    def is_downloaded(self, track_id) -> bool:
        st = self.offline
        try:
            return bool(st is not None and st.has(track_id))
        except Exception:
            return False

    def _download_file(self, track: dict, dest_base: str) -> str:
        """Download ``track``'s audio to ``dest_base`` + an extension and
        return the file written. Subclasses implement it."""
        raise ProviderUnsupported(self.unsupported_message("can_download"))

    def download_track(self, track: dict) -> str:
        """Make an offline copy (blocking; call from a worker). Returns the path."""
        return self.download_track_to(self.offline, track)

    def download_track_to(self, st, track: dict) -> str:
        """``download_track`` into another store (same yt-dlp download, same
        tags): Upload to Navidrome's imports download into their own temporary
        store, never into the user's Downloaded (navidrome_import.py)."""
        if st is None:
            raise ProviderUnsupported(self.unsupported_message("can_download"))
        if not isinstance(track, dict) or not track.get("id"):
            raise ProviderError(_t("This item cannot be downloaded."))
        have = st.path_for(track["id"])
        if have:
            return have
        if "_plain_name" in track:      # C4: tags get the real name, not the list mark
            track = {**{k: v for k, v in track.items() if k != "_plain_name"}, "name": track["_plain_name"]}
        track = self._complete_for_offline(track)
        base = st.new_partial(track["id"])

        def leftovers():
            # Never leave half a file behind: <base> and <base>.<ext> (yt-dlp's
            # .part too), never another id that only starts the same (L2-4: "12"
            # and "123").
            import glob
            for f in [base] + glob.glob(glob.escape(base) + ".*"):
                try: os.remove(f)
                except OSError: pass

        try:
            produced = self._download_file(track, base)
        except Exception as exc:
            leftovers()
            if isinstance(exc, (ProviderError, ProviderUnsupported)):
                raise
            # yt-dlp raises one generic DownloadError: its message says why (removed, blocked,
            # rate limited, no format…). Keep it, classified, instead of just the class name.
            from ..youtube.download_reasons import provider_error
            raise provider_error(exc) from exc
        try:
            return self._keep_download(st, track, produced)
        except BaseException:
            leftovers()                    # disk full in the move, a probe error… (L2-3)
            raise

    def _keep_download(self, st, track: dict, produced) -> str:
        # _download_file may return (path, extra metadata) — yt-dlp knows the
        # duration; otherwise the file itself is probed.
        extra = {}
        if isinstance(produced, tuple):
            produced, extra = produced[0], dict(produced[1] or {})
        if not int(track.get("duration_ms") or 0):
            ms = int(extra.get("duration_ms") or 0)
            if not ms:
                from ..library.offline import probe_duration_ms
                ms = probe_duration_ms(produced)
            if ms:
                track = dict(track, duration_ms=ms)
        try:
            from ..library.offline import OfflineError
            info = None
            if st.tag_files:
                try:
                    info = self._tag_info(track) or {}
                except Exception:
                    logger.debug("album lookup for tags failed", exc_info=True)
            return st.add(track, produced, info)
        except OfflineError as exc:
            raise ProviderError(_t("Could not keep the download: {}.", exc)) from exc
        except OSError as exc:
            raise ProviderError(_t("Could not keep the download: {}.", exc.strerror or type(exc).__name__)) from exc

    def _tag_info(self, track: dict) -> dict:
        """Extra tag data for a download (year, track number, album artists,
        cover…), looked up online. Raise on a network failure (the copy is
        retried later); return {} when the provider simply has nothing."""
        return {}

    def _complete_for_offline(self, track: dict) -> dict:
        """Fill what a table row lost (duration, album, artists) from the
        provider's own copy of the track, without any request."""
        with self._meta_lock:
            known = self._known.get(track.get("uri")) if track.get("uri") else None
        out = {k: v for k, v in track.items() if k != "_from_row"}
        from_row = bool(track.get("_from_row"))
        if not known and from_row and self.library is not None:
            known = self.library.find_track(track["id"])
        if not known:
            return out
        for k in ("duration_ms", "album", "artists", "name"):
            if from_row or not out.get(k) or (k == "duration_ms" and not int(out.get(k) or 0)):
                if known.get(k):
                    out[k] = known[k]
        return out

    def offline_backfill(self, should_stop=None, progress=None) -> int:
        """Durations for copies stored without one (probing the files)."""
        st = self.offline
        if st is None:
            return 0
        n = st.backfill_durations(should_stop=should_stop)
        n += st.backfill_tags(info_fn=self._tag_info if st.tag_files else None, should_stop=should_stop,
                              progress=progress,
                              in_use=lambda: {e.get("filename") for e in self._entries() if e.get("filename")})
        return n

    def offline_missing_durations(self) -> int:
        st = self.offline
        if st is None:
            return 0
        # Also counts copies still without tags, so the same one-off background
        # pass (offline_backfill) handles both.
        return len(st.missing_durations()) + (len(st.untagged()) if st.tag_files else 0)

    def remove_download(self, track_id) -> bool:
        st = self.offline
        return bool(st is not None and st.remove(track_id))

    def offline_tracks(self) -> List[dict]:
        st = self.offline
        return st.tracks() if st is not None else []

    def offline_entries(self) -> List[dict]:
        st = self.offline
        return st.entries() if st is not None else []

    def offline_usage(self):
        """(bytes used, cap in bytes, number of tracks) or None without offline support."""
        st = self.offline
        if st is None:
            return None
        return st.total_bytes(), st.limit, len(st.ids())
