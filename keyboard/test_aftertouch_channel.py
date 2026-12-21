"""Tests for channel aftertouch key selection and MPE channel allocation."""

import unittest

from aftertouch_channel import MpeChannelAllocator, last_held_key_in_order


class LastHeldKeyTests(unittest.TestCase):
    def test_empty(self) -> None:
        self.assertIsNone(last_held_key_in_order([], set()))

    def test_last_still_held(self) -> None:
        order = [(0, 1), (0, 2), (0, 3)]
        held = {(0, 1), (0, 2), (0, 3)}
        self.assertEqual(last_held_key_in_order(order, held), (0, 3))

    def test_last_released_falls_back(self) -> None:
        order = [(0, 1), (0, 2), (0, 3)]
        held = {(0, 1), (0, 2)}
        self.assertEqual(last_held_key_in_order(order, held), (0, 2))

    def test_re_press_moves_to_end(self) -> None:
        order = [(0, 1), (0, 2), (0, 1)]
        held = {(0, 1), (0, 2)}
        self.assertEqual(last_held_key_in_order(order, held), (0, 1))

    def test_aftertouch_start_and_end_pct_dampening(self) -> None:
        from unittest.mock import MagicMock, patch

        proc = MagicMock()
        with (
            patch("hook.user32", MagicMock()),
            patch("hook.LowLevelKeyboardProc", proc),
            patch("hook.LowLevelMouseProc", proc),
        ):
            from hook import KeyboardController, _AftertouchStroke

            midi = MagicMock()
            midi.channel = 0
            ctl = KeyboardController(
                midi,
                root_note=48,
                velocities={"default": 80},
                layout="extended_janko",
                hall_effect={"enabled": True, "rest_raw": 12, "release_raw": 8},
                aftertouch={"enabled": True, "deadzone": 0.0, "start_pct": 0, "end_pct": 30},
            )
            stroke = _AftertouchStroke(stroke_peak=1000, press_ceiling=1000)
            # Full press with end_pct=30% should cap around 38 (30% of 127)
            full_p = ctl._aftertouch_pressure_from_raw(1000, stroke, 1000)
            self.assertEqual(full_p, 38)
            # Inside deadzone stays 0 regardless of start_pct
            ctl.set_aftertouch_start_pct(20)
            self.assertEqual(ctl._aftertouch_pressure_from_raw(12, stroke, 1000), 0)
            # Halfway should sit between 20% (~25) and 30% (~38)
            mid_p = ctl._aftertouch_pressure_from_raw(500, stroke, 1000)
            self.assertGreaterEqual(mid_p, 25)
            self.assertLessEqual(mid_p, 38)


class MpeChannelAllocatorTests(unittest.TestCase):
    def test_allocate_release_and_lru_eviction(self) -> None:
        alloc = MpeChannelAllocator(channels=range(1, 4))
        ch1, ev1 = alloc.allocate((0, 65))
        ch2, ev2 = alloc.allocate((0, 83))
        ch3, ev3 = alloc.allocate((0, 68))
        self.assertEqual((ch1, ev1), (1, None))
        self.assertEqual((ch2, ev2), (2, None))
        self.assertEqual((ch3, ev3), (3, None))

        # 4th note evicts oldest ((0, 65)) and reuses channel 1
        ch4, ev4 = alloc.allocate((0, 70))
        self.assertEqual(ch4, 1)
        self.assertEqual(ev4, (0, 65))
        self.assertIsNone(alloc.channel_for((0, 65)))

        # Releasing channel 2 makes it available before evicting
        self.assertEqual(alloc.release((0, 83)), 2)
        ch5, ev5 = alloc.allocate((0, 71))
        self.assertEqual((ch5, ev5), (2, None))


class MpeAndChannelAtControllerTests(unittest.TestCase):
    def _make_ctl(self, *, mpe: bool, channel_at: bool = False):
        from unittest.mock import MagicMock, patch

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
                mpe=mpe,
                hall_analog=analog,
                hall_effect={"enabled": True, "rest_raw": 12, "release_raw": 8},
                aftertouch={
                    "enabled": True,
                    "channel_at": channel_at,
                    "deadzone": 0.0,
                    "min_change": 1,
                },
            )
            return ctl, midi, raw_by_vk

    def test_true_mpe_routes_per_note_channel_and_aftertouch(self) -> None:
        ctl, midi, raw_by_vk = self._make_ctl(mpe=True)
        self.assertEqual(midi.channels, list(range(16)))
        self.assertEqual(ctl._space_sustain_channel(), 0)
        self.assertEqual(ctl._lead_channel(), 0)

        raw_by_vk[0x41] = 200  # A
        raw_by_vk[0x53] = 200  # S
        ctl._emit_new_note_on(0x41, 0, 60, 80)
        ctl._emit_new_note_on(0x53, 0, 62, 85)

        midi.note_on.assert_any_call(60, 80, 1)
        midi.note_on.assert_any_call(62, 85, 2)
        midi.channel_aftertouch.assert_any_call(0, 1)
        midi.channel_aftertouch.assert_any_call(0, 2)

        midi.reset_mock()
        raw_by_vk[0x41] = 600
        raw_by_vk[0x53] = 300
        ctl._poll_hall_locked()

        midi.poly_aftertouch.assert_not_called()
        ch_calls = [call.args for call in midi.channel_aftertouch.call_args_list]
        p_by_ch = {ch: p for p, ch in ch_calls}
        self.assertIn(1, p_by_ch)
        self.assertIn(2, p_by_ch)
        self.assertGreater(p_by_ch[1], p_by_ch[2])

        midi.reset_mock()
        ctl._release_note_key(0x41, 0)
        midi.note_off.assert_called_once_with(60, channel=1)
        midi.channel_aftertouch.assert_called_once_with(0, 1)

        # Next note gets next free member channel (3) while 2 is still held
        ctl._emit_new_note_on(0x44, 0, 64, 90)
        midi.note_on.assert_called_once_with(64, 90, 3)

    def test_mpe_aftertouch_ceiling_has_20_buffer_without_peak_ratchet(self) -> None:
        ctl, _midi, raw_by_vk = self._make_ctl(mpe=True)
        raw_by_vk[0x41] = 200
        ctl._emit_new_note_on(0x41, 0, 60, 80)
        stroke = ctl._aftertouch_stroke[(0, 0x41)]
        # scale=800 -> press_ceiling=760 (unified 5% / min 20 raw buffer below scale)
        self.assertEqual(stroke.press_ceiling, 760)
        # Pressing past 760 (e.g. 820) hits 127 and does not raise ceiling back up
        self.assertEqual(ctl._aftertouch_pressure_from_raw(820, stroke, 800), 127)
        self.assertEqual(ctl._aftertouch_pressure_from_raw(760, stroke, 800), 127)

    def test_channel_at_disabled_by_default_in_non_mpe(self) -> None:
        ctl, midi, raw_by_vk = self._make_ctl(mpe=False, channel_at=False)
        raw_by_vk[0x41] = 200
        ctl._emit_new_note_on(0x41, 0, 60, 80)
        midi.reset_mock()
        raw_by_vk[0x41] = 600
        ctl._poll_hall_locked()
        midi.poly_aftertouch.assert_called()
        midi.channel_aftertouch.assert_not_called()


if __name__ == "__main__":
    unittest.main()
