"""Build per-key RGB blobs from layout + scale (matrix slot order)."""

from __future__ import annotations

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
    scale_fun_keys: bool = False,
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