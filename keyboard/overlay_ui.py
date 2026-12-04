"""Tkinter app window: keyboard map, controls, and status log (main thread).

The hook and hall poll never call into tk. This thread samples
``overlay_snapshot()`` about every 30 ms, then draws. Scroll Lock toggles
visibility; closing the window quits the application.
"""

from __future__ import annotations

import sys
from typing import Any, Callable

from overlay_model import (
    KEYS,
    LAYOUT_HEIGHT,
    LAYOUT_WIDTH,
    TRANSPOSE_UI_MAX,
    TRANSPOSE_UI_MIN,
    VK_DELETE,
    VK_NEXT,
    VK_PRIOR,
    key_labels,
    parse_transpose_ui,
    scale_overlay_fills,
    status_text,
)
from nav_key_actions import (
    NAV_KEY_ACTION_CHOICES,
    ROW_OCTAVE_SEMITONE_CHOICES,
    nav_action_id_from_label,
    nav_action_label,
    parse_row_octave_ui,
)
from scale_modes import MODE_UI_CHOICES, TONIC_UI_CHOICES

_BG = "#1c1c1c"
_KEY = "#343434"
_KEY_EDGE = "#4a4a4a"
_DOWN = "#d4893a"
_CAP = "#e6e6e6"
_ACTION = "#9ec8ff"
_DOWN_TEXT = "#1a1208"
_STATUS_FG = "#d0d0d0"
_POLL_MS = 30
_CONFIGURE_DEBOUNCE_MS = 20
_COMBO_STYLE = "Overlay.TCombobox"


def _no_takefocus(widget: Any) -> None:
    try:
        widget.configure(takefocus=0)
    except Exception:
        pass


def _setup_overlay_combobox_style(root: Any) -> None:
    import tkinter as tk
    import tkinter.ttk as ttk

    style = ttk.Style(root)
    try:
        style.theme_use("clam")
    except tk.TclError:
        pass
    style.configure(
        _COMBO_STYLE,
        fieldbackground=_KEY,
        background=_KEY,
        foreground=_CAP,
        arrowcolor=_STATUS_FG,
        bordercolor=_KEY_EDGE,
        lightcolor=_KEY_EDGE,
        darkcolor=_KEY_EDGE,
        insertcolor=_CAP,
    )
    style.map(
        _COMBO_STYLE,
        fieldbackground=[("readonly", _KEY), ("disabled", _KEY)],
        foreground=[("readonly", _CAP), ("disabled", _STATUS_FG)],
        selectbackground=[("readonly", _KEY)],
        selectforeground=[("readonly", _CAP)],
    )
    for pattern, value in (
        ("*TCombobox*Listbox.background", _BG),
        ("*TCombobox*Listbox.foreground", _CAP),
        ("*TCombobox*Listbox.selectBackground", _KEY_EDGE),
        ("*TCombobox*Listbox.selectForeground", _CAP),
    ):
        root.option_add(pattern, value)


def _block_mousewheel(_event: object) -> str:
    return "break"


def _style_popdown_listbox(listbox: Any) -> None:
    try:
        listbox.configure(
            bg=_BG,
            fg=_CAP,
            selectbackground=_KEY_EDGE,
            selectforeground=_CAP,
            activestyle="none",
            highlightthickness=0,
            bd=0,
        )
    except Exception:
        pass


def _guard_combobox_popdown(combo: Any) -> None:
    import tkinter as tk

    try:
        popdown = combo.tk.call("ttk::combobox::PopdownWindow", combo)
        listbox = combo.nametowidget(f"{popdown}.f.l")
    except (tk.TclError, KeyError):
        return
    _style_popdown_listbox(listbox)
    for seq in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
        listbox.bind(seq, _block_mousewheel)


def _attach_overlay_combobox(combo: Any, *, list_rows: int) -> None:
    combo.configure(style=_COMBO_STYLE)
    capped = min(8, max(1, int(list_rows)))
    try:
        combo.configure(height=capped)
    except Exception:
        try:
            combo.tk.call(combo._w, "configure", "-height", capped)
        except Exception:
            pass
    for seq in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
        combo.bind(seq, _block_mousewheel)

    def postcommand() -> None:
        combo.after(1, lambda: _guard_combobox_popdown(combo))

    combo.configure(postcommand=postcommand)


class AppWindow:
    def __init__(
        self,
        controller: Any,
        *,
        always_on_top: bool = False,
        on_quit: Callable[[], None] | None = None,
    ) -> None:
        self._controller = controller
        self._always_on_top = bool(always_on_top)
        self._on_quit = on_quit

    def run(self) -> None:
        try:
            self._mainloop()
        except Exception as exc:  # noqa: BLE001 — UI must not kill MIDI silently
            print(f"App window stopped: {exc}")

    def _mainloop(self) -> None:
        import tkinter as tk

        root = tk.Tk()
        root.title("Linear QWERTY MIDI")
        root.configure(bg=_BG)
        root.geometry("980x520")
        root.minsize(720, 380)
        if self._always_on_top:
            root.attributes("-topmost", True)
        root.update_idletasks()
        _set_no_activate(root)

        import tkinter.ttk as ttk

        _setup_overlay_combobox_style(root)

        controls = tk.Frame(root, bg=_BG)
        controls.pack(side="bottom", fill="x")
        row1 = tk.Frame(controls, bg=_BG)
        row1.pack(side="top", fill="x", pady=(4, 0))
        row2 = tk.Frame(controls, bg=_BG)
        row2.pack(side="top", fill="x", pady=(2, 4))
        row3 = tk.Frame(controls, bg=_BG)
        row3.pack(side="top", fill="x", pady=(0, 4))
        row3_sweep = tk.Frame(controls, bg=_BG)

        mode_labels = [label for _, label in MODE_UI_CHOICES]
        mode_id_by_label = {label: mid for mid, label in MODE_UI_CHOICES}
        mode_label_by_id = {mid: label for mid, label in MODE_UI_CHOICES}
        nav_labels = [name for _, name in NAV_KEY_ACTION_CHOICES]

        tk.Label(row1, text="Scale", bg=_BG, fg=_STATUS_FG).pack(
            side="left", padx=(8, 4)
        )
        mode_var = tk.StringVar(value=mode_labels[0])
        mode_box = ttk.Combobox(
            row1,
            textvariable=mode_var,
            values=mode_labels,
            state="readonly",
            width=14,
        )
        mode_box.pack(side="left", padx=4)
        _attach_overlay_combobox(mode_box, list_rows=len(mode_labels))
        _no_takefocus(mode_box)
        tk.Label(row1, text="Tonic", bg=_BG, fg=_STATUS_FG).pack(
            side="left", padx=(12, 4)
        )
        tonic_var = tk.StringVar(value=TONIC_UI_CHOICES[0])
        tonic_box = ttk.Combobox(
            row1,
            textvariable=tonic_var,
            values=list(TONIC_UI_CHOICES),
            state="readonly",
            width=4,
        )
        tonic_box.pack(side="left", padx=4)
        _attach_overlay_combobox(tonic_box, list_rows=len(TONIC_UI_CHOICES))
        _no_takefocus(tonic_box)
        light_var = tk.IntVar(value=0)
        rgb_btn = tk.Checkbutton(
            row1,
            text="RGB",
            variable=light_var,
            bg=_BG,
            fg=_STATUS_FG,
            selectcolor=_KEY,
            activebackground=_BG,
            activeforeground=_STATUS_FG,
        )
        rgb_btn.pack(side="left", padx=(8, 4))
        _no_takefocus(rgb_btn)
        tk.Label(row1, text="Transpose", bg=_BG, fg=_STATUS_FG).pack(
            side="left", padx=(12, 4)
        )
        transpose_var = tk.StringVar(value="0")
        transpose_spin = tk.Spinbox(
            row1,
            from_=TRANSPOSE_UI_MIN,
            to=TRANSPOSE_UI_MAX,
            increment=1,
            textvariable=transpose_var,
            width=5,
            justify="center",
            bg=_KEY,
            fg=_CAP,
            buttonbackground=_KEY_EDGE,
            highlightthickness=0,
            bd=1,
            relief="solid",
        )
        transpose_spin.pack(side="left", padx=4)
        _no_takefocus(transpose_spin)

        tk.Label(row2, text="Top oct", bg=_BG, fg=_STATUS_FG).pack(
            side="left", padx=(8, 4)
        )
        top_oct_var = tk.StringVar(value="+0")
        top_oct_box = ttk.Combobox(
            row2,
            textvariable=top_oct_var,
            values=list(ROW_OCTAVE_SEMITONE_CHOICES),
            state="readonly",
            width=4,
        )
        top_oct_box.pack(side="left", padx=2)
        _attach_overlay_combobox(top_oct_box, list_rows=len(ROW_OCTAVE_SEMITONE_CHOICES))
        _no_takefocus(top_oct_box)
        tk.Label(row2, text="Low oct", bg=_BG, fg=_STATUS_FG).pack(
            side="left", padx=(8, 4)
        )
        low_oct_var = tk.StringVar(value="+0")
        low_oct_box = ttk.Combobox(
            row2,
            textvariable=low_oct_var,
            values=list(ROW_OCTAVE_SEMITONE_CHOICES),
            state="readonly",
            width=4,
        )
        low_oct_box.pack(side="left", padx=2)
        _attach_overlay_combobox(low_oct_box, list_rows=len(ROW_OCTAVE_SEMITONE_CHOICES))
        _no_takefocus(low_oct_box)

        nav_cc_vars: dict[int, tk.StringVar] = {}
        nav_cc_entries: dict[int, tk.Spinbox] = {}

        def _refresh_nav_cc_fields() -> None:
            for vk, var in (
                (VK_DELETE, del_nav_var),
                (VK_PRIOR, pgup_nav_var),
                (VK_NEXT, pgdn_nav_var),
            ):
                entry = nav_cc_entries[vk]
                show = nav_action_id_from_label(var.get()) == "cc"
                if show and not entry.winfo_ismapped():
                    entry.pack(side="left", padx=(0, 6))
                elif not show and entry.winfo_ismapped():
                    entry.pack_forget()

        def _add_nav_combo(parent: tk.Frame, side_label: str, var: tk.StringVar, vk: int) -> None:
            group = tk.Frame(parent, bg=_BG)
            group.pack(side="left", padx=(8, 0))
            tk.Label(group, text=side_label, bg=_BG, fg=_STATUS_FG).pack(
                side="left", padx=(0, 2)
            )
            box = ttk.Combobox(
                group,
                textvariable=var,
                values=nav_labels,
                state="readonly",
                width=9,
            )
            box.pack(side="left", padx=2)
            _attach_overlay_combobox(box, list_rows=len(nav_labels))
            _no_takefocus(box)
            default_cc = {VK_DELETE: "11", VK_PRIOR: "12", VK_NEXT: "13"}.get(vk, "11")
            cc_var = tk.StringVar(value=default_cc)
            nav_cc_vars[vk] = cc_var
            cc_spin = tk.Spinbox(
                group,
                from_=0,
                to=127,
                increment=1,
                textvariable=cc_var,
                width=4,
                justify="center",
                bg=_KEY,
                fg=_CAP,
                buttonbackground=_KEY_EDGE,
                highlightthickness=0,
                bd=1,
                relief="solid",
            )
            nav_cc_entries[vk] = cc_spin
            _no_takefocus(cc_spin)

            def on_cc(_event: object = None) -> None:
                if syncing["v"]:
                    return
                if nav_action_id_from_label(var.get()) != "cc":
                    return
                try:
                    self._controller.set_nav_cc_number(vk, int(cc_var.get()))
                except ValueError:
                    pass

            def on_sel(_event: object = None) -> None:
                if syncing["v"]:
                    return
                aid = nav_action_id_from_label(var.get())
                self._controller.set_nav_key_action(vk, aid)
                _refresh_nav_cc_fields()

            box.bind("<<ComboboxSelected>>", on_sel)
            cc_spin.bind("<FocusOut>", on_cc)
            cc_spin.bind("<Return>", on_cc)
            cc_spin.bind("<ButtonRelease-1>", lambda _e: root.after_idle(on_cc))

        del_nav_var = tk.StringVar(value=nav_labels[1])
        pgup_nav_var = tk.StringVar(value=nav_action_label("pitch_up"))  # type: ignore[arg-type]
        pgdn_nav_var = tk.StringVar(value=nav_action_label("pitch_down"))  # type: ignore[arg-type]
        _add_nav_combo(row2, "Del", del_nav_var, VK_DELETE)
        _add_nav_combo(row2, "PgUp", pgup_nav_var, VK_PRIOR)
        _add_nav_combo(row2, "PgDn", pgdn_nav_var, VK_NEXT)
        _refresh_nav_cc_fields()

        cal_soft_var = tk.StringVar(value="45")
        cal_hard_var = tk.StringVar(value="108")
        cal_use_var = tk.IntVar(value=0)
        tk.Label(row3, text="Vel soft", bg=_BG, fg=_STATUS_FG).pack(
            side="left", padx=(8, 2)
        )
        cal_soft_spin = tk.Spinbox(
            row3,
            from_=1,
            to=127,
            textvariable=cal_soft_var,
            width=4,
            justify="center",
            bg=_KEY,
            fg=_CAP,
            buttonbackground=_KEY_EDGE,
            highlightthickness=0,
            bd=1,
            relief="solid",
        )
        cal_soft_spin.pack(side="left", padx=2)
        tk.Label(row3, text="hard", bg=_BG, fg=_STATUS_FG).pack(side="left", padx=(6, 2))
        cal_hard_spin = tk.Spinbox(
            row3,
            from_=1,
            to=127,
            textvariable=cal_hard_var,
            width=4,
            justify="center",
            bg=_KEY,
            fg=_CAP,
            buttonbackground=_KEY_EDGE,
            highlightthickness=0,
            bd=1,
            relief="solid",
        )
        cal_hard_spin.pack(side="left", padx=2)
        cal_use_chk = tk.Checkbutton(
            row3,
            text="Calibrate",
            variable=cal_use_var,
            bg=_BG,
            fg=_STATUS_FG,
            selectcolor=_KEY,
            activebackground=_BG,
            activeforeground=_STATUS_FG,
        )
        cal_use_chk.pack(side="left", padx=(8, 4))
        _no_takefocus(cal_use_chk)

        def on_capture(which: str) -> None:
            if syncing["v"]:
                return
            self._controller.request_strike_calibration_capture(which)

        cal_soft_btn = tk.Button(
            row3,
            text="Cap soft",
            command=lambda: on_capture("soft"),
            bg=_KEY,
            fg=_CAP,
            activebackground=_KEY_EDGE,
            activeforeground=_CAP,
            relief="solid",
            bd=1,
        )
        cal_soft_btn.pack(side="left", padx=2)
        _no_takefocus(cal_soft_btn)
        cal_hard_btn = tk.Button(
            row3,
            text="Cap hard",
            command=lambda: on_capture("hard"),
            bg=_KEY,
            fg=_CAP,
            activebackground=_KEY_EDGE,
            activeforeground=_CAP,
            relief="solid",
            bd=1,
        )
        cal_hard_btn.pack(side="left", padx=2)
        _no_takefocus(cal_hard_btn)
        cal_status = tk.Label(row3, text="", bg=_BG, fg=_STATUS_FG, anchor="w")
        cal_status.pack(side="left", fill="x", expand=True, padx=(8, 4))

        cal_bins_var = tk.StringVar(value="7")
        sweep_row = tk.Frame(row3_sweep, bg=_BG)
        sweep_row.pack(side="top", fill="x", padx=8, pady=(0, 2))
        tk.Label(sweep_row, text="Bins", bg=_BG, fg=_STATUS_FG).pack(side="left", padx=(0, 2))
        cal_bins_spin = tk.Spinbox(
            sweep_row,
            from_=5,
            to=9,
            textvariable=cal_bins_var,
            width=3,
            justify="center",
            bg=_KEY,
            fg=_CAP,
            buttonbackground=_KEY_EDGE,
            highlightthickness=0,
            bd=1,
            relief="solid",
        )
        cal_bins_spin.pack(side="left", padx=2)
        _no_takefocus(cal_bins_spin)

        def _sweep_n_bins() -> int:
            try:
                return max(5, min(9, int(cal_bins_var.get())))
            except ValueError:
                return 7

        cal_finish_btn = tk.Button(
            sweep_row,
            text="Finish sweep",
            state="disabled",
            bg=_KEY,
            fg=_CAP,
            activebackground=_KEY_EDGE,
            activeforeground=_CAP,
            relief="solid",
            bd=1,
        )

        def on_sweep_start() -> None:
            if syncing["v"]:
                return
            self._controller.start_strike_calibration_sweep(n_bins=_sweep_n_bins())

        def on_sweep_finish() -> None:
            if syncing["v"]:
                return
            self._controller.finish_strike_calibration_sweep()

        cal_sweep_btn = tk.Button(
            sweep_row,
            text="Sweep start",
            command=on_sweep_start,
            bg=_KEY,
            fg=_CAP,
            activebackground=_KEY_EDGE,
            activeforeground=_CAP,
            relief="solid",
            bd=1,
        )
        cal_sweep_btn.pack(side="left", padx=(12, 2))
        _no_takefocus(cal_sweep_btn)
        cal_finish_btn.configure(command=on_sweep_finish)
        cal_finish_btn.pack(side="left", padx=2)
        _no_takefocus(cal_finish_btn)

        _HIST_W, _HIST_H = 280, 48
        cal_hist = tk.Canvas(
            row3_sweep,
            width=_HIST_W,
            height=_HIST_H,
            bg=_KEY,
            highlightthickness=1,
            highlightbackground=_KEY_EDGE,
        )
        cal_hist.pack(side="top", padx=8, pady=(0, 4))
        cal_hist_sig: list[tuple[float, ...] | None] = [None]

        def _draw_cal_histogram(samples: tuple[float, ...]) -> None:
            cal_hist.delete("all")
            if not samples:
                cal_hist.create_text(
                    _HIST_W // 2,
                    _HIST_H // 2,
                    text="(sweep histogram)",
                    fill=_STATUS_FG,
                )
                return
            lo = min(samples)
            hi = max(samples)
            span = hi - lo
            if span < 1e-6:
                span = 1.0
            nb = 12
            counts = [0] * nb
            for s in samples:
                t = (float(s) - lo) / span
                if t < 0.0:
                    t = 0.0
                elif t > 1.0:
                    t = 1.0
                idx = min(nb - 1, int(t * nb))
                counts[idx] += 1
            max_c = max(counts) or 1
            bar_w = _HIST_W / nb
            for i, c in enumerate(counts):
                if c <= 0:
                    continue
                h = max(2, int((c / max_c) * (_HIST_H - 8)))
                x0 = i * bar_w + 1
                x1 = (i + 1) * bar_w - 1
                y1 = _HIST_H - 4
                y0 = y1 - h
                cal_hist.create_rectangle(x0, y0, x1, y1, fill=_CAP, outline="")

        cal_editing = {"active": False}
        cal_armed_gate = {"armed": False}

        def _blur_cal_spin_focus() -> None:
            cal_editing["active"] = False
            try:
                root.focus_set()
            except Exception:
                pass

        def _set_cal_armed(armed: bool) -> None:
            if cal_armed_gate["armed"] == armed:
                return
            cal_armed_gate["armed"] = armed
            if armed:
                root.after_idle(_blur_cal_spin_focus)

        def on_cal_escape(_event: object = None) -> str:
            cal_editing["active"] = False
            on_cal_midi()
            _blur_cal_spin_focus()
            return "break"

        def on_cal_key(_event: object) -> str | None:
            if cal_armed_gate["armed"]:
                return "break"
            if getattr(_event, "keysym", "") == "Escape":
                return on_cal_escape(_event)
            return None

        def on_cal_midi(_event: object = None) -> None:
            if syncing["v"]:
                return
            try:
                soft = int(cal_soft_var.get())
                hard = int(cal_hard_var.get())
            except ValueError:
                return
            self._controller.set_strike_calibration_midi(midi_soft=soft, midi_hard=hard)

        def on_cal_use() -> None:
            if syncing["v"]:
                return
            self._controller.set_strike_calibration_enabled(bool(cal_use_var.get()))

        def on_cal_focus_in(_event: object = None) -> str | None:
            if cal_armed_gate["armed"]:
                root.after_idle(_blur_cal_spin_focus)
                return "break"
            cal_editing["active"] = True
            return None

        def on_cal_focus_out(_event: object = None) -> None:
            if cal_armed_gate["armed"]:
                return
            cal_editing["active"] = False
            on_cal_midi()

        for spin in (cal_soft_spin, cal_hard_spin):
            spin.bind("<FocusIn>", on_cal_focus_in)
            spin.bind("<FocusOut>", on_cal_focus_out)
            spin.bind("<KeyPress>", on_cal_key, add="+")
            spin.bind("<Return>", on_cal_midi)
            spin.bind("<ButtonRelease-1>", lambda _e: root.after_idle(on_cal_midi))
        cal_use_chk.configure(command=on_cal_use)

        syncing = {"v": False}

        def on_mode(_event: object = None) -> None:
            if syncing["v"]:
                return
            label = mode_var.get()
            mode_id = mode_id_by_label.get(label, "ionian")
            self._controller.set_scale_mode(mode_id)

        def on_tonic(_event: object = None) -> None:
            if syncing["v"]:
                return
            name = tonic_var.get()
            if name in TONIC_UI_CHOICES:
                self._controller.set_scale_tonic_pc(TONIC_UI_CHOICES.index(name))

        def on_transpose(_event: object = None) -> None:
            if syncing["v"]:
                return
            try:
                self._controller.set_transpose(parse_transpose_ui(transpose_var.get()))
            except ValueError:
                pass

        def on_light() -> None:
            if syncing["v"]:
                return
            self._controller.set_scale_light_enabled(bool(light_var.get()))

        def on_top_oct(_event: object = None) -> None:
            if syncing["v"]:
                return
            try:
                self._controller.set_high_row_octave_offset(
                    parse_row_octave_ui(top_oct_var.get())
                )
            except ValueError:
                pass

        def on_low_oct(_event: object = None) -> None:
            if syncing["v"]:
                return
            try:
                self._controller.set_lower_row_octave_offset(
                    parse_row_octave_ui(low_oct_var.get())
                )
            except ValueError:
                pass

        mode_box.bind("<<ComboboxSelected>>", on_mode)
        tonic_box.bind("<<ComboboxSelected>>", on_tonic)
        transpose_spin.bind("<FocusOut>", on_transpose)
        transpose_spin.bind("<Return>", on_transpose)
        transpose_spin.bind("<ButtonRelease-1>", lambda _e: root.after_idle(on_transpose))
        top_oct_box.bind("<<ComboboxSelected>>", on_top_oct)
        low_oct_box.bind("<<ComboboxSelected>>", on_low_oct)
        rgb_btn.configure(command=on_light)

        status = tk.Label(
            root,
            text="",
            anchor="w",
            bg=_BG,
            fg=_STATUS_FG,
            padx=8,
            pady=4,
        )
        status.pack(side="bottom", fill="x")

        canvas = tk.Canvas(
            root,
            bg=_BG,
            highlightthickness=0,
            bd=0,
        )
        canvas.pack(side="top", fill="both", expand=True)

        items: dict[int, tuple[int, int, int]] = {}
        for key in KEYS:
            rect = canvas.create_rectangle(
                0, 0, 0, 0, fill=_KEY, outline=_KEY_EDGE, width=1
            )
            cap = canvas.create_text(0, 0, text=key.cap, fill=_CAP)
            action = canvas.create_text(0, 0, text="", fill=_ACTION)
            items[key.vk] = (rect, cap, action)

        shown = False
        signature: object = None
        layout_state = {"scale": 0.0, "cap_size": 0, "act_size": 0}
        configure_after: list[str | None] = [None]
        restore_fg_hwnd: list[int] = [0]

        def place(width: int, height: int) -> None:
            if width < 20 or height < 20:
                return
            pad = 8.0
            usable_w = width - pad * 2
            usable_h = height - pad * 2
            scale = min(usable_w / LAYOUT_WIDTH, usable_h / LAYOUT_HEIGHT)
            if scale <= 0:
                return
            gap = max(2.0, scale * 0.08)
            cap_size = max(7, int(scale * 0.20))
            act_size = max(8, int(scale * 0.26))
            update_fonts = (
                abs(scale - layout_state["scale"]) >= 0.02
                or cap_size != layout_state["cap_size"]
                or act_size != layout_state["act_size"]
            )
            if update_fonts:
                layout_state["scale"] = scale
                layout_state["cap_size"] = cap_size
                layout_state["act_size"] = act_size
            cap_font = ("Segoe UI", cap_size)
            act_font = ("Segoe UI", act_size)
            origin_x = pad + (usable_w - LAYOUT_WIDTH * scale) / 2
            origin_y = pad + (usable_h - LAYOUT_HEIGHT * scale) / 2
            for key in KEYS:
                x0 = origin_x + key.x * scale + gap / 2
                y0 = origin_y + key.y * scale + gap / 2
                x1 = origin_x + (key.x + key.w) * scale - gap / 2
                y1 = origin_y + (key.y + key.h) * scale - gap / 2
                rect, cap_id, act_id = items[key.vk]
                canvas.coords(rect, x0, y0, x1, y1)
                canvas.coords(cap_id, (x0 + x1) / 2, y0 + (y1 - y0) * 0.32)
                canvas.coords(act_id, (x0 + x1) / 2, y0 + (y1 - y0) * 0.70)
                if update_fonts:
                    canvas.itemconfig(cap_id, font=cap_font)
                    canvas.itemconfig(act_id, font=act_font)

        def on_configure(event: object) -> None:
            widget = getattr(event, "widget", None)
            if widget is not canvas:
                return
            w = int(getattr(event, "width", 0))
            h = int(getattr(event, "height", 0))
            pending = configure_after[0]
            if pending is not None:
                try:
                    root.after_cancel(pending)
                except Exception:
                    pass

            def deferred() -> None:
                configure_after[0] = None
                place(w, h)

            configure_after[0] = root.after(_CONFIGURE_DEBOUNCE_MS, deferred)

        canvas.bind("<Configure>", on_configure)
        _no_takefocus(canvas)

        def on_overlay_focus_in(_event: object = None) -> None:
            _set_no_activate(root)
            if sys.platform != "win32":
                return
            user32 = _user32()
            overlay_hwnd = _toplevel_hwnd(root)
            fg = int(user32.GetForegroundWindow() or 0)
            if fg == overlay_hwnd:
                prev = restore_fg_hwnd[0]
                if prev and prev != overlay_hwnd:
                    user32.SetForegroundWindow(prev)

        root.bind("<FocusIn>", on_overlay_focus_in)
        _no_takefocus(root)

        def on_overlay_pointer(_event: object = None) -> None:
            _set_no_activate(root)
            if sys.platform != "win32":
                return
            user32 = _user32()
            overlay_hwnd = _toplevel_hwnd(root)
            fg = int(user32.GetForegroundWindow() or 0)
            if fg and fg != overlay_hwnd:
                restore_fg_hwnd[0] = fg
            prev = restore_fg_hwnd[0]
            if prev and prev != overlay_hwnd:
                user32.SetForegroundWindow(prev)

        for widget in (root, canvas, controls, row1, row2, status):
            widget.bind("<Button-1>", on_overlay_pointer, add="+")
            widget.bind("<Button-3>", on_overlay_pointer, add="+")

        def hide() -> None:
            nonlocal shown
            shown = False
            root.withdraw()

        def show() -> None:
            nonlocal shown
            if shown:
                return
            shown = True
            if sys.platform == "win32":
                restore_fg_hwnd[0] = int(_user32().GetForegroundWindow() or 0)
            _show_no_activate(root)
            if self._always_on_top:
                root.attributes("-topmost", True)
            _set_no_activate(root)
            root.update_idletasks()
            place(int(canvas.winfo_width()), int(canvas.winfo_height()))

        def on_close() -> None:
            if self._on_quit is not None:
                self._on_quit()
            root.quit()

        root.protocol("WM_DELETE_WINDOW", on_close)

        def tick() -> None:
            nonlocal signature
            try:
                snap = self._controller.overlay_snapshot()
                if snap.visible:
                    show()
                else:
                    hide()
                labels = key_labels(snap)
                fills = scale_overlay_fills(snap) if snap.scale_light_enabled else {}
                syncing["v"] = True
                try:
                    want_mode = mode_label_by_id.get(snap.scale_mode, mode_labels[0])
                    if mode_var.get() != want_mode:
                        mode_var.set(want_mode)
                    want_tonic = TONIC_UI_CHOICES[snap.scale_tonic_pc % 12]
                    if tonic_var.get() != want_tonic:
                        tonic_var.set(want_tonic)
                    want_tr = str(int(snap.transpose))
                    if transpose_var.get() != want_tr:
                        transpose_var.set(want_tr)
                    want_top = f"{int(snap.high_row_octave_offset):+d}"
                    if want_top in ROW_OCTAVE_SEMITONE_CHOICES and top_oct_var.get() != want_top:
                        top_oct_var.set(want_top)
                    want_low = f"{int(snap.lower_row_octave_offset):+d}"
                    if want_low in ROW_OCTAVE_SEMITONE_CHOICES and low_oct_var.get() != want_low:
                        low_oct_var.set(want_low)
                    for var, action in (
                        (del_nav_var, snap.nav_delete_action),
                        (pgup_nav_var, snap.nav_pgup_action),
                        (pgdn_nav_var, snap.nav_pgdn_action),
                    ):
                        label = nav_action_label(
                            action  # type: ignore[arg-type]
                        )
                        if var.get() != label:
                            var.set(label)
                    for vk, cc_num in (
                        (VK_DELETE, snap.del_cc),
                        (VK_PRIOR, snap.pgup_cc),
                        (VK_NEXT, snap.pgdn_cc),
                    ):
                        if cc_num is not None:
                            want_cc = str(int(cc_num))
                            cc_var = nav_cc_vars.get(vk)
                            if cc_var is not None and cc_var.get() != want_cc:
                                cc_var.set(want_cc)
                    _refresh_nav_cc_fields()
                    want_light = 1 if snap.scale_light_enabled else 0
                    if int(light_var.get()) != want_light:
                        light_var.set(want_light)
                    if snap.hall_velocity:
                        if not row3.winfo_ismapped():
                            row3.pack(side="top", fill="x", pady=(0, 4))
                        if not row3_sweep.winfo_ismapped():
                            row3_sweep.pack(side="top", fill="x", pady=(0, 4))
                        _set_cal_armed(snap.armed)
                        if not cal_editing["active"]:
                            want_soft = str(int(snap.strike_cal_midi_soft))
                            want_hard = str(int(snap.strike_cal_midi_hard))
                            if cal_soft_var.get() != want_soft:
                                cal_soft_var.set(want_soft)
                            if cal_hard_var.get() != want_hard:
                                cal_hard_var.set(want_hard)
                        want_use = 1 if snap.strike_cal_enabled else 0
                        if int(cal_use_var.get()) != want_use:
                            cal_use_var.set(want_use)
                        sig_bits = []
                        if snap.strike_cal_signal_soft > 0 or snap.strike_cal_hint:
                            sig_bits.append(f"soft@{snap.strike_cal_signal_soft:.1f}")
                        if snap.strike_cal_signal_hard > snap.strike_cal_signal_soft:
                            sig_bits.append(f"hard@{snap.strike_cal_signal_hard:.1f}")
                        hint = snap.strike_cal_hint or (" · ".join(sig_bits) if sig_bits else "")
                        if cal_status.cget("text") != hint:
                            cal_status.config(text=hint)
                        min_s = int(snap.strike_cal_sweep_min_samples)
                        n_sweep = len(snap.strike_cal_sweep_samples)
                        finish_state = (
                            "normal"
                            if snap.strike_cal_sweep_active and n_sweep >= min_s
                            else "disabled"
                        )
                        if str(cal_finish_btn.cget("state")) != finish_state:
                            cal_finish_btn.config(state=finish_state)
                        hist_sig = snap.strike_cal_sweep_samples
                        if hist_sig != cal_hist_sig[0]:
                            cal_hist_sig[0] = hist_sig
                            _draw_cal_histogram(hist_sig)
                    else:
                        if row3.winfo_ismapped():
                            row3.pack_forget()
                        if row3_sweep.winfo_ismapped():
                            row3_sweep.pack_forget()
                finally:
                    syncing["v"] = False
                sig = (
                    snap.visible,
                    snap.down_vks,
                    snap.armed,
                    snap.layout,
                    snap.transpose,
                    snap.scale_light_enabled,
                    snap.scale_mode,
                    snap.scale_tonic_pc,
                    snap.scale_light_message,
                    snap.high_row_octave_offset,
                    snap.lower_row_octave_offset,
                    snap.nav_delete_action,
                    snap.nav_pgup_action,
                    snap.nav_pgdn_action,
                    tuple(labels[key.vk] for key in KEYS),
                )
                if sig != signature:
                    signature = sig
                    for key in KEYS:
                        cap_text, action_text = labels[key.vk]
                        rect, cap_id, act_id = items[key.vk]
                        pressed = key.vk in snap.down_vks
                        base_fill = fills.get(key.vk, _KEY)
                        canvas.itemconfig(
                            rect,
                            fill=_DOWN if pressed else base_fill,
                            outline=_DOWN if pressed else _KEY_EDGE,
                        )
                        canvas.itemconfig(
                            cap_id,
                            text=cap_text,
                            fill=_DOWN_TEXT if pressed else _CAP,
                        )
                        canvas.itemconfig(
                            act_id,
                            text=action_text,
                            fill=_DOWN_TEXT if pressed else _ACTION,
                        )
                    status.config(text=status_text(snap))
            except Exception as exc:  # noqa: BLE001
                status.config(text=f"overlay: {exc}")
            root.after(_POLL_MS, tick)

        root.after(0, tick)
        try:
            root.mainloop()
        finally:
            try:
                root.destroy()
            except Exception:
                pass


def _user32() -> Any:
    import ctypes

    user32 = ctypes.windll.user32
    user32.GetParent.argtypes = [ctypes.c_void_p]
    user32.GetParent.restype = ctypes.c_void_p
    user32.GetForegroundWindow.argtypes = []
    user32.GetForegroundWindow.restype = ctypes.c_void_p
    user32.ShowWindow.argtypes = [ctypes.c_void_p, ctypes.c_int]
    user32.ShowWindow.restype = ctypes.c_int
    user32.SetForegroundWindow.argtypes = [ctypes.c_void_p]
    user32.SetForegroundWindow.restype = ctypes.c_int
    return user32


def _toplevel_hwnd(widget: Any) -> int:
    widget.update_idletasks()
    wid = int(widget.winfo_id())
    if sys.platform != "win32":
        return wid
    parent = _user32().GetParent(wid)
    return int(parent or 0) or wid


def _set_no_activate(widget: Any) -> None:
    """Keep the map from taking keyboard focus away from the DAW."""
    if sys.platform != "win32":
        return
    try:
        import ctypes

        hwnd = _toplevel_hwnd(widget)
        user32 = _user32()
        GWL_EXSTYLE = -20
        WS_EX_NOACTIVATE = 0x08000000
        if ctypes.sizeof(ctypes.c_void_p) >= 8:
            get_long = user32.GetWindowLongPtrW
            set_long = user32.SetWindowLongPtrW
        else:
            get_long = user32.GetWindowLongW
            set_long = user32.SetWindowLongW
        get_long.argtypes = [ctypes.c_void_p, ctypes.c_int]
        get_long.restype = ctypes.c_ssize_t
        set_long.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_ssize_t]
        set_long.restype = ctypes.c_ssize_t
        style = get_long(hwnd, GWL_EXSTYLE)
        set_long(hwnd, GWL_EXSTYLE, style | WS_EX_NOACTIVATE)
    except Exception:
        return


def _show_no_activate(widget: Any) -> None:
    """Map the window without leaving it as the foreground keyboard target."""
    if sys.platform != "win32":
        widget.deiconify()
        return
    user32 = _user32()
    foreground = user32.GetForegroundWindow()
    widget.deiconify()
    widget.update_idletasks()
    _set_no_activate(widget)
    SW_SHOWNOACTIVATE = 4
    user32.ShowWindow(_toplevel_hwnd(widget), SW_SHOWNOACTIVATE)
    if foreground:
        user32.SetForegroundWindow(foreground)


# Back-compat alias
KeyboardOverlay = AppWindow
