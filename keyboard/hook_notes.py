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


class NotesMixin:
    def _reattack_sustained(self, vk: int, device: int, note: int | None = None) -> bool:
        key = (device, vk)
        if key not in self._sustained:
            return False
        reattack_note = self._sustained[key] if note is None else note
        if (
            self._hall_enabled
            and self._hall_reader_ready()
            and self._hall_analog is not None
            and self._hall_key_has_sensor(vk)
        ):
            features = self._hall_analog.strike_features_for_vk(vk, self._strike_curve)
            vel = self._strike_midi_velocity(features)
            self._hall_analog.set_key_pressed(vk, True)
        else:
            vel = self._velocity_model.sample(hold_delta=self._sample_hold_delta_for_vk(vk))
        if not self._is_fixed_pitch_vk(vk):
            if self._is_strum_silent_fret_active():
                old_note = self._sustained.pop(key)
                self._note_off_key(key, old_note)
                self._chord_phys_held[key] = reattack_note
                self._fret_held_notes[key] = reattack_note
                return True
            if self._try_chord_slide_target_note_on(vk, device, reattack_note, vel):
                return True
            if self._try_legato_glide_note_on(vk, device, reattack_note, vel):
                return True
        old_note = self._sustained.pop(key)
        self._note_off_key(key, old_note)
        self._emit_new_note_on(vk, device, reattack_note, vel, discard_rearm=True)
        return True

    def _channel_for_key(self, key: tuple[int, int]) -> int:
        remap = self._key_remaps.get(key[1])
        if remap is not None and remap.action == "fixed_pitch" and remap.channel is not None:
            return int(remap.channel)
        if self.mpe:
            ch = self._mpe.channel_for(key)
            if ch is not None:
                return ch
        return self._channel_for_vk(key[1], key[0])

    def _note_off_key(
        self, key: tuple[int, int], note: int, *, ignore_runtime_error: bool = False
    ) -> int:
        ch = self._channel_for_key(key)
        self._voice_bend_st.pop(key, None)
        mpe_owned = self.mpe and self._mpe.channel_for(key) is not None
        try:
            self.midi.note_off(note, channel=ch)
            if mpe_owned:
                self.midi.pitch_bend(8192, ch)
                if self._mpe.release(key) is not None:
                    self.midi.channel_aftertouch(0, ch)
        except RuntimeError:
            if mpe_owned:
                self._mpe.release(key)
            if not ignore_runtime_error:
                raise
        return ch

    def _emit_new_note_on(
        self,
        vk: int,
        device: int,
        note: int,
        vel: int,
        *,
        discard_rearm: bool = False,
        allow_glide_slide: bool = True,
    ) -> None:
        key = (device, vk)
        remap = self._key_remaps.get(vk)
        is_fixed_pitch = remap is not None and remap.action == "fixed_pitch"
        explicit_ch = (
            int(remap.channel)
            if is_fixed_pitch and remap.channel is not None
            else None
        )
        if not is_fixed_pitch and allow_glide_slide:
            if self._try_chord_slide_target_note_on(vk, device, note, vel):
                if discard_rearm:
                    self._hall_rearmed.discard(key)
                return
            if self._try_legato_glide_note_on(vk, device, note, vel):
                if discard_rearm:
                    self._hall_rearmed.discard(key)
                return
        if self.mpe and explicit_ch is None:
            ch, evicted = self._mpe.allocate(key)
            if evicted is not None:
                old_note = self._held_notes.pop(evicted, None)
                if old_note is not None:
                    self._last_aftertouch.pop(evicted, None)
                    self._aftertouch_stroke.pop(evicted, None)
                    self._aftertouch_note_released(evicted[1], evicted[0])
                    self.midi.note_off(old_note, channel=ch)
                old_sustained = self._sustained.pop(evicted, None)
                if old_sustained is not None:
                    self.midi.note_off(old_sustained, channel=ch)
            self.midi.channel_aftertouch(0, ch)
            if abs(self._whammy_bend_st) > 1e-6:
                self.midi.pitch_bend(
                    semitones_to_pb(self._whammy_bend_st, self._mpe_pb_range), ch
                )
        else:
            ch = (
                explicit_ch
                if explicit_ch is not None
                else self._channel_for_vk(vk, device)
            )
        self.midi.note_on(note, vel, ch)
        self._held_notes[key] = note
        if is_fixed_pitch and remap is not None and remap.latch:
            self._latched_fixed_vks.add(vk)
        self._arm_aftertouch_stroke(vk, key)
        self._aftertouch_register_note_on(vk, device)
        if discard_rearm:
            self._hall_rearmed.discard(key)
        if self.debug:
            self.on_status(
                f"  note-on {note} ch={ch} vel={vel} held={list(self._held_notes.values())}"
            )

    def _toggle_off_latched_fixed_note(
        self, vk: int, device: int, *, raw: int | None = None
    ) -> None:
        key = (device, vk)
        self._latched_fixed_vks.discard(vk)
        if self._hall_analog is not None:
            self._hall_analog.set_key_pressed(vk, False)
        note = self._held_notes.pop(key, None)
        self._last_aftertouch.pop(key, None)
        self._aftertouch_stroke.pop(key, None)
        if note is not None:
            self._aftertouch_note_released(vk, device)
            ch = self._note_off_key(key, note)
            self._release_converged_voices(key)
            if self.debug:
                extra = f" raw={raw}" if raw is not None else ""
                self.on_status(f"  latch-off {note} ch={ch}{extra}")

    def _release_note_key(self, vk: int, device: int, *, raw: int | None = None) -> None:
        key = (device, vk)
        if self._hall_analog is not None:
            self._hall_analog.set_key_pressed(vk, False)
        self._chord_phys_held.pop(key, None)
        self._fret_held_notes.pop(key, None)
        if self._try_chord_slide_target_note_off(vk, device):
            return
        if self._try_legato_glide_note_off(vk, device):
            return
        self._strum_sounding_keys.discard(key)
        note = self._held_notes.pop(key, None)
        self._last_aftertouch.pop(key, None)
        self._aftertouch_stroke.pop(key, None)
        if note is not None:
            self._aftertouch_note_released(vk, device)
        if note is None:
            return
        if self._hold_released_note(vk, device):
            self._sustained[key] = note
            if self.debug:
                extra = f" raw={raw}" if raw is not None else ""
                self.on_status(f"  sustain-hold {note} ch={self._channel_for_key(key)}{extra}")
        else:
            ch = self._note_off_key(key, note)
            self._release_converged_voices(key)
            if self.debug:
                extra = f" raw={raw}" if raw is not None else ""
                self.on_status(f"  note-off {note} ch={ch}{extra}")

    def _begin_sounding_note(
        self,
        vk: int,
        device: int,
        note: int,
        *,
        hall_raw: bool,
    ) -> None:
        """Shared note-start decisions for a key-down and a Hall actuation."""
        key = (device, vk)
        if self._reattack_sustained(vk, device, note):
            return
        if not self._is_fixed_pitch_vk(vk):
            self._chord_phys_held[key] = note
            if self._is_strum_silent_fret_active():
                if (
                    self._hall_enabled
                    and self._hall_reader_ready()
                    and self._hall_key_has_sensor(vk)
                ):
                    self._hall_analog.set_key_pressed(vk, True)
                self._fret_held_notes[key] = note
                if hall_raw:
                    self._hall_rearmed.discard(key)
                return
        use_hall_strike = hall_raw or (
            self._hall_enabled
            and self._hall_reader_ready()
            and self._hall_key_has_sensor(vk)
        )
        features = None
        if use_hall_strike:
            features = self._hall_analog.strike_features_for_vk(vk, self._strike_curve)
            vel = self._strike_midi_velocity(features)
            self._hall_analog.set_key_pressed(vk, True)
        else:
            vel = self._velocity_model.sample(
                hold_delta=self._sample_hold_delta_for_vk(vk)
            )
        if hall_raw:
            if self._hall_log:
                self.on_status(
                    f"  he raw-on vk=0x{vk:02x} vel={vel}"
                    f"{features.log_suffix() if features else ''}"
                )
            self._emit_new_note_on(vk, device, note, vel, discard_rearm=True)
            return
        if self._hall_enabled and self._hall_log and self._hall_reader_ready() and features:
            self.on_status(
                f"  he strike vk=0x{vk:02x} dRaw={features.delta_raw:.0f}/"
                f"{features.window_ms:.1f}ms spd={features.speed_raw_per_ms:.1f}/ms "
                f"raw_peak={features.raw_peak} vel={vel}{features.log_suffix()}"
            )
        self._emit_new_note_on(vk, device, note, vel)

    def _handle_note(
        self,
        vk: int,
        is_up: bool,
        device: int = 0,
        *,
        fixed_note: int | None = None,
    ) -> bool:
        key = (device, vk)
        if self._is_latched_fixed_vk(vk):
            if is_up:
                self._latched_fixed_phys_down.discard(key)
                return True
            if key in self._latched_fixed_phys_down:
                return True
            self._latched_fixed_phys_down.add(key)
            if key in self._held_notes:
                self._toggle_off_latched_fixed_note(vk, device)
                return True
        if is_up:
            if self._hall_enabled and self._hall_analog is not None:
                self._hall_analog.set_key_pressed(vk, False)
            self._release_note_key(vk, device)
            return True
        if key in self._held_notes or key in self._fret_held_notes:
            if (
                key in self._held_notes
                and not self._is_fixed_pitch_vk(vk)
                and key not in self._chord_phys_held
                and key in self._strum_sounding_keys
                and self._is_strum_silent_fret_active()
            ):
                note = fixed_note if fixed_note is not None else self._note_for_vk(vk, device)
                if note is not None:
                    self._chord_phys_held[key] = note
                    self._fret_held_notes[key] = note
            return True
        if self._slide_session is not None and key in self._slide_session.targets and self._slide_session.targets[key].held:
            return
        if any(g.target_key == key and not g.is_converged for g in self._active_glides):
            return
        if any(p.key == key for p in self._glide_pending):
            return True
        note = fixed_note if fixed_note is not None else self._note_for_vk(vk, device)
        if note is None:
            return True
        self._begin_sounding_note(vk, device, note, hall_raw=False)
        return True

    def _handle_mapped_note(self, vk: int, is_up: bool, device: int) -> bool:
        if self._hall_uses_raw_note_on():
            if is_up:
                self._hall_note_off_from_hook(vk, device)
            return True
        return self._handle_note(vk, is_up, device)

    def _silence(self) -> None:
        space_active = self._space_midi_sustain_active()
        space_channels = set(self._space_sustain_channels()) if space_active else set()
        low_ch = int(self.midi.channel)
        high_ch = int(self.channel_high_rows)
        had_low = (
            self._pedal_low
            or low_ch in space_channels
            or self._analog_sustain_on_channel(low_ch)
        )
        had_high = (
            self._pedal_high
            or high_ch in space_channels
            or (self.dual_channel and self._analog_sustain_on_channel(high_ch))
        )
        self._space = False
        self._space_devices.clear()
        self._space_cc_sustain_engaged = False
        self._space_sustain_engaged = False
        self._pedal_low = False
        self._pedal_high = False
        self._remapped_down_vks.clear()
        self._remap_sustain_low = False
        self._remap_sustain_high = False
        try:
            if self.mpe:
                if space_active:
                    self.midi.sustain(False, 0)
            elif self.dual_channel:
                if had_low:
                    self.midi.sustain(False, self.midi.channel)
                if had_high and high_ch != low_ch:
                    self.midi.sustain(False, self.channel_high_rows)
            elif space_active:
                self.midi.sustain(False, self._space_sustain_channel())
        except RuntimeError:
            pass
        self._abort_chord_slide_silence()
        self._abort_legato_glide_silence()
        for key, note in list(self._sustained.items()):
            self._note_off_key(key, note, ignore_runtime_error=True)
            self._release_converged_voices(key, ignore_runtime_error=True)
        for key in list(self._converged_voices):
            self._release_converged_voices(key, ignore_runtime_error=True)
        self._sustained.clear()
        self._held_notes.clear()
        self._chord_phys_held.clear()
        self._fret_held_notes.clear()
        self._strum_sounding_keys.clear()
        self._strum_session = None
        self._strum_down_active.clear()
        self._strum_auto_fret_until = 0.0
        self._strum_rearmed.clear()
        self._strum_fret_held.clear()
        self._strum_fret_rearmed.clear()
        self._latched_fixed_vks.clear()
        self._latched_fixed_phys_down.clear()
        self._mpe.clear()
        self._voice_bend_st.clear()
        self._whammy_bend_st = 0.0
        self._chord_slide_down = False
        self._chord_slide_he_latched_vk = None
        self._legato_glide_down = False
        self._freeze_cc_down = False
        self._last_aftertouch.clear()
        self._aftertouch_stroke.clear()
        self._aftertouch_key_order.clear()
        self._last_channel_aftertouch.clear()
        self._hall_rearmed.clear()
        self._hall_release_below_since.clear()
        self._lwin_down = False
        self._rwin_down = False
        self._left_arrow = False
        self._pitch = float(PITCH_CENTER)
        self._last_pitch = PITCH_CENTER
        for binding in self._hall_cc_bindings:
            if binding.mode == "toggle":
                binding.down = False
                binding.stroke_peak = 0
                binding.press_ceiling = 0
                binding.toggle_rearmed = True
                continue
            if binding.down or binding.last_value > 0 or binding.frozen_value is not None:
                binding.down = False
                binding.stroke_peak = 0
                binding.press_ceiling = 0
                binding.frozen_value = None
                binding.freeze_until = 0.0
                binding.freeze_armed_pickup = False
                binding.last_value = -1
                try:
                    self._send_hall_cc_value(binding, 0)
                except RuntimeError:
                    pass
        for binding in self._hall_pitch_bindings:
            if binding.down or binding.last_pitch != PITCH_CENTER:
                binding.down = False
                binding.stroke_peak = 0
                binding.press_ceiling = 0
                try:
                    self._send_hall_pitch_center(binding)
                except RuntimeError:
                    pass
                binding.last_pitch = -1
        try:
            self.midi.panic()
        except RuntimeError:
            pass

    def _is_fixed_pitch_vk(self, vk: int) -> bool:
        remap = self._key_remaps.get(vk)
        return remap is not None and remap.action == "fixed_pitch"

    def _is_latched_fixed_vk(self, vk: int) -> bool:
        remap = self._key_remaps.get(vk)
        return remap is not None and remap.action == "fixed_pitch" and bool(remap.latch)

    def _note_for_vk(self, vk: int, device: int = 0) -> int | None:
        remap = self._key_remaps.get(vk)
        if remap is not None:
            if remap.action == "fixed_pitch":
                return int(remap.note)
            return None
        return self._natural_note(vk, device)

    def _natural_note(self, vk: int, device: int = 0) -> int | None:
        return resolve_mapped_midi_note(
            vk,
            layout=self.layout,
            root_note=self.root_note,
            offsets=self.offsets,
            transpose=self._transpose,
            octave=self._octave.get(device, 0),
            upper_hold=self._hold_octave_upper(),
            lower_hold=self._hold_octave_lower(),
        )

    def _device_channels(self, _device: int) -> tuple[int, int]:
        return (self.midi.channel, self.channel_high_rows)

    def _low_channel_vks(self) -> frozenset[int]:
        """Top-hand note keys: low-rows / channel 1 side of Dual channel."""
        return self._upper_octave_shift_vks

    def _high_channel_vks(self) -> frozenset[int]:
        """Bottom-hand note keys: high-rows / channel 2 side of Dual channel."""
        return self._lower_octave_shift_vks

    def _channel_for_vk(self, vk: int, device: int = 0) -> int:
        remap = self._key_remaps.get(vk)
        if remap is not None and remap.action == "fixed_pitch" and remap.channel is not None:
            return int(remap.channel)
        chord, high = self._device_channels(device)
        if self.dual_channel and vk in self._high_channel_vks():
            return high
        return chord

    def _channels_for_sustain_rows(self, rows: str) -> list[int]:
        if self.mpe:
            return [0]
        low = int(self.midi.channel)
        if not self.dual_channel:
            return [low]
        high = int(self.channel_high_rows)
        if rows == "high":
            return [high]
        if rows == "low":
            return [low]
        if low == high:
            return [low]
        return [low, high]

    def _channels_for_cc_binding(self, binding: _HallCcBinding) -> list[int]:
        if binding.channel is not None:
            return [int(binding.channel)]
        remap = self._key_remaps.get(binding.vk)
        if remap is not None and remap.action == "sustain" and int(binding.cc_num) == 64:
            return self._channels_for_sustain_rows(remap.target_rows)
        if (
            binding.cc_num == 64
            and binding.vk == VK_SPACE
            and binding is self._space_default_cc_binding
        ):
            return self._channels_for_sustain_rows("both")
        return [self._lead_channel()]

    def _send_cc_binding(self, binding: _HallCcBinding, value: int) -> None:
        for ch in self._channels_for_cc_binding(binding):
            self.midi.control_change(binding.cc_num, value, ch)

    def _lead_channel(self) -> int:
        if self.mpe:
            return 0
        if self.dual_channel:
            return self.channel_high_rows
        return self.midi.channel

    def _space_sustain_channel(self) -> int | None:
        if self.mpe:
            return 0
        if self.dual_channel:
            return self.midi.channel
        return None

    def _update_space_cc_sustain_state(self, mapped_cc: int) -> None:
        if mapped_cc <= self._space_sustain_off_cc:
            self._space_cc_sustain_engaged = False
        elif mapped_cc >= self._space_sustain_on_cc:
            self._space_cc_sustain_engaged = True

    def _space_is_sustain_control(self) -> bool:
        remap = self._key_remaps.get(VK_SPACE)
        return remap is None or remap.action == "sustain"

    def _hall_cc_sustain_engaged(self, binding: _HallCcBinding | None) -> bool:
        if binding is None or int(binding.cc_num) != 64:
            return False
        if binding.down and binding.last_value < 0:
            return True
        if binding.last_value < 0:
            return False
        return binding.last_value > self._space_sustain_off_cc

    def _hall_space_pedal_engaged(self) -> bool:
        if not self._hall_reader_ready() or not self._space_is_sustain_control():
            return False
        binding = self._hall_cc_for_vk(VK_SPACE)
        if self._hall_cc_sustain_engaged(binding):
            return True
        return self._space_cc_sustain_engaged

    def _analog_sustain_on_channel(self, ch: int) -> bool:
        if not self._hall_reader_ready():
            return False
        for vk, remap in self._key_remaps.items():
            if remap.action != "sustain" or remap.sustain_mode != "analog":
                continue
            binding = self._remap_cc_by_vk.get(vk)
            if not self._hall_cc_sustain_engaged(binding):
                continue
            if ch in self._channels_for_sustain_rows(remap.target_rows):
                return True
        return False

    def _space_midi_sustain_active(self) -> bool:
        if not self._space_is_sustain_control():
            return False
        key_down = (
            self._space
            or bool(self._space_devices)
            or self._hall_space_pedal_engaged()
        )
        if self._space_invert:
            return not key_down
        return key_down

    def _space_sustain_channels(self) -> list[int]:
        remap = self._key_remaps.get(VK_SPACE)
        if remap is not None and remap.action == "sustain":
            return self._channels_for_sustain_rows(remap.target_rows)
        binding = self._space_default_cc_binding
        if binding is not None and binding.channel is not None:
            return [int(binding.channel)]
        return self._channels_for_sustain_rows("both")

    def _space_on_channel(self, ch: int) -> bool:
        if not self._space_midi_sustain_active():
            return False
        return ch in self._space_sustain_channels()

    def _emit_chord_sustain(self) -> None:
        self.midi.sustain(
            self._space_on_channel(self.midi.channel) or self._pedal_low,
            self.midi.channel,
        )

    def _emit_space_sustain(self) -> None:
        self._emit_chord_sustain()
        if self.dual_channel:
            self._emit_lead_sustain()

    def _emit_lead_sustain(self) -> None:
        down = self._pedal_high or self._space_on_channel(self.channel_high_rows)
        self.midi.sustain(down, self.channel_high_rows)

    def _pedal_for_vk(self, vk: int) -> bool:
        if self.mpe and (self._chord_slide_down or self._space_midi_sustain_active()):
            return True
        if vk in self._low_channel_vks():
            return self._pedal_low
        if vk in self._high_channel_vks():
            return self._pedal_high
        return self._pedal_low and self._pedal_high

    def _sustain_active_for_vk(self, vk: int, device: int = 0) -> bool:
        """Whether sustain CC (or split pedal) would keep this key's channel ringing."""
        if self._chord_slide_down and self.mpe:
            return True
        low_vks = self._low_channel_vks()
        high_vks = self._high_channel_vks()
        if self.mpe or not self.dual_channel:
            if vk in low_vks and self._pedal_low:
                return True
            if vk in high_vks and self._pedal_high:
                return True
            if vk not in low_vks and vk not in high_vks and self._pedal_low and self._pedal_high:
                return True
            return self._space_on_channel(self._space_sustain_channel())
        if vk in low_vks:
            return self._dual_row_sustain_active(self.midi.channel, self._pedal_low)
        if vk in high_vks:
            return self._dual_row_sustain_active(
                self.channel_high_rows, self._pedal_high
            )
        ch = self._channel_for_vk(vk, device)
        return self._space_on_channel(ch) or self._analog_sustain_on_channel(ch)

    def _dual_row_sustain_active(self, ch: int, pedal: bool) -> bool:
        return (
            pedal
            or self._space_on_channel(ch)
            or self._analog_sustain_on_channel(ch)
        )

    def _hold_released_note(self, vk: int, device: int = 0) -> bool:
        """Keep a released note sounding until this key's sustain ends."""
        if self.dual_channel and not self.mpe:
            return self._sustain_active_for_vk(vk, device)
        return self._pedal_for_vk(vk)

    def _flush_sustained_without_active_pedal(self, *, low: bool | None = None) -> None:
        """Note-off sustained keys once no pedal still holds them (incl. HE Space CC 0)."""
        for key in list(self._sustained):
            vk, dev = key[1], key[0]
            if low is not None:
                band = self._low_channel_vks() if low else self._high_channel_vks()
                if vk not in band:
                    continue
            if key in self._held_notes:
                self._sustained.pop(key, None)
                continue
            if self._sustain_active_for_vk(vk, dev):
                continue
            note = self._sustained.pop(key)
            self._note_off_key(key, note)
            self._release_converged_voices(key)

    def _sync_space_sustain_latch(self) -> None:
        """On sustain disengage, flush ghost _sustained."""
        engaged = self._space_midi_sustain_active()
        if self._space_sustain_engaged and not engaged:
            self._flush_sustained_without_active_pedal()
        self._space_sustain_engaged = engaged

    def _on_sustain_cc_changed(self) -> None:
        """Release held notes once the sustain CC for their row has ended."""
        self._sync_space_sustain_latch()
        self._flush_sustained_without_active_pedal()

    def _set_pedal(self, low: bool, down: bool) -> None:
        if low:
            if self._pedal_low == down:
                return
            self._pedal_low = down
            if self.dual_channel and not self.mpe:
                self._emit_chord_sustain()
                if not down:
                    self._flush_sustained_without_active_pedal(low=True)
            elif not down:
                self._flush_sustained_without_active_pedal()
        else:
            if self._pedal_high == down:
                return
            self._pedal_high = down
            if self.dual_channel and not self.mpe:
                self._emit_lead_sustain()
                if not down:
                    self._flush_sustained_without_active_pedal(low=False)
            elif not down:
                self._flush_sustained_without_active_pedal()
        if self.debug:
            which = "low-rows" if low else "high-rows"
            self.on_status(f"  split-sustain {which}={'on' if down else 'off'}")

    def _handle_space(self, is_up: bool, device: int = 0) -> bool:
        if (
            self.enabled
            and self._hall_cc_for_vk(VK_SPACE) is not None
            and self._hall_reader_ready()
        ):
            return self._handle_hall_cc(VK_SPACE, is_up)
        if is_up:
            if self._space:
                self._space = False
                if not self.mpe:
                    if self.dual_channel:
                        self._emit_space_sustain()
                    else:
                        self.midi.sustain(
                            self._space_midi_sustain_active(),
                            self._space_sustain_channel(),
                        )
                self._sync_space_sustain_latch()
                self._flush_sustained_without_active_pedal()
            return True
        if self._space:
            return True
        self._space = True
        if not self.mpe:
            if self.dual_channel:
                self._emit_space_sustain()
            else:
                self.midi.sustain(
                    self._space_midi_sustain_active(),
                    self._space_sustain_channel(),
                )
        self._space_sustain_engaged = self._space_midi_sustain_active()
        return True

    def _sync_midi_channel_list(self) -> None:
        if self.mpe:
            self.midi.channels = list(range(16))
            return
        chans = [int(self.midi.channel)]
        if self.dual_channel and self.channel_high_rows not in chans:
            chans.append(int(self.channel_high_rows))
        self.midi.channels = chans

