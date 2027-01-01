"""Channel aftertouch key selection and MPE per-note channel allocation."""

from __future__ import annotations

from collections import deque
from collections.abc import Iterable, Sequence
from dataclasses import dataclass


@dataclass
class AftertouchStroke:
    stroke_peak: int = 0
    press_ceiling: int = 0


_AftertouchStroke = AftertouchStroke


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

    def reassign(self, old_key: tuple[int, int], new_key: tuple[int, int]) -> int | None:
        """Move an existing channel assignment from ``old_key`` to ``new_key``."""
        if old_key == new_key:
            return self._key_to_ch.get(new_key)
        ch = self._key_to_ch.pop(old_key, None)
        if ch is None:
            return None
        try:
            idx = self._active_order.index(old_key)
            self._active_order[idx] = new_key
        except ValueError:
            self._active_order.append(new_key)
        self._key_to_ch[new_key] = ch
        return ch

    def clear(self) -> None:
        self._key_to_ch.clear()
        self._active_order.clear()
        self._free = deque(self._channels)
