"""Extracted KeyboardController methods."""

from __future__ import annotations

import threading
import time
from typing import Any

import hook_clock
from aftertouch_channel import AftertouchStroke, last_held_key_in_order
from hall_expression import (
    _HallCcBinding,
    _HallPitchBinding,
    compute_cc_for_binding,
    compute_pitch_for_binding,
    compute_pitch_semitones_for_binding,
    hall_binding_release,
    hall_binding_set_down,
    hall_cc_binding_from_config,
    hall_cc_value,
)
from hook_modifiers import (
    VK_BACK,
    VK_CAPITAL,
    VK_CONTROL,
    VK_DELETE,
    VK_DOWN,
    VK_ESCAPE,
    VK_F1,
    VK_F11,
    VK_F12,
    VK_LCONTROL,
    VK_LEFT,
    VK_LMENU,
    VK_LSHIFT,
    VK_LWIN,
    VK_MENU,
    VK_NEXT,
    VK_PRIOR,
    VK_RCONTROL,
    VK_RETURN,
    VK_RIGHT,
    VK_RMENU,
    VK_RSHIFT,
    VK_RWIN,
    VK_SCROLL,
    VK_SHIFT,
    VK_SPACE,
    VK_TAB,
    VK_UP,
    LLKHF_UP,
    _MODIFIER_LR,
    canonical_modifier_vk,
    modifier_event_vks,
)
from key_remaps import KeyRemap, default_key_remaps, is_protected_vk, key_remaps_to_config, parse_key_remap
from key_remaps import key_remap_to_dict, parse_key_remaps_config
from keymap import apply_bottom_rows_offset, offsets_for, parse_arm_chord_vk
from scale_fun_keys import COLUMN_NUMBER_VKS, COLUMN_Q_VKS
from velocity_sample import VelocityModel, clamp_velocity
from travel_curve import TravelCurve
from keymap import (
    HIGH_ROW_VKS,
    LOW_ROW_VKS,
    lower_octave_shift_vks_for,
    resolve_mapped_midi_note,
    upper_octave_shift_vks_for,
)
from mpe_chord_slide import (
    ActiveGlide,
    MpeChordSlideSession,
    OriginVoice,
    PendingGlideBranch,
    TargetKey,
    WaitingGlideVoice,
    build_slide_voices,
    he_bottom_threshold,
    he_slide_progress,
    highest_sounding_pitch,
    pick_closest_waiting_voice,
    semitones_to_pb,
    smooth_slide_progress,
)
from mouse_cc import PITCH_CENTER, PITCH_MAX
from overlay_model import OverlaySnapshot
from scale_fun_keys import scale_fun_degree_index, scale_fun_midi_at_index
from strike_estimators import StrikeFeatures
from strum import StrumSession, StrumStep, build_strum_schedule, sort_strum_targets
from travel_curve import cc127_from_raw_range, pitch_bend_from_raw_range

VK_F6 = 0x75
VK_FN = 1033
VK_OEM_3 = 0xC0
VK_OEM_5 = 0xDC
_OVERLAY_HALL_VKS = frozenset({VK_SPACE})


class RemapMixin:
    def _release_remap_key_state(self, vk: int) -> None:
        self._remapped_down_vks.discard(vk)
        if vk in self._strum_down_active:
            self._on_strum_key_released(vk)
        self._strum_rearmed.discard(vk)
        self._strum_fret_held.discard(vk)
        self._strum_fret_rearmed.discard(vk)
        self._latched_fixed_vks.discard(vk)
        for key in [k for k in self._latched_fixed_phys_down if k[1] == vk]:
            self._latched_fixed_phys_down.discard(key)
        for key in [k for k in self._chord_phys_held if k[1] == vk]:
            self._chord_phys_held.pop(key, None)
        for key in [k for k in self._fret_held_notes if k[1] == vk]:
            self._fret_held_notes.pop(key, None)
        for key in [k for k in self._strum_sounding_keys if k[1] == vk]:
            self._strum_sounding_keys.discard(key)
        for key in [k for k in self._held_notes if k[1] == vk]:
            note = self._held_notes.pop(key)
            self._last_aftertouch.pop(key, None)
            self._aftertouch_stroke.pop(key, None)
            self._aftertouch_note_released(key[1], key[0])
            self._note_off_key(key, note, ignore_runtime_error=True)
        for key in [k for k in self._sustained if k[1] == vk]:
            note = self._sustained.pop(key)
            self._note_off_key(key, note, ignore_runtime_error=True)
        if self._hall_analog is not None:
            self._hall_analog.set_key_pressed(vk, False)
        if vk in self._remap_cc_by_vk:
            b = self._remap_cc_by_vk[vk]
            was_active = (
                b.down
                or b.last_value > 0
                or b.frozen_value is not None
                or b.toggle_on
            )
            b.toggle_on = False
            b.toggle_rearmed = True
            if was_active:
                b.down = False
                b.stroke_peak = 0
                b.press_ceiling = 0
                b.frozen_value = None
                b.freeze_until = 0.0
                b.freeze_armed_pickup = False
                try:
                    self._send_hall_cc_value(b, 0)
                except RuntimeError:
                    pass
                b.last_value = -1
        if vk in self._remap_pitch_by_vk:
            b_p = self._remap_pitch_by_vk[vk]
            if b_p.down or b_p.last_pitch != PITCH_CENTER:
                b_p.down = False
                b_p.stroke_peak = 0
                b_p.press_ceiling = 0
                try:
                    self._send_hall_pitch_center(b_p)
                except RuntimeError:
                    pass
                b_p.last_pitch = -1
        self._sync_remap_sustain()

    def _rebuild_remap_bindings(self) -> None:
        old_cc_ids = {id(b) for b in self._remap_cc_by_vk.values()}
        old_pb_ids = {id(b) for b in self._remap_pitch_by_vk.values()}
        if old_cc_ids:
            self._hall_cc_bindings = [b for b in self._hall_cc_bindings if id(b) not in old_cc_ids]
        if self._space_default_cc_binding is not None:
            self._hall_cc_bindings = [
                b for b in self._hall_cc_bindings if id(b) != id(self._space_default_cc_binding)
            ]
        if old_pb_ids:
            self._hall_pitch_bindings = [b for b in self._hall_pitch_bindings if id(b) not in old_pb_ids]
            self._hall_pitch_poll_order = [b for b in self._hall_pitch_poll_order if id(b) not in old_pb_ids]
        prev_toggle_state = {
            vk: (b.cc_num, b.mode, b.invert, b.toggle_on, b.last_value)
            for vk, b in self._remap_cc_by_vk.items()
            if b.mode == "toggle"
        }
        self._remap_cc_by_vk.clear()
        self._remap_pitch_by_vk.clear()
        self._chord_slide_vks.clear()
        self._chord_slide_down = False
        self._chord_slide_he_latched_vk = None
        self._legato_glide_vks.clear()
        self._legato_glide_down = False
        self._glide_he_latched_vk = None
        self._glide_he_reached_bottom = False
        self._freeze_cc_vks.clear()
        self._freeze_cc_down = False
        self._strum_up_vks.clear()
        self._strum_down_vks.clear()
        self._strum_fret_vks.clear()
        self._strum_down_active.clear()
        self._strum_auto_fret_until = 0.0
        self._strum_rearmed.clear()
        self._strum_fret_held.clear()
        self._strum_fret_rearmed.clear()
        vel_block = dict(self._hall_vel_block)
        curve = TravelCurve.from_dict({**vel_block, "deadzone": self._continuous_deadzone})
        dz_raw = max(0, self._hall_rest_raw + 6)
        for vk, remap in self._key_remaps.items():
            if remap.action == "cc" or (remap.action == "sustain" and remap.sustain_mode == "analog"):
                cc_num = 64 if remap.action == "sustain" else int(remap.cc)
                cc_curve = (
                    TravelCurve.from_dict(
                        {
                            **vel_block,
                            "deadzone": self._continuous_deadzone,
                            "curve": remap.curve,
                        }
                    )
                    if remap.action == "cc"
                    else curve
                )
                cc_mode = remap.cc_mode if remap.action == "cc" else "continuous"
                inv = bool(remap.invert) if remap.action == "cc" else False
                prev_tgl = prev_toggle_state.get(vk)
                keep_toggle = (
                    prev_tgl is not None
                    and cc_mode == "toggle"
                    and prev_tgl[0] == cc_num
                    and prev_tgl[1] == "toggle"
                    and prev_tgl[2] == inv
                )
                b = _HallCcBinding(
                    vk=vk,
                    cc_num=cc_num,
                    channel=remap.channel,
                    curve=cc_curve,
                    raw_min=self._hall_rest_raw,
                    deadzone_raw=dz_raw,
                    invert=inv,
                    is_remap_cc=(remap.action == "cc"),
                    mode=cc_mode,
                    toggle_on=prev_tgl[3] if keep_toggle else False,
                    last_value=prev_tgl[4] if keep_toggle else -1,
                )
                self._remap_cc_by_vk[vk] = b
                self._hall_cc_bindings.append(b)
            elif remap.action == "pitch_bend":
                pb_curve = TravelCurve.from_dict(
                    {
                        **vel_block,
                        "deadzone": self._continuous_deadzone,
                        "curve": remap.curve,
                    }
                )
                bp = _HallPitchBinding(
                    vk=vk,
                    channel=remap.channel,
                    curve=pb_curve,
                    raw_min=self._hall_rest_raw,
                    deadzone_raw=dz_raw,
                    semitones=float(remap.semitones_bend),
                    direction=-1 if remap.direction == "down" else 1,
                    fixed_bend=bool(remap.fixed_bend),
                )
                self._remap_pitch_by_vk[vk] = bp
                self._hall_pitch_bindings.append(bp)
                self._hall_pitch_poll_order.append(bp)
            elif remap.action == "chord_slide":
                self._chord_slide_vks.add(vk)
            elif remap.action == "legato_glide":
                self._legato_glide_vks.add(vk)
            elif remap.action == "freeze_cc":
                self._freeze_cc_vks.add(vk)
            elif remap.action == "strum_up":
                self._strum_up_vks.add(vk)
                if self._hall_analog is not None and self._hall_reader_ready():
                    _t, raw, slot = self._hall_analog.read_travel_detail(vk)
                    if slot >= 0 and raw <= self._effective_release_raw():
                        self._strum_rearmed.add(vk)
            elif remap.action == "strum_down":
                self._strum_down_vks.add(vk)
                if self._hall_analog is not None and self._hall_reader_ready():
                    _t, raw, slot = self._hall_analog.read_travel_detail(vk)
                    if slot >= 0 and raw <= self._effective_release_raw():
                        self._strum_rearmed.add(vk)
            elif remap.action == "strum_fret":
                self._strum_fret_vks.add(vk)
                if self._hall_analog is not None and self._hall_reader_ready():
                    _t, raw, slot = self._hall_analog.read_travel_detail(vk)
                    if slot >= 0 and raw <= self._effective_release_raw():
                        self._strum_fret_rearmed.add(vk)
        if not any(
            (r := self._key_remaps.get(fvk)) is not None and r.latch
            for fvk in self._strum_fret_vks
        ):
            self._strum_fret_toggled = False
        if self._space_default_cc_binding is not None and VK_SPACE not in self._key_remaps:
            self._hall_cc_bindings.append(self._space_default_cc_binding)
        elif self._space_default_cc_binding is not None:
            self._space_default_cc_binding.down = False
            self._space_default_cc_binding.stroke_peak = 0
            self._space_default_cc_binding.press_ceiling = 0
            self._space_default_cc_binding.last_value = -1
            self._space_cc_sustain_engaged = False
            self._space_sustain_engaged = False

    def _sync_remap_sustain(self) -> None:
        want_low = False
        want_high = False
        hall_ready = self._hall_reader_ready()
        for vk in self._remapped_down_vks:
            remap = self._key_remaps.get(vk)
            if remap is None or remap.action != "sustain":
                continue
            if remap.sustain_mode != "binary" and hall_ready:
                continue
            if remap.target_rows in ("both", "low"):
                want_low = True
            if remap.target_rows in ("both", "high"):
                want_high = True
        if want_low != self._remap_sustain_low:
            self._remap_sustain_low = want_low
            self._set_pedal(True, want_low)
        if want_high != self._remap_sustain_high:
            self._remap_sustain_high = want_high
            self._set_pedal(False, want_high)

    def _handle_remapped_key(self, vk: int, is_up: bool, device: int = 0) -> bool:
        remap = self._key_remaps.get(vk)
        if remap is None:
            return False
        if remap.action == "off":
            return True
        if remap.action == "fixed_pitch":
            if self._hall_uses_raw_note_on() and self._hall_key_has_sensor(vk):
                return self._handle_mapped_note(vk, is_up, device)
            return self._handle_note(vk, is_up, device, fixed_note=int(remap.note))
        if is_up:
            self._remapped_down_vks.discard(vk)
        else:
            self._remapped_down_vks.add(vk)
        if remap.action == "octave_shift" or remap.action == "velocity_delta":
            return True
        if remap.action == "velocity_set":
            if not is_up:
                self._velocity_model.set_base_level(remap.velocity)
                self._emit_status()
            return True
        if remap.action == "sustain":
            if remap.sustain_mode == "analog" and self._hall_reader_ready() and vk in self._remap_cc_by_vk:
                return self._handle_hall_cc(vk, is_up)
            self._sync_remap_sustain()
            return True
        if remap.action == "cc":
            b = self._remap_cc_by_vk.get(vk)
            if b is None:
                return True
            he_sensor = self._hall_reader_ready() and self._hall_key_has_sensor(vk)
            if b.mode == "toggle":
                if he_sensor:
                    if is_up and self._hall_analog is not None:
                        _t, raw, slot = self._hall_analog.read_travel_detail(vk)
                        if slot < 0 or raw <= self._effective_release_raw():
                            b.toggle_rearmed = True
                            hall_binding_release(b, self._hall_analog)
                    return True
                if is_up:
                    b.down = False
                    return True
                if b.down:
                    return True
                b.down = True
                b.toggle_on = not b.toggle_on
                self._send_hall_cc_value(b, 127 if b.toggle_on else 0)
                return True
            if b.mode == "momentary":
                if he_sensor:
                    if is_up and b.down and self._hall_analog is not None:
                        _t, raw, slot = self._hall_analog.read_travel_detail(vk)
                        if slot < 0 or raw < self._hall_actuation_raw:
                            hall_binding_release(b, self._hall_analog)
                            self._send_hall_cc_value(b, 0)
                    return True
                b.down = not is_up
                self._send_hall_cc_value(b, 0 if is_up else 127)
                return True
            if he_sensor:
                return self._handle_hall_cc(vk, is_up)
            self._send_hall_cc_value(b, 0 if is_up else 127)
            return True
        if remap.action == "chord_slide":
            if not (self._hall_uses_raw_note_on() and self._hall_reader_ready()):
                self._handle_chord_slide_binary(vk, is_up)
            return True
        if remap.action == "legato_glide":
            if not (self._hall_uses_raw_note_on() and self._hall_reader_ready()):
                self._handle_legato_glide_binary(vk, is_up)
            return True
        if remap.action == "freeze_cc":
            if not (self._hall_uses_raw_note_on() and self._hall_reader_ready()):
                self._handle_freeze_cc_binary(is_up)
            return True
        if remap.action in ("strum_up", "strum_down"):
            he_raw = self._hall_uses_raw_note_on() and self._hall_key_has_sensor(vk)
            if he_raw:
                if is_up and self._hall_analog is not None:
                    _t, raw, slot = self._hall_analog.read_travel_detail(vk)
                    if slot < 0 or raw <= self._effective_release_raw():
                        self._strum_rearmed.add(vk)
                        self._on_strum_key_released(vk)
                return True
            if is_up:
                self._on_strum_key_released(vk)
                return True
            if vk in self._strum_down_active:
                return True
            self._strum_down_active.add(vk)
            if self._hall_reader_ready() and self._hall_key_has_sensor(vk) and self._hall_analog is not None:
                features = self._hall_analog.strike_features_for_vk(vk, self._strike_curve)
                vel = self._strike_midi_velocity(features)
            else:
                vel = self._velocity_model.sample(hold_delta=self._sample_hold_delta_for_vk(vk))
            self._trigger_strum(high_to_low=(remap.action == "strum_down"), vel=vel)
            return True
        if remap.action == "strum_fret":
            he_raw = self._hall_uses_raw_note_on() and self._hall_key_has_sensor(vk)
            if he_raw:
                if is_up and self._hall_analog is not None:
                    _t, raw, slot = self._hall_analog.read_travel_detail(vk)
                    if slot < 0 or raw <= self._effective_release_raw():
                        self._strum_fret_rearmed.add(vk)
                        self._strum_fret_held.discard(vk)
                return True
            if is_up:
                if not remap.latch:
                    self._strum_fret_held.discard(vk)
                return True
            if remap.latch:
                if vk not in self._strum_fret_held:
                    self._strum_fret_held.add(vk)
                    self._strum_fret_toggled = not self._strum_fret_toggled
                    if not self._strum_fret_toggled:
                        self._strum_auto_fret_until = 0.0
            else:
                self._strum_fret_held.add(vk)
            return True
        if remap.action == "pitch_bend":
            if self._hall_reader_ready() and vk in self._remap_pitch_by_vk:
                return self._handle_hall_pitch(vk, is_up)
            self._handle_binary_pitch_bend(vk, is_up)
            return True
        return True

