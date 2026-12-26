"""Windows media controls (spt_tui/integrations/smtc_server.py) against a fake WinRT API.

Pinned: started through a MediaPlayer in manual mode with every button on;
the song (title, artists, album, cover), the status and the timeline reach
Windows; nothing is re-sent while the song just plays on, the timeline is on a
new song / play-pause / a jump; the buttons, a seek on Windows' bar, shuffle and
repeat requests become the app's commands; the app picks this server on Windows
(and MPRIS elsewhere); off on another OS with the real loader.

Run standalone:  python tests/test_smtc_server.py
"""
import _isolate  # noqa: F401  (private data dir; before any spt_tui import)
import os, sys, time, types
from datetime import timedelta
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from spt_tui.integrations import smtc_server as W

RESULTS = []
def check(name, cond, detail=""):
    RESULTS.append((name, bool(cond), detail))
    print(("PASS" if cond else "FAIL"), "-", name, (("  :: " + detail) if detail and not cond else ""))


class Member:
    def __init__(self, name): self.name = name


class Enum:
    def __init__(self, *names):
        for n in names:
            setattr(self, n, Member(n))


class Updater:
    def __init__(self):
        self.type = None; self.thumbnail = None; self.updates = 0
        self.music_properties = types.SimpleNamespace(title="", artist="", album_title="")
    def update(self): self.updates += 1


class Smtc:
    def __init__(self):
        self.display_updater = Updater(); self.playback_status = None; self.is_enabled = False
        self.shuffle_enabled = False; self.auto_repeat_mode = None; self.timelines = []; self.handlers = {}
    def update_timeline_properties(self, tl): self.timelines.append(tl)
    def __getattr__(self, name):
        if name.startswith("add_"):
            return lambda h: self.handlers.__setitem__(name[4:], h)
        raise AttributeError(name)


class Player:
    def __init__(self):
        self.command_manager = types.SimpleNamespace(is_enabled=True)
        self.system_media_transport_controls = Smtc()


def fake_winrt():
    return types.SimpleNamespace(
        MediaPlayer=Player, Status=Enum("PLAYING", "PAUSED", "STOPPED"), Type=Enum("MUSIC"),
        Repeat=Enum("NONE", "TRACK", "LIST"), Button=Enum("PLAY", "PAUSE", "STOP", "NEXT", "PREVIOUS"),
        Timeline=lambda: types.SimpleNamespace(),
        StreamRef=types.SimpleNamespace(create_from_uri=lambda u: ("ref", u)), Uri=lambda s: ("uri", s))


TRACK = {"id": "t1", "name": "505", "artists": [{"name": "Arctic Monkeys"}],
         "album": {"name": "FWN", "images": [{"url": "https://i.scdn.co/image/abc"}]}}
CLOCK = [100.0]


def settle(pred, timeout=2.0):
    end = time.time() + timeout
    while time.time() < end:
        if pred(): return True
        time.sleep(0.01)
    return pred()


def main():
    cmds = []
    s = W.SmtcServer(lambda *a: cmds.append(a), winrt_loader=fake_winrt, mono=lambda: CLOCK[0])
    check("starts", s.start() and s.running)
    smtc = s.smtc
    check("manual mode, every button on", s.player.command_manager.is_enabled is False and smtc.is_enabled
          and all(getattr(smtc, a) for a in ("is_play_enabled", "is_pause_enabled", "is_next_enabled",
                                               "is_previous_enabled", "is_stop_enabled")))
    check("idle: stopped", smtc.playback_status.name == "STOPPED")

    s.update(TRACK, 77000, 254000, True, shuffle=True, repeat="context")
    settle(lambda: smtc.playback_status.name == "PLAYING")
    mp = smtc.display_updater.music_properties
    check("song shown", (mp.title, mp.artist, mp.album_title) == ("505", "Arctic Monkeys", "FWN"), str(vars(mp)))
    check("cover from the URL", smtc.display_updater.thumbnail == ("ref", ("uri", "https://i.scdn.co/image/abc")))
    check("playing, shuffle, repeat list", smtc.playback_status.name == "PLAYING" and smtc.shuffle_enabled is True
          and smtc.auto_repeat_mode.name == "LIST")
    settle(lambda: smtc.timelines)
    tl = smtc.timelines[-1] if smtc.timelines else None
    check("timeline", tl and tl.end_time == timedelta(milliseconds=254000) and tl.position == timedelta(milliseconds=77000))

    n_up, n_tl = smtc.display_updater.updates, len(smtc.timelines)
    CLOCK[0] += 3.0
    s.update(TRACK, 80000, 254000, True, shuffle=True, repeat="context"); time.sleep(0.15)
    check("playing on: nothing re-sent", smtc.display_updater.updates == n_up and len(smtc.timelines) == n_tl)
    s.update(TRACK, 150000, 254000, True, shuffle=True, repeat="context")
    check("a jump: new timeline", settle(lambda: len(smtc.timelines) == n_tl + 1))
    s.update(TRACK, 150000, 254000, False, shuffle=True, repeat="context")
    check("pause: status + timeline", settle(lambda: smtc.playback_status.name == "PAUSED"))
    s.update(dict(TRACK, id="t2", name="Do I Wanna Know?"), 0, 272000, True, shuffle=False, repeat="off")
    check("new song", settle(lambda: mp.title == "Do I Wanna Know?") and smtc.auto_repeat_mode.name == "NONE")

    n_tl = len(smtc.timelines)
    s.update(dict(TRACK, id="live", name="Live stream"), 5000, 0, True)
    check("F3C-9: a song of unknown length clears the previous bar",
          settle(lambda: len(smtc.timelines) == n_tl + 1)
          and smtc.timelines[-1].end_time == timedelta(0) and smtc.timelines[-1].position == timedelta(0))
    s.update(dict(TRACK, id="live", name="Live stream"), 9000, 0, True); time.sleep(0.15)
    check("F3C-9: …only once", len(smtc.timelines) == n_tl + 1)
    s.update(TRACK, 1000, 254000, True)
    check("F3C-9: the bar comes back with a known length",
          settle(lambda: len(smtc.timelines) == n_tl + 2)
          and smtc.timelines[-1].end_time == timedelta(milliseconds=254000))

    B = s.w.Button
    for btn, cmd in ((B.PLAY, "play"), (B.PAUSE, "pause"), (B.NEXT, "next"), (B.PREVIOUS, "previous"), (B.STOP, "stop")):
        cmds.clear(); smtc.handlers["button_pressed"](smtc, types.SimpleNamespace(button=btn))
        check(f"button {cmd}", cmds == [(cmd,)], str(cmds))
    cmds.clear(); smtc.handlers["playback_position_change_requested"](smtc, types.SimpleNamespace(
        requested_playback_position=timedelta(seconds=42.5)))
    check("seek from Windows' bar", cmds == [("seek", 42500)], str(cmds))
    cmds.clear()
    smtc.handlers["shuffle_enabled_change_requested"](smtc, types.SimpleNamespace(requested_shuffle_enabled=True))
    smtc.handlers["auto_repeat_mode_change_requested"](smtc, types.SimpleNamespace(
        requested_auto_repeat_mode=s.w.Repeat.TRACK))
    check("shuffle / repeat requests", cmds == [("shuffle", True), ("repeat", "track")], str(cmds))
    s.stop()
    check("stop turns the controls off", settle(lambda: not s.running and smtc.is_enabled is False))

    if not sys.platform.startswith("win"):
        check("real loader on another OS: off", W.SmtcServer(lambda *a: None).start() is False)

    # D19: a setup slower than the wait still turns the controls on when it ends
    def slow_winrt():
        time.sleep(0.3)
        return fake_winrt()
    s2 = W.SmtcServer(lambda *a: None, winrt_loader=slow_winrt, mono=lambda: CLOCK[0])
    s2.START_WAIT = 0.05
    started = s2.start()
    check("slow setup: start() keeps the server", started is True, str(started))
    check("slow setup: running once the setup ends", settle(lambda: s2.running))
    s2.update(TRACK, 1000, 254000, True)
    check("slow setup: updates reach Windows", settle(lambda: s2.smtc.playback_status.name == "PLAYING"))
    s2.stop()

    # B9: muted (volume 0) is sent as 0.0, not "unknown" (which kept the old volume)
    from spt_tui.app.mpris_view import MprisMixin as _MM
    got = {}
    class FakeSrv:
        def update(self, *a, **kw): got.update(kw)
    class H(_MM):
        pass
    hh = H(); hh._mpris = FakeSrv(); hh._now_volume = 0
    hh._mpris_feed({"id": "x"}, 0, 1000, True)
    check("B9: volume 0 is reported as 0.0", got.get("volume") == 0.0, str(got.get("volume")))

    # the app picks SMTC on Windows
    from spt_tui.app.mpris_view import MprisMixin
    from spt_tui import config
    real_platform, real_loader = sys.platform, W.load_winrt
    os.environ.pop("SPT_MPRIS", None)
    try:
        sys.platform = "win32"; W.load_winrt = fake_winrt; config.LOCAL_CFG = {}
        class Host(MprisMixin):
            def _mpris_command(self, *a): pass
        h = Host(); h._mpris_start()
        check("the app picks SMTC on Windows", isinstance(getattr(h, "_mpris", None), W.SmtcServer))
        h._mpris_stop()
    finally:
        sys.platform, W.load_winrt = real_platform, real_loader
        os.environ["SPT_MPRIS"] = "off"

    okc = sum(1 for _, c, _ in RESULTS if c)
    print(f"{okc}/{len(RESULTS)} checks passed")
    sys.exit(0 if okc == len(RESULTS) else 1)


if __name__ == "__main__":
    main()
