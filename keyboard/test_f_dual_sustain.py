"""Tests for F-dual sustain bookkeeping helpers (Linux-runnable)."""

from __future__ import annotations

import unittest

from overlay_model import f_dual_can_claim_after_owner_release, f_dual_claim_allowed, f_dual_semitone_offsets


def space_sustain_latch_fall(prev_engaged: bool, engaged: bool) -> bool:
    """True when sustain transitions active → inactive (HE CC 0 or Space up)."""
    return prev_engaged and not engaged


class SpaceSustainLatchTests(unittest.TestCase):
    def test_latch_fall_only_on_release(self) -> None:
        self.assertTrue(space_sustain_latch_fall(True, False))
        self.assertFalse(space_sustain_latch_fall(False, False))
        self.assertFalse(space_sustain_latch_fall(False, True))
        self.assertFalse(space_sustain_latch_fall(True, True))


class FDualStickyOffsetTests(unittest.TestCase):
    def test_sticky_counts_as_f1_hold(self) -> None:
        self.assertEqual(
            f_dual_semitone_offsets(f1_hold=False, f2_hold=False, f1_sticky=True),
            [-12],
        )

    def test_claim_after_flush_with_sticky_offsets(self) -> None:
        offsets = f_dual_semitone_offsets(
            f1_hold=False, f2_hold=False, f1_sticky=True
        )
        self.assertTrue(f_dual_can_claim_after_owner_release(offsets))
        self.assertTrue(f_dual_claim_allowed(True, False, True, offsets))


if __name__ == "__main__":
    unittest.main()