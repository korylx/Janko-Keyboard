"""Modules the frozen app must include (keep in sync with test_packaging_imports.py)."""

from __future__ import annotations

# Local application modules (flat layout under keyboard/)
APP_MODULES: tuple[str, ...] = (
    "app_runtime",
    "overlay_ui",
    "overlay_remap",
    "overlay_settings",
    "overlay_model",
    "key_remaps",
    "remap_presets",
    "mpe_chord_slide",
    "hook_modifiers",
    "hook",
    "keymap",
    "midi_out",
    "raw_mouse",
    "attackshark_analog",
    "ry5088_stream",
    "ry5088_light",
    "scale_light_worker",
    "scale_rgb",
    "scale_modes",
    "scale_fun_keys",
    "hid_usage_vk",
    "hall_poll_model",
    "hall_expression",
    "hall_calibration_ctl",
    "aftertouch_channel",
    "strike_velocity",
    "strike_estimators",
    "strike_calibration",
    "config_io",
    "travel_curve",
    "velocity_sample",
    "mouse_cc",
)

# Tk / ttk used only from overlay_ui (lazy imports still need hooks for frozen builds)
TK_MODULES: tuple[str, ...] = (
    "tkinter",
    "_tkinter",
    "tkinter.ttk",
    "tkinter.constants",
)

HIDDEN_IMPORTS: list[str] = list(APP_MODULES) + list(TK_MODULES)