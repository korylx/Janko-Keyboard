"""Channel aftertouch key selection and MPE per-note channel allocation."""

from __future__ import annotations

from collections import deque
from collections.abc import Iterable, Sequence


def last_held_key_in_order(
    order: Sequence[tuple[int, int]],
    held: set[tuple[int, int]],
) -> tuple[int, int] | None:
    """Return the most recently pressed key in ``order`` that is still in ``held``."""
    for key in reversed(order):
        if key in held:
            return key
    return None


class MpeChannelAllocator:
    """LRU allocator for MPE member channels (default 1..15, 0-indexed)."""

    def __init__(self, channels: Iterable[int] = range(1, 16)) -> None:
        self._channels: tuple[int, ...] = tuple(channels)
        self._free: deque[int] = deque(self._channels)
        self._key_to_ch: dict[tuple[int, int], int] = {}
        self._active_order: deque[tuple[int, int]] = deque()

    def channel_for(self, key: tuple[int, int]) -> int | None:
        return self._key_to_ch.get(key)

    def allocate(self, key: tuple[int, int]) -> tuple[int, tuple[int, int] | None]:
        """Assign an MPE channel for ``key``; returns ``(ch, evicted_key)``."""
        existing = self._key_to_ch.get(key)
        if existing is not None:
            return existing, None
        evicted: tuple[int, int] | None = None
        if self._free:
            ch = self._free.popleft()
        else:
            evicted = self._active_order.popleft()
            ch = self._key_to_ch.pop(evicted)
        self._key_to_ch[key] = ch
        self._active_order.append(key)
        return ch, evicted

    def release(self, key: tuple[int, int]) -> int | None:
        ch = self._key_to_ch.pop(key, None)
        if ch is None:
            return None
        try:
            self._active_order.remove(key)
        except ValueError:
            pass
        self._free.append(ch)
        return ch

    def clear(self) -> None:
        self._key_to_ch.clear()
        self._active_order.clear()
        self._free = deque(self._channels)
