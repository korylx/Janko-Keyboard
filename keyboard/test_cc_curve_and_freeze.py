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

        pyside = types.ModuleType("PySide6")
        qtcore = types.ModuleType("PySide6.QtCore")
        qtgui = types.ModuleType("PySide6.QtGui")
        qtwidgets = types.ModuleType("PySide6.QtWidgets")

        class _StubWidget:
            def __init__(self, *args, **kwargs) -> None:
                pass

            def __getattr__(self, _name: str):
                return MagicMock()

        qtcore.Qt = MagicMock()
        qtcore.QPointF = MagicMock()
        qtcore.QRectF = MagicMock()
        qtcore.QTimer = MagicMock()
        for name in ("QColor", "QFont", "QPainter", "QPen"):
            setattr(qtgui, name, MagicMock())
        for name in (
            "QApplication",
            "QCheckBox",
            "QComboBox",
            "QDialog",
            "QDoubleSpinBox",
            "QFrame",
            "QGroupBox",
            "QHBoxLayout",
            "QLabel",
            "QLineEdit",
            "QMessageBox",
            "QPushButton",
            "QScrollArea",
            "QSpinBox",
            "QStackedWidget",
            "QTabWidget",
            "QVBoxLayout",
            "QWidget",
        ):
            setattr(qtwidgets, name, MagicMock())
        qtwidgets.QWidget = _StubWidget
        qtwidgets.QDialog = MagicMock()
        qtwidgets.QDialog.DialogCode.Accepted = 1
        qtwidgets.QTabWidget.return_value = MagicMock()

        with patch.dict(
            sys.modules,
            {
                "PySide6": pyside,
                "PySide6.QtCore": qtcore,
                "PySide6.QtGui": qtgui,
                "PySide6.QtWidgets": qtwidgets,
            },
        ):
            from overlay_remap import KeyRemapPanel
            from overlay_settings import SettingsWindow

            ctl = MagicMock()
            panel = KeyRemapPanel(ctl)
            panel.build_into(MagicMock())
            panel._on_create_preset()
            self.assertEqual(len(qtwidgets.QDialog.call_args_list), 1)
            self.assertEqual(qtwidgets.QMessageBox.critical.call_args_list, [])

            sw = SettingsWindow(ctl)
            sw.open_or_raise(MagicMock(), tab="remap")
            qtwidgets.QTabWidget.return_value.setCurrentWidget.assert_called_once_with(
                sw._remap_tab
            )

    def test_scale_rgb_colors_remapped_cc_freeze_and_slide_keys(self) -> None:
        from attackshark_analog import FACTORY_3123
        from hid_usage_vk import hid_usage_to_vk
        from overlay_remap import remap_fill_and_edge
        from scale_rgb import (
            CC_COLOR_PALETTE,
            COLOR_OFF,
            COLOR_REMAP_FREEZE,
            COLOR_REMAP_GLIDE,
            COLOR_REMAP_META,
            COLOR_REMAP_MIDI,
            COLOR_REMAP_SLIDE,
            SLOT_COUNT,
            build_scale_rgb_blob,
        )

        # Pick VKs that exist in FACTORY_3123: F7..F12, RShift, Del, PgUp, LCtrl
        remaps = {
            0x76: KeyRemap(action="cc", cc=11),
            0x77: KeyRemap(action="cc", cc=12),
            0x78: KeyRemap(action="cc", cc=13),
            0x7A: KeyRemap(action="pitch_bend", direction="up"),
            0x7B: KeyRemap(action="freeze_cc"),
            0xA1: KeyRemap(action="chord_slide"),
            0xA2: KeyRemap(action="legato_glide"),
            0xA4: KeyRemap(action="octave_shift", semitones=-12),
            0x2E: KeyRemap(action="off"),
        }
        blob = build_scale_rgb_blob(
            layout="extended_janko",
            root_note=48,
            tonic_pc=0,
            key_remaps=remaps,
        )
        slot_by_vk = {}
        for s in range(SLOT_COUNT):
            u = FACTORY_3123[s]
            if u:
                vk = hid_usage_to_vk(u)
                if vk is not None and vk not in slot_by_vk:
                    slot_by_vk[vk] = s

        def rgb_at(vk: int) -> tuple[int, int, int]:
            base = slot_by_vk[vk] * 3
            return (blob[base], blob[base + 1], blob[base + 2])

        # CCs are distinct from each other (mod 8) and match overlay
        self.assertEqual(rgb_at(0x76), CC_COLOR_PALETTE[11 % 8][0])
        self.assertEqual(rgb_at(0x77), CC_COLOR_PALETTE[12 % 8][0])
        self.assertEqual(rgb_at(0x78), CC_COLOR_PALETTE[13 % 8][0])
        self.assertNotEqual(rgb_at(0x76), rgb_at(0x77))
        self.assertEqual(remap_fill_and_edge(remaps[0x76]), CC_COLOR_PALETTE[11 % 8][1:])

        # Freeze, Slide, Glide, Pitch Bend, and Meta are all distinct
        self.assertEqual(rgb_at(0x7A), COLOR_REMAP_MIDI)
        self.assertEqual(rgb_at(0x7B), COLOR_REMAP_FREEZE)
        self.assertEqual(rgb_at(0xA1), COLOR_REMAP_SLIDE)
        self.assertEqual(rgb_at(0xA2), COLOR_REMAP_GLIDE)
        self.assertEqual(rgb_at(0xA4), COLOR_REMAP_META)
        self.assertEqual(rgb_at(0x2E), COLOR_OFF)
        self.assertEqual(
            len({COLOR_REMAP_MIDI, COLOR_REMAP_FREEZE, COLOR_REMAP_SLIDE, COLOR_REMAP_GLIDE, COLOR_REMAP_META}),
            5,
        )

    def test_non_he_binary_pitch_bend_mpe_and_regular(self) -> None:
        from mouse_cc import PITCH_CENTER, PITCH_MAX
        from mpe_chord_slide import semitones_to_pb

        proc = MagicMock()
        with (
            patch("hook.user32", MagicMock()),
            patch("hook.LowLevelKeyboardProc", proc),
            patch("hook.LowLevelMouseProc", proc),
        ):
            from hook import KeyboardController

            midi = MagicMock()
            midi.channel = 0
            midi.channels = [0, 1]
            ctl = KeyboardController(
                midi,
                root_note=48,
                velocities={"default": 80},
                layout="extended_janko",
                dual_channel=True,
                mpe=False,
                hall_analog=None,
                hall_effect={"enabled": False},
                aftertouch={"enabled": False},
                key_remaps={"33": {"action": "pitch_bend", "direction": "up", "semitones_bend": 2.0}},
            )
            # Non-MPE regular bend sends PITCH_MAX to both dual-channel outputs
            ctl._handle_binary_pitch_bend(33, False)
            midi.pitch_bend.assert_any_call(PITCH_MAX, 0)
            midi.pitch_bend.assert_any_call(PITCH_MAX, 1)
            midi.pitch_bend.reset_mock()
            ctl._handle_binary_pitch_bend(33, True)
            midi.pitch_bend.assert_any_call(PITCH_CENTER, 0)
            midi.pitch_bend.assert_any_call(PITCH_CENTER, 1)

            # With MPE on, bends active MPE channels using semitones_to_pb(2.0, 48.0)
            ctl.set_mpe_enabled(True)
            ctl._emit_new_note_on(0x31, 0, 48, 80)
            midi.pitch_bend.reset_mock()
            ctl._handle_binary_pitch_bend(33, False)
            midi.pitch_bend.assert_called_with(semitones_to_pb(2.0, 48.0), 1)
            midi.pitch_bend.reset_mock()
            ctl._handle_binary_pitch_bend(33, True)
            midi.pitch_bend.assert_called_with(PITCH_CENTER, 1)

    def test_overlay_and_settings_geometry_persistence(self) -> None:
        proc = MagicMock()
        cfg: dict = {}
        with (
            patch("hook.user32", MagicMock()),
            patch("hook.LowLevelKeyboardProc", proc),
            patch("hook.LowLevelMouseProc", proc),
        ):
            from hook import KeyboardController

            ctl = KeyboardController(
                MagicMock(),
                root_note=48,
                velocities={"default": 80},
                hall_analog=None,
                hall_effect={"enabled": False},
                aftertouch={"enabled": False},
            )
            ctl._config_ref = cfg
            self.assertEqual(ctl.overlay_geometry(), (None, None, 980, 520))
            ctl.set_overlay_geometry(120, 240, 1050, 560)
            self.assertEqual(ctl.overlay_geometry(), (120, 240, 1050, 560))

            self.assertEqual(ctl.settings_geometry(), (None, None, 920, 680))
            ctl.set_settings_geometry(300, 150, 960, 700)
            self.assertEqual(ctl.settings_geometry(), (300, 150, 960, 700))

            ctl.set_scale_tonic_pc(4)  # E
            ctl.set_transpose(-4)      # E - 4 -> C on same physical key
            self.assertEqual(cfg["transpose"], -4)
            self.assertEqual(cfg["scale_light"]["tonic"], "C")


if __name__ == "__main__":
    unittest.main()
