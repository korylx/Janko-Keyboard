"""StatusSink queue behavior (no Tk)."""

from __future__ import annotations

import unittest

from status_sink import StatusSink


class StatusSinkTests(unittest.TestCase):
    def test_write_and_drain(self) -> None:
        sink = StatusSink(max_lines=10)
        sink.write("one")
        sink.write("two\nthree")
        self.assertEqual(sink.lines(), ["one", "two", "three"])
        drained = list(sink.drain())
        self.assertEqual(drained, ["one", "two", "three"])
        self.assertEqual(list(sink.drain()), [])

    def test_max_lines(self) -> None:
        sink = StatusSink(max_lines=3)
        for i in range(5):
            sink.write(str(i))
        self.assertEqual(sink.lines(), ["2", "3", "4"])


if __name__ == "__main__":
    unittest.main()