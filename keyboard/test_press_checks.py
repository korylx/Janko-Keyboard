"""Press checks through the public front door. Keep these assertions stable."""

from __future__ import annotations

import unittest

from controller_harness import PlaySession
from keymap import VK_1, VK_2, VK_A
from key_remaps import VK_LEFT, VK_RSHIFT
from settings_reset import apply_first_launch_defaults


class PressCheckTests(unittest.TestCase):
    def tearDown(self) -> None:
        session = getattr(self, "session", None)
        if session is not None:
            session.close()

    def test_normal_press_and_release_sends_note_on_and_off(self) -> None:
        self.session = PlaySession(hall=False, mpe=True, key_remaps={})
        self.session.press(VK_1)
        ons = self.session.midi.notes_on()
        self.assertEqual(len(ons), 1)
        note = ons[0][1]
        self.session.release(VK_1)
        offs = self.session.midi.notes_off()
        self.assertEqual(offs[-1][1], note)

    def test_hall_key_down_waits_for_analog_poll(self) -> None:
        self.session = PlaySession(hall=True, raw_note_on=True, mpe=True, key_remaps={})
        self.session.poll_hall()
        self.session.press(VK_1)
        self.assertEqual(self.session.midi.notes_on(), [])
        self.session.hall_raw(VK_1, 200)
        self.session.poll_hall()
        ons = self.session.midi.notes_on()
        self.assertEqual(len(ons), 1)
        note = ons[0][1]
        self.session.hall_raw(VK_1, 12)
        self.session.release(VK_1)
        self.assertEqual(self.session.midi.notes_off()[-1][1], note)

    def test_chord_slide_press_holds_released_chord(self) -> None:
        self.session = PlaySession(
            hall=False,
            mpe=True,
            key_remaps={str(VK_RSHIFT): {"action": "chord_slide"}},
        )
        self.session.press(VK_1)
        self.session.press(VK_2)
        self.assertEqual(len(self.session.midi.notes_on()), 2)
        self.session.press(VK_RSHIFT)
        self.session.release(VK_1)
        self.session.release(VK_2)
        self.assertEqual(self.session.midi.notes_off(), [])
        self.session.midi.clear()
        self.session.press(VK_A)
        self.assertEqual(self.session.midi.notes_on(), [])

    def test_legato_glide_press_reuses_the_sounding_note(self) -> None:
        self.session = PlaySession(
            hall=False,
            mpe=True,
            key_remaps={str(VK_LEFT): {"action": "legato_glide"}},
        )
        self.session.press(VK_1)
        self.assertEqual(len(self.session.midi.notes_on()), 1)
        self.session.press(VK_LEFT)
        self.session.release(VK_1)
        self.assertEqual(self.session.midi.notes_off(), [])
        self.session.press(VK_2)
        self.assertEqual(len(self.session.midi.notes_on()), 1)

    def test_default_remap_press_still_plays_a_note_key(self) -> None:
        self.session = PlaySession(hall=False, mpe=True)
        self.session.press(VK_1)
        self.assertEqual(len(self.session.midi.notes_on()), 1)
        self.assertIn(VK_1, self.session.snapshot().down_vks)
        self.session.release(VK_1)
        self.assertEqual(len(self.session.midi.notes_off()), 1)

    def test_disarm_while_note_held_sends_note_off(self) -> None:
        self.session = PlaySession(hall=False, mpe=True, key_remaps={})
        self.session.press(VK_1)
        note = self.session.midi.notes_on()[0][1]
        self.session.controller.set_armed(False)
        self.assertFalse(self.session.snapshot().armed)
        stopped = any(event[1] == note for event in self.session.midi.notes_off())
        self.assertTrue(stopped or ("panic",) in self.session.events())

    def test_first_launch_applies_hall_and_non_hall_presets(self) -> None:
        hall = PlaySession(hall=True, mpe=False, key_remaps={})
        plain = PlaySession(hall=False, mpe=False, key_remaps={})
        try:
            apply_first_launch_defaults(hall.controller, hall_hardware_ready=True)
            apply_first_launch_defaults(plain.controller, hall_hardware_ready=False)
            hall.midi.clear()
            plain.midi.clear()
            hall.poll_hall()
            hall.press(VK_1)
            self.assertEqual(hall.midi.notes_on(), [])
            hall.hall_raw(VK_1, 200)
            hall.poll_hall()
            plain.press(VK_1)
            self.assertEqual(len(hall.midi.notes_on()), 1)
            self.assertEqual(len(plain.midi.notes_on()), 1)
            # Hall preset: Right Shift is legato glide. Non-Hall preset: Left is legato glide.
            hall.hall_raw(VK_1, 12)
            hall.release(VK_1)
            hall.midi.clear()
            hall.poll_hall()
            hall.press(VK_1)
            hall.hall_raw(VK_1, 200)
            hall.poll_hall()
            hall.hall_raw(VK_RSHIFT, 200)
            hall.poll_hall()
            hall.hall_raw(VK_1, 12)
            hall.release(VK_1)
            self.assertEqual(hall.midi.notes_off(), [])
            plain.release(VK_1)
            plain.midi.clear()
            plain.press(VK_1)
            plain.press(VK_LEFT)
            plain.release(VK_1)
            self.assertEqual(plain.midi.notes_off(), [])
        finally:
            hall.close()
            plain.close()


if __name__ == "__main__":
    unittest.main()
