"""Pitch-class sets for named modes (tonic = 0..11 = C..B)."""

from __future__ import annotations

IONIAN = (0, 2, 4, 5, 7, 9, 11)
AEOLIAN = (0, 2, 3, 5, 7, 8, 10)
HARMONIC_MINOR = (0, 2, 3, 5, 7, 8, 11)
DORIAN = (0, 2, 3, 5, 7, 9, 10)
PHRYGIAN = (0, 1, 3, 5, 7, 8, 10)
LYDIAN = (0, 2, 4, 6, 7, 9, 11)
MIXOLYDIAN = (0, 2, 4, 5, 7, 9, 10)
LOCRIAN = (0, 1, 3, 5, 6, 8, 10)
MINOR_PENTATONIC = (0, 3, 5, 7, 10)
MAJOR_PENTATONIC = (0, 2, 4, 7, 9)
MINOR_BLUES = (0, 3, 5, 6, 7, 10)
MAJOR_BLUES = (0, 2, 3, 4, 7, 9)

_MODES: dict[str, tuple[int, ...]] = {
    "ionian": IONIAN,
    "major": IONIAN,
    "aeolian": AEOLIAN,
    "minor": AEOLIAN,
    "natural_minor": AEOLIAN,
    "harmonic_minor": HARMONIC_MINOR,
    "minor_pentatonic": MINOR_PENTATONIC,
    "major_pentatonic": MAJOR_PENTATONIC,
    "minor_blues": MINOR_BLUES,
    "major_blues": MAJOR_BLUES,
    "dorian": DORIAN,
    "phrygian": PHRYGIAN,
    "lydian": LYDIAN,
    "mixolydian": MIXOLYDIAN,
    "locrian": LOCRIAN,
}

_TONIC_NAMES = ("C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B")
_TONIC_FLATS = ("C", "Db", "D", "Eb", "E", "F", "Gb", "G", "Ab", "A", "Bb", "B")

# Overlay dropdown order (value, label).
MODE_UI_CHOICES: tuple[tuple[str, str], ...] = (
    ("ionian", "Natural major"),
    ("aeolian", "Natural minor"),
    ("harmonic_minor", "Harmonic minor"),
    ("minor_blues", "Minor blues"),
    ("major_blues", "Major blues"),
    ("minor_pentatonic", "Minor pentatonic"),
    ("major_pentatonic", "Major pentatonic"),
    ("dorian", "Dorian"),
    ("phrygian", "Phrygian"),
    ("lydian", "Lydian"),
    ("mixolydian", "Mixolydian"),
    ("locrian", "Locrian"),
)

TONIC_UI_CHOICES: tuple[str, ...] = _TONIC_NAMES


def tonic_ui_choices(sharps_as_flats: bool = False) -> tuple[str, ...]:
    return _TONIC_FLATS if sharps_as_flats else _TONIC_NAMES


def parse_tonic(name: str) -> int:
    key = name.strip().replace("♯", "#").replace("♭", "b").upper()
    flats = {"DB": 1, "EB": 3, "GB": 6, "AB": 8, "BB": 10, "CB": 11, "FB": 4}
    if key in flats:
        return flats[key]
    if key not in _TONIC_NAMES:
        raise ValueError(f"Unknown tonic {name!r}")
    return _TONIC_NAMES.index(key)


def pitch_classes_in_scale(tonic_pc: int, mode: str = "ionian") -> frozenset[int]:
    steps = _MODES.get(mode.strip().lower())
    if steps is None:
        known = ", ".join(sorted(_MODES))
        raise ValueError(f"Unknown mode {mode!r}. Use one of: {known}")
    tonic = int(tonic_pc) % 12
    return frozenset((tonic + step) % 12 for step in steps)


def ordered_pitch_classes(tonic_pc: int, mode: str = "ionian") -> tuple[int, ...]:
    """Scale degrees in order as pitch classes 0..11 (tonic-relative steps from _MODES)."""
    steps = _MODES.get(mode.strip().lower())
    if steps is None:
        known = ", ".join(sorted(_MODES))
        raise ValueError(f"Unknown mode {mode!r}. Use one of: {known}")
    tonic = int(tonic_pc) % 12
    return tuple((tonic + step) % 12 for step in steps)
