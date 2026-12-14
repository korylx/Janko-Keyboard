"""Tests for travel_curve (no Windows required)."""

import unittest

from travel_curve import TravelCurve, cc127_from_raw_range, pitch_bend_from_raw_range, pitch_bend_up_from_raw_range, raw_to_travel


class TravelCurveTests(unittest.TestCase):
    def test_deadzone_and_linear(self) -> None:
        c = TravelCurve(min_vel=1, max_vel=127, deadzone=0.1, curve="linear")
        self.assertEqual(c.velocity_from_travel(0.0), 1)
        self.assertEqual(c.velocity_from_travel(0.05), 1)
        self.assertEqual(c.velocity_from_travel(1.0), 127)
        mid = c.velocity_from_travel(0.55)
        self.assertGreater(mid, 60)
        self.assertLess(mid, 70)

    def test_square_curve(self) -> None:
        c = TravelCurve(deadzone=0.0, curve="square")
        self.assertLess(c.velocity_from_travel(0.5), 64)

    def test_raw_to_travel(self) -> None:
        self.assertAlmostEqual(raw_to_travel(2048, 4096), 0.5)
        self.assertEqual(raw_to_travel(5000, 4096), 1.0)

    def test_cc_range_uses_full_scale_not_collapsed_peak(self) -> None:
        c = TravelCurve(deadzone=0.0)
        at_rest = cc127_from_raw_range(12, 12, 770, c, deadzone_raw=6)
        light = cc127_from_raw_range(80, 12, 770, c, deadzone_raw=6)
        deep = cc127_from_raw_range(700, 12, 770, c, deadzone_raw=6)
        self.assertEqual(at_rest, 0)
        self.assertGreater(light, 5)
        self.assertLess(light, 40)
        self.assertGreater(deep, 100)

    def test_cc_no_normalized_deadzone_cliff(self) -> None:
        raw_min, raw_max = 12, 770
        # Normalized 2% zeros ~18% travel → first CC often ~20 at modest raw.
        cliff = cc127_from_raw_range(150, raw_min, raw_max, TravelCurve(deadzone=0.02))
        self.assertGreater(cliff, 15)
        steps = [
            cc127_from_raw_range(r, raw_min, raw_max, TravelCurve(deadzone=0.0), deadzone_raw=18)
            for r in (30, 50, 70, 90, 110)
        ]
        self.assertTrue(all(steps[i] <= steps[i + 1] for i in range(len(steps) - 1)))
        self.assertGreater(steps[-1], steps[0])

    def test_aftertouch_style_deadzone_at_rest(self) -> None:
        raw_min = 12
        deadzone_raw = 18
        effective_floor = raw_min + deadzone_raw
        c = TravelCurve(deadzone=0.2, curve="linear")
        raw_max = 770
        for r in (12, 18, 24, 30):
            self.assertEqual(
                cc127_from_raw_range(r, raw_min, raw_max, c, deadzone_raw=deadzone_raw),
                0,
                msg=f"raw={r} should stay 0 through rest deadzone",
            )
        mid = cc127_from_raw_range(200, raw_min, raw_max, c, deadzone_raw=deadzone_raw)
        self.assertGreater(mid, 0)
        self.assertLess(mid, 127)

    def test_cc127_from_raw_range(self) -> None:
        c = TravelCurve(deadzone=0.1, curve="linear")
        self.assertEqual(cc127_from_raw_range(12, 12, 200, c, deadzone_raw=0), 0)
        self.assertEqual(cc127_from_raw_range(200, 12, 200, c, deadzone_raw=0), 127)
        mid = cc127_from_raw_range(106, 12, 200, c, deadzone_raw=0)
        self.assertGreater(mid, 50)
        self.assertLess(mid, 65)


    def test_pitch_bend_up_whole_tone(self) -> None:
        c = TravelCurve(deadzone=0.0)
        center = pitch_bend_up_from_raw_range(
            12, 12, 770, c, deadzone_raw=18, semitones=2.0
        )
        full = pitch_bend_up_from_raw_range(
            770, 12, 770, c, deadzone_raw=18, semitones=2.0
        )
        from mouse_cc import PITCH_CENTER, PITCH_MAX

        self.assertEqual(center, PITCH_CENTER)
        self.assertAlmostEqual(full, PITCH_MAX, delta=2)

    def test_pitch_bend_down_whole_tone(self) -> None:
        c = TravelCurve(deadzone=0.0)
        from mouse_cc import PITCH_CENTER

        center = pitch_bend_from_raw_range(
            12, 12, 770, c, deadzone_raw=18, semitones=2.0, direction=-1
        )
        full = pitch_bend_from_raw_range(
            770, 12, 770, c, deadzone_raw=18, semitones=2.0, direction=-1
        )
        self.assertEqual(center, PITCH_CENTER)
        self.assertAlmostEqual(full, 0, delta=2)

    def test_from_dict_allows_deadzone_up_to_0_9(self) -> None:
        self.assertAlmostEqual(TravelCurve.from_dict({"deadzone": 0.75}).deadzone, 0.75)
        self.assertAlmostEqual(TravelCurve.from_dict({"deadzone": 0.95}).deadzone, 0.9)


if __name__ == "__main__":
    unittest.main()
