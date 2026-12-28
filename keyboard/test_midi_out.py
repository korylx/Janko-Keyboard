"""Headless MIDI port helpers (Linux-safe; no WinMM or loopback open)."""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

from midi_out import (
    LEGACY_LOOPMIDI_PORT,
    VIRTUAL_PORT_NAME,
    MidiOut,
    canonical_port_name,
    is_virtual_port,
    list_outputs,
    windows_build_supported,
)
from settings_reset import SETTINGS_DEFAULTS


_KEYBOARD = Path(__file__).resolve().parent


class MidiOutHelperTests(unittest.TestCase):
    def test_canonical_port_migrates_empty_and_legacy_loopmidi(self) -> None:
        self.assertEqual(canonical_port_name(None), VIRTUAL_PORT_NAME)
        self.assertEqual(canonical_port_name(""), VIRTUAL_PORT_NAME)
        self.assertEqual(canonical_port_name("  "), VIRTUAL_PORT_NAME)
        self.assertEqual(canonical_port_name(LEGACY_LOOPMIDI_PORT), VIRTUAL_PORT_NAME)
        self.assertEqual(canonical_port_name("loopmidi port"), VIRTUAL_PORT_NAME)

    def test_canonical_port_always_uses_app_port(self) -> None:
        self.assertEqual(canonical_port_name("USB MIDI"), VIRTUAL_PORT_NAME)
        self.assertTrue(is_virtual_port("USB MIDI"))
        self.assertTrue(is_virtual_port(VIRTUAL_PORT_NAME))
        self.assertTrue(is_virtual_port(LEGACY_LOOPMIDI_PORT))

    def test_list_outputs_always_includes_virtual_device(self) -> None:
        names = [name for _, name in list_outputs()]
        self.assertEqual(names[0], VIRTUAL_PORT_NAME)
        self.assertNotIn("Linear QWERTY Out", names)
        self.assertEqual(len(names), len(set(names)))

    def test_midi_out_requires_windows(self) -> None:
        if sys.platform == "win32":
            self.skipTest("Windows open path is covered by midi_smoke.py")
        with self.assertRaises(RuntimeError):
            MidiOut(VIRTUAL_PORT_NAME)

    def test_windows_build_gate_is_false_off_windows(self) -> None:
        if sys.platform == "win32":
            self.skipTest("build gate is a live Windows check")
        self.assertFalse(windows_build_supported())

    def test_default_configs_use_virtual_port(self) -> None:
        self.assertEqual(SETTINGS_DEFAULTS["MIDI"]["port"], VIRTUAL_PORT_NAME)
        for rel in ("config.json", "packaging/ship/config.json"):
            data = json.loads((_KEYBOARD / rel).read_text(encoding="utf-8"))
            self.assertEqual(data.get("port"), VIRTUAL_PORT_NAME, rel)


if __name__ == "__main__":
    unittest.main()
