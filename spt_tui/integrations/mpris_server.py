"""MPRIS server: the app shows up on D-Bus as a media player, so the keyboard's
media keys, ``playerctl``, waybar, Hyprland widgets and desktop notifications
can see what plays and control it, whichever provider is active.

(Not the old ``spotify_mpris`` provider, removed in v1.0.1, which went the
other way: it *read* a browser's MPRIS. Here the app *is* the player.)

Bus name ``org.mpris.MediaPlayer2.spt_tui`` (``playerctl -p spt_tui``). Linux
only; uses ``jeepney`` (pure Python, already installed with ``keyring``). If
there is no session bus or no jeepney it simply stays off.

One thread owns the connection: it answers method calls (Play, Pause, Next,
Seek, property Get/Set, Introspect...) and sends the queued PropertiesChanged /
Seeked signals. The app feeds it with ``update()`` from the playback poll and
receives commands through ``on_command(name, *args)`` (called on that thread:
the app hops to its UI thread itself).
"""

from __future__ import annotations

import re
import sys
import threading
import time
from typing import Callable, Optional

from ..config import logger

BUS_NAME = "org.mpris.MediaPlayer2.spt_tui"
PATH = "/org/mpris/MediaPlayer2"
IFACE_ROOT = "org.mpris.MediaPlayer2"
IFACE_PLAYER = "org.mpris.MediaPlayer2.Player"
IFACE_PROPS = "org.freedesktop.DBus.Properties"
IFACE_INTRO = "org.freedesktop.DBus.Introspectable"
NO_TRACK = "/org/mpris/MediaPlayer2/TrackList/NoTrack"
SEEK_JUMP_US = 2_000_000          # a position this far from the expected one is announced (Seeked)

INTROSPECT = """<!DOCTYPE node PUBLIC "-//freedesktop//DTD D-BUS Object Introspection 1.0//EN"
 "http://www.freedesktop.org/standards/dbus/1.0/introspect.dtd">
<node>
 <interface name="org.freedesktop.DBus.Introspectable">
  <method name="Introspect"><arg direction="out" type="s"/></method>
 </interface>
 <interface name="org.freedesktop.DBus.Properties">
  <method name="Get"><arg direction="in" type="s"/><arg direction="in" type="s"/><arg direction="out" type="v"/></method>
  <method name="GetAll"><arg direction="in" type="s"/><arg direction="out" type="a{sv}"/></method>
  <method name="Set"><arg direction="in" type="s"/><arg direction="in" type="s"/><arg direction="in" type="v"/></method>
  <signal name="PropertiesChanged"><arg type="s"/><arg type="a{sv}"/><arg type="as"/></signal>
 </interface>
 <interface name="org.mpris.MediaPlayer2">
  <method name="Raise"/><method name="Quit"/>
  <property name="CanQuit" type="b" access="read"/><property name="CanRaise" type="b" access="read"/>
  <property name="HasTrackList" type="b" access="read"/><property name="Identity" type="s" access="read"/>
  <property name="SupportedUriSchemes" type="as" access="read"/><property name="SupportedMimeTypes" type="as" access="read"/>
 </interface>
 <interface name="org.mpris.MediaPlayer2.Player">
  <method name="Next"/><method name="Previous"/><method name="Pause"/><method name="PlayPause"/>
  <method name="Stop"/><method name="Play"/>
  <method name="Seek"><arg direction="in" type="x"/></method>
  <method name="SetPosition"><arg direction="in" type="o"/><arg direction="in" type="x"/></method>
  <method name="OpenUri"><arg direction="in" type="s"/></method>
  <signal name="Seeked"><arg type="x"/></signal>
  <property name="PlaybackStatus" type="s" access="read"/><property name="LoopStatus" type="s" access="readwrite"/>
  <property name="Rate" type="d" access="readwrite"/><property name="Shuffle" type="b" access="readwrite"/>
  <property name="Metadata" type="a{sv}" access="read"/><property name="Volume" type="d" access="readwrite"/>
  <property name="Position" type="x" access="read"/><property name="MinimumRate" type="d" access="read"/>
  <property name="MaximumRate" type="d" access="read"/><property name="CanGoNext" type="b" access="read"/>
  <property name="CanGoPrevious" type="b" access="read"/><property name="CanPlay" type="b" access="read"/>
  <property name="CanPause" type="b" access="read"/><property name="CanSeek" type="b" access="read"/>
  <property name="CanControl" type="b" access="read"/>
 </interface>
</node>"""


def track_object_path(track_id) -> str:
    s = re.sub(r"[^A-Za-z0-9_]", "_", str(track_id or ""))
    return f"/org/spt_tui/track/{s}" if s else NO_TRACK


def _track_key(track: Optional[dict]) -> str:
    """The object path announced as ``mpris:trackid``. ``SetPosition`` must
    compare with the same one: a track with no ``id`` (only a uri or a name)
    used to announce one path and be compared with another, so seeking from
    the desktop was ignored (D18)."""
    if not track:
        return NO_TRACK
    return track_object_path(track.get("id") or track.get("uri") or track.get("name"))


def _dbus_str(v) -> str:
    """D-Bus strings: no NUL, valid UTF-8 (a lone surrogate from a non-UTF-8
    file name raised while serialising and broke every Metadata read, F3C-7)."""
    return str(v).replace("\x00", "").encode("utf-8", "replace").decode("utf-8")


def metadata(track: Optional[dict], dur_ms: int, art: str = "") -> dict:
    """MPRIS Metadata (a{sv}) as jeepney variants: {key: (signature, value)}.

    ``art``: file:// URL of the cover on disk, announced instead of the web one (many
    desktop widgets and wallpapers only read local files)."""
    if not track:
        return {"mpris:trackid": ("o", NO_TRACK)}
    md = {"mpris:trackid": ("o", _track_key(track))}
    if dur_ms and dur_ms > 0:
        md["mpris:length"] = ("x", int(dur_ms) * 1000)
    if track.get("name"):
        md["xesam:title"] = ("s", _dbus_str(track["name"]))
    artists = [_dbus_str(a.get("name")) for a in (track.get("artists") or []) if isinstance(a, dict) and a.get("name")]
    if artists:
        md["xesam:artist"] = ("as", artists)
    album = track.get("album") if isinstance(track.get("album"), dict) else {}
    if album.get("name"):
        md["xesam:album"] = ("s", _dbus_str(album["name"]))
    for img in album.get("images") or []:
        if not isinstance(img, dict):
            continue                  # a bare string / None: not an image entry (L4-9)
        url = str(img.get("url") or "")
        if url.startswith(("https://", "http://", "file://")):
            md["mpris:artUrl"] = ("s", _dbus_str(url))
            break
    if art:
        md["mpris:artUrl"] = ("s", _dbus_str(art))
    if track.get("uri"):
        md["xesam:url"] = ("s", _dbus_str(track["uri"]))
    return md


LOOP = {"off": "None", "context": "Playlist", "track": "Track"}
LOOP_BACK = {v: k for k, v in LOOP.items()}


class MprisServer:
    def __init__(self, on_command: Callable[..., None], *, identity: str = "spt-tui",
                 connect: Optional[Callable] = None, mono=time.monotonic, bus_name: str = BUS_NAME):
        self.on_command = on_command
        self.bus_name = bus_name
        self.identity = identity
        self._connect = connect
        self._mono = mono
        self._lock = threading.Lock()
        self._state = {"track": None, "pos_ms": 0, "dur_ms": 0, "playing": False, "shuffle": False,
                       "repeat": "off", "volume": 1.0, "can_seek": True, "at": mono()}
        self._art = ("", "")                     # (track key, file:// URL of its cover)
        self._pending = []                       # signals to send from the loop thread
        self._stop = False
        self._conn = None
        self._thread: Optional[threading.Thread] = None
        self.running = False

    # -- lifecycle ------------------------------------------------------------ #
    def start(self) -> bool:
        if not sys.platform.startswith("linux") and self._connect is None:
            return False
        try:
            if self._connect is not None:
                self._conn = self._connect()
            else:
                from jeepney.io.blocking import open_dbus_connection
                self._conn = open_dbus_connection(bus="SESSION")
            from jeepney.bus_messages import message_bus
            # A bus that never answers must not freeze the UI thread (F3C-6).
            reply = self._conn.send_and_get_reply(message_bus.RequestName(self.bus_name, 4),  # DO_NOT_QUEUE
                                                  timeout=2.0)
            if reply.body and reply.body[0] not in (1, 4):                                   # primary / already owner
                logger.info("mpris: %s is taken by another process", self.bus_name)
                self._conn.close(); self._conn = None
                return False
        except Exception as exc:
            logger.info("mpris: not available (%s)", exc)
            self._conn = None
            return False
        self.running = True
        self._thread = threading.Thread(target=self._loop, name="spt-mpris", daemon=True)
        self._thread.start()
        logger.info("mpris: serving %s", self.bus_name)
        return True

    def stop(self) -> None:
        self._stop = True

    # -- state from the app (any thread) ---------------------------------------- #
    def position_us(self) -> int:
        with self._lock:
            st = dict(self._state)
        pos = st["pos_ms"] + ((self._mono() - st["at"]) * 1000 if st["playing"] else 0)
        if st["dur_ms"]:
            pos = min(pos, st["dur_ms"])
        return int(max(0, pos) * 1000)

    def _metadata(self, st: dict) -> dict:
        key, art = self._art
        return metadata(st["track"], st["dur_ms"], art if st["track"] and key == _track_key(st["track"]) else "")

    def set_art(self, track: dict, path: str) -> None:
        """The cover of ``track`` is on disk at ``path``: announce that file from now on."""
        from pathlib import Path
        with self._lock:
            old = self._metadata(self._state)
            self._art = (_track_key(track), Path(path).as_uri())
            new = self._metadata(self._state)
            if new != old:                       # a late cover of another song changes nothing
                self._pending.append(("props", {"Metadata": ("a{sv}", new)}))

    def update(self, track: Optional[dict], pos_ms: int, dur_ms: int, playing: bool, *,
               shuffle: bool = False, repeat: str = "off", volume: Optional[float] = None,
               can_seek: bool = True) -> None:
        expected = self.position_us()
        with self._lock:
            old = dict(self._state)
            new = {"track": dict(track) if track else None, "pos_ms": int(pos_ms or 0), "dur_ms": int(dur_ms or 0),
                   "playing": bool(playing), "shuffle": bool(shuffle), "repeat": repeat or "off",
                   "volume": old["volume"] if volume is None else max(0.0, min(1.0, float(volume))),
                   "can_seek": bool(can_seek), "at": self._mono()}
            self._state = new
            changed = {}
            # The track as announced (id, else uri, else name) and the whole
            # Metadata: two songs without id but with different uris, or a cover
            # that arrives after the song started, are changes too (L4-8).
            old_id = _track_key(old["track"]) if old["track"] else None
            new_id = _track_key(new["track"]) if new["track"] else None
            new_md = self._metadata(new)
            if old_id != new_id or new_md != self._metadata(old):
                changed["Metadata"] = ("a{sv}", new_md)
            if old["playing"] != new["playing"] or bool(old["track"]) != bool(new["track"]):
                changed["PlaybackStatus"] = ("s", self._status(new))
            if old["shuffle"] != new["shuffle"]:
                changed["Shuffle"] = ("b", new["shuffle"])
            if old["repeat"] != new["repeat"]:
                changed["LoopStatus"] = ("s", LOOP.get(new["repeat"], "None"))
            if abs(old["volume"] - new["volume"]) > 0.005:
                changed["Volume"] = ("d", new["volume"])
            if changed:
                self._pending.append(("props", changed))
            if old_id == new_id and new_id and abs(new["pos_ms"] * 1000 - expected) > SEEK_JUMP_US:
                self._pending.append(("seeked", new["pos_ms"] * 1000))
            if len(self._pending) > 64:
                # Nobody drains it once the bus connection is gone (F3C-8).
                del self._pending[:-64]

    @staticmethod
    def _status(st) -> str:
        if not st["track"]:
            return "Stopped"
        return "Playing" if st["playing"] else "Paused"

    # -- properties ---------------------------------------------------------------- #
    def props(self, iface: str) -> dict:
        with self._lock:
            st = dict(self._state)
            md = self._metadata(st)
        if iface == IFACE_ROOT:
            return {"CanQuit": ("b", False), "CanRaise": ("b", False), "HasTrackList": ("b", False),
                    "Identity": ("s", self.identity), "SupportedUriSchemes": ("as", []),
                    "SupportedMimeTypes": ("as", [])}
        if iface == IFACE_PLAYER:
            has = bool(st["track"])
            return {"PlaybackStatus": ("s", self._status(st)),
                    "LoopStatus": ("s", LOOP.get(st["repeat"], "None")),
                    "Rate": ("d", 1.0), "MinimumRate": ("d", 1.0), "MaximumRate": ("d", 1.0),
                    "Shuffle": ("b", st["shuffle"]),
                    "Metadata": ("a{sv}", md),
                    "Volume": ("d", st["volume"]), "Position": ("x", self.position_us()),
                    "CanGoNext": ("b", True), "CanGoPrevious": ("b", True), "CanPlay": ("b", True),
                    "CanPause": ("b", True), "CanSeek": ("b", has and st["can_seek"]), "CanControl": ("b", True)}
        return {}

    # -- D-Bus loop (its own thread) --------------------------------------------- #
    def _loop(self) -> None:
        while not self._stop:
            try:
                msg = self._conn.receive(timeout=0.25)
            except TimeoutError:
                msg = None
            except Exception:
                logger.info("mpris: connection lost", exc_info=True)
                break
            if msg is not None:
                try:
                    self.handle(msg)
                except Exception:
                    logger.exception("mpris: handling a call failed")
            self._flush()
        try:
            self._conn.close()
        except Exception:
            pass
        self.running = False

    def _flush(self) -> None:
        from jeepney import DBusAddress, new_signal
        with self._lock:
            pending, self._pending = self._pending, []
        emitter_props = DBusAddress(PATH, interface=IFACE_PROPS)
        emitter_player = DBusAddress(PATH, interface=IFACE_PLAYER)
        for kind, data in pending:
            try:
                if kind == "props":
                    self._conn.send(new_signal(emitter_props, "PropertiesChanged", "sa{sv}as",
                                               (IFACE_PLAYER, data, [])))
                else:
                    self._conn.send(new_signal(emitter_player, "Seeked", "x", (int(data),)))
            except Exception:
                logger.debug("mpris: signal not sent", exc_info=True)

    def handle(self, msg) -> None:
        """Answer one incoming message (public for tests)."""
        from jeepney import MessageType, HeaderFields, new_method_return, new_error
        if msg.header.message_type != MessageType.method_call:
            return
        h = msg.header.fields
        iface = h.get(HeaderFields.interface, "")
        member = h.get(HeaderFields.member, "")
        path = h.get(HeaderFields.path, "")
        body = msg.body or ()

        def reply(sig=None, b=()):
            self._conn.send(new_method_return(msg, sig, b))

        def error(name, text):
            self._conn.send(new_error(msg, name, "s", (text,)))

        if path != PATH:
            return error("org.freedesktop.DBus.Error.UnknownObject", f"No object at {path}")
        if member == "Introspect" and iface in ("", IFACE_INTRO):
            return reply("s", (INTROSPECT,))
        if iface == IFACE_PROPS:
            if member == "GetAll":
                return reply("a{sv}", (self.props(body[0]),))
            if member == "Get":
                props = self.props(body[0])
                if body[1] not in props:
                    return error("org.freedesktop.DBus.Error.UnknownProperty", body[1])
                return reply("v", (props[body[1]],))
            if member == "Set":
                _iface, name, value = body
                val = value[1] if isinstance(value, tuple) else value
                if name == "Shuffle":
                    self.on_command("shuffle", bool(val))
                elif name == "LoopStatus":
                    self.on_command("repeat", LOOP_BACK.get(str(val), "off"))
                elif name == "Volume":
                    self.on_command("volume", max(0.0, min(1.0, float(val))))
                elif name == "Rate":
                    pass
                else:
                    return error("org.freedesktop.DBus.Error.PropertyReadOnly", name)
                return reply()
        if iface in (IFACE_PLAYER, "") and member in ("Next", "Previous", "Pause", "PlayPause", "Stop", "Play"):
            self.on_command(member.lower())
            return reply()
        if iface in (IFACE_PLAYER, "") and member == "Seek":
            target = self.position_us() + int(body[0])
            self.on_command("seek", max(0, target) // 1000)
            return reply()
        if iface in (IFACE_PLAYER, "") and member == "SetPosition":
            with self._lock:
                cur = _track_key(self._state["track"])
            if str(body[0]) == cur and int(body[1]) >= 0:
                self.on_command("seek", int(body[1]) // 1000)
            return reply()
        if iface in (IFACE_PLAYER, "") and member == "OpenUri":
            return error("org.freedesktop.DBus.Error.NotSupported", "OpenUri is not supported")
        if iface in (IFACE_ROOT, "") and member in ("Raise", "Quit"):
            return reply()
        return error("org.freedesktop.DBus.Error.UnknownMethod", f"{iface}.{member}")
