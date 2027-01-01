"""Dual-channel row routing and MPE mutual exclusion."""

from __future__ import annotations

import unittest
from unittest.mock import MagicMock, patch

from keymap import (
    VK_1,
    VK_A,
    VK_BACK,
    VK_CAPITAL,
    VK_LSHIFT,
    VK_OEM_3,
    VK_OEM_5,
    VK_Q,
    VK_RETURN,
    VK_RSHIFT,
    VK_TAB,
    VK_Z,
)
from hook_modifiers import VK_SPACE


class DualChannelRoutingTests(unittest.TestCase):
    def _make_ctl(self, *, mpe: bool, dual_channel: bool, low: int = 0, high: int = 1):
        proc = MagicMock()
        u32 = MagicMock()
        u32.GetKeyState.return_value = 0
        u32.GetKeyboardState.return_value = 0
        u32.GetAsyncKeyState.return_value = 0
        patcher = (
            patch("hook.user32", u32),
            patch("hook.LowLevelKeyboardProc", proc),
            patch("hook.LowLevelMouseProc", proc),
        )
        for p in patcher:
            p.start()
            self.addCleanup(p.stop)
        from hook import KeyboardController

        midi = MagicMock()
        midi.channel = low
        midi.channels = [low]
        ctl = KeyboardController(
            midi,
            root_note=48,
            velocities={"default": 80, "mode": "fixed"},
            layout="extended_janko",
            hall_effect={"enabled": False},
            dual_channel=dual_channel,
            channel_high_rows=high,
            mpe=mpe,
            scale_fun_keys=False,
            start_armed=True,
            key_remaps={},
        )
        ctl.enabled = True
        return ctl, midi

    def _press_channel(self, ctl, midi, vk: int) -> int:
        midi.reset_mock()
        ctl._ingest_key(vk, 0, False, 0)
        self.assertTrue(midi.note_on.called, f"vk={vk:#x} produced no note-on")
        channel = midi.note_on.call_args.args[2]
        ctl._ingest_key(vk, 0, True, 0)
        self.assertEqual(midi.note_off.call_args.kwargs.get("channel"), channel)
        return channel

    def test_dual_channel_sends_top_on_low_channel_and_bottom_on_high_channel(self) -> None:
        ctl, midi = self._make_ctl(mpe=False, dual_channel=True)
        self.assertFalse(ctl.mpe)
        self.assertTrue(ctl.dual_channel)
        self.assertEqual(list(midi.channels), [0, 1])
        self.assertEqual(self._press_channel(ctl, midi, VK_1), 0)
        self.assertEqual(self._press_channel(ctl, midi, VK_Q), 0)
        self.assertEqual(self._press_channel(ctl, midi, VK_A), 1)
        self.assertEqual(self._press_channel(ctl, midi, VK_Z), 1)

    def test_custom_row_channels_are_honored(self) -> None:
        ctl, midi = self._make_ctl(mpe=False, dual_channel=True, low=2, high=5)
        self.assertEqual(self._press_channel(ctl, midi, VK_1), 2)
        self.assertEqual(self._press_channel(ctl, midi, VK_A), 5)

    def test_mpe_wins_when_both_modes_are_requested_at_startup(self) -> None:
        ctl, midi = self._make_ctl(mpe=True, dual_channel=True)
        self.assertTrue(ctl.mpe)
        self.assertFalse(ctl.dual_channel)
        self.assertEqual(list(midi.channels), list(range(16)))
        self.assertEqual(self._press_channel(ctl, midi, VK_1), 1)
        self.assertEqual(self._press_channel(ctl, midi, VK_A), 2)

    def test_enabling_dual_channel_turns_mpe_off_and_splits_rows(self) -> None:
        ctl, midi = self._make_ctl(mpe=True, dual_channel=False)
        ctl.set_dual_channel(True)
        self.assertTrue(ctl.dual_channel)
        self.assertFalse(ctl.mpe)
        self.assertEqual(list(midi.channels), [0, 1])
        self.assertEqual(self._press_channel(ctl, midi, VK_1), 0)
        self.assertEqual(self._press_channel(ctl, midi, VK_A), 1)

    def test_bottom_hand_modifier_notes_use_high_rows_channel(self) -> None:
        ctl, midi = self._make_ctl(mpe=False, dual_channel=True)
        top = (VK_OEM_3, VK_TAB, VK_1, VK_Q, VK_BACK, VK_OEM_5)
        bottom = (VK_CAPITAL, VK_A, VK_RETURN, VK_LSHIFT, VK_Z, VK_RSHIFT)
        for vk in top:
            self.assertEqual(self._press_channel(ctl, midi, vk), 0, hex(vk))
        for vk in bottom:
            self.assertEqual(self._press_channel(ctl, midi, vk), 1, hex(vk))

    def test_every_extended_note_key_maps_to_its_hand_channel(self) -> None:
        ctl, midi = self._make_ctl(mpe=False, dual_channel=True)
        for vk in ctl.offsets:
            expected = 1 if vk in ctl._high_channel_vks() else 0
            self.assertEqual(ctl._channel_for_vk(vk), expected, hex(vk))
            self.assertIn(vk, ctl._low_channel_vks() | ctl._high_channel_vks(), hex(vk))

    def test_binary_sustain_sends_cc64_on_both_row_channels(self) -> None:
        ctl, midi = self._make_ctl(mpe=False, dual_channel=True)
        ctl.set_key_remap(
            121, {"action": "sustain", "target_rows": "both", "sustain_mode": "binary"}
        )
        ctl._ingest_key(121, 0, False, 0)
        midi.sustain.assert_any_call(True, 0)
        midi.sustain.assert_any_call(True, 1)
        midi.sustain.reset_mock()
        ctl._ingest_key(121, 0, True, 0)
        midi.sustain.assert_any_call(False, 0)
        midi.sustain.assert_any_call(False, 1)

    def _make_analog_ctl(
        self,
        *,
        key_remaps: dict | None = None,
        space_pedal: dict | None = None,
    ):
        proc = MagicMock()
        u32 = MagicMock()
        u32.GetKeyState.return_value = 0
        u32.GetKeyboardState.return_value = 0
        u32.GetAsyncKeyState.return_value = 0
        analog = MagicMock()
        analog.ready = True
        analog.travel_scale_max.return_value = 800
        raw_by_vk = {VK_SPACE: 400}
        analog.read_travel_detail.side_effect = (
            lambda vk: (min(1.0, raw_by_vk.get(vk, 12) / 800.0), raw_by_vk.get(vk, 12), 1)
        )
        patcher = (
            patch("hook.user32", u32),
            patch("hook.LowLevelKeyboardProc", proc),
            patch("hook.LowLevelMouseProc", proc),
        )
        for p in patcher:
            p.start()
            self.addCleanup(p.stop)
        from hook import KeyboardController

        midi = MagicMock()
        midi.channel = 0
        midi.channels = [0]
        ctl = KeyboardController(
            midi,
            root_note=48,
            velocities={"default": 80, "mode": "fixed"},
            layout="extended_janko",
            hall_analog=analog,
            hall_effect={
                "enabled": True,
                "rest_raw": 12,
                "release_raw": 20,
                "continuous_deadzone": 0.0,
            },
            dual_channel=True,
            channel_high_rows=1,
            mpe=False,
            scale_fun_keys=False,
            space_pedal=space_pedal,
            key_remaps={} if key_remaps is None else key_remaps,
        )
        ctl.enabled = True
        return ctl, midi, raw_by_vk

    def _cc64_channels(self, midi, *, pressed: bool) -> set[int]:
        return {
            call.args[2]
            for call in midi.control_change.call_args_list
            if call.args[0] == 64 and ((call.args[1] > 0) if pressed else call.args[1] == 0)
        }

    def _sustain_channels(self, midi, down: bool) -> set[int]:
        return {
            call.args[1]
            for call in midi.sustain.call_args_list
            if call.args[0] is down
        }

    def _press_analog_space(self, ctl, midi, raw_by_vk) -> None:
        ctl._ingest_key(VK_SPACE, 0, False, 0)
        ctl._poll_hall_cc()

    def _release_analog_space(self, ctl, midi, raw_by_vk) -> None:
        midi.control_change.reset_mock()
        raw_by_vk[VK_SPACE] = 12
        ctl._ingest_key(VK_SPACE, 0, True, 0)

    def test_analog_sustain_sends_cc64_on_both_row_channels(self) -> None:
        ctl, midi, raw_by_vk = self._make_analog_ctl(
            key_remaps={
                "32": {"action": "sustain", "target_rows": "both", "sustain_mode": "analog"}
            }
        )
        self._press_analog_space(ctl, midi, raw_by_vk)
        self.assertEqual(self._cc64_channels(midi, pressed=True), {0, 1})
        self._release_analog_space(ctl, midi, raw_by_vk)
        self.assertEqual(self._cc64_channels(midi, pressed=False), {0, 1})

    def test_analog_sustain_target_low_stays_on_low_rows_channel(self) -> None:
        ctl, midi, raw_by_vk = self._make_analog_ctl(
            key_remaps={
                "32": {"action": "sustain", "target_rows": "low", "sustain_mode": "analog"}
            }
        )
        self._press_analog_space(ctl, midi, raw_by_vk)
        self.assertEqual(self._cc64_channels(midi, pressed=True), {0})
        self._release_analog_space(ctl, midi, raw_by_vk)
        self.assertEqual(self._cc64_channels(midi, pressed=False), {0})

    def test_analog_sustain_target_high_stays_on_high_rows_channel(self) -> None:
        ctl, midi, raw_by_vk = self._make_analog_ctl(
            key_remaps={
                "32": {"action": "sustain", "target_rows": "high", "sustain_mode": "analog"}
            }
        )
        self._press_analog_space(ctl, midi, raw_by_vk)
        self.assertEqual(self._cc64_channels(midi, pressed=True), {1})
        self._release_analog_space(ctl, midi, raw_by_vk)
        self.assertEqual(self._cc64_channels(midi, pressed=False), {1})

    def test_unmapped_hall_space_sends_analog_sustain_on_both_row_channels(self) -> None:
        ctl, midi, raw_by_vk = self._make_analog_ctl(
            key_remaps={},
            space_pedal={"enabled": True, "cc": 64, "channel": None},
        )
        self._press_analog_space(ctl, midi, raw_by_vk)
        self.assertEqual(self._cc64_channels(midi, pressed=True), {0, 1})
        self._release_analog_space(ctl, midi, raw_by_vk)
        self.assertEqual(self._cc64_channels(midi, pressed=False), {0, 1})

    def test_unmapped_space_sends_binary_sustain_on_both_row_channels(self) -> None:
        ctl, midi = self._make_ctl(mpe=False, dual_channel=True)
        ctl._ingest_key(VK_SPACE, 0, False, 0)
        self.assertEqual(self._sustain_channels(midi, True), {0, 1})
        midi.sustain.reset_mock()
        ctl._ingest_key(VK_SPACE, 0, True, 0)
        self.assertEqual(self._sustain_channels(midi, False), {0, 1})

    def test_binary_sustain_target_low_stays_on_low_rows_channel(self) -> None:
        ctl, midi = self._make_ctl(mpe=False, dual_channel=True)
        ctl.set_key_remap(
            121, {"action": "sustain", "target_rows": "low", "sustain_mode": "binary"}
        )
        ctl._ingest_key(121, 0, False, 0)
        self.assertEqual(self._sustain_channels(midi, True), {0})
        midi.sustain.reset_mock()
        ctl._ingest_key(121, 0, True, 0)
        self.assertEqual(self._sustain_channels(midi, False), {0})

    def test_binary_sustain_target_high_stays_on_high_rows_channel(self) -> None:
        ctl, midi = self._make_ctl(mpe=False, dual_channel=True)
        ctl.set_key_remap(
            121, {"action": "sustain", "target_rows": "high", "sustain_mode": "binary"}
        )
        ctl._ingest_key(121, 0, False, 0)
        self.assertEqual(self._sustain_channels(midi, True), {1})
        midi.sustain.reset_mock()
        ctl._ingest_key(121, 0, True, 0)
        self.assertEqual(self._sustain_channels(midi, False), {1})

    def _note_off_channels(self, midi) -> set[int]:
        return {call.kwargs.get("channel") for call in midi.note_off.call_args_list}

    def test_binary_both_rows_holds_released_notes_on_both_channels(self) -> None:
        ctl, midi = self._make_ctl(mpe=False, dual_channel=True)
        ctl.set_key_remap(
            121, {"action": "sustain", "target_rows": "both", "sustain_mode": "binary"}
        )
        ctl._ingest_key(VK_1, 0, False, 0)
        ctl._ingest_key(VK_A, 0, False, 0)
        ctl._ingest_key(121, 0, False, 0)
        midi.note_off.reset_mock()
        ctl._ingest_key(VK_1, 0, True, 0)
        ctl._ingest_key(VK_A, 0, True, 0)
        self.assertEqual(self._note_off_channels(midi), set())
        self.assertEqual(len(ctl._sustained), 2)
        midi.note_off.reset_mock()
        ctl._ingest_key(121, 0, True, 0)
        self.assertEqual(self._note_off_channels(midi), {0, 1})

    def test_binary_low_rows_holds_only_top_hand_notes(self) -> None:
        ctl, midi = self._make_ctl(mpe=False, dual_channel=True)
        ctl.set_key_remap(
            121, {"action": "sustain", "target_rows": "low", "sustain_mode": "binary"}
        )
        ctl._ingest_key(VK_1, 0, False, 0)
        ctl._ingest_key(VK_A, 0, False, 0)
        ctl._ingest_key(121, 0, False, 0)
        midi.note_off.reset_mock()
        ctl._ingest_key(VK_1, 0, True, 0)
        ctl._ingest_key(VK_A, 0, True, 0)
        self.assertEqual(self._note_off_channels(midi), {1})
        self.assertIn((0, VK_1), ctl._sustained)
        self.assertNotIn((0, VK_A), ctl._sustained)

    def test_analog_both_rows_holds_released_notes_until_space_lifts(self) -> None:
        ctl, midi, raw_by_vk = self._make_analog_ctl(
            key_remaps={
                "32": {"action": "sustain", "target_rows": "both", "sustain_mode": "analog"}
            }
        )
        ctl.poll_hall()
        raw_by_vk[VK_1] = 400
        raw_by_vk[VK_A] = 400
        ctl.poll_hall()
        self.assertEqual(len(ctl._held_notes), 2)
        self._press_analog_space(ctl, midi, raw_by_vk)
        self.assertTrue(ctl._space_midi_sustain_active())
        midi.note_off.reset_mock()
        raw_by_vk[VK_1] = 12
        raw_by_vk[VK_A] = 12
        ctl._ingest_key(VK_1, 0, True, 0)
        ctl._ingest_key(VK_A, 0, True, 0)
        self.assertEqual(self._note_off_channels(midi), set())
        self.assertEqual(len(ctl._sustained), 2)
        midi.note_off.reset_mock()
        self._release_analog_space(ctl, midi, raw_by_vk)
        self.assertEqual(self._note_off_channels(midi), {0, 1})

    def test_silence_releases_binary_sustain_on_both_row_channels(self) -> None:
        ctl, midi = self._make_ctl(mpe=False, dual_channel=True)
        ctl.set_key_remap(
            121, {"action": "sustain", "target_rows": "both", "sustain_mode": "binary"}
        )
        ctl._ingest_key(121, 0, False, 0)
        midi.sustain.reset_mock()
        ctl._silence()
        self.assertEqual(self._sustain_channels(midi, False), {0, 1})

    def test_silence_releases_analog_space_sustain_on_both_row_channels(self) -> None:
        ctl, midi, raw_by_vk = self._make_analog_ctl(
            key_remaps={
                "32": {"action": "sustain", "target_rows": "both", "sustain_mode": "analog"}
            }
        )
        self._press_analog_space(ctl, midi, raw_by_vk)
        midi.sustain.reset_mock()
        ctl._silence()
        self.assertEqual(self._sustain_channels(midi, False), {0, 1})

    def test_enabling_mpe_turns_dual_channel_off(self) -> None:
        ctl, midi = self._make_ctl(mpe=False, dual_channel=True)
        ctl.set_mpe_enabled(True)
        self.assertTrue(ctl.mpe)
        self.assertFalse(ctl.dual_channel)
        self.assertEqual(self._press_channel(ctl, midi, VK_1), 1)
        self.assertEqual(self._press_channel(ctl, midi, VK_A), 2)


if __name__ == "__main__":
    unittest.main()
