"""Tests for channel aftertouch key selection."""

import unittest

from aftertouch_channel import last_held_key_in_order


class LastHeldKeyTests(unittest.TestCase):
    def test_empty(self) -> None:
        self.assertIsNone(last_held_key_in_order([], set()))

    def test_last_still_held(self) -> None:
        order = [(0, 1), (0, 2), (0, 3)]
        held = {(0, 1), (0, 2), (0, 3)}
        self.assertEqual(last_held_key_in_order(order, held), (0, 3))

    def test_last_released_falls_back(self) -> None:
        order = [(0, 1), (0, 2), (0, 3)]
        held = {(0, 1), (0, 2)}
        self.assertEqual(last_held_key_in_order(order, held), (0, 2))

    def test_re_press_moves_to_end(self) -> None:
        order = [(0, 1), (0, 2), (0, 1)]
        held = {(0, 1), (0, 2)}
        self.assertEqual(last_held_key_in_order(order, held), (0, 1))

    def test_aftertouch_start_and_end_pct_dampening(self) -> None:
        from unittest.mock import MagicMock, patch

        proc = MagicMock()
        with (
            patch("hook.user32", MagicMock()),
            patch("hook.LowLevelKeyboardProc", proc),
            patch("hook.LowLevelMouseProc", proc),
        ):
            from hook import KeyboardController, _AftertouchStroke

            midi = MagicMock()
            midi.channel = 0
            ctl = KeyboardController(
                midi,
                root_note=48,
                velocities={"default": 80},
                layout="extended_janko",
                hall_effect={"enabled": True, "rest_raw": 12, "release_raw": 8},
                aftertouch={"enabled": True, "deadzone": 0.0, "start_pct": 0, "end_pct": 30},
            )
            stroke = _AftertouchStroke(stroke_peak=1000, press_ceiling=1000)
            # Full press with end_pct=30% should cap around 38 (30% of 127)
            full_p = ctl._aftertouch_pressure_from_raw(1000, stroke, 1000)
            self.assertEqual(full_p, 38)
            # Inside deadzone stays 0 regardless of start_pct
            ctl.set_aftertouch_start_pct(20)
            self.assertEqual(ctl._aftertouch_pressure_from_raw(12, stroke, 1000), 0)
            # Halfway should sit between 20% (~25) and 30% (~38)
            mid_p = ctl._aftertouch_pressure_from_raw(500, stroke, 1000)
            self.assertGreaterEqual(mid_p, 25)
            self.assertLessEqual(mid_p, 38)


if __name__ == "__main__":
    unittest.main()
