"""Secondary settings Toplevel: MIDI, window, expression, layout, calibration, and key remaps."""

from __future__ import annotations

from typing import Any

from overlay_model import OverlaySnapshot
from overlay_remap import KeyRemapPanel
from settings_reset import apply_settings_reset

ROW_OCTAVE_SEMITONE_CHOICES: tuple[str, ...] = tuple(
    f"{n:+d}" for n in range(-36, 49, 12)
)


def parse_row_octave_ui(label: str) -> int:
    return int(label.strip())
from overlay_ui import (
    _BG,
    _CAP,
    _COMBO_STYLE,
    _KEY,
    _KEY_EDGE,
    _SCROLLBAR_STYLE,
    _STATUS_FG,
    _attach_overlay_combobox,
    _no_takefocus,
    _set_dark_title_bar,
    _setup_overlay_scrollbar_style,
)


class SettingsWindow:
    def __init__(self, controller: Any) -> None:
        self._controller = controller
        self._parent: Any = None
        self._top: Any = None
        self._armed_badge: Any = None
        self._armed_last: bool | None = None
        self.syncing: dict[str, bool] = {"v": False}
        self._hall_frame: Any = None
        self._hall_off_label: Any = None
        self._top_oct_var: Any = None
        self._low_oct_var: Any = None
        self._notebook: Any = None
        self._settings_tab: Any = None
        self._he_tab: Any = None
        self._remap_tab: Any = None
        self._he_features_host: Any = None
        self._he_enable_chk: Any = None
        self._remap_panel = KeyRemapPanel(controller)
        self._cal_soft_var: Any = None
        self._cal_hard_var: Any = None
        self._cal_use_var: Any = None
        self._cal_soft_spin: Any = None
        self._cal_hard_spin: Any = None
        self._cal_status: Any = None
        self._cal_finish_btn: Any = None
        self._cal_cluster_finish_btn: Any = None
        self._cal_cluster_clear_btn: Any = None
        self._cal_hist_sig: list[Any] = [None]
        self._draw_cal_histogram: Any = None
        self._set_cal_armed: Any = None
        self._cal_editing: dict[str, bool] = {"active": False}
        self._port_var: Any = None
        self._chord_ch_var: Any = None
        self._high_ch_var: Any = None
        self._dual_ch_var: Any = None
        self._mpe_var: Any = None
        self._space_both_var: Any = None
        self._actuation_var: Any = None
        self._hall_scale_max: int = 800
        self._stroke_max_var: Any = None
        self._at_enabled_var: Any = None
        self._channel_at_var: Any = None
        self._at_dz_var: Any = None
        self._at_start_var: Any = None
        self._at_end_var: Any = None
        self._chord_slide_ms_var: Any = None
        self._chord_slide_smooth_ms_var: Any = None
        self._legato_glide_grace_ms_var: Any = None
        self._legato_glide_finish_var: Any = None
        self._freeze_cc_grace_ms_var: Any = None
        self._freeze_cc_pickup_tol_var: Any = None
        self._cont_dz_var: Any = None
        self._at_dz_spin: Any = None
        self._at_start_spin: Any = None
        self._at_end_spin: Any = None
        self._chord_slide_ms_spin: Any = None
        self._chord_slide_smooth_ms_spin: Any = None
        self._legato_glide_grace_ms_spin: Any = None
        self._freeze_cc_grace_ms_spin: Any = None
        self._freeze_cc_pickup_tol_spin: Any = None
        self._cont_dz_spin: Any = None
        self._act_spin: Any = None
        self._stroke_spin: Any = None
        self._space_en_var: Any = None
        self._space_inv_var: Any = None
        self._hall_en_var: Any = None
        self._vel_mode_var: Any = None
        self._vel_base_var: Any = None
        self._vel_sd_var: Any = None
        self._vel_corr_var: Any = None
        self._vel_base_spin: Any = None
        self._vel_sd_spin: Any = None
        self._vel_corr_spin: Any = None
        self._topmost_var: Any = None
        self._start_armed_var: Any = None
        self._sharps_as_flats_var: Any = None

    def is_open(self) -> bool:
        if self._top is None:
            return False
        try:
            return bool(self._top.winfo_exists())
        except Exception:
            return False

    def open_or_raise(self, parent: Any, tab: str = "settings") -> None:
        if not self.is_open():
            self._parent = parent
            self._build(parent)
        else:
            self._top.lift()
        if self._notebook is not None:
            target = self._remap_tab if tab == "remap" else self._settings_tab
            if target is not None:
                self._notebook.select(target)
        try:
            snap = self._controller.overlay_snapshot()
            self.sync_from_snapshot(snap, armed=snap.armed)
        except Exception:
            pass

    def close(self) -> None:
        if not self.is_open():
            self._top = None
            return
        self._commit_all_pending()
        try:
            self._top.destroy()
        except Exception:
            pass
        self._top = None

    def _commit_all_pending(self) -> None:
        try:
            if self._top is not None:
                focused = self._top.focus_get()
                if focused is not None and focused.winfo_class() in ("Spinbox", "Entry", "TEntry", "TSpinbox"):
                    focused.event_generate("<FocusOut>")
        except Exception:
            pass
        try:
            self._remap_panel.commit_pending()
        except Exception:
            pass

    def _on_window_click(self, event: Any) -> None:
        if self._top is None:
            return
        try:
            focused = self._top.focus_get()
        except Exception:
            focused = None
        if focused is not None and event.widget is not focused:
            if focused.winfo_class() in ("Spinbox", "Entry", "TEntry", "TSpinbox"):
                try:
                    focused.event_generate("<FocusOut>")
                except Exception:
                    pass
                if getattr(event.widget, "winfo_class", lambda: "")() not in (
                    "Spinbox",
                    "Entry",
                    "TEntry",
                    "TSpinbox",
                ):
                    try:
                        self._top.focus_set()
                    except Exception:
                        pass

    def _build(self, parent: Any) -> None:
        import tkinter as tk
        import tkinter.ttk as ttk

        top = tk.Toplevel(parent)
        top.title("Linear QWERTY MIDI — Settings")
        top.configure(bg=_BG)
        top.geometry("920x680")
        top.minsize(720, 480)
        top.transient(parent)
        self._top = top
        top.update_idletasks()
        _set_dark_title_bar(top)
        _setup_overlay_scrollbar_style(top)

        def on_close() -> None:
            self.close()

        top.protocol("WM_DELETE_WINDOW", on_close)

        armed_bar = tk.Frame(top, bg=_BG, padx=8, pady=2)
        armed_bar.pack(fill="x")
        self._armed_badge = tk.Label(
            armed_bar,
            text="[ARMED]",
            bg=_BG,
            fg="#7be495",
            font=("Segoe UI", 9, "bold"),
            anchor="w",
        )
        self._armed_badge.pack(side="left")
        self._armed_last = None

        nb_style = ttk.Style(top)
        nb_style.configure("Overlay.TNotebook", background=_BG, borderwidth=0)
        nb_style.configure(
            "Overlay.TNotebook.Tab",
            background=_KEY,
            foreground=_CAP,
            padding=(12, 5),
        )
        nb_style.map(
            "Overlay.TNotebook.Tab",
            background=[("selected", "#2e2e2e")],
            foreground=[("selected", "#ffd166")],
        )
        notebook = ttk.Notebook(top, style="Overlay.TNotebook")
        notebook.pack(fill="both", expand=True, padx=4, pady=4)
        self._notebook = notebook
        notebook.bind("<<NotebookTabChanged>>", lambda _e: self._commit_all_pending(), add="+")
        top.bind("<Button-1>", self._on_window_click, add="+")

        settings_tab = tk.Frame(notebook, bg=_BG)
        remap_tab = tk.Frame(notebook, bg=_BG)
        self._settings_tab = settings_tab
        self._he_tab = None
        self._remap_tab = remap_tab
        notebook.add(settings_tab, text="Settings")
        notebook.add(remap_tab, text="Remap Keys")
        self._remap_panel.build_into(remap_tab)

        scroll_host = tk.Frame(settings_tab, bg=_BG)
        scroll_host.pack(fill="both", expand=True)
        scroll_canvas = tk.Canvas(
            scroll_host, bg=_BG, highlightthickness=0, bd=0
        )
        scrollbar = ttk.Scrollbar(
            scroll_host,
            orient="vertical",
            command=scroll_canvas.yview,
            style=_SCROLLBAR_STYLE,
        )
        scroll_canvas.configure(yscrollcommand=scrollbar.set)
        scrollbar.pack(side="right", fill="y")
        scroll_canvas.pack(side="left", fill="both", expand=True)

        body = tk.Frame(scroll_canvas, bg=_BG)
        body_window = scroll_canvas.create_window(
            (0, 0), window=body, anchor="nw"
        )

        def _sync_scrollregion(_event: object = None) -> None:
            try:
                bbox = scroll_canvas.bbox("all")
                if bbox is not None:
                    scroll_canvas.configure(scrollregion=bbox)
            except Exception:
                pass

        def _sync_body_width(event: Any) -> None:
            scroll_canvas.itemconfigure(body_window, width=max(1, event.width))

        def _on_mousewheel(event: Any) -> None:
            if getattr(event, "num", None) == 4:
                scroll_canvas.yview_scroll(-1, "units")
            elif getattr(event, "num", None) == 5:
                scroll_canvas.yview_scroll(1, "units")
            elif getattr(event, "delta", 0):
                step = -1 if event.delta > 0 else 1
                scroll_canvas.yview_scroll(step, "units")

        body.bind("<Configure>", _sync_scrollregion)
        scroll_canvas.bind("<Configure>", _sync_body_width)
        top.bind("<MouseWheel>", _on_mousewheel)
        top.bind("<Button-4>", _on_mousewheel)
        top.bind("<Button-5>", _on_mousewheel)
        body_pad = tk.Frame(body, bg=_BG)
        body_pad.pack(fill="both", expand=True, padx=8, pady=8)
        body_pad.bind("<Configure>", _sync_scrollregion)
        top.after_idle(_sync_scrollregion)
        top.after(50, _sync_scrollregion)
        body = body_pad

        def reset_settings(panel: str | None = None) -> None:
            apply_settings_reset(self._controller, panel)
            snap = self._controller.overlay_snapshot()
            self.sync_from_snapshot(snap, armed=snap.armed)

        tk.Button(
            body, text="Reset all settings",
            command=lambda: reset_settings(),
            bg=_KEY, fg=_CAP, activebackground=_KEY_EDGE,
        ).pack(anchor="e", pady=(0, 6))

        def add_reset_button(frame: Any, panel: str) -> None:
            tk.Button(
                frame, text="Reset", command=lambda: reset_settings(panel),
                bg=_KEY, fg=_CAP, activebackground=_KEY_EDGE,
            ).pack(anchor="e", padx=2, pady=(2, 0))

        self._build_midi_section(body, add_reset_button)
        self._build_window_section(body, add_reset_button)
        self._build_expression_section(body, top, add_reset_button)
        self._build_non_he_velocity_section(body, add_reset_button)
        self._build_he_keyboard_section(body, top, add_reset_button)
        self._build_layout_section(body, add_reset_button)

    def _build_midi_section(self, body: Any, add_reset_button: Any) -> None:
        import tkinter as tk
        import tkinter.ttk as ttk

        def midi_port_choices() -> list[str]:
            try:
                from midi_out import list_outputs

                return [name for _, name in list_outputs()]
            except Exception:
                return []

        midi_fr = tk.LabelFrame(body, text="MIDI", bg=_BG, fg=_STATUS_FG, padx=6, pady=6)
        midi_fr.pack(fill="x", pady=(0, 8))
        add_reset_button(midi_fr, "MIDI")
        port_row = tk.Frame(midi_fr, bg=_BG)
        port_row.pack(fill="x", pady=(0, 4))
        tk.Label(port_row, text="Port", bg=_BG, fg=_STATUS_FG).pack(side="left", padx=(4, 4))
        port_var = tk.StringVar(value="")
        self._port_var = port_var
        port_names = midi_port_choices()
        port_box = ttk.Combobox(
            port_row,
            textvariable=port_var,
            values=port_names,
            width=32,
            style=_COMBO_STYLE,
        )
        port_box.pack(side="left", fill="x", expand=True, padx=2)
        _no_takefocus(port_box)
        tk.Label(midi_fr, text="Port changes apply after restart.", bg=_BG, fg=_STATUS_FG).pack(
            anchor="w", padx=4
        )
        ch_row = tk.Frame(midi_fr, bg=_BG)
        ch_row.pack(fill="x", pady=(4, 0))
        tk.Label(ch_row, text="Chord channel", bg=_BG, fg=_STATUS_FG).pack(side="left", padx=(4, 2))
        chord_ch_var = tk.StringVar(value="1")
        self._chord_ch_var = chord_ch_var
        chord_spin = tk.Spinbox(
            ch_row,
            from_=1,
            to=16,
            textvariable=chord_ch_var,
            width=4,
            justify="center",
            bg=_KEY,
            fg=_CAP,
            buttonbackground=_KEY_EDGE,
            highlightthickness=0,
            bd=1,
            relief="solid",
            command=lambda: on_chord_ch(),
        )
        chord_spin.pack(side="left", padx=2)
        _no_takefocus(chord_spin)
        dual_ch_var = tk.IntVar(value=1)
        self._dual_ch_var = dual_ch_var
        dual_chk = tk.Checkbutton(
            ch_row,
            text="Dual channel",
            variable=dual_ch_var,
            bg=_BG,
            fg=_STATUS_FG,
            selectcolor=_KEY,
            activebackground=_BG,
            command=lambda: on_dual_ch(),
        )
        dual_chk.pack(side="left", padx=(10, 4))
        _no_takefocus(dual_chk)
        tk.Label(ch_row, text="Lead channel", bg=_BG, fg=_STATUS_FG).pack(side="left", padx=(8, 2))
        high_ch_var = tk.StringVar(value="2")
        self._high_ch_var = high_ch_var
        high_spin = tk.Spinbox(
            ch_row,
            from_=1,
            to=16,
            textvariable=high_ch_var,
            width=4,
            justify="center",
            bg=_KEY,
            fg=_CAP,
            buttonbackground=_KEY_EDGE,
            highlightthickness=0,
            bd=1,
            relief="solid",
            command=lambda: on_high_ch(),
        )
        high_spin.pack(side="left", padx=2)
        _no_takefocus(high_spin)
        space_both_var = tk.IntVar(value=1)
        self._space_both_var = space_both_var
        both_chk = tk.Checkbutton(
            ch_row,
            text="Space sustain on both channels",
            variable=space_both_var,
            bg=_BG,
            fg=_STATUS_FG,
            selectcolor=_KEY,
            command=lambda: on_space_both(),
        )
        both_chk.pack(side="left", padx=(10, 4))
        _no_takefocus(both_chk)
        mpe_var = tk.IntVar(value=0)
        self._mpe_var = mpe_var
        mpe_chk = tk.Checkbutton(
            ch_row,
            text="MPE (channels 2–16)",
            variable=mpe_var,
            bg=_BG,
            fg=_STATUS_FG,
            selectcolor=_KEY,
            activebackground=_BG,
            command=lambda: on_mpe(),
        )
        mpe_chk.pack(side="left", padx=(10, 4))
        _no_takefocus(mpe_chk)
        tk.Label(
            midi_fr,
            text=(
                "MIDI channels let different channels control different instruments independently, "
                "so the top and bottom rows can play two instruments simultaneously (Dual channel). "
                "MPE assigns each held note its own channel (2–16) with channel 1 as master for per-key modulation and aftertouch."
            ),
            bg=_BG,
            fg="#8a96a3",
            font=("Segoe UI", 8, "italic"),
            anchor="w",
            justify="left",
            wraplength=820,
        ).pack(fill="x", padx=4, pady=(4, 0))
        tk.Label(
            midi_fr,
            text=(
                "Warning: In Ableton Live (and other DAWs), enable MPE on this MIDI input port in "
                "Preferences -> Link, Tempo & MIDI and on your MPE-capable instrument/plugin for MPE, Chord Slide, and Legato Glide to work properly."
            ),
            bg=_BG,
            fg="#ffd166",
            font=("Segoe UI", 8, "bold"),
            anchor="w",
            justify="left",
            wraplength=820,
        ).pack(fill="x", padx=4, pady=(2, 0))

        def on_port(_event: object = None) -> None:
            if self.syncing["v"]:
                return
            self._controller.set_midi_port_name(port_var.get())

        def on_chord_ch(_event: object = None) -> None:
            if self.syncing["v"]:
                return
            try:
                self._controller.set_midi_channel(int(chord_ch_var.get()) - 1)
            except ValueError:
                pass

        def on_dual_ch() -> None:
            if self.syncing["v"]:
                return
            self._controller.set_dual_channel(bool(dual_ch_var.get()))

        def on_high_ch(_event: object = None) -> None:
            if self.syncing["v"]:
                return
            try:
                self._controller.set_channel_high_rows(int(high_ch_var.get()) - 1)
            except ValueError:
                pass

        def on_space_both() -> None:
            if self.syncing["v"]:
                return
            self._controller.set_space_sustain_both(bool(space_both_var.get()))

        def on_mpe() -> None:
            if self.syncing["v"]:
                return
            self._controller.set_mpe_enabled(bool(mpe_var.get()))

        port_box.bind("<<ComboboxSelected>>", on_port)
        port_box.bind("<FocusOut>", on_port)
        chord_spin.bind("<FocusOut>", on_chord_ch)
        chord_spin.bind("<Return>", on_chord_ch)
        high_spin.bind("<FocusOut>", on_high_ch)
        high_spin.bind("<Return>", on_high_ch)

    def _build_window_section(self, body: Any, add_reset_button: Any) -> None:
        import tkinter as tk

        win_fr = tk.LabelFrame(body, text="Window", bg=_BG, fg=_STATUS_FG, padx=6, pady=6)
        win_fr.pack(fill="x", pady=(0, 8))
        add_reset_button(win_fr, "Window")
        win_row = tk.Frame(win_fr, bg=_BG)
        win_row.pack(fill="x")
        topmost_var = tk.IntVar(value=0)
        self._topmost_var = topmost_var

        def on_topmost() -> None:
            if self.syncing["v"]:
                return
            self._controller.set_overlay_always_on_top(bool(topmost_var.get()))

        tk.Checkbutton(
            win_row,
            text="Map always on top",
            variable=topmost_var,
            command=on_topmost,
            bg=_BG,
            fg=_STATUS_FG,
            selectcolor=_KEY,
        ).pack(side="left", padx=4)
        start_armed_var = tk.IntVar(value=1)
        self._start_armed_var = start_armed_var

        def on_start_armed() -> None:
            if self.syncing["v"]:
                return
            self._controller.set_start_armed_pref(bool(start_armed_var.get()))

        tk.Checkbutton(
            win_row,
            text="Start armed on launch",
            variable=start_armed_var,
            command=on_start_armed,
            bg=_BG,
            fg=_STATUS_FG,
            selectcolor=_KEY,
        ).pack(side="left", padx=(12, 4))

        flats_var = tk.IntVar(value=0)
        self._sharps_as_flats_var = flats_var

        def on_sharps_as_flats() -> None:
            if self.syncing["v"]:
                return
            self._controller.set_sharps_as_flats(bool(flats_var.get()))

        tk.Checkbutton(
            win_row,
            text="Display sharps as flats",
            variable=flats_var,
            command=on_sharps_as_flats,
            bg=_BG,
            fg=_STATUS_FG,
            selectcolor=_KEY,
        ).pack(side="left", padx=(12, 4))

    def _build_expression_section(self, body: Any, top: Any, add_reset_button: Any) -> None:
        import tkinter as tk

        expr_fr = tk.LabelFrame(
            body, text="Expression", bg=_BG, fg=_STATUS_FG, padx=6, pady=6
        )
        expr_fr.pack(fill="x", pady=(0, 8))
        add_reset_button(expr_fr, "Expression")
        expr_row = tk.Frame(expr_fr, bg=_BG)
        expr_row.pack(fill="x")
        tk.Label(
            expr_row,
            text="Chord slide duration (milliseconds)",
            bg=_BG,
            fg=_STATUS_FG,
        ).pack(side="left", padx=(4, 4))
        chord_slide_ms_var = tk.StringVar(value="300")
        self._chord_slide_ms_var = chord_slide_ms_var

        def on_chord_slide_ms(_event: object = None) -> None:
            if self.syncing["v"]:
                return
            try:
                self._controller.set_chord_slide_ms(int(chord_slide_ms_var.get()))
            except ValueError:
                pass

        chord_slide_ms_spin = tk.Spinbox(
            expr_row,
            from_=50,
            to=2000,
            increment=25,
            textvariable=chord_slide_ms_var,
            width=5,
            justify="center",
            bg=_KEY,
            fg=_CAP,
            buttonbackground=_KEY_EDGE,
            highlightthickness=0,
            bd=1,
            relief="solid",
            command=lambda: chord_slide_ms_spin.after_idle(on_chord_slide_ms),
        )
        chord_slide_ms_spin.pack(side="left", padx=2)
        self._chord_slide_ms_spin = chord_slide_ms_spin
        _no_takefocus(chord_slide_ms_spin)
        chord_slide_ms_spin.bind("<FocusOut>", on_chord_slide_ms)
        chord_slide_ms_spin.bind("<Return>", on_chord_slide_ms)
        chord_slide_ms_spin.bind(
            "<ButtonRelease-1>", lambda _e: top.after_idle(on_chord_slide_ms)
        )
        chord_slide_ms_var.trace_add(
            "write",
            lambda *_a: self._autosave_int(chord_slide_ms_var, 50, 2000, on_chord_slide_ms),
        )
        grace_row = tk.Frame(expr_fr, bg=_BG)
        grace_row.pack(fill="x", pady=(4, 0))
        tk.Label(
            grace_row,
            text="Legato glide overlap grace (milliseconds)",
            bg=_BG,
            fg=_STATUS_FG,
        ).pack(side="left", padx=(4, 4))
        grace_ms_var = tk.StringVar(value="100")
        self._legato_glide_grace_ms_var = grace_ms_var

        def on_grace_ms(_event: object = None) -> None:
            if self.syncing["v"]:
                return
            try:
                self._controller.set_legato_glide_grace_ms(int(grace_ms_var.get()))
            except ValueError:
                pass

        grace_ms_spin = tk.Spinbox(
            grace_row,
            from_=0,
            to=500,
            increment=10,
            textvariable=grace_ms_var,
            width=5,
            justify="center",
            bg=_KEY,
            fg=_CAP,
            buttonbackground=_KEY_EDGE,
            insertbackground=_STATUS_FG,
            highlightthickness=0,
            bd=1,
            relief="solid",
            command=lambda: grace_ms_spin.after_idle(on_grace_ms),
        )
        grace_ms_spin.pack(side="left", padx=2)
        self._legato_glide_grace_ms_spin = grace_ms_spin
        _no_takefocus(grace_ms_spin)
        grace_ms_spin.bind("<FocusOut>", on_grace_ms)
        grace_ms_spin.bind("<Return>", on_grace_ms)
        grace_ms_spin.bind(
            "<ButtonRelease-1>", lambda _e: top.after_idle(on_grace_ms)
        )
        grace_ms_var.trace_add(
            "write",
            lambda *_a: self._autosave_int(grace_ms_var, 0, 500, on_grace_ms),
        )
        finish_glide_var = tk.IntVar(value=1)
        self._legato_glide_finish_var = finish_glide_var
        finish_glide_chk = tk.Checkbutton(
            grace_row,
            text="Finish legato glide on early key release",
            variable=finish_glide_var,
            bg=_BG,
            fg=_STATUS_FG,
            selectcolor=_KEY,
            activebackground=_BG,
            command=lambda: self._controller.set_legato_glide_finish_on_release(
                bool(finish_glide_var.get())
            ),
        )
        finish_glide_chk.pack(side="left", padx=(12, 4))
        _no_takefocus(finish_glide_chk)
        freeze_row = tk.Frame(expr_fr, bg=_BG)
        freeze_row.pack(fill="x", pady=(4, 0))
        tk.Label(
            freeze_row,
            text="Freeze CC grace (milliseconds)",
            bg=_BG,
            fg=_STATUS_FG,
        ).pack(side="left", padx=(4, 4))
        freeze_grace_var = tk.StringVar(value="30")
        self._freeze_cc_grace_ms_var = freeze_grace_var

        def on_freeze_grace(_event: object = None) -> None:
            if self.syncing["v"]:
                return
            try:
                self._controller.set_freeze_cc_grace_ms(int(freeze_grace_var.get()))
            except ValueError:
                pass

        freeze_grace_spin = tk.Spinbox(
            freeze_row,
            from_=0,
            to=500,
            increment=5,
            textvariable=freeze_grace_var,
            width=5,
            justify="center",
            bg=_KEY,
            fg=_CAP,
            buttonbackground=_KEY_EDGE,
            insertbackground=_STATUS_FG,
            highlightthickness=0,
            bd=1,
            relief="solid",
            command=lambda: freeze_grace_spin.after_idle(on_freeze_grace),
        )
        freeze_grace_spin.pack(side="left", padx=(2, 12))
        self._freeze_cc_grace_ms_spin = freeze_grace_spin
        _no_takefocus(freeze_grace_spin)
        freeze_grace_spin.bind("<FocusOut>", on_freeze_grace)
        freeze_grace_spin.bind("<Return>", on_freeze_grace)
        freeze_grace_spin.bind(
            "<ButtonRelease-1>", lambda _e: top.after_idle(on_freeze_grace)
        )
        freeze_grace_var.trace_add(
            "write",
            lambda *_a: self._autosave_int(freeze_grace_var, 0, 500, on_freeze_grace),
        )

        tk.Label(
            freeze_row,
            text="Freeze CC pickup tolerance (MIDI units)",
            bg=_BG,
            fg=_STATUS_FG,
        ).pack(side="left", padx=(4, 4))
        freeze_tol_var = tk.StringVar(value="5")
        self._freeze_cc_pickup_tol_var = freeze_tol_var

        def on_freeze_tol(_event: object = None) -> None:
            if self.syncing["v"]:
                return
            try:
                self._controller.set_freeze_cc_pickup_tolerance(int(freeze_tol_var.get()))
            except ValueError:
                pass

        freeze_tol_spin = tk.Spinbox(
            freeze_row,
            from_=0,
            to=30,
            increment=1,
            textvariable=freeze_tol_var,
            width=4,
            justify="center",
            bg=_KEY,
            fg=_CAP,
            buttonbackground=_KEY_EDGE,
            insertbackground=_STATUS_FG,
            highlightthickness=0,
            bd=1,
            relief="solid",
            command=lambda: freeze_tol_spin.after_idle(on_freeze_tol),
        )
        freeze_tol_spin.pack(side="left", padx=2)
        self._freeze_cc_pickup_tol_spin = freeze_tol_spin
        _no_takefocus(freeze_tol_spin)
        freeze_tol_spin.bind("<FocusOut>", on_freeze_tol)
        freeze_tol_spin.bind("<Return>", on_freeze_tol)
        freeze_tol_spin.bind(
            "<ButtonRelease-1>", lambda _e: top.after_idle(on_freeze_tol)
        )
        freeze_tol_var.trace_add(
            "write",
            lambda *_a: self._autosave_int(freeze_tol_var, 0, 30, on_freeze_tol),
        )
        tk.Label(
            expr_fr,
            text=(
                "An MPE chord slide smoothly pitch-bends every note of a sustained chord into a newly pressed chord "
                "(legato transition). On a standard keyboard, the slide completes over this duration in milliseconds. "
                "Legato glide overlap grace waits this many milliseconds before spawning a second voice so brief key overlap glides instead. "
                "Freeze CC locks active CC keys when pressed; after the grace period and releasing the key, press back within the pickup tolerance to resume."
            ),
            bg=_BG,
            fg="#8a96a3",
            font=("Segoe UI", 8, "italic"),
            anchor="w",
            justify="left",
            wraplength=820,
        ).pack(fill="x", padx=4, pady=(4, 0))

    def _autosave_int(self, var: Any, lo: int, hi: int, cb: Any) -> None:
        if self.syncing["v"]:
            return
        text = var.get().strip()
        if not text:
            return
        try:
            val = int(text)
        except ValueError:
            return
        if lo <= val <= hi:
            cb()

    def _build_he_keyboard_section(self, body: Any, top: Any, add_reset_button: Any) -> None:
        import tkinter as tk

        he_fr = tk.LabelFrame(
            body, text="Hall-Effect Keyboard", bg=_BG, fg=_STATUS_FG, padx=6, pady=6
        )
        he_fr.pack(fill="x", pady=(0, 8))

        hdr = tk.Frame(he_fr, bg=_BG)
        hdr.pack(fill="x", pady=(0, 6))
        hall_en_var = tk.IntVar(value=1)
        self._hall_en_var = hall_en_var

        def on_hall_en() -> None:
            if self.syncing["v"]:
                return
            self._controller.set_hall_enabled(bool(hall_en_var.get()))

        he_chk = tk.Checkbutton(
            hdr,
            text="Hall-Effect keyboard enabled",
            variable=hall_en_var,
            command=on_hall_en,
            bg=_BG,
            fg=_STATUS_FG,
            selectcolor=_KEY,
        )
        he_chk.pack(side="left", padx=4)
        self._he_enable_chk = he_chk

        hall_off = tk.Label(
            hdr,
            text="No Hall-Effect keyboard connected — Hall-Effect keyboard features are disabled.",
            bg=_BG,
            fg="#ffb347",
            anchor="w",
        )
        hall_off.pack(side="left", padx=(12, 4), fill="x", expand=True)
        self._hall_off_label = hall_off

        features_host = tk.Frame(he_fr, bg=_BG)
        features_host.pack(fill="x")
        self._he_features_host = features_host

        expr_fr = tk.LabelFrame(
            features_host,
            text="Hall-Effect Keyboard Expression",
            bg=_BG,
            fg=_STATUS_FG,
            padx=6,
            pady=6,
        )
        expr_fr.pack(fill="x", pady=(0, 8))
        add_reset_button(expr_fr, "Expression")
        expr_row = tk.Frame(expr_fr, bg=_BG)
        expr_row.pack(fill="x")
        at_enabled_var = tk.IntVar(value=1)
        self._at_enabled_var = at_enabled_var

        def on_at_en() -> None:
            if self.syncing["v"]:
                return
            self._controller.set_aftertouch_enabled(bool(at_enabled_var.get()))

        tk.Checkbutton(
            expr_row,
            text="Aftertouch",
            variable=at_enabled_var,
            command=on_at_en,
            bg=_BG,
            fg=_STATUS_FG,
            selectcolor=_KEY,
        ).pack(side="left", padx=4)
        channel_at_var = tk.IntVar(value=0)
        self._channel_at_var = channel_at_var

        def on_channel_at() -> None:
            if self.syncing["v"]:
                return
            self._controller.set_channel_at_enabled(bool(channel_at_var.get()))

        tk.Checkbutton(
            expr_row,
            text="Channel aftertouch",
            variable=channel_at_var,
            command=on_channel_at,
            bg=_BG,
            fg=_STATUS_FG,
            selectcolor=_KEY,
        ).pack(side="left", padx=(6, 4))
        tk.Label(expr_row, text="Aftertouch deadzone", bg=_BG, fg=_STATUS_FG).pack(
            side="left", padx=(12, 2)
        )
        at_dz_var = tk.StringVar(value="0.4")
        self._at_dz_var = at_dz_var
        at_dz_spin = tk.Spinbox(
            expr_row,
            from_=0.0,
            to=0.9,
            increment=0.05,
            textvariable=at_dz_var,
            width=5,
            format="%.2f",
            bg=_KEY,
            fg=_CAP,
            buttonbackground=_KEY_EDGE,
            highlightthickness=0,
            bd=1,
            relief="solid",
            command=lambda: at_dz_spin.after_idle(on_at_dz),
        )
        self._at_dz_spin = at_dz_spin
        at_dz_spin.pack(side="left", padx=2)
        _no_takefocus(at_dz_spin)
        space_en_var = tk.IntVar(value=1)
        self._space_en_var = space_en_var
        space_inv_var = tk.IntVar(value=0)
        self._space_inv_var = space_inv_var

        def on_at_dz(_event: object = None) -> None:
            if self.syncing["v"]:
                return
            try:
                self._controller.set_aftertouch_deadzone(float(at_dz_var.get()))
            except ValueError:
                pass

        def on_space_en() -> None:
            if self.syncing["v"]:
                return
            self._controller.set_space_pedal_enabled(bool(space_en_var.get()))

        def on_space_inv() -> None:
            if self.syncing["v"]:
                return
            self._controller.set_space_pedal_invert(bool(space_inv_var.get()))

        at_dz_spin.bind("<FocusOut>", on_at_dz)
        at_dz_spin.bind("<Return>", on_at_dz)
        at_dz_spin.bind("<ButtonRelease-1>", lambda _e: top.after_idle(on_at_dz))
        tk.Label(expr_row, text="Continuous deadzone", bg=_BG, fg=_STATUS_FG).pack(
            side="left", padx=(12, 2)
        )
        cont_dz_var = tk.StringVar(value="0.20")
        self._cont_dz_var = cont_dz_var

        def on_cont_dz(_event: object = None) -> None:
            if self.syncing["v"]:
                return
            try:
                self._controller.set_continuous_deadzone(float(cont_dz_var.get()))
            except ValueError:
                pass

        cont_dz_spin = tk.Spinbox(
            expr_row,
            from_=0.0,
            to=0.9,
            increment=0.02,
            textvariable=cont_dz_var,
            width=5,
            format="%.2f",
            bg=_KEY,
            fg=_CAP,
            buttonbackground=_KEY_EDGE,
            highlightthickness=0,
            bd=1,
            relief="solid",
            command=on_cont_dz,
        )
        cont_dz_spin.pack(side="left", padx=2)
        self._cont_dz_spin = cont_dz_spin
        _no_takefocus(cont_dz_spin)
        cont_dz_spin.bind("<FocusOut>", on_cont_dz)
        cont_dz_spin.bind("<Return>", on_cont_dz)
        cont_dz_spin.bind("<ButtonRelease-1>", lambda _e: top.after_idle(on_cont_dz))
        expr_row2 = tk.Frame(expr_fr, bg=_BG)
        expr_row2.pack(fill="x", pady=(4, 0))
        tk.Label(expr_row2, text="Aftertouch start %", bg=_BG, fg=_STATUS_FG).pack(
            side="left", padx=(4, 2)
        )
        at_start_var = tk.StringVar(value="0")
        self._at_start_var = at_start_var

        def on_at_start(_event: object = None) -> None:
            if self.syncing["v"]:
                return
            try:
                self._controller.set_aftertouch_start_pct(int(at_start_var.get()))
            except ValueError:
                pass

        at_start_spin = tk.Spinbox(
            expr_row2,
            from_=0,
            to=100,
            increment=5,
            textvariable=at_start_var,
            width=4,
            justify="center",
            bg=_KEY,
            fg=_CAP,
            buttonbackground=_KEY_EDGE,
            highlightthickness=0,
            bd=1,
            relief="solid",
            command=lambda: at_start_spin.after_idle(on_at_start),
        )
        at_start_spin.pack(side="left", padx=2)
        self._at_start_spin = at_start_spin
        _no_takefocus(at_start_spin)
        at_start_spin.bind("<FocusOut>", on_at_start)
        at_start_spin.bind("<Return>", on_at_start)
        at_start_spin.bind("<ButtonRelease-1>", lambda _e: top.after_idle(on_at_start))

        tk.Label(expr_row2, text="Aftertouch end %", bg=_BG, fg=_STATUS_FG).pack(
            side="left", padx=(12, 2)
        )
        at_end_var = tk.StringVar(value="100")
        self._at_end_var = at_end_var

        def on_at_end(_event: object = None) -> None:
            if self.syncing["v"]:
                return
            try:
                self._controller.set_aftertouch_end_pct(int(at_end_var.get()))
            except ValueError:
                pass

        at_end_spin = tk.Spinbox(
            expr_row2,
            from_=0,
            to=100,
            increment=5,
            textvariable=at_end_var,
            width=4,
            justify="center",
            bg=_KEY,
            fg=_CAP,
            buttonbackground=_KEY_EDGE,
            highlightthickness=0,
            bd=1,
            relief="solid",
            command=lambda: at_end_spin.after_idle(on_at_end),
        )
        at_end_spin.pack(side="left", padx=2)
        self._at_end_spin = at_end_spin
        _no_takefocus(at_end_spin)
        at_end_spin.bind("<FocusOut>", on_at_end)
        at_end_spin.bind("<Return>", on_at_end)

        tk.Label(
            expr_row2,
            text="Chord slide smoothing (milliseconds)",
            bg=_BG,
            fg=_STATUS_FG,
        ).pack(side="left", padx=(12, 2))
        smooth_ms_var = tk.StringVar(value="20")
        self._chord_slide_smooth_ms_var = smooth_ms_var

        def on_smooth_ms(_event: object = None) -> None:
            if self.syncing["v"]:
                return
            try:
                self._controller.set_chord_slide_smooth_ms(int(smooth_ms_var.get()))
            except ValueError:
                pass

        smooth_ms_spin = tk.Spinbox(
            expr_row2,
            from_=0,
            to=100,
            increment=5,
            textvariable=smooth_ms_var,
            width=4,
            justify="center",
            bg=_KEY,
            fg=_CAP,
            buttonbackground=_KEY_EDGE,
            highlightthickness=0,
            bd=1,
            relief="solid",
            command=lambda: smooth_ms_spin.after_idle(on_smooth_ms),
        )
        smooth_ms_spin.pack(side="left", padx=2)
        self._chord_slide_smooth_ms_spin = smooth_ms_spin
        _no_takefocus(smooth_ms_spin)
        smooth_ms_spin.bind("<FocusOut>", on_smooth_ms)
        smooth_ms_spin.bind("<Return>", on_smooth_ms)
        smooth_ms_spin.bind(
            "<ButtonRelease-1>", lambda _e: top.after_idle(on_smooth_ms)
        )
        expr_row3 = tk.Frame(expr_fr, bg=_BG)
        expr_row3.pack(fill="x", pady=(4, 0))
        tk.Checkbutton(
            expr_row3,
            text="Space half-pedal (Hall-Effect keyboard)",
            variable=space_en_var,
            command=on_space_en,
            bg=_BG,
            fg=_STATUS_FG,
            selectcolor=_KEY,
        ).pack(side="left", padx=4)
        tk.Checkbutton(
            expr_row3,
            text="Invert space pedal",
            variable=space_inv_var,
            command=on_space_inv,
            bg=_BG,
            fg=_STATUS_FG,
            selectcolor=_KEY,
        ).pack(side="left", padx=(12, 4))
        tk.Label(
            expr_fr,
            text=(
                "Aftertouch deadzone: travel fraction before held notes send pressure. "
                "Continuous deadzone: travel fraction before CC, pitch bend, or analog sustain start sending. "
                "Start/End % scales the aftertouch output range. "
                "Chord slide smoothing (milliseconds) smooths raw sensor steps during chord slides (0 = off)."
            ),
            bg=_BG,
            fg="#8a96a3",
            font=("Segoe UI", 8, "italic"),
            anchor="w",
            justify="left",
            wraplength=820,
        ).pack(fill="x", padx=4, pady=(4, 0))
        self._build_calibration_section(features_host, top, add_reset_button)

    def _build_non_he_velocity_section(self, body: Any, add_reset_button: Any) -> None:
        import tkinter as tk
        import tkinter.ttk as ttk

        vel_fr = tk.LabelFrame(
            body,
            text="Standard Keyboard Velocity (Non-Hall-Effect)",
            bg=_BG,
            fg=_STATUS_FG,
            padx=6,
            pady=6,
        )
        vel_fr.pack(fill="x", pady=(0, 8))
        add_reset_button(vel_fr, "Non-HE Velocity")

        row1 = tk.Frame(vel_fr, bg=_BG)
        row1.pack(fill="x", pady=(0, 6))
        tk.Label(row1, text="Mode", bg=_BG, fg=_STATUS_FG).pack(side="left", padx=(4, 4))
        vel_mode_var = tk.StringVar(value="humanize")
        self._vel_mode_var = vel_mode_var
        mode_box = ttk.Combobox(
            row1,
            textvariable=vel_mode_var,
            values=["humanize", "fixed"],
            state="readonly",
            width=10,
            style=_COMBO_STYLE,
        )
        mode_box.pack(side="left", padx=(0, 14))
        _no_takefocus(mode_box)

        tk.Label(row1, text="Baseline velocity", bg=_BG, fg=_STATUS_FG).pack(
            side="left", padx=(4, 4)
        )
        vel_base_var = tk.StringVar(value="80")
        self._vel_base_var = vel_base_var
        vel_base_spin = tk.Spinbox(
            row1,
            from_=1,
            to=127,
            increment=5,
            textvariable=vel_base_var,
            width=5,
            justify="center",
            bg=_KEY,
            fg=_CAP,
            buttonbackground=_KEY_EDGE,
            highlightthickness=0,
            bd=1,
            relief="solid",
        )
        vel_base_spin.pack(side="left", padx=2)
        self._vel_base_spin = vel_base_spin
        _no_takefocus(vel_base_spin)

        row2 = tk.Frame(vel_fr, bg=_BG)
        row2.pack(fill="x", pady=(0, 6))
        tk.Label(row2, text="Randomness (standard deviation)", bg=_BG, fg=_STATUS_FG).pack(
            side="left", padx=(4, 4)
        )
        vel_sd_var = tk.StringVar(value="25.0")
        self._vel_sd_var = vel_sd_var
        vel_sd_spin = tk.Spinbox(
            row2,
            from_=0.0,
            to=60.0,
            increment=1.0,
            format="%.1f",
            textvariable=vel_sd_var,
            width=6,
            justify="center",
            bg=_KEY,
            fg=_CAP,
            buttonbackground=_KEY_EDGE,
            highlightthickness=0,
            bd=1,
            relief="solid",
        )
        vel_sd_spin.pack(side="left", padx=(0, 14))
        self._vel_sd_spin = vel_sd_spin
        _no_takefocus(vel_sd_spin)

        tk.Label(row2, text="Correlation", bg=_BG, fg=_STATUS_FG).pack(
            side="left", padx=(4, 4)
        )
        vel_corr_var = tk.StringVar(value="0.65")
        self._vel_corr_var = vel_corr_var
        vel_corr_spin = tk.Spinbox(
            row2,
            from_=0.0,
            to=0.99,
            increment=0.05,
            format="%.2f",
            textvariable=vel_corr_var,
            width=6,
            justify="center",
            bg=_KEY,
            fg=_CAP,
            buttonbackground=_KEY_EDGE,
            highlightthickness=0,
            bd=1,
            relief="solid",
        )
        vel_corr_spin.pack(side="left", padx=2)
        self._vel_corr_spin = vel_corr_spin
        _no_takefocus(vel_corr_spin)

        tk.Label(
            vel_fr,
            text=(
                "Used when no Hall-Effect keyboard is connected or Hall-Effect keyboard is disabled. "
                "Humanize adds Gaussian spread (standard deviation) with note-to-note correlation."
            ),
            bg=_BG,
            fg="#8a96a3",
            font=("Segoe UI", 8, "italic"),
            anchor="w",
            justify="left",
            wraplength=820,
        ).pack(fill="x", padx=4, pady=(2, 0))

        def on_vel_change(_event: object = None) -> None:
            if self.syncing["v"]:
                return
            try:
                base = int(vel_base_var.get())
            except ValueError:
                base = None
            try:
                sd = float(vel_sd_var.get())
            except ValueError:
                sd = None
            try:
                corr = float(vel_corr_var.get())
            except ValueError:
                corr = None
            self._controller.set_non_he_velocity_settings(
                mode=vel_mode_var.get(),
                baseline=base,
                sd=sd,
                correlation=corr,
            )

        mode_box.bind("<<ComboboxSelected>>", on_vel_change)
        sp_bind_parent = vel_fr
        for sp in (vel_base_spin, vel_sd_spin, vel_corr_spin):
            sp.configure(command=lambda w=sp: w.after_idle(on_vel_change))
            sp.bind("<FocusOut>", on_vel_change)
            sp.bind("<Return>", on_vel_change)
            sp.bind("<ButtonRelease-1>", lambda _e: sp_bind_parent.after_idle(on_vel_change))

    @staticmethod
    def _set_widget_tree_enabled(widget: Any, enabled: bool) -> None:
        state = "normal" if enabled else "disabled"
        for child in widget.winfo_children():
            try:
                cls = child.winfo_class()
                if cls in ("Spinbox", "Entry"):
                    child.configure(
                        state=state,
                        disabledbackground="#1b1b1b",
                        disabledforeground="#6e6e6e",
                    )
                elif cls in ("Button", "Checkbutton", "Label"):
                    child.configure(state=state, disabledforeground="#6e6e6e")
                elif cls in ("Scale", "TCombobox"):
                    child.configure(
                        state="readonly" if (enabled and cls == "TCombobox") else state
                    )
            except Exception:
                pass
            SettingsWindow._set_widget_tree_enabled(child, enabled)

    def _build_layout_section(self, body: Any, add_reset_button: Any) -> None:
        import tkinter as tk
        import tkinter.ttk as ttk

        layout_fr = tk.LabelFrame(
            body, text="Layout", bg=_BG, fg=_STATUS_FG, padx=6, pady=6
        )
        layout_fr.pack(fill="x", pady=(0, 8))
        add_reset_button(layout_fr, "Layout")
        layout_row = tk.Frame(layout_fr, bg=_BG)
        layout_row.pack(fill="x")
        tk.Label(layout_row, text="Top rows octave", bg=_BG, fg=_STATUS_FG).pack(
            side="left", padx=(4, 4)
        )
        top_oct_var = tk.StringVar(value="+0")
        self._top_oct_var = top_oct_var
        top_oct_box = ttk.Combobox(
            layout_row,
            textvariable=top_oct_var,
            values=list(ROW_OCTAVE_SEMITONE_CHOICES),
            state="readonly",
            width=4,
            style=_COMBO_STYLE,
        )
        top_oct_box.pack(side="left", padx=2)
        _attach_overlay_combobox(top_oct_box, list_rows=len(ROW_OCTAVE_SEMITONE_CHOICES))
        _no_takefocus(top_oct_box)
        tk.Label(layout_row, text="Bottom rows octave", bg=_BG, fg=_STATUS_FG).pack(
            side="left", padx=(12, 4)
        )
        low_oct_var = tk.StringVar(value="+0")
        self._low_oct_var = low_oct_var
        low_oct_box = ttk.Combobox(
            layout_row,
            textvariable=low_oct_var,
            values=list(ROW_OCTAVE_SEMITONE_CHOICES),
            state="readonly",
            width=4,
            style=_COMBO_STYLE,
        )
        low_oct_box.pack(side="left", padx=2)
        _attach_overlay_combobox(low_oct_box, list_rows=len(ROW_OCTAVE_SEMITONE_CHOICES))
        _no_takefocus(low_oct_box)

        def on_top_oct(_event: object = None) -> None:
            if self.syncing["v"]:
                return
            try:
                self._controller.set_high_row_octave_offset(
                    parse_row_octave_ui(top_oct_var.get())
                )
            except ValueError:
                pass

        def on_low_oct(_event: object = None) -> None:
            if self.syncing["v"]:
                return
            try:
                self._controller.set_lower_row_octave_offset(
                    parse_row_octave_ui(low_oct_var.get())
                )
            except ValueError:
                pass

        top_oct_box.bind("<<ComboboxSelected>>", on_top_oct)
        low_oct_box.bind("<<ComboboxSelected>>", on_low_oct)
        tk.Label(
            layout_fr,
            text=(
                "Shifts the base pitch of the top two rows or bottom two rows independently "
                "(12 semitones = 1 octave)."
            ),
            bg=_BG,
            fg="#8a96a3",
            font=("Segoe UI", 8, "italic"),
            anchor="w",
            justify="left",
        ).pack(fill="x", padx=4, pady=(4, 0))

    def _build_calibration_section(self, body: Any, top: Any, add_reset_button: Any) -> None:
        import tkinter as tk

        hall_fr = tk.LabelFrame(
            body, text="Strike Velocity (Hall-Effect Keyboard)", bg=_BG, fg=_STATUS_FG, padx=6, pady=6
        )
        hall_fr.pack(fill="x", pady=(0, 8))
        self._hall_frame = hall_fr
        add_reset_button(hall_fr, "Strike velocity")

        tune_row = tk.Frame(hall_fr, bg=_BG)
        tune_row.pack(fill="x", pady=(0, 6))
        tk.Label(tune_row, text="Actuation %", bg=_BG, fg=_STATUS_FG).pack(
            side="left", padx=(4, 2)
        )
        actuation_var = tk.StringVar(value="19")
        self._actuation_var = actuation_var
        act_spin = tk.Spinbox(
            tune_row,
            from_=0,
            to=95,
            increment=1,
            textvariable=actuation_var,
            width=4,
            justify="center",
            bg=_KEY,
            fg=_CAP,
            buttonbackground=_KEY_EDGE,
            highlightthickness=0,
            bd=1,
            relief="solid",
        )
        act_spin.pack(side="left", padx=2)
        self._act_spin = act_spin
        _no_takefocus(act_spin)
        tk.Label(tune_row, text="Max strike duration (milliseconds)", bg=_BG, fg=_STATUS_FG).pack(
            side="left", padx=(12, 2)
        )
        stroke_max_var = tk.StringVar(value="200")
        self._stroke_max_var = stroke_max_var
        stroke_spin = tk.Spinbox(
            tune_row,
            from_=20,
            to=400,
            textvariable=stroke_max_var,
            width=5,
            justify="center",
            bg=_KEY,
            fg=_CAP,
            buttonbackground=_KEY_EDGE,
            highlightthickness=0,
            bd=1,
            relief="solid",
        )
        stroke_spin.pack(side="left", padx=2)
        self._stroke_spin = stroke_spin
        _no_takefocus(stroke_spin)

        def on_actuation(_event: object = None) -> None:
            if self.syncing["v"]:
                return
            try:
                pct = max(0.0, min(95.0, float(actuation_var.get())))
                raw = max(20, int(round(pct / 100.0 * max(1, self._hall_scale_max))))
                self._controller.set_hall_actuation_raw(raw)
            except ValueError:
                pass

        def on_stroke_max(_event: object = None) -> None:
            if self.syncing["v"]:
                return
            try:
                self._controller.set_stroke_max_ms(float(stroke_max_var.get()))
            except ValueError:
                pass

        act_spin.configure(command=lambda: act_spin.after_idle(on_actuation))
        stroke_spin.configure(command=lambda: stroke_spin.after_idle(on_stroke_max))
        act_spin.bind("<FocusOut>", on_actuation)
        act_spin.bind("<Return>", on_actuation)
        act_spin.bind("<ButtonRelease-1>", lambda _e: act_spin.after_idle(on_actuation))
        stroke_spin.bind("<FocusOut>", on_stroke_max)
        stroke_spin.bind("<Return>", on_stroke_max)
        stroke_spin.bind("<ButtonRelease-1>", lambda _e: stroke_spin.after_idle(on_stroke_max))

        cal_row = tk.Frame(hall_fr, bg=_BG)
        cal_row.pack(fill="x", pady=(0, 4))
        cal_soft_var = tk.StringVar(value="45")
        cal_hard_var = tk.StringVar(value="108")
        cal_use_var = tk.IntVar(value=0)
        self._cal_soft_var = cal_soft_var
        self._cal_hard_var = cal_hard_var
        self._cal_use_var = cal_use_var

        tk.Label(cal_row, text="Vel soft", bg=_BG, fg=_STATUS_FG).pack(
            side="left", padx=(4, 2)
        )
        cal_soft_spin = tk.Spinbox(
            cal_row,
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
        self._cal_soft_spin = cal_soft_spin
        tk.Label(cal_row, text="hard", bg=_BG, fg=_STATUS_FG).pack(
            side="left", padx=(6, 2)
        )
        cal_hard_spin = tk.Spinbox(
            cal_row,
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
        self._cal_hard_spin = cal_hard_spin
        cal_use_chk = tk.Checkbutton(
            cal_row,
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
            if self.syncing["v"]:
                return
            self._controller.request_strike_calibration_capture(which)

        for label, which in (("Cap soft", "soft"), ("Cap hard", "hard")):
            btn = tk.Button(
                cal_row,
                text=label,
                command=lambda w=which: on_capture(w),
                bg=_KEY,
                fg=_CAP,
                activebackground=_KEY_EDGE,
                activeforeground=_CAP,
                relief="solid",
                bd=1,
            )
            btn.pack(side="left", padx=2)
            _no_takefocus(btn)

        cal_status = tk.Label(cal_row, text="", bg=_BG, fg=_STATUS_FG, anchor="w")
        cal_status.pack(side="left", fill="x", expand=True, padx=(8, 4))
        self._cal_status = cal_status

        sweep_row = tk.Frame(hall_fr, bg=_BG)
        sweep_row.pack(fill="x", pady=(4, 2))
        cal_bins_var = tk.StringVar(value="7")
        tk.Label(sweep_row, text="Knots", bg=_BG, fg=_STATUS_FG).pack(
            side="left", padx=(4, 2)
        )
        cal_bins_spin = tk.Spinbox(
            sweep_row,
            from_=5,
            to=15,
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

        def sweep_n_bins() -> int:
            try:
                return max(5, min(15, int(cal_bins_var.get())))
            except ValueError:
                return 7

        def on_sweep_start() -> None:
            if self.syncing["v"]:
                return
            self._controller.start_strike_calibration_sweep(n_bins=sweep_n_bins())

        def on_sweep_finish() -> None:
            if self.syncing["v"]:
                return
            self._controller.finish_strike_calibration_sweep()

        cal_finish_btn = tk.Button(
            sweep_row,
            text="Finish sweep",
            state="disabled",
            command=on_sweep_finish,
            bg=_KEY,
            fg=_CAP,
            activebackground=_KEY_EDGE,
            activeforeground=_CAP,
            relief="solid",
            bd=1,
        )
        self._cal_finish_btn = cal_finish_btn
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
        cal_sweep_btn.pack(side="left", padx=(8, 2))
        _no_takefocus(cal_sweep_btn)
        cal_finish_btn.pack(side="left", padx=2)
        _no_takefocus(cal_finish_btn)

        for label, direction in (("Lighter", "lighter"), ("Stronger", "stronger")):
            btn = tk.Button(
                sweep_row,
                text=label,
                command=lambda d=direction: (
                    None
                    if self.syncing["v"]
                    else self._controller.bias_strike_calibration(d)
                ),
                bg=_KEY,
                fg=_CAP,
                activebackground=_KEY_EDGE,
                activeforeground=_CAP,
                relief="solid",
                bd=1,
            )
            btn.pack(side="left", padx=(6 if direction == "lighter" else 2, 2))
            _no_takefocus(btn)

        cluster_row = tk.Frame(hall_fr, bg=_BG)
        cluster_row.pack(fill="x", pady=(2, 2))
        tk.Label(cluster_row, text="Repeats:", bg=_BG, fg=_STATUS_FG).pack(
            side="left", padx=(4, 4)
        )
        cal_cluster_start_btn = tk.Button(
            cluster_row,
            text="Cluster start",
            command=lambda: (
                None
                if self.syncing["v"]
                else self._controller.start_strike_calibration_cluster()
            ),
            bg=_KEY,
            fg=_CAP,
            activebackground=_KEY_EDGE,
            activeforeground=_CAP,
            relief="solid",
            bd=1,
        )
        cal_cluster_start_btn.pack(side="left", padx=2)
        _no_takefocus(cal_cluster_start_btn)

        cal_cluster_finish_btn = tk.Button(
            cluster_row,
            text="Finish cluster",
            state="disabled",
            command=lambda: (
                None
                if self.syncing["v"]
                else self._controller.finish_strike_calibration_cluster()
            ),
            bg=_KEY,
            fg=_CAP,
            activebackground=_KEY_EDGE,
            activeforeground=_CAP,
            relief="solid",
            bd=1,
        )
        self._cal_cluster_finish_btn = cal_cluster_finish_btn
        cal_cluster_finish_btn.pack(side="left", padx=2)
        _no_takefocus(cal_cluster_finish_btn)

        cal_cluster_clear_btn = tk.Button(
            cluster_row,
            text="Clear clusters",
            state="disabled",
            command=lambda: (
                None
                if self.syncing["v"]
                else self._controller.clear_strike_calibration_clusters()
            ),
            bg=_KEY,
            fg=_CAP,
            activebackground=_KEY_EDGE,
            activeforeground=_CAP,
            relief="solid",
            bd=1,
        )
        self._cal_cluster_clear_btn = cal_cluster_clear_btn
        cal_cluster_clear_btn.pack(side="left", padx=2)
        _no_takefocus(cal_cluster_clear_btn)

        hist_w, hist_h = 400, 120
        cal_hist = tk.Canvas(
            hall_fr,
            width=hist_w,
            height=hist_h,
            bg=_KEY,
            highlightthickness=1,
            highlightbackground=_KEY_EDGE,
            cursor="crosshair",
        )
        cal_hist.pack(fill="x", pady=(4, 0))

        cal_graph_state: dict[str, Any] = {
            "samples": (),
            "knots": [],
            "clusters": (),
            "lo": 0.0,
            "span": 1.0,
            "drag_idx": None,
        }

        def _sig_to_px(sig_x: float, lo: float, span: float) -> float:
            tx = max(0.0, min(1.0, (float(sig_x) - lo) / span))
            return 8.0 + tx * (hist_w - 16.0)

        def _px_to_sig(px: float, lo: float, span: float) -> float:
            tx = max(0.0, min(1.0, (float(px) - 8.0) / max(1.0, hist_w - 16.0)))
            return lo + tx * span

        def _midi_to_py(midi_y: int) -> float:
            ty = max(0.0, min(1.0, float(midi_y) / 127.0))
            return (hist_h - 8.0) - ty * (hist_h - 16.0)

        def _py_to_midi(py: float) -> int:
            ty = max(0.0, min(1.0, ((hist_h - 8.0) - float(py)) / max(1.0, hist_h - 16.0)))
            return max(1, min(127, int(round(ty * 127.0))))

        def draw_cal_histogram(
            samples: tuple[float, ...],
            knots: tuple[tuple[float, int], ...] = (),
            clusters: tuple[tuple[float, float], ...] = (),
        ) -> None:
            cal_hist.delete("all")
            cal_graph_state["samples"] = samples
            cal_graph_state["knots"] = [list(k) for k in knots]
            cal_graph_state["clusters"] = clusters
            if not samples and len(knots) < 2:
                cal_hist.create_text(
                    hist_w // 2,
                    hist_h // 2,
                    text="(sweep histogram + draggable curve)",
                    fill=_STATUS_FG,
                )
                return
            all_x = list(samples) + [k[0] for k in knots]
            for med, spr in clusters:
                all_x.extend((max(0.0, med - spr), med + spr))
            lo = min(all_x)
            hi = max(all_x)
            span = hi - lo
            if span < 1e-6:
                span = 1.0
            cal_graph_state["lo"] = lo
            cal_graph_state["span"] = span

            for med, spr in clusters:
                x0 = _sig_to_px(max(0.0, med - spr), lo, span)
                x1 = _sig_to_px(med + spr, lo, span)
                cal_hist.create_rectangle(
                    x0, 4, max(x0 + 2, x1), hist_h - 4, fill="#243240", outline=""
                )
                xm = _sig_to_px(med, lo, span)
                cal_hist.create_line(
                    xm, 4, xm, hist_h - 4, fill="#4b6b88", dash=(2, 2)
                )

            if samples:
                nb = 16
                counts = [0] * nb
                for s in samples:
                    t = (float(s) - lo) / span
                    t = max(0.0, min(1.0, t))
                    idx = min(nb - 1, int(t * nb))
                    counts[idx] += 1
                max_c = max(counts) or 1
                bar_w = (hist_w - 16.0) / nb
                for i, c in enumerate(counts):
                    if c <= 0:
                        continue
                    h = max(2, int((c / max_c) * (hist_h - 18)))
                    x0 = 8.0 + i * bar_w + 1
                    x1 = 8.0 + (i + 1) * bar_w - 1
                    y1 = hist_h - 8.0
                    y0 = y1 - h
                    cal_hist.create_rectangle(x0, y0, x1, y1, fill=_KEY_EDGE, outline="")

            if len(knots) >= 2:
                pts: list[float] = []
                for sig_x, midi_y in knots:
                    pts.extend((_sig_to_px(sig_x, lo, span), _midi_to_py(midi_y)))
                cal_hist.create_line(*pts, fill=_CAP, width=2)
                for idx in range(0, len(pts), 2):
                    px, py = pts[idx], pts[idx + 1]
                    r = 4.5 if cal_graph_state["drag_idx"] == idx // 2 else 3.5
                    cal_hist.create_oval(
                        px - r, py - r, px + r, py + r, fill=_CAP, outline=_BG
                    )

        def _hit_knot(event: Any) -> int | None:
            knots = cal_graph_state["knots"]
            if len(knots) < 2:
                return None
            lo = cal_graph_state["lo"]
            span = cal_graph_state["span"]
            best_i: int | None = None
            best_d2 = 12.0 * 12.0
            for i, (sx, my) in enumerate(knots):
                kx = _sig_to_px(sx, lo, span)
                ky = _midi_to_py(my)
                d2 = (event.x - kx) ** 2 + (event.y - ky) ** 2
                if d2 <= best_d2:
                    best_d2 = d2
                    best_i = i
            return best_i

        def on_hist_press(event: Any) -> None:
            if self.syncing["v"]:
                return
            cal_graph_state["drag_idx"] = _hit_knot(event)

        def on_hist_drag(event: Any) -> None:
            idx = cal_graph_state["drag_idx"]
            knots = cal_graph_state["knots"]
            if idx is None or not (0 <= idx < len(knots)):
                return
            lo = cal_graph_state["lo"]
            span = cal_graph_state["span"]
            new_m = _py_to_midi(event.y)
            lo_m = knots[idx - 1][1] if idx > 0 else 1
            hi_m = knots[idx + 1][1] if idx + 1 < len(knots) else 127
            new_m = max(lo_m, min(hi_m, new_m))
            new_s = float(knots[idx][0])
            if 0 < idx < len(knots) - 1:
                cand_s = _px_to_sig(event.x, lo, span)
                new_s = max(
                    float(knots[idx - 1][0]) + 1e-2,
                    min(float(knots[idx + 1][0]) - 1e-2, cand_s),
                )
            knots[idx] = [new_s, new_m]
            draw_cal_histogram(
                cal_graph_state["samples"],
                tuple((float(s), int(m)) for s, m in knots),
                cal_graph_state["clusters"],
            )

        def on_hist_release(_event: Any) -> None:
            idx = cal_graph_state["drag_idx"]
            cal_graph_state["drag_idx"] = None
            if idx is None or self.syncing["v"]:
                return
            knots = cal_graph_state["knots"]
            if len(knots) >= 2:
                self._controller.set_strike_calibration_knots(
                    [(float(s), int(m)) for s, m in knots]
                )

        def on_hist_double_click(event: Any) -> None:
            if self.syncing["v"]:
                return
            knots = cal_graph_state["knots"]
            if len(knots) < 2 or _hit_knot(event) is not None:
                return
            lo = cal_graph_state["lo"]
            span = cal_graph_state["span"]
            new_s = _px_to_sig(event.x, lo, span)
            new_m = _py_to_midi(event.y)
            merged = sorted(
                [(float(s), int(m)) for s, m in knots] + [(new_s, new_m)],
                key=lambda p: p[0],
            )
            self._controller.set_strike_calibration_knots(merged)

        def on_hist_right_click(event: Any) -> None:
            if self.syncing["v"]:
                return
            knots = cal_graph_state["knots"]
            idx = _hit_knot(event)
            if idx is None or len(knots) <= 2 or idx in (0, len(knots) - 1):
                return
            trimmed = [
                (float(s), int(m)) for i, (s, m) in enumerate(knots) if i != idx
            ]
            self._controller.set_strike_calibration_knots(trimmed)

        cal_hist.bind("<Button-1>", on_hist_press)
        cal_hist.bind("<B1-Motion>", on_hist_drag)
        cal_hist.bind("<ButtonRelease-1>", on_hist_release)
        cal_hist.bind("<Double-Button-1>", on_hist_double_click)
        cal_hist.bind("<Button-3>", on_hist_right_click)

        self._draw_cal_histogram = draw_cal_histogram

        cal_armed_gate = {"armed": False}

        def blur_cal_spin_focus() -> None:
            self._cal_editing["active"] = False
            try:
                top.focus_set()
            except Exception:
                pass

        def set_cal_armed(armed: bool) -> None:
            if cal_armed_gate["armed"] == armed:
                return
            cal_armed_gate["armed"] = armed
            if armed:
                top.after_idle(blur_cal_spin_focus)

        self._set_cal_armed = set_cal_armed

        def on_cal_midi(_event: object = None) -> None:
            if self.syncing["v"]:
                return
            try:
                soft = int(cal_soft_var.get())
                hard = int(cal_hard_var.get())
            except ValueError:
                return
            self._controller.set_strike_calibration_midi(midi_soft=soft, midi_hard=hard)

        def on_cal_use() -> None:
            if self.syncing["v"]:
                return
            self._controller.set_strike_calibration_enabled(bool(cal_use_var.get()))

        def on_cal_key(event: object) -> str | None:
            if cal_armed_gate["armed"]:
                return "break"
            if getattr(event, "keysym", "") == "Escape":
                self._cal_editing["active"] = False
                on_cal_midi()
                blur_cal_spin_focus()
                return "break"
            return None

        def on_cal_focus_in(_event: object = None) -> str | None:
            if cal_armed_gate["armed"]:
                top.after_idle(blur_cal_spin_focus)
                return "break"
            self._cal_editing["active"] = True
            return None

        def on_cal_focus_out(_event: object = None) -> None:
            if cal_armed_gate["armed"]:
                return
            self._cal_editing["active"] = False
            on_cal_midi()

        for spin in (cal_soft_spin, cal_hard_spin):
            spin.bind("<FocusIn>", on_cal_focus_in)
            spin.bind("<FocusOut>", on_cal_focus_out)
            spin.bind("<KeyPress>", on_cal_key, add="+")
            spin.bind("<Return>", on_cal_midi)
            spin.bind("<ButtonRelease-1>", lambda _e: top.after_idle(on_cal_midi))
        cal_use_chk.configure(command=on_cal_use)

    def sync_from_snapshot(self, snap: OverlaySnapshot, *, armed: bool) -> None:
        if not self.is_open():
            return
        if self._armed_last != bool(armed):
            self._armed_last = bool(armed)
            if self._top is not None:
                self._top.title(
                    "Linear QWERTY MIDI — Settings  [ARMED]"
                    if armed
                    else "Linear QWERTY MIDI — Settings  [DISARMED]"
                )
            if self._armed_badge is not None:
                self._armed_badge.configure(
                    text="[ARMED]  (Ctrl+Shift+A to disarm)"
                    if armed
                    else "[DISARMED]  (Ctrl+Shift+A to arm)",
                    fg="#7be495" if armed else "#ff7b7b",
                )
        he_active = bool(snap.hall_velocity and snap.hall_hardware_ready)
        if self._hall_off_label is not None:
            if not snap.hall_hardware_ready:
                self._hall_off_label.configure(
                    text="No Hall-Effect keyboard connected — Hall-Effect keyboard features are disabled.",
                    fg="#ffb347",
                )
            elif not snap.hall_velocity:
                self._hall_off_label.configure(
                    text="Hall-Effect keyboard disabled — check 'Hall-Effect keyboard enabled' to use analog features.",
                    fg="#ffb347",
                )
            else:
                self._hall_off_label.configure(
                    text="Hall-Effect keyboard connected and active.",
                    fg="#7be495",
                )
        if self._he_enable_chk is not None:
            self._he_enable_chk.configure(
                state="normal" if snap.hall_hardware_ready else "disabled",
                disabledforeground="#6e6e6e",
            )
        if self._he_features_host is not None:
            self._set_widget_tree_enabled(self._he_features_host, he_active)

        try:
            focused = self._top.focus_get()
        except Exception:
            focused = None

        self.syncing["v"] = True
        try:
            want_top = f"{int(snap.high_row_octave_offset):+d}"
            if (
                self._top_oct_var is not None
                and want_top in ROW_OCTAVE_SEMITONE_CHOICES
                and self._top_oct_var.get() != want_top
            ):
                self._top_oct_var.set(want_top)
            want_low = f"{int(snap.lower_row_octave_offset):+d}"
            if (
                self._low_oct_var is not None
                and want_low in ROW_OCTAVE_SEMITONE_CHOICES
                and self._low_oct_var.get() != want_low
            ):
                self._low_oct_var.set(want_low)

            if self._port_var is not None and snap.settings_midi_port:
                if self._port_var.get() != snap.settings_midi_port:
                    self._port_var.set(snap.settings_midi_port)
            if self._chord_ch_var is not None:
                want_ch = str(int(snap.settings_midi_channel) + 1)
                if self._chord_ch_var.get() != want_ch:
                    self._chord_ch_var.set(want_ch)
            if self._high_ch_var is not None:
                want_hi = str(int(snap.settings_channel_high_rows) + 1)
                if self._high_ch_var.get() != want_hi:
                    self._high_ch_var.set(want_hi)
            if self._dual_ch_var is not None:
                want_dual = 1 if snap.settings_dual_channel else 0
                if int(self._dual_ch_var.get()) != want_dual:
                    self._dual_ch_var.set(want_dual)
            if self._space_both_var is not None:
                want_both = 1 if snap.settings_space_sustain_both else 0
                if int(self._space_both_var.get()) != want_both:
                    self._space_both_var.set(want_both)
            if self._mpe_var is not None:
                want_mpe = 1 if snap.settings_mpe else 0
                if int(self._mpe_var.get()) != want_mpe:
                    self._mpe_var.set(want_mpe)
            if self._topmost_var is not None:
                want_topmost = 1 if snap.settings_overlay_always_on_top else 0
                if int(self._topmost_var.get()) != want_topmost:
                    self._topmost_var.set(want_topmost)
            if self._start_armed_var is not None:
                want_sa = 1 if snap.settings_start_armed else 0
                if int(self._start_armed_var.get()) != want_sa:
                    self._start_armed_var.set(want_sa)
            if self._sharps_as_flats_var is not None:
                want_flats = 1 if snap.settings_sharps_as_flats else 0
                if int(self._sharps_as_flats_var.get()) != want_flats:
                    self._sharps_as_flats_var.set(want_flats)
            if self._at_enabled_var is not None:
                want_at = 1 if snap.settings_aftertouch_enabled else 0
                if int(self._at_enabled_var.get()) != want_at:
                    self._at_enabled_var.set(want_at)
            if self._channel_at_var is not None:
                want_cat = 1 if snap.settings_channel_at else 0
                if int(self._channel_at_var.get()) != want_cat:
                    self._channel_at_var.set(want_cat)
            if self._at_dz_var is not None and focused is not self._at_dz_spin:
                want_dz = f"{snap.settings_aftertouch_deadzone:.2f}"
                if self._at_dz_var.get() != want_dz:
                    self._at_dz_var.set(want_dz)
            if self._at_start_var is not None and focused is not self._at_start_spin:
                want_as = str(int(snap.settings_aftertouch_start_pct))
                if self._at_start_var.get() != want_as:
                    self._at_start_var.set(want_as)
            if self._at_end_var is not None and focused is not self._at_end_spin:
                want_ae = str(int(snap.settings_aftertouch_end_pct))
                if self._at_end_var.get() != want_ae:
                    self._at_end_var.set(want_ae)
            if (
                self._chord_slide_ms_var is not None
                and focused is not self._chord_slide_ms_spin
            ):
                want_cs = str(int(snap.settings_chord_slide_ms))
                if self._chord_slide_ms_var.get() != want_cs:
                    self._chord_slide_ms_var.set(want_cs)
            if (
                self._chord_slide_smooth_ms_var is not None
                and focused is not self._chord_slide_smooth_ms_spin
            ):
                want_sm = str(int(snap.settings_chord_slide_smooth_ms))
                if self._chord_slide_smooth_ms_var.get() != want_sm:
                    self._chord_slide_smooth_ms_var.set(want_sm)
            if (
                self._legato_glide_grace_ms_var is not None
                and focused is not self._legato_glide_grace_ms_spin
            ):
                want_gg = str(int(snap.settings_legato_glide_grace_ms))
                if self._legato_glide_grace_ms_var.get() != want_gg:
                    self._legato_glide_grace_ms_var.set(want_gg)
            if self._legato_glide_finish_var is not None:
                want_gf = 1 if snap.settings_legato_glide_finish_on_release else 0
                if int(self._legato_glide_finish_var.get()) != want_gf:
                    self._legato_glide_finish_var.set(want_gf)
            if (
                self._freeze_cc_grace_ms_var is not None
                and focused is not self._freeze_cc_grace_ms_spin
            ):
                want_fg = str(int(snap.settings_freeze_cc_grace_ms))
                if self._freeze_cc_grace_ms_var.get() != want_fg:
                    self._freeze_cc_grace_ms_var.set(want_fg)
            if (
                self._freeze_cc_pickup_tol_var is not None
                and focused is not self._freeze_cc_pickup_tol_spin
            ):
                want_ft = str(int(snap.settings_freeze_cc_pickup_tolerance))
                if self._freeze_cc_pickup_tol_var.get() != want_ft:
                    self._freeze_cc_pickup_tol_var.set(want_ft)
            if self._cont_dz_var is not None and focused is not self._cont_dz_spin:
                want_cdz = f"{snap.continuous_deadzone:.2f}"
                if self._cont_dz_var.get() != want_cdz:
                    self._cont_dz_var.set(want_cdz)
            if self._space_en_var is not None:
                want_sp = 1 if snap.settings_space_pedal_enabled else 0
                if int(self._space_en_var.get()) != want_sp:
                    self._space_en_var.set(want_sp)
            if self._space_inv_var is not None:
                want_inv = 1 if snap.settings_space_pedal_invert else 0
                if int(self._space_inv_var.get()) != want_inv:
                    self._space_inv_var.set(want_inv)
            if self._hall_en_var is not None:
                want_he = 1 if snap.hall_velocity else 0
                if int(self._hall_en_var.get()) != want_he:
                    self._hall_en_var.set(want_he)
            if self._vel_mode_var is not None:
                if self._vel_mode_var.get() != snap.settings_vel_mode:
                    self._vel_mode_var.set(snap.settings_vel_mode)
            if self._vel_base_var is not None and focused is not self._vel_base_spin:
                want_vb = str(int(snap.settings_vel_baseline))
                if self._vel_base_var.get() != want_vb:
                    self._vel_base_var.set(want_vb)
            if self._vel_sd_var is not None and focused is not self._vel_sd_spin:
                want_vsd = f"{snap.settings_vel_sd:.1f}"
                if self._vel_sd_var.get() != want_vsd:
                    self._vel_sd_var.set(want_vsd)
            if self._vel_corr_var is not None and focused is not self._vel_corr_spin:
                want_vc = f"{snap.settings_vel_correlation:.2f}"
                if self._vel_corr_var.get() != want_vc:
                    self._vel_corr_var.set(want_vc)
            self._hall_scale_max = max(1, int(snap.settings_hall_scale_max))
            if self._actuation_var is not None and focused is not self._act_spin:
                pct = int(round(100.0 * int(snap.settings_actuation_raw) / self._hall_scale_max))
                want_act = str(max(0, min(95, pct)))
                if self._actuation_var.get() != want_act:
                    self._actuation_var.set(want_act)
            if self._stroke_max_var is not None and focused is not self._stroke_spin:
                want_st = str(int(snap.settings_stroke_max_ms))
                if self._stroke_max_var.get() != want_st:
                    self._stroke_max_var.set(want_st)

            if snap.hall_velocity and self._set_cal_armed is not None:
                self._set_cal_armed(armed)
                if not self._cal_editing["active"]:
                    want_soft = str(int(snap.strike_cal_midi_soft))
                    want_hard = str(int(snap.strike_cal_midi_hard))
                    if (
                        self._cal_soft_var is not None
                        and self._cal_soft_var.get() != want_soft
                    ):
                        self._cal_soft_var.set(want_soft)
                    if (
                        self._cal_hard_var is not None
                        and self._cal_hard_var.get() != want_hard
                    ):
                        self._cal_hard_var.set(want_hard)
                if self._cal_use_var is not None:
                    want_use = 1 if snap.strike_cal_enabled else 0
                    if int(self._cal_use_var.get()) != want_use:
                        self._cal_use_var.set(want_use)
                sig_bits = []
                if snap.strike_cal_signal_soft > 0 or snap.strike_cal_hint:
                    sig_bits.append(f"soft@{snap.strike_cal_signal_soft:.1f}")
                if snap.strike_cal_signal_hard > snap.strike_cal_signal_soft:
                    sig_bits.append(f"hard@{snap.strike_cal_signal_hard:.1f}")
                hint = snap.strike_cal_hint or (
                    " · ".join(sig_bits) if sig_bits else ""
                )
                if self._cal_status is not None and self._cal_status.cget("text") != hint:
                    self._cal_status.config(text=hint)
                min_s = int(snap.strike_cal_sweep_min_samples)
                n_sweep = len(snap.strike_cal_sweep_samples)
                finish_state = (
                    "normal"
                    if snap.strike_cal_sweep_active and n_sweep >= min_s
                    else "disabled"
                )
                if (
                    self._cal_finish_btn is not None
                    and str(self._cal_finish_btn.cget("state")) != finish_state
                ):
                    self._cal_finish_btn.config(state=finish_state)
                cl_finish_state = (
                    "normal"
                    if snap.strike_cal_cluster_active
                    and int(snap.strike_cal_cluster_samples) >= 3
                    else "disabled"
                )
                if (
                    self._cal_cluster_finish_btn is not None
                    and str(self._cal_cluster_finish_btn.cget("state"))
                    != cl_finish_state
                ):
                    self._cal_cluster_finish_btn.config(state=cl_finish_state)
                cl_clear_state = (
                    "normal" if int(snap.strike_cal_cluster_count) > 0 else "disabled"
                )
                if (
                    self._cal_cluster_clear_btn is not None
                    and str(self._cal_cluster_clear_btn.cget("state")) != cl_clear_state
                ):
                    self._cal_cluster_clear_btn.config(state=cl_clear_state)
                hist_sig = snap.strike_cal_sweep_samples
                knot_sig = snap.strike_cal_knots
                cluster_sig = snap.strike_cal_clusters
                if (
                    self._draw_cal_histogram is not None
                    and (hist_sig, knot_sig, cluster_sig) != self._cal_hist_sig[0]
                ):
                    self._cal_hist_sig[0] = (hist_sig, knot_sig, cluster_sig)
                    self._draw_cal_histogram(hist_sig, knot_sig, cluster_sig)
        finally:
            self.syncing["v"] = False
        self._remap_panel.sync_from_snapshot(snap)
