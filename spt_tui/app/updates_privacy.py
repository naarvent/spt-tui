"""New-version check at startup, and the Settings pages "Updates" and
"Privacy" (spt_tui/system/update_check.py, spt_tui/privacy/privacy.py)."""

from __future__ import annotations

import os
import threading
import time

from rich.cells import cell_len
from rich.text import Text
from textual.containers import Horizontal, Vertical
from textual.widgets import Input, OptionList, Static
from textual.widgets.option_list import Option

from .. import config
from ..config import logger
from ..i18n import t as _t
from ..ui.keymap import esc as rich_escape
from .form_lists import FormOptionList
from .settings_view import section

PRIVACY_CONFIRM_S = 6.0


def _groups_of(gid: str) -> tuple:
    """The privacy groups a row of the list deletes."""
    from ..privacy import privacy
    if gid == "all":
        return tuple(privacy.GROUPS)
    return ("spotify", "caches", "history") if gid == "disconnect" else (gid,)

_PRIVACY_CHOICES = (
    ("caches", "Delete caches (covers, lyrics, playlist caches, and Import from Spotify's matches and answers)"),
    ("history", "Delete listening history, recently played, saved sessions and unsent scrobbles"),
    ("logs", "Delete the logs"),
    ("signin", "Sign out: delete the Spotify token and saved logins"),
    ("disconnect", "Disconnect Spotify: delete its token, saved logins, caches and listening history"),
    ("all", "Delete all of the above"),
)


def _facts(rows) -> Vertical:
    """``label  value`` rows: the labels in one muted column, a long value
    (the update command) wraps inside its own column."""
    w = max((cell_len(k) for k, _v in rows), default=0) + 2
    lines = []
    for k, v in rows:
        lab = Static(rich_escape(k), classes="settings-fact-label")
        lab.styles.width = w
        lines.append(Horizontal(lab, Static(v, classes="settings-fact-value"), classes="settings-fact"))
    return Vertical(*lines, classes="settings-facts")


def _status(widget, text: str) -> None:
    """The privacy confirmation line: shown only while it says something."""
    try:
        widget.update(text)
        widget.display = bool(text)
    except Exception:
        logger.debug("privacy status not updated", exc_info=True)


class UpdatesPrivacyMixin:
    # ------------------------------------------------------------------ #
    # Startup check
    # ------------------------------------------------------------------ #
    def _update_startup_check(self) -> None:
        """Worker thread. Silence on any problem; the card only when the main
        screen is free (not over the sign-in screen or another modal)."""
        from ..system import update_check as uc
        try:
            notes = uc.whats_new()
        except Exception:
            notes = None
            logger.debug("what's new failed", exc_info=True)
        if notes and not getattr(self, "_closing", False):
            try:
                self.call_from_thread(self._offer_whats_new, uc.current_version(), notes, 0)
            except Exception:
                logger.debug("what's new dropped (app closing?)", exc_info=True)
        try:
            rel = uc.check()
        except Exception:
            logger.debug("update check failed", exc_info=True)
            return
        if rel is None or getattr(self, "_closing", False):
            return
        logger.info("update check: %s available (have %s)", rel.version, uc.current_version())
        try:
            self.call_from_thread(self._offer_update, rel, 0)
        except Exception:
            logger.debug("update offer dropped (app closing?)", exc_info=True)

    def _offer_whats_new(self, version: str, notes: str, tries: int = 0) -> None:
        """The release notes card, once the main screen is free; marked seen
        when it is on screen (a closed app before that shows it next time)."""
        from ..system import update_check as uc
        from .update_screen import WhatsNewScreen
        if getattr(self, "_closing", False):
            return
        try:
            busy = len(self.screen_stack) > 1
        except Exception:
            busy = True
        if busy:
            if tries < 60:
                self.set_timer(5.0, lambda: self._offer_whats_new(version, notes, tries + 1))
            return
        self.push_screen(WhatsNewScreen(version, notes))
        uc.mark_seen(version)

    def _offer_update(self, rel, tries: int = 0, by_hand: bool = False) -> None:
        from ..system import update_check as uc
        from .update_screen import UpdateScreen
        if getattr(self, "_closing", False) or getattr(self, "_update_offered", False):
            return
        try:
            # B16 (2026-11-27): «Check now» (by hand, from Settings, which is a
            # floating card itself) opens it at once, on top.
            busy = len(self.screen_stack) > 1 and not by_hand
        except Exception:
            busy = True
        if busy:
            if tries < 60:                      # wait up to ~5 min for the sign-in etc. to close
                self.set_timer(5.0, lambda: self._offer_update(rel, tries + 1))
            return
        self._update_offered = True
        inst = uc.detect_install(tag=rel.version)
        screen = UpdateScreen(uc.current_version(), rel.version, install_kind=inst.kind,
                              command=inst.command, can_run=inst.can_run, url=rel.url)

        def done(choice) -> None:
            self._on_update_choice(choice, rel, inst)
        self.push_screen(screen, done)

    def _on_update_choice(self, choice, rel, inst) -> None:
        from ..system import update_check as uc
        if choice == "ignore":
            ok = uc.ignore_version(rel.version)
            self._notify(_t("Version {} will not be offered again. Settings > Updates checks by hand.",
                            rich_escape(rel.version)) if ok else
                         _t("Could not save the settings file (spt_config.json): the change only "
                            "lasts until you quit. See the log."), warn=not ok)
            return
        if choice != "update":
            return
        if inst.can_run:
            self._notify(_t("[b]Updating to {}…[/b] (it can take a minute)", rich_escape(rel.version)), seconds=60)

            def worker():
                out = uc.run_update(inst, wanted=rel.version)
                try:
                    self.call_from_thread(self._notify, rich_escape(out.message), warn=not out.ok, seconds=15)
                except Exception:
                    logger.debug("update result dropped", exc_info=True)
            threading.Thread(target=worker, name="spt-self-update", daemon=True).start()
            return
        if inst.kind == "git":
            self._notify(_t("Update from a terminal with: {}", rich_escape(inst.command)), seconds=30)
            return
        opened = False
        try:
            from ..system.opener import open_url
            open_url(rel.url)
            opened = True
        except Exception:
            logger.debug("release page not opened", exc_info=True)
        if not opened:
            self._notify(_t("Download it from {}", rich_escape(rel.url)), seconds=30)

    # ------------------------------------------------------------------ #
    # Settings > Updates & privacy
    # ------------------------------------------------------------------ #
    def _updates_settings_widgets(self) -> list:
        """Updates: what is installed (a small aligned table), then each list
        under its own title, the note last. Same pieces as the other pages."""
        from ..system import update_check as uc
        cfg = config.LOCAL_CFG if isinstance(config.LOCAL_CFG, dict) else {}
        self.update_check_select = FormOptionList(
            Option("On: check for new versions at startup (default)", id="on"),
            Option("Off", id="off"),
            Option("Check now", id="now"),
            classes="settings-provider-select")
        self.update_check_select.highlighted = 0 if cfg.get("update_check", True) is not False else 1
        self.update_channel_select = FormOptionList(
            Option("Stable releases (default)", id="stable"),
            Option("Also pre-releases (betas)", id="pre"),
            classes="settings-provider-select")
        self.update_channel_select.highlighted = 1 if uc.channel(cfg) == "pre" else 0
        inst = uc.detect_install()
        how = inst.command or _t("the installer from the release page")
        ign = uc.ignored(cfg)
        facts = [(_t("This version"), rich_escape(uc.current_version())),
                 (_t("Installed with"), rich_escape(inst.kind))]
        if ign:
            facts.append((_t("Skipped"), rich_escape(ign)))
        self.update_status = _facts(facts)
        return [section("Updates"),
                self.update_status,
                Static(_t("Update command"), classes="settings-field-title"),
                Static(rich_escape(how), classes="settings-code"),
                Static(_t("Check for new versions"), classes="settings-field-title"),
                self.update_check_select,
                Static(_t("Release channel"), classes="settings-field-title"),
                self.update_channel_select,
                Static("Once a day at most, the app asks GitHub for the newest release (nothing about you is "
                       "sent). Without a connection it says nothing.", classes="settings-help settings-help-wide")]

    def _privacy_settings_widgets(self) -> list:
        """Privacy: the delete list first (labels and sizes in two columns),
        the confirmation line under it, then what is kept / sent."""
        from ..privacy import privacy
        inv = {}
        try:
            inv = privacy.inventory()
        except Exception:
            logger.debug("privacy inventory failed", exc_info=True)
        rows = []
        for gid, label in _PRIVACY_CHOICES:
            members = tuple("signin" if g == "spotify" else g for g in _groups_of(gid))
            size = sum(inv.get(g, (0, 0))[1] for g in members)
            rows.append((gid, _t(label), config.format_size(size)))
        # The size first, right-aligned in its own column: the labels are long
        # and wrap on a narrow page, a size at their end then landed anywhere.
        ws = max(cell_len(r[2]) for r in rows)
        opts = [Option(Text(size.rjust(ws), style="bold") + Text("  " + text), id=gid)
                for gid, text, size in rows]
        self.privacy_select = FormOptionList(*opts, classes="settings-provider-select")
        self.privacy_status = Static("", classes="settings-warn privacy-status")
        self.privacy_status.display = False
        return [section("Privacy"),
                Static(_t("Delete local data") + "  [dim]" + _t("(Enter twice)") + "[/dim]",
                       classes="settings-field-title"),
                self.privacy_select,
                self.privacy_status,
                Static(_t("What stays on this computer"), classes="settings-field-title"),
                Static("Kept on this computer, in the data folder: caches, the listening history, saved sessions, "
                       "logs and sign-ins. Settings, keys, your local library and downloads are never deleted "
                       "here. Keys in the system keyring stay there (remove them in each account's page).",
                       classes="settings-help settings-help-wide"),
                Static(_t("What leaves it"), classes="settings-field-title"),
                Static("Sent out only when the feature is on: scrobbles to ListenBrainz / Last.fm (song, artist, "
                       "album, duration, time), Discord (song, artist, album, cover), lyrics look-ups to LRCLIB / "
                       "Spicy Lyrics (song, artist, album), the version check to GitHub (nothing about you) and, the first "
                       "start after an update, the notes of the installed version from GitHub (only the version number).",
                       classes="settings-help settings-help-wide")]

    # -- third-party tools (spt_tui/privacy/consent.py) ----------------------------- #
    def _third_party_options(self) -> list:
        from ..privacy import consent
        out = []
        from ..youtube import ytdlp_opts
        for key in consent.COMPONENTS:
            # Browser cookies: on = the setting *and* its notice (ytdlp_opts.cookies_enabled).
            on = ytdlp_opts.cookies_enabled() if key == consent.YOUTUBE_COOKIES else consent.accepted(key)
            name = consent.notice(key)["name"]
            mark = "[b]●[/b] " + _t("on") if on else "○ " + _t("off")
            hint = _t("Enter turns it off") if on else _t("Enter turns it on (shows its notice first)")
            # Two lines, like the provider list: the hint never wraps in the middle of the name.
            out.append(Option(Text.from_markup(f"{mark}  [b]{rich_escape(name)}[/b]\n      [dim]{hint}[/dim]"), id=key))
        return out

    def _third_party_settings_widgets(self) -> list:
        """Settings › Third-party tools: what is on, and a way to turn each one off again."""
        self.third_party_select = FormOptionList(*self._third_party_options(), classes="settings-provider-select")
        from ..playback import soloist
        self.local_player_select = FormOptionList(
            Option(_t("Spotify Soloist (official, your own API key)"), id="soloist", disabled=not soloist.supported()),
            Option(_t("librespot (unofficial, open source)"), id="librespot"), classes="settings-provider-select")
        self.local_player_select.highlighted = 0 if soloist.chosen(config.CACHE_DIR) == "soloist" else 1
        cfg = config.LOCAL_CFG if isinstance(config.LOCAL_CFG, dict) else {}
        set_path = cfg.get("librespot_path") if isinstance(cfg.get("librespot_path"), str) else ""
        self.librespot_path_input = Input(placeholder=set_path or _t("found on its own (PATH, next to spt)"))
        self.librespot_where_status = Static(self._librespot_where(), classes="settings-help settings-help-wide")
        # YouTube cookies from (2026-12-03): a list of the browser profiles found on this computer
        # (spt_tui/youtube/browser_profiles.py), then «cookies.txt file…» and «None». The text box is only
        # for the cookies.txt path and only shows while that is chosen.
        self.yt_cookies_select = FormOptionList(*self._yt_cookies_options(), classes="settings-provider-select")
        self._yt_cookies_highlight()
        self.yt_cookies_input = Input(placeholder=self._yt_cookies_placeholder())
        self.yt_cookies_status = Static(self._yt_cookies_where(), classes="settings-help settings-help-wide")
        self._yt_cookies_file_widgets = self._settings_field(
            "cookies.txt file", self.yt_cookies_input,
            "The path of a cookies.txt file (Netscape format) exported from your browser. Enter saves it.")
        self._yt_cookies_show_file(self._yt_cookies_current_id() == "file")
        return [section("Third-party tools"),
                Static(_t("spt-tui does not include these tools and uses them only after you turn them on and "
                          "accept their notice; you are responsible for following each service's terms. "
                          "Without them spt-tui still works: Spotify through its official Web API, "
                          "Subsonic / Navidrome and your own files."),
                       classes="settings-help settings-help-wide"),
                self.third_party_select,
                Static(_t("Local Spotify player"), classes="settings-field-title"),
                self.local_player_select,
                *self._settings_field("librespot path", self.librespot_path_input,
                                      "The librespot program for the local Spotify player. Enter with the box "
                                      "empty: find it on its own again (PATH, next to spt)."),
                self.librespot_where_status,
                Static(_t("YouTube cookies from"), classes="settings-field-title"),
                self.yt_cookies_select,
                Static(_t("The browser profile whose YouTube session yt-dlp uses, only when «Browser cookies for "
                          "YouTube» is on and only to retry a song that asks to sign in. The list shows the "
                          "browsers found on this computer (their cookies are not opened to make it). "
                          "If that profile is signed in to several Google accounts, YouTube uses the default one "
                          "(usually the first you signed in with); for another account, use a browser profile with "
                          "only that account, or a cookies.txt file."),
                       classes="settings-help settings-help-wide"),
                *self._yt_cookies_file_widgets,
                self.yt_cookies_status]

    # -- browser cookies for YouTube (spt_tui/youtube/ytdlp_opts.py) ------------------ #
    def _yt_cookies_options(self) -> list:
        """One option per detected browser profile (default profile of each browser first), an
        older saved bare browser name if there is one, then «cookies.txt file…» and «None»."""
        from ..youtube import browser_profiles, ytdlp_opts
        try:
            self._yt_cookie_profiles = browser_profiles.detect()
        except Exception:
            logger.debug("browser profiles not detected", exc_info=True)
            self._yt_cookie_profiles = []
        cur = self._yt_cookies_current_id()
        out = []

        def mark(oid: str) -> str:
            return "[b]●[/b] " if oid == cur else "○ "
        for i, p in enumerate(self._yt_cookie_profiles):
            extra = "  [dim]" + _t("(default)") + "[/dim]" if p.default else ""
            out.append(Option(Text.from_markup(mark(f"p{i}") + rich_escape(p.label) + extra), id=f"p{i}"))
        src = ytdlp_opts.cookie_source()
        if cur == "saved" and src:
            gone = ytdlp_opts.source_problem(src)
            note = _t("(not found any more)") if gone else _t("(saved earlier)")
            out.append(Option(Text.from_markup(mark("saved") + rich_escape(ytdlp_opts.source_label(src))
                                               + "  [dim]" + note + "[/dim]"), id="saved"))
        if not self._yt_cookie_profiles:
            out.append(Option(Text.from_markup("[dim]" + _t("No browser with cookies found on this computer "
                                                            "(Firefox, Zen, LibreWolf, Chrome, Brave…).") + "[/dim]"),
                              id="none_found", disabled=True))
        out.append(Option(Text.from_markup(mark("file") + _t("cookies.txt file…")), id="file"))
        out.append(Option(Text.from_markup(mark("none") + _t("None")), id="none"))
        return out

    def _yt_cookies_current_id(self) -> str:
        """The option id of what is saved: ``p<i>`` (a detected profile), ``saved`` (an older bare
        browser name, or a profile no longer found), ``file`` or ``none``."""
        from ..youtube import ytdlp_opts
        src = ytdlp_opts.cookie_source()
        if not src:
            return "none"
        if "file" in src:
            return "file"
        for i, p in enumerate(getattr(self, "_yt_cookie_profiles", None) or []):
            if src.get("profile") and ytdlp_opts.same_source(src, {"browser": p.engine, "profile": p.path}):
                return f"p{i}"
        return "saved"

    def _yt_cookies_highlight(self) -> None:
        ol = getattr(self, "yt_cookies_select", None)
        if ol is None:
            return
        cur = self._yt_cookies_current_id()
        for i in range(ol.option_count):
            if ol.get_option_at_index(i).id == cur:
                ol.highlighted = i
                return

    def _yt_cookies_show_file(self, show: bool) -> None:
        for w in getattr(self, "_yt_cookies_file_widgets", None) or []:
            try:
                w.display = bool(show)
            except Exception:
                logger.debug("cookies.txt field not shown", exc_info=True)

    @staticmethod
    def _yt_cookies_placeholder() -> str:
        from ..youtube import ytdlp_opts
        src = ytdlp_opts.cookie_source()
        if src and "file" in src:
            return ytdlp_opts.source_label(src)
        return _t("/path/to/cookies.txt")

    @staticmethod
    def _yt_cookies_where() -> str:
        from ..youtube import ytdlp_opts
        src = ytdlp_opts.cookie_source()
        problem = ytdlp_opts.source_problem(src) if src else None
        if problem:
            return _t("[b]Not usable:[/b] {}. No cookies are used until you choose again.", rich_escape(problem))
        if not ytdlp_opts.cookies_enabled():
            return _t("Browser cookies for YouTube: off.")
        if not src:
            return _t("Browser cookies for YouTube: on, but no browser or cookies.txt chosen yet (nothing is used).")
        return _t("Browser cookies for YouTube: on ({}); only to retry songs that ask to sign in.",
                  rich_escape(ytdlp_opts.source_label(src)))

    def _yt_cookies_refresh(self) -> None:
        ol = getattr(self, "yt_cookies_select", None)
        if ol is not None:
            try:
                ol.clear_options()
                ol.add_options(self._yt_cookies_options())
                self._yt_cookies_highlight()
            except Exception:
                logger.debug("cookies list not refreshed", exc_info=True)
        box = getattr(self, "yt_cookies_input", None)
        if box is not None:
            box.value = ""
            box.placeholder = self._yt_cookies_placeholder()
        status = getattr(self, "yt_cookies_status", None)
        if status is not None:
            status.update(self._yt_cookies_where())

    def _yt_cookies_choose(self, oid: str) -> None:
        """Settings › YouTube cookies from: a profile is saved (engine + its folder), «cookies.txt
        file…» opens the path box, «None» clears it."""
        from ..youtube import ytdlp_opts
        if oid == "file":
            self._yt_cookies_show_file(True)
            box = getattr(self, "yt_cookies_input", None)
            if box is not None:
                try:
                    box.focus()
                except Exception:
                    logger.debug("cookies.txt box not focused", exc_info=True)
            self._notify(_t("Write the path of the cookies.txt file and press Enter."), seconds=6)
            return
        if oid == "none":
            self._yt_cookies_show_file(False)
            if ytdlp_opts.cookie_source() is None:
                return
            self._yt_cookies_save(None)
            return
        if oid == "saved":
            return                          # what is saved stays as it is
        try:
            p = self._yt_cookie_profiles[int(oid[1:])]
        except (AttributeError, IndexError, ValueError):
            return
        self._yt_cookies_show_file(False)
        self._yt_cookies_save({"browser": p.engine, "profile": p.path, "label": p.label})

    def _set_youtube_cookies_source(self, text: str) -> None:
        """The cookies.txt box: Enter saves that path (only the path, never the cookies)."""
        from ..system import platform_support as plat
        raw = (text or "").strip()
        if not raw:
            return
        path = os.path.abspath(os.path.expanduser(plat.clean_path_input(raw) or raw))
        if not os.path.isfile(path):
            self._notify(_t("[b]No file there:[/b] write the path of a cookies.txt file."), warn=True, seconds=8)
            return
        self._yt_cookies_save({"file": path})

    def _yt_cookies_save(self, src) -> None:
        """Save a new source. With the cookies already on, a different browser / profile / file
        shows the warning card again (naming the new one) and is kept only after «I understand»."""
        from ..privacy import consent
        from ..youtube import ytdlp_opts
        from .consent_card import using_text
        if ytdlp_opts.same_source(src, ytdlp_opts.cookie_source()):
            self._yt_cookies_refresh()
            return

        def store() -> None:
            if src is None:
                saved = ytdlp_opts.set_cookie_settings(browser="", file="")
            elif "file" in src:
                saved = ytdlp_opts.set_cookie_settings(file=src["file"])
            else:
                saved = ytdlp_opts.set_cookie_settings(browser=src["browser"], profile=src["profile"],
                                                       label=src.get("label") or "")
            if not saved:
                self._notify(_t("[b]Could not save the settings[/b] (spt_config.json)."), warn=True)
            self._yt_cookies_refresh()
            self._notify(_t("[b]YouTube cookies from:[/b] {}", rich_escape(ytdlp_opts.source_label(src))))

        def kept() -> None:
            self._yt_cookies_refresh()
            self._yt_cookies_show_file(self._yt_cookies_current_id() == "file")
            self._notify(_t("[b]Not changed:[/b] the cookies stay as they were."))
        if src is not None and ytdlp_opts.cookies_enabled():
            self._with_consent(consent.YOUTUBE_COOKIES, store, kept, force=True, using=using_text(src))
            return
        store()

    def _toggle_youtube_cookies(self) -> None:
        """On -> off (and the notice is forgotten, so turning it on shows it again); off -> the
        warning card first, every time, then on."""
        from ..privacy import consent
        from ..youtube import ytdlp_opts
        key = consent.YOUTUBE_COOKIES
        name = consent.notice(key)["name"]

        def refresh() -> None:
            self._third_party_refresh()
            self._yt_cookies_refresh()
        if ytdlp_opts.cookies_enabled():
            ytdlp_opts.set_cookie_settings(enabled=False)
            if not os.environ.get(consent.ENV):
                consent.revoke(key)
            self._notify(_t("[b]Turned off:[/b] {}. It will not be used until you turn it on again.",
                            rich_escape(name)))
            refresh()
            return
        if not os.environ.get(consent.ENV):
            consent.revoke(key)             # always show the card when turning it on

        def done() -> None:
            if not ytdlp_opts.set_cookie_settings(enabled=True):
                self._notify(_t("[b]Could not save the settings[/b] (spt_config.json)."), warn=True)
            elif not ytdlp_opts.cookie_source():
                self._notify(_t("[b]Turned on:[/b] {}. Now choose a browser profile in «YouTube cookies from».",
                                rich_escape(name)), warn=True, seconds=8)
            elif ytdlp_opts.source_problem():
                self._notify(_t("[b]Turned on, but not usable:[/b] {}. Choose again in «YouTube cookies from».",
                                ytdlp_opts.source_problem() or ""), warn=True, seconds=8)
            else:
                self._notify(_t("[b]Turned on:[/b] {}", rich_escape(name)))
            refresh()
        self._with_consent(key, done)

    def _choose_local_player(self, kind: str) -> None:
        from ..playback.soloist import make_local_player
        from ..privacy import consent
        old = getattr(self, "local_player", None)
        if old is not None and getattr(old, "kind", "librespot") == kind:
            return                          # already this one: do not cut what is playing
        config.LOCAL_CFG["local_player"] = kind
        if not self._persist_local_cfg():
            return
        if old is not None:
            threading.Thread(target=old.stop, name="spt-player-stop", daemon=True).start()
            self.local_player = make_local_player(self.spotify, open_url=self._open_url_in_browser,
                                                  on_event=self._local_player_event)
            key = consent.SOLOIST if kind == "soloist" else consent.LIBRESPOT
            self._with_consent(key, self._setup_local_player)

    def _librespot_where(self) -> str:
        """Where librespot was found, or how to point to it (the installer does not ship it)."""
        lp = getattr(self, "local_player", None)
        path = None
        try:
            path = lp.binary_path() if lp is not None else None
        except Exception:
            logger.debug("librespot lookup failed", exc_info=True)
        if path:
            return _t("librespot found: {}", rich_escape(str(path)))
        from ..system.platform_support import install_hint
        return _t("librespot not found. Install it yourself ({}) or write its path in the box above.",
                  rich_escape(install_hint("librespot")))

    def _set_librespot_path(self, text: str) -> None:
        """Settings › Third-party tools › librespot path: save the program to use for the local
        Spotify player (``librespot_path`` in spt_config.json); an empty Enter clears it, so it is
        found on its own again. A folder means the librespot program inside it."""
        from ..system import platform_support as plat
        raw = (text or "").strip()
        lp = getattr(self, "local_player", None)
        if not isinstance(config.LOCAL_CFG, dict):
            config.LOCAL_CFG = {}
        box = getattr(self, "librespot_path_input", None)
        if not raw:
            if not config.LOCAL_CFG.pop("librespot_path", None):
                return                      # nothing set: an empty Enter changes nothing
            path = None
        else:
            path = os.path.abspath(os.path.expanduser(plat.clean_path_input(raw) or raw))
            if os.path.isdir(path):
                path = os.path.join(path, "librespot.exe" if os.name == "nt" else "librespot")
            if not os.path.isfile(path):
                self._notify(_t("[b]No librespot there:[/b] {}", rich_escape(path)), warn=True, seconds=7)
                return
            if os.name != "nt" and not os.access(path, os.X_OK):
                self._notify(_t("[b]That file cannot be run:[/b] {} (chmod +x)", rich_escape(path)),
                             warn=True, seconds=7)
                return
            config.LOCAL_CFG["librespot_path"] = path
        if not self._persist_local_cfg():
            return                          # it said why
        env = os.environ.get("SPT_LIBRESPOT_PATH", "").strip()
        if lp is not None and not env:
            lp._path_override = path        # the next start uses it; the environment still wins
        if box is not None:
            box.value = ""
            box.placeholder = path or _t("found on its own (PATH, next to spt)")
        status = getattr(self, "librespot_where_status", None)
        if status is not None:
            status.update(self._librespot_where())
        if env:
            self._notify(_t("[b]Saved[/b], but SPT_LIBRESPOT_PATH in the environment still wins."), warn=True, seconds=7)
        elif path:
            self._notify(_t("[b]librespot:[/b] {}", rich_escape(path)))
        else:
            self._notify(_t("[b]librespot:[/b] found on its own again."))

    def _third_party_refresh(self) -> None:
        ol = getattr(self, "third_party_select", None)
        if ol is None:
            return
        keep = ol.highlighted
        try:
            ol.clear_options()
            ol.add_options(self._third_party_options())
            if keep is not None:
                ol.highlighted = min(keep, ol.option_count - 1)
        except Exception:
            logger.debug("third-party list not refreshed", exc_info=True)

    def _ytmusic_silence(self) -> None:
        """YouTube Music was turned off: what mpv has queued from it must not keep playing."""
        self._unified_forget("ytmusic")
        prov = getattr(self, "spotify", None)
        if getattr(prov, "name", None) == "ytmusic" and callable(getattr(prov, "stop_all", None)):
            # mpv answers over a socket: never on the UI thread.
            threading.Thread(target=prov.stop_all, name="spt-ytmusic-stop", daemon=True).start()

    def _third_party_select(self, key: str) -> None:
        from ..privacy import consent
        if key == consent.YOUTUBE_COOKIES:
            self._toggle_youtube_cookies()
            return
        name = consent.notice(key)["name"]
        if consent.accepted(key):
            if os.environ.get(consent.ENV):
                self._notify(_t("[b]{}[/b] is turned on by {} in the environment.", rich_escape(name), consent.ENV),
                             warn=True)
                return
            if key in (consent.LIBRESPOT, consent.SOLOIST):
                self._turn_off_librespot(key)
                return
            consent.revoke(key)
            if key == consent.YTMUSIC:
                self._ytmusic_silence()
            self._notify(_t("[b]Turned off:[/b] {}. It will not be used until you turn it on again.",
                            rich_escape(name)))
            self._third_party_refresh()
            return

        def done() -> None:
            self._notify(_t("[b]Turned on:[/b] {}", rich_escape(name)))
            self._third_party_refresh()
            lp = getattr(self, "local_player", None)
            if lp is not None and key == (consent.SOLOIST if getattr(lp, "kind", "") == "soloist"
                                          else consent.LIBRESPOT):
                self._setup_local_player()      # with «Later»; only with Spotify as the provider
        self._with_consent(key, done)

    def on_option_list_option_selected(self, event: OptionList.OptionSelected) -> None:
        ol, oid = event.option_list, event.option.id
        if ol is getattr(self, "third_party_select", None):
            self._third_party_select(str(oid))
            return
        if ol is getattr(self, "yt_cookies_select", None):
            self._yt_cookies_choose(str(oid))
            return
        if ol is getattr(self, "local_player_select", None):
            self._choose_local_player(str(oid))
            return
        if ol is getattr(self, "update_check_select", None):
            if oid == "now":
                self._notify(_t("Checking for a new version…"), seconds=4)
                threading.Thread(target=self._update_check_now, daemon=True).start()
                return
            self._save_plain_flag("update_check", oid == "on")
            self._notify(_t("[b]Update check:[/b] on") if oid == "on" else _t("[b]Update check:[/b] off"))
        elif ol is getattr(self, "update_channel_select", None):
            self._save_plain_setting("update_channel", str(oid), needs_provider_switch=False)
            self._notify(_t("[b]Updates:[/b] stable releases") if oid == "stable"
                         else _t("[b]Updates:[/b] pre-releases too"))
        elif ol is getattr(self, "privacy_select", None):
            self._privacy_select(str(oid))

    def on_option_list_option_highlighted(self, event: OptionList.OptionHighlighted) -> None:
        # C3: moving to another option disarms the "Enter again to delete"
        # (the help says "anything else cancels").
        if event.option_list is getattr(self, "privacy_select", None) and getattr(self, "_privacy_armed", None):
            armed = self._privacy_armed
            if armed and armed[0] != getattr(event.option, "id", None):
                self._privacy_armed = None
                status = getattr(self, "privacy_status", None)
                if status is not None:
                    _status(status, "")

    def _update_check_now(self) -> None:
        from ..system import update_check as uc
        rel = uc.check(force=True)
        if rel is None:
            latest = None
            try:
                latest = uc.cached_latest(uc.channel())
            except Exception:
                pass
            msg = (_t("You have the newest version ({}).", rich_escape(uc.current_version())) if latest
                   else _t("Could not reach GitHub to check for a new version."))
            try:
                self.call_from_thread(self._notify, msg, seconds=6)
            except Exception:
                logger.debug("update check result dropped", exc_info=True)
            return
        self._update_offered = False
        try:
            self.call_from_thread(self._offer_update, rel, 0, True)
        except Exception:
            logger.debug("update offer dropped", exc_info=True)

    def _privacy_select(self, gid: str) -> None:
        from ..privacy import privacy
        now = time.monotonic()
        armed = getattr(self, "_privacy_armed", None)
        status = getattr(self, "privacy_status", None)
        if not armed or armed[0] != gid or now - armed[1] > PRIVACY_CONFIRM_S:
            self._privacy_armed = (gid, now)
            if status is not None:
                _status(status, _t("Press Enter again to delete. Anything else cancels."))
            return
        self._privacy_armed = None
        groups = _groups_of(gid)
        removed, errors = privacy.clear(groups)
        if "history" in groups or gid == "all":
            for attr in ("_history_cache", "_stats_cache"):
                if hasattr(self, attr):
                    setattr(self, attr, None)
        msg = _t("Deleted {} items.", removed)
        if errors:
            msg += " " + _t("Not deleted: {}", rich_escape("; ".join(errors[:3])))
        if "signin" in groups or "spotify" in groups:
            # The token file is gone: the client must not keep using the token it
            # already read, and the next sign-in starts at step 1 (setup_screen).
            forget = getattr(getattr(self, "spotify", None), "forget_sign_in", None)
            if callable(forget):
                try:
                    forget()
                except Exception:
                    logger.debug("forget_sign_in failed", exc_info=True)
            msg += " " + _t("Sign in again on the next start.")
        if status is not None:
            _status(status, msg)
        self._notify(msg, warn=bool(errors), seconds=8)
        refresh = getattr(self, "_settings_refresh", None)     # the sizes shown are old now
        if callable(refresh):
            refresh()
