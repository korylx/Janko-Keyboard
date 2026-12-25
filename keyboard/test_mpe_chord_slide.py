"""Tests for MPE chord slide, key_remaps chord_slide action, and remap presets."""

from __future__ import annotations

import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from key_remaps import VK_RSHIFT, KeyRemap, key_remap_to_dict, parse_key_remap, remap_short_label
from mpe_chord_slide import (
    OriginVoice,
    TargetKey,
    build_slide_voices,
    he_bottom_threshold,
    he_slide_progress,
    semitones_to_pb,
    smooth_slide_progress,
)
from remap_presets import (
    BUILTIN_PRESET_CHORD_SLIDE,
    BUILTIN_PRESET_DEFAULT,
    BUILTIN_PRESET_HE,
    list_remap_preset_names,
    load_remap_preset,
    save_remap_preset,
)


class RemapAndPresetsTests(unittest.TestCase):
    def test_chord_slide_remap_roundtrip(self) -> None:
        r = parse_key_remap({"action": "chord_slide"})
        self.assertEqual(r, KeyRemap(action="chord_slide"))
        self.assertEqual(key_remap_to_dict(r), {"action": "chord_slide"})
        self.assertEqual(remap_short_label(r), "Slide")

    def test_builtin_and_saved_presets(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            pdir = Path(tmp)
            names = list_remap_preset_names(pdir)
            self.assertEqual(
                names[:3],
                [BUILTIN_PRESET_DEFAULT, BUILTIN_PRESET_HE, BUILTIN_PRESET_CHORD_SLIDE],
            )
            legato = load_remap_preset(BUILTIN_PRESET_CHORD_SLIDE, pdir)
            self.assertEqual(legato[VK_RSHIFT], KeyRemap(action="chord_slide"))
            default = load_remap_preset(BUILTIN_PRESET_DEFAULT, pdir)
            self.assertEqual(default[VK_RSHIFT], KeyRemap(action="chord_slide"))
            self.assertEqual(default[37], KeyRemap(action="legato_glide"))

            custom = {0x41: KeyRemap(action="chord_slide")}
            save_remap_preset("My Slide", custom, pdir)
            self.assertIn("My Slide", list_remap_preset_names(pdir))
            loaded = load_remap_preset("My Slide", pdir)
            self.assertEqual(loaded, custom)


class SlideMappingMathTests(unittest.TestCase):
    def test_semitones_to_pb(self) -> None:
        self.assertEqual(semitones_to_pb(0.0, 48.0), 8192)
        self.assertEqual(semitones_to_pb(48.0, 48.0), 16383)
        self.assertEqual(semitones_to_pb(-48.0, 48.0), 0)

    def test_he_progress_and_bottom_buffer(self) -> None:
        bot = he_bottom_threshold(800, 28)
        self.assertEqual(bot, 760)
        self.assertEqual(he_slide_progress(800, bot, 28), 0.0)
        self.assertEqual(he_slide_progress(760, bot, 28), 0.0)
        self.assertEqual(he_slide_progress(28, bot, 28), 1.0)
        mid = he_slide_progress((760 + 28) // 2, bot, 28)
        self.assertAlmostEqual(mid, 0.5, places=2)

    def test_branching_and_converging_mapping(self) -> None:
        origin = [
            OriginVoice((0, 1), 60, 1),
            OriginVoice((0, 2), 64, 2),
            OriginVoice((0, 3), 67, 3),
        ]
        targets = [
            TargetKey((0, 10), 62, 80),
            TargetKey((0, 11), 65, 80),
            TargetKey((0, 12), 69, 80),
            TargetKey((0, 13), 72, 80),
            TargetKey((0, 14), 76, 80),
        ]
        voices = build_slide_voices(origin, targets, lambda k, i: (4 + i - 3, (-1000 - i, k[1])))
        self.assertEqual(len(voices), 5)
        self.assertEqual([(v.sounding_note, v.start_bend_st, v.end_bend_st, v.is_branch) for v in voices], [
            (60, 0.0, 2.0, False),
            (64, 0.0, 1.0, False),
            (67, 0.0, 2.0, False),
            (72, -5.0, 0.0, True),
            (76, -9.0, 0.0, True),
        ])

        # Reverse: 5 -> 3 converges all 3 top voices to 67
        orig5 = [
            OriginVoice((0, 1), 62, 1),
            OriginVoice((0, 2), 65, 2),
            OriginVoice((0, 3), 69, 3),
            OriginVoice((0, 4), 72, 4),
            OriginVoice((0, 5), 76, 5),
        ]
        targ3 = [
            TargetKey((0, 10), 60, 80),
            TargetKey((0, 11), 64, 80),
            TargetKey((0, 12), 67, 80),
        ]
        conv = build_slide_voices(orig5, targ3, lambda k, i: (9, k))
        self.assertEqual([(v.sounding_note, v.end_bend_st, v.target_key) for v in conv], [
            (62, -2.0, (0, 10)),
            (65, -1.0, (0, 11)),
            (69, -2.0, (0, 12)),
            (72, -5.0, (0, 12)),
            (76, -9.0, (0, 12)),
        ])


class ControllerChordSlideTests(unittest.TestCase):
    def _make_ctl(
        self,
        *,
        hall_ready: bool = True,
        chord_slide_ms: int = 300,
        chord_slide_smooth_ms: int = 0,
    ):
        proc = MagicMock()
        analog = MagicMock()
        analog.ready = hall_ready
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
                chord_slide_ms=chord_slide_ms,
                chord_slide_smooth_ms=chord_slide_smooth_ms,
                mpe_pb_range=48.0,
                hall_analog=analog if hall_ready else None,
                hall_effect={
                    "enabled": hall_ready,
                    "rest_raw": 12,
                    "release_raw": 20,
                    "actuation_raw": 80,
                    "raw_note_on": hall_ready,
                },
                aftertouch={"enabled": False},
                key_remaps={str(VK_RSHIFT): {"action": "chord_slide"}},
            )
            return ctl, midi, raw_by_vk

    def test_he_chord_slide_custom_sustain_bidirectional_and_legato_finish(self) -> None:
        ctl, midi, raw_by_vk = self._make_ctl(hall_ready=True)
        # 1. Play Chord 1 (C4=60, E4=64)
        ctl._emit_new_note_on(0x41, 0, 60, 80)
        ctl._emit_new_note_on(0x53, 0, 64, 80)
        # 2. Press Chord Slide all the way down (acts as binary sustain without Space)
        raw_by_vk[VK_RSHIFT] = 790
        ctl._poll_chord_slide_he()
        self.assertTrue(ctl._chord_slide_down)
        # Release Chord 1 keys -> sustained, no note_off yet
        ctl._release_note_key(0x41, 0)
        ctl._release_note_key(0x53, 0)
        midi.note_off.assert_not_called()

        # 3. Play Chord 2 (D4=62, G4=67) -> swallowed, no new note_on!
        midi.reset_mock()
        ctl._emit_new_note_on(0x44, 0, 62, 85)
        ctl._emit_new_note_on(0x46, 0, 67, 85)
        midi.note_on.assert_not_called()

        # Release Chord Slide halfway -> bends +1 st (C4->D4) and +1.5 st (E4->G4)
        raw_by_vk[VK_RSHIFT] = 394  # halfway between 760 and 28
        ctl._poll_chord_slide_he()
        self.assertTrue(ctl._slide_session.started)
        pb_calls = {ch: val for val, ch in (c.args for c in midi.pitch_bend.call_args_list)}
        self.assertAlmostEqual(pb_calls[1], semitones_to_pb(1.0, 48.0), delta=5)
        self.assertAlmostEqual(pb_calls[2], semitones_to_pb(1.5, 48.0), delta=5)

        # Push Chord Slide back down -> smoothly returns toward 0 bend!
        midi.reset_mock()
        raw_by_vk[VK_RSHIFT] = 780
        ctl._poll_chord_slide_he()
        pb_calls = {ch: val for val, ch in (c.args for c in midi.pitch_bend.call_args_list)}
        self.assertEqual(pb_calls[1], 8192)
        self.assertEqual(pb_calls[2], 8192)

        # Release Chord Slide completely -> finishes at +2 st and +3 st, no new note_on!
        midi.reset_mock()
        raw_by_vk[VK_RSHIFT] = 20
        ctl._poll_chord_slide_he()
        self.assertIsNone(ctl._slide_session)
        self.assertFalse(ctl._chord_slide_down)
        midi.note_on.assert_not_called()
        pb_calls = {ch: val for val, ch in (c.args for c in midi.pitch_bend.call_args_list)}
        self.assertEqual(pb_calls[1], semitones_to_pb(2.0, 48.0))
        self.assertEqual(pb_calls[2], semitones_to_pb(3.0, 48.0))

        # Releasing Chord 2 keys now sends note_off on the original sounding notes (60, 64)
        midi.reset_mock()
        ctl._release_note_key(0x44, 0)
        ctl._release_note_key(0x46, 0)
        midi.note_off.assert_any_call(60, channel=1)
        midi.note_off.assert_any_call(64, channel=2)

    def test_converging_releases_all_converged_voices_on_target_release(self) -> None:
        ctl, midi, raw_by_vk = self._make_ctl(hall_ready=True)
        ctl._emit_new_note_on(0x41, 0, 69, 80)  # A4
        ctl._emit_new_note_on(0x53, 0, 72, 80)  # C5
        ctl._emit_new_note_on(0x44, 0, 76, 80)  # E5
        raw_by_vk[VK_RSHIFT] = 790
        ctl._poll_chord_slide_he()
        ctl._release_note_key(0x41, 0)
        ctl._release_note_key(0x53, 0)
        ctl._release_note_key(0x44, 0)

        # Single target note G4 (67)
        ctl._emit_new_note_on(0x46, 0, 67, 80)
        raw_by_vk[VK_RSHIFT] = 300
        ctl._poll_chord_slide_he()
        raw_by_vk[VK_RSHIFT] = 20
        ctl._poll_chord_slide_he()
        self.assertIsNone(ctl._slide_session)

        # Releasing G4 turns off all 3 converged voices
        midi.reset_mock()
        ctl._release_note_key(0x46, 0)
        midi.note_off.assert_any_call(69, channel=1)
        midi.note_off.assert_any_call(72, channel=2)
        midi.note_off.assert_any_call(76, channel=3)

    def test_non_he_timed_slide(self) -> None:
        ctl, midi, _raw = self._make_ctl(hall_ready=False, chord_slide_ms=50)
        ctl._emit_new_note_on(0x41, 0, 60, 80)
        ctl._handle_remapped_key(VK_RSHIFT, False)
        ctl._release_note_key(0x41, 0)
        ctl._emit_new_note_on(0x53, 0, 64, 80)
        ctl._handle_remapped_key(VK_RSHIFT, True)
        time.sleep(0.12)
        with ctl._lock:
            self.assertIsNone(ctl._slide_session)
        pb_vals = [c.args[0] for c in midi.pitch_bend.call_args_list if c.args[1] == 1]
        self.assertIn(semitones_to_pb(4.0, 48.0), pb_vals)

    def test_chained_slides_c_maj_to_d_min_to_e_min_no_snap_back(self) -> None:
        ctl, midi, _raw = self._make_ctl(hall_ready=False, chord_slide_ms=50)
        # 1. C maj (C4=60, E4=64, G4=67) -> slide down -> C maj up -> D min (62, 65, 69) -> slide up
        ctl._emit_new_note_on(0x41, 0, 60, 80)
        ctl._emit_new_note_on(0x53, 0, 64, 80)
        ctl._emit_new_note_on(0x44, 0, 67, 80)
        ctl._handle_remapped_key(VK_RSHIFT, False)
        ctl._release_note_key(0x41, 0)
        ctl._release_note_key(0x53, 0)
        ctl._release_note_key(0x44, 0)
        ctl._emit_new_note_on(0x46, 0, 62, 80)
        ctl._emit_new_note_on(0x47, 0, 65, 80)
        ctl._emit_new_note_on(0x48, 0, 69, 80)
        ctl._handle_remapped_key(VK_RSHIFT, True)
        time.sleep(0.12)

        # 2. Chain into E min (64, 67, 71): slide down -> D min up -> E min down -> slide up
        midi.reset_mock()
        ctl._handle_remapped_key(VK_RSHIFT, False)
        ctl._release_note_key(0x46, 0)
        ctl._release_note_key(0x47, 0)
        ctl._release_note_key(0x48, 0)
        ctl._emit_new_note_on(0x4A, 0, 64, 80)
        ctl._emit_new_note_on(0x4B, 0, 67, 80)
        ctl._emit_new_note_on(0x4C, 0, 71, 80)
        ctl._handle_remapped_key(VK_RSHIFT, True)
        time.sleep(0.12)

        # Pitch bend on ch 1 (60 -> 62 -> 64) must NEVER snap back to 8192 (0 st)
        ch1_bends = [c.args[0] for c in midi.pitch_bend.call_args_list if c.args[1] == 1]
        self.assertTrue(ch1_bends)
        self.assertNotIn(8192, ch1_bends)
        self.assertEqual(ch1_bends[-1], semitones_to_pb(4.0, 48.0))

        # Releasing E min keys sends clean note_off for all 3 voices
        midi.reset_mock()
        ctl._release_note_key(0x4A, 0)
        ctl._release_note_key(0x4B, 0)
        ctl._release_note_key(0x4C, 0)
        midi.note_off.assert_any_call(60, channel=1)
        midi.note_off.assert_any_call(64, channel=2)
        midi.note_off.assert_any_call(67, channel=3)

    def test_interrupt_timed_slide_mid_flight_captures_pitch_and_arms_next(self) -> None:
        ctl, midi, _raw = self._make_ctl(hall_ready=False, chord_slide_ms=400)
        ctl._emit_new_note_on(0x41, 0, 60, 80)
        ctl._handle_remapped_key(VK_RSHIFT, False)
        ctl._release_note_key(0x41, 0)
        ctl._emit_new_note_on(0x46, 0, 64, 80)  # +4 st target
        ctl._handle_remapped_key(VK_RSHIFT, True)
        time.sleep(0.10)  # ~25% through 400ms slide

        # Press slide down mid-flight -> captures instantaneous pitch and arms next slide
        ctl._handle_remapped_key(VK_RSHIFT, False)
        with ctl._lock:
            self.assertIsNone(ctl._slide_session)
            self.assertTrue(ctl._chord_slide_down)
            captured_bend = ctl._voice_bend_st.get((0, 0x46), 0.0)
        self.assertGreater(captured_bend, 0.2)
        self.assertLess(captured_bend, 3.8)

        # Release 0x46, press 0x4A (67 = +7 st), release slide -> finishes at +7 st
        ctl._release_note_key(0x46, 0)
        ctl._emit_new_note_on(0x4A, 0, 67, 80)
        ctl._handle_remapped_key(VK_RSHIFT, True)
        time.sleep(0.45)
        ch1_bends = [c.args[0] for c in midi.pitch_bend.call_args_list if c.args[1] == 1]
        self.assertEqual(ch1_bends[-1], semitones_to_pb(7.0, 48.0))

    def test_repeated_branch_converge_with_late_target_key_never_collides_channels(self) -> None:
        ctl, midi, _raw = self._make_ctl(hall_ready=False, chord_slide_ms=40)
        # 1 -> 4
        ctl._emit_new_note_on(0x31, 0, 48, 80)
        ctl._handle_remapped_key(VK_RSHIFT, False)
        ctl._release_note_key(0x31, 0)
        for vk, n in ((0x41, 62), (0x44, 66), (0x56, 69), (0x4E, 73)):
            ctl._emit_new_note_on(vk, 0, n, 80)
        ctl._handle_remapped_key(VK_RSHIFT, True)
        time.sleep(0.08)

        # 4 -> 1
        ctl._handle_remapped_key(VK_RSHIFT, False)
        for vk in (0x4E, 0x56, 0x44, 0x41):
            ctl._release_note_key(vk, 0)
        ctl._emit_new_note_on(0x31, 0, 48, 80)
        ctl._handle_remapped_key(VK_RSHIFT, True)
        time.sleep(0.08)

        # 1 -> 3, plus late 0x4E pressed right after slide start!
        ctl._handle_remapped_key(VK_RSHIFT, False)
        ctl._release_note_key(0x31, 0)
        for vk, n in ((0x41, 62), (0x44, 66), (0x56, 69)):
            ctl._emit_new_note_on(vk, 0, n, 80)
        ctl._handle_remapped_key(VK_RSHIFT, True)
        ctl._emit_new_note_on(0x4E, 0, 73, 85)
        time.sleep(0.08)

        # Releasing all 4 keys must send note_off on all 5 sounding channels (no channel collision)
        midi.reset_mock()
        for vk in (0x4E, 0x56, 0x44, 0x41):
            ctl._release_note_key(vk, 0)
        off_channels = [c.kwargs["channel"] for c in midi.note_off.call_args_list]
        self.assertEqual(len(off_channels), 5)
        self.assertEqual(len(set(off_channels)), 5)
        self.assertEqual(ctl._held_notes, {})
        self.assertEqual(ctl._sustained, {})
        self.assertEqual(ctl._converged_voices, {})

    def test_he_slide_smoothing_interpolates_and_snaps(self) -> None:
        self.assertEqual(smooth_slide_progress(0.0, 0.8, 0.005, 0.0), 0.8)
        mid = smooth_slide_progress(0.0, 1.0, 0.010, 20.0)
        self.assertGreater(mid, 0.2)
        self.assertLess(mid, 0.6)
        self.assertEqual(smooth_slide_progress(0.999, 1.0, 0.010, 20.0), 1.0)

        ctl, _midi, _raw = self._make_ctl(hall_ready=True, chord_slide_smooth_ms=25)
        ctl.set_chord_slide_smooth_ms(40)
        self.assertEqual(ctl.overlay_snapshot().settings_chord_slide_smooth_ms, 40)

    def test_he_slide_smoothing_past_keyup_does_not_leave_stuck_notes(self) -> None:
        ctl, midi, raw_by_vk = self._make_ctl(hall_ready=True, chord_slide_smooth_ms=30)
        ctl._emit_new_note_on(0x41, 0, 60, 80)
        raw_by_vk[VK_RSHIFT] = 790
        ctl._poll_chord_slide_he()
        ctl._release_note_key(0x41, 0)
        ctl._emit_new_note_on(0x53, 0, 64, 80)

        # Slide key starts releasing, then snaps all the way up (raw=20) while smoothing still ramps
        raw_by_vk[VK_RSHIFT] = 400
        ctl._poll_chord_slide_he()
        raw_by_vk[VK_RSHIFT] = 20
        ctl._poll_chord_slide_he()
        # User releases target key 0x53 before smoothing finishes ramping to 1.0
        ctl._release_note_key(0x53, 0)
        # Smoothing finishes on subsequent polls -> must not leave 0x53 stuck in _sustained
        for _ in range(40):
            if ctl._slide_session is None:
                break
            time.sleep(0.005)
            ctl._poll_chord_slide_he()
        self.assertIsNone(ctl._slide_session)
        self.assertFalse(ctl._chord_slide_down)
        self.assertEqual(ctl._sustained, {})
        self.assertEqual(ctl._held_notes, {})
        midi.note_off.assert_called_once_with(60, channel=1)

    def test_additive_legato_slide_without_releasing_first_chord(self) -> None:
        ctl, midi, _raw = self._make_ctl(hall_ready=False, chord_slide_ms=40)
        # Hold C maj (60, 64, 67), press Slide down, keep C maj held, add D5 (74), release Slide
        ctl._emit_new_note_on(0x41, 0, 60, 80)
        ctl._emit_new_note_on(0x53, 0, 64, 80)
        ctl._emit_new_note_on(0x44, 0, 67, 80)
        ctl._handle_remapped_key(VK_RSHIFT, False)
        midi.reset_mock()
        ctl._emit_new_note_on(0x46, 0, 74, 85)  # D5 added while C maj still held
        midi.note_on.assert_not_called()  # swallowed until slide starts
        ctl._handle_remapped_key(VK_RSHIFT, True)
        # Branched voice D5 (74) enters pre-bent -7 st (at G4=67) on ch 4
        midi.pitch_bend.assert_any_call(semitones_to_pb(-7.0, 48.0), 4)
        midi.note_on.assert_called_once_with(74, 85, 4)
        time.sleep(0.08)
        with ctl._lock:
            self.assertIsNone(ctl._slide_session)
            self.assertEqual(set(ctl._held_notes.keys()), {(0, 0x41), (0, 0x53), (0, 0x44), (0, 0x46)})

    def test_additive_legato_with_partial_release_before_slide_up(self) -> None:
        ctl, midi, _raw = self._make_ctl(hall_ready=False, chord_slide_ms=40)
        # Hold C4 (60), E4 (64), G4 (67) -> Slide down -> add D5 (74) -> release C4 -> Slide up
        ctl._emit_new_note_on(0x41, 0, 60, 80)
        ctl._emit_new_note_on(0x53, 0, 64, 80)
        ctl._emit_new_note_on(0x44, 0, 67, 80)
        ctl._handle_remapped_key(VK_RSHIFT, False)
        ctl._emit_new_note_on(0x46, 0, 74, 85)
        ctl._release_note_key(0x41, 0)  # C4 drops out -> targets become {64, 67, 74}
        ctl._handle_remapped_key(VK_RSHIFT, True)
        time.sleep(0.08)
        # C4 (ch 1) bent +4 st to E4, E4 (ch 2) bent +3 st to G4, G4 (ch 3) bent +7 st to D5
        ch1_bends = [c.args[0] for c in midi.pitch_bend.call_args_list if c.args[1] == 1]
        ch3_bends = [c.args[0] for c in midi.pitch_bend.call_args_list if c.args[1] == 3]
        self.assertEqual(ch1_bends[-1], semitones_to_pb(4.0, 48.0))
        self.assertEqual(ch3_bends[-1], semitones_to_pb(7.0, 48.0))


class NonHeKeyUpAndSustainTests(unittest.TestCase):
    def _make_non_he_ctl(self):
        from hook_modifiers import VK_SPACE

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
                velocities={"default": 80},
                layout="extended_janko",
                dual_channel=True,
                mpe=True,
                gui_raw_keyboard=True,
                hall_analog=None,
                hall_effect={"enabled": False},
                aftertouch={"enabled": False},
                key_remaps={
                    str(VK_SPACE): {
                        "action": "sustain",
                        "target_rows": "both",
                        "sustain_mode": "analog",
                    }
                },
            )
            return ctl, midi

    def test_space_analog_remap_highlights_and_flushes_all_sustained_in_non_he(self) -> None:
        from hook_modifiers import VK_LSHIFT, VK_SPACE

        ctl, midi = self._make_non_he_ctl()
        ctl._ingest_key(VK_SPACE, 0, False, 0)
        self.assertIn(VK_SPACE, ctl._overlay_highlight_down_vks())

        # Press & release a normal key (A=0x41) and a non-row-band key (LShift=0xA0)
        ctl._ingest_key(0x41, 0, False, 0)
        ctl._ingest_key(VK_LSHIFT, 0, False, 0)
        ctl._ingest_key(0x41, 0, True, 0)
        ctl._ingest_key(VK_LSHIFT, 0, True, 0)
        midi.note_off.assert_not_called()

        # Releasing Space must un-highlight Space and note_off BOTH sustained keys
        ctl._ingest_key(VK_SPACE, 0, True, 0)
        self.assertNotIn(VK_SPACE, ctl._overlay_highlight_down_vks())
        self.assertEqual(len(ctl._sustained), 0)
        self.assertEqual(midi.note_off.call_count, 2)
        # Never send CC64 onto MPE member ch 1
        for c in midi.control_change.call_args_list:
            self.assertNotEqual(c.args[2], 1)

    def test_raw_input_and_ll_dedupe_preserves_swallow_and_single_device(self) -> None:
        from hook_modifiers import VK_LMENU, VK_MENU

        ctl, midi = self._make_non_he_ctl()
        # RawInput arrives first with device=7 for Alt down
        ctl.on_raw_key(7, VK_MENU, False, 0)
        # LL arrives 1ms later with device=0 -> must still return True (swallowed!)
        ate = ctl._ingest_key(VK_LMENU, 0x20, False, 0)
        self.assertTrue(ate)
        self.assertIn(VK_LMENU, ctl._overlay_highlight_down_vks())

        # Key up clears overlay highlight
        ctl._ingest_key(VK_LMENU, 0x80, True, 0)
        self.assertNotIn(VK_LMENU, ctl._overlay_highlight_down_vks())

        # Note down on raw_key device=7, up on LL device=0 -> single key (0, vk), no stuck note
        ctl.on_raw_key(7, 0x41, False, 0)
        self.assertEqual(list(ctl._held_notes.keys()), [(0, 0x41)])
        ctl._ingest_key(0x41, 0, True, 0)
        self.assertEqual(ctl._held_notes, {})
        midi.note_off.assert_called_once()

    def test_held_note_autorepeat_returns_true_swallowed(self) -> None:
        ctl, midi = self._make_non_he_ctl()
        self.assertTrue(ctl._ingest_key(0x41, 0, False, 0))
        # Simulate Windows key-repeat >30ms later directly on _handle_note
        self.assertIs(ctl._handle_note(0x41, False, 0), True)
        midi.note_on.assert_called_once()
        self.assertTrue(ctl._ingest_key(0x41, 0, True, 0))
        midi.note_off.assert_called_once()

    def test_mpe_unremapped_space_sustains_in_software_and_flushes_on_release(self) -> None:
        from hook_modifiers import VK_SPACE

        ctl, midi = self._make_non_he_ctl()
        ctl.clear_all_key_remaps()
        ctl._ingest_key(VK_SPACE, 0, False, 0)
        ctl._ingest_key(0x31, 0, False, 0)  # '1' -> note 48 on ch 1
        ctl._ingest_key(0x31, 0, True, 0)
        # Held in software _sustained; no premature note_off, no CC64 on ch 0
        midi.note_off.assert_not_called()
        midi.sustain.assert_not_called()
        self.assertIn((0, 0x31), ctl._sustained)

        ctl._ingest_key(VK_SPACE, 0, True, 0)
        midi.note_off.assert_called_once_with(50, channel=1)
        self.assertEqual(ctl._sustained, {})


if __name__ == "__main__":
    unittest.main()
