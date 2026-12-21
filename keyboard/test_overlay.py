"""Headless keyboard-map labels and geometry. No window and no Windows."""

from __future__ import annotations

import unittest

from keymap import VK_1, VK_A, VK_CAPITAL, VK_OEM_3, VK_TAB, layout_presets
from overlay_model import (
    KEYS,
    KEY_BY_VK,
    LAYOUT_WIDTH,
    VK_DELETE,
    VK_DOWN,
    VK_F1,
    VK_F7,
    VK_F9,
    VK_F10,
    VK_F11,
    VK_F12,
    VK_FN,
    VK_LCONTROL,
    VK_LEFT,
    VK_LMENU,
    VK_LWIN,
    VK_RCONTROL,
    VK_NEXT,
    VK_PRIOR,
    VK_RIGHT,
    VK_SPACE,
    VK_UP,
    key_labels,
    make_snapshot,
    note_name,
    octave_zone_semitones,
)


class NoteLabelTests(unittest.TestCase):
    def test_extended_janko_default_root_grave_bb_1_is_c3(self) -> None:
        labels = key_labels(make_snapshot(layout="extended_janko", root_note=46))
        self.assertEqual(labels[VK_OEM_3], ("`", "A#1"))
        self.assertEqual(labels[VK_1], ("1", "C2"))
        self.assertEqual(note_name(66), "F#3")

    def test_flat_spelling_applies_to_note_and_scale_fun_labels(self) -> None:
        self.assertEqual(note_name(66, sharps_as_flats=True), "Gb3")
        sharp = key_labels(make_snapshot(layout="extended_janko", root_note=46))
        flat = key_labels(make_snapshot(
            layout="extended_janko", root_note=46, settings_sharps_as_flats=True
        ))
        self.assertEqual(sharp[VK_OEM_3][1], "A#1")
        self.assertEqual(flat[VK_OEM_3][1], "Bb1")

    def test_janko_root_48_does_not_label_tab_or_caps(self) -> None:
        labels = key_labels(make_snapshot(layout="janko", root_note=48))
        self.assertEqual(labels[VK_1][1], "C2")
        self.assertEqual(labels[VK_TAB][1], "")
        self.assertEqual(labels[VK_CAPITAL][1], "")
        self.assertEqual(labels[VK_TAB][0], "Tab")
        self.assertEqual(labels[VK_CAPITAL][0], "Caps")

    def test_f1_f2_hold_do_not_transpose_overlay_pitch(self) -> None:
        base = key_labels(make_snapshot(layout="extended_janko", root_note=48))
        f1 = key_labels(
            make_snapshot(layout="extended_janko", root_note=48, f1_hold=True)
        )
        f2 = key_labels(
            make_snapshot(layout="extended_janko", root_note=48, f2_hold=True)
        )
        self.assertEqual(base[VK_1][1], "D2")
        self.assertEqual(f1[VK_1][1], base[VK_1][1])
        self.assertEqual(f2[VK_1][1], base[VK_1][1])
        self.assertEqual(f1[VK_OEM_3][1], base[VK_OEM_3][1])
        self.assertEqual(base[VK_A][1], f1[VK_A][1])

    def test_octave_zones_and_alt_ctrl_holds(self) -> None:
        self.assertEqual(octave_zone_semitones(199, 0.4), 0)
        self.assertEqual(octave_zone_semitones(200, 0.25), 12)
        self.assertEqual(octave_zone_semitones(150, 0.4, actuation_raw=100), 12)
        self.assertEqual(octave_zone_semitones(400, 0.69), 12)
        self.assertEqual(octave_zone_semitones(500, 0.7), 24)
        base = key_labels(make_snapshot(layout="extended_janko", root_note=48))
        f1 = key_labels(
            make_snapshot(layout="extended_janko", root_note=48, f1_hold=True)
        )
        f2 = key_labels(
            make_snapshot(layout="extended_janko", root_note=48, f2_hold=True)
        )
        lalt = key_labels(
            make_snapshot(layout="extended_janko", root_note=48, lalt_semitones=-12)
        )
        lctrl = key_labels(
            make_snapshot(layout="extended_janko", root_note=48, lctrl_semitones=-24)
        )
        both = key_labels(
            make_snapshot(
                layout="extended_janko",
                root_note=48,
                f1_hold=True,
                lctrl_semitones=-24,
            )
        )
        rctrl = key_labels(
            make_snapshot(layout="extended_janko", root_note=48, rctrl_semitones=12)
        )
        left_arr = key_labels(
            make_snapshot(layout="extended_janko", root_note=48, left_arrow_semitones=24)
        )
        win = key_labels(
            make_snapshot(layout="extended_janko", root_note=48, win_hold=True, fn_hold=True)
        )
        self.assertEqual(lctrl[VK_1][1], "D0")
        self.assertEqual(f1[VK_1][1], base[VK_1][1])
        self.assertEqual(both[VK_1][1], lctrl[VK_1][1])
        self.assertEqual(lalt[VK_1][1], "D1")
        self.assertEqual(f2[VK_1][1], base[VK_1][1])
        self.assertEqual(lalt[VK_A][1], base[VK_A][1])
        self.assertEqual(rctrl[VK_1][1], base[VK_1][1])
        self.assertNotEqual(rctrl[VK_A][1], base[VK_A][1])
        self.assertEqual(
            rctrl[VK_A][1],
            base[VK_A][1][:-1] + str(int(base[VK_A][1][-1]) + 1),
        )
        self.assertEqual(left_arr[VK_1][1], base[VK_1][1])
        self.assertNotEqual(left_arr[VK_A][1], base[VK_A][1])
        self.assertEqual(
            left_arr[VK_A][1],
            base[VK_A][1][:-1] + str(int(base[VK_A][1][-1]) + 2),
        )
        self.assertEqual(win[VK_1][1], base[VK_1][1])
        self.assertEqual(win[VK_A][1], base[VK_A][1])
        self.assertEqual(win[VK_LWIN][1], "")
        self.assertEqual(win[VK_FN][1], "")
        self.assertEqual(base[VK_LMENU][1], "\u22121\n(top)")
        self.assertEqual(base[VK_LCONTROL][1], "\u22122\n(top)")
        self.assertEqual(base[VK_RCONTROL][1], "+1\n(bottom)")


class ModifierLabelTests(unittest.TestCase):
    def test_remapped_nav_and_f_keys_show_labels(self) -> None:
        labels = key_labels(
            make_snapshot(
                key_remaps=(
                    (VK_DELETE, {"action": "cc", "cc": 21}),
                    (VK_PRIOR, {"action": "cc", "cc": 22}),
                    (VK_NEXT, {"action": "pitch_bend", "direction": "down"}),
                    (VK_F11, {"action": "cc", "cc": 24}),
                    (VK_F12, {"action": "pitch_bend", "direction": "up"}),
                )
            )
        )
        self.assertEqual(labels[VK_DELETE][1], "CC21")
        self.assertEqual(labels[VK_PRIOR][1], "CC22")
        self.assertEqual(labels[VK_LCONTROL][1], "\u22122\n(top)")
        self.assertEqual(labels[VK_NEXT][1], "bend \u2193")
        self.assertEqual(labels[VK_F11][1], "CC24")
        self.assertEqual(labels[VK_F12][1], "bend \u2191")

    def test_off_remap_and_space_label(self) -> None:
        labels = key_labels(
            make_snapshot(
                space_cc=None,
                key_remaps=(
                    (VK_DELETE, {"action": "off"}),
                    (VK_F12, {"action": "off"}),
                ),
            )
        )
        self.assertEqual(labels[VK_DELETE][1], "OFF")
        self.assertEqual(labels[VK_F12][1], "OFF")
        self.assertEqual(labels[VK_SPACE][1], "Sustain")

class GeometryTests(unittest.TestCase):
    def test_named_widths_and_every_layout_note_has_a_rect(self) -> None:
        self.assertEqual(KEY_BY_VK[VK_TAB].w, 1.5)
        self.assertEqual(next(k.w for k in KEYS if k.cap == "Bksp"), 2)
        self.assertEqual(next(k.w for k in KEYS if k.cap == "Space"), 6.25)
        self.assertIn(1033, KEY_BY_VK)

    def test_controller_natural_note_matches_overlay_live_midi(self) -> None:
        from unittest.mock import MagicMock, patch
        from overlay_model import _live_midi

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
                root_note=46,
                velocities={"default": 80},
                layout="extended_janko",
                hall_effect={"enabled": False},
                bottom_rows_semitones=2,
            )
            ctl.enabled = True
            ctl.set_transpose(3)
            ctl.set_high_row_octave_offset(-12)
            ctl.set_lower_row_octave_offset(12)
            snap = ctl.overlay_snapshot()
            for vk in ctl.offsets:
                self.assertEqual(ctl._natural_note(vk, 0), _live_midi(snap, vk))
        rows: dict[int, float] = {}
        for key in KEYS:
            self.assertGreater(key.w, 0)
            self.assertGreater(key.h, 0)
            rows[int(key.y)] = rows.get(int(key.y), 0.0) + key.w
        for y, width in rows.items():
            self.assertAlmostEqual(width, LAYOUT_WIDTH, places=6, msg=y)
        drawn = set(KEY_BY_VK)
        for name, offsets in layout_presets().items():
            missing = [vk for vk in offsets if vk not in drawn]
            self.assertEqual(missing, [], name)


if __name__ == "__main__":
    unittest.main()
