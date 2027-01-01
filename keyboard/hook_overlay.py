"""Extracted KeyboardController methods."""

from __future__ import annotations

from hook_modifiers import (
    VK_CONTROL,
    VK_LCONTROL,
    VK_LMENU,
    VK_LSHIFT,
    VK_LWIN,
    VK_MENU,
    VK_RCONTROL,
    VK_RMENU,
    VK_RSHIFT,
    VK_SHIFT,
    VK_SPACE,
    modifier_event_vks,
)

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

