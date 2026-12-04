"""Unit tests for modifier key-up mapping (no Windows hook required)."""

from __future__ import annotations

import unittest

from hook import (
    LLKHF_EXTENDED,
    VK_CONTROL,
    VK_LCONTROL,
    VK_LSHIFT,
    VK_RCONTROL,
    VK_RSHIFT,
    VK_SHIFT,
    canonical_modifier_vk,
    modifier_event_vks,
)


class CanonicalModifierVkTests(unittest.TestCase):
    def test_generic_shift_is_left_without_extended(self) -> None:
        self.assertEqual(canonical_modifier_vk(VK_SHIFT, 0), VK_LSHIFT)

    def test_generic_shift_is_right_with_extended(self) -> None:
        self.assertEqual(canonical_modifier_vk(VK_SHIFT, LLKHF_EXTENDED), VK_RSHIFT)

    def test_generic_ctrl_sides(self) -> None:
        self.assertEqual(canonical_modifier_vk(VK_CONTROL, 0), VK_LCONTROL)
        self.assertEqual(canonical_modifier_vk(VK_CONTROL, LLKHF_EXTENDED), VK_RCONTROL)

    def test_left_shift_unchanged(self) -> None:
        self.assertEqual(canonical_modifier_vk(VK_LSHIFT, 0), VK_LSHIFT)


class ModifierEventVksTests(unittest.TestCase):
    def test_left_shift_down_stays_left(self) -> None:
        self.assertEqual(
            modifier_event_vks(VK_LSHIFT, 0, False, False, False),
            (VK_LSHIFT,),
        )

    def test_generic_shift_up_releases_held_left(self) -> None:
        self.assertEqual(
            modifier_event_vks(VK_SHIFT, 0, True, True, False),
            (VK_LSHIFT,),
        )

    def test_generic_shift_up_releases_held_right_if_that_was_down(self) -> None:
        self.assertEqual(
            modifier_event_vks(VK_SHIFT, 0, True, False, True),
            (VK_RSHIFT,),
        )

    def test_generic_shift_up_releases_both_if_both_were_down(self) -> None:
        self.assertEqual(
            modifier_event_vks(VK_SHIFT, 0, True, True, True),
            (VK_LSHIFT, VK_RSHIFT),
        )

    def test_generic_shift_up_with_none_held_defaults_left(self) -> None:
        self.assertEqual(
            modifier_event_vks(VK_SHIFT, 0, True, False, False),
            (VK_LSHIFT,),
        )

    def test_extended_generic_up_is_right(self) -> None:
        self.assertEqual(
            modifier_event_vks(VK_SHIFT, LLKHF_EXTENDED, True, True, True),
            (VK_RSHIFT,),
        )

    def test_generic_ctrl_up_releases_left(self) -> None:
        self.assertEqual(
            modifier_event_vks(VK_CONTROL, 0, True, True, False),
            (VK_LCONTROL,),
        )


if __name__ == "__main__":
    unittest.main()
