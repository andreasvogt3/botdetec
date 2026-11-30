"""UTF-8 safe Rich Console factory shared by CLI entry points and inspection scripts."""

from __future__ import annotations

import contextlib
import sys

from rich.console import Console


def make_safe_console(width: int = 120) -> Console:
    """Create a UTF-8 safe Rich Console that will not crash on Windows cp1252 consoles."""
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if callable(reconfigure):
            with contextlib.suppress(AttributeError, OSError, ValueError):
                reconfigure(encoding="utf-8", errors="replace")
    return Console(width=width, legacy_windows=False)
