"""Unit tests for key_remaps data model and serialization."""

from __future__ import annotations

import unittest

from key_remaps import (
    VK_NEXT,
    VK_PRIOR,
    VK_SCROLL,
    KeyRemap,
    default_key_remaps,
    is_protected_vk,
    key_remap_to_dict,
    key_remaps_to_config,
    parse_key_remap,
    parse_key_remaps_config,
    remap_short_label,
)
from keymap import VK_1, VK_A, VK_G, VK_Q
from overlay_model import VK_F12, VK_HOME, VK_SPACE, key_labels, make_snapshot, scale_overlay_fills
from scale_rgb import COLOR_REMAP_FIXED_PITCH, build_scale_rgb_blob, remap_led_and_overlay_colors


class KeyRemapsTests(unittest.TestCase):
    def test_pitch_and_none_return_none(self) -> None:
        self.assertIsNone(parse_key_remap(None))
        self.assertIsNone(parse_key_remap({"action": "pitch"}))

    def test_octave_shift_round_trip_and_labels(self) -> None:
        for semi, rows, expected_label in (
            (-24, "top", "\u22122\n(top)"),
            (-12, "bottom", "\u22121\n(bottom)"),
            (12, "both", "+1\n(all)"),
            (24, "top", "+2\n(top)"),
        ):
            r = parse_key_remap({"action": "octave_shift", "semitones": semi, "target_rows": rows})
            self.assertIsNotNone(r)
            assert r is not None
            self.assertEqual(remap_short_label(r), expected_label)
            d = key_remap_to_dict(r)
            self.assertEqual(parse_key_remap(d), r)

    def test_sustain_round_trip_and_labels(self) -> None:
        r_bin = parse_key_remap({"action": "sustain", "target_rows": "low", "sustain_mode": "binary"})
        assert r_bin is not None
        self.assertEqual(remap_short_label(r_bin), "Sus \u2193")
        r_he = parse_key_remap({"action": "sustain", "target_rows": "both", "sustain_mode": "analog"})
        assert r_he is not None
        self.assertEqual(remap_short_label(r_he), "Sus HE")

    def test_cc_and_pitch_bend_round_trip(self) -> None:
        r_cc = parse_key_remap({"action": "cc", "cc": 74, "channel": 2, "invert": True})
        assert r_cc is not None
        self.assertEqual(remap_short_label(r_cc), "CC74")
        self.assertEqual(parse_key_remap(key_remap_to_dict(r_cc)), r_cc)

        r_pb = parse_key_remap(
            {"action": "pitch_bend", "direction": "down", "semitones_bend": 12.0, "fixed_bend": True}
        )
        assert r_pb is not None
        self.assertEqual(remap_short_label(r_pb), "bend \u2193")
        self.assertEqual(parse_key_remap(key_remap_to_dict(r_pb)), r_pb)

    def test_config_round_trip(self) -> None:
        self.assertFalse(is_protected_vk(VK_SCROLL))
        raw = {
            "0x46": {"action": "cc", "cc": 11},
            "71": {"action": "octave_shift", "semitones": 24, "target_rows": "both"},
        }
        parsed = parse_key_remaps_config(raw)
        self.assertIn(0x46, parsed)
        self.assertIn(71, parsed)
        serialized = key_remaps_to_config(parsed)
        self.assertEqual(parse_key_remaps_config(serialized), parsed)

    def test_validation_rejects_bad_values(self) -> None:
        with self.assertRaises(ValueError):
            parse_key_remap({"action": "octave_shift", "semitones": 7})
        with self.assertRaises(ValueError):
            parse_key_remap({"action": "cc", "cc": 200})
        with self.assertRaises(ValueError):
            parse_key_remap({"action": "pitch_bend", "semitones_bend": 0})

    def test_overlay_model_labels_octaves_and_scale_fills(self) -> None:
        base_snap = make_snapshot(scale_light_enabled=True)
        base_labels = key_labels(base_snap)
        base_fills = scale_overlay_fills(base_snap)
        self.assertIn(VK_G, base_fills)

        remaps = ((VK_G, {"action": "cc", "cc": 74}),)
        snap = make_snapshot(
            scale_light_enabled=True,
            key_remaps=remaps,
            remap_upper_semitones=-24,
            remap_lower_semitones=12,
        )
        labels = key_labels(snap)
        self.assertEqual(labels[VK_G][1], "CC74")
        self.assertNotIn(VK_G, scale_overlay_fills(snap))
        # Top row (VK_1 / VK_Q) shifted down 2 octaves vs base_snap
        self.assertNotEqual(labels[VK_1][1], base_labels[VK_1][1])
        self.assertNotEqual(labels[VK_Q][1], base_labels[VK_Q][1])

    def test_remap_precedence_over_esc_lwin_and_generic_alt(self) -> None:
        from unittest.mock import MagicMock, patch

        proc = MagicMock()
        with (
            patch("hook.user32", MagicMock()),
            patch("hook.LowLevelKeyboardProc", proc),
            patch("hook.LowLevelMouseProc", proc),
        ):
            from hook import VK_ESCAPE, VK_LMENU, VK_LWIN, VK_MENU, KeyboardController

            midi = MagicMock()
            midi.channel = 0
            ctl = KeyboardController(
                midi,
                root_note=48,
                velocities={"default": 80},
                layout="extended_janko",
                hall_effect={"enabled": False},
                scale_fun_keys=True,
                key_remaps={
                    str(VK_ESCAPE): {"action": "cc", "cc": 20},
                    str(VK_LWIN): {"action": "cc", "cc": 21},
                    str(VK_LMENU): {"action": "cc", "cc": 22},
                },
            )
            ctl.enabled = True
            self.assertTrue(ctl._handle_key(VK_ESCAPE, 0, False))
            midi.control_change.assert_called_with(20, 127, 0)
            self.assertTrue(ctl._handle_key(VK_LWIN, 0, False))
            midi.control_change.assert_called_with(21, 127, 0)
            # Generic VK_MENU without extended flag resolves to VK_LMENU
            self.assertTrue(ctl._handle_key(VK_MENU, 0, False))
            midi.control_change.assert_called_with(22, 127, 0)
            self.assertTrue(ctl._handle_key(VK_MENU, 0, True))
            midi.control_change.assert_called_with(22, 0, 0)

    def test_fixed_pitch_round_trip_labels_and_colors(self) -> None:
        r = parse_key_remap({"action": "fixed_pitch", "note": 42, "channel": 3})
        assert r is not None
        self.assertEqual(r.action, "fixed_pitch")
        self.assertEqual(r.note, 42)
        self.assertEqual(r.channel, 3)
        self.assertEqual(remap_short_label(r), "F#1\n(fix)")
        self.assertEqual(remap_short_label(r, sharps_as_flats=True), "Gb1\n(fix)")
        self.assertEqual(parse_key_remap(key_remap_to_dict(r)), r)

        with self.assertRaises(ValueError):
            parse_key_remap({"action": "fixed_pitch", "note": -1})
        with self.assertRaises(ValueError):
            parse_key_remap({"action": "fixed_pitch", "note": 128})

        colors = remap_led_and_overlay_colors(r)
        self.assertIsNotNone(colors)
        assert colors is not None
        self.assertEqual(colors[0], COLOR_REMAP_FIXED_PITCH)

        blob = build_scale_rgb_blob(
            layout="extended_janko",
            root_note=48,
            tonic_pc=0,
            mode="ionian",
            key_remaps={VK_1: r},
        )
        self.assertIn(bytes(COLOR_REMAP_FIXED_PITCH), bytes(blob))

    def test_fixed_pitch_overlay_ignores_transpose_and_octaves(self) -> None:
        remaps = (
            (VK_1, {"action": "fixed_pitch", "note": 24, "channel": None}),
            (VK_F12, {"action": "fixed_pitch", "note": 42, "channel": 0}),
        )
        snap_a = make_snapshot(
            transpose=0,
            octave=0,
            scale_light_enabled=True,
            scale_fun_keys=True,
            key_remaps=remaps,
        )
        snap_b = make_snapshot(
            transpose=11,
            octave=24,
            high_row_octave_offset=12,
            lower_row_octave_offset=-12,
            settings_sharps_as_flats=True,
            scale_light_enabled=True,
            scale_fun_keys=True,
            key_remaps=remaps,
        )
        labels_a = key_labels(snap_a)
        labels_b = key_labels(snap_b)
        self.assertEqual(labels_a[VK_1][1], "C0\n(fix)")
        self.assertEqual(labels_b[VK_1][1], "C0\n(fix)")
        self.assertEqual(labels_a[VK_F12][1], "F#1\n(fix)")
        self.assertEqual(labels_b[VK_F12][1], "Gb1\n(fix)")
        self.assertNotIn(VK_1, scale_overlay_fills(snap_b))
        self.assertNotIn(VK_F12, scale_overlay_fills(snap_b))

    def test_fixed_pitch_playback_ignores_transpose_and_octaves(self) -> None:
        from unittest.mock import MagicMock, patch

        proc = MagicMock()
        u32 = MagicMock()
        u32.GetKeyState.return_value = 0
        u32.GetKeyboardState.return_value = 0
        with (
            patch("hook.user32", u32),
            patch("hook.LowLevelKeyboardProc", proc),
            patch("hook.LowLevelMouseProc", proc),
        ):
            from hook import KeyboardController

            midi = MagicMock()
            midi.channel = 0
            ctl = KeyboardController(
                midi,
                root_note=48,
                velocities={"default": 80, "mode": "fixed"},
                layout="extended_janko",
                hall_effect={"enabled": False},
                dual_channel=True,
                channel_high_rows=1,
                scale_fun_keys=True,
                key_remaps={
                    str(VK_1): {"action": "fixed_pitch", "note": 24, "channel": None},
                    str(VK_F12): {"action": "fixed_pitch", "note": 37, "channel": 4},
                    str(VK_SPACE): {"action": "fixed_pitch", "note": 25, "channel": None},
                    str(VK_A): {"action": "fixed_pitch", "note": 26, "channel": None},
                },
            )
            ctl.enabled = True
            ctl.set_transpose(9)
            ctl.set_high_row_octave_offset(12)
            ctl.set_lower_row_octave_offset(-24)

            ctl._handle_key(VK_1, 0, False)
            midi.note_on.assert_called_with(24, 80, 0)
            ctl._handle_key(VK_1, 0, True)
            midi.note_off.assert_called_with(24, channel=0)

            ctl._handle_key(VK_F12, 0, False)
            midi.note_on.assert_called_with(37, 80, 4)
            ctl._handle_key(VK_F12, 0, True)
            midi.note_off.assert_called_with(37, channel=4)

            ctl._handle_key(VK_SPACE, 0, False)
            midi.note_on.assert_called_with(25, 80, 0)
            ctl._handle_key(VK_SPACE, 0, True)
            midi.note_off.assert_called_with(25, channel=0)

            # Arm chord VK (VK_A) still plays fixed pitch when Ctrl+Shift aren't held
            ctl._handle_key(VK_A, 0, False)
            midi.note_on.assert_called_with(26, 80, 1)
            ctl._handle_key(VK_A, 0, True)
            midi.note_off.assert_called_with(26, channel=1)

    def test_fixed_pitch_hall_raw_and_non_sensor_key_and_mpe(self) -> None:
        from unittest.mock import MagicMock, patch

        proc = MagicMock()
        analog = MagicMock()
        analog.ready = True
        analog.travel_scale_max.return_value = 1000

        raw_by_vk = {VK_F12: 12, VK_HOME: -1}

        def read_detail(vk: int):
            if vk == VK_HOME:
                return (-1.0, -1, -1)
            raw = raw_by_vk.get(vk, 12)
            return (raw / 1000.0, raw, 10 if vk == VK_F12 else 11)

        analog.read_travel_detail.side_effect = read_detail
        strike = MagicMock()
        strike.velocity = 96
        strike.delta_raw = 300.0
        strike.window_ms = 8.0
        strike.speed_raw_per_ms = 37.5
        strike.raw_peak = 320
        strike.log_suffix.return_value = ""
        analog.strike_features_for_vk.return_value = strike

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
                velocities={"default": 80, "mode": "fixed"},
                layout="extended_janko",
                hall_effect={"enabled": True, "actuation_raw": 100, "raw_note_on": True},
                mpe=True,
                key_remaps={
                    str(VK_F12): {"action": "fixed_pitch", "note": 24, "channel": 0},
                    str(VK_HOME): {"action": "fixed_pitch", "note": 28, "channel": None},
                },
            )
            ctl._hall_analog = analog
            ctl.enabled = True
            ctl.set_transpose(7)

            # Rearm F12 at rest, then actuate via raw poll -> fixed note 24 on explicit ch 0
            ctl.poll_hall()
            raw_by_vk[VK_F12] = 250
            ctl.poll_hall()
            midi.note_on.assert_called_with(24, 96, 0)
            self.assertIn(VK_F12, ctl.overlay_snapshot().down_vks)

            # Hook key-up releases F12 without resetting MPE pitch bend on ch 0
            raw_by_vk[VK_F12] = 12
            ctl._handle_key(VK_F12, 0, True)
            midi.note_off.assert_called_with(24, channel=0)
            midi.pitch_bend.assert_not_called()

            # Non-sensor key (VK_HOME, slot=-1) falls back to hook key-down & velocity model
            ctl._handle_key(VK_HOME, 0, False)
            home_note, home_vel, home_ch = midi.note_on.call_args[0]
            self.assertEqual(home_note, 28)
            self.assertEqual(home_vel, 80)
            self.assertGreaterEqual(home_ch, 1)  # MPE member channel
            ctl._handle_key(VK_HOME, 0, True)
            midi.note_off.assert_called_with(28, channel=home_ch)

    def test_fixed_pitch_does_not_trigger_mpe_glide_or_chord_slide(self) -> None:
        from unittest.mock import MagicMock, patch

        proc = MagicMock()
        u32 = MagicMock()
        u32.GetKeyState.return_value = 0
        u32.GetKeyboardState.return_value = 0
        with (
            patch("hook.user32", u32),
            patch("hook.LowLevelKeyboardProc", proc),
            patch("hook.LowLevelMouseProc", proc),
        ):
            from hook import KeyboardController
            from key_remaps import VK_RSHIFT

            midi = MagicMock()
            midi.channel = 0
            ctl = KeyboardController(
                midi,
                root_note=48,
                velocities={"default": 80, "mode": "fixed"},
                layout="extended_janko",
                hall_effect={"enabled": False},
                mpe=True,
                key_remaps={
                    str(VK_F12): {"action": "fixed_pitch", "note": 24, "channel": 0},
                    str(VK_RSHIFT): {"action": "chord_slide"},
                },
            )
            ctl.enabled = True
            # Hold fixed_pitch key, then engage chord_slide and press VK_1:
            # fixed_pitch key should NOT become a slide origin or slide session target.
            ctl._handle_key(VK_F12, 0, False)
            ctl._handle_key(VK_RSHIFT, 0, False)
            ctl._handle_key(VK_1, 0, False)
            self.assertIsNone(ctl._slide_session)
            ctl._handle_key(VK_1, 0, True)
            ctl._handle_key(VK_RSHIFT, 0, True)
            ctl._handle_key(VK_F12, 0, True)
            midi.note_off.assert_any_call(24, channel=0)

    def test_default_pitch_bend_uses_non_mpe_channel_1(self) -> None:
        from unittest.mock import MagicMock, patch

        defaults = default_key_remaps()
        self.assertEqual(defaults[VK_PRIOR].channel, 0)
        self.assertEqual(defaults[VK_NEXT].channel, 0)
        self.assertEqual(defaults[VK_PRIOR].semitones_bend, 2.0)

        proc = MagicMock()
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
                velocities={"default": 80, "mode": "fixed"},
                layout="extended_janko",
                hall_effect={"enabled": False},
                mpe=True,
                mpe_pb_range=48.0,
            )
            ctl.enabled = True
            ctl._handle_key(VK_1, 0, False)  # MPE channel >= 1
            ctl._handle_key(VK_PRIOR, 0, False)  # Default +2 st bend -> Channel 1 (0), full 16383
            midi.pitch_bend.assert_called_with(16383, 0)
            ctl._handle_key(VK_PRIOR, 0, True)
            midi.pitch_bend.assert_called_with(8192, 0)

    def test_cc_mode_and_fixed_pitch_latch_serialization(self) -> None:
        r_tgl = parse_key_remap({"action": "cc", "cc": 20, "cc_mode": "toggle", "invert": True})
        assert r_tgl is not None
        self.assertEqual(r_tgl.cc_mode, "toggle")
        self.assertEqual(remap_short_label(r_tgl), "CC20\n(tgl)")
        self.assertEqual(parse_key_remap(key_remap_to_dict(r_tgl)), r_tgl)

        r_mom = parse_key_remap({"action": "cc", "cc": 21, "cc_mode": "momentary"})
        assert r_mom is not None
        self.assertEqual(remap_short_label(r_mom), "CC21\n(mom)")
        self.assertEqual(parse_key_remap(key_remap_to_dict(r_mom)), r_mom)

        r_fp = parse_key_remap({"action": "fixed_pitch", "note": 24, "latch": True})
        assert r_fp is not None
        self.assertTrue(r_fp.latch)
        self.assertEqual(remap_short_label(r_fp), "C0\n(tgl)")
        self.assertEqual(parse_key_remap(key_remap_to_dict(r_fp)), r_fp)

        with self.assertRaises(ValueError):
            parse_key_remap({"action": "cc", "cc": 20, "cc_mode": "bogus"})

    def test_cc_toggle_non_he_invert_freeze_and_stays_latched_on_disarm(self) -> None:
        from unittest.mock import MagicMock, patch

        proc = MagicMock()
        u32 = MagicMock()
        u32.GetKeyState.return_value = 0
        u32.GetKeyboardState.return_value = 0
        with (
            patch("hook.user32", u32),
            patch("hook.LowLevelKeyboardProc", proc),
            patch("hook.LowLevelMouseProc", proc),
        ):
            from hook import KeyboardController
            from key_remaps import VK_DELETE
            from overlay_model import VK_F11

            midi = MagicMock()
            midi.channel = 0
            ctl = KeyboardController(
                midi,
                root_note=48,
                velocities={"default": 80, "mode": "fixed"},
                layout="extended_janko",
                hall_effect={"enabled": False},
                key_remaps={
                    str(VK_F12): {"action": "cc", "cc": 20, "cc_mode": "toggle"},
                    str(VK_F11): {
                        "action": "cc",
                        "cc": 21,
                        "cc_mode": "toggle",
                        "invert": True,
                    },
                    str(VK_DELETE): {"action": "freeze_cc"},
                },
            )
            ctl.enabled = True

            # Press 1: sends 127; repeat key-downs and key-up do not change it
            ctl._handle_key(VK_F12, 0, False)
            midi.control_change.assert_called_with(20, 127, 0)
            midi.control_change.reset_mock()
            ctl._handle_key(VK_F12, 0, False)
            ctl._handle_key(VK_F12, 0, True)
            midi.control_change.assert_not_called()
            self.assertIn(VK_F12, ctl.overlay_snapshot().down_vks)

            # Freeze CC ignores toggle CC bindings
            ctl._handle_key(VK_DELETE, 0, False)
            ctl._handle_key(VK_DELETE, 0, True)
            self.assertIsNone(ctl._remap_cc_by_vk[VK_F12].frozen_value)

            # Disarm (_toggle): toggle CC stays latched in DAW and highlight
            ctl._toggle()
            self.assertFalse(ctl.enabled)
            self.assertTrue(ctl._remap_cc_by_vk[VK_F12].toggle_on)
            self.assertIn(VK_F12, ctl.overlay_snapshot().down_vks)
            # Re-arm and press again -> sends 0
            ctl._last_toggle = 0.0
            ctl._toggle()
            self.assertTrue(ctl.enabled)
            ctl._handle_key(VK_F12, 0, False)
            midi.control_change.assert_called_with(20, 0, 0)
            ctl._handle_key(VK_F12, 0, True)
            self.assertNotIn(VK_F12, ctl.overlay_snapshot().down_vks)

            # Inverted toggle CC: ON sends 0, OFF sends 127
            ctl._handle_key(VK_F11, 0, False)
            midi.control_change.assert_called_with(21, 0, 0)
            ctl._handle_key(VK_F11, 0, True)
            self.assertIn(VK_F11, ctl.overlay_snapshot().down_vks)
            ctl._handle_key(VK_F11, 0, False)
            midi.control_change.assert_called_with(21, 127, 0)
            ctl._handle_key(VK_F11, 0, True)
            self.assertNotIn(VK_F11, ctl.overlay_snapshot().down_vks)

    def test_cc_toggle_and_momentary_hall_effect_actuation(self) -> None:
        from unittest.mock import MagicMock, patch

        proc = MagicMock()
        analog = MagicMock()
        analog.ready = True
        analog.travel_scale_max.return_value = 1000
        raw_by_vk = {VK_F12: 12, VK_Q: 12}

        def read_detail(vk: int):
            raw = raw_by_vk.get(vk, 12)
            slot = 10 if vk == VK_F12 else 11
            return (raw / 1000.0, raw, slot)

        analog.read_travel_detail.side_effect = read_detail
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
                velocities={"default": 80, "mode": "fixed"},
                layout="extended_janko",
                hall_effect={"enabled": True, "actuation_raw": 100, "raw_note_on": True},
                key_remaps={
                    str(VK_F12): {"action": "cc", "cc": 22, "cc_mode": "toggle"},
                    str(VK_Q): {"action": "cc", "cc": 23, "cc_mode": "momentary"},
                },
            )
            ctl._hall_analog = analog
            ctl.enabled = True

            # Below actuation (50 < 100): toggle does not fire yet
            raw_by_vk[VK_F12] = 50
            ctl.poll_hall()
            midi.control_change.assert_not_called()

            # Cross actuation: toggles ON -> 127, stays 127 when held or released
            raw_by_vk[VK_F12] = 150
            ctl.poll_hall()
            midi.control_change.assert_called_once_with(22, 127, 0)
            midi.control_change.reset_mock()
            ctl.poll_hall()
            midi.control_change.assert_not_called()

            raw_by_vk[VK_F12] = 12
            ctl.poll_hall()
            ctl._handle_key(VK_F12, 0, True)
            midi.control_change.assert_not_called()
            self.assertIn(VK_F12, ctl.overlay_snapshot().down_vks)

            # Second press toggles OFF -> 0
            raw_by_vk[VK_F12] = 150
            ctl.poll_hall()
            midi.control_change.assert_called_once_with(22, 0, 0)
            raw_by_vk[VK_F12] = 12
            ctl.poll_hall()
            self.assertNotIn(VK_F12, ctl.overlay_snapshot().down_vks)

            # Momentary binary on HE: 127 at actuation, 0 on release
            midi.control_change.reset_mock()
            raw_by_vk[VK_Q] = 150
            ctl.poll_hall()
            midi.control_change.assert_called_once_with(23, 127, 0)
            raw_by_vk[VK_Q] = 12
            ctl.poll_hall()
            midi.control_change.assert_called_with(23, 0, 0)

    def test_fixed_pitch_latch_non_he_and_he(self) -> None:
        from unittest.mock import MagicMock, patch

        proc = MagicMock()
        u32 = MagicMock()
        u32.GetKeyState.return_value = 0
        u32.GetKeyboardState.return_value = 0
        with (
            patch("hook.user32", u32),
            patch("hook.LowLevelKeyboardProc", proc),
            patch("hook.LowLevelMouseProc", proc),
        ):
            from hook import KeyboardController

            midi = MagicMock()
            midi.channel = 0
            ctl = KeyboardController(
                midi,
                root_note=48,
                velocities={"default": 80, "mode": "fixed"},
                layout="extended_janko",
                hall_effect={"enabled": False},
                key_remaps={
                    str(VK_F12): {
                        "action": "fixed_pitch",
                        "note": 24,
                        "channel": 0,
                        "latch": True,
                    },
                },
            )
            ctl.enabled = True
            ctl._handle_key(VK_F12, 0, False)
            midi.note_on.assert_called_once_with(24, 80, 0)
            ctl._handle_key(VK_F12, 0, True)
            midi.note_off.assert_not_called()
            self.assertIn(VK_F12, ctl.overlay_snapshot().down_vks)

            # Second press sends note_off
            ctl._handle_key(VK_F12, 0, False)
            midi.note_off.assert_called_once_with(24, channel=0)
            ctl._handle_key(VK_F12, 0, True)
            self.assertNotIn(VK_F12, ctl.overlay_snapshot().down_vks)

        # Hall-Effect path: stays latched past watchdog release, toggles off on 2nd press
        analog = MagicMock()
        analog.ready = True
        analog.travel_scale_max.return_value = 1000
        raw_by_vk = {VK_F12: 12}
        analog.read_travel_detail.side_effect = lambda vk: (
            raw_by_vk.get(vk, 12) / 1000.0,
            raw_by_vk.get(vk, 12),
            10,
        )
        strike = MagicMock()
        strike.velocity = 92
        strike.delta_raw = 250.0
        strike.window_ms = 8.0
        strike.speed_raw_per_ms = 31.0
        strike.raw_peak = 260
        strike.log_suffix.return_value = ""
        analog.strike_features_for_vk.return_value = strike

        with (
            patch("hook.user32", u32),
            patch("hook.LowLevelKeyboardProc", proc),
            patch("hook.LowLevelMouseProc", proc),
        ):
            from hook import KeyboardController

            midi = MagicMock()
            midi.channel = 0
            ctl = KeyboardController(
                midi,
                root_note=48,
                velocities={"default": 80, "mode": "fixed"},
                layout="extended_janko",
                hall_effect={
                    "enabled": True,
                    "actuation_raw": 100,
                    "release_confirm_ms": 0,
                    "raw_note_on": True,
                },
                key_remaps={
                    str(VK_F12): {
                        "action": "fixed_pitch",
                        "note": 24,
                        "channel": 0,
                        "latch": True,
                    },
                },
            )
            ctl._hall_analog = analog
            ctl.enabled = True
            ctl.poll_hall()  # rearm at rest
            raw_by_vk[VK_F12] = 200
            ctl.poll_hall()
            midi.note_on.assert_called_once_with(24, 92, 0)

            # Release below rel + hook key-up -> stays held/latched
            raw_by_vk[VK_F12] = 12
            ctl.poll_hall()
            ctl._handle_key(VK_F12, 0, True)
            midi.note_off.assert_not_called()
            self.assertIn(VK_F12, ctl.overlay_snapshot().down_vks)

            # 2nd press -> toggles off
            raw_by_vk[VK_F12] = 200
            ctl.poll_hall()
            midi.note_off.assert_called_once_with(24, channel=0)
            self.assertNotIn(VK_F12, ctl.overlay_snapshot().down_vks)


if __name__ == "__main__":
    unittest.main()
