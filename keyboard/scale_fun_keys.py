"""Esc–F12 bass scale row; tonic anchor on columns ``1|q`` … ``7|u``."""

from __future__ import annotations

from keymap import (
    VK_1,
    VK_2,
    VK_3,
    VK_4,
    VK_5,
    VK_6,
    VK_7,
    VK_Q,
    VK_E,
    VK_R,
    VK_T,
    VK_U,
    VK_W,
    VK_Y,
)
from scale_modes import ordered_pitch_classes

VK_ESCAPE = 0x1B
VK_F1 = 0x70
VK_F12 = 0x7B

SCALE_FUN_SLOT_COUNT = 13
SCALE_FUN_VKS: tuple[int, ...] = (
    VK_ESCAPE,
    VK_F1,
    VK_F1 + 1,
    VK_F1 + 2,
    VK_F1 + 3,
    VK_F1 + 4,
    VK_F1 + 5,
    VK_F1 + 6,
    VK_F1 + 7,
    VK_F1 + 8,
    VK_F1 + 9,
    VK_F1 + 10,
    VK_F1 + 11,
)

COLUMN_NUMBER_VKS: tuple[int, ...] = (
    VK_1,
    VK_2,
    VK_3,
    VK_4,
    VK_5,
    VK_6,
    VK_7,
)
COLUMN_Q_VKS: tuple[int, ...] = (
    VK_Q,
    VK_W,
    VK_E,
    VK_R,
    VK_T,
    VK_Y,
    VK_U,
)
_ANCHOR_COLUMNS = len(COLUMN_NUMBER_VKS)


def scale_fun_degree_index(fun_vk: int) -> int | None:
    if fun_vk == VK_ESCAPE:
        return 0
    if VK_F1 <= fun_vk <= VK_F12:
        return fun_vk - VK_F1 + 1
    return None


def _tonic_anchor(
    number_midis: tuple[int | None, ...],
    q_midis: tuple[int | None, ...],
    tonic_pc: int,
) -> tuple[int, int] | None:
    tonic = int(tonic_pc) % 12
    for i in range(_ANCHOR_COLUMNS):
        for cm in (
            number_midis[i] if i < len(number_midis) else None,
            q_midis[i] if i < len(q_midis) else None,
        ):
            if cm is not None and int(cm) % 12 == tonic:
                return i, int(cm)
    return None


def scale_fun_row_midis(
    number_midis: tuple[int | None, ...],
    q_midis: tuple[int | None, ...] | None = None,
    *,
    tonic_pc: int,
    mode: str,
) -> tuple[int | None, ...]:
    """Ascending scale degrees anchored one octave below the tonic in ``1|q`` … ``7|u``."""
    pcs = ordered_pitch_classes(tonic_pc, mode)
    if not pcs:
        return tuple(None for _ in range(SCALE_FUN_SLOT_COUNT))
    q_row = q_midis if q_midis is not None else tuple(None for _ in range(_ANCHOR_COLUMNS))
    found = _tonic_anchor(number_midis, q_row, tonic_pc)
    if found is not None:
        anchor, anchor_midi = found
        tonic_bass = anchor_midi - 12
    else:
        ref = number_midis[0] if number_midis and number_midis[0] is not None else q_row[0]
        if ref is None:
            return tuple(None for _ in range(SCALE_FUN_SLOT_COUNT))
        anchor = 0
        tonic_bass = ((int(ref) - 12) // 12) * 12 + (int(tonic_pc) % 12)
    n_deg = len(pcs)
    tonic_pc_norm = pcs[0]
    out: list[int | None] = []
    for i in range(SCALE_FUN_SLOT_COUNT):
        oct_shift, deg = divmod(i - anchor, n_deg)
        step = (pcs[deg] - tonic_pc_norm) % 12
        note = tonic_bass + oct_shift * 12 + step
        if 0 <= note <= 127:
            out.append(note)
        else:
            out.append(None)
    return tuple(out)


def scale_fun_midi_at_index(
    index: int,
    number_midis: tuple[int | None, ...],
    q_midis: tuple[int | None, ...] | None = None,
    *,
    tonic_pc: int,
    mode: str,
) -> int | None:
    row = scale_fun_row_midis(
        number_midis, q_midis, tonic_pc=tonic_pc, mode=mode
    )
    if 0 <= index < len(row):
        return row[index]
    return None