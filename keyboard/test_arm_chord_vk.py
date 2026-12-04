"""Config parsing for arm/disarm chord key."""

from __future__ import annotations

import unittest

from keymap import VK_A, VK_B, parse_arm_chord_vk


class ParseArmChordVkTests(unittest.TestCase):
    def test_default_is_a(self) -> None:
        self.assertEqual(parse_arm_chord_vk(None), VK_A)

    def test_letter(self) -> None:
        self.assertEqual(parse_arm_chord_vk("a"), VK_A)
        self.assertEqual(parse_arm_chord_vk("B"), VK_B)

    def test_int_vk(self) -> None:
        self.assertEqual(parse_arm_chord_vk(0x41), VK_A)


if __name__ == "__main__":
    unittest.main()
