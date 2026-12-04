"""Overlay labels with scale_fun_keys."""

from __future__ import annotations

import unittest

from overlay_model import VK_ESCAPE, VK_F1, VK_F7, modifier_labels, make_snapshot, note_name


class OverlayScaleFunTests(unittest.TestCase):
    def test_scale_fun_esc_f1_labels(self) -> None:
        snap = make_snapshot(
            scale_fun_keys=True,
            root_note=46,
            scale_tonic_pc=0,
            scale_mode="ionian",
            transpose=0,
        )
        labels = modifier_labels(snap)
        self.assertEqual(labels[VK_ESCAPE], note_name(36))
        self.assertEqual(labels[VK_F1], note_name(38))
        self.assertIn(labels[VK_F7], labels.values())