"""Pure scheduling, sorting, and speed-mapping helpers for chord strumming."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable


@dataclass(frozen=True)
class StrumStep:
    """One scheduled note in an active strum."""

    key: tuple[int, int]
    note: int
    velocity: int
    fire_at: float


@dataclass
class StrumSession:
    """In-flight directional strum state."""

    steps: list[StrumStep]
    next_index: int = 0


def strum_step_ms_from_velocity(
    vel: int,
    *,
    fast_ms: float = 10.0,
    slow_ms: float = 85.0,
) -> float:
    """Map MIDI strike velocity (1..127) to per-note step gap in milliseconds."""
    lo = max(1.0, min(float(fast_ms), float(slow_ms)))
    hi = max(lo, float(fast_ms), float(slow_ms))
    t = max(0.0, min(1.0, (int(vel) - 1) / 126.0))
    return hi - t * (hi - lo)


def sort_strum_targets(
    entries: Iterable[tuple[tuple[int, int], int]],
    *,
    high_to_low: bool,
) -> list[tuple[tuple[int, int], int]]:
    """Sort ``((device, vk), midi_note)`` ascending (low->high) or descending."""
    items = list(entries)
    if high_to_low:
        items.sort(key=lambda item: (-int(item[1]), -int(item[0][1]), -int(item[0][0])))
    else:
        items.sort(key=lambda item: (int(item[1]), int(item[0][1]), int(item[0][0])))
    return items


def build_strum_schedule(
    targets: Iterable[tuple[tuple[int, int], int]],
    *,
    step_ms: float,
    strum_vel: int,
    now: float,
) -> list[StrumStep]:
    """Create timestamped ``StrumStep`` entries starting at ``now``."""
    step_s = max(0.0, float(step_ms) / 1000.0)
    vel = max(1, min(127, int(strum_vel)))
    return [
        StrumStep(
            key=key,
            note=int(note),
            velocity=vel,
            fire_at=float(now) + idx * step_s,
        )
        for idx, (key, note) in enumerate(targets)
    ]
