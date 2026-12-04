"""Linux-runnable tests for F1/F2 octave-double helpers."""

from __future__ import annotations

import unittest

from overlay_model import (
    dual_midi_notes,
    f_dual_can_claim_after_owner_release,
    f_dual_can_open_after_f_key,
    f_dual_claim_allowed,
    f_dual_semitone_offsets,
)


class DualNoteHelperTests(unittest.TestCase):
    def test_offsets_from_f_holds(self) -> None:
        self.assertEqual(f_dual_semitone_offsets(f1_hold=False, f2_hold=False), [])
        self.assertEqual(f_dual_semitone_offsets(f1_hold=True, f2_hold=False), [-12])
        self.assertEqual(f_dual_semitone_offsets(f1_hold=False, f2_hold=True), [12])
        self.assertEqual(
            f_dual_semitone_offsets(f1_hold=True, f2_hold=True), [-12, 12]
        )
        self.assertEqual(
            f_dual_semitone_offsets(
                f1_hold=False, f2_hold=False, f1_sticky=True
            ),
            [-12],
        )

    def test_dual_midi_notes_clamps_and_dedupes(self) -> None:
        self.assertEqual(dual_midi_notes(60, [-12]), (48,))
        self.assertEqual(dual_midi_notes(60, [12]), (72,))
        self.assertEqual(dual_midi_notes(60, [-12, 12]), (48, 72))
        self.assertEqual(dual_midi_notes(5, [-12]), ())
        self.assertEqual(dual_midi_notes(127, [12]), ())
        self.assertEqual(dual_midi_notes(60, [-12, -12]), (48,))


class FDualSlotTests(unittest.TestCase):
    def test_claim_allowed_only_when_open(self) -> None:
        self.assertFalse(
            f_dual_claim_allowed(True, True, True, [-12])
        )
        self.assertFalse(
            f_dual_claim_allowed(False, False, True, [-12])
        )
        self.assertFalse(
            f_dual_claim_allowed(True, False, False, [-12])
        )
        self.assertFalse(f_dual_claim_allowed(True, False, True, []))
        self.assertTrue(f_dual_claim_allowed(True, False, True, [-12]))

    def test_open_after_f_key(self) -> None:
        self.assertTrue(
            f_dual_can_open_after_f_key(has_owner=False, offsets=[-12])
        )
        self.assertFalse(
            f_dual_can_open_after_f_key(has_owner=True, offsets=[-12])
        )
        self.assertFalse(
            f_dual_can_open_after_f_key(has_owner=False, offsets=[])
        )

    def test_claim_after_owner_release(self) -> None:
        self.assertTrue(f_dual_can_claim_after_owner_release([-12]))
        self.assertFalse(f_dual_can_claim_after_owner_release([]))


if __name__ == "__main__":
    unittest.main()
