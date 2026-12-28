"""Regression tests for overlay highlight logic (hypothesis-driven).

H1: ``GetAsyncKeyState(VK_SPACE)`` is false while Space is held if the hook
    swallows Space — treating that as "released" in ``overlay_snapshot`` was
    forcing CC 0 / hall off (~30 Hz), breaking Space and cutting sustain (e.g.
    Esc bass dies immediately).

H2: Forcing pitch/nav releases from the UI poll path has the same class of bug.

H3: Display should use hook-owned state (``binding.down``, ``_held_notes``),
    not ``GetAsyncKeyState``, for swallowed keys.
"""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from hook import VK_DELETE, VK_ESCAPE, VK_F11, VK_F12, VK_SPACE, _OVERLAY_HALL_VKS


class OverlaySnapshotHighlightTests(unittest.TestCase):
    def _minimal_controller(self):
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
                hall_effect={"enabled": False},
                space_pedal={"enabled": True, "cc": 64},
                scale_fun_keys=True,
            )
            ctl.enabled = True
            ctl.overlay_visible = True
            return ctl

    def test_h1_highlight_uses_binding_not_async_and_never_uses_reconcile_midi(self) -> None:
        ctl = self._minimal_controller()
        space = ctl._hall_cc_for_vk(VK_SPACE)
        self.assertIsNotNone(space)
        assert space is not None
        space.down = True
        space.last_value = 64
        ctl._overlay_down.add(VK_SPACE)
        self.assertFalse(
            hasattr(ctl, "_reconcile_overlay_highlights"),
            msg="H1: removed reconcile that sent CC 0 from snapshot",
        )
        snap = ctl.overlay_snapshot()
        self.assertTrue(space.down)
        self.assertIn(VK_SPACE, snap.down_vks)

    def test_flats_preference_persists_and_is_copied_to_snapshot(self) -> None:
        ctl = self._minimal_controller()
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "config.json"
            cfg = {"overlay": {"always_on_top": False}}
            ctl.bind_config_storage(cfg, path)
            ctl.set_sharps_as_flats(True)
            self.assertTrue(ctl.overlay_snapshot().settings_sharps_as_flats)
            self.assertTrue(json.loads(path.read_text(encoding="utf-8"))["overlay"]["sharps_as_flats"])

    def test_h3_esc_degree_shown_via_held_notes(self) -> None:
        ctl = self._minimal_controller()
        ctl._held_notes[(0, VK_ESCAPE)] = 40
        snap = ctl.overlay_snapshot()
        self.assertIn(VK_ESCAPE, snap.down_vks)

    def test_h3_note_keys_exclude_stale_overlay_down(self) -> None:
        ctl = self._minimal_controller()
        letter_vk = next(iter(ctl.offsets))
        ctl._overlay_down.add(letter_vk)
        snap = ctl.overlay_snapshot()
        self.assertNotIn(letter_vk, snap.down_vks)

    def test_hall_vks_ignore_overlay_down_without_binding(self) -> None:
        ctl = self._minimal_controller()
        ctl._overlay_down.add(VK_SPACE)
        snap = ctl.overlay_snapshot()
        self.assertNotIn(
            VK_SPACE,
            snap.down_vks,
            "Space highlight requires binding.down, not stale _overlay_down",
        )

    def test_overlay_hall_vks_constant(self) -> None:
        self.assertIn(VK_SPACE, _OVERLAY_HALL_VKS)

    def test_space_highlight_hidden_when_cc_zero_and_not_physical(self) -> None:
        ctl = self._minimal_controller()
        space = ctl._hall_cc_for_vk(VK_SPACE)
        assert space is not None
        space.down = True
        space.last_value = 0
        with patch.object(ctl, "_vk_physical_down", return_value=False):
            snap = ctl.overlay_snapshot()
        self.assertNotIn(VK_SPACE, snap.down_vks)

    def test_f11_f12_remap_persistence(self) -> None:
        ctl = self._minimal_controller()
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "config.json"
            cfg: dict = {}
            ctl.bind_config_storage(cfg, path)
            ctl.set_key_remap(VK_F11, {"action": "cc", "cc": 24})
            ctl.set_key_remap(VK_F12, {"action": "pitch_bend", "direction": "up"})
            snap = ctl.overlay_snapshot()
            remaps = dict(snap.key_remaps)
            self.assertEqual(remaps[VK_F11]["cc"], 24)
            self.assertEqual(remaps[VK_F12]["direction"], "up")
            saved = json.loads(path.read_text(encoding="utf-8"))["key_remaps"]
            self.assertEqual(saved[str(VK_F11)]["cc"], 24)
            self.assertEqual(saved[str(VK_F12)]["direction"], "up")

    def test_f11_f12_cc_sends_and_releases_via_remap(self) -> None:
        proc = MagicMock()
        analog = MagicMock()
        analog.ready = True
        analog.travel_scale_max.return_value = 1000
        analog.read_travel_detail.return_value = (0.5, 500, 1)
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
                hall_effect={"enabled": True},
                hall_analog=analog,
                scale_fun_keys=True,
            )
            ctl.enabled = True
            ctl.set_key_remap(VK_F12, {"action": "cc", "cc": 15})
            self.assertTrue(ctl._handle_key(VK_F12, 0, False))
            ctl._poll_hall_cc()
            self.assertTrue(
                any(
                    call.args[0] == 15 and call.args[1] > 0
                    for call in midi.control_change.call_args_list
                ),
                f"expected CC15 > 0 on press, got {midi.control_change.call_args_list}",
            )
            midi.control_change.reset_mock()
            self.assertTrue(ctl._handle_key(VK_F12, 0, True))
            midi.control_change.assert_called_with(15, 0, 0)

    def test_space_hall_cc_sends_sustain(self) -> None:
        proc = MagicMock()
        analog = MagicMock()
        analog.ready = True
        analog.travel_scale_max.return_value = 1000
        analog.read_travel_detail.return_value = (0.5, 500, 1)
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
                hall_effect={"enabled": True},
                hall_analog=analog,
                space_pedal={"enabled": True, "cc": 64},
            )
            ctl.enabled = True
            self.assertTrue(ctl._handle_key(VK_SPACE, 0, False))
            ctl._poll_hall_cc()
            self.assertTrue(
                any(
                    call.args[0] == 64 and call.args[1] > 0
                    for call in midi.control_change.call_args_list
                ),
                f"expected CC64 > 0 on press, got {midi.control_change.call_args_list}",
            )
            midi.control_change.reset_mock()
            self.assertTrue(ctl._handle_key(VK_SPACE, 0, True))
            midi.control_change.assert_called_with(64, 0, 0)

    def test_continuous_deadzone_gating_on_analog_travel(self) -> None:
        proc = MagicMock()
        analog = MagicMock()
        analog.ready = True
        analog.travel_scale_max.return_value = 1000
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
                hall_effect={"enabled": True, "continuous_deadzone": 0.75},
                hall_analog=analog,
            )
            ctl.enabled = True
            ctl.set_key_remap(VK_F12, {"action": "cc", "cc": 15})
            # 30% travel (< 0.75 deadzone): engages analog tracking but sends CC 0
            analog.read_travel_detail.return_value = (0.3, 300, 1)
            ctl._poll_hall_cc()
            midi.control_change.assert_called_with(15, 0, 0)
            # 90% travel (> 0.75 deadzone): sends CC > 0 without digital key-down
            midi.control_change.reset_mock()
            analog.read_travel_detail.return_value = (0.9, 900, 1)
            ctl._poll_hall_cc()
            self.assertTrue(
                any(c.args[0] == 15 and c.args[1] > 0 for c in midi.control_change.call_args_list)
            )
            # Back to rest: sends CC 0 and releases binding
            midi.control_change.reset_mock()
            analog.read_travel_detail.return_value = (0.0, 0, 1)
            with patch.object(ctl, "_vk_physical_down", return_value=False):
                ctl._poll_hall_cc()
            midi.control_change.assert_called_with(15, 0, 0)

    def test_space_remapped_to_cc12_overrides_sustain(self) -> None:
        proc = MagicMock()
        analog = MagicMock()
        analog.ready = True
        analog.travel_scale_max.return_value = 1000
        analog.read_travel_detail.return_value = (0.5, 500, 1)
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
                hall_effect={"enabled": True},
                hall_analog=analog,
                space_pedal={"enabled": True, "cc": 64},
            )
            ctl.enabled = True
            ctl.set_key_remap(VK_SPACE, {"action": "cc", "cc": 12})
            self.assertTrue(ctl._handle_key(VK_SPACE, 0, False))
            ctl._poll_hall_cc()
            ccs = [c.args[0] for c in midi.control_change.call_args_list]
            self.assertIn(12, ccs)
            self.assertNotIn(64, ccs)
            self.assertFalse(ctl._space_midi_sustain_active())
            # Clearing remap restores default Space CC64 sustain
            midi.control_change.reset_mock()
            ctl.set_key_remap(VK_SPACE, None)
            self.assertTrue(ctl._handle_key(VK_SPACE, 0, False))
            ctl._poll_hall_cc()
            ccs_after = [c.args[0] for c in midi.control_change.call_args_list]
            self.assertIn(64, ccs_after)

    def test_actuation_raw_change_takes_effect_immediately_without_switch_gate(self) -> None:
        proc = MagicMock()
        analog = MagicMock()
        analog.ready = True
        analog.travel_scale_max.return_value = 1000
        analog.strike_features_for_vk.return_value = MagicMock(
            delta_raw=80.0, window_ms=10.0, speed_raw_per_ms=8.0, raw_peak=80, log_suffix=lambda: ""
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
                hall_effect={"enabled": True, "actuation_raw": 400, "release_raw": 8},
                hall_analog=analog,
            )
            ctl.enabled = True
            # Rearm at rest
            analog.read_travel_detail.return_value = (0.0, 0, 1)
            ctl._poll_hall_raw_notes()
            # At raw=80 (< 400), no note_on
            analog.read_travel_detail.return_value = (0.08, 80, 1)
            ctl._poll_hall_raw_notes()
            self.assertEqual(midi.note_on.call_count, 0)
            # Lower actuation to 70 in real time: raw=80 now triggers immediately without digital switch
            ctl.set_hall_actuation_raw(70)
            ctl._poll_hall_raw_notes()
            self.assertGreater(midi.note_on.call_count, 0)

    def test_atomic_save_config_and_remap_releases_held_note(self) -> None:
        from config_io import save_config
        from keymap import VK_Z

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "config.json"
            save_config(path, {"port": "Linear QWERTY MIDI", "debug": False})
            self.assertTrue(path.exists())
            self.assertFalse((Path(directory) / ".config.json.tmp").exists())
            self.assertEqual(
                json.loads(path.read_text(encoding="utf-8"))["port"],
                "Linear QWERTY MIDI",
            )

        ctl = self._minimal_controller()
        ctl._held_notes[(0, VK_Z)] = 63
        ctl.set_key_remap(VK_Z, {"action": "cc", "cc": 12})
        ctl.midi.note_off.assert_called_with(63, channel=0)
        self.assertNotIn((0, VK_Z), ctl._held_notes)

    def test_reconcile_modifier_skips_get_keyboard_state_when_alt_up(self) -> None:
        proc = MagicMock()
        u32 = MagicMock()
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
                velocities={"default": 80},
                layout="extended_janko",
                hall_effect={"enabled": False},
            )
            ctl._reconcile_modifier_hold_from_keyboard()
            u32.GetKeyboardState.assert_not_called()

    def test_hook_key_up_does_not_retrigger_note_while_hall_still_pressed(self) -> None:
        proc = MagicMock()
        analog = MagicMock()
        analog.ready = True
        analog.travel_scale_max.return_value = 1000
        analog.strike_features_for_vk.return_value = MagicMock(
            delta_raw=80.0, window_ms=10.0, speed_raw_per_ms=8.0, raw_peak=200, log_suffix=lambda: ""
        )
        with (
            patch("hook.user32", MagicMock()),
            patch("hook.LowLevelKeyboardProc", proc),
            patch("hook.LowLevelMouseProc", proc),
        ):
            from hook import KeyboardController
            from keymap import VK_Z

            midi = MagicMock()
            midi.channel = 0
            ctl = KeyboardController(
                midi,
                root_note=48,
                velocities={"default": 80},
                layout="extended_janko",
                hall_effect={"enabled": True, "actuation_raw": 77, "release_raw": 8},
                hall_analog=analog,
            )
            ctl.enabled = True
            analog.read_travel_detail.side_effect = lambda vk: (0.0, 0, 1)
            ctl._poll_hall_raw_notes()
            analog.read_travel_detail.side_effect = (
                lambda vk: (0.2, 200, 1) if vk == VK_Z else (0.0, 0, 1)
            )
            ctl._poll_hall_raw_notes()
            self.assertEqual(midi.note_on.call_count, 1)
            # Firmware sends digital key-up while Hall is still at 150 (> release_raw 8)
            analog.read_travel_detail.side_effect = (
                lambda vk: (0.15, 150, 1) if vk == VK_Z else (0.0, 0, 1)
            )
            ctl._handle_key(VK_Z, 0, True)
            ctl._poll_hall_raw_notes()
            # Must NOT note_off or retrigger note_on on the same keypress
            self.assertEqual(midi.note_off.call_count, 0)
            self.assertEqual(midi.note_on.call_count, 1)

    def test_scaled_hysteresis_release_handles_rest_noise_and_fast_tap(self) -> None:
        proc = MagicMock()
        analog = MagicMock()
        analog.ready = True
        analog.travel_scale_max.return_value = 1000
        analog.strike_features_for_vk.return_value = MagicMock(
            delta_raw=80.0, window_ms=10.0, speed_raw_per_ms=8.0, raw_peak=200, log_suffix=lambda: ""
        )
        with (
            patch("hook.user32", MagicMock()),
            patch("hook.LowLevelKeyboardProc", proc),
            patch("hook.LowLevelMouseProc", proc),
        ):
            from hook import KeyboardController
            from keymap import VK_Z

            midi = MagicMock()
            midi.channel = 0
            ctl = KeyboardController(
                midi,
                root_note=48,
                velocities={"default": 80},
                layout="extended_janko",
                hall_effect={
                    "enabled": True,
                    "rest_raw": 12,
                    "release_raw": 8,
                    "release_confirm_ms": 0,
                    "actuation_raw": 77,
                },
                hall_analog=analog,
            )
            ctl.enabled = True
            self.assertEqual(ctl._effective_release_raw(), 28)
            # Rest noise at 14 (> 8, <= 28) still rearms and triggers cleanly
            analog.read_travel_detail.side_effect = lambda vk: (0.014, 14, 1)
            ctl._poll_hall_raw_notes()
            analog.read_travel_detail.side_effect = (
                lambda vk: (0.15, 150, 1) if vk == VK_Z else (0.014, 14, 1)
            )
            ctl._poll_hall_raw_notes()
            self.assertEqual(midi.note_on.call_count, 1)
            # Quick tap: Windows key_up arrives at raw=50 (< 77, > 38) -> releases immediately, does not rearm yet
            analog.read_travel_detail.side_effect = (
                lambda vk: (0.05, 50, 1) if vk == VK_Z else (0.014, 14, 1)
            )
            ctl._handle_key(VK_Z, 0, True)
            self.assertEqual(midi.note_off.call_count, 1)
            self.assertNotIn((0, VK_Z), ctl._hall_rearmed)
            # Watchdog at raw=14 rearms cleanly for next strike
            analog.read_travel_detail.side_effect = lambda vk: (0.014, 14, 1)
            ctl._poll_hall_raw_notes()
            self.assertIn((0, VK_Z), ctl._hall_rearmed)
