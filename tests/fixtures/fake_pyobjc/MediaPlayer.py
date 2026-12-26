"""FAKE of PyObjC's MediaPlayer for tests (tests/test_macos_nowplaying.py).

Only the names spt_tui/integrations/macos_nowplaying.py uses, with the PyObjC spelling
(``setNowPlayingInfo_``, ``addTargetWithHandler_``…). Records what it is told in
``LOG`` and, in the end-to-end test, the fake run loop (Foundation.py) fires the
registered handlers as if a media key had been pressed.
"""
LOG = []
HANDLERS = {}

MPRemoteCommandHandlerStatusSuccess = 0
MPRemoteCommandHandlerStatusCommandFailed = 200
MPNowPlayingPlaybackStatePlaying = 1
MPNowPlayingPlaybackStatePaused = 2
MPNowPlayingPlaybackStateStopped = 3
MPNowPlayingInfoMediaTypeAudio = 1
MPMediaItemPropertyTitle = "title"
MPMediaItemPropertyArtist = "artist"
MPMediaItemPropertyAlbumTitle = "albumTitle"
MPMediaItemPropertyPlaybackDuration = "playbackDuration"
MPMediaItemPropertyArtwork = "artwork"
MPNowPlayingInfoPropertyElapsedPlaybackTime = "MPNowPlayingInfoPropertyElapsedPlaybackTime"
MPNowPlayingInfoPropertyPlaybackRate = "MPNowPlayingInfoPropertyPlaybackRate"
MPNowPlayingInfoPropertyMediaType = "MPNowPlayingInfoPropertyMediaType"


class _Command:
    def __init__(self, name):
        self.name = name
        self.enabled = False

    def setEnabled_(self, v):
        self.enabled = bool(v)
        LOG.append(("enabled", self.name, bool(v)))

    def addTargetWithHandler_(self, fn):
        HANDLERS[self.name] = fn
        return object()


class MPRemoteCommandCenter:
    _shared = None

    def __init__(self):
        self._cmds = {}

    @classmethod
    def sharedCommandCenter(cls):
        if cls._shared is None:
            cls._shared = cls()
        return cls._shared

    def _c(self, name):
        return self._cmds.setdefault(name, _Command(name))

    def playCommand(self): return self._c("play")
    def pauseCommand(self): return self._c("pause")
    def togglePlayPauseCommand(self): return self._c("playpause")
    def nextTrackCommand(self): return self._c("next")
    def previousTrackCommand(self): return self._c("previous")
    def stopCommand(self): return self._c("stop")
    def changePlaybackPositionCommand(self): return self._c("position")


class MPNowPlayingInfoCenter:
    _default = None

    def __init__(self):
        self.info = None
        self.state = 0

    @classmethod
    def defaultCenter(cls):
        if cls._default is None:
            cls._default = cls()
        return cls._default

    def setNowPlayingInfo_(self, d):
        self.info = None if d is None else dict(d)
        LOG.append(("info", self.info))

    def setPlaybackState_(self, s):
        self.state = s
        LOG.append(("state", s))


class MPMediaItemArtwork:
    @classmethod
    def alloc(cls):
        return cls()

    def initWithBoundsSize_requestHandler_(self, size, handler):
        self.size = size
        self.image = handler(size)
        return self


class _Event:
    def __init__(self, t):
        self._t = t

    def positionTime(self):
        return self._t
