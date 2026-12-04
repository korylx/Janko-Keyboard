"""USB HID keyboard usages (page 0x07) to Windows virtual-key codes."""

from __future__ import annotations

# Standard keyboard page usages for keys not covered by the letter/digit ranges.
_HID_TO_VK: dict[int, int] = {
    0x28: 0x0D,  # Enter
    0x29: 0x1B,  # Escape
    0x2A: 0x08,  # Backspace
    0x2B: 0x09,  # Tab
    0x2C: 0x20,  # Space
    0x2D: 0xBD,  # OEM_MINUS
    0x2E: 0xBB,  # OEM_PLUS
    0x2F: 0xDB,  # OEM_4 [
    0x30: 0xDD,  # OEM_6 ]
    0x31: 0xDC,  # OEM_5 \
    0x33: 0xBA,  # OEM_1 ;
    0x34: 0xDE,  # OEM_7 '
    0x35: 0xC0,  # OEM_3 `
    0x36: 0xBC,  # OEM_COMMA
    0x37: 0xBE,  # OEM_PERIOD
    0x38: 0xBF,  # OEM_2 /
    0x39: 0x14,  # Caps Lock
    0x4B: 0x21,  # Page Up
    0x4E: 0x22,  # Page Down
    0x4C: 0x2E,  # Delete
    0x4F: 0x27,  # Right
    0x50: 0x25,  # Left
    0x51: 0x28,  # Down
    0x52: 0x26,  # Up
    0xE0: 0xA2,  # Left Control
    0xE1: 0xA0,  # Left Shift
    0xE2: 0xA4,  # Left Menu (Alt)
    0xE3: 0x5B,  # Left Windows
    0xE4: 0xA3,  # Right Control
    0xE5: 0xA1,  # Right Shift
    0xE6: 0xA5,  # Right Menu (Alt)
    0xE7: 0x5C,  # Right Windows
}


def hid_usage_to_vk(usage: int) -> int | None:
    # HallJoy virtual Fn on Attack Shark board 3123 (factory slot 65).
    if usage == 1033:
        return 1033
    if usage <= 0 or usage >= 0x10000:
        return None
    if 0x04 <= usage <= 0x1D:
        return ord("A") + usage - 0x04
    if 0x1E <= usage <= 0x26:
        return ord("1") + usage - 0x1E
    if usage == 0x27:
        return 0x30
    if 0x3A <= usage <= 0x45:
        return 0x70 + usage - 0x3A
    return _HID_TO_VK.get(usage)
