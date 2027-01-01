"""PySide6 interactive Remap Keys editor panel."""

from __future__ import annotations

from typing import Any

from key_remaps import (
    KeyRemap,
    is_protected_vk,
    midi_note_name,
    next_unused_cc,
    parse_key_remap,
    parse_key_remaps_config,
    remap_short_label,
)
from overlay_model import (
    KEYS,
    OverlaySnapshot,
    VK_SPACE,
    _live_midi,
    key_labels,
)
from overlay_ui import KeyboardMapWidget
from qt_theme import (
    ACTION_FG,
    KEY_BG,
    KEY_EDGE,
    SEL_OUTLINE,
    STATUS_FG,
    set_dark_title_bar,
)
from remap_presets import (
    BUILTIN_PRESET_DEFAULT,
    list_remap_preset_names,
    load_remap_preset,
    save_remap_preset,
)
from scale_rgb import remap_led_and_overlay_colors

_ACTION_CHOICES: tuple[tuple[str, str], ...] = (
    ("pitch", "Pitch (Default)"),
    ("fixed_pitch", "Fixed Pitch (No Transpose)"),
    ("oct_-2", "\u22122 Octave"),
    ("oct_-1", "\u22121 Octave"),
    ("oct_+1", "+1 Octave"),
    ("oct_+2", "+2 Octave"),
    ("sustain", "Sustain"),
    ("cc", "MIDI CC (Hall-Effect keyboard)"),
    ("pitch_bend", "Pitch Bend (Hall-Effect keyboard)"),
    ("chord_slide", "MPE Chord Slide"),
    ("legato_glide", "Legato Glide"),
    ("freeze_cc", "Freeze CC"),
    ("strum_up", "Strum (Low \u2192 High)"),
    ("strum_down", "Strum (High \u2192 Low)"),
    ("strum_fret", "Strum Silent Fret"),
    ("velocity_set", "Set Baseline Velocity"),
    ("velocity_delta", "Temp Velocity +/-"),
    ("off", "Off (Disabled)"),
)
_ACTION_LABEL_BY_ID = dict(_ACTION_CHOICES)
_ACTION_ID_BY_LABEL = {label: aid for aid, label in _ACTION_CHOICES}

_OCT_ROW_CHOICES: tuple[tuple[str, str], ...] = (
    ("both", "Both rows"),
    ("top", "Top rows only"),
    ("bottom", "Bottom rows only"),
)
_OCT_ROW_LABEL_BY_ID = dict(_OCT_ROW_CHOICES)
_OCT_ROW_ID_BY_LABEL = {label: rid for rid, label in _OCT_ROW_CHOICES}

_SUS_ROW_CHOICES: tuple[tuple[str, str], ...] = (
    ("both", "Both rows"),
    ("low", "Low rows channel"),
    ("high", "High rows channel"),
)
_SUS_ROW_LABEL_BY_ID = dict(_SUS_ROW_CHOICES)
_SUS_ROW_ID_BY_LABEL = {label: rid for rid, label in _SUS_ROW_CHOICES}

_SUS_MODE_CHOICES: tuple[tuple[str, str], ...] = (
    ("binary", "Binary (switch)"),
    ("analog", "Analog CC 64 (Hall-Effect keyboard)"),
)
_SUS_MODE_LABEL_BY_ID = dict(_SUS_MODE_CHOICES)
_SUS_MODE_ID_BY_LABEL = {label: mid for mid, label in _SUS_MODE_CHOICES}

_CC_MODE_CHOICES: tuple[tuple[str, str], ...] = (
    ("continuous", "Continuous (HE analog)"),
    ("momentary", "Momentary (127 / 0)"),
    ("toggle", "Toggle (Latch 0 \u2194 127)"),
)
_CC_MODE_LABEL_BY_ID = dict(_CC_MODE_CHOICES)
_CC_MODE_ID_BY_LABEL = {label: mid for mid, label in _CC_MODE_CHOICES}


def remap_fill_and_edge(remap: KeyRemap | None) -> tuple[str, str]:
    """Return distinct (fill, outline) colors for a remapped key."""
    resolved = remap_led_and_overlay_colors(remap)
    if resolved is not None:
        return resolved[1], resolved[2]
    return KEY_BG, KEY_EDGE


def _pitch_choice_label(note: int, sharps_as_flats: bool = False) -> str:
    return f"{midi_note_name(note, sharps_as_flats)} ({int(note)})"


class KeyRemapPanel:
    """PySide6 interactive keyboard-map editor for per-key remapping."""

    def __init__(self, controller: Any) -> None:
        self._controller = controller
        self._container: Any = None
        self._map_widget: Any = None
        self._selected_vk: int = VK_SPACE
        self._syncing = False
        self._last_sig: tuple[Any, ...] | None = None
        self._last_remaps: dict[int, KeyRemap] = {}

        self._header_lbl: Any = None
        self._preset_box: Any = None
        self._action_box: Any = None
        self._opts_stack: Any = None
        self._opt_index_by_aid: dict[str, int] = {}

        self._oct_row_box: Any = None
        self._sus_row_box: Any = None
        self._sus_mode_box: Any = None
        self._cc_spin: Any = None
        self._cc_mode_box: Any = None
        self._cc_ch_box: Any = None
        self._cc_inv_chk: Any = None
        self._cc_curve_box: Any = None
        self._pb_dir_box: Any = None
        self._pb_semi_spin: Any = None
        self._pb_ch_box: Any = None
        self._pb_fixed_chk: Any = None
        self._pb_curve_box: Any = None
        self._vel_set_spin: Any = None
        self._vel_delta_spin: Any = None
        self._vel_row_box: Any = None
        self._fp_pitch_box: Any = None
        self._fp_note_spin: Any = None
        self._fp_ch_box: Any = None
        self._fp_latch_chk: Any = None
        self._fp_flats: bool | None = None
        self._sf_latch_chk: Any = None

    def is_open(self) -> bool:
        return self._map_widget is not None

    def build_into(self, container: Any) -> None:
        from PySide6.QtCore import Qt
        from PySide6.QtWidgets import (
            QCheckBox,
            QComboBox,
            QDoubleSpinBox,
            QFrame,
            QGroupBox,
            QHBoxLayout,
            QLabel,
            QPushButton,
            QSpinBox,
            QStackedWidget,
            QVBoxLayout,
            QWidget,
        )

        self._container = container
        self._last_sig = None
        self._last_remaps = {}

        root_lay = QVBoxLayout(container)
        root_lay.setContentsMargins(8, 8, 8, 8)
        root_lay.setSpacing(6)

        hdr = QLabel("Click any key on the map below to remap it.")
        hdr.setStyleSheet(
            f"background-color: #252525; color: {ACTION_FG}; font-weight: bold; "
            f"padding: 6px 10px; border-radius: 3px;"
        )
        root_lay.addWidget(hdr)
        self._header_lbl = hdr

        leg_row = QHBoxLayout()
        leg_row.setSpacing(10)
        for color, edge, text in (
            (KEY_BG, SEL_OUTLINE, "Selected"),
            (*remap_fill_and_edge(KeyRemap(action="pitch_bend")), "Pitch Bend / CC"),
            (*remap_fill_and_edge(KeyRemap(action="fixed_pitch")), "Fixed Pitch"),
            (*remap_fill_and_edge(KeyRemap(action="chord_slide")), "Slide"),
            (*remap_fill_and_edge(KeyRemap(action="legato_glide")), "Glide"),
            (*remap_fill_and_edge(KeyRemap(action="freeze_cc")), "Freeze CC"),
            (*remap_fill_and_edge(KeyRemap(action="strum_up")), "Strum"),
            (*remap_fill_and_edge(KeyRemap(action="strum_fret")), "Fret Mute"),
            (*remap_fill_and_edge(KeyRemap(action="octave_shift")), "Meta"),
            (*remap_fill_and_edge(KeyRemap(action="off")), "Off"),
        ):
            sw = QFrame()
            sw.setFixedSize(12, 12)
            sw.setStyleSheet(f"background-color: {color}; border: 2px solid {edge};")
            leg_row.addWidget(sw)
            lbl = QLabel(text)
            lbl.setStyleSheet(f"color: {STATUS_FG}; font-size: 8pt;")
            leg_row.addWidget(lbl)
        leg_row.addStretch(1)
        root_lay.addLayout(leg_row)

        preset_row = QHBoxLayout()
        preset_row.addWidget(QLabel("Preset:"))
        preset_box = QComboBox()
        preset_names = list_remap_preset_names()
        preset_box.addItems(preset_names)
        preset_box.setCurrentText(BUILTIN_PRESET_DEFAULT)
        preset_box.setMinimumWidth(200)
        preset_box.currentTextChanged.connect(lambda _t: self._on_select_preset())
        preset_row.addWidget(preset_box)
        self._preset_box = preset_box

        create_btn = QPushButton("Create Preset...")
        create_btn.clicked.connect(self._on_create_preset)
        preset_row.addWidget(create_btn)
        v_hint = QLabel("Tip: v = velocity (v= sets velocity, v+ / v- shifts it)")
        v_hint.setStyleSheet(f"color: {STATUS_FG}; font-size: 8pt; font-style: italic;")
        preset_row.addWidget(v_hint)
        preset_row.addStretch(1)
        root_lay.addLayout(preset_row)

        self._map_widget = KeyboardMapWidget(
            on_key_click=self._select_key,
            selected_vk_fn=lambda: self._selected_vk,
        )
        root_lay.addWidget(self._map_widget, stretch=1)

        editor = QGroupBox("Selected Key Action")
        ed_lay = QVBoxLayout(editor)
        ed_lay.setSpacing(6)

        top_row = QHBoxLayout()
        top_row.addWidget(QLabel("Function:"))
        action_box = QComboBox()
        action_box.addItems([lbl for _, lbl in _ACTION_CHOICES])
        action_box.setMinimumWidth(230)
        action_box.currentTextChanged.connect(lambda _t: self._on_editor_change())
        top_row.addWidget(action_box)
        self._action_box = action_box

        clr_btn = QPushButton("Clear key")
        clr_btn.clicked.connect(self._clear_selected)
        top_row.addWidget(clr_btn)

        rst_btn = QPushButton("Reset defaults")
        rst_btn.clicked.connect(self._reset_defaults)
        top_row.addWidget(rst_btn)

        all_btn = QPushButton("Clear all")
        all_btn.clicked.connect(self._clear_all)
        top_row.addWidget(all_btn)
        top_row.addStretch(1)
        ed_lay.addLayout(top_row)

        opts_stack = QStackedWidget()
        self._opts_stack = opts_stack
        self._opt_index_by_aid = {}

        # 0: empty (pitch, chord_slide, legato_glide, freeze_cc, off)
        empty_page = QWidget()
        empty_lay = QVBoxLayout(empty_page)
        empty_lay.setContentsMargins(0, 0, 0, 0)
        empty_desc = QLabel("")
        empty_desc.setWordWrap(True)
        empty_desc.setStyleSheet(f"color: {STATUS_FG}; font-style: italic;")
        empty_lay.addWidget(empty_desc)
        self._empty_action_desc = empty_desc
        self._opt_index_by_aid["__empty__"] = opts_stack.addWidget(empty_page)

        # 1: octave_shift
        oct_page = QWidget()
        oct_lay = QHBoxLayout(oct_page)
        oct_lay.setContentsMargins(0, 0, 0, 0)
        oct_lay.addWidget(QLabel("Target rows:"))
        oct_row_box = QComboBox()
        oct_row_box.addItems([lbl for _, lbl in _OCT_ROW_CHOICES])
        oct_row_box.currentTextChanged.connect(lambda _t: self._on_editor_change())
        oct_lay.addWidget(oct_row_box)
        oct_lay.addStretch(1)
        self._oct_row_box = oct_row_box
        self._opt_index_by_aid["oct"] = opts_stack.addWidget(oct_page)

        # 2: sustain
        sus_page = QWidget()
        sus_lay = QHBoxLayout(sus_page)
        sus_lay.setContentsMargins(0, 0, 0, 0)
        sus_lay.addWidget(QLabel("Rows:"))
        sus_row_box = QComboBox()
        sus_row_box.addItems([lbl for _, lbl in _SUS_ROW_CHOICES])
        sus_row_box.currentTextChanged.connect(lambda _t: self._on_editor_change())
        sus_lay.addWidget(sus_row_box)
        sus_lay.addWidget(QLabel("Mode:"))
        sus_mode_box = QComboBox()
        sus_mode_box.addItems([lbl for _, lbl in _SUS_MODE_CHOICES])
        sus_mode_box.currentTextChanged.connect(lambda _t: self._on_editor_change())
        sus_lay.addWidget(sus_mode_box)
        sus_lay.addStretch(1)
        self._sus_row_box = sus_row_box
        self._sus_mode_box = sus_mode_box
        self._opt_index_by_aid["sustain"] = opts_stack.addWidget(sus_page)

        ch_choices = ["Auto"] + [str(i) for i in range(1, 17)]

        # 3: cc
        cc_page = QWidget()
        cc_lay = QHBoxLayout(cc_page)
        cc_lay.setContentsMargins(0, 0, 0, 0)
        cc_lay.addWidget(QLabel("CC #:"))
        cc_spin = QSpinBox()
        cc_spin.setRange(0, 127)
        cc_spin.setValue(11)
        cc_spin.valueChanged.connect(lambda _v: self._on_editor_change())
        cc_lay.addWidget(cc_spin)
        cc_lay.addWidget(QLabel("Mode:"))
        cc_mode_box = QComboBox()
        cc_mode_box.addItems([lbl for _, lbl in _CC_MODE_CHOICES])
        cc_mode_box.currentTextChanged.connect(lambda _t: self._on_editor_change())
        cc_lay.addWidget(cc_mode_box)
        cc_lay.addWidget(QLabel("Channel:"))
        cc_ch_box = QComboBox()
        cc_ch_box.addItems(ch_choices)
        cc_ch_box.currentTextChanged.connect(lambda _t: self._on_editor_change())
        cc_lay.addWidget(cc_ch_box)
        cc_inv_chk = QCheckBox("Invert")
        cc_inv_chk.toggled.connect(lambda _c: self._on_editor_change())
        cc_lay.addWidget(cc_inv_chk)
        cc_lay.addWidget(QLabel("Curve:"))
        cc_curve_box = QComboBox()
        cc_curve_box.addItems(["Linear", "Square (Whammy)"])
        cc_curve_box.currentTextChanged.connect(lambda _t: self._on_editor_change())
        cc_lay.addWidget(cc_curve_box)
        cc_lay.addStretch(1)
        self._cc_spin = cc_spin
        self._cc_mode_box = cc_mode_box
        self._cc_ch_box = cc_ch_box
        self._cc_inv_chk = cc_inv_chk
        self._cc_curve_box = cc_curve_box
        self._opt_index_by_aid["cc"] = opts_stack.addWidget(cc_page)

        # 4: pitch_bend
        pb_page = QWidget()
        pb_lay = QHBoxLayout(pb_page)
        pb_lay.setContentsMargins(0, 0, 0, 0)
        pb_lay.addWidget(QLabel("Direction:"))
        pb_dir_box = QComboBox()
        pb_dir_box.addItems(["Up", "Down"])
        pb_dir_box.currentTextChanged.connect(lambda _t: self._on_editor_change())
        pb_lay.addWidget(pb_dir_box)
        pb_lay.addWidget(QLabel("Semitones:"))
        pb_semi_spin = QDoubleSpinBox()
        pb_semi_spin.setRange(0.5, 48.0)
        pb_semi_spin.setSingleStep(0.5)
        pb_semi_spin.setDecimals(1)
        pb_semi_spin.setValue(2.0)
        pb_semi_spin.valueChanged.connect(lambda _v: self._on_editor_change())
        pb_lay.addWidget(pb_semi_spin)
        pb_lay.addWidget(QLabel("Channel:"))
        pb_ch_box = QComboBox()
        pb_ch_box.addItems(["Auto (MPE)"] + [str(i) for i in range(1, 17)])
        pb_ch_box.setCurrentText("1")
        pb_ch_box.currentTextChanged.connect(lambda _t: self._on_editor_change())
        pb_lay.addWidget(pb_ch_box)
        pb_fixed_chk = QCheckBox("Binary (full bend)")
        pb_fixed_chk.toggled.connect(lambda _c: self._on_editor_change())
        pb_lay.addWidget(pb_fixed_chk)
        pb_lay.addWidget(QLabel("Curve:"))
        pb_curve_box = QComboBox()
        pb_curve_box.addItems(["Linear", "Square (Whammy)"])
        pb_curve_box.currentTextChanged.connect(lambda _t: self._on_editor_change())
        pb_lay.addWidget(pb_curve_box)
        pb_lay.addStretch(1)
        self._pb_dir_box = pb_dir_box
        self._pb_semi_spin = pb_semi_spin
        self._pb_ch_box = pb_ch_box
        self._pb_fixed_chk = pb_fixed_chk
        self._pb_curve_box = pb_curve_box
        self._opt_index_by_aid["pitch_bend"] = opts_stack.addWidget(pb_page)

        # 5: velocity_set
        vs_page = QWidget()
        vs_lay = QHBoxLayout(vs_page)
        vs_lay.setContentsMargins(0, 0, 0, 0)
        vs_lay.addWidget(QLabel("Baseline velocity:"))
        vel_set_spin = QSpinBox()
        vel_set_spin.setRange(1, 127)
        vel_set_spin.setSingleStep(5)
        vel_set_spin.setValue(80)
        vel_set_spin.valueChanged.connect(lambda _v: self._on_editor_change())
        vs_lay.addWidget(vel_set_spin)
        vs_lay.addStretch(1)
        self._vel_set_spin = vel_set_spin
        self._opt_index_by_aid["velocity_set"] = opts_stack.addWidget(vs_page)

        # 6: velocity_delta
        vd_page = QWidget()
        vd_lay = QHBoxLayout(vd_page)
        vd_lay.setContentsMargins(0, 0, 0, 0)
        vd_lay.addWidget(QLabel("Velocity delta:"))
        vel_delta_spin = QSpinBox()
        vel_delta_spin.setRange(-127, 127)
        vel_delta_spin.setSingleStep(4)
        vel_delta_spin.setValue(24)
        vel_delta_spin.valueChanged.connect(lambda _v: self._on_editor_change())
        vd_lay.addWidget(vel_delta_spin)
        vd_lay.addWidget(QLabel("Target rows:"))
        vel_row_box = QComboBox()
        vel_row_box.addItems([lbl for _, lbl in _OCT_ROW_CHOICES])
        vel_row_box.currentTextChanged.connect(lambda _t: self._on_editor_change())
        vd_lay.addWidget(vel_row_box)
        vd_lay.addStretch(1)
        self._vel_delta_spin = vel_delta_spin
        self._vel_row_box = vel_row_box
        self._opt_index_by_aid["velocity_delta"] = opts_stack.addWidget(vd_page)

        # 7: fixed_pitch
        fp_page = QWidget()
        fp_lay = QHBoxLayout(fp_page)
        fp_lay.setContentsMargins(0, 0, 0, 0)
        fp_lay.addWidget(QLabel("Pitch:"))
        fp_pitch_box = QComboBox()
        fp_pitch_box.addItems([_pitch_choice_label(n, False) for n in range(128)])
        fp_pitch_box.setCurrentIndex(60)
        fp_pitch_box.setMinimumWidth(115)
        fp_pitch_box.currentIndexChanged.connect(self._on_fp_pitch_index_changed)
        fp_lay.addWidget(fp_pitch_box)
        fp_lay.addWidget(QLabel("MIDI #:"))
        fp_note_spin = QSpinBox()
        fp_note_spin.setRange(0, 127)
        fp_note_spin.setValue(60)
        fp_note_spin.valueChanged.connect(self._on_fp_note_spin_changed)
        fp_lay.addWidget(fp_note_spin)
        fp_lay.addWidget(QLabel("Channel:"))
        fp_ch_box = QComboBox()
        fp_ch_box.addItems(ch_choices)
        fp_ch_box.currentTextChanged.connect(lambda _t: self._on_editor_change())
        fp_lay.addWidget(fp_ch_box)
        fp_latch_chk = QCheckBox("Toggle (Latch)")
        fp_latch_chk.toggled.connect(lambda _c: self._on_editor_change())
        fp_lay.addWidget(fp_latch_chk)
        fp_hint = QLabel("Ignores transpose & octaves")
        fp_hint.setStyleSheet(f"color: {STATUS_FG}; font-style: italic;")
        fp_lay.addWidget(fp_hint)
        fp_lay.addStretch(1)
        self._fp_pitch_box = fp_pitch_box
        self._fp_note_spin = fp_note_spin
        self._fp_ch_box = fp_ch_box
        self._fp_latch_chk = fp_latch_chk
        self._fp_flats = False
        self._opt_index_by_aid["fixed_pitch"] = opts_stack.addWidget(fp_page)

        # 8: strum_fret
        sf_page = QWidget()
        sf_lay = QHBoxLayout(sf_page)
        sf_lay.setContentsMargins(0, 0, 0, 0)
        sf_latch_chk = QCheckBox("Toggle mode (unchecked = Hold)")
        sf_latch_chk.setChecked(True)
        sf_latch_chk.toggled.connect(lambda _c: self._on_editor_change())
        sf_lay.addWidget(sf_latch_chk)
        sf_hint = QLabel(
            "When active, chord keys fret silently without sounding until strummed."
        )
        sf_hint.setStyleSheet(f"color: {STATUS_FG}; font-style: italic;")
        sf_lay.addWidget(sf_hint)
        sf_lay.addStretch(1)
        self._sf_latch_chk = sf_latch_chk
        self._opt_index_by_aid["strum_fret"] = opts_stack.addWidget(sf_page)

        ed_lay.addWidget(opts_stack)
        root_lay.addWidget(editor)

    def _show_option_frame(self, aid: str) -> None:
        if self._opts_stack is None:
            return
        if aid.startswith("oct_"):
            idx = self._opt_index_by_aid["oct"]
        elif aid in self._opt_index_by_aid:
            idx = self._opt_index_by_aid[aid]
        else:
            idx = self._opt_index_by_aid["__empty__"]
        self._opts_stack.setCurrentIndex(idx)
        if idx == self._opt_index_by_aid["__empty__"]:
            descs = {
                "chord_slide": (
                    "MPE Chord Slide: Press or hold while playing a new chord to smoothly pitch-bend all notes of your held/sustained chord into the new chord."
                ),
                "legato_glide": (
                    "Legato Glide: Hold for melodic playing — each released note automatically glides into the next note you press without lifting this key."
                ),
                "freeze_cc": (
                    "Freeze CC: Locks active continuous CC values when pressed; release the CC keys, then press back near the locked level to resume."
                ),
                "strum_up": (
                    "Strum (Low -> High): Strums currently held/fretted/sustained chord notes from lowest to highest pitch. Pressing faster strums faster and louder."
                ),
                "strum_down": (
                    "Strum (High -> Low): Strums currently held/fretted/sustained chord notes from highest to lowest pitch. Pressing faster strums faster and louder."
                ),
                "pitch": "Plays this key's normal musical note in the Janko layout.",
                "off": "Disables this key (does not send MIDI or type while armed).",
            }
            self._empty_action_desc.setText(descs.get(aid, ""))

    def _select_key(self, vk: int) -> None:
        self._selected_vk = int(vk)
        try:
            snap = self._controller.overlay_snapshot()
            self.sync_from_snapshot(snap, force=True)
        except Exception:
            pass

    def _clear_selected(self) -> None:
        if is_protected_vk(self._selected_vk):
            return
        self._controller.set_key_remap(self._selected_vk, None)
        self._select_key(self._selected_vk)

    def _clear_all(self) -> None:
        self._controller.clear_all_key_remaps()
        self._select_key(self._selected_vk)

    def _reset_defaults(self) -> None:
        self._controller.reset_default_key_remaps()
        self._select_key(self._selected_vk)

    def _on_select_preset(self) -> None:
        if self._syncing or self._preset_box is None:
            return
        name = self._preset_box.currentText().strip()
        if not name:
            return
        try:
            remaps = load_remap_preset(name)
        except Exception:
            return
        self._controller.apply_key_remaps(remaps)
        self._select_key(self._selected_vk)

    def _ask_preset_name(self, parent_win: Any) -> str | None:
        from PySide6.QtCore import Qt
        from PySide6.QtWidgets import (
            QDialog,
            QHBoxLayout,
            QLabel,
            QLineEdit,
            QPushButton,
            QVBoxLayout,
        )

        dlg = QDialog(parent_win)
        dlg.setWindowTitle("Create Preset")
        dlg.setWindowFlags(
            dlg.windowFlags() | Qt.WindowType.WindowStaysOnTopHint
        )
        dlg.setModal(True)
        set_dark_title_bar(dlg)

        lay = QVBoxLayout(dlg)
        lay.addWidget(QLabel("Preset name:"))
        edit = QLineEdit()
        edit.setMinimumWidth(240)
        lay.addWidget(edit)

        btns = QHBoxLayout()
        btns.addStretch(1)
        cancel_btn = QPushButton("Cancel")
        cancel_btn.clicked.connect(dlg.reject)
        save_btn = QPushButton("Save")
        save_btn.setDefault(True)
        save_btn.clicked.connect(dlg.accept)
        btns.addWidget(cancel_btn)
        btns.addWidget(save_btn)
        lay.addLayout(btns)

        edit.setFocus()
        if dlg.exec() == QDialog.DialogCode.Accepted:
            return edit.text()
        return None

    def _on_create_preset(self) -> None:
        from PySide6.QtWidgets import QMessageBox

        parent_win = self._container.window() if self._container is not None else None
        name = self._ask_preset_name(parent_win)
        if not name or not name.strip():
            return
        try:
            snap = self._controller.overlay_snapshot()
            remaps = parse_key_remaps_config(dict(snap.key_remaps))
            save_remap_preset(name, remaps)
        except Exception as exc:
            QMessageBox.critical(parent_win, "Preset Error", str(exc))
            return
        names = list_remap_preset_names()
        if self._preset_box is not None:
            self._syncing = True
            try:
                self._preset_box.clear()
                self._preset_box.addItems(names)
                self._preset_box.setCurrentText(name.strip())
            finally:
                self._syncing = False

    @staticmethod
    def _parse_channel_ui(val: str) -> int | None:
        if val.strip().lower().startswith("auto"):
            return None
        try:
            return max(0, min(15, int(val) - 1))
        except ValueError:
            return None

    def _on_fp_pitch_index_changed(self, idx: int) -> None:
        if self._syncing or idx < 0 or idx > 127:
            return
        if self._fp_note_spin is not None and int(self._fp_note_spin.value()) != idx:
            self._syncing = True
            try:
                self._fp_note_spin.setValue(idx)
            finally:
                self._syncing = False
        self._on_editor_change()

    def _on_fp_note_spin_changed(self, val: int) -> None:
        if self._syncing or val < 0 or val > 127:
            return
        if self._fp_pitch_box is not None and self._fp_pitch_box.currentIndex() != val:
            self._syncing = True
            try:
                self._fp_pitch_box.setCurrentIndex(val)
            finally:
                self._syncing = False
        self._on_editor_change()

    def commit_pending(self) -> None:
        self._on_editor_change()

    def _on_editor_change(self) -> None:
        if self._syncing or self._action_box is None:
            return
        if is_protected_vk(self._selected_vk):
            return
        aid = _ACTION_ID_BY_LABEL.get(self._action_box.currentText(), "pitch")
        self._show_option_frame(aid)
        if aid == "pitch":
            self._controller.set_key_remap(self._selected_vk, None)
            return
        if aid == "fixed_pitch":
            prev = self._last_remaps.get(self._selected_vk)
            if prev is None or prev.action != "fixed_pitch":
                note = 60
                try:
                    snap = self._controller.overlay_snapshot()
                    live = _live_midi(snap, self._selected_vk)
                    if live is not None and 0 <= live <= 127:
                        note = int(live)
                except Exception:
                    pass
                self._syncing = True
                try:
                    self._fp_note_spin.setValue(note)
                    self._fp_pitch_box.setCurrentIndex(note)
                    self._fp_ch_box.setCurrentText("Auto")
                    self._fp_latch_chk.setChecked(False)
                finally:
                    self._syncing = False
            else:
                note = int(self._fp_note_spin.value())
            ch = self._parse_channel_ui(self._fp_ch_box.currentText())
            latch = bool(self._fp_latch_chk.isChecked())
            self._controller.set_key_remap(
                self._selected_vk,
                {"action": "fixed_pitch", "note": note, "channel": ch, "latch": latch},
            )
            return
        if aid.startswith("oct_"):
            semi = int(aid.split("_", 1)[1]) * 12
            rows = _OCT_ROW_ID_BY_LABEL.get(self._oct_row_box.currentText(), "both")
            self._controller.set_key_remap(
                self._selected_vk,
                {"action": "octave_shift", "semitones": semi, "target_rows": rows},
            )
            return
        if aid == "sustain":
            rows = _SUS_ROW_ID_BY_LABEL.get(self._sus_row_box.currentText(), "both")
            mode = _SUS_MODE_ID_BY_LABEL.get(self._sus_mode_box.currentText(), "binary")
            self._controller.set_key_remap(
                self._selected_vk,
                {"action": "sustain", "target_rows": rows, "sustain_mode": mode},
            )
            return
        if aid == "cc":
            prev = self._last_remaps.get(self._selected_vk)
            if prev is None or prev.action != "cc":
                cc_num = next_unused_cc(self._last_remaps)
                self._syncing = True
                try:
                    self._cc_spin.setValue(cc_num)
                    self._cc_mode_box.setCurrentText(_CC_MODE_LABEL_BY_ID["continuous"])
                finally:
                    self._syncing = False
            else:
                cc_num = int(self._cc_spin.value())
            cc_mode = _CC_MODE_ID_BY_LABEL.get(
                self._cc_mode_box.currentText(), "continuous"
            )
            self._cc_curve_box.setEnabled(cc_mode == "continuous")
            ch = self._parse_channel_ui(self._cc_ch_box.currentText())
            inv = bool(self._cc_inv_chk.isChecked())
            curve = (
                "square"
                if "square" in self._cc_curve_box.currentText().lower()
                else "linear"
            )
            self._controller.set_key_remap(
                self._selected_vk,
                {
                    "action": "cc",
                    "cc": cc_num,
                    "cc_mode": cc_mode,
                    "channel": ch,
                    "invert": inv,
                    "curve": curve,
                },
            )
            return
        if aid == "pitch_bend":
            prev = self._last_remaps.get(self._selected_vk)
            if prev is None or prev.action != "pitch_bend":
                self._syncing = True
                try:
                    self._pb_dir_box.setCurrentText("Up")
                    self._pb_semi_spin.setValue(2.0)
                    self._pb_ch_box.setCurrentText("1")
                    self._pb_fixed_chk.setChecked(False)
                    self._pb_curve_box.setCurrentText("Linear")
                finally:
                    self._syncing = False
            direction = "down" if self._pb_dir_box.currentText().strip().lower() == "down" else "up"
            semi_b = float(self._pb_semi_spin.value())
            ch = self._parse_channel_ui(self._pb_ch_box.currentText())
            fixed = bool(self._pb_fixed_chk.isChecked())
            curve = (
                "square"
                if "square" in self._pb_curve_box.currentText().lower()
                else "linear"
            )
            self._controller.set_key_remap(
                self._selected_vk,
                {
                    "action": "pitch_bend",
                    "direction": direction,
                    "semitones_bend": semi_b,
                    "channel": ch,
                    "fixed_bend": fixed,
                    "curve": curve,
                },
            )
            return
        if aid in ("chord_slide", "legato_glide", "freeze_cc", "strum_up", "strum_down"):
            self._controller.set_key_remap(self._selected_vk, {"action": aid})
            return
        if aid == "strum_fret":
            prev = self._last_remaps.get(self._selected_vk)
            if prev is None or prev.action != "strum_fret":
                latch = True
                self._syncing = True
                try:
                    self._sf_latch_chk.setChecked(True)
                finally:
                    self._syncing = False
            else:
                latch = bool(self._sf_latch_chk.isChecked())
            self._controller.set_key_remap(
                self._selected_vk,
                {"action": "strum_fret", "latch": latch},
            )
            return
        if aid == "velocity_set":
            self._controller.set_key_remap(
                self._selected_vk,
                {"action": "velocity_set", "velocity": int(self._vel_set_spin.value())},
            )
            return
        if aid == "velocity_delta":
            rows = _OCT_ROW_ID_BY_LABEL.get(self._vel_row_box.currentText(), "both")
            self._controller.set_key_remap(
                self._selected_vk,
                {
                    "action": "velocity_delta",
                    "velocity_delta": int(self._vel_delta_spin.value()),
                    "target_rows": rows,
                },
            )
            return
        self._controller.set_key_remap(self._selected_vk, {"action": "off"})

    def sync_from_snapshot(
        self, snap: OverlaySnapshot, *, force: bool = False
    ) -> None:
        if not self.is_open():
            return
        labels = key_labels(snap)
        sig = (
            self._selected_vk,
            snap.down_vks,
            snap.key_remaps,
            snap.layout,
            snap.transpose,
            snap.scale_tonic_pc,
            snap.scale_mode,
            snap.settings_sharps_as_flats,
            tuple(labels[key.vk] for key in KEYS),
        )
        if not force and sig == self._last_sig:
            return
        self._last_sig = sig

        remaps: dict[int, KeyRemap] = {}
        for vk, raw in snap.key_remaps:
            parsed = parse_key_remap(raw)
            if parsed is not None:
                remaps[int(vk)] = parsed

        self._map_widget.update_state(
            labels=labels,
            fills={},
            down_vks=frozenset(snap.down_vks),
            remaps_by_vk=remaps,
        )

        cap = next(
            (k.cap for k in KEYS if k.vk == self._selected_vk),
            f"0x{self._selected_vk:02X}",
        )
        cur_label = labels.get(self._selected_vk, (cap, ""))[1] or "Unassigned"
        sel_remap = remaps.get(self._selected_vk)
        if is_protected_vk(self._selected_vk):
            status = "Protected system key (Scroll Lock)"
        elif sel_remap is None:
            status = f"Default ({cur_label})"
        else:
            status_tag = remap_short_label(
                sel_remap, sharps_as_flats=snap.settings_sharps_as_flats
            ).replace("\n", " ")
            status = f"Remapped -> {status_tag}"
        if self._header_lbl is not None:
            self._header_lbl.setText(
                f"Selected: {cap} (VK 0x{self._selected_vk:02X})   |   {status}"
            )

        self._last_remaps = remaps
        self._syncing = True
        try:
            flats = bool(snap.settings_sharps_as_flats)
            if self._fp_pitch_box is not None and self._fp_flats != flats:
                self._fp_flats = flats
                for n in range(128):
                    self._fp_pitch_box.setItemText(n, _pitch_choice_label(n, flats))
            if sel_remap is None:
                aid = "pitch"
            elif sel_remap.action == "octave_shift":
                aid = f"oct_{sel_remap.semitones // 12:+d}"
            else:
                aid = sel_remap.action
            self._action_box.setCurrentText(
                _ACTION_LABEL_BY_ID.get(aid, _ACTION_LABEL_BY_ID["pitch"])
            )
            self._show_option_frame(aid)
            if sel_remap is not None:
                if sel_remap.action == "octave_shift":
                    self._oct_row_box.setCurrentText(
                        _OCT_ROW_LABEL_BY_ID.get(sel_remap.target_rows, "Both rows")
                    )
                elif sel_remap.action == "sustain":
                    self._sus_row_box.setCurrentText(
                        _SUS_ROW_LABEL_BY_ID.get(sel_remap.target_rows, "Both rows")
                    )
                    self._sus_mode_box.setCurrentText(
                        _SUS_MODE_LABEL_BY_ID.get(sel_remap.sustain_mode, "Binary (switch)")
                    )
                elif sel_remap.action == "cc":
                    if not self._cc_spin.hasFocus():
                        self._cc_spin.setValue(int(sel_remap.cc))
                    self._cc_mode_box.setCurrentText(
                        _CC_MODE_LABEL_BY_ID.get(sel_remap.cc_mode, _CC_MODE_LABEL_BY_ID["continuous"])
                    )
                    self._cc_curve_box.setEnabled(sel_remap.cc_mode == "continuous")
                    self._cc_ch_box.setCurrentText(
                        "Auto" if sel_remap.channel is None else str(int(sel_remap.channel) + 1)
                    )
                    self._cc_inv_chk.setChecked(bool(sel_remap.invert))
                    self._cc_curve_box.setCurrentText(
                        "Square (Whammy)" if sel_remap.curve == "square" else "Linear"
                    )
                elif sel_remap.action == "pitch_bend":
                    self._pb_dir_box.setCurrentText(
                        "Down" if sel_remap.direction == "down" else "Up"
                    )
                    if not self._pb_semi_spin.hasFocus():
                        self._pb_semi_spin.setValue(float(sel_remap.semitones_bend))
                    self._pb_ch_box.setCurrentText(
                        "Auto (MPE)" if sel_remap.channel is None else str(int(sel_remap.channel) + 1)
                    )
                    self._pb_fixed_chk.setChecked(bool(sel_remap.fixed_bend))
                    self._pb_curve_box.setCurrentText(
                        "Square (Whammy)" if sel_remap.curve == "square" else "Linear"
                    )
                elif sel_remap.action == "velocity_set":
                    if not self._vel_set_spin.hasFocus():
                        self._vel_set_spin.setValue(int(sel_remap.velocity))
                elif sel_remap.action == "velocity_delta":
                    if not self._vel_delta_spin.hasFocus():
                        self._vel_delta_spin.setValue(int(sel_remap.velocity_delta))
                    self._vel_row_box.setCurrentText(
                        _OCT_ROW_LABEL_BY_ID.get(sel_remap.target_rows, "Both rows")
                    )
                elif sel_remap.action == "fixed_pitch":
                    note = int(sel_remap.note)
                    if not self._fp_note_spin.hasFocus():
                        self._fp_note_spin.setValue(note)
                    if not self._fp_pitch_box.hasFocus():
                        self._fp_pitch_box.setCurrentIndex(note)
                    self._fp_ch_box.setCurrentText(
                        "Auto" if sel_remap.channel is None else str(int(sel_remap.channel) + 1)
                    )
                    self._fp_latch_chk.setChecked(bool(sel_remap.latch))
                elif sel_remap.action == "strum_fret":
                    self._sf_latch_chk.setChecked(bool(sel_remap.latch))
        finally:
            self._syncing = False
