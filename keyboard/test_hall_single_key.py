"""Hall single-key timing: analytic poll budget + actuation stale-read simulation."""

from __future__ import annotations

import sys
import unittest

from attackshark_analog import FACTORY_3123
from hall_poll_model import (
    page_for_slot,
    simulate_stale_at_actuation,
    slot_refresh_hz,
    slot_refresh_interval_cycles,
    stroke_sample_history,
)
from strike_estimators import StrikeEstimatorSettings, estimate_strike
from strike_velocity import SampleStrikeCurve
from hid_usage_vk import hid_usage_to_vk


def slot_for_vk(vk: int) -> int:
    for slot, usage in enumerate(FACTORY_3123):
        if not usage:
            continue
        if hid_usage_to_vk(usage) == vk:
            return slot
    return -1


VK_1 = 0x31
SLOT_1 = slot_for_vk(VK_1)


class PollScheduleTests(unittest.TestCase):
    def test_digit_one_maps_slot_seven_page_zero(self) -> None:
        self.assertEqual(SLOT_1, 7)
        self.assertEqual(page_for_slot(SLOT_1), 0)

    def test_page_zero_refresh_interval_bounded(self) -> None:
        interval = slot_refresh_interval_cycles(SLOT_1, window=512)
        self.assertGreater(interval, 1.0)
        self.assertLess(interval, 3.0)

    def test_default_exchange_yields_enough_slot_hz_for_strike_window(self) -> None:
        hz = slot_refresh_hz(SLOT_1, exchange_delay_ms=1.0, poll_interval_ms=0.0)
        self.assertGreater(hz, 30.0, "page-0 slot should refresh well above 30 Hz at 1ms exchange")
        samples_in_12ms = hz * 0.012
        self.assertGreater(
            samples_in_12ms,
            0.35,
            "expect at least ~0.35 fresh page-0 samples per 12ms window (mean)",
        )

    def test_poll_interval_300_kills_update_rate(self) -> None:
        hz_ok = slot_refresh_hz(SLOT_1, exchange_delay_ms=1.0, poll_interval_ms=0.0)
        hz_bad = slot_refresh_hz(SLOT_1, exchange_delay_ms=1.0, poll_interval_ms=300.0)
        self.assertLess(hz_bad, 4.0)
        self.assertGreater(hz_ok / hz_bad, 10.0)


class StrikeReplayTests(unittest.TestCase):
    def test_motion_mean_ranks_fast_above_slow_ramp(self) -> None:
        history = stroke_sample_history(
            slot_refresh_hz=1000.0,
            press_to_actuation_ms=12.0,
            rise_duration_ms=4.0,
            rise_start_ms=4.0,
            rest_raw=12,
            peak_raw=440,
            actuation_raw=200,
        )
        now = history[-1][0]
        curve = SampleStrikeCurve(
            min_vel=30,
            max_vel=127,
            window_ms=20.0,
            actuation_raw=200,
            speed_raw_per_ms_full=67.0,
            speed_weight=1.0,
            depth_weight=0.0,
        )
        vel = estimate_strike(
            samples=history,
            now=now,
            raw_inst=history[-1][1],
            motion_t0=0.004,
            motion_rest_raw=12,
            stroke_peak_raw=history[-1][1],
            scale=450,
            curve=curve,
            settings=StrikeEstimatorSettings(stroke_max_ms=200.0),
        )
        self.assertGreater(vel.velocity, 40)


class HookVsPollSimulationTests(unittest.TestCase):
    """Model: actuation at hook time reads cache; poll may lag behind true travel."""

    def test_fast_press_can_show_zero_at_hook_while_window_has_signal(self) -> None:
        hz = slot_refresh_hz(SLOT_1, exchange_delay_ms=1.0)
        out = simulate_stale_at_actuation(
            slot_refresh_hz=hz,
            strike_window_ms=12.0,
            press_to_actuation_ms=8.0,
            rise_duration_ms=6.0,
            rest_raw=0,
            peak_raw=500,
            actuation_raw=120,
        )
        self.assertGreaterEqual(out["samples_in_window"], 1)
        if out["stale_zero_at_actuation"]:
            self.assertGreater(out["raw_peak_in_window"], out["raw_at_actuation"])

    def test_slow_poll_causes_zero_peak_at_actuation(self) -> None:
        out = simulate_stale_at_actuation(
            slot_refresh_hz=3.0,
            strike_window_ms=12.0,
            press_to_actuation_ms=10.0,
            rise_duration_ms=8.0,
            rest_raw=0,
            peak_raw=600,
            actuation_raw=120,
        )
        self.assertLessEqual(out["samples_in_window"], 1)
        self.assertEqual(out["raw_at_actuation"], 0)
        self.assertEqual(out["raw_peak_in_window"], 0)

    def test_hook_first_sample_problem_when_actuation_before_first_poll(self) -> None:
        """Digital actuation at 2ms; analog rise begins at 2ms; 200 Hz polls → last sample at 0ms is rest."""
        out = simulate_stale_at_actuation(
            slot_refresh_hz=200.0,
            strike_window_ms=12.0,
            press_to_actuation_ms=2.0,
            rise_duration_ms=8.0,
            rise_start_ms=2.0,
            rest_raw=0,
            peak_raw=700,
            actuation_raw=120,
        )
        self.assertEqual(out["raw_at_actuation"], 0)
        self.assertEqual(out["delta_in_window"], 0)


@unittest.skipUnless(sys.platform == "win32", "live HID bench requires Windows")
class LiveSingleKeyBench(unittest.TestCase):
    """Run: py -3 test_hall_single_key.py LiveSingleKeyBench.test_bench_key_one

    Press and hold the `1` key when prompted (~8 s).
    """

    def test_bench_key_one(self) -> None:
        from attackshark_analog import _bench_key_main

        code = _bench_key_main([None, None, hex(VK_1), "--seconds", "8"])
        self.assertEqual(code, 0)


if __name__ == "__main__":
    unittest.main()
