"""Unit tests for key_remaps data model and serialization."""

from __future__ import annotations

import unittest

from key_remaps import (
    VK_SCROLL,
    KeyRemap,
    is_protected_vk,
    key_remap_to_dict,
    key_remaps_to_config,
    parse_key_remap,
    parse_key_remaps_config,
    remap_short_label,
)
from keymap import VK_1, VK_G, VK_Q
from overlay_model import key_labels, make_snapshot, scale_overlay_fills


class KeyRemapsTests(unittest.TestCase):
    def test_pitch_and_none_return_none(self) -> None:
        self.assertIsNone(parse_key_remap(None))
        self.assertIsNone(parse_key_remap({"action": "pitch"}))

    def test_octave_shift_round_trip_and_labels(self) -> None:
        for semi, rows, expected_label in (
            (-24, "top", "\u22122 oct \u2191"),
            (-12, "bottom", "\u22121 oct \u2193"),
            (12, "both", "+1 oct \u2195"),
            (24, "top", "+2 oct \u2191"),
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

    def test_config_round_trip_and_protected_vk(self) -> None:
        self.assertTrue(is_protected_vk(VK_SCROLL))
        raw = {
            str(VK_SCROLL): {"action": "off"},
            "0x46": {"action": "cc", "cc": 11},
            "71": {"action": "octave_shift", "semitones": 24, "target_rows": "both"},
        }
        parsed = parse_key_remaps_config(raw)
        self.assertNotIn(VK_SCROLL, parsed)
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


if __name__ == "__main__":
    unittest.main()
