"""Tests for MPE Whammy bar (nonlinear square curve + MPE member-channel deep dives)."""

from __future__ import annotations

import unittest
from unittest.mock import MagicMock, patch

from key_remaps import KeyRemap, key_remap_to_dict, parse_key_remap
from mpe_chord_slide import semitones_to_pb


class MpeWhammyTests(unittest.TestCase):
    def test_pitch_bend_curve_roundtrip_and_validation(self) -> None:
        r_sq = parse_key_remap(
            {
                "action": "pitch_bend",
                "direction": "down",
                "semitones_bend": 12.0,
                "curve": "square",
            }
        )
        self.assertEqual(
            r_sq,
            KeyRemap(
                action="pitch_bend",
                direction="down",
                semitones_bend=12.0,
                curve="square",
            ),
        )
        self.assertEqual(key_remap_to_dict(r_sq)["curve"], "square")
        with self.assertRaises(ValueError):
            parse_key_remap({"action": "pitch_bend", "curve": "cubic"})

    def _make_ctl(self):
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
                mpe=True,
                mpe_pb_range=48.0,
                hall_analog=analog,
                hall_effect={
                    "enabled": True,
                    "rest_raw": 12,
                    "release_raw": 8,
                    "continuous_deadzone": 0.0,
                },
                aftertouch={"enabled": False},
                key_remaps={
                    "33": {  # PgUp: regular linear +2 st
                        "action": "pitch_bend",
                        "direction": "up",
                        "semitones_bend": 2.0,
                        "curve": "linear",
                    },
                    "34": {  # PgDn: nonlinear square whammy -12 st
                        "action": "pitch_bend",
                        "direction": "down",
                        "semitones_bend": 12.0,
                        "curve": "square",
                    },
                },
            )
            return ctl, midi, raw_by_vk

    def test_simultaneous_linear_and_square_mpe_whammy_keys(self) -> None:
        ctl, midi, raw_by_vk = self._make_ctl()
        # Hold two MPE notes (ch 1 and ch 2)
        ctl._emit_new_note_on(0x41, 0, 60, 80)
        ctl._emit_new_note_on(0x53, 0, 64, 80)
        # Simulate ch 1 already having a +2 st chord-slide bend
        ctl._voice_bend_st[(0, 0x41)] = 2.0

        # 1. Halfway press on square whammy (PgDn=34, -12 st): 0.5^2 = 0.25 -> -3 st
        #    Effective bend: ch 1 = +2 - 3 = -1 st, ch 2 = -3 st
        raw_by_vk[34] = 389  # ~50% of (18..760)
        ctl._poll_hall_pitch()
        ch1_bends = [c.args[0] for c in midi.pitch_bend.call_args_list if c.args[1] == 1]
        ch2_bends = [c.args[0] for c in midi.pitch_bend.call_args_list if c.args[1] == 2]
        self.assertAlmostEqual(ch1_bends[-1], semitones_to_pb(-1.0, 48.0), delta=25)
        self.assertAlmostEqual(ch2_bends[-1], semitones_to_pb(-3.0, 48.0), delta=25)

        # 2. Full dive on square whammy -> -12 st (ch 1 = -10 st, ch 2 = -12 st)
        midi.reset_mock()
        raw_by_vk[34] = 800
        ctl._poll_hall_pitch()
        ch1_bends = [c.args[0] for c in midi.pitch_bend.call_args_list if c.args[1] == 1]
        ch2_bends = [c.args[0] for c in midi.pitch_bend.call_args_list if c.args[1] == 2]
        self.assertEqual(ch1_bends[-1], semitones_to_pb(-10.0, 48.0))
        self.assertEqual(ch2_bends[-1], semitones_to_pb(-12.0, 48.0))

        # 3. New note pressed while whammy is held down gets pre-bent -12 st
        midi.reset_mock()
        ctl._emit_new_note_on(0x44, 0, 67, 80)
        midi.pitch_bend.assert_any_call(semitones_to_pb(-12.0, 48.0), 3)

        # 4. Release whammy -> springs back to each voice's base bend (+2 st on ch 1, 0 st on ch 2/3)
        midi.reset_mock()
        raw_by_vk[34] = 0
        ctl._poll_hall_pitch()
        ch1_bends = [c.args[0] for c in midi.pitch_bend.call_args_list if c.args[1] == 1]
        ch2_bends = [c.args[0] for c in midi.pitch_bend.call_args_list if c.args[1] == 2]
        self.assertEqual(ch1_bends[-1], semitones_to_pb(2.0, 48.0))
        self.assertEqual(ch2_bends[-1], 8192)

        # 5. Now press linear key (PgUp=33, +2 st) halfway -> +1 st (linear, not squared!)
        midi.reset_mock()
        raw_by_vk[33] = 389
        ctl._poll_hall_pitch()
        ch2_bends = [c.args[0] for c in midi.pitch_bend.call_args_list if c.args[1] == 2]
        self.assertAlmostEqual(ch2_bends[-1], semitones_to_pb(1.0, 48.0), delta=25)

        # 6. Oscillate/sum both Up (+2 st) and Down (-12 st) at the same time -> +2 - 12 = -10 st
        midi.reset_mock()
        raw_by_vk[33] = 800
        raw_by_vk[34] = 800
        ctl._poll_hall_pitch()
        ch2_bends = [c.args[0] for c in midi.pitch_bend.call_args_list if c.args[1] == 2]
        self.assertEqual(ch2_bends[-1], semitones_to_pb(-10.0, 48.0))


if __name__ == "__main__":
    unittest.main()
