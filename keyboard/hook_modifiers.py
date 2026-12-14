"""Win32 hook structs, modifier VK resolution, and OS key-up restore helpers."""

from __future__ import annotations

import ctypes
from ctypes import wintypes

VK_BACK = 0x08
VK_TAB = 0x09
VK_RETURN = 0x0D
VK_SHIFT = 0x10
VK_CONTROL = 0x11
VK_MENU = 0x12
VK_CAPITAL = 0x14
VK_ESCAPE = 0x1B
VK_SPACE = 0x20
VK_PRIOR = 0x21
VK_NEXT = 0x22
VK_LEFT = 0x25
VK_UP = 0x26
VK_RIGHT = 0x27
VK_DOWN = 0x28
VK_DELETE = 0x2E
VK_LWIN = 0x5B
VK_RWIN = 0x5C
VK_F1 = 0x70
VK_F11 = 0x7A
VK_F12 = 0x7B
VK_SCROLL = 0x91
VK_LSHIFT = 0xA0
VK_RSHIFT = 0xA1
VK_LCONTROL = 0xA2
VK_RCONTROL = 0xA3
VK_LMENU = 0xA4
VK_RMENU = 0xA5

WH_KEYBOARD_LL = 13
WH_MOUSE_LL = 14
WM_KEYDOWN = 0x0100
WM_KEYUP = 0x0101
WM_SYSKEYDOWN = 0x0104
WM_SYSKEYUP = 0x0105
WM_MBUTTONDOWN = 0x0207
WM_MBUTTONUP = 0x0208
WM_MBUTTONDBLCLK = 0x0209
WM_XBUTTONDOWN = 0x020B
WM_XBUTTONUP = 0x020C
WM_XBUTTONDBLCLK = 0x020D
XBUTTON1 = 0x0001
XBUTTON2 = 0x0002

LLKHF_EXTENDED = 0x01
LLKHF_INJECTED = 0x10
LLKHF_UP = 0x80
KEYEVENTF_EXTENDEDKEY = 0x0001
KEYEVENTF_KEYUP = 0x0002
HC_ACTION = 0

_MODIFIER_LR: dict[int, tuple[int, int]] = {
    VK_SHIFT: (VK_LSHIFT, VK_RSHIFT),
    VK_CONTROL: (VK_LCONTROL, VK_RCONTROL),
    VK_MENU: (VK_LMENU, VK_RMENU),
}
_OS_EXTENDED_VKS = frozenset({VK_RCONTROL, VK_RMENU, VK_RWIN})

FLUSH_MODIFIER_VKS: tuple[int, ...] = (
    VK_LCONTROL,
    VK_RCONTROL,
    VK_CONTROL,
    VK_LSHIFT,
    VK_RSHIFT,
    VK_SHIFT,
    VK_LMENU,
    VK_RMENU,
    VK_MENU,
    VK_LWIN,
    VK_RWIN,
)

RESTORE_EXTRA_VKS: tuple[int, ...] = (
    *FLUSH_MODIFIER_VKS,
    VK_SPACE,
    VK_TAB,
    VK_RETURN,
    VK_BACK,
    VK_ESCAPE,
    VK_DELETE,
    VK_PRIOR,
    VK_NEXT,
    VK_LEFT,
    VK_RIGHT,
    VK_UP,
    VK_DOWN,
)


class POINT(ctypes.Structure):
    _fields_ = [("x", wintypes.LONG), ("y", wintypes.LONG)]


class MSLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [
        ("pt", POINT),
        ("mouseData", wintypes.DWORD),
        ("flags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.c_size_t),
    ]


class KBDLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [
        ("vkCode", wintypes.DWORD),
        ("scanCode", wintypes.DWORD),
        ("flags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.c_size_t),
    ]


def canonical_modifier_vk(vk: int, flags: int) -> int:
    """Map generic Shift/Ctrl/Alt to the left or right VK using the extended bit."""
    pair = _MODIFIER_LR.get(vk)
    if pair is None:
        return vk
    left, right = pair
    return right if flags & LLKHF_EXTENDED else left


def modifier_event_vks(
    vk: int,
    flags: int,
    is_up: bool,
    left_down: bool,
    right_down: bool,
) -> tuple[int, ...]:
    """Resolve a modifier event to left/right VKs.

    Windows sometimes delivers key-up as generic VK_SHIFT/VK_CONTROL with no
    matching left/right code. If we only listened for VK_LSHIFT, that up would
    never turn the key off.
    """
    pair = _MODIFIER_LR.get(vk)
    if pair is None:
        return (vk,)
    left, right = pair
    if flags & LLKHF_EXTENDED:
        # Left Alt often releases as SYSKEYUP VK_MENU|E0; not a physical RAlt key.
        if vk == VK_MENU and is_up and left_down and not right_down:
            return (left,)
        return (right,)
    if is_up:
        held = tuple(
            code for code, down in ((left, left_down), (right, right_down)) if down
        )
        if held:
            return held
    return (left,)


def os_key_event(user32_dll: object | None, vk: int, *, up: bool = False) -> None:
    """Synthesize a hardware-scan-coded OS key event (skips if user32 is unavailable)."""
    if user32_dll is None or vk > 0xFF:
        return
    scan = int(user32_dll.MapVirtualKeyW(vk, 0)) & 0xFF  # type: ignore[attr-defined]
    flags = KEYEVENTF_KEYUP if up else 0
    if vk in _OS_EXTENDED_VKS:
        flags |= KEYEVENTF_EXTENDEDKEY
    user32_dll.keybd_event(vk, scan, flags, 0)  # type: ignore[attr-defined]
