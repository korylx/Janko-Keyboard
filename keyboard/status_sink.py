"""Thread-safe status lines for the GUI log (and console in dev mode)."""

from __future__ import annotations

import queue
import threading
from collections import deque
from typing import Callable, Iterator


class StatusSink:
    """Collect lines from any thread; drain on the UI thread."""

    def __init__(self, *, max_lines: int = 200) -> None:
        self._max_lines = max(1, int(max_lines))
        self._queue: queue.Queue[str | None] = queue.Queue()
        self._lines: deque[str] = deque(maxlen=self._max_lines)
        self._lock = threading.Lock()

    def write(self, message: str) -> None:
        text = message if message.endswith("\n") else message + "\n"
        for line in text.splitlines():
            if not line:
                continue
            with self._lock:
                self._lines.append(line)
            self._queue.put(line)

    def lines(self) -> list[str]:
        with self._lock:
            return list(self._lines)

    def drain(self) -> Iterator[str]:
        while True:
            try:
                line = self._queue.get_nowait()
            except queue.Empty:
                break
            if line is None:
                continue
            yield line

    def close(self) -> None:
        self._queue.put(None)