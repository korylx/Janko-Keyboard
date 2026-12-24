"""Unit tests for capo-style transpose and manual tonic selection."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from keymap import VK_1, VK_2
from overlay_model import key_labels, scale_overlay_fills
from scale_rgb import OVERLAY_TONIC, build_scale_rgb_blob


def _make_controller(*, root_note: int = 46, scale_light: dict | None = None):
    proc = MagicMock()
    with (
        patch("hook.user32", MagicMock()),
        patch("hook.LowLevelKeyboardProc", proc),
        patch("hook.LowLevelMouseProc", proc),
    ):
        from hook import KeyboardController

        return KeyboardController(
            MagicMock(),
            root_note=root_note,
            velocities={"default": 80},
            layout="extended_janko",
            hall_effect={"enabled": False},
            scale_light=scale_light,
        )


class CapoTransposeAndTonicTests(unittest.TestCase):
    def test_manual_tonic_change_moves_tonic_without_transposing(self) -> None:
        ctl = _make_controller(
            root_note=46,
            scale_light={"enabled": True, "mode": "ionian", "tonic": "C"},
        )
        ctl.set_scale_tonic_pc(2)  # D
        snap = ctl.overlay_snapshot()
        self.assertEqual(snap.scale_tonic_pc, 2)
        self.assertEqual(snap.transpose, 0)
        fills = scale_overlay_fills(snap)
        self.assertEqual(fills[VK_2], OVERLAY_TONIC)
        self.assertNotEqual(fills[VK_1], OVERLAY_TONIC)
        self.assertEqual(key_labels(snap)[VK_1][1], "C2")

    def test_transpose_moves_pitch_and_tonic_together_keeping_key_1_cyan(self) -> None:
        ctl = _make_controller(
            root_note=46,
            scale_light={"enabled": True, "mode": "ionian", "tonic": "C"},
        )
        snap_c = ctl.overlay_snapshot()
        fills_c = scale_overlay_fills(snap_c)
        blob_c = bytes(
            build_scale_rgb_blob(
                layout="extended_janko",
                root_note=snap_c.root_note,
                tonic_pc=snap_c.scale_tonic_pc,
                mode=snap_c.scale_mode,
                transpose=snap_c.transpose,
            )
        )
        self.assertEqual(fills_c[VK_1], OVERLAY_TONIC)
        self.assertEqual(key_labels(snap_c)[VK_1][1], "C2")

        ctl.set_transpose(2)  # C + 2 -> D on the exact same physical key
        snap_d = ctl.overlay_snapshot()
        self.assertEqual(snap_d.scale_tonic_pc, 2)
        self.assertEqual(snap_d.transpose, 2)
        self.assertEqual(key_labels(snap_d)[VK_1][1], "D2")
        self.assertEqual(scale_overlay_fills(snap_d), fills_c)
        blob_d = bytes(
            build_scale_rgb_blob(
                layout="extended_janko",
                root_note=snap_d.root_note,
                tonic_pc=snap_d.scale_tonic_pc,
                mode=snap_d.scale_mode,
                transpose=snap_d.transpose,
            )
        )
        self.assertEqual(blob_d, blob_c)

        ctl.nudge_transpose(-3)  # D - 3 -> B (-1) on the exact same physical key
        snap_b = ctl.overlay_snapshot()
        self.assertEqual(snap_b.scale_tonic_pc, 11)
        self.assertEqual(snap_b.transpose, -1)
        self.assertEqual(key_labels(snap_b)[VK_1][1], "B1")
        self.assertEqual(scale_overlay_fills(snap_b), fills_c)

    def test_transpose_persists_both_transpose_and_tonic(self) -> None:
        cfg: dict = {"scale_light": {"enabled": True, "mode": "ionian", "tonic": "C"}}
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "config.json"
            ctl = _make_controller(root_note=46, scale_light=cfg["scale_light"])
            ctl.bind_config_storage(cfg, path)
            ctl.set_transpose(2)
            loaded = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(loaded["transpose"], 2)
            self.assertEqual(loaded["scale_light"]["tonic"], "D")


if __name__ == "__main__":
    unittest.main()
