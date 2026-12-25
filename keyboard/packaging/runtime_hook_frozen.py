"""PyInstaller runtime hook: log fatal errors beside the exe (windowed build has no console)."""

from __future__ import annotations

import sys
import traceback
from pathlib import Path


def _crash_log_path() -> Path:
    if getattr(sys, "frozen", False):
        import os

        d = Path(os.environ.get("APPDATA") or str(Path.home())) / "LinearQwertyMidi"
        try:
            d.mkdir(parents=True, exist_ok=True)
            return d / "LinearQwertyMidi-crash.log"
        except OSError:
            return Path(sys.executable).resolve().parent / "LinearQwertyMidi-crash.log"
    return Path.cwd() / "LinearQwertyMidi-crash.log"


def _write_crash(exc_type, exc, tb) -> None:
    try:
        path = _crash_log_path()
        text = "".join(traceback.format_exception(exc_type, exc, tb))
        path.write_text(text, encoding="utf-8")
    except OSError:
        pass


def _excepthook(exc_type, exc, tb) -> None:
    _write_crash(exc_type, exc, tb)
    sys.__excepthook__(exc_type, exc, tb)


if getattr(sys, "frozen", False):
    sys.excepthook = _excepthook