"""Visual keyboard-map remapper Toplevel: remap any key to HE MIDI or meta controls."""

from __future__ import annotations

from typing import Any

from key_remaps import (
    KeyRemap,
    is_protected_vk,
    key_remap_to_dict,
    next_unused_cc,
    parse_key_remap,
    parse_key_remaps_config,
    remap_short_label,
)
from remap_presets import (
    BUILTIN_PRESET_DEFAULT,
    list_remap_preset_names,
    load_remap_preset,
    save_remap_preset,
)
from overlay_model import (
    KEYS,
    LAYOUT_HEIGHT,
    LAYOUT_WIDTH,
    OverlaySnapshot,
    VK_SPACE,
    key_labels,
)
from overlay_ui import (
    _ACTION,
    _BG,
    _CAP,
    _COMBO_STYLE,
    _DOWN,
    _DOWN_TEXT,
    _KEY,
    _KEY_EDGE,
    _STATUS_FG,
    _attach_overlay_combobox,
    _no_takefocus,
    _set_dark_title_bar,
)

_SEL_OUTLINE = "#ffd166"
_REMAP_MIDI_FILL = "#1e3a5f"
_REMAP_MIDI_EDGE = "#4ea8de"
_REMAP_META_FILL = "#3b2654"
_REMAP_META_EDGE = "#b388ff"
_REMAP_OFF_FILL = "#242424"
_REMAP_OFF_EDGE = "#555555"

_ACTION_CHOICES: tuple[tuple[str, str], ...] = (
    ("pitch", "Pitch (Default)"),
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
    ("velocity_set", "Set Baseline Velocity"),
    ("velocity_delta", "Temp Velocity +/-"),
    ("off", "Off (Disabled)"),
)
_ACTION_LABEL_BY_ID = dict(_ACTION_CHOICES)
_ACTION_ID_BY_LABEL = {label: aid for aid, label in _ACTION_CHOICES}

_OCT_ROW_CHOICES: tuple[tuple[str, str], ...] = (
    ("top", "Top rows"),
    ("bottom", "Bottom rows"),
    ("both", "Both rows"),
)
_OCT_ROW_LABEL_BY_ID = dict(_OCT_ROW_CHOICES)
_OCT_ROW_ID_BY_LABEL = {label: rid for rid, label in _OCT_ROW_CHOICES}

_SUS_ROW_CHOICES: tuple[tuple[str, str], ...] = (
    ("both", "Both rows"),
    ("low", "Low rows"),
    ("high", "High rows"),
)
_SUS_ROW_LABEL_BY_ID = dict(_SUS_ROW_CHOICES)
_SUS_ROW_ID_BY_LABEL = {label: rid for rid, label in _SUS_ROW_CHOICES}

_SUS_MODE_CHOICES: tuple[tuple[str, str], ...] = (
    ("binary", "Binary (switch)"),
    ("analog", "Hall-Effect keyboard analog (CC 64)"),
)
_SUS_MODE_LABEL_BY_ID = dict(_SUS_MODE_CHOICES)
_SUS_MODE_ID_BY_LABEL = {label: mid for mid, label in _SUS_MODE_CHOICES}


def remap_fill_and_edge(remap: KeyRemap | None) -> tuple[str, str]:
    """Return distinct (fill, outline) colors for a remapped key."""
    if remap is None:
        return _KEY, _KEY_EDGE
    if remap.action in ("cc", "pitch_bend"):
        return _REMAP_MIDI_FILL, _REMAP_MIDI_EDGE
    if remap.action in (
        "octave_shift",
        "sustain",
        "chord_slide",
        "legato_glide",
        "freeze_cc",
        "velocity_set",
        "velocity_delta",
    ):
        return _REMAP_META_FILL, _REMAP_META_EDGE
    if remap.action == "off":
        return _REMAP_OFF_FILL, _REMAP_OFF_EDGE
    return _KEY, _KEY_EDGE


class KeyRemapPanel:
    """Interactive keyboard-map editor for per-key remapping."""

    def __init__(self, controller: Any) -> None:
        self._controller = controller
        self._top: Any = None
        self._canvas: Any = None
        self._items: dict[int, tuple[int, int, int]] = {}
        self._selected_vk: int = KEYS[0].vk
        self._syncing = False
        self._last_sig: Any = None

        self._header_var: Any = None
        self._preset_var: Any = None
        self._preset_box: Any = None
        self._action_var: Any = None
        self._oct_row_var: Any = None
        self._sus_row_var: Any = None
        self._sus_mode_var: Any = None
        self._cc_num_var: Any = None
        self._cc_ch_var: Any = None
        self._cc_inv_var: Any = None
        self._cc_curve_var: Any = None
        self._pb_dir_var: Any = None
        self._pb_semi_var: Any = None
        self._pb_ch_var: Any = None
        self._pb_fixed_var: Any = None
        self._pb_curve_var: Any = None
        self._vel_set_var: Any = None
        self._vel_delta_var: Any = None
        self._vel_row_var: Any = None

        self._opt_oct_frame: Any = None
        self._opt_sus_frame: Any = None
        self._opt_cc_frame: Any = None
        self._opt_pb_frame: Any = None
        self._opt_vel_set_frame: Any = None
        self._opt_vel_delta_frame: Any = None

    def is_open(self) -> bool:
        if self._canvas is None:
            return False
        try:
            return bool(self._canvas.winfo_exists())
        except Exception:
            return False

    def build_into(self, container: Any) -> None:
        import tkinter as tk
        import tkinter.ttk as ttk

        top = container
        self._top = container
        self._last_sig = None
        self._last_remaps: dict[int, KeyRemap] = {}
        self._cc_spin: Any = None
        self._pb_semi_spin: Any = None
        self._vel_set_spin: Any = None
        self._vel_delta_spin: Any = None

        # Header showing selected key clearly
        hdr = tk.Frame(top, bg="#252525", padx=10, pady=6)
        hdr.pack(fill="x", padx=8, pady=(8, 4))
        self._header_var = tk.StringVar(value="Click any key on the map below to remap it.")
        tk.Label(
            hdr,
            textvariable=self._header_var,
            bg="#252525",
            fg="#ffd166",
            font=("Segoe UI", 10, "bold"),
            anchor="w",
        ).pack(fill="x")

        # Legend
        leg = tk.Frame(top, bg=_BG, padx=10)
        leg.pack(fill="x")
        for color, edge, text in (
            (_KEY, _SEL_OUTLINE, "Selected"),
            (_REMAP_MIDI_FILL, _REMAP_MIDI_EDGE, "Continuous MIDI (CC / Bend)"),
            (_REMAP_META_FILL, _REMAP_META_EDGE, "Meta (Octave / Sustain)"),
            (_REMAP_OFF_FILL, _REMAP_OFF_EDGE, "Off"),
        ):
            sw = tk.Canvas(leg, width=14, height=14, bg=_BG, highlightthickness=0)
            sw.create_rectangle(2, 2, 12, 12, fill=color, outline=edge, width=2)
            sw.pack(side="left", padx=(0, 3))
            tk.Label(leg, text=text, bg=_BG, fg=_STATUS_FG, font=("Segoe UI", 8)).pack(
                side="left", padx=(0, 12)
            )

        preset_row = tk.Frame(top, bg=_BG, padx=10, pady=4)
        preset_row.pack(fill="x")
        tk.Label(preset_row, text="Preset:", bg=_BG, fg=_STATUS_FG).pack(
            side="left", padx=(0, 6)
        )
        preset_names = list_remap_preset_names()
        self._preset_var = tk.StringVar(value=BUILTIN_PRESET_DEFAULT)
        preset_box = ttk.Combobox(
            preset_row,
            textvariable=self._preset_var,
            values=preset_names,
            state="readonly",
            width=26,
        )
        preset_box.pack(side="left", padx=(0, 8))
        self._preset_box = preset_box
        _attach_overlay_combobox(preset_box, list_rows=max(4, min(10, len(preset_names))))
        _no_takefocus(preset_box)
        preset_box.bind("<<ComboboxSelected>>", lambda _e: self._on_select_preset())
        tk.Button(
            preset_row,
            text="Create Preset...",
            command=self._on_create_preset,
            bg=_KEY,
            fg=_CAP,
            activebackground=_KEY_EDGE,
        ).pack(side="left", padx=4)

        # Keyboard Map Canvas
        canvas = tk.Canvas(top, bg=_BG, highlightthickness=0)
        canvas.pack(fill="both", expand=True, padx=8, pady=4)
        self._canvas = canvas
        self._items = {}
        for key in KEYS:
            rect = canvas.create_rectangle(0, 0, 1, 1, fill=_KEY, outline=_KEY_EDGE, width=1)
            cap_id = canvas.create_text(0, 0, text=key.cap, fill=_CAP, anchor="nw")
            act_id = canvas.create_text(0, 0, text="", fill=_ACTION, anchor="se")
            self._items[key.vk] = (rect, cap_id, act_id)
            for item_id in (rect, cap_id, act_id):
                canvas.tag_bind(
                    item_id,
                    "<Button-1>",
                    lambda _e, vk=key.vk: self._select_key(vk),
                )

        def place_keys(width: int, height: int) -> None:
            margin = 8.0
            usable_w = max(120.0, width - 2 * margin)
            usable_h = max(80.0, height - 2 * margin)
            unit = min(usable_w / LAYOUT_WIDTH, usable_h / LAYOUT_HEIGHT)
            ox = (width - LAYOUT_WIDTH * unit) / 2.0
            oy = (height - LAYOUT_HEIGHT * unit) / 2.0
            gap = max(2.0, unit * 0.08)
            cap_px = max(7, min(14, int(unit * 0.22)))
            act_px = max(6, min(10, int(unit * 0.16)))
            for key in KEYS:
                rect, cap_id, act_id = self._items[key.vk]
                x0 = ox + key.x * unit + gap / 2.0
                y0 = oy + key.y * unit + gap / 2.0
                x1 = ox + (key.x + key.w) * unit - gap / 2.0
                y1 = oy + (key.y + key.h) * unit - gap / 2.0
                canvas.coords(rect, x0, y0, x1, y1)
                canvas.coords(cap_id, x0 + 4, y0 + 3)
                canvas.coords(act_id, x1 - 4, y1 - 3)
                canvas.itemconfig(cap_id, font=("Segoe UI", cap_px, "bold"))
                canvas.itemconfig(act_id, font=("Segoe UI", act_px))

        canvas.bind("<Configure>", lambda e: place_keys(int(e.width), int(e.height)))

        # Editor panel below canvas
        editor = tk.LabelFrame(
            top, text="Selected Key Assignment", bg=_BG, fg=_STATUS_FG, padx=8, pady=6
        )
        editor.pack(fill="x", padx=8, pady=(0, 4))

        row_top = tk.Frame(editor, bg=_BG)
        row_top.pack(fill="x", pady=(0, 4))
        tk.Label(row_top, text="Action:", bg=_BG, fg=_STATUS_FG).pack(side="left", padx=(0, 6))
        self._action_var = tk.StringVar(value=_ACTION_LABEL_BY_ID["pitch"])
        action_box = ttk.Combobox(
            row_top,
            textvariable=self._action_var,
            values=[lbl for _, lbl in _ACTION_CHOICES],
            state="readonly",
            width=18,
        )
        action_box.pack(side="left", padx=(0, 10))
        _attach_overlay_combobox(action_box, list_rows=len(_ACTION_CHOICES))
        _no_takefocus(action_box)
        action_box.bind("<<ComboboxSelected>>", lambda _e: self._on_editor_change())

        tk.Button(
            row_top,
            text="Clear Key (Default Pitch)",
            command=self._clear_selected,
            bg=_KEY,
            fg=_CAP,
            activebackground=_KEY_EDGE,
        ).pack(side="left", padx=4)
        tk.Button(
            row_top,
            text="Clear All",
            command=self._clear_all,
            bg=_KEY,
            fg=_CAP,
            activebackground=_KEY_EDGE,
        ).pack(side="right", padx=4)
        tk.Button(
            row_top,
            text="Reset Defaults",
            command=self._reset_defaults,
            bg=_KEY,
            fg=_CAP,
            activebackground=_KEY_EDGE,
        ).pack(side="right", padx=4)

        # Context-sensitive option frames
        opts_host = tk.Frame(editor, bg=_BG)
        opts_host.pack(fill="x", pady=(2, 4))

        # Octave shift options
        self._opt_oct_frame = tk.Frame(opts_host, bg=_BG)
        tk.Label(self._opt_oct_frame, text="Target rows:", bg=_BG, fg=_STATUS_FG).pack(
            side="left", padx=(0, 6)
        )
        self._oct_row_var = tk.StringVar(value=_OCT_ROW_LABEL_BY_ID["both"])
        oct_box = ttk.Combobox(
            self._opt_oct_frame,
            textvariable=self._oct_row_var,
            values=[lbl for _, lbl in _OCT_ROW_CHOICES],
            state="readonly",
            width=14,
        )
        oct_box.pack(side="left")
        _attach_overlay_combobox(oct_box, list_rows=len(_OCT_ROW_CHOICES))
        _no_takefocus(oct_box)
        oct_box.bind("<<ComboboxSelected>>", lambda _e: self._on_editor_change())

        # Sustain options
        self._opt_sus_frame = tk.Frame(opts_host, bg=_BG)
        tk.Label(self._opt_sus_frame, text="Target rows:", bg=_BG, fg=_STATUS_FG).pack(
            side="left", padx=(0, 6)
        )
        self._sus_row_var = tk.StringVar(value=_SUS_ROW_LABEL_BY_ID["both"])
        sus_row_box = ttk.Combobox(
            self._opt_sus_frame,
            textvariable=self._sus_row_var,
            values=[lbl for _, lbl in _SUS_ROW_CHOICES],
            state="readonly",
            width=14,
        )
        sus_row_box.pack(side="left", padx=(0, 12))
        _attach_overlay_combobox(sus_row_box, list_rows=len(_SUS_ROW_CHOICES))
        _no_takefocus(sus_row_box)
        sus_row_box.bind("<<ComboboxSelected>>", lambda _e: self._on_editor_change())

        tk.Label(self._opt_sus_frame, text="Mode:", bg=_BG, fg=_STATUS_FG).pack(
            side="left", padx=(0, 6)
        )
        self._sus_mode_var = tk.StringVar(value=_SUS_MODE_LABEL_BY_ID["binary"])
        sus_mode_box = ttk.Combobox(
            self._opt_sus_frame,
            textvariable=self._sus_mode_var,
            values=[lbl for _, lbl in _SUS_MODE_CHOICES],
            state="readonly",
            width=18,
        )
        sus_mode_box.pack(side="left")
        _attach_overlay_combobox(sus_mode_box, list_rows=len(_SUS_MODE_CHOICES))
        _no_takefocus(sus_mode_box)
        sus_mode_box.bind("<<ComboboxSelected>>", lambda _e: self._on_editor_change())

        # CC options
        self._opt_cc_frame = tk.Frame(opts_host, bg=_BG)
        tk.Label(self._opt_cc_frame, text="CC #:", bg=_BG, fg=_STATUS_FG).pack(
            side="left", padx=(0, 4)
        )
        self._cc_num_var = tk.StringVar(value="11")
        cc_spin = tk.Spinbox(
            self._opt_cc_frame,
            from_=0,
            to=127,
            textvariable=self._cc_num_var,
            width=5,
            bg=_KEY,
            fg=_CAP,
            buttonbackground=_KEY_EDGE,
            highlightthickness=0,
            command=self._on_editor_change,
        )
        cc_spin.pack(side="left", padx=(0, 10))
        self._cc_spin = cc_spin
        cc_spin.bind("<Return>", lambda _e: self._on_editor_change())
        cc_spin.bind("<FocusOut>", lambda _e: self._on_editor_change())
        self._cc_num_var.trace_add(
            "write", lambda *_a: self._on_typed_int(self._cc_num_var, 0, 127)
        )

        tk.Label(self._opt_cc_frame, text="Channel:", bg=_BG, fg=_STATUS_FG).pack(
            side="left", padx=(0, 4)
        )
        ch_choices = ["Auto"] + [str(i) for i in range(1, 17)]
        self._cc_ch_var = tk.StringVar(value="Auto")
        cc_ch_box = ttk.Combobox(
            self._opt_cc_frame,
            textvariable=self._cc_ch_var,
            values=ch_choices,
            state="readonly",
            width=6,
        )
        cc_ch_box.pack(side="left", padx=(0, 10))
        _attach_overlay_combobox(cc_ch_box, list_rows=8)
        _no_takefocus(cc_ch_box)
        cc_ch_box.bind("<<ComboboxSelected>>", lambda _e: self._on_editor_change())

        self._cc_inv_var = tk.IntVar(value=0)
        tk.Checkbutton(
            self._opt_cc_frame,
            text="Invert",
            variable=self._cc_inv_var,
            command=self._on_editor_change,
            bg=_BG,
            fg=_STATUS_FG,
            selectcolor=_KEY,
            activebackground=_BG,
        ).pack(side="left", padx=(0, 10))

        tk.Label(self._opt_cc_frame, text="Curve:", bg=_BG, fg=_STATUS_FG).pack(
            side="left", padx=(0, 4)
        )
        self._cc_curve_var = tk.StringVar(value="Linear")
        cc_curve_box = ttk.Combobox(
            self._opt_cc_frame,
            textvariable=self._cc_curve_var,
            values=["Linear", "Square (Whammy)"],
            state="readonly",
            width=15,
        )
        cc_curve_box.pack(side="left")
        _attach_overlay_combobox(cc_curve_box, list_rows=2)
        _no_takefocus(cc_curve_box)
        cc_curve_box.bind("<<ComboboxSelected>>", lambda _e: self._on_editor_change())

        # Set baseline velocity options
        self._opt_vel_set_frame = tk.Frame(opts_host, bg=_BG)
        tk.Label(
            self._opt_vel_set_frame, text="Baseline velocity:", bg=_BG, fg=_STATUS_FG
        ).pack(side="left", padx=(0, 6))
        self._vel_set_var = tk.StringVar(value="80")
        vel_set_spin = tk.Spinbox(
            self._opt_vel_set_frame,
            from_=1,
            to=127,
            increment=5,
            textvariable=self._vel_set_var,
            width=5,
            bg=_KEY,
            fg=_CAP,
            buttonbackground=_KEY_EDGE,
            highlightthickness=0,
            command=self._on_editor_change,
        )
        vel_set_spin.pack(side="left")
        self._vel_set_spin = vel_set_spin
        vel_set_spin.bind("<Return>", lambda _e: self._on_editor_change())
        vel_set_spin.bind("<FocusOut>", lambda _e: self._on_editor_change())
        self._vel_set_var.trace_add(
            "write", lambda *_a: self._on_typed_int(self._vel_set_var, 1, 127)
        )

        # Temporary velocity +/- options
        self._opt_vel_delta_frame = tk.Frame(opts_host, bg=_BG)
        tk.Label(
            self._opt_vel_delta_frame, text="Velocity delta:", bg=_BG, fg=_STATUS_FG
        ).pack(side="left", padx=(0, 6))
        self._vel_delta_var = tk.StringVar(value="24")
        vel_delta_spin = tk.Spinbox(
            self._opt_vel_delta_frame,
            from_=-127,
            to=127,
            increment=4,
            textvariable=self._vel_delta_var,
            width=5,
            bg=_KEY,
            fg=_CAP,
            buttonbackground=_KEY_EDGE,
            highlightthickness=0,
            command=self._on_editor_change,
        )
        vel_delta_spin.pack(side="left", padx=(0, 10))
        self._vel_delta_spin = vel_delta_spin
        vel_delta_spin.bind("<Return>", lambda _e: self._on_editor_change())
        vel_delta_spin.bind("<FocusOut>", lambda _e: self._on_editor_change())
        self._vel_delta_var.trace_add(
            "write", lambda *_a: self._on_typed_int(self._vel_delta_var, -127, 127)
        )

        tk.Label(
            self._opt_vel_delta_frame, text="Target rows:", bg=_BG, fg=_STATUS_FG
        ).pack(side="left", padx=(0, 6))
        self._vel_row_var = tk.StringVar(value=_OCT_ROW_LABEL_BY_ID["both"])
        vel_row_box = ttk.Combobox(
            self._opt_vel_delta_frame,
            textvariable=self._vel_row_var,
            values=[lbl for _, lbl in _OCT_ROW_CHOICES],
            state="readonly",
            width=14,
        )
        vel_row_box.pack(side="left")
        _attach_overlay_combobox(vel_row_box, list_rows=len(_OCT_ROW_CHOICES))
        _no_takefocus(vel_row_box)
        vel_row_box.bind("<<ComboboxSelected>>", lambda _e: self._on_editor_change())

        # Pitch bend options
        self._opt_pb_frame = tk.Frame(opts_host, bg=_BG)
        tk.Label(self._opt_pb_frame, text="Direction:", bg=_BG, fg=_STATUS_FG).pack(
            side="left", padx=(0, 4)
        )
        self._pb_dir_var = tk.StringVar(value="Up")
        pb_dir_box = ttk.Combobox(
            self._opt_pb_frame,
            textvariable=self._pb_dir_var,
            values=["Up", "Down"],
            state="readonly",
            width=6,
        )
        pb_dir_box.pack(side="left", padx=(0, 10))
        _attach_overlay_combobox(pb_dir_box, list_rows=2)
        _no_takefocus(pb_dir_box)
        pb_dir_box.bind("<<ComboboxSelected>>", lambda _e: self._on_editor_change())

        tk.Label(self._opt_pb_frame, text="Semitones:", bg=_BG, fg=_STATUS_FG).pack(
            side="left", padx=(0, 4)
        )
        self._pb_semi_var = tk.StringVar(value="2.0")
        pb_semi_spin = tk.Spinbox(
            self._opt_pb_frame,
            from_=0.5,
            to=48.0,
            increment=0.5,
            format="%.1f",
            textvariable=self._pb_semi_var,
            width=5,
            bg=_KEY,
            fg=_CAP,
            buttonbackground=_KEY_EDGE,
            highlightthickness=0,
            command=self._on_editor_change,
        )
        pb_semi_spin.pack(side="left", padx=(0, 10))
        self._pb_semi_spin = pb_semi_spin
        pb_semi_spin.bind("<Return>", lambda _e: self._on_editor_change())
        pb_semi_spin.bind("<FocusOut>", lambda _e: self._on_editor_change())
        self._pb_semi_var.trace_add(
            "write", lambda *_a: self._on_typed_float(self._pb_semi_var, 0.5, 48.0)
        )

        tk.Label(self._opt_pb_frame, text="Channel:", bg=_BG, fg=_STATUS_FG).pack(
            side="left", padx=(0, 4)
        )
        self._pb_ch_var = tk.StringVar(value="Auto")
        pb_ch_box = ttk.Combobox(
            self._opt_pb_frame,
            textvariable=self._pb_ch_var,
            values=ch_choices,
            state="readonly",
            width=6,
        )
        pb_ch_box.pack(side="left", padx=(0, 10))
        _attach_overlay_combobox(pb_ch_box, list_rows=8)
        _no_takefocus(pb_ch_box)
        pb_ch_box.bind("<<ComboboxSelected>>", lambda _e: self._on_editor_change())

        self._pb_fixed_var = tk.IntVar(value=0)
        tk.Checkbutton(
            self._opt_pb_frame,
            text="Binary (full bend)",
            variable=self._pb_fixed_var,
            command=self._on_editor_change,
            bg=_BG,
            fg=_STATUS_FG,
            selectcolor=_KEY,
            activebackground=_BG,
        ).pack(side="left", padx=(0, 10))

        tk.Label(self._opt_pb_frame, text="Curve:", bg=_BG, fg=_STATUS_FG).pack(
            side="left", padx=(0, 4)
        )
        self._pb_curve_var = tk.StringVar(value="Linear")
        pb_curve_box = ttk.Combobox(
            self._opt_pb_frame,
            textvariable=self._pb_curve_var,
            values=["Linear", "Square (Whammy)"],
            state="readonly",
            width=15,
        )
        pb_curve_box.pack(side="left")
        _attach_overlay_combobox(pb_curve_box, list_rows=2)
        _no_takefocus(pb_curve_box)
        pb_curve_box.bind("<<ComboboxSelected>>", lambda _e: self._on_editor_change())

        # Set baseline velocity options
        self._opt_vel_set_frame = tk.Frame(opts_host, bg=_BG)
        tk.Label(
            self._opt_vel_set_frame, text="Baseline velocity:", bg=_BG, fg=_STATUS_FG
        ).pack(side="left", padx=(0, 6))
        self._vel_set_var = tk.StringVar(value="80")
        vel_set_spin = tk.Spinbox(
            self._opt_vel_set_frame,
            from_=1,
            to=127,
            increment=5,
            textvariable=self._vel_set_var,
            width=5,
            bg=_KEY,
            fg=_CAP,
            buttonbackground=_KEY_EDGE,
            highlightthickness=0,
            command=self._on_editor_change,
        )
        vel_set_spin.pack(side="left")
        self._vel_set_spin = vel_set_spin
        vel_set_spin.bind("<Return>", lambda _e: self._on_editor_change())
        vel_set_spin.bind("<FocusOut>", lambda _e: self._on_editor_change())
        self._vel_set_var.trace_add(
            "write", lambda *_a: self._on_typed_int(self._vel_set_var, 1, 127)
        )

        # Temporary velocity +/- options
        self._opt_vel_delta_frame = tk.Frame(opts_host, bg=_BG)
        tk.Label(
            self._opt_vel_delta_frame, text="Velocity delta:", bg=_BG, fg=_STATUS_FG
        ).pack(side="left", padx=(0, 6))
        self._vel_delta_var = tk.StringVar(value="24")
        vel_delta_spin = tk.Spinbox(
            self._opt_vel_delta_frame,
            from_=-127,
            to=127,
            increment=4,
            textvariable=self._vel_delta_var,
            width=5,
            bg=_KEY,
            fg=_CAP,
            buttonbackground=_KEY_EDGE,
            highlightthickness=0,
            command=self._on_editor_change,
        )
        vel_delta_spin.pack(side="left", padx=(0, 10))
        self._vel_delta_spin = vel_delta_spin
        vel_delta_spin.bind("<Return>", lambda _e: self._on_editor_change())
        vel_delta_spin.bind("<FocusOut>", lambda _e: self._on_editor_change())
        self._vel_delta_var.trace_add(
            "write", lambda *_a: self._on_typed_int(self._vel_delta_var, -127, 127)
        )

        tk.Label(
            self._opt_vel_delta_frame, text="Target rows:", bg=_BG, fg=_STATUS_FG
        ).pack(side="left", padx=(0, 6))
        self._vel_row_var = tk.StringVar(value=_OCT_ROW_LABEL_BY_ID["both"])
        vel_row_box = ttk.Combobox(
            self._opt_vel_delta_frame,
            textvariable=self._vel_row_var,
            values=[lbl for _, lbl in _OCT_ROW_CHOICES],
            state="readonly",
            width=14,
        )
        vel_row_box.pack(side="left")
        _attach_overlay_combobox(vel_row_box, list_rows=len(_OCT_ROW_CHOICES))
        _no_takefocus(vel_row_box)
        vel_row_box.bind("<<ComboboxSelected>>", lambda _e: self._on_editor_change())

    def _show_option_frame(self, aid: str) -> None:
        for fr in (
            self._opt_oct_frame,
            self._opt_sus_frame,
            self._opt_cc_frame,
            self._opt_pb_frame,
            self._opt_vel_set_frame,
            self._opt_vel_delta_frame,
        ):
            if fr is not None:
                fr.pack_forget()
        if aid.startswith("oct_") and self._opt_oct_frame is not None:
            self._opt_oct_frame.pack(fill="x")
        elif aid == "sustain" and self._opt_sus_frame is not None:
            self._opt_sus_frame.pack(fill="x")
        elif aid == "cc" and self._opt_cc_frame is not None:
            self._opt_cc_frame.pack(fill="x")
        elif aid == "pitch_bend" and self._opt_pb_frame is not None:
            self._opt_pb_frame.pack(fill="x")
        elif aid == "velocity_set" and self._opt_vel_set_frame is not None:
            self._opt_vel_set_frame.pack(fill="x")
        elif aid == "velocity_delta" and self._opt_vel_delta_frame is not None:
            self._opt_vel_delta_frame.pack(fill="x")

    def _on_typed_int(self, var: Any, lo: int, hi: int) -> None:
        if self._syncing:
            return
        text = var.get().strip()
        if not text or text in ("-", "+"):
            return
        try:
            val = int(text)
        except ValueError:
            return
        if lo <= val <= hi:
            self._on_editor_change()

    def _on_typed_float(self, var: Any, lo: float, hi: float) -> None:
        if self._syncing:
            return
        text = var.get().strip()
        if not text or text.endswith("."):
            return
        try:
            val = float(text)
        except ValueError:
            return
        if lo <= val <= hi:
            self._on_editor_change()

    def commit_pending(self) -> None:
        self._on_editor_change()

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
        if self._preset_var is None:
            return
        name = self._preset_var.get().strip()
        if not name:
            return
        try:
            remaps = load_remap_preset(name)
        except Exception:
            return
        self._controller.apply_key_remaps(remaps)
        self._select_key(self._selected_vk)

    def _ask_preset_name(self, parent_win: Any) -> str | None:
        import tkinter as tk

        result: dict[str, str | None] = {"name": None}
        dlg = tk.Toplevel(parent_win)
        dlg.title("Create Preset")
        dlg.configure(bg=_BG)
        dlg.resizable(False, False)

        tk.Label(dlg, text="Preset name:", bg=_BG, fg=_STATUS_FG).pack(
            padx=14, pady=(12, 4), anchor="w"
        )
        name_var = tk.StringVar()
        entry = tk.Entry(
            dlg,
            textvariable=name_var,
            width=28,
            bg=_KEY,
            fg=_CAP,
            insertbackground=_CAP,
            highlightthickness=1,
            highlightbackground=_KEY_EDGE,
            bd=1,
            relief="solid",
        )
        entry.pack(padx=14, pady=(0, 10))

        btn_row = tk.Frame(dlg, bg=_BG)
        btn_row.pack(padx=14, pady=(0, 12), fill="x")

        def on_ok(_e: object = None) -> None:
            result["name"] = name_var.get()
            dlg.destroy()

        def on_cancel(_e: object = None) -> None:
            dlg.destroy()

        tk.Button(
            btn_row,
            text="Save",
            command=on_ok,
            bg=_KEY,
            fg=_CAP,
            activebackground=_KEY_EDGE,
            activeforeground=_CAP,
            relief="solid",
            bd=1,
            width=8,
        ).pack(side="right", padx=(6, 0))
        tk.Button(
            btn_row,
            text="Cancel",
            command=on_cancel,
            bg=_KEY,
            fg=_STATUS_FG,
            activebackground=_KEY_EDGE,
            activeforeground=_CAP,
            relief="solid",
            bd=1,
            width=8,
        ).pack(side="right")

        dlg.bind("<Return>", on_ok)
        dlg.bind("<Escape>", on_cancel)
        dlg.update_idletasks()
        px = parent_win.winfo_rootx() + (parent_win.winfo_width() - dlg.winfo_reqwidth()) // 2
        py = parent_win.winfo_rooty() + (parent_win.winfo_height() - dlg.winfo_reqheight()) // 2
        dlg.geometry(f"+{max(0, px)}+{max(0, py)}")
        dlg.attributes("-topmost", True)
        dlg.lift()
        dlg.grab_set()
        entry.focus_force()
        parent_win.wait_window(dlg)
        return result["name"]

    def _on_create_preset(self) -> None:
        import tkinter.messagebox as mb

        parent_win = self._top.winfo_toplevel()
        name = self._ask_preset_name(parent_win)
        if not name or not name.strip():
            return
        try:
            snap = self._controller.overlay_snapshot()
            remaps = parse_key_remaps_config(dict(snap.key_remaps))
            save_remap_preset(name, remaps)
        except Exception as exc:
            mb.showerror("Preset Error", str(exc), parent=parent_win)
            return
        names = list_remap_preset_names()
        if self._preset_box is not None:
            self._preset_box.configure(values=names)
        if self._preset_var is not None:
            self._preset_var.set(name.strip())

    @staticmethod
    def _parse_channel_ui(val: str) -> int | None:
        if val.strip().lower() == "auto":
            return None
        try:
            return max(0, min(15, int(val) - 1))
        except ValueError:
            return None

    def _on_editor_change(self) -> None:
        if self._syncing:
            return
        if is_protected_vk(self._selected_vk):
            return
        aid = _ACTION_ID_BY_LABEL.get(self._action_var.get(), "pitch")
        self._show_option_frame(aid)
        if aid == "pitch":
            self._controller.set_key_remap(self._selected_vk, None)
            return
        if aid.startswith("oct_"):
            semi = int(aid.split("_", 1)[1]) * 12
            rows = _OCT_ROW_ID_BY_LABEL.get(self._oct_row_var.get(), "both")
            self._controller.set_key_remap(
                self._selected_vk,
                {"action": "octave_shift", "semitones": semi, "target_rows": rows},
            )
            return
        if aid == "sustain":
            rows = _SUS_ROW_ID_BY_LABEL.get(self._sus_row_var.get(), "both")
            mode = _SUS_MODE_ID_BY_LABEL.get(self._sus_mode_var.get(), "binary")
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
                    self._cc_num_var.set(str(cc_num))
                finally:
                    self._syncing = False
            else:
                try:
                    cc_num = max(0, min(127, int(self._cc_num_var.get())))
                except (TypeError, ValueError):
                    cc_num = int(prev.cc)
            ch = self._parse_channel_ui(self._cc_ch_var.get())
            inv = bool(self._cc_inv_var.get())
            curve = (
                "square"
                if self._cc_curve_var is not None
                and "square" in self._cc_curve_var.get().lower()
                else "linear"
            )
            self._controller.set_key_remap(
                self._selected_vk,
                {"action": "cc", "cc": cc_num, "channel": ch, "invert": inv, "curve": curve},
            )
            return
        if aid == "pitch_bend":
            direction = "down" if self._pb_dir_var.get().strip().lower() == "down" else "up"
            try:
                semi_b = max(0.5, min(48.0, float(self._pb_semi_var.get())))
            except (TypeError, ValueError):
                semi_b = 2.0
            ch = self._parse_channel_ui(self._pb_ch_var.get())
            fixed = bool(self._pb_fixed_var.get())
            curve = (
                "square"
                if self._pb_curve_var is not None
                and "square" in self._pb_curve_var.get().lower()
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
        if aid == "chord_slide":
            self._controller.set_key_remap(
                self._selected_vk, {"action": "chord_slide"}
            )
            return
        if aid == "legato_glide":
            self._controller.set_key_remap(
                self._selected_vk, {"action": "legato_glide"}
            )
            return
        if aid == "freeze_cc":
            self._controller.set_key_remap(
                self._selected_vk, {"action": "freeze_cc"}
            )
            return
        if aid == "velocity_set":
            try:
                vel = max(1, min(127, int(self._vel_set_var.get())))
            except (TypeError, ValueError):
                vel = 80
            self._controller.set_key_remap(
                self._selected_vk, {"action": "velocity_set", "velocity": vel}
            )
            return
        if aid == "velocity_delta":
            try:
                delta = max(-127, min(127, int(self._vel_delta_var.get())))
            except (TypeError, ValueError):
                delta = 24
            rows = _OCT_ROW_ID_BY_LABEL.get(self._vel_row_var.get(), "both")
            self._controller.set_key_remap(
                self._selected_vk,
                {
                    "action": "velocity_delta",
                    "velocity_delta": delta,
                    "target_rows": rows,
                },
            )
            return
        if aid == "off":
            self._controller.set_key_remap(self._selected_vk, {"action": "off"})

    def sync_from_snapshot(self, snap: OverlaySnapshot, *, force: bool = False) -> None:
        if not self.is_open() or self._canvas is None:
            return
        sig = (
            self._selected_vk,
            snap.down_vks,
            snap.key_remaps,
            snap.transpose,
            snap.octave,
            snap.high_row_octave_offset,
            snap.lower_row_octave_offset,
            snap.remap_upper_semitones,
            snap.remap_lower_semitones,
            snap.settings_sharps_as_flats,
        )
        if not force and sig == self._last_sig:
            return
        self._last_sig = sig

        remaps: dict[int, KeyRemap] = {}
        for vk, raw in snap.key_remaps:
            parsed = parse_key_remap(raw)
            if parsed is not None:
                remaps[int(vk)] = parsed

        labels = key_labels(snap)
        for key in KEYS:
            cap_text, act_text = labels[key.vk]
            rect, cap_id, act_id = self._items[key.vk]
            pressed = key.vk in snap.down_vks
            selected = key.vk == self._selected_vk
            remap = remaps.get(key.vk)
            base_fill, base_edge = remap_fill_and_edge(remap)
            fill = _DOWN if pressed else base_fill
            outline = _SEL_OUTLINE if selected else (_DOWN if pressed else base_edge)
            width = 3 if selected else (2 if remap is not None else 1)
            self._canvas.itemconfig(rect, fill=fill, outline=outline, width=width)
            self._canvas.itemconfig(
                cap_id, text=cap_text, fill=_DOWN_TEXT if pressed else _CAP
            )
            self._canvas.itemconfig(
                act_id,
                text=act_text,
                fill=_DOWN_TEXT if pressed else (_SEL_OUTLINE if selected else _ACTION),
            )

        # Update header & editor controls
        self._last_remaps = remaps
        focused = None
        if self._parent is not None:
            try:
                focused = self._parent.focus_get()
            except Exception:
                focused = None
        cap = next((k.cap for k in KEYS if k.vk == self._selected_vk), f"0x{self._selected_vk:02X}")
        cur_label = labels.get(self._selected_vk, (cap, ""))[1] or "Unassigned"
        sel_remap = remaps.get(self._selected_vk)
        if is_protected_vk(self._selected_vk):
            status = "Protected system key (Scroll Lock)"
        elif sel_remap is None:
            status = f"Default ({cur_label})"
        else:
            status = f"Remapped -> {remap_short_label(sel_remap)}"
        self._header_var.set(
            f"Selected: {cap} (VK 0x{self._selected_vk:02X})   |   {status}"
        )

        self._syncing = True
        try:
            if sel_remap is None:
                aid = "pitch"
            elif sel_remap.action == "octave_shift":
                oct_n = sel_remap.semitones // 12
                aid = f"oct_{oct_n:+d}"
            else:
                aid = sel_remap.action
            self._action_var.set(_ACTION_LABEL_BY_ID.get(aid, _ACTION_LABEL_BY_ID["pitch"]))
            self._show_option_frame(aid)
            if sel_remap is not None:
                if sel_remap.action == "octave_shift":
                    self._oct_row_var.set(
                        _OCT_ROW_LABEL_BY_ID.get(sel_remap.target_rows, "Both rows")
                    )
                elif sel_remap.action == "sustain":
                    self._sus_row_var.set(
                        _SUS_ROW_LABEL_BY_ID.get(sel_remap.target_rows, "Both rows")
                    )
                    self._sus_mode_var.set(
                        _SUS_MODE_LABEL_BY_ID.get(sel_remap.sustain_mode, "Binary (switch)")
                    )
                elif sel_remap.action == "cc":
                    if focused is not self._cc_spin:
                        self._cc_num_var.set(str(int(sel_remap.cc)))
                    self._cc_ch_var.set(
                        "Auto" if sel_remap.channel is None else str(int(sel_remap.channel) + 1)
                    )
                    self._cc_inv_var.set(1 if sel_remap.invert else 0)
                    if self._cc_curve_var is not None:
                        self._cc_curve_var.set(
                            "Square (Whammy)" if sel_remap.curve == "square" else "Linear"
                        )
                elif sel_remap.action == "pitch_bend":
                    self._pb_dir_var.set("Down" if sel_remap.direction == "down" else "Up")
                    if focused is not self._pb_semi_spin:
                        self._pb_semi_var.set(f"{float(sel_remap.semitones_bend):.1f}")
                    self._pb_ch_var.set(
                        "Auto" if sel_remap.channel is None else str(int(sel_remap.channel) + 1)
                    )
                    self._pb_fixed_var.set(1 if sel_remap.fixed_bend else 0)
                    if self._pb_curve_var is not None:
                        self._pb_curve_var.set(
                            "Square (Whammy)"
                            if sel_remap.curve == "square"
                            else "Linear"
                        )
                elif sel_remap.action == "velocity_set":
                    self._vel_set_var.set(str(int(sel_remap.velocity)))
                elif sel_remap.action == "velocity_delta":
                    self._vel_delta_var.set(str(int(sel_remap.velocity_delta)))
                    self._vel_row_var.set(
                        _OCT_ROW_LABEL_BY_ID.get(sel_remap.target_rows, "Both rows")
                    )
        finally:
            self._syncing = False
