"""Headless tests for SettingsWindow reset dispatch."""

from __future__ import annotations

import json
import unittest
from pathlib import Path

from settings_reset import (
    SETTINGS_DEFAULTS,
    apply_first_launch_defaults,
    apply_settings_reset,
)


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
                ("set_overlay_always_on_top", False),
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
        self.assertEqual(SETTINGS_DEFAULTS["Expression"]["at_start_pct"], 20)
        self.assertEqual(SETTINGS_DEFAULTS["Expression"]["at_end_pct"], 100)
        sv = SETTINGS_DEFAULTS["Strike velocity"]
        self.assertGreater(sv["actuation_raw"], 0)
        self.assertGreater(sv["stroke_max_ms"], 0)
        self.assertGreaterEqual(len(sv["knots"]), 2)
        signals = [s for s, _m in sv["knots"]]
        midis = [m for _s, m in sv["knots"]]
        self.assertEqual(signals, sorted(signals))
        self.assertEqual(midis, sorted(midis))

    def test_first_launch_defaults_selects_preset_by_hardware(self) -> None:
        he_ctl = FakeController()
        apply_first_launch_defaults(he_ctl, hall_hardware_ready=True)
        self.assertEqual(
            [c for c in he_ctl.calls if c[0] == "set_mpe_enabled"][-1],
            ("set_mpe_enabled", True),
        )
        self.assertTrue(any(c[0] == "set_key_remaps" for c in he_ctl.calls))

        std_ctl = FakeController()
        apply_first_launch_defaults(std_ctl, hall_hardware_ready=False)
        self.assertEqual(
            [c for c in std_ctl.calls if c[0] == "set_mpe_enabled"][-1],
            ("set_mpe_enabled", True),
        )
        he_remaps = [c[1] for c in he_ctl.calls if c[0] == "set_key_remaps"][-1]
        std_remaps = [c[1] for c in std_ctl.calls if c[0] == "set_key_remaps"][-1]
        self.assertEqual(he_remaps[37].action, "chord_slide")
        self.assertEqual(he_remaps[161].action, "legato_glide")
        self.assertEqual(std_remaps[37].action, "legato_glide")
        self.assertEqual(std_remaps[161].action, "chord_slide")


if __name__ == "__main__":
    unittest.main()
