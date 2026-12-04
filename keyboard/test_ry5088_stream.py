"""Unit tests for RY5088 stream framing (no Windows)."""

import unittest

from ry5088_stream import (
    find_stream_pair,
    parse_stream_sample,
    rongyuan_feature_request,
    stream_disable_request,
    stream_enable_request,
)


class Ry5088StreamTests(unittest.TestCase):
    def test_parse_valid(self) -> None:
        buf = bytearray(32)
        buf[0] = 5
        buf[1] = 0x1B
        buf[2] = 0x34
        buf[3] = 0x02
        buf[4] = 7
        parsed = parse_stream_sample(buf)
        self.assertEqual(parsed, (7, 0x234))

    def test_parse_rejects(self) -> None:
        self.assertIsNone(parse_stream_sample(b"\x00" * 32))
        bad = bytearray(32)
        bad[0] = 5
        bad[1] = 0x1A
        bad[4] = 1
        self.assertIsNone(parse_stream_sample(bad))

    def test_enable_request(self) -> None:
        en = stream_enable_request()
        self.assertEqual(en[1], 0x1B)
        self.assertEqual(en[2], 1)
        dis = stream_disable_request()
        self.assertEqual(dis[2], 0)

    def test_checksum(self) -> None:
        r = rongyuan_feature_request(0x8F)
        self.assertEqual(r[1], 0x8F)
        self.assertEqual((sum(r[1:8]) + r[8]) & 0xFF, 255)

    def test_find_stream_pair(self) -> None:
        rows = [
            {
                "path": r"\\?\hid#vid_3151&pid_5029#ctrl",
                "vid": 0x3151,
                "pid": 0x5029,
                "usage_page": 0xFFFF,
                "usage": 2,
                "feature_len": 1,
                "in_len": 0,
                "receiver": False,
            },
            {
                "path": r"\\?\hid#vid_3151&pid_5029#in",
                "vid": 0x3151,
                "pid": 0x5029,
                "usage_page": 0xFFFF,
                "usage": 1,
                "feature_len": 0,
                "in_len": 0,
                "receiver": False,
            },
        ]
        pair = find_stream_pair(rows, 0x3151, 0x5029)
        self.assertIsNotNone(pair)
        assert pair is not None
        self.assertIn("ctrl", pair.control_path)
        self.assertIn("in", pair.input_path)


if __name__ == "__main__":
    unittest.main()
