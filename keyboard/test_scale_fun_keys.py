"""Esc–F12 bass scale row and tonic column anchor."""

from __future__ import annotations

import unittest

from scale_fun_keys import (
    SCALE_FUN_SLOT_COUNT,
    VK_ESCAPE,
    VK_F1,
    VK_F12,
    scale_fun_degree_index,
    scale_fun_row_midis,
)
from scale_modes import pitch_classes_in_scale


class ScaleFunKeysTests(unittest.TestCase):
    def test_thirteen_slots(self) -> None:
        self.assertEqual(SCALE_FUN_SLOT_COUNT, 13)
        self.assertEqual(scale_fun_degree_index(VK_F1 + 5), 6)
        self.assertEqual(scale_fun_degree_index(VK_F1 + 11), 12)

    def test_c_major_f6_is_b2_not_b3(self) -> None:
        nums = (48, 50, 52, 53, 55, 57, 59)
        qs = (49, 51, 52, 54, 56, 58, 60)
        row = scale_fun_row_midis(nums, qs, tonic_pc=0, mode="ionian")
        self.assertEqual(row[6], 47)

    def test_tonic_on_2_or_w_starts_f1(self) -> None:
        nums = (48, 50, 52, 53, 55, 57, 59)
        qs = (49, 51, 52, 54, 56, 58, 60)
        row = scale_fun_row_midis(nums, qs, tonic_pc=2, mode="ionian")
        self.assertEqual(row[1] % 12, 2)
        scale = pitch_classes_in_scale(2, "ionian")
        for note in row:
            if note is not None:
                self.assertIn(note % 12, scale)

    def test_degree_index_esc(self) -> None:
        self.assertEqual(scale_fun_degree_index(VK_ESCAPE), 0)
        self.assertEqual(scale_fun_degree_index(VK_F1), 1)


if __name__ == "__main__":
    unittest.main()