"""Tests for HE/non-HE toggle, non-HE velocity automation settings, and velocity remaps."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from key_remaps import KeyRemap, key_remap_to_dict, parse_key_remap, remap_short_label


class VelocityRemapsAndSettingsTests(unittest.TestCase):
    def test_velocity_set_and_delta_roundtrip(self) -> None:
        r_set = parse_key_remap({"action": "velocity_set", "velocity": 95})
        self.assertEqual(r_set, KeyRemap(action="velocity_set", velocity=95))
        self.assertEqual(key_remap_to_dict(r_set), {"action": "velocity_set", "velocity": 95})
        self.assertEqual(remap_short_label(r_set), "Vel=95")

        r_delta = parse_key_remap(
            {"action": "velocity_delta", "velocity_delta": -18, "target_rows": "top"}
        )
        self.assertEqual(
            r_delta,
            KeyRemap(action="velocity_delta", velocity_delta=-18, target_rows="top"),
        )
        self.assertEqual(
            key_remap_to_dict(r_delta),
            {"action": "velocity_delta", "velocity_delta": -18, "target_rows": "top"},
        )
        self.assertIn("18", remap_short_label(r_delta))

    def _make_ctl(self, *, hall_ready: bool = False):
        proc = MagicMock()
        analog = MagicMock()
        analog.ready = hall_ready
        analog.travel_scale_max.return_value = 800
        with (
            patch("hook.user32", MagicMock()),
            patch("hook.LowLevelKeyboardProc", proc),
            patch("hook.LowLevelMouseProc", proc),
        ):
            from hook import KeyboardController

            midi = MagicMock()
            midi.channel = 0
            ctl = KeyboardController(
                midi,
                root_note=48,
                velocities={"mode": "fixed", "fixed": {"default": 80}},
                layout="extended_janko",
                hall_analog=analog if hall_ready else None,
                hall_effect={"enabled": True},
                aftertouch={"enabled": False},
                key_remaps={
                    "118": {"action": "velocity_set", "velocity": 105},  # F7
                    "119": {"action": "velocity_delta", "velocity_delta": -25, "target_rows": "both"},  # F8
                    "120": {"action": "velocity_delta", "velocity_delta": 15, "target_rows": "top"},  # F9
                },
            )
            return ctl, midi

    def test_hall_effect_toggle_overrides_connected_hardware(self) -> None:
        ctl, _midi = self._make_ctl(hall_ready=True)
        self.assertTrue(ctl._hall_reader_ready())
        self.assertTrue(ctl.overlay_snapshot().hall_hardware_ready)

        ctl.set_hall_enabled(False)
        self.assertFalse(ctl._hall_reader_ready())
        snap = ctl.overlay_snapshot()
        self.assertFalse(snap.hall_velocity)
        self.assertTrue(snap.hall_hardware_ready)

    def test_velocity_set_and_temporary_delta_remaps(self) -> None:
        ctl, midi = self._make_ctl(hall_ready=False)
        # Baseline starts at 80
        ctl._ingest_key(0x41, 0, False, 0)  # A (top/high row)
        self.assertEqual(midi.note_on.call_args.args[1], 80)
        ctl._ingest_key(0x41, 0, True, 0)

        # Tap F7 (118) -> sets baseline to 105
        ctl._ingest_key(118, 0, False, 0)
        ctl._ingest_key(118, 0, True, 0)
        ctl._ingest_key(0x41, 0, False, 0)
        self.assertEqual(midi.note_on.call_args.args[1], 105)
        ctl._ingest_key(0x41, 0, True, 0)

        # Hold F8 (119, -25 both) -> 105 - 25 = 80
        ctl._ingest_key(119, 0, False, 0)
        ctl._ingest_key(0x31, 0, False, 0)  # '1' (bottom/low row)
        self.assertEqual(midi.note_on.call_args.args[1], 80)
        ctl._ingest_key(0x31, 0, True, 0)

        # Also hold F9 (120, +15 top only): A gets 105 - 25 + 15 = 95, '1' gets 80
        ctl._ingest_key(120, 0, False, 0)
        ctl._ingest_key(0x41, 0, False, 0)
        self.assertEqual(midi.note_on.call_args.args[1], 95)
        ctl._ingest_key(0x41, 0, True, 0)
        ctl._ingest_key(119, 0, True, 0)
        ctl._ingest_key(120, 0, True, 0)

        # Releasing restores baseline 105
        ctl._ingest_key(0x41, 0, False, 0)
        self.assertEqual(midi.note_on.call_args.args[1], 105)

    def test_set_non_he_velocity_settings_updates_model_snapshot_and_config(self) -> None:
        ctl, _midi = self._make_ctl(hall_ready=False)
        with tempfile.TemporaryDirectory() as tmp:
            cfg_path = Path(tmp) / "config.json"
            cfg: dict = {"velocity": {}}
            ctl.bind_config_storage(cfg, cfg_path)
            ctl.set_non_he_velocity_settings(
                mode="humanize", baseline=72, sd=18.5, correlation=0.45
            )
            snap = ctl.overlay_snapshot()
            self.assertEqual(snap.settings_vel_mode, "humanize")
            self.assertEqual(snap.settings_vel_baseline, 72)
            self.assertAlmostEqual(snap.settings_vel_sd, 18.5, places=1)
            self.assertAlmostEqual(snap.settings_vel_correlation, 0.45, places=2)
            saved = json.loads(cfg_path.read_text(encoding="utf-8"))
            self.assertEqual(saved["velocity"]["mode"], "humanize")
            self.assertEqual(saved["velocity"]["humanize"]["mean"], 72)


if __name__ == "__main__":
    unittest.main()
