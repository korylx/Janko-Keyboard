"""musescore layout: four-row janko, bottom hand +12."""

from keymap import (
    VK_1,
    VK_7,
    VK_A,
    VK_Q,
    VK_TAB,
    VK_Z,
    midi_note,
    offsets_for,
)


def test_musescore_octave_repeat() -> None:
    o = offsets_for("musescore")
    root = 48
    assert midi_note(VK_A, root, o) == midi_note(VK_1, root, o) + 12
    assert midi_note(VK_7, root, o) == midi_note(VK_1, root, o) + 12
    assert midi_note(VK_A, root, o) == midi_note(VK_7, root, o)
    assert midi_note(VK_Z, root, o) == midi_note(VK_Q, root, o) + 12
    assert midi_note(VK_Q, root, o) + 12 == midi_note(VK_Z, root, o)
    assert VK_TAB not in o


def test_musescore_matches_janko_spacing() -> None:
    j = offsets_for("janko")
    m = offsets_for("musescore")
    assert j == m


if __name__ == "__main__":
    test_musescore_octave_repeat()
    test_musescore_matches_janko_spacing()
    print("musescore ok")
