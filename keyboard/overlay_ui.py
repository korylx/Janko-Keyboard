"""PySide6 keyboard overlay window and QPainter keyboard map."""

from __future__ import annotations

from typing import Any, Callable

from overlay_model import (
    KEYS,
    LAYOUT_HEIGHT,
    LAYOUT_WIDTH,
    OverlaySnapshot,
    TRANSPOSE_UI_MAX,
    TRANSPOSE_UI_MIN,
    key_labels,
    parse_transpose_ui,
    scale_overlay_fills,
)
from qt_theme import (
    ACTION_FG,
    ARMED_FG,
    BG,
    CAP_FG,
    DARK_QSS,
    DISARMED_FG,
    DOWN_BG,
    DOWN_TEXT,
    KEY_BG,
    KEY_EDGE,
    STATUS_FG,
    disable_wheel_on_inputs,
    move_window_on_screen,
    set_dark_title_bar,
    set_no_activate,
)
from scale_modes import MODE_UI_CHOICES, tonic_ui_choices
from scale_rgb import remap_led_and_overlay_colors


def key_rect_in_widget(
    key: Any, width: int, height: int
) -> tuple[float, float, float, float, float]:
    """Compute ``(x0, y0, x1, y1, scale)`` for ``key`` inside a ``width x height`` canvas."""
    pad = 8.0
    usable_w = max(1.0, width - pad * 2)
    usable_h = max(1.0, height - pad * 2)
    scale = min(usable_w / LAYOUT_WIDTH, usable_h / LAYOUT_HEIGHT)
    if scale <= 0:
        return 0.0, 0.0, 0.0, 0.0, 1.0
    gap = max(2.0, scale * 0.08)
    x0 = pad + key.x * scale + gap / 2
    y0 = pad + key.y * scale + gap / 2
    x1 = pad + (key.x + key.w) * scale - gap / 2
    y1 = pad + (key.y + key.h) * scale - gap / 2
    return x0, y0, x1, y1, scale


class KeyboardMapWidget:
    """QPainter-backed keyboard map widget (instantiated inside Qt context)."""

    def __new__(cls, *args: Any, **kwargs: Any) -> Any:
        from PySide6.QtCore import QRectF, Qt
        from PySide6.QtGui import QColor, QFont, QPainter, QPen
        from PySide6.QtWidgets import QWidget

        class _Impl(QWidget):
            def __init__(
                self,
                *,
                on_key_click: Callable[[int], None] | None = None,
                selected_vk_fn: Callable[[], int | None] | None = None,
            ) -> None:
                super().__init__()
                self._on_key_click = on_key_click
                self._selected_vk_fn = selected_vk_fn
                self._labels: dict[int, tuple[str, str]] = {
                    k.vk: (k.cap, "") for k in KEYS
                }
                self._fills: dict[int, str] = {}
                self._down_vks: frozenset[int] = frozenset()
                self._remaps_by_vk: dict[int, Any] = {}
                self.setMinimumSize(400, 180)
                self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent, True)

            def update_state(
                self,
                *,
                labels: dict[int, tuple[str, str]],
                fills: dict[int, str],
                down_vks: frozenset[int],
                remaps_by_vk: dict[int, Any],
            ) -> None:
                self._labels = labels
                self._fills = fills
                self._down_vks = down_vks
                self._remaps_by_vk = remaps_by_vk
                self.update()

            def mousePressEvent(self, event: Any) -> None:
                if self._on_key_click is None:
                    return
                pos = event.position()
                px, py = pos.x(), pos.y()
                w, h = self.width(), self.height()
                for key in KEYS:
                    x0, y0, x1, y1, _s = key_rect_in_widget(key, w, h)
                    if x0 <= px <= x1 and y0 <= py <= y1:
                        self._on_key_click(key.vk)
                        return

            def paintEvent(self, _event: Any) -> None:
                painter = QPainter(self)
                painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
                painter.fillRect(self.rect(), QColor(BG))
                w, h = self.width(), self.height()
                if w < 20 or h < 20:
                    return
                sel_vk = self._selected_vk_fn() if self._selected_vk_fn else None
                for key in KEYS:
                    x0, y0, x1, y1, scale = key_rect_in_widget(key, w, h)
                    if x1 <= x0 or y1 <= y0:
                        continue
                    pressed = key.vk in self._down_vks
                    selected = sel_vk is not None and key.vk == sel_vk
                    r_obj = self._remaps_by_vk.get(key.vk)
                    resolved = remap_led_and_overlay_colors(r_obj)
                    if resolved is not None:
                        base_fill, base_edge = resolved[1], resolved[2]
                    else:
                        base_fill = self._fills.get(key.vk, KEY_BG)
                        base_edge = KEY_EDGE
                    fill_hex = DOWN_BG if pressed else base_fill
                    edge_hex = (
                        "#ffd166"
                        if selected
                        else (DOWN_BG if pressed else base_edge)
                    )
                    pen_w = 2.5 if selected else (1.8 if r_obj is not None else 1.0)
                    painter.setBrush(QColor(fill_hex))
                    painter.setPen(QPen(QColor(edge_hex), pen_w))
                    rect = QRectF(x0, y0, x1 - x0, y1 - y0)
                    painter.drawRoundedRect(rect, 4.0, 4.0)

                    cap_text, action_text = self._labels.get(key.vk, (key.cap, ""))
                    cap_sz = max(7, int(scale * 0.20))
                    act_sz = max(7, int(scale * 0.22))
                    cap_font = QFont("Segoe UI", cap_sz)
                    painter.setFont(cap_font)
                    painter.setPen(QColor(DOWN_TEXT if pressed else CAP_FG))
                    cap_rect = QRectF(x0 + 4, y0 + 2, max(1.0, x1 - x0 - 8), (y1 - y0) * 0.45)
                    painter.drawText(
                        cap_rect,
                        Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop,
                        cap_text,
                    )

                    if action_text:
                        painter.setPen(
                            QColor(
                                DOWN_TEXT
                                if pressed
                                else ("#ffd166" if selected else ACTION_FG)
                            )
                        )
                        if "\n" in action_text:
                            line1, line2 = action_text.split("\n", 1)
                            sz1 = max(6, int(act_sz * (0.82 if len(line1) > 5 else 1.0)))
                            sz2 = max(5, int(sz1 * 0.72))
                            painter.setFont(QFont("Segoe UI", sz1))
                            r1 = QRectF(x0 + 2, y0 + (y1 - y0) * 0.42, x1 - x0 - 4, (y1 - y0) * 0.28)
                            painter.drawText(r1, Qt.AlignmentFlag.AlignCenter, line1)
                            painter.setFont(QFont("Segoe UI", sz2))
                            r2 = QRectF(x0 + 2, y0 + (y1 - y0) * 0.68, x1 - x0 - 4, (y1 - y0) * 0.28)
                            painter.drawText(r2, Qt.AlignmentFlag.AlignCenter, line2)
                        else:
                            sz = max(6, int(act_sz * (0.78 if len(action_text) > 5 else 1.0)))
                            painter.setFont(QFont("Segoe UI", sz))
                            ra = QRectF(x0 + 2, y0 + (y1 - y0) * 0.45, x1 - x0 - 4, (y1 - y0) * 0.50)
                            painter.drawText(ra, Qt.AlignmentFlag.AlignCenter, action_text)

        return _Impl(*args, **kwargs)


class AppWindow:
    """Main PySide6 keyboard overlay window."""

    def __init__(
        self,
        controller: Any,
        *,
        always_on_top: bool = False,
        on_quit: Callable[[], None] | None = None,
        show_setup_on_launch: bool = False,
    ) -> None:
        self._controller = controller
        self._always_on_top = bool(always_on_top)
        self._on_quit = on_quit
        self._show_setup_on_launch = bool(show_setup_on_launch)

    def run(self) -> None:
        try:
            self._mainloop()
        except Exception as exc:  # noqa: BLE001 — UI must not kill MIDI silently
            import traceback

            msg = f"App window stopped: {exc}\n{traceback.format_exc()}"
            print(msg)
            try:
                self._controller.on_status(msg)
            except Exception:
                pass

    def _mainloop(self) -> None:
        from pathlib import Path
        import sys
        from PySide6.QtCore import QEvent, QObject, QTimer, Qt
        from PySide6.QtGui import QIcon
        from PySide6.QtWidgets import (
            QApplication,
            QCheckBox,
            QComboBox,
            QHBoxLayout,
            QLabel,
            QPushButton,
            QSpinBox,
            QVBoxLayout,
            QWidget,
        )
        from key_remaps import parse_key_remap
        from overlay_settings import SettingsWindow

        app = QApplication.instance()
        if app is None:
            app = QApplication(sys.argv[:1])
        app.setQuitOnLastWindowClosed(False)
        for fx in (
            Qt.UIEffect.UI_AnimateCombo,
            Qt.UIEffect.UI_AnimateMenu,
            Qt.UIEffect.UI_FadeMenu,
            Qt.UIEffect.UI_AnimateTooltip,
            Qt.UIEffect.UI_FadeTooltip,
        ):
            app.setEffectEnabled(fx, False)
        app.setStyleSheet(DARK_QSS)
        _base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
        _icon_path = _base / "silt.ico"
        if _icon_path.is_file():
            app.setWindowIcon(QIcon(str(_icon_path)))

        class _OverlayRoot(QWidget):
            def __init__(self, on_close_cb: Callable[[], None]) -> None:
                super().__init__()
                self._on_close_cb = on_close_cb

            def closeEvent(self, event: Any) -> None:
                self._on_close_cb()
                event.accept()

        settings_win = SettingsWindow(self._controller)
        syncing = {"v": False}

        def handle_close() -> None:
            try:
                self._controller.set_overlay_geometry(
                    root.x(), root.y(), root.width(), root.height()
                )
            except Exception:
                pass
            if settings_win.is_open():
                settings_win.close()
            if self._on_quit is not None:
                self._on_quit()
            app.quit()

        root = _OverlayRoot(handle_close)
        root.setWindowTitle("Silt")
        gx, gy, gw, gh = (None, None, 980, 520)
        try:
            gx, gy, gw, gh = self._controller.overlay_geometry()
        except Exception:
            pass
        root.resize(gw, gh)
        move_window_on_screen(root, gx, gy)
        root.setMinimumSize(720, 380)
        if self._always_on_top:
            root.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, True)

        layout = QVBoxLayout(root)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(2)

        map_widget = KeyboardMapWidget()
        layout.addWidget(map_widget, stretch=1)

        ctrl_row = QHBoxLayout()
        ctrl_row.setContentsMargins(8, 4, 8, 2)
        ctrl_row.setSpacing(6)

        mode_labels = [label for _, label in MODE_UI_CHOICES]
        mode_id_by_label = {label: mid for mid, label in MODE_UI_CHOICES}
        mode_label_by_id = {mid: label for mid, label in MODE_UI_CHOICES}

        ctrl_row.addWidget(QLabel("Scale"))
        mode_box = QComboBox()
        mode_box.addItems(mode_labels)
        mode_box.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        ctrl_row.addWidget(mode_box)

        ctrl_row.addWidget(QLabel("Tonic"))
        tonic_box = QComboBox()
        tonic_box.addItems(list(tonic_ui_choices()))
        tonic_box.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        ctrl_row.addWidget(tonic_box)

        rgb_chk = QCheckBox("RGB")
        rgb_chk.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        ctrl_row.addWidget(rgb_chk)

        kb_rgb_btn = QPushButton("Update KB RGB")
        kb_rgb_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        kb_rgb_btn.clicked.connect(self._controller.upload_keyboard_rgb)
        kb_rgb_btn.setVisible(False)
        kb_rgb_btn.setEnabled(False)
        ctrl_row.addWidget(kb_rgb_btn)

        ctrl_row.addWidget(QLabel("Transpose"))
        transpose_spin = QSpinBox()
        transpose_spin.setRange(TRANSPOSE_UI_MIN, TRANSPOSE_UI_MAX)
        transpose_spin.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
        ctrl_row.addWidget(transpose_spin)

        class _TransposeArrowFilter(QObject):
            def __init__(self, spin: QSpinBox) -> None:
                super().__init__(spin.lineEdit())
                self._spin = spin

            def eventFilter(self, watched: Any, event: Any) -> bool:
                if (
                    watched is self._spin.lineEdit()
                    and event.type() == QEvent.Type.KeyPress
                    and watched.isReadOnly()
                    and event.key() in (Qt.Key.Key_Up, Qt.Key.Key_Down)
                ):
                    self._spin.setValue(
                        self._spin.value()
                        + (1 if event.key() == Qt.Key.Key_Up else -1)
                    )
                    return True
                return False

        _transpose_arrow_filter = _TransposeArrowFilter(transpose_spin)
        transpose_spin.lineEdit().installEventFilter(_transpose_arrow_filter)

        def open_settings_tab(tab: str) -> None:
            try:
                settings_win.open_or_raise(root, tab=tab)
            except Exception as exc:
                import traceback

                self._controller.on_status(
                    f"Settings open error: {exc}\n{traceback.format_exc()}"
                )

        settings_btn = QPushButton("Settings…")
        settings_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        settings_btn.clicked.connect(lambda: open_settings_tab("settings"))
        ctrl_row.addWidget(settings_btn)

        remap_btn = QPushButton("Remap Keys…")
        remap_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        remap_btn.clicked.connect(lambda: open_settings_tab("remap"))
        ctrl_row.addWidget(remap_btn)

        def open_setup_guide(*, first_launch: bool = False) -> None:
            try:
                self._controller.set_armed(False)
                from setup_wizard import show_setup_wizard

                show_setup_wizard(root, self._controller, first_launch=first_launch)
            except Exception as exc:
                self._controller.on_status(f"Setup guide error: {exc}")
                try:
                    from PySide6.QtWidgets import QMessageBox

                    QMessageBox.warning(root, "Setup Guide Error", str(exc))
                except Exception:
                    pass

        setup_btn = QPushButton("Setup…")
        setup_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        setup_btn.clicked.connect(lambda: open_setup_guide(first_launch=False))
        ctrl_row.addWidget(setup_btn)
        ctrl_row.addStretch(1)
        layout.addLayout(ctrl_row)

        status_label = QLabel("")
        status_label.setStyleSheet(f"color: {STATUS_FG}; padding: 2px 8px 4px 8px;")
        layout.addWidget(status_label)

        def on_mode() -> None:
            if syncing["v"]:
                return
            self._controller.set_scale_mode(
                mode_id_by_label.get(mode_box.currentText(), "ionian")
            )

        def on_tonic() -> None:
            if syncing["v"]:
                return
            from scale_modes import parse_tonic

            try:
                self._controller.set_scale_tonic_pc(parse_tonic(tonic_box.currentText()))
            except ValueError:
                pass

        def on_rgb(checked: bool) -> None:
            if not syncing["v"]:
                self._controller.set_scale_light_enabled(bool(checked))

        def on_transpose(val: int) -> None:
            if not syncing["v"]:
                try:
                    self._controller.set_transpose(parse_transpose_ui(str(val)))
                except ValueError:
                    pass

        mode_box.currentTextChanged.connect(lambda _t: on_mode())
        tonic_box.currentTextChanged.connect(lambda _t: on_tonic())
        rgb_chk.toggled.connect(on_rgb)
        transpose_spin.valueChanged.connect(on_transpose)

        shown = {"v": False}
        last_topmost: list[bool | None] = [self._always_on_top]
        signature: list[object] = [None]

        def poll() -> None:
            snap: OverlaySnapshot = self._controller.overlay_snapshot()
            if snap.visible and not shown["v"]:
                root.show()
                if root.isMinimized():
                    root.showNormal()
                set_dark_title_bar(root)
                shown["v"] = True
            elif not snap.visible and shown["v"]:
                root.hide()
                shown["v"] = False

            syncing["v"] = True
            try:
                want_mode = mode_label_by_id.get(snap.scale_mode, mode_labels[0])
                if mode_box.currentText() != want_mode:
                    mode_box.setCurrentText(want_mode)
                choices = tonic_ui_choices(sharps_as_flats=snap.settings_sharps_as_flats)
                if [tonic_box.itemText(i) for i in range(tonic_box.count())] != list(choices):
                    tonic_box.clear()
                    tonic_box.addItems(list(choices))
                want_tonic = choices[int(snap.scale_tonic_pc) % 12]
                if tonic_box.currentText() != want_tonic:
                    tonic_box.setCurrentText(want_tonic)
                if snap.armed:
                    if app.focusWidget() is transpose_spin.lineEdit():
                        transpose_spin.interpretText()
                    transpose_spin.lineEdit().setReadOnly(True)
                else:
                    transpose_spin.lineEdit().setReadOnly(False)
                if app.focusWidget() is not transpose_spin.lineEdit() and transpose_spin.value() != int(snap.transpose):
                    transpose_spin.setValue(int(snap.transpose))
                if rgb_chk.isChecked() != bool(snap.scale_light_enabled):
                    rgb_chk.setChecked(bool(snap.scale_light_enabled))
                want_manual_rgb = bool(snap.settings_manual_kb_rgb)
                if kb_rgb_btn.isVisible() != want_manual_rgb:
                    kb_rgb_btn.setVisible(want_manual_rgb)
                want_kb_rgb = bool(snap.keyboard_rgb_supported)
                if kb_rgb_btn.isEnabled() != want_kb_rgb:
                    kb_rgb_btn.setEnabled(want_kb_rgb)
                want_topmost = bool(snap.settings_overlay_always_on_top)
                if last_topmost[0] != want_topmost:
                    last_topmost[0] = want_topmost
                    root.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, want_topmost)
                    if shown["v"]:
                        root.show()
                        set_dark_title_bar(root)
            finally:
                syncing["v"] = False

            if settings_win.is_open():
                settings_win.sync_from_snapshot(snap, armed=snap.armed)

            labels = key_labels(snap)
            sig = (
                snap.visible,
                snap.down_vks,
                snap.armed,
                snap.layout,
                snap.transpose,
                snap.scale_light_enabled,
                snap.scale_mode,
                snap.scale_tonic_pc,
                snap.settings_sharps_as_flats,
                snap.scale_light_message,
                snap.high_row_octave_offset,
                snap.lower_row_octave_offset,
                snap.remap_upper_semitones,
                snap.remap_lower_semitones,
                snap.key_remaps,
                tuple(labels[key.vk] for key in KEYS),
            )
            if sig != signature[0]:
                signature[0] = sig
                fills = scale_overlay_fills(snap)
                remaps_by_vk: dict[int, Any] = {}
                for rvk, rraw in snap.key_remaps:
                    parsed_r = parse_key_remap(rraw)
                    if parsed_r is not None:
                        remaps_by_vk[int(rvk)] = parsed_r
                map_widget.update_state(
                    labels=labels,
                    fills=fills,
                    down_vks=frozenset(snap.down_vks),
                    remaps_by_vk=remaps_by_vk,
                )
                if snap.armed:
                    status_label.setText("[ARMED]  (Ctrl+Shift+A to disarm)")
                    status_label.setStyleSheet(
                        f"color: {ARMED_FG}; font-weight: bold; padding: 2px 8px 4px 8px;"
                    )
                else:
                    status_label.setText("[DISARMED]  (Ctrl+Shift+A to arm)")
                    status_label.setStyleSheet(
                        f"color: {DISARMED_FG}; font-weight: bold; padding: 2px 8px 4px 8px;"
                    )

        timer = QTimer(root)
        timer.timeout.connect(poll)
        timer.start(30)
        disable_wheel_on_inputs(root)
        poll()
        if self._show_setup_on_launch:
            QTimer.singleShot(150, lambda: open_setup_guide(first_launch=True))
        app.exec()
