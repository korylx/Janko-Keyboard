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


class OverlayMixin:
    def _overlay_highlight_down_vks(
        self, *, space_physical: bool | None = None
    ) -> set[int]:
        """Highlight set for the map UI: hook state only, never MIDI side effects."""
        hall_ready = self._hall_reader_ready()
        down = set(self._overlay_down)
        if self.offsets:
            down.difference_update(self.offsets)
        down.difference_update(_OVERLAY_HALL_VKS)
        down.difference_update(self._remap_cc_by_vk)
        down.difference_update(self._remap_pitch_by_vk)
        for rvk, remap in self._key_remaps.items():
            if remap.action == "fixed_pitch":
                down.discard(rvk)
        if not hall_ready:
            if self._space:
                down.add(VK_SPACE)
            down.update(self._remapped_down_vks)
        for _device, vk in self._held_notes:
            down.add(vk)
        for _device, vk in self._chord_phys_held:
            down.add(vk)
        for _device, vk in self._fret_held_notes:
            down.add(vk)
        down.update(self._strum_down_active)
        for fvk in self._strum_fret_vks:
            f_remap = self._key_remaps.get(fvk)
            if f_remap is not None and f_remap.latch:
                if self._strum_fret_toggled:
                    down.add(fvk)
            elif fvk in self._strum_fret_held:
                down.add(fvk)
        for binding in self._hall_cc_bindings:
            if binding.mode == "toggle":
                if binding.toggle_on:
                    down.add(binding.vk)
                continue
            if not binding.down:
                continue
            if (
                binding.vk == VK_SPACE
                and binding.last_value <= 0
                and not (
                    self._vk_physical_down(VK_SPACE)
                    if space_physical is None
                    else space_physical
                )
            ):
                continue
            down.add(binding.vk)
        for binding in self._hall_pitch_bindings:
            if binding.down:
                down.add(binding.vk)
        if self._lwin_down or self._rwin_down:
            down.add(VK_LWIN)
        return down

    def _overlay_cc_number(self, vk: int) -> int | None:
        binding = self._hall_cc_for_vk(vk)
        if binding is None:
            return None
        return int(binding.cc_num)

    def _overlay_event_vks(self, vk: int, flags: int, is_up: bool) -> tuple[int, ...]:
        if vk in (VK_SHIFT, VK_LSHIFT, VK_RSHIFT):
            return modifier_event_vks(
                vk, flags, is_up, self._tgl_lshift, self._tgl_rshift
            )
        if vk in (VK_CONTROL, VK_LCONTROL, VK_RCONTROL):
            return modifier_event_vks(
                vk, flags, is_up, self._tgl_lctrl, self._tgl_rctrl
            )
        if vk in (VK_MENU, VK_LMENU, VK_RMENU):
            return modifier_event_vks(vk, flags, is_up, self._lalt, self._ralt)
        return (vk,)

    def _sync_overlay_down(self, vk: int, flags: int, is_up: bool) -> None:
        for target in self._overlay_event_vks(vk, flags, is_up):
            if is_up:
                self._overlay_down.discard(target)
            else:
                self._overlay_down.add(target)

