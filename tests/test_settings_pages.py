"""The two-pane Settings (app/settings_view.py): the fields added with it save
what they say, on a fake provider. No network, no mpv.

Run standalone:  python tests/test_settings_pages.py
"""
import _isolate  # noqa: F401
import os, sys, asyncio, tempfile
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from spt_tui import config
from spt_tui.app import SptPy

RESULTS = []
def check(name, cond, detail=""):
    RESULTS.append((name, bool(cond), detail))
    print(("PASS" if cond else "FAIL"), "-", name, (("  :: " + detail) if detail and not cond else ""))


class Fake:
    name = "fake"
    applied = 0
    def has_cached_token(self): return True
    def user_playlists(self, limit=50, offset=0): return {"items": [], "next": None, "total": 0}
    def get_playback(self): return {}
    def recently_played(self, limit=50): return {"items": []}
    def ensure(self): return self
    def fmt_duration(self, ms): return "0:00"
    def apply_audio_settings(self): Fake.applied += 1


class TApp(SptPy):
    def __init__(self):
        super().__init__()
        self.spotify = Fake()


class Ev:
    def __init__(self, box, value): self.input = box; self.value = value
    def stop(self): pass


def status(app):
    return str(app.status_line.render())


async def body():
    app = TApp()
    async with app.run_test(size=(150, 50)) as pilot:
        await pilot.pause(); await pilot.pause()
        app.action_prompt_settings(); await pilot.pause(); await pilot.pause()
        nav = app.settings_nav
        ids = [nav.get_option_at_index(i).id for i in range(nav.option_count)]
        check("ten categories (Third-party tools since 2026-12-02), Keys last", len(ids) == 10 and ids[0] == "Playback"
              and ids[-1] == "Keys" and "Third-party tools" in ids, repr(ids))
        shown = [c for c, p in app._settings_pages.items() if p.display]
        check("exactly one page is shown", shown == ["Playback"], repr(shown))

        app._settings_show("Audio"); await pilot.pause()
        eq = app.eq_select
        names = [eq.get_option_at_index(i).id for i in range(eq.option_count)]
        check("equalizer presets listed, flat first", names[0] == "flat" and "rock" in names, repr(names))
        eq.focus(); eq.highlighted = names.index("rock"); await pilot.pause()
        await pilot.press("enter"); await pilot.pause(); await asyncio.sleep(0.2)
        check("Enter on a preset saves and applies it", config.LOCAL_CFG.get("eq_preset") == "rock" and Fake.applied >= 1,
              f"{config.LOCAL_CFG.get('eq_preset')} applied={Fake.applied}")
        app.on_input_submitted(Ev(app.speed_input, "1,25x")); await pilot.pause()
        check("speed accepts 1,25x", config.LOCAL_CFG.get("speed") == 1.25, repr(config.LOCAL_CFG.get("speed")))
        app.on_input_submitted(Ev(app.speed_input, "fast")); await pilot.pause()
        check("a bad speed is refused and nothing changes", config.LOCAL_CFG.get("speed") == 1.25 and "number" in status(app))
        app.on_input_submitted(Ev(app.speed_input, "9")); await pilot.pause()
        check("speed is clamped to 2", config.LOCAL_CFG.get("speed") == 2.0)
        await pilot.press("e"); await pilot.pause()      # focus is on a list: the app key still works
        app.action_eq_next(); await pilot.pause()
        check("the EQ key cycles to the next preset", config.LOCAL_CFG.get("eq_preset") not in (None, "rock"))
        app.action_speed_reset(); await pilot.pause()
        check("speed reset", config.LOCAL_CFG.get("speed") == 1.0)

        app._settings_show("Providers"); await pilot.pause()
        good = tempfile.mkdtemp(prefix="music_")
        app.on_input_submitted(Ev(app.music_dir_input, good + "-missing")); await pilot.pause()
        check("a music folder that does not exist is refused", "music_dirs" not in config.LOCAL_CFG and "Not a folder" in status(app))
        app.on_input_submitted(Ev(app.music_dir_input, good)); await pilot.pause()
        check("music folder saved as a list", config.LOCAL_CFG.get("music_dirs") == [good], repr(config.LOCAL_CFG.get("music_dirs")))
        from spt_tui.providers.local_files import music_dirs
        check("and the provider reads it", music_dirs() == [good])
        # Pending UI 2026-11-24: a folder with an apostrophe ("someone's projects"), typed plain,
        # shell-quoted, backslash-escaped or dropped as a file:// URL, is the same folder.
        apos = os.path.join(tempfile.mkdtemp(prefix="music_"), "someone's projects")
        os.makedirs(apos)
        import pathlib
        for label, typed in (("plain", apos),
                             ("shell-quoted", "'" + apos.replace("'", "'\\''") + "'"),
                             ("backslash-escaped", apos.replace("'", "\\'").replace(" ", "\\ ")),
                             ("double-quoted", '"' + apos + '"'),
                             ("dropped file:// URL", pathlib.Path(apos).as_uri())):
            if os.name == "nt" and label in ("shell-quoted", "backslash-escaped"):
                continue                    # ways of quoting of a POSIX shell
            config.LOCAL_CFG.pop("music_dirs", None)
            app.on_input_submitted(Ev(app.music_dir_input, typed)); await pilot.pause()
            check(f"music folder with an apostrophe, {label}", config.LOCAL_CFG.get("music_dirs") == [apos],
                  f"{typed!r} -> {config.LOCAL_CFG.get('music_dirs')!r} / {status(app)}")
        app.on_input_submitted(Ev(app.music_dir_input, good + os.pathsep + apos)); await pilot.pause()
        check("two folders, one with an apostrophe", config.LOCAL_CFG.get("music_dirs") == [good, apos],
              repr(config.LOCAL_CFG.get("music_dirs")))
        app._local_rescan(); await pilot.pause()
        check("rescan on another provider explains what to do", "local" in status(app))

        app._settings_show("Downloads & files"); await pilot.pause()
        exp = os.path.join(tempfile.mkdtemp(prefix="exp_"), "new", "dir")
        app.on_input_submitted(Ev(app.export_dir_input, exp)); await pilot.pause()
        from spt_tui.library import playlist_io
        check("export folder saved and created", playlist_io.export_dir() == exp and os.path.isdir(exp))
        exp2 = os.path.join(tempfile.mkdtemp(prefix="exp_"), "someone's exports")
        app.on_input_submitted(Ev(app.export_dir_input, '"' + exp2 + '"' if os.name == "nt" else "'" + exp2.replace("'", "'\\''") + "'")); await pilot.pause()
        check("export folder with an apostrophe, shell-quoted", playlist_io.export_dir() == exp2 and os.path.isdir(exp2),
              repr(playlist_io.export_dir()))

        app._settings_show("Scrobbling & stats"); await pilot.pause()
        sl = app.scrobble_providers_select
        check("scrobble providers: defaults ticked", sorted(sl.selected) == ["local", "ytmusic"], repr(sl.selected))
        sl.select("subsonic"); await pilot.pause()
        check("ticking one saves the list", sorted(config.LOCAL_CFG.get("scrobble_providers") or []) == ["local", "subsonic", "ytmusic"],
              repr(config.LOCAL_CFG.get("scrobble_providers")))
        from spt_tui.integrations import scrobble
        from spt_tui.library import history
        check("and scrobble.py reads it", "subsonic" in scrobble.providers_enabled())
        hs = app.history_select
        hs.focus(); hs.highlighted = 1; await pilot.pause(); await pilot.press("enter"); await pilot.pause()
        check("history can be turned off", history.enabled() is False)
        check("…and Listening Stats leaves the Library menu", "Listening Stats" not in app._visible_library_items())
        hs.highlighted = 0; await pilot.press("enter"); await pilot.pause()
        check("…and comes back", history.enabled() and "Listening Stats" in app._visible_library_items())
        check("Last.fm fields: secret masked", app.lastfm_secret_input.password is True and not app.lastfm_key_input.password)

        app.settings_nav.focus(); app.settings_nav.highlighted = ids.index("Keys"); await pilot.pause()
        await pilot.press("enter"); await pilot.pause(); await pilot.pause()
        from spt_tui.app.keys_screen import KeysScreen
        check("Enter on Keys opens the key editor", isinstance(app.screen, KeysScreen), type(app.screen).__name__)
        await pilot.press("escape"); await pilot.pause()
        app.action_prompt_settings(); await pilot.pause(); await pilot.pause()
        check("Settings reopens on the category you left", app._settings_cat == "Keys")
        await pilot.press("escape"); await pilot.pause()
        check("Esc on the categories closes Settings", app._right_view is None)
        await pilot.press("ctrl+k"); await pilot.pause(); await pilot.pause()
        check("Ctrl+K opens the key editor from anywhere", isinstance(app.screen, KeysScreen))


if __name__ == "__main__":
    asyncio.run(body())
    passed = sum(1 for _, ok, _ in RESULTS if ok)
    print(f"\n==== SUMMARY (settings pages) ====\n{passed}/{len(RESULTS)} checks passed")
    sys.exit(0 if passed == len(RESULTS) else 1)
