"""Headless tests for SettingsWindow reset dispatch."""

from __future__ import annotations

import json
import unittest
from pathlib import Path

from settings_reset import SETTINGS_DEFAULTS, apply_settings_reset


class FakeController:
    def __init__(self) -> None:
        self.calls: list[tuple] = []

    def __getattr__(self, name: str):
        def record(*args, **kwargs):
            self.calls.append((name, *args, *kwargs.items()))
        return record


class SettingsResetTests(unittest.TestCase):
    def test_reset_one_panel_only_applies_its_defaults(self) -> None:
        controller = FakeController()
        self.assertEqual(apply_settings_reset(controller, "Window"), ("Window",))
        self.assertEqual(
            controller.calls,
            [
                ("set_overlay_always_on_top", True),
                ("set_start_armed_pref", True),
                ("set_sharps_as_flats", True),
            ],
        )

    def test_reset_all_applies_every_panel(self) -> None:
        controller = FakeController()
        self.assertEqual(apply_settings_reset(controller), tuple(SETTINGS_DEFAULTS))
        methods = [call[0] for call in controller.calls]
        self.assertEqual(methods.count("set_midi_channel"), 1)
        self.assertEqual(methods.count("set_aftertouch_enabled"), 1)
        self.assertEqual(methods.count("set_high_row_octave_offset"), 1)
        self.assertEqual(methods.count("reset_default_key_remaps"), 1)
        self.assertEqual(methods.count("clear_strike_calibration_clusters"), 1)
        self.assertEqual(methods.count("cancel_strike_calibration_sweep"), 1)
        self.assertEqual(methods.count("set_strike_calibration_enabled"), 1)

    def test_unknown_panel_is_rejected(self) -> None:
        with self.assertRaises(ValueError):
            apply_settings_reset(FakeController(), "Missing")

    def test_defaults_structure_is_valid(self) -> None:
        sv = SETTINGS_DEFAULTS["Strike velocity"]
        self.assertGreater(sv["actuation_raw"], 0)
        self.assertGreater(sv["stroke_max_ms"], 0)
        self.assertGreaterEqual(len(sv["knots"]), 2)
        signals = [s for s, _m in sv["knots"]]
        midis = [m for _s, m in sv["knots"]]
        self.assertEqual(signals, sorted(signals))
        self.assertEqual(midis, sorted(midis))


if __name__ == "__main__":
    unittest.main()
