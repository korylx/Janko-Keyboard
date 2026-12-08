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

    def test_c_major_transpose_minus_2_octaves_and_ascending(self) -> None:
        # 1=Bb1(46), 2=C2(48), 3=D2(50), ...
        nums = (46, 48, 50, 52, 54, 56, 58)
        qs = (47, 49, 51, 53, 55, 57, 59)
        row = scale_fun_row_midis(nums, qs, tonic_pc=0, mode="ionian")
        # Esc=B0(35), F1=C1(36), ..., F7=B1(47), F8=C2(48), ..., F12=G2(55)
        self.assertEqual(
            row,
            (35, 36, 38, 40, 41, 43, 45, 47, 48, 50, 52, 53, 55),
        )

    def test_pentatonic_ascends_across_octaves(self) -> None:
        nums = (48, 50, 52, 54, 56, 58, 60)
        qs = (49, 51, 53, 55, 57, 59, 61)
        row = scale_fun_row_midis(nums, qs, tonic_pc=0, mode="major_pentatonic")
        # C1(36), D1(38), E1(40), G1(43), A1(45), C2(48), ...
        self.assertEqual(row[:6], (36, 38, 40, 43, 45, 48))
        self.assertEqual(row[10], 60)


if __name__ == "__main__":
    unittest.main()