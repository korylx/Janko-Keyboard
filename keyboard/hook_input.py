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


class InputMixin:
    def _toggle(self) -> None:
        now = hook_clock.perf_counter()
        if now - self._last_toggle < 0.15:
            return
        self._last_toggle = now
        extra_vks = self._extra_vks_no_caps(
            [vk for _dev, vk in self._held_notes]
            + [vk for _dev, vk in self._sustained]
        )
        self.enabled = not self.enabled
        # Ctrl+Shift were delivered to the OS before the arm key armed us; Shift is then
        # a note whose key-up is swallowed, which leaves OS Shift stuck down.
        self._flush_modifiers_to_os()
        self._tgl_lctrl = False
        self._tgl_rctrl = False
        self._tgl_lshift = False
        self._tgl_rshift = False
        if not self.enabled:
            self._high_row_octave_offset = 0
            self._lower_row_octave_offset = 0
            for vk in self._f_hold:
                self._f_hold[vk] = False
            self._silence()
            self._restore_os_keyboard(extra_vks=extra_vks)
        self._emit_status()

    @staticmethod
    def _is_modifier_side(
        vk: int, flags: int, codes: tuple[int, int, int], want_vk: int
    ) -> bool:
        return vk in codes and canonical_modifier_vk(vk, flags) == want_vk

    def _is_left_alt(self, vk: int, flags: int) -> bool:
        return self._is_modifier_side(vk, flags, (VK_MENU, VK_LMENU, VK_RMENU), VK_LMENU)

    def _is_right_alt(self, vk: int, flags: int) -> bool:
        return self._is_modifier_side(vk, flags, (VK_MENU, VK_LMENU, VK_RMENU), VK_RMENU)

    def _any_alt(self) -> bool:
        return self._lalt or self._ralt

    def _track_lr_pair(
        self,
        vk: int,
        flags: int,
        is_up: bool,
        *,
        generic: int,
        left_vk: int,
        right_vk: int,
        left_attr: str,
        right_attr: str,
    ) -> None:
        if vk not in (generic, left_vk, right_vk):
            return
        left_down = getattr(self, left_attr)
        right_down = getattr(self, right_attr)
        for mapped in modifier_event_vks(vk, flags, is_up, left_down, right_down):
            if mapped == left_vk:
                setattr(self, left_attr, not is_up)
            elif mapped == right_vk:
                setattr(self, right_attr, not is_up)

    def _track_toggle_modifiers(self, vk: int, flags: int, is_up: bool) -> None:
        """Hook-visible Ctrl/Shift state for the arm chord (not GetAsyncKeyState)."""
        self._track_lr_pair(
            vk,
            flags,
            is_up,
            generic=VK_CONTROL,
            left_vk=VK_LCONTROL,
            right_vk=VK_RCONTROL,
            left_attr="_tgl_lctrl",
            right_attr="_tgl_rctrl",
        )
        self._track_lr_pair(
            vk,
            flags,
            is_up,
            generic=VK_SHIFT,
            left_vk=VK_LSHIFT,
            right_vk=VK_RSHIFT,
            left_attr="_tgl_lshift",
            right_attr="_tgl_rshift",
        )

    def _hook_tracks_key_down(self, vk: int) -> bool:
        """LL hook key-down state; reliable when GetAsyncKeyState lies under swallow."""
        return vk in self._overlay_down

    def _toggle_chord_modifiers_down(self) -> bool:
        tracked = (self._tgl_lctrl or self._tgl_rctrl) and (
            self._tgl_lshift or self._tgl_rshift
        )
        if tracked:
            return True
        # Tk GUI in this process can leave _tgl_* stale on the first chord after focus;
        # GetKeyState at arm-key time matches physical Ctrl+Shift (not GetAsyncKeyState).
        ctrl, shift = self._modifier_keys_down_sync()
        if ctrl and shift:
            return True
        ctrl, shift = self._modifier_keys_down_keyboard_state()
        return ctrl and shift

    def _handle_arm_chord_key(
        self, vk: int, flags: int, is_up: bool, device: int
    ) -> bool | None:
        """Arm/disarm on Ctrl+Shift+``arm_chord_vk`` (default A). None if not arm key."""
        if vk != self._arm_chord_vk:
            return None
        if is_up:
            if self._swallow_arm_vk_up:
                self._swallow_arm_vk_up = False
                return True
            if self.enabled:
                if vk in self._key_remaps:
                    return self._handle_remapped_key(vk, True, device)
                if vk in self.offsets:
                    return self._handle_mapped_note(vk, True, device)
            return False
        if self._toggle_chord_modifiers_down():
            self._toggle()
            self._swallow_arm_vk_up = True
            return True
        if self.enabled:
            if vk in self._key_remaps:
                return self._handle_remapped_key(vk, False, device)
            if vk in self.offsets:
                return self._handle_mapped_note(vk, False, device)
        return False

    def _handle_overlay_chord_key(
        self, vk: int, _flags: int, is_up: bool, _device: int
    ) -> bool | None:
        """Show/hide overlay map on Ctrl+Shift+M. None if not handled."""
        if vk != 0x4D:  # VK_M
            return None
        if is_up:
            if self._swallow_overlay_vk_up:
                self._swallow_overlay_vk_up = False
                return True
            return None
        if self._toggle_chord_modifiers_down():
            if not self._swallow_overlay_vk_up:
                self.overlay_visible = not self.overlay_visible
            self._swallow_overlay_vk_up = True
            return True
        return None

    def _is_left_ctrl(self, vk: int, flags: int) -> bool:
        return self._is_modifier_side(
            vk, flags, (VK_CONTROL, VK_LCONTROL, VK_RCONTROL), VK_LCONTROL
        )

    def _is_right_ctrl(self, vk: int, flags: int) -> bool:
        return self._is_modifier_side(
            vk, flags, (VK_CONTROL, VK_LCONTROL, VK_RCONTROL), VK_RCONTROL
        )

    def on_raw_key(self, device: int, vk: int, is_up: bool, ext_flags: int) -> None:
        if not self._gui_raw_keyboard:
            return
        flags = int(ext_flags)
        if is_up:
            flags |= LLKHF_UP
        with self._lock:
            if self.debug:
                self.on_status(f"  raw vk={vk:#x} up={is_up} dev={device}")
            self._ingest_key(vk, flags, is_up, 0)

    def _shift_held_for_event(self, device: int) -> tuple[bool, bool]:
        return (
            self._tgl_lshift or (device, VK_LSHIFT) in self._held_notes,
            self._tgl_rshift or (device, VK_RSHIFT) in self._held_notes,
        )

    def _ingest_dedupe_token(self, vk: int, flags: int, is_up: bool) -> tuple[int, bool]:
        """Collapse generic vs left/right modifier VKs from hook vs raw input."""
        vk = int(vk)
        if vk in _MODIFIER_LR or vk in (
            VK_LSHIFT,
            VK_RSHIFT,
            VK_LCONTROL,
            VK_RCONTROL,
            VK_LMENU,
            VK_RMENU,
        ):
            vk = canonical_modifier_vk(vk, flags)
        return vk, bool(is_up)

    def _ingest_key(
        self, vk: int, flags: int, is_up: bool, device: int = 0
    ) -> bool:
        """Single entry for hook + raw; drops duplicate hook/raw delivery."""
        token = self._ingest_dedupe_token(vk, flags, is_up)
        now = hook_clock.perf_counter()
        is_up_b = token[1]
        prev = self._key_ingest_last.get(token)
        if prev is not None and (now - prev[0]) < 0.03:
            return prev[1]
        ate = self._handle_key(vk, flags, is_up, device)
        self._key_ingest_last[token] = (now, ate)
        self._key_ingest_last.pop((token[0], not is_up_b), None)
        if is_up_b or vk not in (VK_MENU, VK_LMENU, VK_RMENU):
            self._reconcile_modifier_hold_from_keyboard()
        return ate

    def _handle_key(self, vk: int, flags: int, is_up: bool, device: int = 0) -> bool:
        self._sync_overlay_down(vk, flags, is_up)
        self._track_toggle_modifiers(vk, flags, is_up)
        arm = self._handle_arm_chord_key(vk, flags, is_up, device)
        if arm is not None:
            return arm
        ov = self._handle_overlay_chord_key(vk, flags, is_up, device)
        if ov is not None:
            return ov
        if not self.enabled:
            return False
        remap_vk = canonical_modifier_vk(vk, flags) if vk in (VK_SHIFT, VK_CONTROL, VK_MENU) else vk
        if remap_vk in self._key_remaps:
            return self._handle_remapped_key(remap_vk, is_up, device)
        if vk in (VK_LWIN, VK_RWIN):
            return self._handle_win(vk, is_up)
        if vk == VK_ESCAPE:
            if self._scale_fun_keys_active():
                return self._handle_scale_fun_note(VK_ESCAPE, is_up, device)
            return self._handle_escape(is_up)
        if self._is_left_alt(vk, flags) or self._is_right_alt(vk, flags):
            return self._handle_alt(vk, flags, is_up)
        if vk in (VK_SHIFT, VK_LSHIFT, VK_RSHIFT):
            left_down, right_down = self._shift_held_for_event(device)
            targets = modifier_event_vks(vk, flags, is_up, left_down, right_down)
            ate = False
            for target in targets:
                if target in self.offsets:
                    ate = self._handle_mapped_note(target, is_up, device) or ate
            if ate:
                return True
        if self._scale_fun_keys_active() and VK_F1 <= vk <= VK_F12:
            self._handle_scale_fun_note(vk, is_up, device)
            return True
        if VK_F1 <= vk <= VK_F12:
            return self._handle_function_key(vk, is_up)
        if self._is_left_ctrl(vk, flags) or self._is_right_ctrl(vk, flags):
            return self._handle_ctrl(vk, flags, is_up)
        if vk in (VK_LEFT, VK_RIGHT, VK_UP, VK_DOWN):
            return self._handle_arrow(vk, is_up, device)
        if vk == VK_SPACE:
            return self._handle_space(is_up, device)
        if vk == VK_FN:
            return self._handle_fn_octave(is_up)
        if vk in self.offsets:
            return self._handle_mapped_note(vk, is_up, device)
        return False

    def _handle_win(self, vk: int, is_up: bool) -> bool:
        """Swallow Win while armed. It is not an octave or bend key."""
        if not self.enabled:
            return False
        if vk == VK_LWIN:
            self._lwin_down = not is_up
        elif vk == VK_RWIN:
            self._rwin_down = not is_up
        else:
            return False
        return True

    def _sync_pitch_binding(self, binding: _HallPitchBinding, active: bool) -> None:
        """Arm or release hall pitch. ``active`` is the held state of that control."""
        if binding.fixed_bend:
            binding.down = active
            if not active:
                self._send_hall_pitch_center(binding)
                binding.last_pitch = -1
            else:
                binding.last_pitch = -1
            return
        if not self._hall_reader_ready():
            return
        if active and not binding.down:
            self._handle_hall_pitch(binding.vk, False)
        elif not active and binding.down:
            self._handle_hall_pitch(binding.vk, True)

    def _handle_fn_octave(self, _is_up: bool) -> bool:
        """Swallow Fn while armed. It has no musical mapping."""
        if not self.enabled:
            return False
        return True

    def _handle_escape(self, is_up: bool) -> bool:
        return self.enabled

    def _handle_scale_fun_note(self, vk: int, is_up: bool, device: int = 0) -> bool:
        if not self._scale_fun_keys_active():
            return False
        idx = scale_fun_degree_index(vk)
        if idx is None:
            return True
        if is_up:
            self._release_note_key(vk, device)
            return True
        number_midis = tuple(
            self._natural_note(vk, device) for vk in COLUMN_NUMBER_VKS
        )
        q_midis = tuple(self._natural_note(vk, device) for vk in COLUMN_Q_VKS)
        note = scale_fun_midi_at_index(
            idx,
            number_midis,
            q_midis,
            tonic_pc=self._scale_tonic_pc,
            mode=self._scale_mode,
        )
        if note is None:
            return True
        return self._handle_note(vk, is_up, device, fixed_note=note)

    def _function_key_edge(self, vk: int, is_up: bool, on_press) -> bool:
        if is_up:
            self._f_hold[vk] = False
            return True
        if self._f_hold[vk]:
            return True
        self._f_hold[vk] = True
        on_press()
        return True

    def _handle_function_key(self, vk: int, is_up: bool) -> bool:
        sf = self._scale_fun_keys_active()
        if sf and VK_F1 <= vk <= VK_F12:
            return True
        if not sf and vk <= VK_F1 + 3:

            def _top_oct() -> None:
                if vk == VK_F1 + 2:
                    self._high_row_octave_offset -= 12
                else:
                    self._high_row_octave_offset += 12
                if self.debug:
                    self.on_status(
                        f"  F{vk - VK_F1 + 1} → top row {self._high_row_octave_offset:+d} (persistent)"
                    )
                self._emit_status()

            return self._function_key_edge(vk, is_up, _top_oct)
        if not sf and vk <= VK_F1 + 5:

            def _bottom_oct() -> None:
                if vk == VK_F1 + 4:
                    self._lower_row_octave_offset -= 12
                else:
                    self._lower_row_octave_offset += 12
                if self.debug:
                    self.on_status(
                        f"  F{vk - VK_F1 + 1} → bottom row {self._lower_row_octave_offset:+d} (persistent)"
                    )
                self._emit_status()

            return self._function_key_edge(vk, is_up, _bottom_oct)
        if not sf and self._hall_enabled and vk in (VK_F1 + 8, VK_F1 + 9):

            def _transpose_step() -> None:
                self.nudge_transpose(-1 if vk == VK_F1 + 8 else 1)

            return self._function_key_edge(vk, is_up, _transpose_step)
        presets = self._velocity_model.presets
        if self._hall_enabled and (vk < VK_F1 + 6 or vk > VK_F1 + 7):
            return True
        if not self._hall_enabled and (vk < VK_F1 + 6 or vk > VK_F1 + 11):
            return True
        preset_index = vk - (VK_F1 + 6)

        def _preset() -> None:
            if preset_index < len(presets):
                self._velocity_model.set_base_level(presets[preset_index])
                self._emit_status()

        return self._function_key_edge(vk, is_up, _preset)

    def _handle_ctrl(self, vk: int, flags: int, is_up: bool) -> bool:
        self._track_lr_pair(
            vk,
            flags,
            is_up,
            generic=VK_CONTROL,
            left_vk=VK_LCONTROL,
            right_vk=VK_RCONTROL,
            left_attr="_lctrl",
            right_attr="_rctrl",
        )
        self._emit_status()
        return True

    def _handle_alt(self, vk: int, flags: int, is_up: bool) -> bool:
        left = self._is_left_alt(vk, flags)
        if is_up:
            swallow = (self._lalt and self._swallow_lalt) or (
                self._ralt and self._swallow_ralt
            )
        else:
            if left and self._lalt:
                return self._swallow_lalt
            if not left and self._ralt:
                return self._swallow_ralt
            eat = self.enabled
            if left:
                self._swallow_lalt = eat
                if self.enabled and self.debug:
                    self.on_status(
                        "  LAlt hold → top rows −12 semitones at note-on"
                    )
            else:
                self._swallow_ralt = eat
        self._track_lr_pair(
            vk,
            flags,
            is_up,
            generic=VK_MENU,
            left_vk=VK_LMENU,
            right_vk=VK_RMENU,
            left_attr="_lalt",
            right_attr="_ralt",
        )
        if is_up:
            if not self._lalt:
                self._swallow_lalt = False
            if not self._ralt:
                self._swallow_ralt = False
        if self.enabled:
            self._emit_status()
        return swallow if is_up else eat

    def _handle_arrow(self, vk: int, is_up: bool, device: int = 0) -> bool:
        if vk == VK_LEFT:
            self._left_arrow = not is_up
            self._emit_status()
            return True
        if is_up:
            return True
        if vk == VK_UP:
            self._octave[device] = self._octave.get(device, 0) + 12
        elif vk == VK_DOWN:
            self._octave[device] = self._octave.get(device, 0) - 12
        self._emit_status()
        return True

    def _top_modifier_down(self) -> tuple[bool, bool]:
        """Left Ctrl −2 oct and Left Alt −1 oct on top hand (key-down only)."""
        if not self.enabled:
            return False, False
        return self._lctrl, self._lalt

    def _f_upper_semitones(self) -> int:
        lctrl, lalt = self._top_modifier_down()
        semi = 0
        if lctrl:
            semi -= 24
        if lalt:
            semi -= 12
        return semi

    def _rctrl_zone_semitones(self) -> int:
        if not self.enabled:
            return 0
        return 12 if self._rctrl else 0

    def _left_arrow_semitones(self) -> int:
        if not self.enabled:
            return 0
        return 24 if self._left_arrow else 0

    def _remap_octave_semitones(self, *, top: bool) -> int:
        if not self.enabled:
            return 0
        total = 0
        want = "top" if top else "bottom"
        for vk in self._remapped_down_vks:
            remap = self._key_remaps.get(vk)
            if remap is None or remap.action != "octave_shift":
                continue
            if remap.target_rows in ("both", want):
                total += int(remap.semitones)
        return total

    def _hold_octave_upper(self) -> int:
        return (
            self._high_row_octave_offset
            + self._f_upper_semitones()
            + self._remap_octave_semitones(top=True)
        )

    def _hold_octave_lower(self) -> int:
        shift = self._lower_row_octave_offset + self._remap_octave_semitones(top=False)
        shift += self._rctrl_zone_semitones()
        shift += self._left_arrow_semitones()
        return shift

    def _hold_octave_status(self) -> str:
        upper = self._hold_octave_upper()
        lower = self._hold_octave_lower()
        if not upper and not lower:
            return ""
        parts: list[str] = []
        if upper:
            labels: list[str] = []
            if self._high_row_octave_offset:
                labels.append(f"F3/F4={self._high_row_octave_offset:+d}")
            lctrl, lalt = self._top_modifier_down()
            if lctrl:
                labels.append("LCtrl")
            if lalt:
                labels.append("LAlt")
            detail = ",".join(labels)
            suffix = f" ({detail})" if detail else ""
            parts.append(f"top={upper:+d}{suffix}")
        if lower or self._lower_row_octave_offset:
            labels = []
            if self._lower_row_octave_offset:
                labels.append(f"F5/F6={self._lower_row_octave_offset:+d}")
            rctrl = self._rctrl_zone_semitones()
            if rctrl:
                labels.append(f"RCtrl{rctrl:+d}")
            if self._left_arrow:
                labels.append("Left+24")
            suffix = f" ({','.join(labels)})" if labels else ""
            parts.append(f"bottom={lower:+d}{suffix}")
        return " hold_oct " + " ".join(parts)

    def _velocity_status(self) -> str:
        m = self._velocity_model
        base = m.level
        alt = m.alt_hold
        alt_note = ""
        if self._lalt or self._ralt:
            d = self._hold_delta(self._lalt, self._ralt)
            alt_note = f" alt_mean={m.effective_mean(d)}"
        preset_note = ""
        if m.presets:
            preset_keys = "F7–F8" if self._hall_enabled else "F7–F12"
            preset_note = f" presets={m.presets} ({preset_keys})"
        if self._hall_enabled:
            he = " on" if self._hall_reader_ready() else " (starting…)"
            note_gate = f"note=raw>={self._hall_actuation_raw}"
            cal = ""
            if self._strike_calibration.enabled and self._strike_calibration.ready():
                c = self._strike_calibration
                cal = f" cal={c.midi_soft}-{c.midi_hard}"
            return f"velocity=strike_mean{cal} {note_gate}{he}"
        if m.mode == "fixed":
            return (
                f"velocity=fixed base={base}{alt_note}{preset_note} "
                f"(altΔ={alt.left}/{alt.right})"
            )
        h = m.humanize
        return (
            f"velocity=humanize base={base} sd={h.sd} corr={h.correlation}{alt_note}{preset_note} "
            f"(altΔ={alt.left}/{alt.right})"
        )

    def _octave_status(self) -> str:
        octs = self._octave.get(0, 0)
        if not octs:
            return ""
        return f" oct={octs // 12:+d}"

    def _emit_status(self) -> None:
        state = "ON" if self.enabled else "OFF"
        self.on_status(
            f"[{state}] layout={self.layout} {self._velocity_status()}"
            f" pitch={self._last_pitch}"
            f" transpose={self._transpose}"
            f"{self._octave_status()}{self._hold_octave_status()}"
            f" pedalL={'on' if self._pedal_low else 'off'}"
            f" pedalH={'on' if self._pedal_high else 'off'}"
        )

