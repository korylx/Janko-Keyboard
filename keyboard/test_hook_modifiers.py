"""Unit tests for modifier key-up mapping (no Windows hook required)."""

from __future__ import annotations

import unittest
from unittest.mock import MagicMock, patch

from keymap import VK_A
from hook import (
    LLKHF_EXTENDED,
    VK_CONTROL,
    VK_LCONTROL,
    VK_LMENU,
    VK_LSHIFT,
    VK_MENU,
    VK_RCONTROL,
    VK_RMENU,
    VK_RSHIFT,
    VK_SHIFT,
    canonical_modifier_vk,
    modifier_event_vks,
)


def _minimal_controller():
    proc = MagicMock()
    with (
        patch("hook.user32", MagicMock()),
        patch("hook.LowLevelKeyboardProc", proc),
        patch("hook.LowLevelMouseProc", proc),
    ):
        from hook import KeyboardController

        return KeyboardController(
            MagicMock(),
            root_note=48,
            velocities={"default": 80},
            layout="extended_janko",
            hall_effect={"enabled": False},
        )


class StartArmedTests(unittest.TestCase):
    def test_start_armed_true(self) -> None:
        proc = MagicMock()
        with (
            patch("hook.user32", MagicMock()),
            patch("hook.kernel32", MagicMock()),
            patch("hook.LowLevelKeyboardProc", proc),
            patch("hook.LowLevelMouseProc", proc),
        ):
            from hook import KeyboardController

            ctl = KeyboardController(
                MagicMock(),
                root_note=48,
                velocities={"default": 80},
                layout="extended_janko",
                hall_effect={"enabled": False},
                key_remaps={},
                start_armed=True,
            )
            self.assertTrue(ctl.enabled)

    def test_start_armed_false(self) -> None:
        proc = MagicMock()
        with (
            patch("hook.user32", MagicMock()),
            patch("hook.kernel32", MagicMock()),
            patch("hook.LowLevelKeyboardProc", proc),
            patch("hook.LowLevelMouseProc", proc),
        ):
            from hook import KeyboardController

            ctl = KeyboardController(
                MagicMock(),
                root_note=48,
                velocities={"default": 80},
                layout="extended_janko",
                hall_effect={"enabled": False},
                key_remaps={},
                start_armed=False,
            )
            self.assertFalse(ctl.enabled)


class ArmChordModifierTests(unittest.TestCase):
    def test_disarmed_toggle_chord_uses_hook_tracked_modifiers_only(self) -> None:
        """Do not use GetAsyncKeyState — unreliable when Tk owns foreground (first arm bug)."""
        proc = MagicMock()
        mock_user32 = MagicMock()
        mock_user32.GetAsyncKeyState.return_value = 0
        with (
            patch("hook.user32", mock_user32),
            patch("hook.kernel32", MagicMock()),
            patch("hook.LowLevelKeyboardProc", proc),
            patch("hook.LowLevelMouseProc", proc),
        ):
            from hook import KeyboardController

            ctl = KeyboardController(
                MagicMock(),
                root_note=48,
                velocities={"default": 80},
                layout="extended_janko",
                hall_effect={"enabled": False},
                key_remaps={},
            )
            ctl.enabled = False
            ctl._tgl_lctrl = True
            ctl._tgl_lshift = True
            self.assertTrue(ctl._toggle_chord_modifiers_down())
            self.assertTrue(ctl._handle_arm_chord_key(VK_A, 0, False, 0))
            self.assertTrue(ctl.enabled)
            ctl.enabled = False
            ctl._swallow_arm_vk_up = False
            ctl._last_toggle = 0.0
            mock_user32.GetKeyState.side_effect = lambda vk: (
                0x8000
                if vk in (VK_LCONTROL, VK_CONTROL, VK_LSHIFT, VK_SHIFT)
                else 0
            )
            ctl._tgl_lctrl = False
            ctl._tgl_lshift = False
            self.assertTrue(ctl._toggle_chord_modifiers_down())
            self.assertTrue(ctl._handle_arm_chord_key(VK_A, 0, False, 0))
            self.assertTrue(ctl.enabled)

    def test_toggle_chord_uses_getkeyboardstate_when_hook_and_getkeystate_miss(self) -> None:
        proc = MagicMock()
        mock_user32 = MagicMock()
        mock_user32.GetAsyncKeyState.return_value = 0
        mock_user32.GetKeyState.return_value = 0

        def fake_keyboard_state(buf) -> int:
            state = ctypes.cast(buf, ctypes.POINTER(ctypes.c_ubyte * 256)).contents
            state[VK_LCONTROL] = 0x80
            state[VK_LSHIFT] = 0x80
            return 1

        import ctypes

        mock_user32.GetKeyboardState.side_effect = fake_keyboard_state
        with (
            patch("hook.user32", mock_user32),
            patch("hook.kernel32", MagicMock()),
            patch("hook.LowLevelKeyboardProc", proc),
            patch("hook.LowLevelMouseProc", proc),
        ):
            from hook import KeyboardController

            ctl = KeyboardController(
                MagicMock(),
                root_note=48,
                velocities={"default": 80},
                layout="extended_janko",
                hall_effect={"enabled": False},
                key_remaps={},
            )
            ctl.enabled = True
            self.assertTrue(ctl._toggle_chord_modifiers_down())
            self.assertTrue(ctl._handle_arm_chord_key(VK_A, 0, False, 0))
            self.assertFalse(ctl.enabled)


class ReconcileSwallowedAltTests(unittest.TestCase):
    def test_reconcile_does_not_clear_swallowed_lalt_when_os_says_up(self) -> None:
        proc = MagicMock()
        mock_user32 = MagicMock()
        mock_user32.GetKeyboardState.return_value = 1
        with (
            patch("hook.user32", mock_user32),
            patch("hook.kernel32", MagicMock()),
            patch("hook.LowLevelKeyboardProc", proc),
            patch("hook.LowLevelMouseProc", proc),
        ):
            from hook import KeyboardController

            ctl = KeyboardController(
                MagicMock(),
                root_note=48,
                velocities={"default": 80},
                layout="extended_janko",
                hall_effect={"enabled": False},
                key_remaps={},
            )
            ctl.enabled = True
            ctl._lalt = True
            ctl._swallow_lalt = True
            ctl._reconcile_modifier_hold_from_keyboard()
            self.assertTrue(ctl._lalt)
            ctl._swallow_lalt = False
            ctl._reconcile_modifier_hold_from_keyboard()
            self.assertFalse(ctl._lalt)


class IngestDedupeTests(unittest.TestCase):
    def test_left_alt_generic_down_left_vk_up_clears_hold(self) -> None:
        proc = MagicMock()
        with (
            patch("hook.user32", MagicMock()),
            patch("hook.kernel32", MagicMock()),
            patch("hook.LowLevelKeyboardProc", proc),
            patch("hook.LowLevelMouseProc", proc),
        ):
            from hook import KeyboardController

            ctl = KeyboardController(
                MagicMock(),
                root_note=48,
                velocities={"default": 80},
                layout="extended_janko",
                hall_effect={"enabled": False},
                key_remaps={},
            )
            ctl.enabled = True
            ctl._ingest_key(VK_MENU, 0, False, 0)
            self.assertTrue(ctl._lalt)
            ctl._ingest_key(VK_LMENU, 0, True, 0)
            self.assertFalse(ctl._lalt)

    def test_left_alt_misflagged_extended_up_clears_left_hold(self) -> None:
        proc = MagicMock()
        with (
            patch("hook.user32", MagicMock()),
            patch("hook.kernel32", MagicMock()),
            patch("hook.LowLevelKeyboardProc", proc),
            patch("hook.LowLevelMouseProc", proc),
        ):
            from hook import KeyboardController, LLKHF_EXTENDED

            ctl = KeyboardController(
                MagicMock(),
                root_note=48,
                velocities={"default": 80},
                layout="extended_janko",
                hall_effect={"enabled": False},
                key_remaps={},
            )
            ctl.enabled = True
            ctl._ingest_key(VK_LMENU, 0, False, 0)
            self.assertTrue(ctl._lalt)
            ctl._ingest_key(VK_MENU, LLKHF_EXTENDED, True, 0)
            self.assertFalse(ctl._lalt)
            self.assertFalse(ctl._ralt)

    def test_left_alt_duplicate_down_from_hook_and_raw_is_one_press(self) -> None:
        proc = MagicMock()
        with (
            patch("hook.user32", MagicMock()),
            patch("hook.kernel32", MagicMock()),
            patch("hook.LowLevelKeyboardProc", proc),
            patch("hook.LowLevelMouseProc", proc),
        ):
            from hook import KeyboardController

            ctl = KeyboardController(
                MagicMock(),
                root_note=48,
                velocities={"default": 80},
                layout="extended_janko",
                hall_effect={"enabled": False},
                key_remaps={},
            )
            ctl.enabled = True
            ctl._ingest_key(VK_MENU, 0, False, 0)
            ctl._ingest_key(VK_LMENU, 0, False, 0)
            self.assertTrue(ctl._lalt)
            ctl._ingest_key(VK_MENU, 0, True, 0)
            self.assertFalse(ctl._lalt)


class CanonicalModifierVkTests(unittest.TestCase):
    def test_generic_shift_is_left_without_extended(self) -> None:
        self.assertEqual(canonical_modifier_vk(VK_SHIFT, 0), VK_LSHIFT)

    def test_generic_shift_is_right_with_extended(self) -> None:
        self.assertEqual(canonical_modifier_vk(VK_SHIFT, LLKHF_EXTENDED), VK_RSHIFT)

    def test_generic_ctrl_sides(self) -> None:
        self.assertEqual(canonical_modifier_vk(VK_CONTROL, 0), VK_LCONTROL)
        self.assertEqual(canonical_modifier_vk(VK_CONTROL, LLKHF_EXTENDED), VK_RCONTROL)

    def test_left_shift_unchanged(self) -> None:
        self.assertEqual(canonical_modifier_vk(VK_LSHIFT, 0), VK_LSHIFT)


class ModifierEventVksTests(unittest.TestCase):
    def test_left_shift_down_stays_left(self) -> None:
        self.assertEqual(
            modifier_event_vks(VK_LSHIFT, 0, False, False, False),
            (VK_LSHIFT,),
        )

    def test_generic_shift_up_releases_held_left(self) -> None:
        self.assertEqual(
            modifier_event_vks(VK_SHIFT, 0, True, True, False),
            (VK_LSHIFT,),
        )

    def test_generic_shift_up_releases_held_right_if_that_was_down(self) -> None:
        self.assertEqual(
            modifier_event_vks(VK_SHIFT, 0, True, False, True),
            (VK_RSHIFT,),
        )

    def test_generic_shift_up_releases_both_if_both_were_down(self) -> None:
        self.assertEqual(
            modifier_event_vks(VK_SHIFT, 0, True, True, True),
            (VK_LSHIFT, VK_RSHIFT),
        )

    def test_generic_shift_up_with_none_held_defaults_left(self) -> None:
        self.assertEqual(
            modifier_event_vks(VK_SHIFT, 0, True, False, False),
            (VK_LSHIFT,),
        )

    def test_extended_generic_up_is_right(self) -> None:
        self.assertEqual(
            modifier_event_vks(VK_SHIFT, LLKHF_EXTENDED, True, True, True),
            (VK_RSHIFT,),
        )

    def test_generic_ctrl_up_releases_left(self) -> None:
        self.assertEqual(
            modifier_event_vks(VK_CONTROL, 0, True, True, False),
            (VK_LCONTROL,),
        )

    def test_menu_extended_up_with_left_held_is_left_not_ralt(self) -> None:
        """SYSKEYUP for LAlt uses VK_MENU|E0; no physical RAlt on many keyboards."""
        self.assertEqual(
            modifier_event_vks(VK_MENU, LLKHF_EXTENDED, True, True, False),
            (VK_LMENU,),
        )
        self.assertEqual(
            modifier_event_vks(VK_MENU, LLKHF_EXTENDED, True, False, True),
            (VK_RMENU,),
        )


if __name__ == "__main__":
    unittest.main()
