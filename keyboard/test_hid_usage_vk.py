"""HID usage → VK mapping for navigation keys."""

import unittest

from hid_usage_vk import hid_usage_to_vk


class HidUsageVkTests(unittest.TestCase):
    def test_page_and_delete(self) -> None:
        self.assertEqual(hid_usage_to_vk(0x4B), 0x21)  # PgUp
        self.assertEqual(hid_usage_to_vk(0x4E), 0x22)  # PgDn
        self.assertEqual(hid_usage_to_vk(0x4C), 0x2E)  # Delete

    def test_halljoy_fn_usage(self) -> None:
        self.assertEqual(hid_usage_to_vk(1033), 1033)


if __name__ == "__main__":
    unittest.main()
