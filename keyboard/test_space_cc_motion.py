"""Tests for HE Space CC chord-change motion helper."""

from __future__ import annotations

import unittest

from space_cc_motion import space_cc_motion_triggered


class SpaceCcMotionTests(unittest.TestCase):
    def test_delta_inside_window(self) -> None:
        now = 1000.0
        samples = [(999.96, 40), (999.98, 50), (now, 60)]
        self.assertTrue(
            space_cc_motion_triggered(
                samples, now=now, window_s=0.05, min_delta=14
            )
        )

    def test_delta_below_threshold(self) -> None:
        now = 1000.0
        samples = [(999.97, 50), (now, 58)]
        self.assertFalse(
            space_cc_motion_triggered(
                samples, now=now, window_s=0.05, min_delta=14
            )
        )

    def test_downward_delta_counts(self) -> None:
        now = 1000.0
        samples = [(999.96, 80), (now, 60)]
        self.assertTrue(
            space_cc_motion_triggered(
                samples, now=now, window_s=0.05, min_delta=14
            )
        )

    def test_old_samples_outside_window_ignored(self) -> None:
        now = 1000.0
        samples = [(999.0, 10), (now, 50)]
        self.assertFalse(
            space_cc_motion_triggered(
                samples, now=now, window_s=0.05, min_delta=14
            )
        )

    def test_empty_samples(self) -> None:
        self.assertFalse(
            space_cc_motion_triggered([], now=1.0, window_s=0.05, min_delta=10)
        )


if __name__ == "__main__":
    unittest.main()