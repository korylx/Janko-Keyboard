"""Tests for velocity_sample (no Windows hook required)."""

import unittest
from unittest.mock import patch

from velocity_sample import VelocityModel, clamp_velocity


class ClampTests(unittest.TestCase):
    def test_clamp(self) -> None:
        self.assertEqual(clamp_velocity(0), 1)
        self.assertEqual(clamp_velocity(200), 127)
        self.assertEqual(clamp_velocity(64.4), 64)


class FixedModeTests(unittest.TestCase):
    def test_starts_at_default(self) -> None:
        m = VelocityModel.from_config({"mode": "fixed", "fixed": {"default": 80}})
        self.assertEqual(m.sample(), 80)

    def test_hold_delta_from_shifted_base(self) -> None:
        m = VelocityModel.from_config(
            {
                "mode": "fixed",
                "fixed": {"default": 80},
                "left_alt": -10,
                "right_alt": 15,
            }
        )
        m.nudge_shift("right")
        self.assertEqual(m.sample(), 92)
        self.assertEqual(m.sample(hold_delta=-10), 82)
        self.assertEqual(m.sample(hold_delta=15), 107)

    def test_shift_nudge_persists(self) -> None:
        m = VelocityModel.from_config(
            {
                "mode": "fixed",
                "fixed": {"default": 80},
                "left_shift_increment": -10,
                "right_shift_increment": 5,
            }
        )
        m.nudge_shift("right")
        self.assertEqual(m.sample(), 85)


class HumanizeModeTests(unittest.TestCase):
    def test_zero_sd_is_level(self) -> None:
        m = VelocityModel.from_config({"mode": "humanize", "humanize": {"mean": 88, "sd": 0}})
        for _ in range(20):
            self.assertEqual(m.sample(), 88)

    def test_hold_delta_shifts_humanize_mean(self) -> None:
        m = VelocityModel.from_config(
            {
                "mode": "humanize",
                "humanize": {"mean": 80, "sd": 0},
                "left_alt": -12,
            }
        )
        self.assertEqual(m.sample(hold_delta=-12), 68)

    def test_shift_changes_humanize_center(self) -> None:
        m = VelocityModel.from_config(
            {
                "mode": "humanize",
                "humanize": {"mean": 80, "sd": 0},
                "right_shift_increment": 12,
            }
        )
        m.nudge_shift("right")
        self.assertEqual(m.sample(), 92)

    @patch("velocity_sample.random.gauss", return_value=5.0)
    def test_gaussian_sample(self, _gauss: object) -> None:
        m = VelocityModel.from_config(
            {"mode": "humanize", "humanize": {"mean": 80, "sd": 10, "correlation": 0}}
        )
        self.assertEqual(m.sample(), 85)
        self.assertEqual(m.sample(hold_delta=10), 95)

    def test_presets_and_set_base_level(self) -> None:
        m = VelocityModel.from_config(
            {
                "mode": "humanize",
                "humanize": {"mean": 80, "sd": 0},
                "presets": [40, 55, 70, 85, 100, 115],
            }
        )
        self.assertEqual(m.presets, [40, 55, 70, 85, 100, 115])
        m.set_base_level(99)
        self.assertEqual(m.sample(), 99)

    def test_right_modifier_wins_delta(self) -> None:
        m = VelocityModel.from_config(
            {"mode": "fixed", "fixed": {"default": 80}, "left_alt": -20, "right_alt": 10}
        )
        d = VelocityModel.hold_delta_from_modifiers(True, True, m.alt_hold)
        self.assertEqual(m.sample(hold_delta=d), 90)


if __name__ == "__main__":
    unittest.main()
