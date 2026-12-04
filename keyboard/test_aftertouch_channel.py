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


if __name__ == "__main__":
    unittest.main()
