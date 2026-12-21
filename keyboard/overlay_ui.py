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
    key_labels,
    parse_transpose_ui,
    scale_overlay_fills,
    status_text,
)
from scale_modes import MODE_UI_CHOICES, parse_tonic, tonic_ui_choices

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
_SCROLLBAR_STYLE = "Overlay.Vertical.TScrollbar"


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


def _setup_overlay_scrollbar_style(widget: Any) -> None:
    import tkinter as tk
    import tkinter.ttk as ttk

    style = ttk.Style(widget)
    try:
        style.theme_use("clam")
    except tk.TclError:
        pass
    style.configure(
        _SCROLLBAR_STYLE,
        troughcolor=_BG,
        background=_KEY,
        bordercolor=_KEY_EDGE,
        darkcolor=_KEY,
        lightcolor=_KEY_EDGE,
        arrowcolor=_STATUS_FG,
        gripcount=0,
    )
    style.map(
        _SCROLLBAR_STYLE,
        background=[("active", _KEY_EDGE), ("pressed", _KEY_EDGE)],
        arrowcolor=[("active", _CAP), ("pressed", _CAP)],
    )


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
        _set_dark_title_bar(root)

        import tkinter.ttk as ttk

        _setup_overlay_combobox_style(root)

        controls = tk.Frame(root, bg=_BG)
        controls.pack(side="bottom", fill="x")
        row1 = tk.Frame(controls, bg=_BG)
        row1.pack(side="top", fill="x", pady=(4, 0))
        mode_labels = [label for _, label in MODE_UI_CHOICES]
        mode_id_by_label = {label: mid for mid, label in MODE_UI_CHOICES}
        mode_label_by_id = {mid: label for mid, label in MODE_UI_CHOICES}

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
        tonic_choices = tonic_ui_choices()
        tonic_var = tk.StringVar(value=tonic_choices[0])
        tonic_box = ttk.Combobox(
            row1,
            textvariable=tonic_var,
            values=list(tonic_choices),
            state="readonly",
            width=4,
        )
        tonic_box.pack(side="left", padx=4)
        _attach_overlay_combobox(tonic_box, list_rows=len(tonic_choices))
        _no_takefocus(tonic_box)
        lock_tonic_var = tk.IntVar(value=0)
        lock_tonic_btn = tk.Checkbutton(
            row1,
            text="Position lock",
            variable=lock_tonic_var,
            bg=_BG,
            fg=_STATUS_FG,
            selectcolor=_KEY,
            activebackground=_BG,
            activeforeground=_STATUS_FG,
        )
        lock_tonic_btn.pack(side="left", padx=(4, 4))
        _no_takefocus(lock_tonic_btn)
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

        def on_update_kb_rgb() -> None:
            self._controller.upload_keyboard_rgb()

        kb_rgb_btn = tk.Button(
            row1,
            text="Update KB RGB",
            command=on_update_kb_rgb,
            bg=_KEY,
            fg=_CAP,
            activebackground=_KEY_EDGE,
            activeforeground=_CAP,
            relief="solid",
            bd=1,
        )
        _no_takefocus(kb_rgb_btn)
        kb_rgb_visible = [False]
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

        from overlay_remap import remap_fill_and_edge
        from overlay_settings import SettingsWindow
        from key_remaps import parse_key_remap

        settings_win = SettingsWindow(self._controller)

        def open_settings() -> None:
            settings_win.open_or_raise(root, tab="settings")

        def open_remap() -> None:
            settings_win.open_or_raise(root, tab="remap")

        settings_btn = tk.Button(
            row1,
            text="Settings…",
            command=open_settings,
            bg=_KEY,
            fg=_CAP,
            activebackground=_KEY_EDGE,
            activeforeground=_CAP,
            relief="solid",
            bd=1,
        )
        settings_btn.pack(side="left", padx=(12, 4))
        _no_takefocus(settings_btn)

        remap_btn = tk.Button(
            row1,
            text="Remap Keys…",
            command=open_remap,
            bg=_KEY,
            fg=_CAP,
            activebackground=_KEY_EDGE,
            activeforeground=_CAP,
            relief="solid",
            bd=1,
        )
        remap_btn.pack(side="left", padx=(0, 8))
        _no_takefocus(remap_btn)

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
            try:
                self._controller.set_scale_tonic_pc(parse_tonic(name))
            except ValueError:
                pass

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

        def on_lock_tonic() -> None:
            if syncing["v"]:
                return
            self._controller.set_lock_tonic_position(bool(lock_tonic_var.get()))

        mode_box.bind("<<ComboboxSelected>>", on_mode)
        tonic_box.bind("<<ComboboxSelected>>", on_tonic)
        transpose_spin.bind("<FocusOut>", on_transpose)
        transpose_spin.bind("<Return>", on_transpose)
        transpose_spin.bind("<ButtonRelease-1>", lambda _e: root.after_idle(on_transpose))
        rgb_btn.configure(command=on_light)
        lock_tonic_btn.configure(command=on_lock_tonic)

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

        items: dict[int, tuple[int, int, int, int]] = {}
        key_boxes: dict[int, tuple[float, float, float, float]] = {}
        for key in KEYS:
            rect = canvas.create_rectangle(
                0, 0, 0, 0, fill=_KEY, outline=_KEY_EDGE, width=1
            )
            cap = canvas.create_text(0, 0, text=key.cap, fill=_CAP)
            action = canvas.create_text(0, 0, text="", fill=_ACTION, justify="center")
            sub = canvas.create_text(0, 0, text="", fill=_ACTION, justify="center")
            items[key.vk] = (rect, cap, action, sub)

        shown = False
        signature: object = None
        last_topmost: list[bool | None] = [None]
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
            act_size = max(7, int(scale * 0.22))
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
                rect, cap_id, act_id, sub_id = items[key.vk]
                key_boxes[key.vk] = (x0, y0, x1, y1)
                canvas.coords(rect, x0, y0, x1, y1)
                canvas.coords(cap_id, (x0 + x1) / 2, y0 + (y1 - y0) * 0.30)
                canvas.coords(act_id, (x0 + x1) / 2, y0 + (y1 - y0) * 0.70)
                canvas.coords(sub_id, (x0 + x1) / 2, y0 + (y1 - y0) * 0.82)
                if update_fonts:
                    canvas.itemconfig(cap_id, font=cap_font)
                    canvas.itemconfig(act_id, font=act_font)
                    canvas.itemconfig(sub_id, font=("Segoe UI", max(5, int(act_size * 0.72))))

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

        for widget in (root, canvas, controls, row1, status):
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

        closing = [False]
        after_id: list[str | None] = [None]
        last_flats: list[bool | None] = [None]

        def on_close() -> None:
            closing[0] = True
            if after_id[0] is not None:
                try:
                    root.after_cancel(after_id[0])
                except Exception:
                    pass
                after_id[0] = None
            settings_win.close()
            if self._on_quit is not None:
                self._on_quit()
            root.quit()

        root.protocol("WM_DELETE_WINDOW", on_close)

        def tick() -> None:
            nonlocal signature
            if closing[0]:
                return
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
                    tonic_choices = tonic_ui_choices(snap.settings_sharps_as_flats)
                    if last_flats[0] != snap.settings_sharps_as_flats:
                        last_flats[0] = snap.settings_sharps_as_flats
                        tonic_box.configure(values=list(tonic_choices))
                    want_tonic = tonic_choices[snap.scale_tonic_pc % 12]
                    if tonic_var.get() != want_tonic:
                        tonic_var.set(want_tonic)
                    want_tr = str(int(snap.transpose))
                    if transpose_var.get() != want_tr:
                        transpose_var.set(want_tr)
                    want_light = 1 if snap.scale_light_enabled else 0
                    if int(light_var.get()) != want_light:
                        light_var.set(want_light)
                    want_lock = 1 if snap.lock_tonic_position else 0
                    if int(lock_tonic_var.get()) != want_lock:
                        lock_tonic_var.set(want_lock)
                    want_kb_rgb = bool(snap.keyboard_rgb_supported)
                    if kb_rgb_visible[0] != want_kb_rgb:
                        kb_rgb_visible[0] = want_kb_rgb
                        if want_kb_rgb:
                            kb_rgb_btn.pack(side="left", padx=(4, 4), after=rgb_btn)
                        else:
                            kb_rgb_btn.pack_forget()
                    want_topmost = bool(snap.settings_overlay_always_on_top)
                    if last_topmost[0] != want_topmost:
                        last_topmost[0] = want_topmost
                        root.attributes("-topmost", want_topmost)
                finally:
                    syncing["v"] = False
                if settings_win.is_open():
                    settings_win.sync_from_snapshot(snap, armed=snap.armed)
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
                if sig != signature:
                    signature = sig
                    remaps_by_vk = {}
                    for rvk, rraw in snap.key_remaps:
                        parsed_r = parse_key_remap(rraw)
                        if parsed_r is not None:
                            remaps_by_vk[int(rvk)] = parsed_r
                    for key in KEYS:
                        cap_text, action_text = labels[key.vk]
                        rect, cap_id, act_id, sub_id = items[key.vk]
                        pressed = key.vk in snap.down_vks
                        r_obj = remaps_by_vk.get(key.vk)
                        if r_obj is not None:
                            base_fill, base_edge = remap_fill_and_edge(r_obj)
                        else:
                            base_fill, base_edge = fills.get(key.vk, _KEY), _KEY_EDGE
                        canvas.itemconfig(
                            rect,
                            fill=_DOWN if pressed else base_fill,
                            outline=_DOWN if pressed else base_edge,
                        )
                        canvas.itemconfig(
                            cap_id,
                            text=cap_text,
                            fill=_DOWN_TEXT if pressed else _CAP,
                        )
                        act_sz = layout_state["act_size"]
                        box = key_boxes.get(key.vk)
                        if "\n" in action_text:
                            line1, line2 = action_text.split("\n", 1)
                            if len(line1) > 5:
                                act_sz = max(6, int(act_sz * 0.82))
                            sub_sz = max(5, int(act_sz * 0.72))
                            if box is not None:
                                bx0, by0, bx1, by1 = box
                                cx = (bx0 + bx1) / 2
                                bh = by1 - by0
                                canvas.coords(act_id, cx, by0 + bh * 0.60)
                                canvas.coords(sub_id, cx, by0 + bh * 0.80)
                            canvas.itemconfig(
                                act_id,
                                text=line1,
                                font=("Segoe UI", act_sz),
                                fill=_DOWN_TEXT if pressed else _ACTION,
                            )
                            canvas.itemconfig(
                                sub_id,
                                text=line2,
                                font=("Segoe UI", sub_sz),
                                fill=_DOWN_TEXT if pressed else _ACTION,
                            )
                        else:
                            if len(action_text) > 5:
                                act_sz = max(6, int(act_sz * 0.78))
                            if box is not None:
                                bx0, by0, bx1, by1 = box
                                canvas.coords(act_id, (bx0 + bx1) / 2, by0 + (by1 - by0) * 0.70)
                            canvas.itemconfig(
                                act_id,
                                text=action_text,
                                font=("Segoe UI", act_sz),
                                fill=_DOWN_TEXT if pressed else _ACTION,
                            )
                            canvas.itemconfig(sub_id, text="")
                    status.config(
                        text=status_text(snap),
                        fg="#7be495" if snap.armed else "#ff7b7b",
                    )
            except tk.TclError:
                return
            except Exception as exc:  # noqa: BLE001
                try:
                    status.config(text=f"overlay: {exc}")
                except tk.TclError:
                    return
            if not closing[0]:
                try:
                    after_id[0] = root.after(_POLL_MS, tick)
                except tk.TclError:
                    pass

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


def _set_dark_title_bar(widget: Any) -> None:
    """Use dark window title bar on Windows 10/11."""
    if sys.platform != "win32":
        return
    try:
        import ctypes

        hwnd = _toplevel_hwnd(widget)
        dwmapi = ctypes.windll.dwmapi
        value = ctypes.c_int(1)
        for attr in (20, 19):
            res = dwmapi.DwmSetWindowAttribute(
                ctypes.c_void_p(hwnd),
                ctypes.c_uint(attr),
                ctypes.byref(value),
                ctypes.sizeof(value),
            )
            if res == 0:
                break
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
