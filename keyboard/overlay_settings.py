"""PySide6 Settings & Remap Keys window with smooth hardware-composited scrolling."""

from __future__ import annotations

from typing import Any, Callable

from overlay_model import OverlaySnapshot
from overlay_remap import KeyRemapPanel
from qt_theme import (
    ACTION_FG,
    ARMED_FG,
    BG,
    DISARMED_FG,
    KEY_BG,
    KEY_EDGE,
    MUTED_FG,
    STATUS_FG,
    WARN_FG,
    disable_wheel_on_inputs,
    move_window_on_screen,
    set_dark_title_bar,
)
from settings_reset import apply_settings_reset

ROW_OCTAVE_SEMITONE_CHOICES: tuple[str, ...] = tuple(
    f"{n:+d}" for n in range(-36, 49, 12)
)


def parse_row_octave_ui(label: str) -> int:
    val = int(label.strip())
    if val % 12 != 0 or not -36 <= val <= 48:
        raise ValueError(f"Row octave offset must be a multiple of 12 in -36..48, got {label!r}")
    return val


def _muted_note(text: str, *, color: str = "#a8b6c4", bold: bool = False) -> Any:
    from PySide6.QtWidgets import QLabel

    lbl = QLabel(text)
    lbl.setWordWrap(True)
    style = f"color: {color}; font-size: 9pt; padding-bottom: 3px;"
    if bold:
        style += " font-weight: bold;"
    lbl.setStyleSheet(style)
    return lbl


class _StrikeCalibrationPlot:
    """QPainter histogram + draggable knot curve for HE strike calibration."""

    def __new__(cls, controller: Any) -> Any:
        from PySide6.QtCore import QPointF, QRectF, Qt
        from PySide6.QtGui import QColor, QPainter, QPen
        from PySide6.QtWidgets import QWidget

        class _Impl(QWidget):
            def __init__(self) -> None:
                super().__init__()
                self._ctl = controller
                self._samples: tuple[float, ...] = ()
                self._knots: list[list[Any]] = []
                self._clusters: tuple[tuple[float, float], ...] = ()
                self._lo = 0.0
                self._span = 1.0
                self._drag_idx: int | None = None
                self.setMinimumSize(360, 120)
                self.setMaximumHeight(140)
                self.setCursor(Qt.CursorShape.CrossCursor)

            def set_data(
                self,
                samples: tuple[float, ...],
                knots: tuple[tuple[float, int], ...],
                clusters: tuple[tuple[float, float], ...],
            ) -> None:
                self._samples = samples
                self._knots = [list(k) for k in knots]
                self._clusters = clusters
                self.update()

            def _sig_to_px(self, sig_x: float, lo: float, span: float) -> float:
                w = max(40.0, float(self.width()))
                tx = max(0.0, min(1.0, (float(sig_x) - lo) / span))
                return 8.0 + tx * (w - 16.0)

            def _px_to_sig(self, px: float) -> float:
                w = max(40.0, float(self.width()))
                tx = max(0.0, min(1.0, (float(px) - 8.0) / max(1.0, w - 16.0)))
                return self._lo + tx * self._span

            def _midi_to_py(self, midi_y: int) -> float:
                h = max(40.0, float(self.height()))
                ty = max(0.0, min(1.0, float(midi_y) / 127.0))
                return (h - 8.0) - ty * (h - 16.0)

            def _py_to_midi(self, py: float) -> int:
                h = max(40.0, float(self.height()))
                ty = max(0.0, min(1.0, ((h - 8.0) - float(py)) / max(1.0, h - 16.0)))
                return max(1, min(127, int(round(ty * 127.0))))

            def mousePressEvent(self, event: Any) -> None:
                pos = event.position()
                px, py = pos.x(), pos.y()
                if event.button() == Qt.MouseButton.RightButton:
                    if len(self._knots) <= 2:
                        return
                    best_i = None
                    best_d2 = 16.0 * 16.0
                    for i, (sx, my) in enumerate(self._knots):
                        dx = px - self._sig_to_px(sx, self._lo, self._span)
                        dy = py - self._midi_to_py(int(my))
                        d2 = dx * dx + dy * dy
                        if d2 <= best_d2:
                            best_d2 = d2
                            best_i = i
                    if best_i is not None:
                        trimmed = [tuple(k) for j, k in enumerate(self._knots) if j != best_i]
                        self._ctl.set_strike_calibration_knots(trimmed)
                    return

                if event.button() == Qt.MouseButton.LeftButton:
                    best_i = None
                    best_d2 = 14.0 * 14.0
                    for i, (sx, my) in enumerate(self._knots):
                        dx = px - self._sig_to_px(sx, self._lo, self._span)
                        dy = py - self._midi_to_py(int(my))
                        d2 = dx * dx + dy * dy
                        if d2 <= best_d2:
                            best_d2 = d2
                            best_i = i
                    if best_i is not None:
                        self._drag_idx = best_i
                    else:
                        new_sig = self._px_to_sig(px)
                        new_midi = self._py_to_midi(py)
                        merged = sorted(
                            [tuple(k) for k in self._knots] + [(new_sig, new_midi)],
                            key=lambda p: p[0],
                        )
                        self._ctl.set_strike_calibration_knots(merged)

            def mouseMoveEvent(self, event: Any) -> None:
                idx = self._drag_idx
                if idx is None or not (0 <= idx < len(self._knots)):
                    return
                pos = event.position()
                new_sig = self._px_to_sig(pos.x())
                new_midi = self._py_to_midi(pos.y())
                if idx > 0:
                    new_sig = max(float(self._knots[idx - 1][0]) + 1e-3, new_sig)
                if idx + 1 < len(self._knots):
                    new_sig = min(float(self._knots[idx + 1][0]) - 1e-3, new_sig)
                self._knots[idx] = [new_sig, new_midi]
                self.update()

            def mouseReleaseEvent(self, _event: Any) -> None:
                idx = self._drag_idx
                self._drag_idx = None
                if idx is not None and self._knots:
                    self._ctl.set_strike_calibration_knots(
                        [(float(sx), int(my)) for sx, my in self._knots]
                    )

            def paintEvent(self, _event: Any) -> None:
                painter = QPainter(self)
                painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
                w, h = float(self.width()), float(self.height())
                painter.fillRect(self.rect(), QColor(KEY_BG))
                painter.setPen(QPen(QColor(KEY_EDGE), 1.0))
                painter.drawRect(QRectF(0.5, 0.5, w - 1.0, h - 1.0))

                if not self._samples and len(self._knots) < 2:
                    painter.setPen(QColor(STATUS_FG))
                    painter.drawText(
                        self.rect(),
                        Qt.AlignmentFlag.AlignCenter,
                        "(sweep histogram + draggable curve)",
                    )
                    return

                all_x = list(self._samples) + [float(k[0]) for k in self._knots]
                for med, spr in self._clusters:
                    all_x.extend((max(0.0, med - spr), med + spr))
                lo = min(all_x)
                hi = max(all_x)
                span = max(1e-6, hi - lo)
                self._lo = lo
                self._span = span

                for med, spr in self._clusters:
                    x0 = self._sig_to_px(max(0.0, med - spr), lo, span)
                    x1 = self._sig_to_px(med + spr, lo, span)
                    painter.fillRect(
                        QRectF(x0, 4.0, max(2.0, x1 - x0), h - 8.0),
                        QColor("#243240"),
                    )
                    xm = self._sig_to_px(med, lo, span)
                    painter.setPen(QPen(QColor("#4b6b88"), 1.0, Qt.PenStyle.DashLine))
                    painter.drawLine(QPointF(xm, 4.0), QPointF(xm, h - 4.0))

                if self._samples:
                    nb = 16
                    counts = [0] * nb
                    for s in self._samples:
                        t = max(0.0, min(1.0, (float(s) - lo) / span))
                        counts[min(nb - 1, int(t * nb))] += 1
                    max_c = max(counts) or 1
                    bar_w = (w - 16.0) / nb
                    for i, c in enumerate(counts):
                        if c <= 0:
                            continue
                        bh = max(2.0, (c / max_c) * (h - 18.0))
                        x0 = 8.0 + i * bar_w + 1.0
                        y1 = h - 8.0
                        painter.fillRect(
                            QRectF(x0, y1 - bh, max(1.0, bar_w - 2.0), bh),
                            QColor(KEY_EDGE),
                        )

                if len(self._knots) >= 2:
                    painter.setPen(QPen(QColor(ACTION_FG), 2.0))
                    pts = [
                        QPointF(self._sig_to_px(sx, lo, span), self._midi_to_py(int(my)))
                        for sx, my in self._knots
                    ]
                    for i in range(len(pts) - 1):
                        painter.drawLine(pts[i], pts[i + 1])
                    painter.setBrush(QColor(ACTION_FG))
                    for pt in pts:
                        painter.drawEllipse(pt, 4.0, 4.0)

        return _Impl()


class _ActuationMeter:
    """Live key-travel bar with a vertical marker at Actuation raw."""

    def __new__(cls) -> Any:
        from PySide6.QtCore import QRectF, Qt
        from PySide6.QtGui import QColor, QPainter, QPen
        from PySide6.QtWidgets import QWidget

        class _Impl(QWidget):
            def __init__(self) -> None:
                super().__init__()
                self._live_raw = 0
                self._act_raw = 77
                self._scale_max = 800
                self.setMinimumHeight(24)
                self.setMaximumHeight(24)

            def set_state(self, *, live_raw: int, actuation_raw: int, scale_max: int) -> None:
                lr = max(0, int(live_raw))
                ar = max(1, int(actuation_raw))
                sm = max(256, int(scale_max), ar + 40, lr)
                if lr != self._live_raw or ar != self._act_raw or sm != self._scale_max:
                    self._live_raw = lr
                    self._act_raw = ar
                    self._scale_max = sm
                    self.update()

            def paintEvent(self, _event: Any) -> None:
                painter = QPainter(self)
                painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
                w = float(self.width())
                h = float(self.height())
                painter.fillRect(QRectF(0.0, 0.0, w, h), QColor(KEY_BG))
                painter.setPen(QPen(QColor(KEY_EDGE), 1.0))
                painter.drawRect(QRectF(0.5, 0.5, max(1.0, w - 1.0), max(1.0, h - 1.0)))

                bar_w = max(1.0, w - 140.0)
                frac = min(1.0, max(0.0, self._live_raw / max(1, self._scale_max)))
                act_frac = min(1.0, max(0.0, self._act_raw / max(1, self._scale_max)))
                actuated = self._live_raw >= self._act_raw
                fill_col = QColor(ARMED_FG if actuated else "#4da6ff")
                if frac > 0.0:
                    painter.fillRect(
                        QRectF(2.0, 3.0, max(2.0, frac * (bar_w - 4.0)), h - 6.0),
                        fill_col,
                    )
                mx = 2.0 + act_frac * (bar_w - 4.0)
                painter.setPen(QPen(QColor(ACTION_FG), 2.0))
                painter.drawLine(int(round(mx)), 1, int(round(mx)), int(h - 1))

                painter.setPen(QColor(ARMED_FG if actuated else STATUS_FG))
                label = (
                    f"raw {self._live_raw} / act {self._act_raw} (ON)"
                    if actuated
                    else f"raw {self._live_raw} / act {self._act_raw}"
                )
                painter.drawText(
                    QRectF(bar_w + 6.0, 0.0, 132.0, h),
                    Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                    label,
                )

        return _Impl()


class _AftertouchMeter:
    """Live 0-127 MIDI Aftertouch pressure meter."""

    def __new__(cls) -> Any:
        from PySide6.QtCore import QRectF, Qt
        from PySide6.QtGui import QColor, QPainter, QPen
        from PySide6.QtWidgets import QWidget

        class _Impl(QWidget):
            def __init__(self) -> None:
                super().__init__()
                self._value = 0
                self.setMinimumHeight(22)
                self.setMaximumHeight(22)

            def set_value(self, value: int) -> None:
                v = max(0, min(127, int(value)))
                if v != self._value:
                    self._value = v
                    self.update()

            def paintEvent(self, _event: Any) -> None:
                painter = QPainter(self)
                painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
                w = float(self.width())
                h = float(self.height())
                painter.fillRect(QRectF(0.0, 0.0, w, h), QColor(KEY_BG))
                painter.setPen(QPen(QColor(KEY_EDGE), 1.0))
                painter.drawRect(QRectF(0.5, 0.5, max(1.0, w - 1.0), max(1.0, h - 1.0)))

                bar_w = max(1.0, w - 140.0)
                if self._value > 0:
                    frac = self._value / 127.0
                    painter.fillRect(
                        QRectF(2.0, 3.0, max(2.0, frac * (bar_w - 4.0)), h - 6.0),
                        QColor(ARMED_FG),
                    )
                painter.setPen(QColor(ARMED_FG if self._value > 0 else STATUS_FG))
                pct = int(round(self._value * 100.0 / 127.0))
                txt = f"{pct}% (Sending)" if self._value > 0 else "0%"
                painter.drawText(
                    QRectF(bar_w + 6.0, 0.0, 132.0, h),
                    Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                    txt,
                )

        return _Impl()


class SettingsWindow:
    """PySide6 tabbed Settings & Remap Keys window."""

    def __init__(self, controller: Any) -> None:
        self._controller = controller
        self._win: Any = None
        self._tabs: Any = None
        self._settings_tab: Any = None
        self._remap_tab: Any = None
        self._remap_panel = KeyRemapPanel(controller)
        self._syncing = False
        self._armed_badge: Any = None
        self._armed_last: bool | None = None
        self._last_he_ui_state: tuple[bool, bool, bool] | None = None
        self._last_settings_sig: tuple[Any, ...] | None = None
        self._keyboard_input_guard: Any = None

        # Widget refs
        self._chord_ch_spin: Any = None
        self._high_ch_spin: Any = None
        self._dual_ch_chk: Any = None
        self._mpe_chk: Any = None
        self._mpe_pb_range_spin: Any = None
        self._topmost_chk: Any = None
        self._start_armed_chk: Any = None
        self._sharps_flats_chk: Any = None
        self._chord_slide_ms_spin: Any = None
        self._legato_grace_spin: Any = None
        self._legato_finish_chk: Any = None
        self._freeze_grace_spin: Any = None
        self._freeze_tol_spin: Any = None
        self._strum_fast_spin: Any = None
        self._strum_slow_spin: Any = None
        self._strum_auto_fret_grace_spin: Any = None
        self._strum_silent_chk: Any = None

        self._vel_mode_box: Any = None
        self._vel_base_spin: Any = None
        self._vel_sd_spin: Any = None

        self._hall_en_chk: Any = None
        self._manual_kb_rgb_chk: Any = None
        self._hall_status_lbl: Any = None
        self._he_feature_hosts: list[Any] = []
        self._actuation_meter: Any = None
        self._at_meter: Any = None
        self._at_en_chk: Any = None
        self._channel_at_chk: Any = None
        self._at_dz_spin: Any = None
        self._at_start_spin: Any = None
        self._at_end_spin: Any = None
        self._cont_dz_spin: Any = None
        self._smooth_ms_spin: Any = None
        self._space_en_chk: Any = None
        self._space_inv_chk: Any = None
        self._actuation_spin: Any = None
        self._stroke_max_spin: Any = None
        self._cal_use_chk: Any = None
        self._cal_soft_spin: Any = None
        self._cal_hard_spin: Any = None
        self._cal_bins_spin: Any = None
        self._cal_finish_btn: Any = None
        self._cal_cluster_finish_btn: Any = None
        self._cal_cluster_clear_btn: Any = None
        self._cal_status_lbl: Any = None
        self._cal_plot: Any = None

        self._top_oct_box: Any = None
        self._low_oct_box: Any = None

    def is_open(self) -> bool:
        if self._win is None:
            return False
        try:
            return bool(self._win.isVisible())
        except Exception:
            return False

    def open_or_raise(self, parent: Any, tab: str = "settings") -> None:
        from PySide6.QtCore import Qt

        if self._win is None:
            try:
                self._build(parent)
            except Exception:
                self._win = None
                raise
        if parent is not None:
            try:
                parent_top = bool(parent.windowFlags() & Qt.WindowType.WindowStaysOnTopHint)
                cur_flags = self._win.windowFlags()
                has_top = bool(cur_flags & Qt.WindowType.WindowStaysOnTopHint)
                if parent_top != has_top:
                    if parent_top:
                        self._win.setWindowFlags(cur_flags | Qt.WindowType.WindowStaysOnTopHint)
                    else:
                        self._win.setWindowFlags(cur_flags & ~Qt.WindowType.WindowStaysOnTopHint)
            except Exception:
                pass
        self._win.show()
        self._win.raise_()
        self._win.activateWindow()
        set_dark_title_bar(self._win)
        if self._tabs is not None:
            target = self._remap_tab if tab == "remap" else self._settings_tab
            if target is not None:
                self._tabs.setCurrentWidget(target)
        try:
            snap = self._controller.overlay_snapshot()
            self.sync_from_snapshot(snap, armed=snap.armed)
            if tab == "remap":
                self._remap_panel.sync_from_snapshot(snap, force=True)
        except Exception:
            pass

    def close(self) -> None:
        if self._win is None:
            return
        try:
            self._remap_panel.commit_pending()
        except Exception:
            pass
        try:
            self._win.close()
        except Exception:
            pass

    def _build(self, _parent: Any) -> None:
        from PySide6.QtCore import Qt
        from PySide6.QtWidgets import (
            QApplication,
            QCheckBox,
            QComboBox,
            QDoubleSpinBox,
            QGroupBox,
            QHBoxLayout,
            QLabel,
            QPushButton,
            QScrollArea,
            QSpinBox,
            QTabWidget,
            QVBoxLayout,
            QWidget,
        )

        class _ArmedKeyboardInputGuard(QWidget):
            _BLOCKED_EVENT_NAMES = {
                "KeyPress",
                "KeyRelease",
                "InputMethod",
                "ShortcutOverride",
                "Shortcut",
            }

            def __init__(self, window: Any) -> None:
                super().__init__(window)
                self._window = window
                self._armed = False
                self._combos = list(window.findChildren(QComboBox))
                self._popup_roots: list[Any] = []
                for combo in self._combos:
                    try:
                        view = combo.view()
                        self._popup_roots.extend(
                            (view, view.viewport(), view.window())
                        )
                    except Exception:
                        pass

            def _in_settings_scope(self, watched: Any) -> bool:
                current = watched
                for _ in range(32):
                    if current is None:
                        return False
                    if current is self._window:
                        return True
                    if any(current is root for root in self._popup_roots):
                        return True
                    try:
                        current = current.parent()
                    except Exception:
                        return False
                return False

            def set_armed(self, armed: bool) -> None:
                want = bool(armed)
                if self._armed == want:
                    return
                self._armed = want
                if not want:
                    return
                for combo in self._combos:
                    try:
                        combo.hidePopup()
                    except Exception:
                        pass
                try:
                    focus = QApplication.focusWidget()
                    if focus is not None and self._in_settings_scope(focus):
                        focus.clearFocus()
                except Exception:
                    pass

            def eventFilter(self, watched: Any, event: Any) -> bool:
                if not self._armed or not self._in_settings_scope(watched):
                    return False
                try:
                    event_name = getattr(event.type(), "name", "")
                    if callable(event_name):
                        event_name = event_name()
                    return str(event_name) in self._BLOCKED_EVENT_NAMES
                except Exception:
                    return False

        class _Win(QWidget):
            def __init__(self, on_hide_cb: Callable[[], None]) -> None:
                super().__init__()
                self._on_hide_cb = on_hide_cb

            def closeEvent(self, event: Any) -> None:
                self._on_hide_cb()
                event.accept()

        win = _Win(lambda: self._remap_panel.commit_pending())
        def on_hide() -> None:
            self._remap_panel.commit_pending()
            try:
                self._controller.set_settings_geometry(
                    win.x(), win.y(), win.width(), win.height()
                )
            except Exception:
                pass

        win = _Win(on_hide)
        win.setWindowTitle("Linear QWERTY MIDI — Settings")
        win.resize(920, 680)
        sx, sy, sw, sh = (None, None, 920, 680)
        try:
            sx, sy, sw, sh = self._controller.settings_geometry()
        except Exception:
            pass
        win.resize(sw, sh)
        move_window_on_screen(win, sx, sy)
        win.setMinimumSize(720, 480)
        self._win = win
        self._armed_last = None
        self._last_he_ui_state = None
        self._last_settings_sig = None

        outer = QVBoxLayout(win)
        outer.setContentsMargins(6, 6, 6, 6)
        outer.setSpacing(4)

        self._armed_badge = QLabel("[ARMED]")
        self._armed_badge.setStyleSheet(f"color: {ARMED_FG}; font-weight: bold;")
        outer.addWidget(self._armed_badge)

        tabs = QTabWidget()
        self._tabs = tabs
        settings_tab = QWidget()
        remap_tab = QWidget()
        self._settings_tab = settings_tab
        self._remap_tab = remap_tab
        tabs.addTab(settings_tab, "Settings")
        tabs.addTab(remap_tab, "Remap Keys")
        self._remap_panel.build_into(remap_tab)

        def on_tab_changed(idx: int) -> None:
            if tabs.widget(idx) is remap_tab:
                try:
                    self._remap_panel.sync_from_snapshot(
                        self._controller.overlay_snapshot(), force=True
                    )
                except Exception:
                    pass

        tabs.currentChanged.connect(on_tab_changed)
        outer.addWidget(tabs, stretch=1)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll_body = QWidget()
        body = QVBoxLayout(scroll_body)
        body.setContentsMargins(8, 8, 8, 8)
        body.setSpacing(8)
        scroll.setWidget(scroll_body)

        tab_lay = QVBoxLayout(settings_tab)
        tab_lay.setContentsMargins(0, 0, 0, 0)
        tab_lay.addWidget(scroll)

        def reset_settings(panel: str | None = None) -> None:
            apply_settings_reset(self._controller, panel)
            if panel in (None, "Strike velocity") and self._cal_bins_spin is not None:
                self._cal_bins_spin.setValue(12)
            snap = self._controller.overlay_snapshot()
            self._last_settings_sig = None
            self.sync_from_snapshot(snap, armed=snap.armed)

        top_rst = QHBoxLayout()
        hall_status_lbl = QLabel("")
        hall_status_lbl.setWordWrap(True)
        hall_status_lbl.setStyleSheet(f"color: {WARN_FG}; font-weight: bold;")
        self._hall_status_lbl = hall_status_lbl
        top_rst.addWidget(hall_status_lbl, stretch=1)
        rst_all_btn = QPushButton("Reset all settings")
        rst_all_btn.clicked.connect(lambda: reset_settings())
        top_rst.addWidget(rst_all_btn)
        body.addLayout(top_rst)

        def add_reset(box_lay: QVBoxLayout, panel: str, *, label: str = "Reset") -> None:
            r = QHBoxLayout()
            r.addStretch(1)
            b = QPushButton(label)
            b.clicked.connect(lambda: reset_settings(panel))
            r.addWidget(b)
            box_lay.addLayout(r)

        # --- MIDI ---
        midi_gb = QGroupBox("MIDI")
        midi_lay = QVBoxLayout(midi_gb)
        add_reset(midi_lay, "MIDI")

        ch_row = QHBoxLayout()
        ch_row.addWidget(QLabel("Low rows channel"))
        chord_ch_spin = QSpinBox()
        chord_ch_spin.setRange(1, 16)
        chord_ch_spin.valueChanged.connect(
            lambda v: None if self._syncing else self._controller.set_midi_channel(v - 1)
        )
        ch_row.addWidget(chord_ch_spin)
        self._chord_ch_spin = chord_ch_spin

        dual_ch_chk = QCheckBox("Dual channel")
        dual_ch_chk.toggled.connect(
            lambda c: None if self._syncing else self._controller.set_dual_channel(c)
        )
        ch_row.addWidget(dual_ch_chk)
        self._dual_ch_chk = dual_ch_chk

        ch_row.addWidget(QLabel("High rows channel"))
        high_ch_spin = QSpinBox()
        high_ch_spin.setRange(1, 16)
        high_ch_spin.valueChanged.connect(
            lambda v: None if self._syncing else self._controller.set_channel_high_rows(v - 1)
        )
        ch_row.addWidget(high_ch_spin)
        self._high_ch_spin = high_ch_spin

        ch_row2 = QHBoxLayout()
        mpe_chk = QCheckBox("MPE (channels 2–16)")
        mpe_chk.toggled.connect(
            lambda c: None if self._syncing else self._controller.set_mpe_enabled(c)
        )
        ch_row2.addWidget(mpe_chk)
        self._mpe_chk = mpe_chk

        ch_row2.addWidget(QLabel("MPE bend range (± semitones)"))
        mpe_pb_spin = QSpinBox()
        mpe_pb_spin.setRange(1, 96)
        mpe_pb_spin.setValue(48)
        mpe_pb_spin.valueChanged.connect(
            lambda v: None if self._syncing else self._controller.set_mpe_pb_range(float(v))
        )
        ch_row2.addWidget(mpe_pb_spin)
        self._mpe_pb_range_spin = mpe_pb_spin
        ch_row.addStretch(1)
        ch_row2.addStretch(1)
        midi_lay.addLayout(ch_row)
        midi_lay.addLayout(ch_row2)

        midi_lay.addWidget(
            _muted_note(
                "Dual channel sends the top rows on the Low rows channel and the bottom rows on the High rows channel, "
                "so each hand can play its own instrument. "
                "MPE assigns each held note its own channel (2–16) with channel 1 as master for per-key modulation and aftertouch. "
                "Dual channel and MPE are alternative modes: turning one on turns the other off. "
                "Sustain row targets live on each Sustain key in Remap Keys."
            )
        )
        midi_lay.addWidget(
            _muted_note(
                "Warning: In Ableton Live (and other DAWs), enable MPE on this MIDI input port in "
                "Preferences -> Link, Tempo & MIDI and on your MPE-capable instrument/plugin for MPE, Chord Slide, and Legato Glide to work properly.",
                color=ACTION_FG,
                bold=True,
            )
        )
        body.addWidget(midi_gb)

        # --- Window ---
        win_gb = QGroupBox("Window")
        win_lay = QVBoxLayout(win_gb)
        add_reset(win_lay, "Window")
        win_row = QHBoxLayout()
        topmost_chk = QCheckBox("Always on top")
        topmost_chk.toggled.connect(
            lambda c: None if self._syncing else self._controller.set_overlay_always_on_top(c)
        )
        win_row.addWidget(topmost_chk)
        self._topmost_chk = topmost_chk

        start_armed_chk = QCheckBox("Start armed")
        start_armed_chk.toggled.connect(
            lambda c: None if self._syncing else self._controller.set_start_armed_pref(c)
        )
        win_row.addWidget(start_armed_chk)
        self._start_armed_chk = start_armed_chk

        sharps_flats_chk = QCheckBox("Display sharps as flats")
        sharps_flats_chk.toggled.connect(
            lambda c: None if self._syncing else self._controller.set_sharps_as_flats(c)
        )
        win_row.addWidget(sharps_flats_chk)
        self._sharps_flats_chk = sharps_flats_chk
        win_row.addStretch(1)
        win_lay.addLayout(win_row)
        body.addWidget(win_gb)

        # --- Velocity ---
        vel_gb = QGroupBox("Velocity")
        vel_lay = QVBoxLayout(vel_gb)
        add_reset(vel_lay, "Non-HE Velocity", label="Reset standard velocity")
        nhe_row = QHBoxLayout()

        def emit_non_he() -> None:
            if self._syncing:
                return
            self._controller.set_non_he_velocity_settings(
                mode=self._vel_mode_box.currentText(),
                baseline=int(self._vel_base_spin.value()),
                sd=float(self._vel_sd_spin.value()),
            )

        nhe_row.addWidget(QLabel("Standard mode"))
        vel_mode_box = QComboBox()
        vel_mode_box.addItems(["humanize", "fixed"])
        vel_mode_box.currentTextChanged.connect(lambda _t: emit_non_he())
        nhe_row.addWidget(vel_mode_box)
        self._vel_mode_box = vel_mode_box

        nhe_row.addWidget(QLabel("Baseline"))
        vel_base_spin = QSpinBox()
        vel_base_spin.setRange(1, 127)
        vel_base_spin.setSingleStep(5)
        vel_base_spin.setValue(80)
        vel_base_spin.valueChanged.connect(lambda _v: emit_non_he())
        nhe_row.addWidget(vel_base_spin)
        self._vel_base_spin = vel_base_spin

        nhe_row.addWidget(QLabel("Spread"))
        vel_sd_spin = QDoubleSpinBox()
        vel_sd_spin.setRange(0.0, 60.0)
        vel_sd_spin.setSingleStep(2.0)
        vel_sd_spin.setDecimals(1)
        vel_sd_spin.setValue(12.0)
        vel_sd_spin.valueChanged.connect(lambda _v: emit_non_he())
        nhe_row.addWidget(vel_sd_spin)
        self._vel_sd_spin = vel_sd_spin
        nhe_row.addStretch(1)
        vel_lay.addLayout(nhe_row)
        vel_lay.addWidget(
            _muted_note(
                "Used when no Hall-Effect keyboard is active. Humanize adds natural variation around your baseline velocity. "
                "On the key map, v = velocity (for example, v=80 sets velocity and v+24 / v-24 shifts it)."
            )
        )

        # Hall-Effect Strike Velocity & Calibration (greyed out when no HE keyboard)
        vel_he_host = QWidget()
        he_host_lay = QVBoxLayout(vel_he_host)
        he_host_lay.setContentsMargins(0, 6, 0, 0)
        he_host_lay.setSpacing(6)
        self._he_feature_hosts.append(vel_he_host)

        he_host_lay.addWidget(
            _muted_note(
                "Hall-Effect Strike Velocity & Actuation (Hall-Effect keyboard only — greyed out when none is connected):",
                bold=True,
            )
        )
        add_reset(he_host_lay, "Strike velocity", label="Reset velocity calibration")
        sv_row = QHBoxLayout()
        sv_row.addWidget(QLabel("Actuation raw"))
        actuation_spin = QSpinBox()
        actuation_spin.setRange(40, 450)
        actuation_spin.valueChanged.connect(
            lambda v: None if self._syncing else self._controller.set_hall_actuation_raw(v)
        )
        sv_row.addWidget(actuation_spin)
        self._actuation_spin = actuation_spin

        sv_row.addWidget(QLabel("Stroke max (milliseconds)"))
        stroke_max_spin = QDoubleSpinBox()
        stroke_max_spin.setRange(20.0, 400.0)
        stroke_max_spin.setSingleStep(10.0)
        stroke_max_spin.setDecimals(0)
        stroke_max_spin.valueChanged.connect(
            lambda v: None if self._syncing else self._controller.set_stroke_max_ms(float(v))
        )
        sv_row.addWidget(stroke_max_spin)
        self._stroke_max_spin = stroke_max_spin

        cal_use_chk = QCheckBox("Use strike calibration")
        cal_use_chk.toggled.connect(
            lambda c: None if self._syncing else self._controller.set_strike_calibration_enabled(c)
        )
        sv_row.addWidget(cal_use_chk)
        self._cal_use_chk = cal_use_chk
        sv_row.addStretch(1)
        he_host_lay.addLayout(sv_row)

        actuation_meter = _ActuationMeter()
        self._actuation_meter = actuation_meter
        he_host_lay.addWidget(actuation_meter)
        he_host_lay.addWidget(
            _muted_note(
                "Actuation raw sets how far down a key must travel before firing a note (lower = lighter hair-trigger; higher = deeper press). "
                "Press any key slowly to watch the live bar cross the yellow actuation line."
            )
        )

        he_host_lay.addWidget(
            _muted_note(
                "Output MIDI range: Soft MIDI and Hard MIDI set the minimum and maximum velocity mapped by Sweep."
            )
        )
        cal_row1 = QHBoxLayout()

        cal_row1.addWidget(QLabel("Soft MIDI"))
        cal_soft_spin = QSpinBox()
        cal_soft_spin.setRange(1, 127)
        cal_soft_spin.setValue(1)
        cal_soft_spin.valueChanged.connect(
            lambda _v: None
            if self._syncing
            else self._controller.set_strike_calibration_midi(
                midi_soft=int(self._cal_soft_spin.value()),
                midi_hard=int(self._cal_hard_spin.value()),
            )
        )
        cal_row1.addWidget(cal_soft_spin)
        self._cal_soft_spin = cal_soft_spin

        cal_row1.addWidget(QLabel("Hard MIDI"))
        cal_hard_spin = QSpinBox()
        cal_hard_spin.setRange(1, 127)
        cal_hard_spin.setValue(127)
        cal_hard_spin.valueChanged.connect(
            lambda _v: None
            if self._syncing
            else self._controller.set_strike_calibration_midi(
                midi_soft=int(self._cal_soft_spin.value()),
                midi_hard=int(self._cal_hard_spin.value()),
            )
        )
        cal_row1.addWidget(cal_hard_spin)
        self._cal_hard_spin = cal_hard_spin
        cal_row1.addStretch(1)
        he_host_lay.addLayout(cal_row1)

        he_host_lay.addWidget(
            _muted_note(
                "General sweep vs. Bins: General sweep (Start sweep -> play -> Finish sweep) records strikes across your full range; "
                "Bins sets how many curve knots (default 12) Finish sweep fits (more bins = finer curve, fewer = smoother). "
                "How to play soft to hard: click Start sweep, play 15+ single notes on a regular key starting as softly as you can reliably actuate "
                "and ramping smoothly through medium hits up to your hardest comfortable hit (cover the full range evenly), then click Finish sweep."
            )
        )
        cal_sweep_row = QHBoxLayout()
        cal_sweep_row.addWidget(QLabel("Bins"))
        cal_bins_spin = QSpinBox()
        cal_bins_spin.setRange(3, 15)
        cal_bins_spin.setValue(12)
        cal_sweep_row.addWidget(cal_bins_spin)
        self._cal_bins_spin = cal_bins_spin

        sweep_btn = QPushButton("Start sweep")
        sweep_btn.clicked.connect(
            lambda: self._controller.start_strike_calibration_sweep(
                n_bins=int(self._cal_bins_spin.value())
            )
        )
        cal_sweep_row.addWidget(sweep_btn)

        cal_finish_btn = QPushButton("Finish sweep")
        cal_finish_btn.clicked.connect(self._controller.finish_strike_calibration_sweep)
        cal_sweep_row.addWidget(cal_finish_btn)
        self._cal_finish_btn = cal_finish_btn
        cal_sweep_row.addStretch(1)
        he_host_lay.addLayout(cal_sweep_row)

        he_host_lay.addWidget(
            _muted_note(
                "Fine-tuning: Softer/Harder nudge the curve up or down. Start cluster records 3+ repeats at one dynamic (e.g. medium) to pin that level on the curve."
            )
        )
        cal_row2 = QHBoxLayout()
        for label, delta in (
            ("Softer -10", -10.0),
            ("Softer -5", -5.0),
            ("Harder +5", 5.0),
            ("Harder +10", 10.0),
        ):
            b = QPushButton(label)
            b.clicked.connect(
                lambda _c=False, d=delta: self._controller.bias_strike_calibration(d)
            )
            cal_row2.addWidget(b)

        cl_start_btn = QPushButton("Start cluster")
        cl_start_btn.clicked.connect(self._controller.start_strike_calibration_cluster)
        cal_row2.addWidget(cl_start_btn)

        cl_finish_btn = QPushButton("Finish cluster")
        cl_finish_btn.clicked.connect(self._controller.finish_strike_calibration_cluster)
        cal_row2.addWidget(cl_finish_btn)
        self._cal_cluster_finish_btn = cl_finish_btn

        cl_clear_btn = QPushButton("Clear clusters")
        cl_clear_btn.clicked.connect(self._controller.clear_strike_calibration_clusters)
        cal_row2.addWidget(cl_clear_btn)
        self._cal_cluster_clear_btn = cl_clear_btn

        cal_row2.addStretch(1)
        he_host_lay.addLayout(cal_row2)

        cal_status_lbl = QLabel("")
        cal_status_lbl.setWordWrap(True)
        cal_status_lbl.setStyleSheet(f"color: {STATUS_FG};")
        self._cal_status_lbl = cal_status_lbl
        he_host_lay.addWidget(cal_status_lbl)

        cal_plot = _StrikeCalibrationPlot(self._controller)
        self._cal_plot = cal_plot
        he_host_lay.addWidget(cal_plot)

        vel_lay.addWidget(vel_he_host)
        body.addWidget(vel_gb)

        # --- Aftertouch (Hall-Effect only) ---
        at_gb = QGroupBox("Aftertouch (Hall-Effect only)")
        at_gb_lay = QVBoxLayout(at_gb)
        at_he_host = QWidget()
        at_host_lay = QVBoxLayout(at_he_host)
        at_host_lay.setContentsMargins(0, 0, 0, 0)
        at_host_lay.setSpacing(6)
        self._he_feature_hosts.append(at_he_host)

        at_row1 = QHBoxLayout()
        at_en_chk = QCheckBox("Aftertouch")
        at_en_chk.toggled.connect(
            lambda c: None if self._syncing else self._controller.set_aftertouch_enabled(c)
        )
        at_row1.addWidget(at_en_chk)
        self._at_en_chk = at_en_chk

        channel_at_chk = QCheckBox("Channel Aftertouch")
        channel_at_chk.toggled.connect(
            lambda c: None if self._syncing else self._controller.set_channel_at_enabled(c)
        )
        at_row1.addWidget(channel_at_chk)
        self._channel_at_chk = channel_at_chk

        at_row1.addWidget(QLabel("Aftertouch deadzone"))
        at_dz_spin = QDoubleSpinBox()
        at_dz_spin.setRange(0.0, 0.90)
        at_dz_spin.setSingleStep(0.05)
        at_dz_spin.setDecimals(2)
        at_dz_spin.valueChanged.connect(
            lambda v: None if self._syncing else self._controller.set_aftertouch_deadzone(v)
        )
        at_row1.addWidget(at_dz_spin)
        self._at_dz_spin = at_dz_spin

        at_row1.addWidget(QLabel("Start %"))
        at_start_spin = QSpinBox()
        at_start_spin.setRange(0, 100)
        at_start_spin.setSingleStep(5)
        at_start_spin.valueChanged.connect(
            lambda v: None if self._syncing else self._controller.set_aftertouch_start_pct(v)
        )
        at_row1.addWidget(at_start_spin)
        self._at_start_spin = at_start_spin

        at_row1.addWidget(QLabel("End %"))
        at_end_spin = QSpinBox()
        at_end_spin.setRange(0, 100)
        at_end_spin.setSingleStep(5)
        at_end_spin.valueChanged.connect(
            lambda v: None if self._syncing else self._controller.set_aftertouch_end_pct(v)
        )
        at_row1.addWidget(at_end_spin)
        self._at_end_spin = at_end_spin
        at_row1.addStretch(1)
        at_host_lay.addLayout(at_row1)

        at_meter = _AftertouchMeter()
        self._at_meter = at_meter
        at_host_lay.addWidget(at_meter)

        at_host_lay.addWidget(
            _muted_note(
                "Polyphonic/MPE Aftertouch sends live finger pressure per key. "
                "Channel Aftertouch sends one shared pressure across the whole MIDI channel — enable it if using older or non-MPE instruments that only respond to global channel pressure."
            )
        )
        at_gb_lay.addWidget(at_he_host)
        body.addWidget(at_gb)

        # --- Slide, Glide & Expression ---
        expr_gb = QGroupBox("Slide, Glide & Expression")
        expr_lay = QVBoxLayout(expr_gb)
        add_reset(expr_lay, "Expression")

        ex_row1 = QHBoxLayout()
        ex_row1.addWidget(QLabel("Chord slide duration (milliseconds)"))
        chord_slide_ms_spin = QSpinBox()
        chord_slide_ms_spin.setRange(50, 2000)
        chord_slide_ms_spin.setSingleStep(25)
        chord_slide_ms_spin.setValue(300)
        chord_slide_ms_spin.valueChanged.connect(
            lambda v: None if self._syncing else self._controller.set_chord_slide_ms(v)
        )
        ex_row1.addWidget(chord_slide_ms_spin)
        self._chord_slide_ms_spin = chord_slide_ms_spin
        ex_row1.addStretch(1)
        expr_lay.addLayout(ex_row1)
        expr_lay.addWidget(
            _muted_note(
                "MPE Chord Slide: Bends all notes of a held or sustained chord into a newly pressed chord while the Slide key is held."
            )
        )

        ex_row2 = QHBoxLayout()
        ex_row2.addWidget(QLabel("Legato glide overlap grace (milliseconds)"))
        legato_grace_spin = QSpinBox()
        legato_grace_spin.setRange(0, 500)
        legato_grace_spin.setSingleStep(10)
        legato_grace_spin.setValue(100)
        legato_grace_spin.valueChanged.connect(
            lambda v: None if self._syncing else self._controller.set_legato_glide_grace_ms(v)
        )
        ex_row2.addWidget(legato_grace_spin)
        self._legato_grace_spin = legato_grace_spin

        legato_finish_chk = QCheckBox("Finish legato glide on early key release")
        legato_finish_chk.setChecked(True)
        legato_finish_chk.toggled.connect(
            lambda c: None if self._syncing else self._controller.set_legato_glide_finish_on_release(c)
        )
        ex_row2.addWidget(legato_finish_chk)
        self._legato_finish_chk = legato_finish_chk
        ex_row2.addStretch(1)
        expr_lay.addLayout(ex_row2)
        expr_lay.addWidget(
            _muted_note(
                "Legato Glide: For melodic lines — hold the Glide key and each released note automatically bends into the next note you press. "
                "Overlap grace waits briefly before spawning a second voice."
            )
        )

        ex_row3 = QHBoxLayout()
        ex_row3.addWidget(QLabel("Freeze CC grace (milliseconds)"))
        freeze_grace_spin = QSpinBox()
        freeze_grace_spin.setRange(0, 500)
        freeze_grace_spin.setSingleStep(5)
        freeze_grace_spin.setValue(30)
        freeze_grace_spin.valueChanged.connect(
            lambda v: None if self._syncing else self._controller.set_freeze_cc_grace_ms(v)
        )
        ex_row3.addWidget(freeze_grace_spin)
        self._freeze_grace_spin = freeze_grace_spin

        ex_row3.addWidget(QLabel("Freeze CC pickup tolerance (MIDI units)"))
        freeze_tol_spin = QSpinBox()
        freeze_tol_spin.setRange(0, 30)
        freeze_tol_spin.setValue(5)
        freeze_tol_spin.valueChanged.connect(
            lambda v: None if self._syncing else self._controller.set_freeze_cc_pickup_tolerance(v)
        )
        ex_row3.addWidget(freeze_tol_spin)
        self._freeze_tol_spin = freeze_tol_spin
        ex_row3.addStretch(1)
        expr_lay.addLayout(ex_row3)
        expr_lay.addWidget(
            _muted_note(
                "Freeze CC: Locks active CC keys when pressed; after the grace period and releasing the key, press back within the pickup tolerance to resume."
            )
        )

        ex_row4 = QHBoxLayout()
        ex_row4.addWidget(QLabel("Strum min gap (fast, ms)"))
        strum_fast_spin = QSpinBox()
        strum_fast_spin.setRange(1, 200)
        strum_fast_spin.setSingleStep(2)
        strum_fast_spin.setValue(10)
        strum_fast_spin.valueChanged.connect(
            lambda v: None if self._syncing else self._controller.set_strum_fast_ms(v)
        )
        ex_row4.addWidget(strum_fast_spin)
        self._strum_fast_spin = strum_fast_spin

        ex_row4.addWidget(QLabel("Strum max gap (slow, ms)"))
        strum_slow_spin = QSpinBox()
        strum_slow_spin.setRange(5, 500)
        strum_slow_spin.setSingleStep(5)
        strum_slow_spin.setValue(85)
        strum_slow_spin.valueChanged.connect(
            lambda v: None if self._syncing else self._controller.set_strum_slow_ms(v)
        )
        ex_row4.addWidget(strum_slow_spin)
        self._strum_slow_spin = strum_slow_spin

        ex_row5 = QHBoxLayout()
        ex_row5.addWidget(QLabel("Strum auto-fret grace after release (ms)"))
        strum_auto_fret_grace_spin = QSpinBox()
        strum_auto_fret_grace_spin.setRange(0, 500)
        strum_auto_fret_grace_spin.setSingleStep(10)
        strum_auto_fret_grace_spin.setValue(100)
        strum_auto_fret_grace_spin.valueChanged.connect(
            lambda v: None
            if self._syncing
            else self._controller.set_strum_auto_fret_grace_ms(v)
        )
        ex_row5.addWidget(strum_auto_fret_grace_spin)
        ex_row5.addStretch(1)
        self._strum_auto_fret_grace_spin = strum_auto_fret_grace_spin

        strum_silent_chk = QCheckBox("Always silent fret")
        strum_silent_chk.toggled.connect(
            lambda c: None if self._syncing else self._controller.set_strum_silent_fret(c)
        )
        ex_row4.addWidget(strum_silent_chk)
        self._strum_silent_chk = strum_silent_chk
        ex_row4.addStretch(1)
        expr_lay.addLayout(ex_row4)
        expr_lay.addLayout(ex_row5)
        expr_lay.addWidget(
            _muted_note(
                "Strum: Remap keys to Strum (Low->High / High->Low). Quick presses strum near min gap; light/slow presses strum near max gap. "
                "Strummed notes release when their chord keys or the Strum key is released (unless sustained). After Strum release, auto-fret mode stays active for the grace period; hold a strum key before fretting or remap a Strum Silent Fret key to fret silently."
            )
        )

        expr_he_host = QWidget()
        expr_he_lay = QVBoxLayout(expr_he_host)
        expr_he_lay.setContentsMargins(0, 4, 0, 0)
        expr_he_lay.setSpacing(6)
        self._he_feature_hosts.append(expr_he_host)

        he_row2 = QHBoxLayout()
        he_row2.addWidget(QLabel("Continuous deadzone (Hall-Effect only)"))
        cont_dz_spin = QDoubleSpinBox()
        cont_dz_spin.setRange(0.0, 0.90)
        cont_dz_spin.setSingleStep(0.02)
        cont_dz_spin.setDecimals(2)
        cont_dz_spin.valueChanged.connect(
            lambda v: None if self._syncing else self._controller.set_continuous_deadzone(v)
        )
        he_row2.addWidget(cont_dz_spin)
        self._cont_dz_spin = cont_dz_spin

        he_row2.addWidget(QLabel("Chord slide smoothing (milliseconds, Hall-Effect only)"))
        smooth_ms_spin = QSpinBox()
        smooth_ms_spin.setRange(0, 100)
        smooth_ms_spin.setSingleStep(5)
        smooth_ms_spin.valueChanged.connect(
            lambda v: None if self._syncing else self._controller.set_chord_slide_smooth_ms(v)
        )
        he_row2.addWidget(smooth_ms_spin)
        self._smooth_ms_spin = smooth_ms_spin
        he_row2.addStretch(1)
        expr_he_lay.addLayout(he_row2)
        expr_he_lay.addWidget(
            _muted_note(
                "Continuous deadzone sets how far you must press a continuous control key (Pitch Bend, CC, Chord Slide, or Space pedal) before it starts sending, preventing wobble. "
                "Chord slide smoothing averages finger jitter during continuous Chord Slide (0 ms = raw unfiltered response)."
            )
        )

        he_row3 = QHBoxLayout()
        space_en_chk = QCheckBox("Space continuous sustain (Hall-Effect only)")
        space_en_chk.toggled.connect(
            lambda c: None if self._syncing else self._controller.set_space_pedal_enabled(c)
        )
        he_row3.addWidget(space_en_chk)
        self._space_en_chk = space_en_chk

        space_inv_chk = QCheckBox("Invert Space (Hall-Effect only)")
        space_inv_chk.toggled.connect(
            lambda c: None if self._syncing else self._controller.set_space_pedal_invert(c)
        )
        he_row3.addWidget(space_inv_chk)
        self._space_inv_chk = space_inv_chk
        he_row3.addStretch(1)
        expr_he_lay.addLayout(he_row3)
        expr_lay.addWidget(expr_he_host)
        body.addWidget(expr_gb)

        # --- Hall-Effect Hardware & RGB ---
        he_gb = QGroupBox("Hall-Effect Hardware & RGB")
        he_lay = QVBoxLayout(he_gb)
        he_hdr = QHBoxLayout()
        hall_en_chk = QCheckBox("Hall-Effect keyboard enabled")
        hall_en_chk.toggled.connect(
            lambda c: None if self._syncing else self._controller.set_hall_enabled(c)
        )
        he_hdr.addWidget(hall_en_chk)
        self._hall_en_chk = hall_en_chk

        manual_rgb_chk = QCheckBox("Manual Update KB RGB button (disable auto-flash)")
        manual_rgb_chk.toggled.connect(
            lambda c: None if self._syncing else self._controller.set_manual_kb_rgb(c)
        )
        he_hdr.addWidget(manual_rgb_chk)
        self._manual_kb_rgb_chk = manual_rgb_chk
        he_hdr.addStretch(1)
        he_lay.addLayout(he_hdr)
        body.addWidget(he_gb)

        # --- Layout ---
        lay_gb = QGroupBox("Layout")
        lay_v = QVBoxLayout(lay_gb)
        add_reset(lay_v, "Layout")
        lay_row = QHBoxLayout()
        lay_row.addWidget(QLabel("Top rows octave"))
        top_oct_box = QComboBox()
        top_oct_box.addItems(list(ROW_OCTAVE_SEMITONE_CHOICES))
        top_oct_box.setCurrentText("+0")
        top_oct_box.currentTextChanged.connect(
            lambda t: None
            if self._syncing
            else self._controller.set_high_row_octave_offset(parse_row_octave_ui(t))
        )
        lay_row.addWidget(top_oct_box)
        self._top_oct_box = top_oct_box

        lay_row.addWidget(QLabel("Bottom rows octave"))
        low_oct_box = QComboBox()
        low_oct_box.addItems(list(ROW_OCTAVE_SEMITONE_CHOICES))
        low_oct_box.setCurrentText("+0")
        low_oct_box.currentTextChanged.connect(
            lambda t: None
            if self._syncing
            else self._controller.set_lower_row_octave_offset(parse_row_octave_ui(t))
        )
        lay_row.addWidget(low_oct_box)
        self._low_oct_box = low_oct_box
        lay_row.addStretch(1)
        lay_v.addLayout(lay_row)
        lay_v.addWidget(
            _muted_note(
                "Shifts the base pitch of the top two rows or bottom two rows independently (12 semitones = 1 octave)."
            )
        )
        body.addWidget(lay_gb)
        body.addStretch(1)
        disable_wheel_on_inputs(win)

        self._keyboard_input_guard = _ArmedKeyboardInputGuard(win)
        app = QApplication.instance()
        if app is not None:
            app.installEventFilter(self._keyboard_input_guard)

    def sync_from_snapshot(self, snap: OverlaySnapshot, *, armed: bool) -> None:
        if not self.is_open():
            return

        if armed and self._armed_last is False and self._win is not None:
            from PySide6.QtWidgets import QDoubleSpinBox, QSpinBox

            for spin_type in (QSpinBox, QDoubleSpinBox):
                for spin in self._win.findChildren(spin_type):
                    if spin.lineEdit().hasFocus():
                        spin.interpretText()
        if self._keyboard_input_guard is not None:
            self._keyboard_input_guard.set_armed(armed)

        if self._armed_last != bool(armed):
            self._armed_last = bool(armed)
            if self._win is not None:
                self._win.setWindowTitle(
                    "Linear QWERTY MIDI — Settings  [ARMED]"
                    if armed
                    else "Linear QWERTY MIDI — Settings  [DISARMED]"
                )
            if self._armed_badge is not None:
                self._armed_badge.setText(
                    "[ARMED]  (Ctrl+Shift+A to disarm)"
                    if armed
                    else "[DISARMED]  (Ctrl+Shift+A to arm)"
                )
                self._armed_badge.setStyleSheet(
                    f"color: {ARMED_FG if armed else DISARMED_FG}; font-weight: bold;"
                )

        he_active = bool(snap.hall_velocity and snap.hall_hardware_ready)
        he_ui_state = (bool(snap.hall_hardware_ready), bool(snap.hall_velocity), he_active)
        if he_ui_state != self._last_he_ui_state:
            self._last_he_ui_state = he_ui_state
            if self._hall_status_lbl is not None:
                if not snap.hall_hardware_ready:
                    self._hall_status_lbl.setText(
                        "No Hall-Effect keyboard connected — Hall-Effect keyboard features are disabled."
                    )
                    self._hall_status_lbl.setStyleSheet(f"color: {WARN_FG}; font-weight: bold;")
                elif not snap.hall_velocity:
                    self._hall_status_lbl.setText(
                        "Hall-Effect keyboard disabled — check 'Hall-Effect keyboard enabled' to use analog features."
                    )
                    self._hall_status_lbl.setStyleSheet(f"color: {WARN_FG}; font-weight: bold;")
                else:
                    self._hall_status_lbl.setText("Hall-Effect keyboard connected and active.")
                    self._hall_status_lbl.setStyleSheet(f"color: {ARMED_FG}; font-weight: bold;")
            if self._hall_en_chk is not None:
                self._hall_en_chk.setEnabled(bool(snap.hall_hardware_ready))
            for host in self._he_feature_hosts:
                host.setEnabled(he_active)

        if self._actuation_meter is not None:
            self._actuation_meter.set_state(
                live_raw=int(snap.live_hall_max_raw),
                actuation_raw=int(snap.settings_actuation_raw),
                scale_max=int(snap.settings_hall_scale_max),
            )
        if self._at_meter is not None:
            self._at_meter.set_value(int(snap.live_aftertouch_max))

        settings_sig = (
            snap.high_row_octave_offset,
            snap.lower_row_octave_offset,
            snap.settings_midi_channel,
            snap.settings_channel_high_rows,
            snap.settings_dual_channel,
            snap.settings_mpe,
            snap.settings_mpe_pb_range,
            snap.settings_overlay_always_on_top,
            snap.settings_start_armed,
            snap.settings_sharps_as_flats,
            snap.settings_manual_kb_rgb,
            snap.settings_aftertouch_enabled,
            snap.settings_channel_at,
            snap.settings_aftertouch_deadzone,
            snap.settings_aftertouch_start_pct,
            snap.settings_aftertouch_end_pct,
            snap.settings_chord_slide_ms,
            snap.settings_chord_slide_smooth_ms,
            snap.settings_legato_glide_grace_ms,
            snap.settings_legato_glide_finish_on_release,
            snap.settings_freeze_cc_grace_ms,
            snap.settings_freeze_cc_pickup_tolerance,
            snap.settings_strum_fast_ms,
            snap.settings_strum_slow_ms,
            snap.settings_strum_auto_fret_grace_ms,
            snap.settings_strum_silent_fret,
            snap.continuous_deadzone,
            snap.settings_space_pedal_enabled,
            snap.settings_space_pedal_invert,
            snap.hall_velocity,
            snap.settings_vel_mode,
            snap.settings_vel_baseline,
            snap.settings_vel_sd,
            snap.settings_vel_correlation,
            snap.settings_actuation_raw,
            snap.settings_stroke_max_ms,
            snap.strike_cal_midi_soft,
            snap.strike_cal_midi_hard,
            snap.strike_cal_enabled,
            snap.strike_cal_hint,
            snap.strike_cal_signal_soft,
            snap.strike_cal_signal_hard,
            snap.strike_cal_sweep_active,
            len(snap.strike_cal_sweep_samples),
            snap.strike_cal_cluster_active,
            snap.strike_cal_cluster_samples,
            snap.strike_cal_cluster_count,
            snap.strike_cal_knots,
            snap.strike_cal_clusters,
        )
        if settings_sig != self._last_settings_sig:
            self._last_settings_sig = settings_sig
            self._sync_settings_vars(snap)

        if (
            self._tabs is not None
            and self._remap_tab is not None
            and self._tabs.currentWidget() is self._remap_tab
        ):
            self._remap_panel.sync_from_snapshot(snap)

    def _sync_settings_vars(self, snap: OverlaySnapshot) -> None:
        self._syncing = True
        try:
            want_top = f"{int(snap.high_row_octave_offset):+d}"
            if want_top in ROW_OCTAVE_SEMITONE_CHOICES:
                self._top_oct_box.setCurrentText(want_top)
            want_low = f"{int(snap.lower_row_octave_offset):+d}"
            if want_low in ROW_OCTAVE_SEMITONE_CHOICES:
                self._low_oct_box.setCurrentText(want_low)
            if not self._chord_ch_spin.hasFocus():
                self._chord_ch_spin.setValue(int(snap.settings_midi_channel) + 1)
            if not self._high_ch_spin.hasFocus():
                self._high_ch_spin.setValue(int(snap.settings_channel_high_rows) + 1)
            self._dual_ch_chk.setChecked(bool(snap.settings_dual_channel))
            self._mpe_chk.setChecked(bool(snap.settings_mpe))
            if not self._mpe_pb_range_spin.hasFocus():
                self._mpe_pb_range_spin.setValue(int(round(snap.settings_mpe_pb_range)))
            self._topmost_chk.setChecked(bool(snap.settings_overlay_always_on_top))
            self._start_armed_chk.setChecked(bool(snap.settings_start_armed))
            self._sharps_flats_chk.setChecked(bool(snap.settings_sharps_as_flats))

            if not self._chord_slide_ms_spin.hasFocus():
                self._chord_slide_ms_spin.setValue(int(snap.settings_chord_slide_ms))
            if not self._legato_grace_spin.hasFocus():
                self._legato_grace_spin.setValue(int(snap.settings_legato_glide_grace_ms))
            self._legato_finish_chk.setChecked(bool(snap.settings_legato_glide_finish_on_release))
            if not self._freeze_grace_spin.hasFocus():
                self._freeze_grace_spin.setValue(int(snap.settings_freeze_cc_grace_ms))
            if not self._freeze_tol_spin.hasFocus():
                self._freeze_tol_spin.setValue(int(snap.settings_freeze_cc_pickup_tolerance))
            if not self._strum_fast_spin.hasFocus():
                self._strum_fast_spin.setValue(int(snap.settings_strum_fast_ms))
            if not self._strum_slow_spin.hasFocus():
                self._strum_slow_spin.setValue(int(snap.settings_strum_slow_ms))
            if not self._strum_auto_fret_grace_spin.hasFocus():
                self._strum_auto_fret_grace_spin.setValue(
                    int(snap.settings_strum_auto_fret_grace_ms)
                )
            self._strum_silent_chk.setChecked(bool(snap.settings_strum_silent_fret))

            self._vel_mode_box.setCurrentText(str(snap.settings_vel_mode))
            if not self._vel_base_spin.hasFocus():
                self._vel_base_spin.setValue(int(snap.settings_vel_baseline))
            if not self._vel_sd_spin.hasFocus():
                self._vel_sd_spin.setValue(float(snap.settings_vel_sd))

            self._hall_en_chk.setChecked(bool(snap.hall_velocity))
            self._manual_kb_rgb_chk.setChecked(bool(snap.settings_manual_kb_rgb))
            self._at_en_chk.setChecked(bool(snap.settings_aftertouch_enabled))
            self._channel_at_chk.setChecked(bool(snap.settings_channel_at))
            if not self._at_dz_spin.hasFocus():
                self._at_dz_spin.setValue(float(snap.settings_aftertouch_deadzone))
            if not self._at_start_spin.hasFocus():
                self._at_start_spin.setValue(int(snap.settings_aftertouch_start_pct))
            if not self._at_end_spin.hasFocus():
                self._at_end_spin.setValue(int(snap.settings_aftertouch_end_pct))
            if not self._cont_dz_spin.hasFocus():
                self._cont_dz_spin.setValue(float(snap.continuous_deadzone))
            if not self._smooth_ms_spin.hasFocus():
                self._smooth_ms_spin.setValue(int(snap.settings_chord_slide_smooth_ms))
            self._space_en_chk.setChecked(bool(snap.settings_space_pedal_enabled))
            self._space_inv_chk.setChecked(bool(snap.settings_space_pedal_invert))
            if not self._actuation_spin.hasFocus():
                self._actuation_spin.setValue(int(snap.settings_actuation_raw))
            if not self._stroke_max_spin.hasFocus():
                self._stroke_max_spin.setValue(float(snap.settings_stroke_max_ms))
            self._cal_use_chk.setChecked(bool(snap.strike_cal_enabled))
            if not self._cal_soft_spin.hasFocus():
                self._cal_soft_spin.setValue(int(snap.strike_cal_midi_soft))
            if not self._cal_hard_spin.hasFocus():
                self._cal_hard_spin.setValue(int(snap.strike_cal_midi_hard))

            min_s = int(snap.strike_cal_sweep_min_samples)
            self._cal_finish_btn.setEnabled(
                bool(snap.strike_cal_sweep_active and len(snap.strike_cal_sweep_samples) >= min_s)
            )
            self._cal_cluster_finish_btn.setEnabled(
                bool(snap.strike_cal_cluster_active and int(snap.strike_cal_cluster_samples) >= 3)
            )
            self._cal_cluster_clear_btn.setEnabled(int(snap.strike_cal_cluster_count) > 0)
            sig_bits = []
            if snap.strike_cal_signal_soft > 0 or snap.strike_cal_hint:
                sig_bits.append(f"soft@{snap.strike_cal_signal_soft:.1f}")
            if snap.strike_cal_signal_hard > snap.strike_cal_signal_soft:
                sig_bits.append(f"hard@{snap.strike_cal_signal_hard:.1f}")
            self._cal_status_lbl.setText(
                snap.strike_cal_hint or (" · ".join(sig_bits) if sig_bits else "")
            )
            self._cal_plot.set_data(
                snap.strike_cal_sweep_samples,
                snap.strike_cal_knots,
                snap.strike_cal_clusters,
            )
        finally:
            self._syncing = False
