"""spotipy imports ``redis`` (and with it asyncio extras and cryptography) for a token cache spt-tui
never uses: about 11 MB of RAM. It is given an empty stand-in while spotipy loads."""
from __future__ import annotations

import importlib
import sys
import types


def load() -> None:
    """Import spotipy without the real redis. Does nothing if either is already loaded."""
    if "spotipy" in sys.modules or "redis" in sys.modules:
        return
    stub = types.ModuleType("redis")
    stub.RedisError = type("RedisError", (Exception,), {})
    sys.modules["redis"] = stub
    try:
        importlib.import_module("spotipy")
    finally:
        if sys.modules.get("redis") is stub:
            del sys.modules["redis"]
