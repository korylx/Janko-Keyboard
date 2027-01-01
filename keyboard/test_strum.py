"""Unit tests for directional speed-sensitive Strum and Silent Fret modes."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from key_remaps import (
    default_key_remaps,
    key_remap_to_dict,
    parse_key_remap,
    remap_short_label,
)
from keymap import VK_1, VK_2, VK_3, VK_4
from overlay_model import VK_F10, VK_F11, VK_F12, VK_SPACE
from remap_presets import BUILTIN_PRESET_HE, builtin_presets
from scale_rgb import remap_led_and_overlay_colors
from settings_reset import apply_settings_reset
from strum import (
    build_strum_schedule,
    sort_strum_targets,
    strum_step_ms_from_velocity,
)


def _mock_user32() -> MagicMock:
    u32 = MagicMock()
    u32.GetKeyState.return_value = 0
    u32.GetKeyboardState.return_value = 0
    return u32


def _make_strike(vel: int) -> MagicMock:
    s = MagicMock()
    s.velocity = vel
    s.delta_raw = 200.0
    s.window_ms = 8.0
    s.speed_raw_per_ms = 25.0
    s.raw_peak = 220
    s.log_suffix.return_value = ""
    return s


class StrumPureLogicTests(unittest.TestCase):
    def test_step_ms_interpolation(self) -> None:
        self.assertAlmostEqual(
            strum_step_ms_from_velocity(1, fast_ms=10.0, slow_ms=85.0),
            85.0,
        )
        self.assertAlmostEqual(
            strum_step_ms_from_velocity(127, fast_ms=10.0, slow_ms=85.0),
            10.0,
        )
        mid = strum_step_ms_from_velocity(64, fast_ms=10.0, slow_ms=85.0)
        self.assertAlmostEqual(mid, 47.5, places=3)

    def test_sort_and_schedule(self) -> None:
        entries = [((0, VK_3), 67), ((0, VK_1), 60), ((0, VK_2), 64)]
        up = sort_strum_targets(entries, high_to_low=False)
        down = sort_strum_targets(entries, high_to_low=True)
        self.assertEqual([n for _, n in up], [60, 64, 67])
        self.assertEqual([n for _, n in down], [67, 64, 60])
        sched = build_strum_schedule(up, step_ms=50.0, strum_vel=90, now=10.0)
        self.assertEqual([round(s.fire_at, 3) for s in sched], [10.0, 10.05, 10.10])
        self.assertTrue(all(s.velocity == 90 for s in sched))

    def test_key_remap_serialization_labels_and_not_in_defaults(self) -> None:
        for action in ("strum_up", "strum_down"):
            r = parse_key_remap({"action": action})
            assert r is not None
            self.assertEqual(key_remap_to_dict(r), {"action": action})
            self.assertIsNotNone(remap_led_and_overlay_colors(r))
        self.assertEqual(remap_short_label(parse_key_remap({"action": "strum_up"})), "Strum \u2191")
        self.assertEqual(remap_short_label(parse_key_remap({"action": "strum_down"})), "Strum \u2193")

        r_tgl = parse_key_remap({"action": "strum_fret"})
        assert r_tgl is not None
        self.assertTrue(r_tgl.latch)
        self.assertEqual(remap_short_label(r_tgl), "Fret\n(tgl)")
        self.assertEqual(parse_key_remap(key_remap_to_dict(r_tgl)), r_tgl)

        r_hold = parse_key_remap({"action": "strum_fret", "latch": False})
        assert r_hold is not None
        self.assertFalse(r_hold.latch)
        self.assertEqual(remap_short_label(r_hold), "Fret\n(hold)")

        for mapping in (default_key_remaps(), builtin_presets()[BUILTIN_PRESET_HE]):
            for r in mapping.values():
                self.assertNotIn(r.action, ("strum_up", "strum_down", "strum_fret"))


class StrumControllerTests(unittest.TestCase):
    def _make_he_controller(self, *, key_remaps: dict):
        proc = MagicMock()
        analog = MagicMock()
        analog.ready = True
        analog.travel_scale_max.return_value = 1000
        raw_by_vk: dict[int, int] = {}
        vel_by_vk: dict[int, int] = {}

        def read_detail(vk: int):
            raw = raw_by_vk.get(vk, 12)
            return (raw / 1000.0, raw, vk & 0x7F)

        analog.read_travel_detail.side_effect = read_detail
        analog.strike_features_for_vk.side_effect = lambda vk, _c: _make_strike(
            vel_by_vk.get(vk, 80)
        )

        with (
            patch("hook.user32", _mock_user32()),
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
                strum_fast_ms=10,
                strum_slow_ms=100,
                key_remaps=key_remaps,
            )
            ctl._hall_analog = analog
            ctl.enabled = True
            return ctl, midi, raw_by_vk, vel_by_vk

    def test_directional_strum_speed_hold_release_and_excludes_fixed_pitch(self) -> None:
        ctl, midi, raw_by_vk, vel_by_vk = self._make_he_controller(
            key_remaps={
                str(VK_F11): {"action": "strum_up"},
                str(VK_F12): {"action": "strum_down"},
                str(VK_4): {"action": "fixed_pitch", "note": 24, "channel": 0},
            },
        )
        # Arm at rest
        ctl.poll_hall()
        # Fret a 3-note chord + fixed_pitch key
        for vk in (VK_1, VK_2, VK_3, VK_4):
            raw_by_vk[vk] = 200
        ctl.poll_hall()
        midi.note_on.reset_mock()
        midi.note_off.reset_mock()

        # Soft/slow Strum Up (vel=1 -> 100 ms step): first note fires immediately, remaining via _step_strum_session
        vel_by_vk[VK_F11] = 1
        raw_by_vk[VK_F11] = 200
        with patch.object(ctl, "_ensure_strum_timer"):
            ctl.poll_hall()

        expected_notes_up = sorted(
            [ctl._natural_note(VK_1), ctl._natural_note(VK_2), ctl._natural_note(VK_3)]
        )
        self.assertEqual(midi.note_on.call_args_list[-1][0], (expected_notes_up[0], 1, 0))
        self.assertIsNotNone(ctl._strum_session)
        assert ctl._strum_session is not None
        self.assertEqual(len(ctl._strum_session.steps), 3)
        t0 = ctl._strum_session.steps[0].fire_at
        self.assertAlmostEqual(ctl._strum_session.steps[1].fire_at - t0, 0.100, places=3)
        self.assertAlmostEqual(ctl._strum_session.steps[2].fire_at - t0, 0.200, places=3)

        # Advance time to fire remaining notes (fixed_pitch 24 is never strummed)
        ctl._step_strum_session(t0 + 0.110)
        self.assertEqual(midi.note_on.call_args_list[-1][0], (expected_notes_up[1], 1, 0))
        ctl._step_strum_session(t0 + 0.210)
        self.assertEqual(midi.note_on.call_args_list[-1][0], (expected_notes_up[2], 1, 0))
        self.assertIsNone(ctl._strum_session)
        strummed_notes = [c[0][0] for c in midi.note_on.call_args_list]
        self.assertNotIn(24, strummed_notes)

        # Lifting chord keys releases their strummed notes even while Strum Up is held.
        midi.note_off.reset_mock()
        for vk in (VK_1, VK_2, VK_3):
            raw_by_vk[vk] = 12
        ctl.poll_hall()
        for vk in (VK_1, VK_2, VK_3):
            ctl._handle_key(vk, 0, True)
        self.assertEqual(
            sorted(c[0][0] for c in midi.note_off.call_args_list), expected_notes_up
        )
        self.assertEqual(len(ctl._held_notes), 1)  # VK_4 fixed_pitch

        # Releasing Strum Up does not send duplicate note-offs.
        raw_by_vk[VK_F11] = 12
        ctl.poll_hall()
        self.assertEqual(len(midi.note_off.call_args_list), 3)
        self.assertEqual(sorted(c[0][0] for c in midi.note_off.call_args_list), expected_notes_up)

        # Re-fret chord and hold Strum Down (vel=127 -> 10 ms step), then release Strum Down while chord STILL held:
        # notes should stop on Strum Down release AND remain silently fretted for another strum!
        for vk in (VK_1, VK_2, VK_3):
            raw_by_vk[vk] = 200
        ctl.poll_hall()
        midi.note_on.reset_mock()
        midi.note_off.reset_mock()
        vel_by_vk[VK_F12] = 127
        raw_by_vk[VK_F12] = 200
        with patch.object(ctl, "_ensure_strum_timer"):
            ctl.poll_hall()
        assert ctl._strum_session is not None
        t1 = ctl._strum_session.steps[0].fire_at
        self.assertAlmostEqual(ctl._strum_session.steps[1].fire_at - t1, 0.010, places=3)
        ctl._step_strum_session(t1 + 0.050)
        self.assertEqual(
            [c[0][0] for c in midi.note_on.call_args_list],
            list(reversed(expected_notes_up)),
        )
        self.assertTrue(all(c[0][1] == 127 for c in midi.note_on.call_args_list))

        midi.note_off.reset_mock()
        raw_by_vk[VK_F12] = 12
        ctl.poll_hall()
        self.assertEqual(sorted(c[0][0] for c in midi.note_off.call_args_list), expected_notes_up)
        # Chord keys are still physically held, so they stay silently fretted in _fret_held_notes
        self.assertEqual(len(ctl._fret_held_notes), 3)

    def test_mid_strum_reversal_and_early_chord_release(self) -> None:
        ctl, midi, raw_by_vk, vel_by_vk = self._make_he_controller(
            key_remaps={
                str(VK_F11): {"action": "strum_up"},
                str(VK_F12): {"action": "strum_down"},
            },
        )
        ctl.poll_hall()
        for vk in (VK_1, VK_2, VK_3):
            raw_by_vk[vk] = 200
        ctl.poll_hall()
        midi.note_on.reset_mock()

        vel_by_vk[VK_F11] = 1
        raw_by_vk[VK_F11] = 200
        with patch.object(ctl, "_ensure_strum_timer"):
            ctl.poll_hall()
        # Only note 0 fired so far; release VK_2 early, then reverse with Strum Down
        raw_by_vk[VK_2] = 12
        ctl.poll_hall()
        ctl._handle_key(VK_2, 0, True)

        vel_by_vk[VK_F12] = 127
        raw_by_vk[VK_F12] = 200
        with patch.object(ctl, "_ensure_strum_timer"):
            ctl.poll_hall()
        assert ctl._strum_session is not None
        t1 = ctl._strum_session.steps[0].fire_at
        midi.note_on.reset_mock()
        ctl._step_strum_session(t1 + 0.050)
        fired = [c[0][0] for c in midi.note_on.call_args_list]
        self.assertEqual(fired, [ctl._natural_note(VK_1)])  # VK_3 already fired at t1, VK_2 was released

    def test_silent_fret_toggle_hold_strum_and_immediate_lead_exit(self) -> None:
        ctl, midi, raw_by_vk, vel_by_vk = self._make_he_controller(
            key_remaps={
                str(VK_F10): {"action": "strum_fret", "latch": True},
                str(VK_F11): {"action": "strum_up"},
                str(VK_F12): {"action": "strum_down"},
            },
        )
        ctl.poll_hall()

        # 1. Toggle Silent Fret ON: chord keys fret silently (no note_on), light up on map
        raw_by_vk[VK_F10] = 200
        ctl.poll_hall()
        raw_by_vk[VK_F10] = 12
        ctl.poll_hall()
        self.assertIn(VK_F10, ctl.overlay_snapshot().down_vks)

        raw_by_vk[VK_1] = 200
        raw_by_vk[VK_2] = 200
        ctl.poll_hall()
        midi.note_on.assert_not_called()
        self.assertIn(VK_1, ctl.overlay_snapshot().down_vks)

        # Strum Up sounds the fretted notes and holds them while F11 is down
        vel_by_vk[VK_F11] = 127
        raw_by_vk[VK_F11] = 200
        with patch.object(ctl, "_ensure_strum_timer"):
            ctl.poll_hall()
        assert ctl._strum_session is not None
        ctl._step_strum_session(ctl._strum_session.steps[-1].fire_at + 0.01)
        self.assertEqual(midi.note_on.call_count, 2)
        raw_by_vk[VK_F11] = 12
        ctl.poll_hall()

        # Toggle Silent Fret OFF and lift chord keys -> NO grace period, next key plays lead immediately!
        raw_by_vk[VK_F10] = 200
        ctl.poll_hall()
        raw_by_vk[VK_F10] = 12
        ctl.poll_hall()
        self.assertNotIn(VK_F10, ctl.overlay_snapshot().down_vks)

        raw_by_vk[VK_1] = 12
        raw_by_vk[VK_2] = 12
        ctl.poll_hall()
        ctl._handle_key(VK_1, 0, True)
        ctl._handle_key(VK_2, 0, True)

        midi.note_on.reset_mock()
        raw_by_vk[VK_3] = 200
        ctl.poll_hall()
        midi.note_on.assert_called_once()

        # Holding a strum key down before fretting forces newly pressed chord keys into silent fret
        raw_by_vk[VK_3] = 12
        ctl.poll_hall()
        ctl._handle_key(VK_3, 0, True)
        midi.note_on.reset_mock()
        raw_by_vk[VK_F12] = 200  # hold Strum Down with empty chord
        ctl.poll_hall()
        raw_by_vk[VK_2] = 200
        ctl.poll_hall()
        midi.note_on.assert_not_called()
        self.assertIn((0, VK_2), ctl._fret_held_notes)

    def test_sustained_notes_strummed_and_kept_sustained_on_strum_release(self) -> None:
        proc = MagicMock()
        with (
            patch("hook.user32", _mock_user32()),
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
                key_remaps={
                    str(VK_F11): {"action": "strum_up"},
                    str(VK_F10): {"action": "strum_fret", "latch": False},
                },
            )
            ctl.enabled = True
            with tempfile.TemporaryDirectory() as directory:
                path = Path(directory) / "config.json"
                cfg: dict = {}
                ctl.bind_config_storage(cfg, path)
                ctl.set_strum_fast_ms(12)
                ctl.set_strum_slow_ms(95)
                ctl.set_strum_silent_fret(True)
                snap = ctl.overlay_snapshot()
                self.assertEqual(snap.settings_strum_fast_ms, 12)
                self.assertEqual(snap.settings_strum_slow_ms, 95)
                self.assertTrue(snap.settings_strum_silent_fret)
                saved = json.loads(path.read_text(encoding="utf-8"))
                self.assertEqual(saved["strum_fast_ms"], 12)
                self.assertEqual(saved["strum_slow_ms"], 95)
                self.assertTrue(saved["strum_silent_fret"])

                apply_settings_reset(ctl, "Expression")
                snap2 = ctl.overlay_snapshot()
                self.assertEqual(snap2.settings_strum_fast_ms, 10)
                self.assertEqual(snap2.settings_strum_slow_ms, 85)
                self.assertFalse(snap2.settings_strum_silent_fret)

            # Space sustain holds chord after keys lifted; Strum Up re-strums sustained notes
            ctl._handle_key(VK_SPACE, 0, False)
            ctl._handle_key(VK_1, 0, False)
            ctl._handle_key(VK_2, 0, False)
            ctl._handle_key(VK_1, 0, True)
            ctl._handle_key(VK_2, 0, True)
            self.assertEqual(len(ctl._sustained), 2)
            midi.note_on.reset_mock()

            with patch.object(ctl, "_ensure_strum_timer"):
                ctl._handle_key(VK_F11, 0, False)
                assert ctl._strum_session is not None
                ctl._step_strum_session(ctl._strum_session.steps[-1].fire_at + 0.01)
            self.assertEqual(
                [c[0][0] for c in midi.note_on.call_args_list],
                sorted([ctl._natural_note(VK_1), ctl._natural_note(VK_2)]),
            )
            # Releasing Strum Up while Space is explicitly sustaining keeps notes in _sustained (no note_off!)
            midi.note_off.reset_mock()
            ctl._handle_key(VK_F11, 0, True)
            midi.note_off.assert_not_called()
            self.assertEqual(len(ctl._held_notes), 0)
            self.assertEqual(len(ctl._sustained), 2)
            # Releasing Space flushes the re-strummed sustained notes cleanly
            ctl._handle_key(VK_SPACE, 0, True)
            self.assertEqual(len(ctl._sustained), 0)
            self.assertEqual(midi.note_off.call_count, 2)


if __name__ == "__main__":
    unittest.main()
