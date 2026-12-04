"""Del / PgUp / PgDn routing labels for overlay + config."""

from __future__ import annotations

from typing import Literal

NavKeyAction = Literal[
    "off",
    "expression",
    "cc",
    "pitch",
    "pitch_up",
    "pitch_down",
]

NAV_KEY_ACTION_CHOICES: tuple[tuple[str, str], ...] = (
    ("off", "Off"),
    ("expression", "Expression"),
    ("cc", "CC"),
    ("pitch_up", "Bend up"),
    ("pitch_down", "Bend down"),
)

ROW_OCTAVE_SEMITONE_CHOICES: tuple[str, ...] = tuple(
    f"{n:+d}" for n in range(-36, 49, 12)
)


def parse_row_octave_ui(label: str) -> int:
    return int(label.strip())


def nav_action_id_from_label(label: str) -> NavKeyAction:
    for aid, name in NAV_KEY_ACTION_CHOICES:
        if name == label:
            return aid  # type: ignore[return-value]
    if label == "Pitch bend":
        return "pitch"
    return "off"


def nav_action_label(action: NavKeyAction) -> str:
    for aid, name in NAV_KEY_ACTION_CHOICES:
        if aid == action:
            return name
    if action == "pitch":
        return "Bend up"
    return "Off"