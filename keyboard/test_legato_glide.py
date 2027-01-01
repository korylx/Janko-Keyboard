"""Tests for Legato Glide (legato_glide) MPE mode."""

from __future__ import annotations

import time
import unittest
from unittest.mock import MagicMock, patch

from key_remaps import VK_RSHIFT, KeyRemap, key_remap_to_dict, parse_key_remap, remap_short_label
from mpe_chord_slide import (
    ActiveGlide,
    WaitingGlideVoice,
    highest_sounding_pitch,
    pick_closest_waiting_voice,
    semitones_to_pb,
)


def _make_controller(
    *,
    hall_ready: bool = False,
    chord_slide_ms: int = 200,
):
    proc = MagicMock()
    analog = MagicMock()
    analog.ready = hall_ready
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
            mpe=True,
            chord_slide_ms=chord_slide_ms,
            chord_slide_smooth_ms=0,
            mpe_pb_range=48.0,
            hall_analog=analog if hall_ready else None,
            hall_effect={
                "enabled": hall_ready,
                "rest_raw": 12,
                "release_raw": 20,
                "actuation_raw": 80,
                "raw_note_on": hall_ready,
            },
            aftertouch={"enabled": False},
            key_remaps={str(VK_RSHIFT): {"action": "legato_glide"}},
        )
        return ctl, midi, raw_by_vk


class LegatoGlideUnitTests(unittest.TestCase):
    def test_remap_roundtrip_and_label(self) -> None:
        r = parse_key_remap({"action": "legato_glide"})
        self.assertEqual(r, KeyRemap(action="legato_glide"))
        self.assertEqual(key_remap_to_dict(r), {"action": "legato_glide"})
        self.assertEqual(remap_short_label(r), "Glide")

    def test_helpers(self) -> None:
        g = ActiveGlide(
            target_key=(0, 0x32),
            alloc_key=(0, 0x32),
            sounding_note=48,
            channel=1,
            start_bend_st=0.0,
            end_bend_st=4.0,
            t0=10.0,
            duration_s=0.2,
        )
        self.assertEqual(g.bend_at(10.0), (0.0, 0.0))
        t_mid, b_mid = g.bend_at(10.1)
        self.assertAlmostEqual(t_mid, 0.5)
        self.assertAlmostEqual(b_mid, 2.0)
        self.assertEqual(g.bend_at(10.5), (1.0, 4.0))

        waiting = [
            WaitingGlideVoice(alloc_key=(-2001, 0x31), sounding_note=48, channel=1, bend_st=0.0),
            WaitingGlideVoice(alloc_key=(-2002, 0x35), sounding_note=55, channel=2, bend_st=1.0),
        ]
        # 56 effective vs 48 effective: target 54 (F#3) is closer to 56.
        self.assertEqual(pick_closest_waiting_voice(waiting, 54), 1)
        self.assertIsNone(pick_closest_waiting_voice([], 54))
        self.assertEqual(highest_sounding_pitch([48.0, 56.0, 52.0]), 56.0)
        self.assertIsNone(highest_sounding_pitch([]))


class LegatoGlideControllerTests(unittest.TestCase):
    def test_chained_glides_without_lifting_glide_key(self) -> None:
        ctl, midi, _ = _make_controller(chord_slide_ms=200)
        ctl._active = True
        with patch.object(ctl, "_ensure_glide_timer"):
            # Press key 0x31 ('1') -> C3 (48)
            n1 = 48
            ctl._emit_new_note_on(0x31, 0, n1, 80)
            self.assertEqual(midi.note_on.call_count, 1)

            # Hold Legato Glide down
            ctl._handle_legato_glide_binary(VK_RSHIFT, False)
            self.assertTrue(ctl._legato_glide_down)

            # Release 0x31 -> moves to waiting without note_off
            ctl._release_note_key(0x31, 0)
            self.assertEqual(midi.note_off.call_count, 0)
            self.assertEqual(len(ctl._glide_waiting), 1)

            # Press 0x32 ('2') -> glides waiting voice to n2 with NO new note_on
            n2 = 50
            ctl._emit_new_note_on(0x32, 0, n2, 80)
            self.assertEqual(midi.note_on.call_count, 1)
            self.assertEqual(len(ctl._glide_waiting), 0)
            self.assertEqual(len(ctl._active_glides), 1)

            # Complete first glide
            t_done = ctl._active_glides[0].t0 + 0.3
            still = ctl._step_active_glides(t_done)
            self.assertFalse(still)
            self.assertIn((0, 0x32), ctl._held_notes)
            midi.pitch_bend.assert_any_call(semitones_to_pb(float(n2 - n1), 48.0), 1)

            # Chain second glide without lifting Glide key: release 0x32 -> press 0x33
            ctl._release_note_key(0x32, 0)
            self.assertEqual(midi.note_off.call_count, 0)
            n3 = 52
            ctl._emit_new_note_on(0x33, 0, n3, 80)
            self.assertEqual(midi.note_on.call_count, 1)
            t_done2 = ctl._active_glides[0].t0 + 0.3
            ctl._step_active_glides(t_done2)
            midi.pitch_bend.assert_any_call(semitones_to_pb(float(n3 - n1), 48.0), 1)

    def test_branch_from_highest_held_note(self) -> None:
        ctl, midi, _ = _make_controller(chord_slide_ms=200)
        ctl._active = True
        with patch.object(ctl, "_ensure_glide_timer"):
            n_low = 48
            n_high = 55
            n_branch = 60

            ctl._emit_new_note_on(0x31, 0, n_low, 80)
            ctl._emit_new_note_on(0x35, 0, n_high, 80)
            ctl._handle_legato_glide_binary(VK_RSHIFT, False)

            # No waiting voices -> queued for 100ms grace period before branching
            ctl._emit_new_note_on(0x37, 0, n_branch, 80)
            self.assertEqual(midi.note_on.call_count, 2)
            self.assertEqual(len(ctl._glide_pending), 1)
            # After grace period expires while n_low/n_high are still held -> branches
            ctl._step_active_glides(ctl._glide_pending[0].deadline + 0.001)
            self.assertEqual(midi.note_on.call_count, 3)
            self.assertEqual(len(ctl._active_glides), 1)
            g = ctl._active_glides[0]
            self.assertAlmostEqual(g.start_bend_st, float(n_high - n_branch))
            self.assertAlmostEqual(g.end_bend_st, 0.0)
            # Pre-bent before note_on
            midi.pitch_bend.assert_any_call(
                semitones_to_pb(float(n_high - n_branch), 48.0), g.channel
            )

    def test_overlap_within_grace_period_glides_without_branching(self) -> None:
        ctl, midi, _ = _make_controller(chord_slide_ms=200)
        ctl._active = True
        with patch.object(ctl, "_ensure_glide_timer"):
            ctl._emit_new_note_on(0x31, 0, 48, 80)
            ctl._handle_legato_glide_binary(VK_RSHIFT, False)
            # Press 0x37 BEFORE releasing 0x31 (legato overlap)
            ctl._emit_new_note_on(0x37, 0, 55, 80)
            self.assertEqual(midi.note_on.call_count, 1)
            self.assertEqual(len(ctl._glide_pending), 1)
            # Release 0x31 within the 50ms grace period -> reuses 0x31's voice, no branch!
            ctl._release_note_key(0x31, 0)
            self.assertEqual(midi.note_on.call_count, 1)
            self.assertEqual(len(ctl._glide_pending), 0)
            self.assertEqual(len(ctl._glide_waiting), 0)
            self.assertEqual(len(ctl._active_glides), 1)
            self.assertEqual(ctl._active_glides[0].target_key, (0, 0x37))

    def test_legato_glide_grace_ms_setting(self) -> None:
        ctl, _midi, _ = _make_controller()
        self.assertEqual(ctl.overlay_snapshot().settings_legato_glide_grace_ms, 100)
        ctl.set_legato_glide_grace_ms(160)
        self.assertEqual(ctl.overlay_snapshot().settings_legato_glide_grace_ms, 160)
        self.assertAlmostEqual(ctl._glide_overlap_grace_s, 0.16)

    def test_release_glide_converges_waiting_into_held_and_silences_when_empty(self) -> None:
        ctl, midi, _ = _make_controller(chord_slide_ms=200)
        ctl._active = True
        with patch.object(ctl, "_ensure_glide_timer"):
            n1 = 48
            n2 = 52
            ctl._emit_new_note_on(0x31, 0, n1, 80)
            ctl._emit_new_note_on(0x33, 0, n2, 80)
            ctl._handle_legato_glide_binary(VK_RSHIFT, False)
            # Release 0x31 -> waiting; keep 0x33 held
            ctl._release_note_key(0x31, 0)
            self.assertEqual(len(ctl._glide_waiting), 1)

            # Release Legato Glide -> waiting voice converges into held 0x33
            ctl._handle_legato_glide_binary(VK_RSHIFT, True)
            self.assertFalse(ctl._legato_glide_down)
            self.assertEqual(len(ctl._glide_waiting), 0)
            self.assertEqual(len(ctl._active_glides), 1)
            self.assertTrue(ctl._active_glides[0].is_converged)

            t_done = ctl._active_glides[0].t0 + 0.3
            ctl._step_active_glides(t_done)
            self.assertIn((0, 0x33), ctl._converged_voices)

            # Releasing 0x33 releases both its voice and the converged voice
            ctl._release_note_key(0x33, 0)
            self.assertEqual(midi.note_off.call_count, 2)
            midi.note_off.assert_any_call(n2, channel=2)
            midi.note_off.assert_any_call(n1, channel=1)

            # Now test releasing Glide when NO keys are held -> silences waiting immediately
            ctl._emit_new_note_on(0x31, 0, n1, 80)
            ctl._handle_legato_glide_binary(VK_RSHIFT, False)
            ctl._release_note_key(0x31, 0)
            self.assertEqual(len(ctl._glide_waiting), 1)
            before_off = midi.note_off.call_count
            ctl._handle_legato_glide_binary(VK_RSHIFT, True)
            self.assertEqual(midi.note_off.call_count, before_off + 1)
            self.assertEqual(len(ctl._glide_waiting), 0)

    def test_he_actuation_and_release_hysteresis(self) -> None:
        ctl, midi, raw_by_vk = _make_controller(hall_ready=True, chord_slide_ms=200)
        ctl._active = True
        raw_by_vk[VK_RSHIFT] = 85  # >= actuation_raw (80)
        ctl._poll_legato_glide_he()
        self.assertTrue(ctl._legato_glide_down)

        # Between release_raw (20) and actuation_raw (80): stays down
        raw_by_vk[VK_RSHIFT] = 40
        ctl._poll_legato_glide_he()
        self.assertTrue(ctl._legato_glide_down)

        # Below release_raw (20): releases
        raw_by_vk[VK_RSHIFT] = 15
        ctl._poll_legato_glide_he()
        self.assertFalse(ctl._legato_glide_down)

    def test_retrigger_sustained_key_sends_note_off_and_note_on(self) -> None:
        ctl, midi, _raw = _make_controller(hall_ready=False)
        ctl._active = True
        key = (0, 0x31)
        ctl._emit_new_note_on(0x31, 0, 48, 70)
        self.assertEqual(midi.note_on.call_count, 1)

        # Simulate sustain holding note 48
        ctl._held_notes.pop(key)
        ctl._sustained[key] = 48

        # Retriggering 0x31 while sustained must send note_off + new note_on
        self.assertTrue(ctl._reattack_sustained(0x31, 0))
        midi.note_off.assert_called_once_with(48, channel=1)
        self.assertEqual(midi.note_on.call_count, 2)
        self.assertEqual(ctl._held_notes[key], 48)
        self.assertNotIn(key, ctl._sustained)

    def test_retrigger_sustained_key_uses_current_transpose(self) -> None:
        ctl, midi, _raw = _make_controller(hall_ready=False)
        ctl._active = True
        vk = 0x31
        key = (0, vk)
        original = ctl._natural_note(vk, 0)
        self.assertIsNotNone(original)
        ctl._emit_new_note_on(vk, 0, original, 70)
        ctl._held_notes.pop(key)
        ctl._sustained[key] = original

        ctl.set_transpose(ctl._transpose + 3)
        expected = ctl._natural_note(vk, 0)
        self.assertNotEqual(expected, original)
        self.assertTrue(ctl._handle_note(vk, False, 0))

        self.assertEqual(midi.note_on.call_count, 2)
        self.assertEqual(midi.note_on.call_args.args[0], expected)
        self.assertEqual(ctl._held_notes[key], expected)

    def test_glide_from_sustained_and_slide_captures_glide(self) -> None:
        ctl, midi, _raw = _make_controller(hall_ready=False, chord_slide_ms=200)
        ctl._active = True
        with patch.object(ctl, "_ensure_glide_timer"):
            # Note 48 sustained via Space
            ctl._emit_new_note_on(0x31, 0, 48, 80)
            ctl._held_notes.pop((0, 0x31))
            ctl._sustained[(0, 0x31)] = 48

            # Hold Legato Glide and press 0x33 (52) -> glides sustained 48 without new note_on
            ctl._handle_legato_glide_binary(VK_RSHIFT, False)
            ctl._emit_new_note_on(0x33, 0, 52, 80)
            self.assertEqual(midi.note_on.call_count, 1)
            self.assertEqual(len(ctl._sustained), 0)
            self.assertEqual(len(ctl._active_glides), 1)

            # Release 0x33 -> finishes glide into waiting; then hold Chord Slide -> captures waiting voice
            t_done = ctl._active_glides[0].t0 + 0.3
            ctl._release_note_key(0x33, 0)
            ctl._step_active_glides(t_done)
            self.assertEqual(len(ctl._glide_waiting), 1)
            ctl._chord_slide_down = True
            ctl._try_chord_slide_target_note_on(0x35, 0, 55, 80)
            self.assertEqual(len(ctl._glide_waiting), 0)
            self.assertIsNotNone(ctl._slide_session)
            self.assertEqual(len(ctl._slide_session.origin), 1)

    def test_he_glide_analog_smooth_back_and_bidirectional_pullback(self) -> None:
        ctl, midi, raw_by_vk = _make_controller(hall_ready=True, chord_slide_ms=200)
        ctl._active = True
        with patch.object(ctl, "_ensure_glide_timer"):
            ctl._emit_new_note_on(0x31, 0, 48, 80)
            ctl._emit_new_note_on(0x33, 0, 52, 80)

            # Press Glide all the way past bottom threshold (scale=800 -> bottom ~ 780)
            raw_by_vk[VK_RSHIFT] = 790
            ctl._poll_legato_glide_he()
            self.assertTrue(ctl._legato_glide_down)
            self.assertTrue(ctl._glide_he_reached_bottom)

            # Release 0x31 into waiting, keep 0x33 held
            ctl._release_note_key(0x31, 0)
            self.assertEqual(len(ctl._glide_waiting), 1)

            # Lift Glide halfway -> continuously converges waiting voice toward 52
            raw_by_vk[VK_RSHIFT] = 400
            ctl._poll_legato_glide_he()
            self.assertEqual(len(ctl._glide_he_converge), 1)
            self.assertEqual(len(ctl._glide_waiting), 0)
            self.assertGreater(ctl._glide_he_progress, 0.0)
            self.assertLess(ctl._glide_he_progress, 1.0)

            # Press Glide back down past bottom -> pulls converging voice back into waiting
            raw_by_vk[VK_RSHIFT] = 790
            ctl._poll_legato_glide_he()
            self.assertEqual(len(ctl._glide_he_converge), 0)
            self.assertEqual(len(ctl._glide_waiting), 1)

            # Lift all the way below release_raw -> finalizes into _converged_voices
            raw_by_vk[VK_RSHIFT] = 400
            ctl._poll_legato_glide_he()
            raw_by_vk[VK_RSHIFT] = 10
            ctl._poll_legato_glide_he()
            self.assertFalse(ctl._legato_glide_down)
            self.assertEqual(len(ctl._glide_he_converge), 0)
            self.assertIn((0, 0x33), ctl._converged_voices)

    def test_finish_on_early_release_default_and_toggle(self) -> None:
        ctl, midi, _ = _make_controller(chord_slide_ms=200)
        ctl._active = True
        self.assertTrue(ctl.overlay_snapshot().settings_legato_glide_finish_on_release)
        with patch.object(ctl, "_ensure_glide_timer"):
            ctl._emit_new_note_on(0x31, 0, 48, 80)
            ctl._handle_legato_glide_binary(VK_RSHIFT, False)
            ctl._release_note_key(0x31, 0)
            ctl._emit_new_note_on(0x33, 0, 52, 80)
            self.assertEqual(len(ctl._active_glides), 1)
            t0 = ctl._active_glides[0].t0

            # Release 0x33 early at 50ms -> marks released_early, does NOT abort glide
            ctl._release_note_key(0x33, 0)
            self.assertEqual(len(ctl._active_glides), 1)
            self.assertTrue(ctl._active_glides[0].released_early)
            self.assertEqual(len(ctl._glide_waiting), 0)

            # Halfway step -> still gliding
            still = ctl._step_active_glides(t0 + 0.1)
            self.assertTrue(still)
            self.assertEqual(len(ctl._glide_waiting), 0)

            # Re-pressing 0x33 mid-glide clears released_early so it stays held at target
            ctl._emit_new_note_on(0x33, 0, 52, 80)
            self.assertFalse(ctl._active_glides[0].released_early)

            # Release again early, then let glide finish -> enters waiting at target
            ctl._release_note_key(0x33, 0)
            self.assertTrue(ctl._active_glides[0].released_early)
            still = ctl._step_active_glides(t0 + 0.3)
            self.assertFalse(still)
            self.assertEqual(len(ctl._glide_waiting), 1)
            midi.pitch_bend.assert_any_call(semitones_to_pb(4.0, 48.0), 1)

            # Toggle off -> old behavior interrupts glide immediately on key-up
            ctl.set_legato_glide_finish_on_release(False)
            self.assertFalse(ctl.overlay_snapshot().settings_legato_glide_finish_on_release)
            ctl._emit_new_note_on(0x35, 0, 55, 80)
            self.assertEqual(len(ctl._active_glides), 1)
            ctl._release_note_key(0x35, 0)
            self.assertEqual(len(ctl._active_glides), 0)
            self.assertEqual(len(ctl._glide_waiting), 1)

    def test_overlay_snapshot_fields_match_ui_references(self) -> None:
        import dataclasses
        import glob
        import re
        from pathlib import Path
        from overlay_model import OverlaySnapshot

        fields = {f.name for f in dataclasses.fields(OverlaySnapshot)}
        kb_dir = Path(__file__).resolve().parent
        for path in sorted(kb_dir.glob("overlay_*.py")):
            used = set(re.findall(r"snap\.([a-zA-Z0-9_]+)", path.read_text(encoding="utf-8")))
            missing = sorted(used - fields)
            self.assertEqual(missing, [], f"{path.name} references unknown OverlaySnapshot fields: {missing}")

    def test_settings_window_syncs_legato_finish_on_release_false(self) -> None:
        import sys
        import types
        from unittest.mock import MagicMock, patch
        from overlay_model import make_snapshot

        pyside = types.ModuleType("PySide6")
        qtcore = types.ModuleType("PySide6.QtCore")
        qtgui = types.ModuleType("PySide6.QtGui")
        qtwidgets = types.ModuleType("PySide6.QtWidgets")

        class _StubWidget:
            def __init__(self, *args, **kwargs) -> None:
                pass

            def __getattr__(self, _name: str):
                return MagicMock()

        qtcore.Qt = MagicMock()
        qtcore.QPointF = MagicMock()
        qtcore.QRectF = MagicMock()
        qtcore.QTimer = MagicMock()
        for name in ("QColor", "QFont", "QPainter", "QPen"):
            setattr(qtgui, name, MagicMock())
        for name in (
            "QApplication",
            "QCheckBox",
            "QComboBox",
            "QDialog",
            "QDoubleSpinBox",
            "QFrame",
            "QGroupBox",
            "QHBoxLayout",
            "QLabel",
            "QLineEdit",
            "QMessageBox",
            "QPushButton",
            "QScrollArea",
            "QSpinBox",
            "QStackedWidget",
            "QTabWidget",
            "QVBoxLayout",
            "QWidget",
        ):
            setattr(qtwidgets, name, MagicMock(side_effect=lambda *a, **k: MagicMock()))
        qtwidgets.QWidget = _StubWidget
        qtwidgets.QDialog = MagicMock()
        qtwidgets.QDialog.DialogCode.Accepted = 1

        with patch.dict(
            sys.modules,
            {
                "PySide6": pyside,
                "PySide6.QtCore": qtcore,
                "PySide6.QtGui": qtgui,
                "PySide6.QtWidgets": qtwidgets,
            },
        ):
            from overlay_settings import SettingsWindow

            def _make_spin(*_a, **_k):
                m = MagicMock()
                m.hasFocus.return_value = False
                return m

            qtwidgets.QSpinBox = MagicMock(side_effect=_make_spin)
            qtwidgets.QDoubleSpinBox = MagicMock(side_effect=_make_spin)

            snap = make_snapshot(
                settings_legato_glide_finish_on_release=False,
                settings_actuation_raw=140,
                settings_stroke_max_ms=250,
            )
            ctl = MagicMock()
            ctl.overlay_snapshot.return_value = snap
            sw = SettingsWindow(ctl)
            sw.open_or_raise(MagicMock())
            sw._legato_finish_chk.setChecked.assert_called_with(False)
            sw._actuation_spin.setValue.assert_called_with(140)
            sw._stroke_max_spin.setValue.assert_called_with(250.0)


if __name__ == "__main__":
    unittest.main()
