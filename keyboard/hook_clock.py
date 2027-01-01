"""Shared clock for hook timing. Tests advance it; live code reads it."""

from __future__ import annotations

import time

_shift_s = 0.0


def monotonic() -> float:
    return time.monotonic() + _shift_s


def perf_counter() -> float:
    return time.perf_counter() + _shift_s


def advance(ms: float) -> None:
    global _shift_s
    _shift_s += max(0.0, float(ms)) / 1000.0


def reset() -> None:
    global _shift_s
    _shift_s = 0.0
