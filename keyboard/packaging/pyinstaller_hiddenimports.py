"""Modules the frozen app must include (keep in sync with test_packaging_imports.py)."""

from __future__ import annotations

# Local application modules (flat layout under keyboard/)
APP_MODULES: tuple[str, ...] = (
    "app_runtime",
    "overlay_ui",
    "overlay_remap",
    "overlay_settings",
    "overlay_model",
    "qt_theme",
    "settings_reset",
    "setup_wizard",
    "status_sink",
    "single_instance",
    "key_remaps",
    "remap_presets",
    "mpe_chord_slide",
    "strum",
    "hook_modifiers",
    "hook_clock",
    "hook_expression",
    "hook_hall",
    "hook_input",
    "hook_notes",
    "hook_overlay",
    "hook_remap",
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

# PySide6 GUI modules (lazy imports inside overlay_* still need hooks for frozen builds)
UI_MODULES: tuple[str, ...] = (
    "PySide6",
    "PySide6.QtCore",
    "PySide6.QtGui",
    "PySide6.QtWidgets",
    "PySide6.QtSvg",
)

HIDDEN_IMPORTS: list[str] = list(APP_MODULES) + list(UI_MODULES)
