"""MIDI output: Windows MIDI Services loopback, optional WinMM hardware."""

from __future__ import annotations

import ctypes
import os
import sys
from ctypes import wintypes
from pathlib import Path

MAXPNAMELEN = 32
MMSYSERR_NOERROR = 0
VIRTUAL_PORT_NAME = "Linear QWERTY MIDI"
LOOPBACK_SEND_PORT_NAME = "Linear QWERTY Out"
LEGACY_LOOPMIDI_PORT = "loopMIDI Port"
MIN_WINDOWS_BUILD = 26200

if sys.platform != "win32":
    winmm = None
else:
    winmm = ctypes.WinDLL("winmm")


class MIDIOUTCAPSW(ctypes.Structure):
    _fields_ = [
        ("wMid", wintypes.WORD),
        ("wPid", wintypes.WORD),
        ("vDriverVersion", wintypes.UINT),
        ("szPname", wintypes.WCHAR * MAXPNAMELEN),
        ("wTechnology", wintypes.WORD),
        ("wVoices", wintypes.WORD),
        ("wNotes", wintypes.WORD),
        ("wChannelMask", wintypes.WORD),
        ("dwSupport", wintypes.DWORD),
    ]


if winmm is not None:
    winmm.midiOutGetNumDevs.restype = wintypes.UINT

    winmm.midiOutGetDevCapsW.argtypes = [
        ctypes.c_size_t,
        ctypes.POINTER(MIDIOUTCAPSW),
        wintypes.UINT,
    ]
    winmm.midiOutGetDevCapsW.restype = wintypes.UINT

    winmm.midiOutOpen.argtypes = [
        ctypes.POINTER(wintypes.HANDLE),
        ctypes.c_uint,
        ctypes.c_size_t,
        ctypes.c_size_t,
        wintypes.DWORD,
    ]
    winmm.midiOutOpen.restype = wintypes.UINT

    winmm.midiOutShortMsg.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    winmm.midiOutShortMsg.restype = wintypes.UINT

    winmm.midiOutReset.argtypes = [wintypes.HANDLE]
    winmm.midiOutReset.restype = wintypes.UINT

    winmm.midiOutClose.argtypes = [wintypes.HANDLE]
    winmm.midiOutClose.restype = wintypes.UINT


_lq_midi: ctypes.WinDLL | None = None
_midi_services_probe_succeeded = False


def canonical_port_name(port_name: str | None) -> str:
    """Use the app's Windows MIDI Services port for every configuration value."""
    return VIRTUAL_PORT_NAME


def is_virtual_port(port_name: str | None) -> bool:
    return canonical_port_name(port_name).lower() == VIRTUAL_PORT_NAME.lower()


def windows_is_64bit() -> bool:
    return sys.maxsize > 2**32


def windows_build_supported() -> bool:
    if sys.platform != "win32":
        return False
    if not windows_is_64bit():
        return False
    return int(sys.getwindowsversion().build) >= MIN_WINDOWS_BUILD


def _dll_candidates() -> list[Path]:
    here = Path(__file__).resolve().parent
    out = [
        here / "lq_midi.dll",
        here / "native" / "lq_midi" / "lq_midi.dll",
        here / "_internal" / "lq_midi.dll",
    ]
    if getattr(sys, "frozen", False):
        exe_dir = Path(sys.executable).resolve().parent
        meipass = getattr(sys, "_MEIPASS", None)
        out = [
            exe_dir / "lq_midi.dll",
            exe_dir / "_internal" / "lq_midi.dll",
        ]
        if meipass:
            out.append(Path(meipass) / "lq_midi.dll")
        out.extend(
            [
                here / "lq_midi.dll",
                here / "_internal" / "lq_midi.dll",
            ]
        )
    seen: set[Path] = set()
    unique: list[Path] = []
    for path in out:
        key = path.resolve() if path.exists() else path
        if key in seen:
            continue
        seen.add(key)
        unique.append(path)
    return unique


def _load_lq_midi() -> ctypes.WinDLL:
    global _lq_midi
    if _lq_midi is not None:
        return _lq_midi
    if sys.platform != "win32":
        raise RuntimeError(
            "MIDI output requires Windows. Run this from Windows Python, not WSL."
        )
    last_error: Exception | None = None
    for path in _dll_candidates():
        if not path.is_file():
            continue
        try:
            if hasattr(os, "add_dll_directory"):
                os.add_dll_directory(str(path.parent))
            dll = ctypes.WinDLL(str(path))
        except OSError as exc:
            last_error = exc
            continue
        dll.lq_midi_probe.restype = ctypes.c_int
        dll.lq_midi_open.restype = ctypes.c_int
        dll.lq_midi_send_short.argtypes = [ctypes.c_uint32]
        dll.lq_midi_send_short.restype = ctypes.c_int
        dll.lq_midi_close.restype = ctypes.c_int
        dll.lq_midi_device_name.restype = ctypes.c_wchar_p
        dll.lq_midi_last_error.restype = ctypes.c_wchar_p
        _lq_midi = dll
        return dll
    detail = f" ({last_error})" if last_error else ""
    raise RuntimeError(
        "lq_midi.dll not found. On Windows, run native\\lq_midi\\build.bat "
        f"or packaging\\build.bat.{detail}"
    )


def _lq_error(dll: ctypes.WinDLL) -> str:
    msg = dll.lq_midi_last_error()
    return str(msg or "Windows MIDI Services error")


def probe_windows_midi_services() -> None:
    global _midi_services_probe_succeeded
    if not windows_build_supported():
        raise RuntimeError(
            "Linear QWERTY MIDI requires 64-bit Windows 11 25H2 or later."
        )
    if _midi_services_probe_succeeded:
        return
    dll = _load_lq_midi()
    if dll.lq_midi_probe() != 0:
        raise RuntimeError(_lq_error(dll))
    _midi_services_probe_succeeded = True


def _require_winmm() -> None:
    if winmm is None:
        raise RuntimeError(
            "MIDI output requires Windows. Run this from Windows Python, not WSL."
        )


def list_winmm_outputs() -> list[tuple[int, str]]:
    _require_winmm()
    devices: list[tuple[int, str]] = []
    n = winmm.midiOutGetNumDevs()
    for i in range(n):
        caps = MIDIOUTCAPSW()
        err = winmm.midiOutGetDevCapsW(i, ctypes.byref(caps), ctypes.sizeof(caps))
        if err == MMSYSERR_NOERROR:
            devices.append((i, caps.szPname))
    return devices


def list_outputs() -> list[tuple[int, str]]:
    names = [VIRTUAL_PORT_NAME]
    try:
        for _index, name in list_winmm_outputs():
            if name.lower() in {
                VIRTUAL_PORT_NAME.lower(),
                LOOPBACK_SEND_PORT_NAME.lower(),
            }:
                continue
            if name not in names:
                names.append(name)
    except RuntimeError:
        pass
    return list(enumerate(names))


def find_device_id(port_name: str) -> int:
    devices = list_winmm_outputs()
    if not devices:
        raise RuntimeError("No hardware MIDI output devices found.")

    needle = port_name.strip().lower()
    exact = [i for i, name in devices if name.lower() == needle]
    if exact:
        return exact[0]
    partial = [i for i, name in devices if needle in name.lower()]
    if len(partial) == 1:
        return partial[0]
    listing = ", ".join(f"{i}: {name}" for i, name in devices)
    if partial:
        raise RuntimeError(
            f"Port {port_name!r} matches multiple devices. Available: {listing}"
        )
    raise RuntimeError(f"Port {port_name!r} not found. Available: {listing}")


class MidiOut:
    def __init__(
        self,
        port_name: str,
        channel: int = 0,
        extra_channels: list[int] | None = None,
    ) -> None:
        if sys.platform != "win32":
            raise RuntimeError(
                "MIDI output requires Windows. Run this from Windows Python, not WSL."
            )
        if not 0 <= channel <= 15:
            raise ValueError("channel must be 0-15")
        self.channel = channel
        self.channels = [channel]
        for extra in extra_channels or []:
            if not 0 <= extra <= 15:
                raise ValueError("channel must be 0-15")
            if extra not in self.channels:
                self.channels.append(extra)

        self.port_name = canonical_port_name(port_name)
        self._virtual = is_virtual_port(self.port_name)
        self._dll: ctypes.WinDLL | None = None
        self._handle = wintypes.HANDLE()
        self._h: wintypes.HANDLE | None = None
        self._short_msg = None
        self.device_id = 0

        if self._virtual:
            probe_windows_midi_services()
            dll = _load_lq_midi()
            if dll.lq_midi_open() != 0:
                raise RuntimeError(_lq_error(dll))
            self._dll = dll
            published = dll.lq_midi_device_name()
            if published:
                self.port_name = str(published)
            return

        _require_winmm()
        self.device_id = find_device_id(self.port_name)
        err = winmm.midiOutOpen(
            ctypes.byref(self._handle),
            self.device_id,
            0,
            0,
            0,
        )
        if err != MMSYSERR_NOERROR:
            raise RuntimeError(f"midiOutOpen failed with error {err}")
        self._h = self._handle
        self._short_msg = winmm.midiOutShortMsg

    def _resolve_ch(self, channel: int | None) -> int:
        return self.channel if channel is None else channel

    def _send(self, msg: int) -> None:
        if self._virtual:
            dll = self._dll
            if dll is not None:
                dll.lq_midi_send_short(msg & 0xFFFFFFFF)
            return
        h = self._h
        if h and self._short_msg is not None:
            self._short_msg(h, msg)

    def note_on(self, note: int, velocity: int, channel: int | None = None) -> None:
        ch = self._resolve_ch(channel)
        self._send((0x90 | ch) | ((note & 0x7F) << 8) | ((velocity & 0x7F) << 16))

    def note_off(self, note: int, velocity: int = 0, channel: int | None = None) -> None:
        ch = self._resolve_ch(channel)
        self._send((0x80 | ch) | ((note & 0x7F) << 8) | ((velocity & 0x7F) << 16))

    def control_change(self, cc: int, value: int, channel: int | None = None) -> None:
        ch = self._resolve_ch(channel)
        self._send((0xB0 | ch) | ((cc & 0x7F) << 8) | ((value & 0x7F) << 16))

    def poly_aftertouch(self, note: int, pressure: int, channel: int | None = None) -> None:
        ch = self._resolve_ch(channel)
        self._send(
            (0xA0 | ch)
            | ((note & 0x7F) << 8)
            | ((max(0, min(127, int(pressure))) & 0x7F) << 16)
        )

    def channel_aftertouch(self, pressure: int, channel: int | None = None) -> None:
        ch = self._resolve_ch(channel)
        self._send((0xD0 | ch) | ((max(0, min(127, int(pressure))) & 0x7F) << 8))

    def pitch_bend(self, value: int, channel: int | None = None) -> None:
        ch = self._resolve_ch(channel)
        value = max(0, min(16383, int(value)))
        self._send(
            (0xE0 | ch) | ((value & 0x7F) << 8) | (((value >> 7) & 0x7F) << 16)
        )

    def sustain(self, down: bool, channel: int | None = None) -> None:
        value = 127 if down else 0
        if channel is not None:
            self.control_change(64, value, channel)
            return
        for ch in self.channels:
            self.control_change(64, value, ch)

    def panic(self) -> None:
        try:
            for ch in self.channels:
                self.pitch_bend(8192, ch)
                self.control_change(64, 0, ch)
                self.control_change(123, 0, ch)
        except RuntimeError:
            pass
        if not self._virtual and winmm is not None and self._handle:
            winmm.midiOutReset(self._handle)

    def close(self) -> None:
        try:
            self.panic()
        except RuntimeError:
            pass
        if self._virtual:
            dll = self._dll
            self._dll = None
            if dll is not None:
                dll.lq_midi_close()
            return
        h = self._handle
        if h:
            self._h = None
            self._handle = wintypes.HANDLE()
            if winmm is not None:
                winmm.midiOutClose(h)
