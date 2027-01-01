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


class HallMixin:
    def _arm_aftertouch_stroke(self, vk: int, key: tuple[int, int]) -> None:
        if not self._aftertouch_enabled or not self._hall_reader_ready():
            return
        _travel, raw, slot = self._hall_analog.read_travel_detail(vk)
        if slot < 0:
            raw = self._aftertouch_raw_min
        stroke_peak = max(0, int(raw))
        scale = self._hall_analog.travel_scale_max()
        effective_floor = self._aftertouch_raw_min + self._aftertouch_deadzone_raw
        if self.mpe:
            press_ceiling = max(
                he_bottom_threshold(scale, effective_floor), effective_floor + 200
            )
        else:
            press_ceiling = max(scale, stroke_peak, effective_floor + 200)
        self._aftertouch_stroke[key] = AftertouchStroke(
            stroke_peak=stroke_peak,
            press_ceiling=press_ceiling,
        )
        self._last_aftertouch.pop(key, None)

    def _aftertouch_pressure_from_raw(
        self, raw: int, stroke: AftertouchStroke, scale: int
    ) -> int:
        raw_min = self._aftertouch_raw_min
        effective_floor = raw_min + self._aftertouch_deadzone_raw
        stroke.stroke_peak = max(stroke.stroke_peak, int(raw))
        if raw <= self._hall_release_raw or raw <= effective_floor:
            return 0
        if self.mpe:
            raw_max = max(stroke.press_ceiling, effective_floor + 1)
        else:
            raw_max = max(
                stroke.press_ceiling,
                stroke.stroke_peak,
                effective_floor + 1,
            )
        base = cc127_from_raw_range(
            raw,
            raw_min,
            raw_max,
            self._aftertouch_curve,
            deadzone_raw=self._aftertouch_deadzone_raw,
        )
        if base <= 0:
            return 0
        t = base / 127.0
        lo = self._aftertouch_start_pct * 1.27
        hi = self._aftertouch_end_pct * 1.27
        return max(0, min(127, int(round(lo + t * (hi - lo)))))

    def _aftertouch_register_note_on(self, vk: int, device: int) -> None:
        if not self._aftertouch_enabled:
            return
        ch = self._channel_for_vk(vk, device)
        key = (device, vk)
        order = self._aftertouch_key_order.setdefault(ch, [])
        if key in order:
            order.remove(key)
        order.append(key)

    def _aftertouch_note_released(self, vk: int, device: int) -> None:
        if not self._aftertouch_enabled:
            return
        ch = self._channel_for_vk(vk, device)
        key = (device, vk)
        order = self._aftertouch_key_order.get(ch, [])
        if key in order:
            order.remove(key)
        held = {
            k
            for k in self._held_notes
            if self._channel_for_vk(k[1], k[0]) == ch
        }
        if last_held_key_in_order(order, held) is None:
            last = self._last_channel_aftertouch.get(ch, -1)
            if last != 0:
                self.midi.channel_aftertouch(0, ch)
                self._last_channel_aftertouch[ch] = 0

    def _poll_channel_aftertouch(
        self, pressures: dict[tuple[int, int], int]
    ) -> None:
        seen: set[int] = set()
        for ch, order in list(self._aftertouch_key_order.items()):
            held = {
                k
                for k in self._held_notes
                if self._channel_for_vk(k[1], k[0]) == ch
            }
            last_key = last_held_key_in_order(order, held)
            if last_key is None:
                if ch not in seen:
                    last = self._last_channel_aftertouch.get(ch, -1)
                    if last != 0:
                        self.midi.channel_aftertouch(0, ch)
                        self._last_channel_aftertouch[ch] = 0
                    seen.add(ch)
                continue
            pressure = pressures.get(last_key)
            if pressure is None:
                continue
            if (
                abs(pressure - self._last_channel_aftertouch.get(ch, -1))
                >= self._aftertouch_min_change
            ):
                self.midi.channel_aftertouch(pressure, ch)
                self._last_channel_aftertouch[ch] = pressure
            seen.add(ch)

    def _hall_reader_ready(self) -> bool:
        return (
            self._hall_enabled
            and self._hall_analog is not None
            and self._hall_analog.ready
        )

    def _hall_uses_raw_note_on(self) -> bool:
        return (
            self._hall_enabled
            and self._hall_raw_note_on
            and self._hall_reader_ready()
        )

    def _poll_hall_locked(self) -> None:
        if not self._hall_reader_ready():
            return
        if not self.enabled:
            if self._hall_log and self._hall_enabled:
                self._log_hall_samples()
            return
        raw_note_edges = self._hall_uses_raw_note_on()
        if raw_note_edges:
            self._poll_hall_cc()
            self._sync_space_sustain_latch()
            self._poll_hall_raw_notes()
            self._poll_hall_note_watchdog()
        if self._aftertouch_enabled:
            held = list(self._held_notes.items())
            scale = self._hall_analog.travel_scale_max()
            pressures: dict[tuple[int, int], int] = {}
            for key, note in held:
                device, vk = key
                _travel, raw, slot = self._hall_analog.read_travel_detail(vk)
                if slot < 0:
                    continue
                stroke = self._aftertouch_stroke.get(key)
                if stroke is None:
                    self._arm_aftertouch_stroke(vk, key)
                    stroke = self._aftertouch_stroke.get(key)
                if stroke is None:
                    continue
                pressure = self._aftertouch_pressure_from_raw(raw, stroke, scale)
                pressures[key] = pressure
                last = self._last_aftertouch.get(key, -1)
                if abs(pressure - last) >= self._aftertouch_min_change:
                    ch = self._channel_for_key(key)
                    if self.mpe:
                        self.midi.channel_aftertouch(pressure, ch)
                    else:
                        self.midi.poly_aftertouch(note, pressure, ch)
                    self._last_aftertouch[key] = pressure
            if not self.mpe and self._channel_at_enabled:
                self._poll_channel_aftertouch(pressures)
        if not raw_note_edges:
            self._poll_hall_cc()
            self._sync_space_sustain_latch()
        self._poll_hall_pitch()
        self._poll_chord_slide_he()
        self._poll_legato_glide_he()
        self._poll_freeze_cc_he()
        self._poll_strum_he()
        if self._hall_log and self._hall_enabled:
            self._log_hall_samples()

    def _poll_hall_raw_notes(self, device: int = 0) -> None:
        for vk in self.offsets:
            remap = self._key_remaps.get(vk)
            if remap is not None and remap.action != "fixed_pitch":
                continue
            self._hall_raw_note_edge(vk, device)
        for vk, remap in self._key_remaps.items():
            if remap.action == "fixed_pitch" and vk not in self.offsets:
                self._hall_raw_note_edge(vk, device)

    def _effective_release_raw(self) -> int:
        act = self._hall_actuation_raw
        noise_floor = max(self._hall_release_raw, self._hall_rest_raw + 8)
        return min(max(1, act - 12), max(noise_floor, 28))

    def _is_note_key_active(self, key: tuple[int, int]) -> bool:
        """True if ``key`` is currently sounding or pending via held, fretted, slide, or glide."""
        if key in self._held_notes or key in self._fret_held_notes:
            return True
        if self._slide_session is not None and key in self._slide_session.targets and self._slide_session.targets[key].held:
            return True
        if any(
            g.target_key == key and not g.is_converged and not g.released_early
            for g in self._active_glides
        ):
            return True
        return any(p.key == key for p in self._glide_pending)

    def _active_he_watchdog_keys(self) -> list[tuple[int, int]]:
        """All note keys whose analog release must be watched."""
        keys = [
            k
            for k in self._held_notes
            if not self._is_latched_fixed_vk(k[1])
            and (
                k in self._chord_phys_held
                or not (k in self._strum_sounding_keys and self._strum_down_active)
            )
        ]
        keys.extend(k for k in self._fret_held_notes if k not in self._held_notes)
        if self._slide_session is not None:
            keys.extend(k for k, t in self._slide_session.targets.items() if t.held)
        keys.extend(
            g.target_key
            for g in self._active_glides
            if not g.is_converged and not g.released_early
        )
        keys.extend(p.key for p in self._glide_pending)
        return keys

    def _poll_hall_note_watchdog(self, device: int = 0) -> None:
        """Turn off sounding notes when analog has been at or below release long enough."""
        if not self._hall_analog:
            return
        now = hook_clock.monotonic()
        confirm = self._hall_release_confirm_s
        rel = self._effective_release_raw()
        for key in self._active_he_watchdog_keys():
            dev, vk = key
            _travel, raw, slot = self._hall_analog.read_travel_detail(vk)
            if slot < 0:
                continue
            if raw <= rel:
                since = self._hall_release_below_since.get(key)
                if since is None:
                    self._hall_release_below_since[key] = now
                    since = now
                if confirm <= 0.0 or (now - since) >= confirm:
                    self._hall_release_below_since.pop(key, None)
                    self._release_note_key(vk, dev, raw=raw)
                    self._hall_rearmed.add(key)
            else:
                self._hall_release_below_since.pop(key, None)

    def _hall_raw_note_edge(self, vk: int, device: int) -> None:
        key = (device, vk)
        travel, raw, slot = self._hall_analog.read_travel_detail(vk)
        if slot < 0:
            return
        if raw <= self._effective_release_raw():
            self._hall_rearmed.add(key)
        if key in self._held_notes:
            if (
                not self._is_fixed_pitch_vk(vk)
                and key not in self._chord_phys_held
                and key in self._strum_sounding_keys
                and self._is_strum_silent_fret_active()
            ):
                note = self._note_for_vk(vk, device)
                if note is not None:
                    self._hall_analog.set_key_pressed(vk, True)
                    self._chord_phys_held[key] = note
                    self._fret_held_notes[key] = note
                    self._hall_rearmed.discard(key)
                return True
            if (
                self._is_latched_fixed_vk(vk)
                and key in self._hall_rearmed
                and raw >= self._hall_actuation_raw
            ):
                self._hall_rearmed.discard(key)
                self._toggle_off_latched_fixed_note(vk, device, raw=raw)
            return True
        if self._is_note_key_active(key):
            return
        if key not in self._hall_rearmed:
            return
        if raw >= self._hall_actuation_raw:
            note = self._note_for_vk(vk, device)
            if note is None:
                return
            self._begin_sounding_note(vk, device, note, hall_raw=True)

    def _log_hall_samples(self) -> None:
        now = hook_clock.perf_counter()
        if now - self._hall_log_last < self._hall_log_interval_s:
            return
        self._hall_log_last = now
        with self._lock:
            held_vks = [vk for (_, vk) in self._held_notes.keys()]
        held_set = set(held_vks)
        parts: list[str] = []
        for vk in held_vks[:8]:
            travel, raw, slot = self._hall_analog.read_travel_detail(vk)
            parts.append(f"0x{vk:02x}:s{slot} r={raw} t={travel:.2f}")
        for vk, raw, travel, motion_ms in self._hall_analog.motion_vks(8):
            if vk in held_set:
                continue
            parts.append(f"0x{vk:02x}:r={raw} t={travel:.2f} m={motion_ms:.0f}ms")
            if len(parts) >= 10:
                break
        if parts:
            self.on_status("  he " + " ".join(parts))

    def _hall_key_has_sensor(self, vk: int) -> bool:
        return (
            self._hall_analog is not None
            and self._hall_analog.read_travel_detail(vk)[2] >= 0
        )

    def _hall_note_off_from_hook(self, vk: int, device: int) -> None:
        """Backup note-off if analog release was missed (hook key-up)."""
        if self._is_latched_fixed_vk(vk):
            return
        if self._hall_analog is not None:
            self._hall_analog.set_key_pressed(vk, False)
        key = (device, vk)
        if not self._is_note_key_active(key):
            return
        raw = 0
        slot = -1
        if self._hall_analog is not None:
            _travel, raw, slot = self._hall_analog.read_travel_detail(vk)
        rel = self._effective_release_raw()
        if slot >= 0 and raw >= self._hall_actuation_raw:
            return
        self._release_note_key(vk, device, raw=raw)
        if slot < 0 or raw <= rel:
            self._hall_rearmed.add(key)

    def _hall_cc_binding_from_config(
        self,
        block: dict | None,
        vk: int,
        default_cc: int,
        vel_block: dict,
    ) -> _HallCcBinding | None:
        return hall_cc_binding_from_config(
            block,
            vk,
            default_cc,
            vel_block,
            hall_rest_raw=self._hall_rest_raw,
            continuous_deadzone=self._continuous_deadzone,
        )

    @staticmethod
    def _hall_cc_value(binding: _HallCcBinding, value: int) -> int:
        return hall_cc_value(binding, value)

    def _hall_pitch_for_vk(self, vk: int) -> _HallPitchBinding | None:
        for binding in self._hall_pitch_bindings:
            if binding.vk == vk:
                return binding
        return None

    def _active_hall_pitch_binding(self) -> _HallPitchBinding | None:
        for binding in self._hall_pitch_poll_order:
            if binding.down:
                return binding
        return None

    def _hall_cc_for_vk(self, vk: int) -> _HallCcBinding | None:
        for binding in self._hall_cc_bindings:
            if binding.vk == vk:
                return binding
        return None

    def _poll_hall_cc(self) -> None:
        if not self._hall_cc_bindings:
            return
        scale = self._hall_analog.travel_scale_max()
        now = hook_clock.monotonic()
        for binding in self._hall_cc_bindings:
            _travel, raw, slot = self._hall_analog.read_travel_detail(binding.vk)
            if binding.mode == "toggle":
                if slot < 0:
                    continue
                rel = self._effective_release_raw()
                if raw <= rel:
                    binding.toggle_rearmed = True
                    if binding.down:
                        hall_binding_release(binding, self._hall_analog)
                elif raw >= self._hall_actuation_raw and binding.toggle_rearmed:
                    binding.toggle_rearmed = False
                    self._hall_binding_set_down(binding)
                    binding.toggle_on = not binding.toggle_on
                    self._send_hall_cc_value(
                        binding, 127 if binding.toggle_on else 0
                    )
                continue
            if binding.mode == "momentary":
                if slot < 0:
                    continue
                rel = self._effective_release_raw()
                if not binding.down:
                    if raw >= self._hall_actuation_raw:
                        self._hall_binding_set_down(binding)
                        self._send_hall_cc_value(binding, 127)
                elif raw <= rel and not self._vk_physical_down(binding.vk):
                    hall_binding_release(binding, self._hall_analog)
                    self._send_hall_cc_value(binding, 0)
                continue
            effective_floor = binding.raw_min + binding.deadzone_raw
            if not binding.down:
                if (
                    binding.frozen_value is not None
                    and not binding.freeze_armed_pickup
                    and now >= binding.freeze_until
                    and raw <= self._hall_release_raw
                ):
                    binding.freeze_armed_pickup = True
                if slot >= 0 and raw > effective_floor and raw > self._hall_release_raw:
                    self._hall_binding_set_down(binding)
                    if binding.frozen_value is None:
                        binding.last_value = -1
                    if binding.vk == VK_SPACE and self._space_is_sustain_control():
                        self._space_cc_sustain_engaged = True
                        self._space_sustain_engaged = True
                else:
                    continue
            if slot < 0:
                if (
                    binding.vk == VK_SPACE
                    and self._hall_analog is not None
                    and self._vk_physical_down(VK_SPACE)
                ):
                    self._hall_analog.set_key_pressed(VK_SPACE, True)
                    _travel, raw, slot = self._hall_analog.read_travel_detail(
                        binding.vk
                    )
                if slot < 0:
                    continue
            mapped, effective_floor = compute_cc_for_binding(
                binding, raw, self._hall_release_raw
            )
            if binding.frozen_value is not None:
                if now >= binding.freeze_until:
                    tol = self._freeze_cc_pickup_tolerance
                    if not binding.freeze_armed_pickup:
                        if abs(mapped - binding.frozen_value) > tol or raw <= self._hall_release_raw:
                            binding.freeze_armed_pickup = True
                    elif abs(mapped - binding.frozen_value) <= tol and raw > self._hall_release_raw:
                        binding.frozen_value = None
                        binding.freeze_until = 0.0
                        binding.freeze_armed_pickup = False
                        if binding.debug or self.debug or self._hall_log:
                            self.on_status(f"  cc{binding.cc_num} pickup={mapped}")
                if binding.frozen_value is not None:
                    if raw <= self._hall_release_raw and not self._vk_physical_down(binding.vk):
                        hall_binding_release(binding, self._hall_analog)
                    continue
            if binding.vk == VK_SPACE and self._space_is_sustain_control():
                self._update_space_cc_sustain_state(mapped)
            if mapped != binding.last_value:
                self._send_cc_binding(binding, mapped)
                binding.last_value = mapped
                if int(binding.cc_num) == 64:
                    self._on_sustain_cc_changed()
                if binding.debug or self.debug or self._hall_log:
                    span = max(1, max(scale, binding.stroke_peak) - effective_floor)
                    t = max(0.0, min(1.0, (raw - effective_floor) / float(span)))
                    self.on_status(
                        f"  cc{binding.cc_num} raw={raw} floor={effective_floor} "
                        f"peak={binding.stroke_peak} scale={scale} t={t:.3f}→{mapped}"
                        f"{' inv' if binding.invert else ''}"
                    )
            if raw <= self._hall_release_raw and not self._vk_physical_down(binding.vk):
                hall_binding_release(binding, self._hall_analog)
                if binding.vk == VK_SPACE and self._space_is_sustain_control():
                    self._space_cc_sustain_engaged = False
                    self._update_space_cc_sustain_state(0)
                if int(binding.cc_num) == 64:
                    self._on_sustain_cc_changed()

    def _apply_whammy_mpe_bend(self, signed_st: float) -> None:
        self._whammy_bend_st = float(signed_st)
        for key in list(self._held_notes) + list(self._sustained):
            ch = self._mpe.channel_for(key)
            if ch is None:
                continue
            base_st = self._voice_bend_st.get(key, 0.0)
            pb = semitones_to_pb(base_st + signed_st, self._mpe_pb_range)
            self.midi.pitch_bend(pb, ch)
        for extras in self._converged_voices.values():
            for _note, ch, alloc_key in extras:
                base_st = self._voice_bend_st.get(alloc_key, 0.0)
                pb = semitones_to_pb(base_st + signed_st, self._mpe_pb_range)
                self.midi.pitch_bend(pb, ch)

    def _emit_pitch_bend_targets(
        self,
        mpe_total_st: float,
        any_mpe_pb: bool,
        ch_totals: dict[int | None, tuple[float, float]],
    ) -> None:
        """Unified pitch-bend output for both HE and non-HE (MPE, dual-channel, or single-channel)."""
        if any_mpe_pb or abs(self._whammy_bend_st) > 1e-6:
            pitch = semitones_to_pb(mpe_total_st, self._mpe_pb_range)
            if abs(mpe_total_st - self._whammy_bend_st) > 1e-4 or pitch != self._last_pitch:
                self._pitch = float(pitch)
                self._apply_whammy_mpe_bend(mpe_total_st)
                self._last_pitch = pitch
        for target_ch, (total_st, pb_rng) in ch_totals.items():
            pitch = PITCH_CENTER if abs(total_st) < 1e-6 else semitones_to_pb(total_st, pb_rng)
            if pitch != self._last_pitch:
                self._pitch = float(pitch)
                channels = (
                    [target_ch]
                    if target_ch is not None
                    else (list(self.midi.channels) if self.dual_channel else [self._lead_channel()])
                )
                for ch in channels:
                    self.midi.pitch_bend(pitch, ch)
                self._last_pitch = pitch

    def _handle_binary_pitch_bend(self, vk: int, is_up: bool) -> None:
        bp = self._remap_pitch_by_vk.get(vk)
        if bp is None:
            return
        bp.down = not is_up
        mpe_total_st = 0.0
        any_mpe_pb = False
        ch_totals: dict[int | None, tuple[float, float]] = {}
        for b in self._hall_pitch_poll_order:
            if not b.down:
                continue
            signed_st = float(b.direction) * float(b.semitones)
            if self.mpe and b.channel is None:
                mpe_total_st += signed_st
                any_mpe_pb = True
            else:
                prev_st, prev_rng = ch_totals.get(b.channel, (0.0, 2.0))
                ch_totals[b.channel] = (prev_st + signed_st, max(prev_rng, float(b.semitones)))
        if bp.channel is not None or not (self.mpe and bp.channel is None):
            if bp.channel not in ch_totals and not (self.mpe and bp.channel is None):
                ch_totals[bp.channel] = (0.0, float(bp.semitones))
        self._emit_pitch_bend_targets(mpe_total_st, any_mpe_pb, ch_totals)
        bp.last_pitch = PITCH_CENTER if is_up else self._last_pitch

    def _poll_hall_pitch(self) -> None:
        if not self._hall_pitch_poll_order:
            return
        for pb in self._hall_pitch_poll_order:
            if pb.fixed_bend or pb.down:
                continue
            _t, pb_raw, pb_slot = self._hall_analog.read_travel_detail(pb.vk)
            pb_floor = pb.raw_min + pb.deadzone_raw
            if pb_slot >= 0 and pb_raw > pb_floor and pb_raw > self._hall_release_raw:
                self._hall_binding_set_down(pb)
                pb.last_pitch = -1

        mpe_total_st = 0.0
        any_mpe_pb = False
        ch_totals: dict[int | None, tuple[float, float]] = {}
        for binding in self._hall_pitch_poll_order:
            if not binding.down:
                continue
            is_mpe_whammy = self.mpe and binding.channel is None
            if binding.fixed_bend:
                signed_st = float(binding.direction) * float(binding.semitones)
            else:
                _travel, raw, slot = self._hall_analog.read_travel_detail(binding.vk)
                if slot < 0:
                    continue
                signed_st, _floor = compute_pitch_semitones_for_binding(
                    binding, raw, self._hall_release_raw
                )
                if raw <= self._hall_release_raw and not self._vk_physical_down(binding.vk):
                    hall_binding_release(binding, self._hall_analog)
            if is_mpe_whammy:
                mpe_total_st += signed_st
                any_mpe_pb = True
            else:
                ch = (
                    binding.channel
                    if binding.channel is not None
                    else self._lead_channel()
                )
                prev_st, prev_rng = ch_totals.get(ch, (0.0, 2.0))
                ch_totals[ch] = (
                    prev_st + signed_st,
                    max(prev_rng, float(binding.semitones)),
                )

        self._emit_pitch_bend_targets(mpe_total_st, any_mpe_pb, ch_totals)

    def _send_hall_cc_value(self, binding: _HallCcBinding, value: int) -> None:
        mapped = self._hall_cc_value(binding, value)
        if mapped == binding.last_value:
            return
        self._send_cc_binding(binding, mapped)
        binding.last_value = mapped

    def _send_hall_pitch_center(self, binding: _HallPitchBinding) -> None:
        if binding.last_pitch == PITCH_CENTER:
            return
        self._pitch = float(PITCH_CENTER)
        if self.mpe and binding.channel is None:
            self._apply_whammy_mpe_bend(0.0)
        else:
            ch = (
                binding.channel
                if binding.channel is not None
                else self._lead_channel()
            )
            self.midi.pitch_bend(PITCH_CENTER, ch)
        self._last_pitch = PITCH_CENTER
        binding.last_pitch = PITCH_CENTER

    def _hall_binding_set_down(self, binding: _HallCcBinding | _HallPitchBinding) -> None:
        hall_binding_set_down(binding, self._hall_analog)

    def _handle_hall_pitch(self, vk: int, is_up: bool) -> bool:
        binding = self._hall_pitch_for_vk(vk)
        if binding is None or not self._hall_reader_ready():
            return False
        if is_up:
            hall_binding_release(binding, self._hall_analog)
            if self._active_hall_pitch_binding() is not None:
                self._poll_hall_pitch()
            else:
                self._send_hall_pitch_center(binding)
            binding.last_pitch = -1
            return True
        self._hall_binding_set_down(binding)
        binding.last_pitch = -1
        return True

    def _handle_hall_cc(self, vk: int, is_up: bool) -> bool:
        binding = self._hall_cc_for_vk(vk)
        if binding is None or not self._hall_reader_ready():
            return False
        if is_up:
            hall_binding_release(binding, self._hall_analog)
            if binding.frozen_value is None:
                self._send_hall_cc_value(binding, 0)
                binding.last_value = -1
            if vk == VK_SPACE and self._space_is_sustain_control():
                self._space_cc_sustain_engaged = False
                self._update_space_cc_sustain_state(0)
            if int(binding.cc_num) == 64:
                self._on_sustain_cc_changed()
            return True
        self._hall_binding_set_down(binding)
        if binding.frozen_value is None:
            binding.last_value = -1
        if vk == VK_SPACE and self._space_is_sustain_control():
            self._space_cc_sustain_engaged = True
            self._space_sustain_engaged = True
        return True

    def _strike_midi_velocity(self, features: StrikeFeatures) -> int:
        return self._cal.midi_velocity(features)

