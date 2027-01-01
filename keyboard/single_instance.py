"""Windows named-mutex guard for the application entry point."""

from __future__ import annotations

import ctypes
from ctypes import wintypes


_ERROR_ALREADY_EXISTS = 183
_MUTEX_NAME = r"Local\LinearQwertyMidi.SingleInstance"
_mutex_handle: wintypes.HANDLE | None = None


def acquire_single_instance() -> bool:
    """Keep a process-wide mutex; return False when another instance owns it."""
    global _mutex_handle

    if _mutex_handle is not None:
        return True

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    create_mutex = kernel32.CreateMutexW
    create_mutex.argtypes = (wintypes.LPVOID, wintypes.BOOL, wintypes.LPCWSTR)
    create_mutex.restype = wintypes.HANDLE
    ctypes.set_last_error(0)
    handle = create_mutex(None, False, _MUTEX_NAME)
    if not handle:
        raise ctypes.WinError(ctypes.get_last_error())

    if ctypes.get_last_error() == _ERROR_ALREADY_EXISTS:
        kernel32.CloseHandle.argtypes = (wintypes.HANDLE,)
        kernel32.CloseHandle(handle)
        return False

    _mutex_handle = handle
    return True


def notify_instance_running(*, console: bool = False) -> None:
    message = "Linear QWERTY MIDI is already running."
    if console:
        print(message)
        return

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    user32.MessageBoxW(None, message, "Linear QWERTY MIDI", 0x40)
