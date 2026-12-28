"""spt_tui - spt-tui, a music client for the terminal built with Textual."""

from __future__ import annotations

# Single source of truth for the version: pyproject.toml reads it from here
# (hatchling dynamic version), the installer/CI read it via
# ``spt_tui.__version__``, and ``spt --version`` prints it.
__version__ = "1.3.0"

__all__ = ["SptPy", "__version__"]


def __getattr__(name):
    # Lazy: ``from spt_tui import __version__`` (``spt --version``, the CI smoke
    # test, hatch) must not import Textual and every mixin, which also created
    # the data folder and the log (F3B-8).
    if name == "SptPy":
        from .app import SptPy
        return SptPy
    raise AttributeError(f"module 'spt_tui' has no attribute {name!r}")
