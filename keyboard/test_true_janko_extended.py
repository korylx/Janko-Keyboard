"""extended_janko + true_janko: compact bottom hand (−oct + whole tone)."""

from keymap import (
    VK_1,
    VK_2,
    VK_A,
    VK_CAPITAL,
    VK_LSHIFT,
    VK_OEM_3,
    VK_Q,
    VK_S,
    VK_Z,
    midi_note,
    offsets_for,
)


def test_extended_true_janko_bottom_hand() -> None:
    o = offsets_for("extended_janko", true_janko=True)
    ej = offsets_for("extended_janko", true_janko=False)
    root = 48
    assert midi_note(VK_OEM_3, root, o) == 48  # C3
    assert midi_note(VK_1, root, o) == midi_note(VK_1, root, ej)  # D3
    assert midi_note(VK_Q, root, o) == midi_note(VK_Q, root, ej)
    assert midi_note(VK_CAPITAL, root, o) == 50  # D3
    assert midi_note(VK_A, root, o) == 52  # E3
    assert midi_note(VK_S, root, o) == 54  # F#3
    assert midi_note(VK_LSHIFT, root, o) == 51  # D#3
    assert midi_note(VK_Z, root, o) == 53  # F3
    assert midi_note(VK_CAPITAL, root, ej) == 60  # C4 on spread extended


def test_janko_true_repeating() -> None:
    o = offsets_for("janko", true_janko=True)
    root = 48
    assert midi_note(VK_A, root, o) == midi_note(VK_1, root, o)
    assert midi_note(VK_S, root, o) == midi_note(VK_2, root, o)
    assert midi_note(VK_Z, root, o) == midi_note(VK_Q, root, o)
    assert midi_note(VK_Q, root, o) == midi_note(VK_1, root, o) + 1
    janko = offsets_for("janko", true_janko=False)
    assert midi_note(VK_A, root, janko) == midi_note(VK_1, root, janko) + 12


if __name__ == "__main__":
    test_extended_true_janko_bottom_hand()
    test_janko_true_repeating()
    print("true_janko ok")
