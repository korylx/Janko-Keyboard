"""Headless keyboard-map labels and geometry. No window and no Windows."""

from __future__ import annotations

import unittest

from keymap import LAYOUTS, VK_1, VK_A, VK_CAPITAL, VK_OEM_3, VK_TAB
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
        self.assertEqual(labels[VK_OEM_3], ("`", "A#2"))
        self.assertEqual(labels[VK_1], ("1", "C3"))
        self.assertEqual(note_name(66), "F#4")

    def test_janko_root_48_does_not_label_tab_or_caps(self) -> None:
        labels = key_labels(make_snapshot(layout="janko", root_note=48))
        self.assertEqual(labels[VK_1][1], "C3")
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
        self.assertEqual(base[VK_1][1], "D3")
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
        self.assertEqual(lctrl[VK_1][1], "D1")
        self.assertEqual(f1[VK_1][1], base[VK_1][1])
        self.assertEqual(both[VK_1][1], lctrl[VK_1][1])
        self.assertEqual(lalt[VK_1][1], "D2")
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
        self.assertEqual(base[VK_LMENU][1], "\u22121 oct")
        self.assertEqual(base[VK_LCONTROL][1], "\u22122 oct")
        self.assertEqual(base[VK_RCONTROL][1], "+1 oct")
        self.assertEqual(base[VK_F11][1], "bend")
        self.assertEqual(base[VK_F12][1], "bend")


class ModifierLabelTests(unittest.TestCase):
    def test_cc_keys_use_configured_numbers_and_page_down_is_bend(self) -> None:
        labels = key_labels(
            make_snapshot(
                del_cc=21,
                pgup_cc=22,
                lctrl_cc=23,
                lctrl_bend=False,
                pgdn_bend=True,
                nav_delete_action="expression",
                nav_pgup_action="cc",
                nav_pgdn_action="pitch_down",
            )
        )
        self.assertEqual(labels[VK_DELETE][1], "CC21")
        self.assertEqual(labels[VK_PRIOR][1], "CC22")
        self.assertEqual(labels[VK_LCONTROL][1], "\u22122 oct")
        self.assertEqual(labels[VK_NEXT][1], "bend ↓")

    def test_disabled_cc_and_bend_stay_blank(self) -> None:
        labels = key_labels(
            make_snapshot(
                del_cc=None,
                pgup_cc=None,
                lctrl_cc=None,
                lctrl_bend=False,
                pgdn_bend=False,
                space_cc=None,
                nav_delete_action="off",
                nav_pgup_action="off",
                nav_pgdn_action="off",
            )
        )
        self.assertEqual(labels[VK_DELETE][1], "")
        self.assertEqual(labels[VK_PRIOR][1], "")
        self.assertEqual(labels[VK_LCONTROL][1], "\u22122 oct")
        self.assertEqual(labels[VK_NEXT][1], "")
        self.assertEqual(labels[VK_SPACE][1], "Sustain")

    def test_musescore_omits_f7_and_arrows(self) -> None:
        score = key_labels(
            make_snapshot(
                layout="musescore",
                root_note=48,
                velocity_presets=(40, 55, 70, 85, 100, 115),
            )
        )
        daw = key_labels(
            make_snapshot(
                layout="extended_janko",
                velocity_presets=(40, 55, 70, 85, 100, 115),
            )
        )
        self.assertEqual(score[VK_F7][1], "")
        self.assertEqual(score[VK_LEFT][1], "")
        self.assertEqual(score[VK_RIGHT][1], "")
        self.assertEqual(score[VK_UP][1], "")
        self.assertEqual(daw[VK_F7][1], "40")
        hall = key_labels(make_snapshot(layout="extended_janko", hall_velocity=True))
        self.assertEqual(hall[VK_F9][1], "\u22121")
        self.assertEqual(hall[VK_F10][1], "+1")
        self.assertEqual(daw[VK_LEFT][1], "+2 oct")
        self.assertEqual(daw[VK_UP][1], "+oct")
        self.assertEqual(daw[VK_RIGHT][1], "")
        self.assertEqual(score[VK_F1][1], "8ve \u22121")

    def test_arrow_cc_mode_labels(self) -> None:
        labels = key_labels(
            make_snapshot(
                arrow_mode="cc",
                arrow_lr_cc=14,
                arrow_ud_cc=15,
            )
        )
        self.assertEqual(labels[VK_LEFT][1], "CC14\u2193")
        self.assertEqual(labels[VK_RIGHT][1], "CC14\u2191")
        self.assertEqual(labels[VK_DOWN][1], "CC15\u2193")
        self.assertEqual(labels[VK_UP][1], "CC15\u2191")


class GeometryTests(unittest.TestCase):
    def test_named_widths_and_every_layout_note_has_a_rect(self) -> None:
        self.assertEqual(KEY_BY_VK[VK_TAB].w, 1.5)
        self.assertEqual(next(k.w for k in KEYS if k.cap == "Bksp"), 2)
        self.assertEqual(next(k.w for k in KEYS if k.cap == "Space"), 6.25)
        self.assertIn(1033, KEY_BY_VK)
        rows: dict[int, float] = {}
        for key in KEYS:
            self.assertGreater(key.w, 0)
            self.assertGreater(key.h, 0)
            rows[int(key.y)] = rows.get(int(key.y), 0.0) + key.w
        for y, width in rows.items():
            self.assertAlmostEqual(width, LAYOUT_WIDTH, places=6, msg=y)
        drawn = set(KEY_BY_VK)
        for name, offsets in LAYOUTS.items():
            missing = [vk for vk in offsets if vk not in drawn]
            self.assertEqual(missing, [], name)


if __name__ == "__main__":
    unittest.main()
