"""Unified 3-step interactive setup guide and loopMIDI port check (PySide6)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from qt_theme import (
    ACTION_FG,
    ARMED_FG,
    DARK_QSS,
    DISARMED_FG,
    MUTED_FG,
    STATUS_FG,
    WARN_FG,
    set_dark_title_bar,
)

LOOPMIDI_URL = "https://www.tobias-erichsen.de/software/loopmidi.html"


def _doc_image_path(filename: str) -> Path | None:
    here = Path(__file__).resolve().parent
    for candidate in (
        here / "docs" / filename,
        here.parent / "docs" / filename,
    ):
        if candidate.is_file():
            return candidate
    return None


def _available_virtual_ports() -> list[str]:
    from midi_out import list_outputs

    return [name for _, name in list_outputs() if "microsoft" not in name.lower()]


def ensure_midi_port_or_prompt(
    cfg: dict[str, Any], config_path: Path
) -> tuple[bool, str | None]:
    """Ensure a valid non-Microsoft MIDI port exists; run unified Setup Guide if missing.

    Returns ``(ok_to_launch, wizard_outcome)`` where ``wizard_outcome`` is
    ``None`` if the port already existed, or ``"arm"`` / ``"disarmed"`` if
    the unified 3-step wizard already ran pre-launch.
    """
    from midi_out import find_device_id

    want_port = str(cfg.get("port", "loopMIDI Port")).strip() or "loopMIDI Port"
    if "microsoft" in want_port.lower():
        want_port = "loopMIDI Port"
    try:
        find_device_id(want_port)
        if cfg.get("port") != want_port:
            cfg["port"] = want_port
            try:
                config_path.write_text(
                    json.dumps(cfg, indent=2) + "\n", encoding="utf-8"
                )
            except OSError:
                pass
        return (True, None)
    except RuntimeError:
        pass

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
    from PySide6.QtCore import Qt, QUrl
    from PySide6.QtGui import QDesktopServices, QPixmap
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

    # --- Step 1: loopMIDI & Port ---
    p1 = QWidget()
    p1_lay = QVBoxLayout(p1)
    p1_lay.setSpacing(8)
    p1_title = QLabel("Step 1 of 3 — Virtual MIDI Port (loopMIDI)")
    p1_title.setStyleSheet("font-weight: bold; font-size: 10.5pt;")
    p1_lay.addWidget(p1_title)
    p1_desc = QLabel(
        "1. Download and install loopMIDI.\n"
        "2. Open loopMIDI and click '+' to create 'loopMIDI Port', then you can close loopMIDI with 'X' (it stays running in the system tray).\n"
        "3. Click 'Re-check' below (if you just installed loopMIDI and it does not appear yet, close and relaunch this app)."
    )
    p1_desc.setWordWrap(True)
    p1_desc.setStyleSheet(f"color: {STATUS_FG};")
    p1_lay.addWidget(p1_desc)

    lm_img = _doc_image_path("loopmidi_create_port.png")
    if lm_img is not None:
        pix = QPixmap(str(lm_img))
        if not pix.isNull():
            lm_lbl = QLabel()
            lm_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            lm_lbl.setPixmap(
                pix.scaledToWidth(420, Qt.TransformationMode.SmoothTransformation)
            )
            p1_lay.addWidget(lm_lbl)

    p1_port_row = QHBoxLayout()
    p1_port_row.addWidget(QLabel("Port:"))
    p1_port_box = QComboBox()
    p1_port_box.setMinimumWidth(220)
    p1_port_row.addWidget(p1_port_box, stretch=1)
    p1_recheck = QPushButton("Re-check")
    p1_port_row.addWidget(p1_recheck)
    p1_dl = QPushButton("Download loopMIDI")
    p1_dl.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(LOOPMIDI_URL)))
    p1_port_row.addWidget(p1_dl)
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
        "2. Find 'loopMIDI Port' and enable Track, Remote, and MPE (MPE is required for Slide, Glide, and per-key Aftertouch).\n"
        "3. Some instruments/plugins may also require enabling MPE in their own settings."
    )
    p2_desc.setWordWrap(True)
    p2_desc.setStyleSheet(f"color: {STATUS_FG};")
    p2_lay.addWidget(p2_desc)

    for img_name, width in (
        ("ableton_options_settings.png", 360),
        ("ableton_midi_settings.png", 420),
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
        if not chosen:
            return
        if controller is not None:
            try:
                controller.set_midi_port_name(chosen)
            except Exception:
                pass
        elif cfg is not None:
            cfg["port"] = chosen
            if config_path is not None:
                try:
                    config_path.write_text(
                        json.dumps(cfg, indent=2) + "\n", encoding="utf-8"
                    )
                except OSError:
                    pass

    def refresh_p1() -> None:
        p1_port_box.blockSignals(True)
        try:
            p1_port_box.clear()
            try:
                names = _available_virtual_ports()
            except Exception:
                names = []
            p1_port_box.addItems(names)
            if controller is not None:
                cur = str(controller.overlay_snapshot().settings_midi_port or "loopMIDI Port")
            else:
                cur = str((cfg or {}).get("port") or "loopMIDI Port")
            if "microsoft" in cur.lower():
                cur = "loopMIDI Port"

            idx = next((i for i, n in enumerate(names) if n.lower() == cur.lower()), -1)
            if idx >= 0:
                p1_port_box.setCurrentIndex(idx)
                p1_status.setText(f"Connected to '{names[idx]}' — ready!")
                p1_status.setStyleSheet(f"color: {ARMED_FG}; font-weight: bold;")
                port_ready["v"] = True
            elif names:
                p1_port_box.setCurrentIndex(0)
                _save_selected_port(names[0])
                p1_status.setText(
                    f"'{cur}' not found; selected '{names[0]}'. Or create 'loopMIDI Port' in loopMIDI and click Re-check."
                )
                p1_status.setStyleSheet(f"color: {WARN_FG};")
                port_ready["v"] = True
            else:
                p1_status.setText(
                    "No virtual MIDI ports found yet (Microsoft GS Wavetable Synth cannot route to a DAW). "
                    "Install loopMIDI, click '+' to create 'loopMIDI Port', then click Re-check."
                )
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
