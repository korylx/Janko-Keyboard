"""Tests for per-CC whammy curves and Freeze CC pickup behavior."""

from __future__ import annotations

import time
import unittest
from unittest.mock import MagicMock, patch

from key_remaps import KeyRemap, key_remap_to_dict, next_unused_cc, parse_key_remap, remap_short_label


def _make_controller(
    *,
    remaps: dict[str, dict],
    freeze_cc_grace_ms: int = 30,
    freeze_cc_pickup_tolerance: int = 5,
):
    proc = MagicMock()
    analog = MagicMock()
    analog.ready = True
    analog.travel_scale_max.return_value = 800
    raw_by_vk: dict[int, int] = {}
    analog.read_travel_detail.side_effect = (
        lambda vk: (min(1.0, raw_by_vk.get(vk, 0) / 800.0), raw_by_vk.get(vk, 0), 1)
    )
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
            velocities={"default": 80},
            layout="extended_janko",
            mpe=False,
            freeze_cc_grace_ms=freeze_cc_grace_ms,
            freeze_cc_pickup_tolerance=freeze_cc_pickup_tolerance,
            hall_analog=analog,
            hall_effect={
                "enabled": True,
                "rest_raw": 12,
                "release_raw": 20,
                "actuation_raw": 80,
                "raw_note_on": True,
            },
            aftertouch={"enabled": False},
            key_remaps=remaps,
        )
        return ctl, midi, raw_by_vk


class CcCurveAndFreezeTests(unittest.TestCase):
    def test_remap_serialization_and_labels(self) -> None:
        r_cc = parse_key_remap({"action": "cc", "cc": 11, "curve": "square"})
        self.assertEqual(r_cc, KeyRemap(action="cc", cc=11, curve="square"))
        self.assertEqual(key_remap_to_dict(r_cc)["curve"], "square")
        with self.assertRaises(ValueError):
            parse_key_remap({"action": "cc", "cc": 11, "curve": "cubic"})

        r_fr = parse_key_remap({"action": "freeze_cc"})
        self.assertEqual(r_fr, KeyRemap(action="freeze_cc"))
        self.assertEqual(key_remap_to_dict(r_fr), {"action": "freeze_cc"})
        self.assertEqual(remap_short_label(r_fr), "Freeze")

    def test_next_unused_cc_skips_used_and_reserved(self) -> None:
        self.assertEqual(next_unused_cc({}), 11)
        remaps = {
            46: KeyRemap(action="cc", cc=11),
            45: KeyRemap(action="cc", cc=12),
        }
        self.assertEqual(next_unused_cc(remaps), 13)
        # Skip reserved 64 (sustain) and 1 (mod)
        remaps_63 = {i: KeyRemap(action="cc", cc=i) for i in range(11, 64)}
        self.assertEqual(next_unused_cc(remaps_63), 65)

    def test_cc_square_curve_applies_quadratic_response(self) -> None:
        ctl, midi, raw_by_vk = _make_controller(
            remaps={
                "46": {"action": "cc", "cc": 11, "curve": "linear"},
                "45": {"action": "cc", "cc": 1, "curve": "square"},
            }
        )
        # Halfway travel: rest=12, dz=18 -> floor=30, scale=800 -> mid raw = 415
        raw_by_vk[46] = 415
        raw_by_vk[45] = 415
        ctl._poll_hall_cc()

        sent = {call.args[0]: call.args[1] for call in midi.control_change.call_args_list}
        self.assertIn(11, sent)
        self.assertIn(1, sent)
        # Linear at ~50% is ~62-64; square at ~50% is ~30-32 (much lower!)
        self.assertGreater(sent[11], 50)
        self.assertLess(sent[1], sent[11] // 2 + 5)

    def test_freeze_cc_latch_grace_and_pickup(self) -> None:
        ctl, midi, raw_by_vk = _make_controller(
            remaps={
                "46": {"action": "cc", "cc": 11, "curve": "linear"},
                "32": {"action": "sustain", "target_rows": "both", "sustain_mode": "analog"},
                "163": {"action": "freeze_cc"},
            },
            freeze_cc_grace_ms=30,
            freeze_cc_pickup_tolerance=5,
        )
        # Hold CC11 high (~100) and analog sustain down
        raw_by_vk[46] = 635
        raw_by_vk[32] = 500
        ctl._poll_hall_cc()
        b11 = ctl._remap_cc_by_vk[46]
        b64 = ctl._remap_cc_by_vk[32]
        frozen_val = b11.last_value
        self.assertGreater(frozen_val, 80)

        # Press Freeze CC (HE) -> freezes CC11, leaves analog sustain CC64 unfrozen
        raw_by_vk[163] = 200
        ctl._poll_freeze_cc_he()
        self.assertEqual(b11.frozen_value, frozen_val)
        self.assertIsNone(b64.frozen_value)

        # Release Freeze CC and CC11 -> CC11 must NOT drop to 0
        midi.control_change.reset_mock()
        raw_by_vk[163] = 10
        ctl._poll_freeze_cc_he()
        raw_by_vk[46] = 10
        ctl._poll_hall_cc()
        self.assertEqual(b11.frozen_value, frozen_val)
        cc11_calls = [c for c in midi.control_change.call_args_list if c.args[0] == 11]
        self.assertEqual(cc11_calls, [])

        # Wait past 30ms grace period and press CC11 halfway -> still frozen (not near frozen_val)
        b11.freeze_until = time.monotonic() - 0.01
        raw_by_vk[46] = 250
        ctl._poll_hall_cc()
        self.assertEqual(b11.frozen_value, frozen_val)
        self.assertTrue(b11.freeze_armed_pickup)
        cc11_calls = [c for c in midi.control_change.call_args_list if c.args[0] == 11]
        self.assertEqual(cc11_calls, [])

        # Press CC11 back to frozen level -> picks up and resumes live CC
        raw_by_vk[46] = 635
        ctl._poll_hall_cc()
        self.assertIsNone(b11.frozen_value)

        # Move down slightly -> live CC updates!
        midi.control_change.reset_mock()
        raw_by_vk[46] = 400
        ctl._poll_hall_cc()
        cc11_calls = [c for c in midi.control_change.call_args_list if c.args[0] == 11]
        self.assertEqual(len(cc11_calls), 1)
        self.assertLess(cc11_calls[0].args[1], frozen_val)

    def test_freeze_cc_tap_when_no_cc_held_unfreezes_all(self) -> None:
        ctl, midi, raw_by_vk = _make_controller(
            remaps={
                "46": {"action": "cc", "cc": 11},
                "163": {"action": "freeze_cc"},
            }
        )
        raw_by_vk[46] = 600
        ctl._poll_hall_cc()
        b11 = ctl._remap_cc_by_vk[46]
        raw_by_vk[163] = 200
        ctl._poll_freeze_cc_he()
        self.assertIsNotNone(b11.frozen_value)

        # Release both keys
        raw_by_vk[163] = 10
        ctl._poll_freeze_cc_he()
        raw_by_vk[46] = 10
        ctl._poll_hall_cc()
        self.assertIsNotNone(b11.frozen_value)

        # Tap Freeze CC with no CC keys held -> unfreezes and sends 0
        midi.control_change.reset_mock()
        raw_by_vk[163] = 200
        ctl._poll_freeze_cc_he()
        self.assertIsNone(b11.frozen_value)
        midi.control_change.assert_any_call(11, 0, 0)

    def test_freeze_cc_settings_api(self) -> None:
        ctl, _midi, _raw = _make_controller(remaps={})
        self.assertEqual(ctl.overlay_snapshot().settings_freeze_cc_grace_ms, 30)
        self.assertEqual(ctl.overlay_snapshot().settings_freeze_cc_pickup_tolerance, 5)
        ctl.set_freeze_cc_grace_ms(75)
        ctl.set_freeze_cc_pickup_tolerance(12)
        snap = ctl.overlay_snapshot()
        self.assertEqual(snap.settings_freeze_cc_grace_ms, 75)
        self.assertEqual(snap.settings_freeze_cc_pickup_tolerance, 12)

    def test_overwrite_builtin_preset_name(self) -> None:
        import tempfile
        from pathlib import Path
        from remap_presets import BUILTIN_PRESET_HE, load_remap_preset, save_remap_preset

        with tempfile.TemporaryDirectory() as tmp:
            pdir = Path(tmp)
            he_default = load_remap_preset(BUILTIN_PRESET_HE, pdir)
            self.assertEqual(he_default[46], KeyRemap(action="freeze_cc"))
            custom = {46: KeyRemap(action="cc", cc=21)}
            save_remap_preset(BUILTIN_PRESET_HE, custom, pdir)
            self.assertEqual(load_remap_preset(BUILTIN_PRESET_HE, pdir), custom)

    def test_settings_window_and_create_preset_dialog_smoke(self) -> None:
        import sys
        import types

        tk = types.ModuleType("tkinter")
        ttk = types.ModuleType("tkinter.ttk")
        mb = types.ModuleType("tkinter.messagebox")
        for name in (
            "Toplevel",
            "Frame",
            "Label",
            "LabelFrame",
            "Entry",
            "Button",
            "Checkbutton",
            "Spinbox",
            "StringVar",
            "IntVar",
            "Canvas",
        ):
            setattr(tk, name, MagicMock())
        ttk.Combobox = MagicMock()
        ttk.Notebook = MagicMock()
        ttk.Scrollbar = MagicMock()
        ttk.Style = MagicMock()
        mb.showerror = MagicMock()
        tk.ttk = ttk
        tk.messagebox = mb

        with patch.dict(
            sys.modules,
            {"tkinter": tk, "tkinter.ttk": ttk, "tkinter.messagebox": mb},
        ):
            from overlay_remap import KeyRemapPanel
            from overlay_settings import SettingsWindow

            ctl = MagicMock()
            container = MagicMock()
            top = container.winfo_toplevel.return_value
            for attr, val in (
                ("winfo_rootx", 100),
                ("winfo_rooty", 100),
                ("winfo_width", 800),
                ("winfo_height", 600),
                ("winfo_reqwidth", 240),
                ("winfo_reqheight", 120),
            ):
                setattr(getattr(top, attr), "return_value", val)
                setattr(getattr(tk.Toplevel.return_value, attr), "return_value", val)
            panel = KeyRemapPanel(ctl)
            panel.build_into(container)
            panel._on_create_preset()
            self.assertEqual(len(tk.Toplevel.call_args_list), 1)
            self.assertEqual(mb.showerror.call_args_list, [])

            sw = SettingsWindow(ctl)
            sw.open_or_raise(MagicMock(), tab="remap")
            ttk.Notebook.return_value.select.assert_called_once_with(sw._remap_tab)


if __name__ == "__main__":
    unittest.main()
