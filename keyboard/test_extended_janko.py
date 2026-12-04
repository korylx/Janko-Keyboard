"""extended_janko layout: root on grave, continuous upward lattice."""

from keymap import (
    VK_1,
    VK_6,
    VK_7,
    VK_8,
    VK_A,
    VK_BACK,
    VK_CAPITAL,
    VK_H,
    VK_OEM_3,
    VK_OEM_5,
    VK_OEM_PLUS,
    VK_Q,
    VK_RETURN,
    VK_RSHIFT,
    VK_TAB,
    VK_W,
    midi_note,
    lower_octave_shift_vks_for,
    apply_bottom_rows_offset,
    offsets_for,
    upper_octave_shift_vks_for,
)


def test_extended_anchors() -> None:
    o = offsets_for("extended_janko")
    root = 48
    assert midi_note(VK_OEM_3, root, o) == 48  # C3
    assert midi_note(VK_TAB, root, o) == 49  # C#3
    assert midi_note(VK_1, root, o) == 50  # D3
    assert midi_note(VK_Q, root, o) == 51  # D#3
    assert midi_note(VK_8, root, o) == 64  # E4
    assert midi_note(VK_W, root, o) == 53  # F3
    assert midi_note(VK_6, root, o) == 60  # C4
    assert midi_note(VK_CAPITAL, root, o) == 60  # C4 unison 6
    assert midi_note(VK_OEM_PLUS, root, o) == 72  # C5
    assert midi_note(VK_H, root, o) == 72  # C5 unison =
    assert midi_note(VK_BACK, root, o) == 74  # D5
    assert midi_note(VK_OEM_5, root, o) == 75  # D#5
    assert midi_note(VK_RETURN, root, o) == 84  # C6
    assert midi_note(VK_RSHIFT, root, o) == 83  # B5


def test_octave_shift_row_bands() -> None:
    upper = upper_octave_shift_vks_for("extended_janko")
    lower = lower_octave_shift_vks_for("extended_janko")
    assert VK_OEM_3 in upper and VK_Q in upper and VK_1 in upper
    assert VK_A in lower and VK_CAPITAL in lower
    assert VK_A not in upper and VK_OEM_3 not in lower
    from keymap import HIGH_ROW_VKS, LOW_ROW_VKS

    assert upper_octave_shift_vks_for("janko") == LOW_ROW_VKS
    assert lower_octave_shift_vks_for("janko") == HIGH_ROW_VKS


def test_bottom_rows_semitones_offset() -> None:
    o = offsets_for("extended_janko")
    shifted = apply_bottom_rows_offset(o, "extended_janko", 2)
    root = 48
    assert midi_note(VK_A, root, o) == 62
    assert midi_note(VK_A, root, shifted) == 64
    assert midi_note(VK_1, root, o) == midi_note(VK_1, root, shifted)
    assert midi_note(VK_CAPITAL, root, shifted) == midi_note(VK_6, root, o) + 2


def test_extended_differs_from_janko() -> None:
    ej = offsets_for("extended_janko")
    j = offsets_for("janko")
    root = 48
    assert midi_note(VK_TAB, root, ej) != midi_note(VK_TAB, root, j)
    assert midi_note(VK_A, root, ej) != midi_note(VK_A, root, j)


if __name__ == "__main__":
    test_extended_anchors()
    test_octave_shift_row_bands()
    test_bottom_rows_semitones_offset()
    test_extended_differs_from_janko()
    print("extended_janko ok")
