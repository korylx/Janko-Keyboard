"""Combination checks through the public front door."""

from __future__ import annotations

import unittest

from controller_harness import PlaySession
from keymap import VK_1, VK_A
from key_remaps import VK_RSHIFT


class PlayScenarioTests(unittest.TestCase):
    def tearDown(self) -> None:
        session = getattr(self, "session", None)
        if session is not None:
            session.close()

    def test_default_space_sustain_across_midi_modes(self) -> None:
        # Shipped default is MPE: Space holds the note in software and sends no CC 64.
        mpe = PlaySession(hall=False, mpe=True, dual_channel=False)
        try:
            mpe.press(VK_1)
            note, channel = mpe.midi.notes_on()[0][1], mpe.midi.notes_on()[0][3]
            mpe.press(0x20)
            mpe.release(VK_1)
            self.assertFalse(any(event[0] == "cc" and event[1] == 64 for event in mpe.events()))
            self.assertFalse(any(event[1] == note for event in mpe.midi.notes_off()))
            mpe.release(0x20)
            self.assertIn(("note_off", note, 0, channel), mpe.events())
        finally:
            mpe.close()

        # Single channel sends the note-off and lets CC 64 hold the sounding note.
        single = PlaySession(hall=False, mpe=False, dual_channel=False)
        try:
            single.press(VK_1)
            note = single.midi.notes_on()[0][1]
            single.press(0x20)
            self.assertIn(("cc", 64, 127, 0), single.events())
            single.release(VK_1)
            self.assertIn(("note_off", note, 0, 0), single.events())
            single.release(0x20)
            self.assertIn(("cc", 64, 0, 0), single.events())
        finally:
            single.close()

        # Dual channel holds the released note and sends CC 64 on both row channels.
        dual = PlaySession(hall=False, mpe=False, dual_channel=True)
        try:
            dual.press(VK_1)
            note, channel = dual.midi.notes_on()[0][1], dual.midi.notes_on()[0][3]
            dual.press(0x20)
            dual.release(VK_1)
            self.assertIn(("cc", 64, 127, 0), dual.events())
            self.assertIn(("cc", 64, 127, 1), dual.events())
            self.assertFalse(any(event[1] == note for event in dual.midi.notes_off()))
            dual.release(0x20)
            self.assertIn(("cc", 64, 0, 0), dual.events())
            self.assertIn(("cc", 64, 0, 1), dual.events())
            self.assertIn(("note_off", note, 0, channel), dual.events())
        finally:
            dual.close()

    def test_same_chord_under_single_dual_and_mpe(self) -> None:
        modes = (
            dict(mpe=False, dual_channel=False),
            dict(mpe=False, dual_channel=True),
            dict(mpe=True, dual_channel=False),
        )
        channels = []
        for mode in modes:
            session = PlaySession(hall=False, key_remaps={}, **mode)
            try:
                session.press(VK_1)
                session.press(VK_A)
                ons = session.midi.notes_on()
                self.assertEqual(len(ons), 2)
                channels.append(tuple(event[3] for event in ons))
                self.assertIn(VK_1, session.snapshot().down_vks)
                self.assertIn(VK_A, session.snapshot().down_vks)
            finally:
                session.close()
        single, dual, mpe = channels
        self.assertEqual(single[0], single[1])
        self.assertNotEqual(dual[0], dual[1])
        self.assertNotEqual(mpe[0], mpe[1])

    def test_dual_channel_sustain_holds_until_the_row_pedal_lifts(self) -> None:
        self.session = PlaySession(
            hall=False,
            mpe=False,
            dual_channel=True,
            key_remaps={"121": {"action": "sustain", "target_rows": "both", "sustain_mode": "binary"}},
        )
        self.session.press(VK_1)
        self.session.press(VK_A)
        notes = {event[1] for event in self.session.midi.notes_on()}
        self.session.press(121)
        self.session.release(VK_1)
        self.session.release(VK_A)
        self.assertFalse(any(event[1] in notes for event in self.session.midi.notes_off()))
        self.session.release(121)
        self.assertEqual({event[1] for event in self.session.midi.notes_off()}, notes)

    def test_live_mode_change_while_held_stops_the_note(self) -> None:
        self.session = PlaySession(hall=False, mpe=True, key_remaps={})
        self.session.press(VK_1)
        note = self.session.midi.notes_on()[0][1]
        self.session.controller.set_dual_channel(True)
        stopped = any(event[1] == note for event in self.session.midi.notes_off())
        self.assertTrue(stopped or ("panic",) in self.session.events())
        self.session.midi.clear()
        self.session.release(VK_1)
        self.session.press(VK_1)
        self.assertEqual(len(self.session.midi.notes_on()), 1)

    def test_transpose_while_held_does_not_leave_the_old_note_stuck(self) -> None:
        self.session = PlaySession(hall=False, mpe=False, key_remaps={})
        self.session.press(VK_1)
        note = self.session.midi.notes_on()[0][1]
        self.session.controller.set_transpose(2)
        self.session.release(VK_1)
        self.assertTrue(any(event[1] == note for event in self.session.midi.notes_off()))
        self.session.midi.clear()
        self.session.press(VK_1)
        self.assertEqual(self.session.midi.notes_on()[0][1], note + 2)

    def test_hall_fallback_starts_the_note_from_the_key_press(self) -> None:
        self.session = PlaySession(
            hall=True,
            raw_note_on=False,
            mpe=True,
            key_remaps={},
        )
        self.session.press(VK_1)
        self.assertEqual(len(self.session.midi.notes_on()), 1)
        self.session.release(VK_1)
        self.assertEqual(len(self.session.midi.notes_off()), 1)

    def test_janko_layout_plays_the_same_physical_key(self) -> None:
        self.session = PlaySession(hall=False, mpe=False, key_remaps={}, layout="janko")
        self.session.press(VK_1)
        self.assertEqual(len(self.session.midi.notes_on()), 1)
        self.assertIn(VK_1, self.session.snapshot().down_vks)
        self.session.release(VK_1)
        self.assertEqual(len(self.session.midi.notes_off()), 1)

    def test_default_chord_slide_key_is_not_a_note(self) -> None:
        self.session = PlaySession(hall=False, mpe=True)
        self.session.press(VK_RSHIFT)
        self.assertEqual(self.session.midi.notes_on(), [])
        self.session.release(VK_RSHIFT)


if __name__ == "__main__":
    unittest.main()
