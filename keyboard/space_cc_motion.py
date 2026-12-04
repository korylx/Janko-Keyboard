"""HE Space sustain CC motion detection for legato chord-change (F-dual)."""

from __future__ import annotations

from collections.abc import Sequence


def space_cc_motion_triggered(
    samples: Sequence[tuple[float, int]],
    *,
    now: float,
    window_s: float,
    min_delta: int,
) -> bool:
    """True if |latest_cc - oldest_cc| within the lookback window >= min_delta."""
    if not samples or window_s <= 0 or min_delta <= 0:
        return False
    cc_now = samples[-1][1]
    oldest_cc: int | None = None
    for t, cc in samples:
        if now - t > window_s:
            continue
        if oldest_cc is None:
            oldest_cc = cc
    if oldest_cc is None:
        return False
    return abs(cc_now - oldest_cc) >= min_delta