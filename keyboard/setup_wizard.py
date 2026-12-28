"""Unified 3-step interactive setup guide and Windows MIDI Services check (PySide6)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from midi_out import VIRTUAL_PORT_NAME, canonical_port_name
from qt_theme import (
    ACTION_FG,
    ARMED_FG,
    DARK_QSS,
    DISARMED_FG,
    MUTED_FG,
    STATUS_FG,
    set_dark_title_bar,
)


def _doc_image_path(filename: str) -> Path | None:
    here = Path(__file__).resolve().parent
    for candidate in (
        here / "docs" / filename,
        here.parent / "docs" / filename,
    ):
        if candidate.is_file():
            return candidate
    return None


def _available_ports() -> list[str]:
    from midi_out import list_outputs

    return [name for _, name in list_outputs()]


def _midi_ready_error() -> str | None:
    from midi_out import probe_windows_midi_services

    try:
        probe_windows_midi_services()
    except RuntimeError as exc:
        return str(exc)
    return None


def _write_cfg(cfg: dict[str, Any] | None, config_path: Path | None) -> None:
    if cfg is None or config_path is None:
        return
    try:
        config_path.write_text(json.dumps(cfg, indent=2) + "\n", encoding="utf-8")
    except OSError:
        pass


def ensure_midi_port_or_prompt(
    cfg: dict[str, Any], config_path: Path
) -> tuple[bool, str | None]:
    """Ensure Windows MIDI Services can publish the app device; run Setup Guide if needed.

    Returns ``(ok_to_launch, wizard_outcome)`` where ``wizard_outcome`` is
    ``None`` if MIDI was already ready, or ``"arm"`` / ``"disarmed"`` if
    the unified 3-step wizard already ran pre-launch.
    """
    want_port = canonical_port_name(cfg.get("port"))
    if cfg.get("port") != want_port:
        cfg["port"] = want_port
        _write_cfg(cfg, config_path)

    if _midi_ready_error() is None:
        return (True, None)

    from PySide6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication([])
    app.setStyleSheet(DARK_QSS)
    outcome = show_setup_wizard(
        None,
        None,
        first_launch=True,
        cfg=cfg,
        config_path=config_path,
        require_port=True,
    )
    if outcome == "quit":
        return (False, "quit")
    return (True, outcome)


def show_setup_wizard(
    parent: Any,
    controller: Any | None,
    *,
    first_launch: bool = False,
    cfg: dict[str, Any] | None = None,
    config_path: Path | None = None,
    require_port: bool = False,
) -> str:
    """Open the unified 3-step interactive setup guide.

    Returns ``"arm"``, ``"disarmed"``, ``"done"``, or ``"quit"``.
    """
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QPixmap
    from PySide6.QtWidgets import (
        QComboBox,
        QDialog,
        QHBoxLayout,
        QLabel,
        QPushButton,
        QStackedWidget,
        QVBoxLayout,
        QWidget,
    )

    dlg = QDialog(parent)
    dlg.setWindowTitle("Linear QWERTY MIDI — Setup Guide")
    dlg.setMinimumWidth(520)
    lay = QVBoxLayout(dlg)
    lay.setSpacing(10)

    step_lbl = QLabel("")
    step_lbl.setStyleSheet(f"color: {ACTION_FG}; font-weight: bold;")
    lay.addWidget(step_lbl)

    stack = QStackedWidget()
    lay.addWidget(stack)

    port_ready = {"v": not require_port}

    # --- Step 1: Windows MIDI Services virtual device ---
    p1 = QWidget()
    p1_lay = QVBoxLayout(p1)
    p1_lay.setSpacing(8)
    p1_title = QLabel("Step 1 of 3 — MIDI device")
    p1_title.setStyleSheet("font-weight: bold; font-size: 10.5pt;")
    p1_lay.addWidget(p1_title)
    p1_desc = QLabel(
        "This app publishes its own MIDI device named "
        f"'{VIRTUAL_PORT_NAME}'. No separate MIDI cable or loopback install is needed.\n"
        "1. Use 64-bit Windows 11 25H2 or later, with Windows Update current.\n"
        "2. Leave Windows MIDI in the normal Windows MIDI Services mode "
        "(not Legacy MIDI mode).\n"
        "3. Click 'Re-check' below. The device appears in your DAW while this app is running."
    )
    p1_desc.setWordWrap(True)
    p1_desc.setStyleSheet(f"color: {STATUS_FG};")
    p1_lay.addWidget(p1_desc)

    p1_port_row = QHBoxLayout()
    p1_port_row.addWidget(QLabel("Port:"))
    p1_port_box = QComboBox()
    p1_port_box.setMinimumWidth(220)
    p1_port_row.addWidget(p1_port_box, stretch=1)
    p1_recheck = QPushButton("Re-check")
    p1_port_row.addWidget(p1_recheck)
    p1_lay.addLayout(p1_port_row)

    p1_status = QLabel("")
    p1_status.setWordWrap(True)
    p1_lay.addWidget(p1_status)
    p1_lay.addStretch(1)

    # --- Step 2: DAW Settings ---
    p2 = QWidget()
    p2_lay = QVBoxLayout(p2)
    p2_lay.setSpacing(8)
    p2_title = QLabel("Step 2 of 3 — DAW Settings (Ableton Live, etc.)")
    p2_title.setStyleSheet("font-weight: bold; font-size: 10.5pt;")
    p2_lay.addWidget(p2_title)
    p2_desc = QLabel(
        "1. Open your DAW settings: Options → Settings… (Ctrl+,) → Link, Tempo & MIDI → Input Ports.\n"
        f"2. Find '{VIRTUAL_PORT_NAME}' and enable Track, Remote, and MPE "
        "(MPE is required for Slide, Glide, and per-key Aftertouch).\n"
        "3. Some instruments/plugins may also require enabling MPE in their own settings."
    )
    p2_desc.setWordWrap(True)
    p2_desc.setStyleSheet(f"color: {STATUS_FG};")
    p2_lay.addWidget(p2_desc)

    for img_name, width in (
        ("ableton_options_settings.png", 360),
    ):
        img_path = _doc_image_path(img_name)
        if img_path is not None:
            pix = QPixmap(str(img_path))
            if not pix.isNull():
                img_lbl = QLabel()
                img_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
                img_lbl.setPixmap(
                    pix.scaledToWidth(width, Qt.TransformationMode.SmoothTransformation)
                )
                p2_lay.addWidget(img_lbl)
    p2_lay.addStretch(1)

    # --- Step 3: Controls & Arming ---
    p3 = QWidget()
    p3_lay = QVBoxLayout(p3)
    p3_lay.setSpacing(8)
    p3_title = QLabel("Step 3 of 3 — Controls & Arming")
    p3_title.setStyleSheet("font-weight: bold; font-size: 10.5pt;")
    p3_lay.addWidget(p3_title)

    he_ready = False
    if controller is not None:
        try:
            he_ready = bool(controller.overlay_snapshot().hall_hardware_ready)
        except Exception:
            he_ready = False

    if he_ready:
        preset_summary = (
            "Active preset (Hall-Effect Default):\n"
            "  • Left Arrow = MPE Chord Slide  |  Right Shift = Legato Glide\n"
            "  • Delete = Freeze CC  |  PgUp / PgDn = Pitch Bend (±2 st)  |  F7–F12 = CCs\n"
            "  • Calibration tip: Open App settings → Velocity anytime to tune Actuation raw or run a Sweep."
        )
        slide_key, glide_key = "Left Arrow", "Right Shift"
    else:
        preset_summary = (
            "Default presets:\n"
            "  • Standard keyboards (Non-Hall Effect default): Left Arrow = Legato Glide, Right Shift = MPE Chord Slide\n"
            "  • Hall-Effect keyboards (Hall-Effect Default): Left Arrow = MPE Chord Slide, Right Shift = Legato Glide"
        )
        slide_key, glide_key = "Right Shift / Left Arrow", "Left Arrow / Right Shift"

    p3_desc = QLabel(
        "• Ctrl+Shift+A — Arm or disarm the controller (when disarmed, your keyboard types normally).\n"
        "• Ctrl+Shift+M — Show or hide the live keyboard map window.\n"
        "• Click any key on the map (or open App settings → Remap keys) to customize bindings.\n\n"
        f"{preset_summary}\n\n"
        "How to play Slide & Glide:\n"
        f"  • MPE Chord Slide ({slide_key}): Hold a chord → hold Slide → play the next chord → release Slide.\n"
        f"  • Legato Glide ({glide_key}): Hold Glide → play a note → play the next note as you release the first → release Glide.\n\n"
        + (
            "The controller is currently DISARMED while you finish setup. Click 'Finish & Arm' when ready to play!"
            if first_launch
            else "You can reopen this guide anytime using the 'Setup…' button on the map window."
        )
    )
    p3_desc.setWordWrap(True)
    p3_desc.setStyleSheet(f"color: {STATUS_FG};")
    p3_lay.addWidget(p3_desc)

    p3_note = QLabel(
        "Tip: On subsequent launches, the app starts armed automatically — press Ctrl+Shift+A whenever you want to type."
    )
    p3_note.setWordWrap(True)
    p3_note.setStyleSheet(f"color: {MUTED_FG}; font-style: italic;")
    p3_lay.addWidget(p3_note)
    p3_lay.addStretch(1)

    stack.addWidget(p1)
    stack.addWidget(p2)
    stack.addWidget(p3)

    # --- Navigation ---
    nav = QHBoxLayout()
    back_btn = QPushButton("Back")
    next_btn = QPushButton("Next")
    finish_btn = QPushButton("Finish & Arm" if first_launch else "Done")
    finish_btn.setStyleSheet(f"color: {ARMED_FG}; font-weight: bold;")
    nav.addWidget(back_btn)
    nav.addStretch(1)
    if require_port:
        quit_btn = QPushButton("Quit")
        nav.addWidget(quit_btn)
    if first_launch:
        stay_disarmed_btn = QPushButton("Finish (stay disarmed)")
        nav.addWidget(stay_disarmed_btn)
    nav.addWidget(next_btn)
    nav.addWidget(finish_btn)
    lay.addLayout(nav)

    result = {"value": "quit" if require_port else ("disarmed" if first_launch else "done")}

    def sync_nav() -> None:
        idx = stack.currentIndex()
        step_lbl.setText(f"Setup Guide — Step {idx + 1} of 3")
        back_btn.setEnabled(idx > 0)
        next_btn.setVisible(idx < 2)
        next_btn.setEnabled(bool(port_ready["v"]) if idx == 0 else True)
        finish_btn.setVisible(idx == 2)

    def _save_selected_port(chosen: str) -> None:
        chosen = canonical_port_name(chosen)
        if not chosen:
            return
        if controller is not None:
            try:
                controller.set_midi_port_name(chosen)
            except Exception:
                pass
        elif cfg is not None:
            cfg["port"] = chosen
            _write_cfg(cfg, config_path)

    def refresh_p1() -> None:
        p1_port_box.blockSignals(True)
        try:
            p1_port_box.clear()
            try:
                names = _available_ports()
            except Exception:
                names = [VIRTUAL_PORT_NAME]
            if VIRTUAL_PORT_NAME not in names:
                names.insert(0, VIRTUAL_PORT_NAME)
            p1_port_box.addItems(names)
            if controller is not None:
                cur = canonical_port_name(
                    controller.overlay_snapshot().settings_midi_port
                )
            else:
                cur = canonical_port_name((cfg or {}).get("port"))

            idx = next((i for i, n in enumerate(names) if n.lower() == cur.lower()), -1)
            midi_error = _midi_ready_error()
            if midi_error is None:
                if idx >= 0:
                    p1_port_box.setCurrentIndex(idx)
                else:
                    p1_port_box.setCurrentIndex(0)
                    _save_selected_port(names[0])
                chosen = p1_port_box.currentText() or VIRTUAL_PORT_NAME
                p1_status.setText(
                    f"Windows MIDI Services is ready. Output: '{chosen}'."
                )
                p1_status.setStyleSheet(f"color: {ARMED_FG}; font-weight: bold;")
                port_ready["v"] = True
            else:
                if idx >= 0:
                    p1_port_box.setCurrentIndex(idx)
                p1_status.setText(midi_error)
                p1_status.setStyleSheet(f"color: {DISARMED_FG};")
                port_ready["v"] = False
        finally:
            p1_port_box.blockSignals(False)
        sync_nav()

    p1_recheck.clicked.connect(refresh_p1)
    p1_port_box.currentTextChanged.connect(_save_selected_port)

    back_btn.clicked.connect(
        lambda: (stack.setCurrentIndex(max(0, stack.currentIndex() - 1)), sync_nav())
    )
    next_btn.clicked.connect(
        lambda: (stack.setCurrentIndex(min(2, stack.currentIndex() + 1)), sync_nav())
    )

    if require_port:
        quit_btn.clicked.connect(lambda: (result.__setitem__("value", "quit"), dlg.reject()))
    if first_launch:
        stay_disarmed_btn.clicked.connect(
            lambda: (result.__setitem__("value", "disarmed"), dlg.accept())
        )

    def on_finish() -> None:
        if first_launch:
            result["value"] = "arm"
            if controller is not None:
                try:
                    controller.set_armed(True)
                except Exception:
                    pass
        else:
            result["value"] = "done"
        dlg.accept()

    finish_btn.clicked.connect(on_finish)
    refresh_p1()
    dlg.show()
    dlg.raise_()
    dlg.activateWindow()
    set_dark_title_bar(dlg)
    dlg.exec()
    return result["value"]
