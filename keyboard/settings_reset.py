"""Headless reset defaults and application for SettingsWindow sections."""

from __future__ import annotations

from typing import Any


SETTINGS_DEFAULTS: dict[str, dict[str, Any]] = {
    "MIDI": {
        "port": "Linear QWERTY MIDI", "channel": 0, "dual_channel": False,
        "high_rows": 1, "mpe": True, "mpe_pb_range": 48,
    },
    "Window": {"always_on_top": False, "start_armed": True, "sharps_as_flats": True},
    "Expression": {
        "aftertouch": True, "channel_at": False, "deadzone": 0.4, "at_start_pct": 20, "at_end_pct": 100,
        "chord_slide_ms": 100, "chord_slide_smooth_ms": 30, "legato_glide_grace_ms": 200,
        "legato_glide_finish_on_release": True,
        "freeze_cc_grace_ms": 300, "freeze_cc_pickup_tolerance": 10,
        "strum_fast_ms": 10, "strum_slow_ms": 85,
        "strum_auto_fret_grace_ms": 100,
        "strum_silent_fret": False,
        "continuous_deadzone": 0.1,
        "space_enabled": True, "space_invert": False,
        "hall_enabled": True, "manual_kb_rgb": False,
    },
    "Non-HE Velocity": {
        "mode": "humanize", "baseline": 80, "sd": 12.0, "correlation": 0.25,
    },
    "Layout": {"high_octave": 0, "low_octave": 0},
    "Remap keys": {},
    "Strike velocity": {
        "actuation_raw": 77, "stroke_max_ms": 200, "cal_enabled": True,
        "midi_soft": 1, "midi_hard": 127,
        "knots": (
            (3.291, 1),
            (5.456, 14),
            (7.164, 28),
            (9.622, 39),
            (10.974, 50),
            (14.466, 60),
            (17.766, 68),
            (21.844, 75),
            (26.943, 84),
            (41.365, 96),
            (65.403, 107),
            (240.837, 127),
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
            controller.set_mpe_enabled(d["mpe"])
            controller.set_mpe_pb_range(d["mpe_pb_range"])
        elif name == "Window":
            controller.set_overlay_always_on_top(d["always_on_top"])
            controller.set_start_armed_pref(d["start_armed"])
            controller.set_sharps_as_flats(d["sharps_as_flats"])
        elif name == "Expression":
            controller.set_aftertouch_enabled(d["aftertouch"])
            controller.set_channel_at_enabled(d["channel_at"])
            controller.set_aftertouch_deadzone(d["deadzone"])
            controller.set_aftertouch_start_pct(d["at_start_pct"])
            controller.set_aftertouch_end_pct(d["at_end_pct"])
            controller.set_chord_slide_ms(d["chord_slide_ms"])
            controller.set_chord_slide_smooth_ms(d["chord_slide_smooth_ms"])
            controller.set_legato_glide_grace_ms(d["legato_glide_grace_ms"])
            controller.set_legato_glide_finish_on_release(
                d["legato_glide_finish_on_release"]
            )
            controller.set_freeze_cc_grace_ms(d["freeze_cc_grace_ms"])
            controller.set_freeze_cc_pickup_tolerance(d["freeze_cc_pickup_tolerance"])
            controller.set_strum_fast_ms(d["strum_fast_ms"])
            controller.set_strum_slow_ms(d["strum_slow_ms"])
            controller.set_strum_auto_fret_grace_ms(d["strum_auto_fret_grace_ms"])
            controller.set_strum_silent_fret(d["strum_silent_fret"])
            controller.set_continuous_deadzone(d["continuous_deadzone"])
            controller.set_space_pedal_enabled(d["space_enabled"])
            controller.set_space_pedal_invert(d["space_invert"])
            controller.set_hall_enabled(d["hall_enabled"])
            controller.set_manual_kb_rgb(d["manual_kb_rgb"])
        elif name == "Non-HE Velocity":
            controller.set_non_he_velocity_settings(
                mode=d["mode"],
                baseline=d["baseline"],
                sd=d["sd"],
                correlation=d["correlation"],
            )
        elif name == "Layout":
            controller.set_high_row_octave_offset(d["high_octave"])
            controller.set_lower_row_octave_offset(d["low_octave"])
        elif name == "Remap keys":
            controller.reset_default_key_remaps()
        elif name == "Strike velocity":
            controller.clear_strike_calibration_clusters()
            controller.cancel_strike_calibration_sweep()
            controller.set_hall_actuation_raw(d["actuation_raw"])
            controller.set_stroke_max_ms(d["stroke_max_ms"])
            controller.set_strike_calibration_midi(
                midi_soft=d["midi_soft"], midi_hard=d["midi_hard"]
            )
            controller.set_strike_calibration_knots(d["knots"])
            controller.set_strike_calibration_enabled(d["cal_enabled"])
    return names


def apply_first_launch_defaults(
    controller: Any, *, hall_hardware_ready: bool
) -> None:
    """Apply default settings on first launch, choosing HE or Non-HE preset."""
    apply_settings_reset(controller)
    controller.set_mpe_enabled(True)
    try:
        from remap_presets import (
            BUILTIN_PRESET_DEFAULT,
            BUILTIN_PRESET_HE,
            builtin_presets,
            load_remap_preset,
        )

        if hall_hardware_ready:
            try:
                remaps = load_remap_preset("Hall-Effect Default")
            except Exception:
                remaps = builtin_presets()[BUILTIN_PRESET_HE]
        else:
            try:
                remaps = load_remap_preset("Non-Hall Effect default")
            except Exception:
                remaps = builtin_presets()[BUILTIN_PRESET_DEFAULT]
        controller.set_key_remaps(remaps)
    except Exception:
        controller.reset_default_key_remaps()
