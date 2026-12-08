"""Headless reset defaults and application for SettingsWindow sections."""

from __future__ import annotations

from typing import Any

from overlay_model import VK_DELETE, VK_NEXT, VK_PRIOR


SETTINGS_DEFAULTS: dict[str, dict[str, Any]] = {
    "MIDI": {
        "port": "loopMIDI Port", "channel": 0, "dual_channel": True,
        "high_rows": 1, "space_both": True,
    },
    "Window": {"always_on_top": False, "start_armed": True, "sharps_as_flats": False},
    "Expression": {
        "aftertouch": True, "deadzone": 0.4, "space_enabled": True,
        "space_invert": False,
    },
    "Layout": {"high_octave": 0, "low_octave": 0},
    "Navigation keys": {
        "delete": "expression", "page_up": "pitch_up", "page_down": "pitch_down",
        "delete_cc": 11, "page_up_cc": 12, "page_down_cc": 13,
    },
    "Strike velocity": {
        "actuation_raw": 150, "stroke_max_ms": 200, "cal_enabled": False,
        "midi_soft": 15, "midi_hard": 127,
        "knots": (
            (3.568, 15),
            (21.977, 38),
            (28.893, 56),
            (36.952, 74),
            (54.24, 91),
            (83.467, 105),
            (167.843, 127),
        ),
    },
}


def apply_settings_reset(controller: Any, panel: str | None = None) -> tuple[str, ...]:
    """Apply one SettingsWindow section or all sections using controller APIs."""
    names = tuple(SETTINGS_DEFAULTS) if panel is None else (panel,)
    if any(name not in SETTINGS_DEFAULTS for name in names):
        raise ValueError(f"Unknown settings panel: {panel}")
    for name in names:
        d = SETTINGS_DEFAULTS[name]
        if name == "MIDI":
            controller.set_midi_port_name(d["port"])
            controller.set_midi_channel(d["channel"])
            controller.set_dual_channel(d["dual_channel"])
            controller.set_channel_high_rows(d["high_rows"])
            controller.set_space_sustain_both(d["space_both"])
        elif name == "Window":
            controller.set_overlay_always_on_top(d["always_on_top"])
            controller.set_start_armed_pref(d["start_armed"])
            controller.set_sharps_as_flats(d["sharps_as_flats"])
        elif name == "Expression":
            controller.set_aftertouch_enabled(d["aftertouch"])
            controller.set_aftertouch_deadzone(d["deadzone"])
            controller.set_space_pedal_enabled(d["space_enabled"])
            controller.set_space_pedal_invert(d["space_invert"])
        elif name == "Layout":
            controller.set_high_row_octave_offset(d["high_octave"])
            controller.set_lower_row_octave_offset(d["low_octave"])
        elif name == "Navigation keys":
            for vk, action, cc in (
                (VK_DELETE, d["delete"], d["delete_cc"]),
                (VK_PRIOR, d["page_up"], d["page_up_cc"]),
                (VK_NEXT, d["page_down"], d["page_down_cc"]),
            ):
                controller.set_nav_cc_number(vk, cc)
                controller.set_nav_key_action(vk, action)
        elif name == "Strike velocity":
            controller.set_hall_actuation_raw(d["actuation_raw"])
            controller.set_stroke_max_ms(d["stroke_max_ms"])
            controller.set_strike_calibration_midi(
                midi_soft=d["midi_soft"], midi_hard=d["midi_hard"]
            )
            controller.set_strike_calibration_knots(d["knots"])
            controller.set_strike_calibration_enabled(d["cal_enabled"])
    return names
