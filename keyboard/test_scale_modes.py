"""Scale mode pitch-class tests."""

from scale_modes import (
    MODE_UI_CHOICES,
    pitch_classes_in_scale,
    parse_tonic,
)


def test_c_major() -> None:
    assert pitch_classes_in_scale(0, "ionian") == frozenset({0, 2, 4, 5, 7, 9, 11})


def test_a_minor() -> None:
    assert pitch_classes_in_scale(9, "aeolian") == frozenset({9, 11, 0, 2, 4, 5, 7})


def test_a_harmonic_minor() -> None:
    assert pitch_classes_in_scale(9, "harmonic_minor") == frozenset({9, 11, 0, 2, 4, 5, 8})


def test_major_minor_aliases() -> None:
    assert pitch_classes_in_scale(0, "major") == pitch_classes_in_scale(0, "ionian")
    assert pitch_classes_in_scale(0, "minor") == pitch_classes_in_scale(0, "aeolian")


def test_mode_ui_starts_with_natural_major_minor() -> None:
    assert MODE_UI_CHOICES[0][0] == "ionian"
    assert MODE_UI_CHOICES[1][0] == "aeolian"
    assert MODE_UI_CHOICES[2][0] == "harmonic_minor"
    assert MODE_UI_CHOICES[3][0] == "minor_blues"
    assert MODE_UI_CHOICES[6][0] == "major_pentatonic"
    assert MODE_UI_CHOICES[7][0] == "dorian"


def test_a_minor_pentatonic() -> None:
    assert pitch_classes_in_scale(9, "minor_pentatonic") == frozenset({9, 0, 2, 4, 7})


def test_c_major_blues() -> None:
    assert pitch_classes_in_scale(0, "major_blues") == frozenset({0, 2, 3, 4, 7, 9})


def test_parse_tonic() -> None:
    assert parse_tonic("D") == 2
    assert parse_tonic("db") == 1