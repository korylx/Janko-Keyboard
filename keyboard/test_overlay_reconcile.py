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

from hook import VK_DELETE, VK_ESCAPE, VK_SPACE, _OVERLAY_HALL_VKS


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
            ctl = KeyboardController(
                midi,
                root_note=48,
                velocities={"default": 80},
                layout="extended_janko",
                hall_effect={"enabled": False},
                del_cc={"enabled": True, "cc": 11},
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
        self.assertIn(VK_DELETE, _OVERLAY_HALL_VKS)

    def test_space_highlight_hidden_when_cc_zero_and_not_physical(self) -> None:
        ctl = self._minimal_controller()
        space = ctl._hall_cc_for_vk(VK_SPACE)
        assert space is not None
        space.down = True
        space.last_value = 0
        with patch.object(ctl, "_vk_physical_down", return_value=False):
            snap = ctl.overlay_snapshot()
        self.assertNotIn(VK_SPACE, snap.down_vks)
