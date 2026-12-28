"""Two-step first-run guide and Windows MIDI Services readiness check (PySide6)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from midi_out import VIRTUAL_PORT_NAME, canonical_port_name
from qt_theme import (
    ACTION_FG,
    ARMED_FG,
    DARK_QSS,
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
    """Ensure Windows MIDI Services can publish the app port before launch.

    Returns ``(ok_to_launch, wizard_outcome)`` where ``wizard_outcome`` is
    ``None`` if MIDI was already ready, or ``"arm"`` / ``"disarmed"`` if
    the MIDI readiness prompt already ran before launch.
    """
    want_port = canonical_port_name(cfg.get("port"))
    if cfg.get("port") != want_port:
        cfg["port"] = want_port
        _write_cfg(cfg, config_path)

    if _midi_ready_error() is None:
        return (True, None)

    from PySide6.QtWidgets import QApplication, QMessageBox

    app = QApplication.instance() or QApplication([])
    app.setStyleSheet(DARK_QSS)
    while (error := _midi_ready_error()) is not None:
        prompt = QMessageBox()
        prompt.setIcon(QMessageBox.Icon.Warning)
        prompt.setWindowTitle("Windows MIDI Services unavailable")
        prompt.setText(error)
        retry = prompt.addButton("Retry", QMessageBox.ButtonRole.AcceptRole)
        prompt.addButton("Quit", QMessageBox.ButtonRole.RejectRole)
        prompt.exec()
        if prompt.clickedButton() is not retry:
            return (False, "quit")
    return (True, None)


def show_setup_wizard(
    parent: Any,
    controller: Any | None,
    *,
    first_launch: bool = False,
) -> str:
    """Open the two-step interactive setup guide.

    Returns ``"arm"``, ``"disarmed"``, ``"done"``, or ``"quit"``.
    """
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QPixmap
    from PySide6.QtWidgets import (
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

    # --- Step 1: DAW Settings ---
    p2 = QWidget()
    p2_lay = QVBoxLayout(p2)
    p2_lay.setSpacing(8)
    p2_title = QLabel("Step 1 of 2 — DAW Settings (Ableton Live, etc.)")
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

    # --- Step 2: Controls & Arming ---
    p3 = QWidget()
    p3_lay = QVBoxLayout(p3)
    p3_lay.setSpacing(8)
    p3_title = QLabel("Step 2 of 2 — Controls & Arming")
    p3_title.setStyleSheet("font-weight: bold; font-size: 10.5pt;")
    p3_lay.addWidget(p3_title)

    p3_desc = QLabel(
        "Ctrl+Shift+A — Arm / disarm\n"
        "Ctrl+Shift+M — Show / hide the keyboard map"
    )
    p3_desc.setWordWrap(True)
    p3_desc.setStyleSheet(f"color: {STATUS_FG};")
    p3_lay.addWidget(p3_desc)

    project_link = QLabel(
        '<a href="https://github.com/korylx/Janko-Keyboard">GitHub project page</a>'
    )
    project_link.setOpenExternalLinks(True)
    project_link.setStyleSheet(f"color: {MUTED_FG};")
    p3_lay.addWidget(project_link)
    p3_lay.addStretch(1)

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
    if first_launch:
        stay_disarmed_btn = QPushButton("Finish (stay disarmed)")
        nav.addWidget(stay_disarmed_btn)
    nav.addWidget(next_btn)
    nav.addWidget(finish_btn)
    lay.addLayout(nav)

    result = {"value": "disarmed" if first_launch else "done"}

    def sync_nav() -> None:
        idx = stack.currentIndex()
        step_lbl.setText(f"Setup Guide — Step {idx + 1} of 2")
        back_btn.setEnabled(idx > 0)
        next_btn.setVisible(idx < 1)
        finish_btn.setVisible(idx == 1)

    back_btn.clicked.connect(
        lambda: (stack.setCurrentIndex(max(0, stack.currentIndex() - 1)), sync_nav())
    )
    next_btn.clicked.connect(
        lambda: (stack.setCurrentIndex(min(1, stack.currentIndex() + 1)), sync_nav())
    )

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
    sync_nav()
    dlg.show()
    dlg.raise_()
    dlg.activateWindow()
    set_dark_title_bar(dlg)
    dlg.exec()
    return result["value"]
