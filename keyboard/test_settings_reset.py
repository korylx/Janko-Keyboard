"""Headless tests for SettingsWindow reset dispatch."""

from __future__ import annotations

import json
import unittest
from pathlib import Path

from overlay_model import VK_DELETE, VK_NEXT, VK_PRIOR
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
                ("set_overlay_always_on_top", False),
                ("set_start_armed_pref", True),
                ("set_sharps_as_flats", False),
            ],
        )

    def test_reset_all_applies_every_panel(self) -> None:
        controller = FakeController()
        self.assertEqual(apply_settings_reset(controller), tuple(SETTINGS_DEFAULTS))
        methods = [call[0] for call in controller.calls]
        self.assertEqual(methods.count("set_midi_channel"), 1)
        self.assertEqual(methods.count("set_aftertouch_enabled"), 1)
        self.assertEqual(methods.count("set_high_row_octave_offset"), 1)
        self.assertEqual(methods.count("set_nav_key_action"), 3)
        self.assertEqual(methods.count("set_strike_calibration_enabled"), 1)
        self.assertIn(("set_nav_key_action", VK_DELETE, "expression"), controller.calls)
        self.assertIn(("set_nav_key_action", VK_PRIOR, "pitch_up"), controller.calls)
        self.assertIn(("set_nav_key_action", VK_NEXT, "pitch_down"), controller.calls)

    def test_unknown_panel_is_rejected(self) -> None:
        with self.assertRaises(ValueError):
            apply_settings_reset(FakeController(), "Missing")

    def test_defaults_match_shipped_config(self) -> None:
        cfg = json.loads((Path(__file__).resolve().parent / "config.json").read_text(encoding="utf-8"))
        cal = cfg["hall_effect"]["strike"]["calibration"]
        sv = SETTINGS_DEFAULTS["Strike velocity"]
        self.assertEqual(sv["actuation_raw"], cfg["hall_effect"]["actuation_raw"])
        self.assertEqual(sv["stroke_max_ms"], cfg["hall_effect"]["strike"]["stroke_max_ms"])
        self.assertEqual(sv["cal_enabled"], cal["enabled"])
        self.assertEqual(sv["midi_soft"], cal["midi_soft"])
        self.assertEqual(sv["midi_hard"], cal["midi_hard"])
        self.assertEqual(
            sv["knots"],
            tuple((float(k["signal"]), int(k["midi"])) for k in cal["knots"]),
        )


if __name__ == "__main__":
    unittest.main()
