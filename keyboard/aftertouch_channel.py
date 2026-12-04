"""Channel aftertouch helpers (last-played note among held keys)."""

from __future__ import annotations

KeyId = tuple[int, int]


def last_held_key_in_order(
    note_order: list[KeyId],
    held: set[KeyId],
) -> KeyId | None:
    """Return the most recent note-on key that is still in ``held``."""
    for key in reversed(note_order):
        if key in held:
            return key
    return None
