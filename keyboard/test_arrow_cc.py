"""Unit tests for arrow CC pair winner and integrator."""

from __future__ import annotations

import unittest

from arrow_cc import (
    VK_DOWN,
    VK_LEFT,
    VK_RIGHT,
    VK_UP,
    ArrowCcConfig,
    ArrowPair,
    arrow_rate_per_second,
    cc_value_changed,
    direction_for_vk,
    integrate_cc,
    rate_from_depth,
    stroke_relative_travel,
)
from travel_curve import TravelCurve


class DirectionTests(unittest.TestCase):
    def test_directions(self) -> None:
        self.assertEqual(direction_for_vk(VK_LEFT), -1)
        self.assertEqual(direction_for_vk(VK_DOWN), -1)
        self.assertEqual(direction_for_vk(VK_RIGHT), 1)
        self.assertEqual(direction_for_vk(VK_UP), 1)


class ArrowPairTests(unittest.TestCase):
    def test_winner_is_newer_when_both_down(self) -> None:
        pair = ArrowPair((VK_LEFT, VK_RIGHT))
        pair.key_down(VK_LEFT)
        pair.key_down(VK_RIGHT)
        self.assertEqual(pair.winner_vk(), VK_RIGHT)
        pair.key_up(VK_RIGHT)
        self.assertEqual(pair.winner_vk(), VK_LEFT)

    def test_clear(self) -> None:
        pair = ArrowPair((VK_UP, VK_DOWN))
        pair.key_down(VK_UP)
        pair.clear()
        self.assertIsNone(pair.winner_vk())


class IntegrateTests(unittest.TestCase):
    def test_left_decreases_toward_zero(self) -> None:
        v = integrate_cc(64.0, -1, 1.0, 127.0, 0.5)
        self.assertLess(v, 64.0)
        self.assertGreaterEqual(v, 0.0)

    def test_right_increases_toward_127(self) -> None:
        v = integrate_cc(64.0, 1, 1.0, 127.0, 0.5)
        self.assertGreater(v, 64.0)
        self.assertLessEqual(v, 127.0)

    def test_zero_travel_no_change(self) -> None:
        self.assertEqual(integrate_cc(50.0, -1, 0.0, 100.0, 1.0), 50.0)

    def test_clamp_at_zero(self) -> None:
        v = integrate_cc(0.5, -1, 1.0, 127.0, 10.0)
        self.assertEqual(v, 0.0)

    def test_clamp_at_127(self) -> None:
        v = integrate_cc(126.5, 1, 1.0, 127.0, 10.0)
        self.assertEqual(v, 127.0)


class StrokeRelativeTests(unittest.TestCase):
    def test_stroke_start_is_zero_travel(self) -> None:
        self.assertEqual(
            stroke_relative_travel(200, 200, 200, effective_floor=18, release_raw=8),
            0.0,
        )

    def test_deepens_within_stroke(self) -> None:
        t = stroke_relative_travel(350, 200, 350, effective_floor=18, release_raw=8)
        self.assertAlmostEqual(t, 1.0)

    def test_mid_stroke(self) -> None:
        t = stroke_relative_travel(275, 200, 350, effective_floor=18, release_raw=8)
        self.assertAlmostEqual(t, 0.5)


class DelCcPipelineTests(unittest.TestCase):
    def test_shallow_raw_slower_rate_than_deep(self) -> None:
        cfg = ArrowCcConfig(
            rate=240.0,
            raw_min=12,
            deadzone_raw=6,
            depth_exponent=2.0,
            depth_ratio=10.0,
        )
        ceiling = 730
        peak_shallow = 120
        peak_deep = 400
        r_shallow, t_shallow, _ = arrow_rate_per_second(
            120, peak_shallow, ceiling, cfg, release_raw=8
        )
        r_deep, t_deep, _ = arrow_rate_per_second(
            400, peak_deep, ceiling, cfg, release_raw=8
        )
        self.assertGreater(t_deep, t_shallow)
        self.assertGreater(r_deep, r_shallow * 2.0)

    def test_stroke_relative_was_always_full_when_peak_tracks_raw(self) -> None:
        """Documents the bug: peak==raw every poll → t_stroke always 1."""
        t = stroke_relative_travel(300, 200, 300, effective_floor=18, release_raw=8)
        self.assertAlmostEqual(t, 1.0)


class RateFromDepthTests(unittest.TestCase):
    def test_depth_ratio_scales_minimum_rate(self) -> None:
        r10 = rate_from_depth(0.0, 240.0, exponent=2.0, depth_ratio=10.0)
        r100 = rate_from_depth(0.0, 240.0, exponent=2.0, depth_ratio=100.0)
        self.assertAlmostEqual(r10, 24.0)
        self.assertAlmostEqual(r100, 2.4)
        self.assertAlmostEqual(r10 / r100, 10.0)

    def test_full_depth_is_max_rate(self) -> None:
        self.assertAlmostEqual(
            rate_from_depth(1.0, 240.0, exponent=3.0, depth_ratio=100.0),
            240.0,
        )

    def test_ratio_changes_mid_stroke_rate(self) -> None:
        r10 = rate_from_depth(0.5, 240.0, exponent=2.0, depth_ratio=10.0)
        r100 = rate_from_depth(0.5, 240.0, exponent=2.0, depth_ratio=100.0)
        self.assertGreater(r10 / r100, 1.2)


class CcValueChangedTests(unittest.TestCase):
    def test_no_change_same_int(self) -> None:
        mapped, changed = cc_value_changed(64, 64.2)
        self.assertEqual(mapped, 64)
        self.assertFalse(changed)


if __name__ == "__main__":
    unittest.main()
