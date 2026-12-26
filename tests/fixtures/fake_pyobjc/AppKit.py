"""FAKE of PyObjC's AppKit for tests (tests/test_macos_nowplaying.py)."""
LOG = []
NSApplicationActivationPolicyProhibited = 2


class NSApplication:
    _shared = None

    @classmethod
    def sharedApplication(cls):
        if cls._shared is None:
            cls._shared = cls()
        return cls._shared

    def setActivationPolicy_(self, p):
        LOG.append(("policy", p))
        return True


class NSImage:
    @classmethod
    def alloc(cls):
        return cls()

    def initWithData_(self, data):
        if not data or not getattr(data, "raw", b"").startswith(b"IMG"):
            return None
        self.data = data
        return self

    def size(self):
        return (300.0, 300.0)
