"""Unit tests for motion-mean strike velocity (no hardware)."""

from __future__ import annotations

import unittest

from strike_estimators import StrikeEstimatorSettings, estimate_strike, select_segment
from strike_velocity import SampleStrikeCurve


def _ramp_history(
    *,
    t_end: float,
    dt: float,
    rest_raw: int,
    peak_raw: int,
    rise_start: float,
    rise_duration: float,
) -> list[tuple[float, int]]:
    out: list[tuple[float, int]] = []
    t = 0.0
    while t <= t_end + 1e-9:
        if t >= rise_start:
            frac = min(1.0, (t - rise_start) / rise_duration) if rise_duration > 0 else 1.0
            raw = int(rest_raw + frac * (peak_raw - rest_raw))
        else:
            raw = rest_raw
        out.append((t, raw))
        t += dt
    return out


class TestStrikeSegment(unittest.TestCase):
    def test_motion_anchor_starts_at_motion_t0(self) -> None:
        history = _ramp_history(
            t_end=0.02,
            dt=0.001,
            rest_raw=10,
            peak_raw=400,
            rise_start=0.005,
            rise_duration=0.01,
        )
        now = 0.02
        motion_t0 = 0.005
        seg = select_segment(
            history,
            now=now,
            motion_t0=motion_t0,
            motion_rest_raw=12,
            stroke_max_ms=25.0,
        )
        self.assertGreaterEqual(seg[0][0], motion_t0 - 1e-9)


class TestStrikeVelocityOrdering(unittest.TestCase):
    def test_fast_ramp_outranks_slow(self) -> None:
        curve = SampleStrikeCurve(
            min_vel=30,
            max_vel=127,
            actuation_raw=200,
            speed_raw_per_ms_full=50.0,
            speed_weight=1.0,
            depth_weight=0.0,
        )
        settings = StrikeEstimatorSettings(stroke_max_ms=200.0)
        motion_t0 = 0.002
        fast = _ramp_history(
            t_end=0.012,
            dt=0.001,
            rest_raw=10,
            peak_raw=420,
            rise_start=0.002,
            rise_duration=0.008,
        )
        slow = _ramp_history(
            t_end=0.030,
            dt=0.001,
            rest_raw=10,
            peak_raw=420,
            rise_start=0.002,
            rise_duration=0.025,
        )
        fast_vel = estimate_strike(
            samples=fast,
            now=fast[-1][0],
            raw_inst=fast[-1][1],
            motion_t0=motion_t0,
            motion_rest_raw=12,
            stroke_peak_raw=fast[-1][1],
            scale=450,
            curve=curve,
            settings=settings,
        )
        slow_vel = estimate_strike(
            samples=slow,
            now=slow[-1][0],
            raw_inst=slow[-1][1],
            motion_t0=motion_t0,
            motion_rest_raw=12,
            stroke_peak_raw=slow[-1][1],
            scale=450,
            curve=curve,
            settings=settings,
        )
        self.assertGreater(fast_vel.velocity, slow_vel.velocity)


if __name__ == "__main__":
    unittest.main()