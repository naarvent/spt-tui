"""MPRIS server (spt_tui/integrations/mpris_server.py): media keys / playerctl / waybar.

Unit part (no bus): real jeepney method-call messages are handed to
``MprisServer.handle`` and the replies / commands checked. Properties, Metadata,
PlaybackStatus, Seek / SetPosition, Set (Shuffle, LoopStatus, Volume), signals
queued only on real changes, Seeked on a jump.

Bus part (only when a session bus and ``playerctl`` exist): the server is
started for real and ``playerctl -p spt_tui`` reads it and sends play-pause.

Run standalone:  python tests/test_mpris_server.py
"""
import _isolate  # noqa: F401  (private data dir; before any spt_tui import)
import os, sys, shutil, subprocess, time
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

RESULTS = []
def check(name, cond, detail=""):
    RESULTS.append((name, bool(cond), detail))
    print(("PASS" if cond else "FAIL"), "-", name, (("  :: " + detail) if detail and not cond else ""))

try:
    import jeepney  # noqa: F401
except ImportError:
    print("1/1 checks passed  (skipped: no jeepney)")
    sys.exit(0)

from jeepney import DBusAddress, new_method_call, MessageType  # noqa: E402
from spt_tui.integrations import mpris_server as M  # noqa: E402

TRACK = {"id": "t1", "name": "505", "uri": "spotify:track:t1", "artists": [{"name": "Arctic Monkeys"}],
         "album": {"name": "FWN", "images": [{"url": "https://i.scdn.co/image/abc"}]}}


class Conn:
    def __init__(self): self.sent = []
    def send(self, m): self.sent.append(m)


CLOCK = [100.0]


def server():
    cmds = []
    s = M.MprisServer(lambda *a: cmds.append(a), mono=lambda: CLOCK[0])
    s._conn = Conn()
    return s, cmds


def call(s, iface, member, sig=None, body=()):
    addr = DBusAddress(M.PATH, bus_name=M.BUS_NAME, interface=iface)
    s._conn.sent.clear()
    s.handle(new_method_call(addr, member, sig, body))
    return s._conn.sent[-1] if s._conn.sent else None


def unit():
    md = M.metadata(TRACK, 254000)
    check("metadata: title, artist list, album, length in µs, art, trackid",
          md["xesam:title"] == ("s", "505") and md["xesam:artist"] == ("as", ["Arctic Monkeys"])
          and md["xesam:album"] == ("s", "FWN") and md["mpris:length"] == ("x", 254000000)
          and md["mpris:artUrl"][1].startswith("https://") and md["mpris:trackid"][0] == "o")
    check("trackid is a valid object path", M.track_object_path("spotify:track:a-b") == "/org/spt_tui/track/spotify_track_a_b")
    check("no track: NoTrack", M.metadata(None, 0) == {"mpris:trackid": ("o", M.NO_TRACK)})

    s, cmds = server()
    r = call(s, M.IFACE_PROPS, "Get", "ss", (M.IFACE_PLAYER, "PlaybackStatus"))
    check("idle: Stopped", r.header.message_type == MessageType.method_return and r.body[0] == ("s", "Stopped"))
    s.update(TRACK, 77000, 254000, True, shuffle=True, repeat="track", volume=0.5)
    r = call(s, M.IFACE_PROPS, "GetAll", "s", (M.IFACE_PLAYER,))
    props = r.body[0]
    check("GetAll: Playing, Shuffle, LoopStatus Track, Volume",
          props["PlaybackStatus"] == ("s", "Playing") and props["Shuffle"] == ("b", True)
          and props["LoopStatus"] == ("s", "Track") and props["Volume"] == ("d", 0.5), str(props)[:200])
    CLOCK[0] += 3.0
    r = call(s, M.IFACE_PROPS, "Get", "ss", (M.IFACE_PLAYER, "Position"))
    check("Position advances while playing", r.body[0] == ("x", 80000000), str(r.body))
    r = call(s, M.IFACE_PROPS, "Get", "ss", (M.IFACE_ROOT, "Identity"))
    check("Identity", r.body[0] == ("s", "spt-tui"))
    r = call(s, M.IFACE_INTRO, "Introspect")
    check("Introspect", "org.mpris.MediaPlayer2.Player" in r.body[0])

    for member, cmd in (("PlayPause", "playpause"), ("Next", "next"), ("Previous", "previous"),
                        ("Pause", "pause"), ("Play", "play"), ("Stop", "stop")):
        cmds.clear(); r = call(s, M.IFACE_PLAYER, member)
        check(f"{member} -> {cmd}", cmds == [(cmd,)] and r.header.message_type == MessageType.method_return)
    cmds.clear(); call(s, M.IFACE_PLAYER, "Seek", "x", (10_000_000,))
    check("Seek +10 s from the current position", cmds == [("seek", 90000)], str(cmds))
    cmds.clear(); call(s, M.IFACE_PLAYER, "SetPosition", "ox", (M.track_object_path("t1"), 30_000_000))
    check("SetPosition on the current track", cmds == [("seek", 30000)], str(cmds))
    cmds.clear(); call(s, M.IFACE_PLAYER, "SetPosition", "ox", (M.track_object_path("other"), 30_000_000))
    check("SetPosition on another track is ignored", cmds == [])
    # D18: a track with no id announces its uri as trackid; SetPosition must accept that one
    s.update({"uri": "file:///m/a b.flac", "name": "Local"}, 1000, 254000, True)
    tid = M.metadata({"uri": "file:///m/a b.flac", "name": "Local"}, 0)["mpris:trackid"][1]
    cmds.clear(); call(s, M.IFACE_PLAYER, "SetPosition", "ox", (tid, 20_000_000))
    check("SetPosition works for a track without id (trackid from its uri)", cmds == [("seek", 20000)], str(cmds))
    s.update(TRACK, 77000, 254000, True, shuffle=True, repeat="track", volume=0.5)
    cmds.clear(); call(s, M.IFACE_PROPS, "Set", "ssv", (M.IFACE_PLAYER, "Shuffle", ("b", False)))
    call(s, M.IFACE_PROPS, "Set", "ssv", (M.IFACE_PLAYER, "LoopStatus", ("s", "Playlist")))
    call(s, M.IFACE_PROPS, "Set", "ssv", (M.IFACE_PLAYER, "Volume", ("d", 0.8)))
    check("Set Shuffle / LoopStatus / Volume", cmds == [("shuffle", False), ("repeat", "context"), ("volume", 0.8)], str(cmds))
    r = call(s, M.IFACE_PROPS, "Set", "ssv", (M.IFACE_PLAYER, "PlaybackStatus", ("s", "Playing")))
    check("read-only property refused", r.header.message_type == MessageType.error)
    r = call(s, M.IFACE_PLAYER, "Bogus")
    check("unknown method -> error", r.header.message_type == MessageType.error)

    s, _ = server()
    s.update(TRACK, 0, 254000, True); s._pending.clear()
    CLOCK[0] += 1.0; s.update(TRACK, 1000, 254000, True)
    check("playing on: no signal", s._pending == [], str(s._pending))
    s.update(TRACK, 1000, 254000, False)
    check("pause: PlaybackStatus changed", s._pending and s._pending[-1][1].get("PlaybackStatus") == ("s", "Paused"))
    s._pending.clear(); s.update(TRACK, 120000, 254000, False)
    check("jump: Seeked", ("seeked", 120000000) in s._pending, str(s._pending))
    s._pending.clear(); s.update(dict(TRACK, id="t2", name="Other"), 0, 200000, False)
    check("new song: Metadata changed", s._pending and "Metadata" in s._pending[-1][1])
    covers()


def covers():
    """The cover on disk replaces the web URL, only for its own song."""
    s, _ = server()
    s.update(TRACK, 0, 254000, True)
    art = lambda: s.props(M.IFACE_PLAYER)["Metadata"][1].get("mpris:artUrl", ("s", ""))[1]
    s._pending.clear()
    s.set_art(dict(TRACK, id="another", uri="x:another"), "/tmp/other.img")
    check("late cover of another song: nothing announced", not s._pending and art().startswith("https://"), art())
    s.set_art(TRACK, "/tmp/a cover.img")
    check("cover on disk: file:// announced", s._pending and art() == "file:///tmp/a%20cover.img", art())
    s._pending.clear()
    s.update(TRACK, 100, 254000, True)
    check("same song again: no new signal", not s._pending, str(s._pending))
    s.update(dict(TRACK, id="next", uri="x:next"), 0, 254000, True)
    check("next song: back to its URL", art().startswith("https://"), art())


def on_bus():
    if not os.environ.get("DBUS_SESSION_BUS_ADDRESS") or not shutil.which("playerctl"):
        print("(bus part skipped: no session bus or playerctl)")
        return
    cmds = []
    # Its own name: the real app (spt_tui) may be open on this bus.
    name = f"spt_tui_test{os.getpid()}"
    s = M.MprisServer(lambda *a: cmds.append(a), bus_name=f"org.mpris.MediaPlayer2.{name}")
    if not s.start():
        check("server starts on the session bus", False, "start() failed")
        return
    try:
        s.update(TRACK, 5000, 254000, True)
        time.sleep(0.3)
        out = subprocess.run(["playerctl", "-p", name, "metadata", "--format", "{{artist}} - {{title}} | {{status}}"],
                             capture_output=True, text=True, timeout=5)
        check("playerctl reads it", out.stdout.strip() == "Arctic Monkeys - 505 | Playing", out.stdout + out.stderr)
        subprocess.run(["playerctl", "-p", name, "play-pause"], capture_output=True, timeout=5)
        for _ in range(20):
            if cmds: break
            time.sleep(0.05)
        check("playerctl play-pause reaches the app", ("playpause",) in cmds, str(cmds))
    finally:
        s.stop(); time.sleep(0.4)


def main():
    unit()
    on_bus()
    okc = sum(1 for _, c, _ in RESULTS if c)
    print(f"{okc}/{len(RESULTS)} checks passed")
    sys.exit(0 if okc == len(RESULTS) else 1)


if __name__ == "__main__":
    main()
