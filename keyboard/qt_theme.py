"""Shared PySide6 dark theme, color palette, and Windows window-flag helpers."""

from __future__ import annotations

import ctypes
from pathlib import Path
import sys
from typing import Any

BG = "#181818"
PANEL_BG = "#202020"
KEY_BG = "#262626"
KEY_EDGE = "#3d3d3d"
CAP_FG = "#e6e6e6"
ACTION_FG = "#ffd166"
STATUS_FG = "#b8b8b8"
MUTED_FG = "#8a96a3"
DOWN_BG = "#4da6ff"
DOWN_TEXT = "#08121c"
ARMED_FG = "#7be495"
DISARMED_FG = "#ff7b7b"
WARN_FG = "#ffb347"
SEL_OUTLINE = "#ffd166"

_CHECKMARK_PATH = (Path(__file__).resolve().parent / "checkmark.svg").as_posix()
_ARROW_UP_PATH = (Path(__file__).resolve().parent / "arrow_up.svg").as_posix()
_ARROW_DOWN_PATH = (Path(__file__).resolve().parent / "arrow_down.svg").as_posix()

DARK_QSS = f"""
QWidget {{
    background-color: {BG};
    color: {CAP_FG};
    font-family: "Segoe UI", "Inter", sans-serif;
    font-size: 9pt;
}}
QGroupBox {{
    background-color: {BG};
    border: 1px solid {KEY_EDGE};
    border-radius: 4px;
    margin-top: 10px;
    padding: 8px 6px 6px 6px;
    font-weight: bold;
    color: {STATUS_FG};
}}
QGroupBox::title {{
    subcontrol-origin: margin;
    left: 8px;
    padding: 0 4px;
}}
QLabel {{
    background: transparent;
}}
QPushButton {{
    background-color: {KEY_BG};
    color: {CAP_FG};
    border: 1px solid {KEY_EDGE};
    border-radius: 3px;
    padding: 4px 10px;
}}
QPushButton:hover {{
    background-color: #323232;
    border-color: #555555;
}}
QPushButton:pressed {{
    background-color: #3c3c3c;
}}
QPushButton:disabled {{
    color: #666666;
    background-color: #1f1f1f;
}}
QLineEdit, QSpinBox, QDoubleSpinBox, QComboBox {{
    background-color: {KEY_BG};
    color: {CAP_FG};
    border: 1px solid {KEY_EDGE};
    border-radius: 3px;
    padding: 2px 6px;
    selection-background-color: {DOWN_BG};
    selection-color: {DOWN_TEXT};
}}
QSpinBox, QDoubleSpinBox {{
    padding-right: 20px;
}}
QSpinBox::up-button, QDoubleSpinBox::up-button {{
    subcontrol-origin: border;
    subcontrol-position: top right;
    width: 18px;
    background-color: #323232;
    border-left: 1px solid {KEY_EDGE};
    border-bottom: 1px solid {KEY_EDGE};
    border-top-right-radius: 3px;
}}
QSpinBox::down-button, QDoubleSpinBox::down-button {{
    subcontrol-origin: border;
    subcontrol-position: bottom right;
    width: 18px;
    background-color: #323232;
    border-left: 1px solid {KEY_EDGE};
    border-bottom-right-radius: 3px;
}}
QSpinBox::up-button:hover, QDoubleSpinBox::up-button:hover,
QSpinBox::down-button:hover, QDoubleSpinBox::down-button:hover {{
    background-color: #444444;
}}
QSpinBox::up-arrow, QDoubleSpinBox::up-arrow {{
    image: url("{_ARROW_UP_PATH}");
    width: 9px;
    height: 9px;
}}
QSpinBox::down-arrow, QDoubleSpinBox::down-arrow {{
    image: url("{_ARROW_DOWN_PATH}");
    width: 9px;
    height: 9px;
}}
QSpinBox:disabled, QDoubleSpinBox:disabled, QComboBox:disabled, QCheckBox:disabled {{
    color: #666666;
    background-color: #1f1f1f;
}}
QComboBox::drop-down {{
    subcontrol-origin: padding;
    subcontrol-position: top right;
    width: 18px;
    border-left: 1px solid {KEY_EDGE};
    background-color: #323232;
}}
QComboBox::down-arrow {{
    image: url("{_ARROW_DOWN_PATH}");
    width: 9px;
    height: 9px;
}}
QComboBox QAbstractItemView {{
    background-color: {KEY_BG};
    color: {CAP_FG};
    selection-background-color: {DOWN_BG};
    selection-color: {DOWN_TEXT};
    border: 1px solid {KEY_EDGE};
}}
QCheckBox {{
    spacing: 6px;
    color: {STATUS_FG};
}}
QCheckBox::indicator {{
    width: 14px;
    height: 14px;
    border: 1px solid {KEY_EDGE};
    border-radius: 2px;
    background-color: {KEY_BG};
}}
QCheckBox::indicator:checked {{
    background-color: {DOWN_BG};
    border-color: {DOWN_BG};
    image: url("{_CHECKMARK_PATH}");
}}
QTabWidget::pane {{
    border: 1px solid {KEY_EDGE};
    background-color: {BG};
}}
QTabBar::tab {{
    background-color: {KEY_BG};
    color: {CAP_FG};
    padding: 6px 14px;
    border: 1px solid {KEY_EDGE};
    border-bottom: none;
    margin-right: 2px;
}}
QTabBar::tab:selected {{
    background-color: #2e2e2e;
    color: {ACTION_FG};
    font-weight: bold;
}}
QScrollArea {{
    border: none;
    background-color: {BG};
}}
QScrollBar:vertical {{
    background: {BG};
    width: 10px;
    margin: 0;
}}
QScrollBar::handle:vertical {{
    background: {KEY_EDGE};
    min-height: 24px;
    border-radius: 4px;
}}
QScrollBar::handle:vertical:hover {{
    background: #555555;
}}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
    height: 0px;
}}
"""


def set_dark_title_bar(widget: Any) -> None:
    """Enable Windows 10/11 dark title bar via DwmSetWindowAttribute."""
    if sys.platform != "win32":
        return
    try:
        hwnd = int(widget.winId())
        val = ctypes.c_int(1)
        dwm = ctypes.windll.dwmapi
        for attr in (20, 19):
            dwm.DwmSetWindowAttribute(
                hwnd, attr, ctypes.byref(val), ctypes.sizeof(val)
            )
    except Exception:
        pass


def set_no_activate(widget: Any) -> None:
    """Mark a Windows toplevel WS_EX_NOACTIVATE so clicks don't steal DAW focus."""
    if sys.platform != "win32":
        return
    try:
        hwnd = int(widget.winId())
        u32 = ctypes.windll.user32
        GWL_EXSTYLE = -20
        WS_EX_TOOLWINDOW = 0x00000080
        WS_EX_APPWINDOW = 0x00040000
        WS_EX_NOACTIVATE = 0x08000000
        style = u32.GetWindowLongW(hwnd, GWL_EXSTYLE)
        u32.SetWindowLongW(
            hwnd,
            GWL_EXSTYLE,
            (style & ~WS_EX_TOOLWINDOW) | WS_EX_APPWINDOW | WS_EX_NOACTIVATE,
        )
        SWP_NOSIZE = 0x0001
        SWP_NOMOVE = 0x0002
        SWP_NOZORDER = 0x0004
        SWP_NOACTIVATE = 0x0010
        SWP_FRAMECHANGED = 0x0020
        u32.SetWindowPos(
            hwnd,
            0,
            0,
            0,
            0,
            0,
            SWP_NOMOVE | SWP_NOSIZE | SWP_NOZORDER | SWP_NOACTIVATE | SWP_FRAMECHANGED,
        )
    except Exception:
        pass


def move_window_on_screen(widget: Any, x: int | None, y: int | None) -> None:
    """Move widget to (x, y) only if its titlebar intersects a connected screen."""
    if x is None or y is None:
        return
    try:
        from PySide6.QtCore import QRect
        from PySide6.QtGui import QGuiApplication

        screens = QGuiApplication.screens()
        if not screens:
            widget.move(x, y)
            return
        title_rect = QRect(int(x), int(y), max(120, int(widget.width())), 48)
        for scr in screens:
            if scr.availableGeometry().intersects(title_rect):
                widget.move(int(x), int(y))
                return
        primary = QGuiApplication.primaryScreen()
        if primary is not None:
            avail = primary.availableGeometry()
            widget.move(avail.x() + 80, avail.y() + 80)
    except Exception:
        try:
            widget.move(int(x), int(y))
        except Exception:
            pass


def disable_wheel_on_inputs(root_widget: Any) -> None:
    """Ignore mouse wheel events on spinboxes and comboboxes so scrolling never edits values."""
    try:
        from PySide6.QtCore import QEvent, QObject
        from PySide6.QtWidgets import QComboBox, QDoubleSpinBox, QSpinBox

        class _NoWheelFilter(QObject):
            def eventFilter(self, obj: Any, event: Any) -> bool:
                if event.type() == QEvent.Type.Wheel:
                    event.ignore()
                    return True
                return False

        flt = _NoWheelFilter(root_widget)
        for cls in (QSpinBox, QDoubleSpinBox, QComboBox):
            for child in root_widget.findChildren(cls):
                child.installEventFilter(flt)
    except Exception:
        pass
