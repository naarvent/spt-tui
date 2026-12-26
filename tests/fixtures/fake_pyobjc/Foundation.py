"""FAKE of PyObjC's Foundation for tests (tests/test_macos_nowplaying.py).

``NSRunLoop.runUntilDate_`` stands for Cocoa delivering events: once the app has
sent a song (Now Playing info set), it presses play/pause and seeks to 12.5 s by
calling the handlers MediaPlayer.py recorded, exactly once each.
"""
import time

import MediaPlayer

TICKS = []


class NSData:
    def __init__(self, raw):
        self.raw = raw

    @classmethod
    def dataWithBytes_length_(cls, b, n):
        return cls(bytes(b[:n]))


class NSDate:
    @classmethod
    def dateWithTimeIntervalSinceNow_(cls, s):
        return s


class NSRunLoop:
    _cur = None
    fired = False

    @classmethod
    def currentRunLoop(cls):
        if cls._cur is None:
            cls._cur = cls()
        return cls._cur

    def runUntilDate_(self, seconds):
        TICKS.append(seconds)
        center = MediaPlayer.MPNowPlayingInfoCenter.defaultCenter()
        if not NSRunLoop.fired and center.info and "playpause" in MediaPlayer.HANDLERS:
            NSRunLoop.fired = True
            MediaPlayer.HANDLERS["playpause"](object())
            MediaPlayer.HANDLERS["position"](MediaPlayer._Event(12.5))
        time.sleep(min(float(seconds), 0.02))
        return True
