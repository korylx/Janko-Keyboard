"""Build per-key RGB blobs from layout + scale (matrix slot order)."""

from __future__ import annotations

from typing import Any

from attackshark_analog import FACTORY_3123
from hid_usage_vk import hid_usage_to_vk
from keymap import apply_bottom_rows_offset, midi_note, offsets_for
from scale_fun_keys import (
    COLUMN_NUMBER_VKS,
    COLUMN_Q_VKS,
    SCALE_FUN_VKS,
    scale_fun_degree_index,
    scale_fun_row_midis,
)
from scale_modes import pitch_classes_in_scale

SLOT_COUNT = 128
RGB_BYTES = SLOT_COUNT * 3
GEN2_RGB_BYTES = 378  # 126 keys × 3

COLOR_IN = (0, 200, 0)
COLOR_OUT = (200, 0, 0)
COLOR_TONIC = (0, 220, 220)
COLOR_OFF = (0, 0, 0)
COLOR_REMAP_MIDI = (40, 140, 255)
COLOR_REMAP_META = (160, 70, 255)
COLOR_REMAP_FREEZE = (210, 225, 255)
COLOR_REMAP_SLIDE = (230, 40, 180)
COLOR_REMAP_GLIDE = (255, 120, 210)
COLOR_REMAP_FIXED_PITCH = (255, 190, 40)
COLOR_REMAP_STRUM_UP = (0, 210, 170)
COLOR_REMAP_STRUM_DOWN = (20, 180, 230)
COLOR_REMAP_STRUM_FRET = (235, 130, 40)

# 8-color palette for CC keys (indexed by cc % 8); avoids Green/Red/Cyan note colors.
# Each entry: (led_rgb, overlay_fill, overlay_edge)
CC_COLOR_PALETTE: tuple[tuple[tuple[int, int, int], str, str], ...] = (
    ((40, 120, 255), "#1b355e", "#4ea8de"),   # 0: Cobalt Blue
    ((255, 185, 0), "#543f14", "#ffd166"),    # 1: Amber / Gold
    ((115, 70, 255), "#2f2259", "#9d7bff"),   # 2: Indigo
    ((255, 110, 20), "#592e16", "#ff8c42"),   # 3: Warm Orange
    ((75, 195, 255), "#1b4559", "#66d1ff"),   # 4: Sky Blue
    ((255, 95, 130), "#592334", "#ff7597"),   # 5: Coral / Salmon
    ((240, 225, 40), "#4d4916", "#f2e85c"),   # 6: Warm Yellow
    ((140, 155, 255), "#2d3359", "#9eb0ff"),  # 7: Periwinkle
)

_ACTION_OVERLAY_COLORS: dict[str, tuple[str, str]] = {
    "fixed_pitch": ("#4f3b12", "#f6bd60"),
    "strum_up": ("#144d43", "#38d9a9"),
    "strum_down": ("#164259", "#4dabf7"),
    "strum_fret": ("#593314", "#ffa94d"),
    "freeze_cc": ("#334154", "#d6e8ff"),
    "chord_slide": ("#5a1e4a", "#ff66cc"),
    "legato_glide": ("#54234a", "#ff99e0"),
    "pitch_bend": ("#1e3a5f", "#4ea8de"),
    "off": ("#242424", "#555555"),
}
_DEFAULT_META_OVERLAY_COLORS = ("#3b2654", "#b388ff")


def remap_led_and_overlay_colors(
    remap: Any,
    *,
    color_off: tuple[int, int, int] = COLOR_OFF,
    color_remap_midi: tuple[int, int, int] = COLOR_REMAP_MIDI,
    color_remap_meta: tuple[int, int, int] = COLOR_REMAP_META,
) -> tuple[tuple[int, int, int], str, str] | None:
    """Return ``(led_rgb, overlay_fill, overlay_edge)`` for a remapped key, or None for pitch."""
    if remap is None:
        return None
    action = getattr(remap, "action", None)
    if action is None and isinstance(remap, dict):
        action = remap.get("action")
    if not action or action == "pitch":
        return None
    if action == "cc":
        cc_raw = getattr(remap, "cc", None)
        if cc_raw is None and isinstance(remap, dict):
            cc_raw = remap.get("cc", 11)
        idx = int(cc_raw or 0) % len(CC_COLOR_PALETTE)
        return CC_COLOR_PALETTE[idx]
    if action == "fixed_pitch":
        return (COLOR_REMAP_FIXED_PITCH, *_ACTION_OVERLAY_COLORS["fixed_pitch"])
    if action == "strum_up":
        return (COLOR_REMAP_STRUM_UP, *_ACTION_OVERLAY_COLORS["strum_up"])
    if action == "strum_down":
        return (COLOR_REMAP_STRUM_DOWN, *_ACTION_OVERLAY_COLORS["strum_down"])
    if action == "strum_fret":
        return (COLOR_REMAP_STRUM_FRET, *_ACTION_OVERLAY_COLORS["strum_fret"])
    if action == "freeze_cc":
        return (COLOR_REMAP_FREEZE, *_ACTION_OVERLAY_COLORS["freeze_cc"])
    if action == "chord_slide":
        return (COLOR_REMAP_SLIDE, *_ACTION_OVERLAY_COLORS["chord_slide"])
    if action == "legato_glide":
        return (COLOR_REMAP_GLIDE, *_ACTION_OVERLAY_COLORS["legato_glide"])
    if action == "pitch_bend":
        return (color_remap_midi, *_ACTION_OVERLAY_COLORS["pitch_bend"])
    if action == "off":
        return (color_off, *_ACTION_OVERLAY_COLORS["off"])
    return (color_remap_meta, *_DEFAULT_META_OVERLAY_COLORS)

OVERLAY_IN = "#1a6b1a"
OVERLAY_OUT = "#6b1a1a"
OVERLAY_TONIC = "#1a8a8a"


def _color_for_note(
    note: int,
    scale: frozenset[int],
    tonic_pc: int,
    *,
    color_in: tuple[int, int, int],
    color_out: tuple[int, int, int],
    color_tonic: tuple[int, int, int],
) -> tuple[int, int, int]:
    pc = note % 12
    if pc == (tonic_pc % 12):
        return color_tonic
    if pc in scale:
        return color_in
    return color_out


def build_scale_rgb_blob(
    *,
    layout: str,
    root_note: int,
    tonic_pc: int,
    mode: str = "ionian",
    transpose: int = 0,
    bottom_rows_semitones: int = 0,
    true_janko: bool = False,
    color_in: tuple[int, int, int] = COLOR_IN,
    color_out: tuple[int, int, int] = COLOR_OUT,
    color_tonic: tuple[int, int, int] = COLOR_TONIC,
    color_off: tuple[int, int, int] = COLOR_OFF,
    color_remap_midi: tuple[int, int, int] = COLOR_REMAP_MIDI,
    color_remap_meta: tuple[int, int, int] = COLOR_REMAP_META,
    scale_fun_keys: bool = False,
    key_remaps: dict[int, Any] | None = None,
) -> bytearray:
    """384-byte buffer (128 slots). Gen2 upload uses the first 378 bytes."""
    scale = pitch_classes_in_scale(tonic_pc, mode)
    offsets = offsets_for(layout, true_janko=true_janko)
    offsets = apply_bottom_rows_offset(offsets, layout, bottom_rows_semitones)
    fun_row: tuple[int | None, ...] | None = None
    if scale_fun_keys:
        number_midis = tuple(
            midi_note(COLUMN_NUMBER_VKS[i], root_note, offsets, transpose)
            for i in range(len(COLUMN_NUMBER_VKS))
        )
        q_midis = tuple(
            midi_note(COLUMN_Q_VKS[i], root_note, offsets, transpose)
            for i in range(len(COLUMN_Q_VKS))
        )
        fun_row = scale_fun_row_midis(
            number_midis, q_midis, tonic_pc=tonic_pc, mode=mode
        )
    blob = bytearray(RGB_BYTES)
    for slot in range(SLOT_COUNT):
        usage = FACTORY_3123[slot]
        rgb = color_off
        if usage:
            vk = hid_usage_to_vk(usage)
            if vk is not None:
                remap = key_remaps.get(vk) if key_remaps else None
                resolved = remap_led_and_overlay_colors(
                    remap,
                    color_off=color_off,
                    color_remap_midi=color_remap_midi,
                    color_remap_meta=color_remap_meta,
                )
                if resolved is not None:
                    rgb = resolved[0]
                else:
                    note = _scale_highlight_note(
                        vk,
                        root_note=root_note,
                        offsets=offsets,
                        transpose=transpose,
                        tonic_pc=tonic_pc,
                        mode=mode,
                        scale_fun_keys=scale_fun_keys,
                        fun_row=fun_row,
                    )
                    if note is not None and 0 <= note <= 127:
                        rgb = _color_for_note(
                            note,
                            scale,
                            tonic_pc,
                            color_in=color_in,
                            color_out=color_out,
                            color_tonic=color_tonic,
                        )
                        if scale_fun_keys and scale_fun_degree_index(vk) is not None:
                            if note % 12 == tonic_pc % 12:
                                rgb = color_tonic
                            else:
                                rgb = color_in
        base = slot * 3
        blob[base : base + 3] = bytes(rgb)
    return blob


def _scale_highlight_note(
    vk: int,
    *,
    root_note: int,
    offsets: dict[int, int],
    transpose: int,
    tonic_pc: int,
    mode: str,
    scale_fun_keys: bool,
    fun_row: tuple[int | None, ...] | None = None,
) -> int | None:
    """MIDI pitch for scale RGB: layout keys or Esc–F6 in-scale row."""
    del tonic_pc, mode
    if scale_fun_keys and fun_row is not None:
        idx = scale_fun_degree_index(vk)
        if idx is not None and 0 <= idx < len(fun_row):
            return fun_row[idx]
    if vk not in offsets:
        return None
    return midi_note(vk, root_note, offsets, transpose)


def static_midi_for_vk(
    vk: int,
    *,
    layout: str,
    root_note: int,
    transpose: int = 0,
    octave: int = 0,
    bottom_rows_semitones: int = 0,
    true_janko: bool = False,
) -> int | None:
    """Layout pitch without hold modifiers (plan: static scale highlight)."""
    offsets = offsets_for(layout, true_janko=true_janko)
    offsets = apply_bottom_rows_offset(offsets, layout, bottom_rows_semitones)
    return midi_note(vk, root_note, offsets, transpose + octave)


def overlay_scale_fills(
    *,
    layout: str,
    root_note: int,
    tonic_pc: int,
    mode: str,
    transpose: int = 0,
    octave: int = 0,
    bottom_rows_semitones: int = 0,
    overlay_tonic: str = OVERLAY_TONIC,
    scale_fun_keys: bool = False,
    true_janko: bool = False,
) -> dict[int, str]:
    """VK → fill hex for in/out scale keys; omits non-note keys."""
    scale = pitch_classes_in_scale(tonic_pc, mode)
    tonic = tonic_pc % 12
    offsets = offsets_for(layout, true_janko=true_janko)
    offsets = apply_bottom_rows_offset(offsets, layout, bottom_rows_semitones)
    shift = transpose + octave
    fun_row: tuple[int | None, ...] | None = None
    if scale_fun_keys:
        number_midis = tuple(
            midi_note(COLUMN_NUMBER_VKS[i], root_note, offsets, shift)
            for i in range(len(COLUMN_NUMBER_VKS))
        )
        q_midis = tuple(
            midi_note(COLUMN_Q_VKS[i], root_note, offsets, shift)
            for i in range(len(COLUMN_Q_VKS))
        )
        fun_row = scale_fun_row_midis(
            number_midis, q_midis, tonic_pc=tonic_pc, mode=mode
        )
    out: dict[int, str] = {}
    vks = set(offsets)
    if scale_fun_keys:
        vks.update(SCALE_FUN_VKS)
    for vk in vks:
        note = _scale_highlight_note(
            vk,
            root_note=root_note,
            offsets=offsets,
            transpose=shift,
            tonic_pc=tonic_pc,
            mode=mode,
            scale_fun_keys=scale_fun_keys,
            fun_row=fun_row,
        )
        if note is None:
            continue
        pc = note % 12
        is_fun = scale_fun_keys and scale_fun_degree_index(vk) is not None
        if pc == tonic:
            out[vk] = overlay_tonic
        elif pc in scale or is_fun:
            out[vk] = OVERLAY_IN
        else:
            out[vk] = OVERLAY_OUT
    return out


def parse_rgb_triple(value: object, default: tuple[int, int, int]) -> tuple[int, int, int]:
    if not isinstance(value, (list, tuple)) or len(value) != 3:
        return default
    try:
        return (int(value[0]), int(value[1]), int(value[2]))
    except (TypeError, ValueError):
        return default


def blob_stats(blob: bytes | bytearray) -> dict[str, int]:
    ins = outs = offs = 0
    for slot in range(SLOT_COUNT):
        r, g, b = blob[slot * 3], blob[slot * 3 + 1], blob[slot * 3 + 2]
        if (r, g, b) == COLOR_OFF:
            offs += 1
        elif g > r and g > b:
            ins += 1
        elif r > g and r > b:
            outs += 1
        else:
            offs += 1
    return {"in_scale": ins, "out_of_scale": outs, "off": offs}