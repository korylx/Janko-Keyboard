"""Win32 message loop, MIDI hooks, and cooperative shutdown (background thread in GUI mode)."""

from __future__ import annotations

import atexit
import ctypes
import gc
import sys
import threading
from ctypes import wintypes
from pathlib import Path
from typing import Any, Callable

from attackshark_analog import from_config as hall_reader_from_config
from hook import KeyboardController
from midi_out import MidiOut, list_outputs
from raw_mouse import RawMouseListener, list_keyboards

PM_REMOVE = 0x0001
WM_QUIT = 0x0012
QS_ALLINPUT = 0x04FF
INFINITE = 0xFFFFFFFF
HIGH_PRIORITY_CLASS = 0x00000080
THREAD_PRIORITY_HIGHEST = 2
CTRL_C_EVENT = 0
CTRL_BREAK_EVENT = 1
CTRL_CLOSE_EVENT = 2
CTRL_LOGOFF_EVENT = 5
CTRL_SHUTDOWN_EVENT = 6


def assign_keyboard_channels(
    count: int,
    channel: int,
    high: int,
    dual: bool,
) -> tuple[list[tuple[int, int]], list[int]]:
    slots: list[tuple[int, int]] = []
    extra: list[int] = []
    step = 2 if dual else 1
    for i in range(count):
        chord = (channel + i * step) % 16
        lead = (high + i * step) % 16 if dual else high
        slots.append((chord, lead))
        extra.append(chord)
        if dual:
            extra.append(lead)
    return slots, extra


def log_startup_banner(
    cfg: dict,
    midi: MidiOut,
    *,
    dual_channel: bool,
    channel_high_rows: int,
    kb_devices: list[tuple[int, str]],
    per_keyboard: bool,
    channel_slots: list[tuple[int, int]],
    channel: int,
    mouse_wheel_pitch: bool,
    wheel_cc_arg: int | None,
    emit: Callable[[str], None],
) -> None:
    layout = str(cfg.get("layout", "column"))
    musescore = layout.strip().lower() == "musescore"
    root_note = int(cfg.get("root_note", 48))
    root_key = (
        "`" if layout.strip().lower() in ("extended_janko", "true_janko_extended") else "1"
    )
    emit("MIDI outputs:")
    for index, name in list_outputs():
        emit(f"  {index}: {name}")
    if dual_channel:
        emit(
            f"Opened {cfg['port']!r} (device {midi.device_id}), "
            f"chords ch {midi.channel + 1}, lead ch {channel_high_rows + 1}"
        )
    else:
        emit(f"Opened {cfg['port']!r} (device {midi.device_id}), channel {midi.channel + 1}")
    emit("")
    emit("Linear QWERTY MIDI — essential controls")
    start_armed = bool(cfg.get("start_armed", True))
    emit(
        "  Ctrl+Shift+A      Arm / disarm "
        f"(starts {'ON' if start_armed else 'OFF'})"
    )
    emit(f"  Layout        {layout!r}  root_note={root_note} (MIDI for {root_key})")
    if musescore:
        emit(
            "  MuseScore     Space = sustain; F1/F2 hold top 8ve below/above; "
            "F3/F4 tap top oct; F5/F6 tap bottom oct"
        )
    else:
        emit(
            "  Space         Sustain (CC 64) — or hall travel → CC 64 when space_pedal enabled"
        )
        emit("  Left Alt        Top rows −1 oct (unchanged)")
        emit("  Left Ctrl       Top rows −2 oct (unchanged)")
        emit("  Right Alt       Velocity delta when HE is off")
        emit("  Right Ctrl      Hold bottom rows +1 oct (no depth zones)")
        if bool((cfg.get("hall_effect") or {}).get("enabled", False)):
            emit("  F11 / F12       Hall pitch bend down / up")
        emit(
            "  Arrows        Hold Left = bottom +2 oct; up/down = octave per keyboard "
            "(no Right transpose)"
        )
        emit("                Transpose control; F9/F10 = transpose −1/+1 semitone")
        emit("                Win+1 = transpose mode (default); Win+2 = hall-rate CC on arrows")
        if bool(cfg.get("scale_fun_keys", layout.strip().lower() == "extended_janko")):
            emit(
                "  Scale fun     Esc–F6 = keys 1–7 one 8ve down (1→Esc … 7→F6); RGB follows layout"
            )
            emit(
                "                Alt+F1 sticky −8ve on top row; F7/F8 top oct tap; F9/F10 bottom oct"
            )
            emit("                PgUp/PgDn fixed bend; F11/F12 CC; Del CC (see config)")
        else:
            emit(
                "  Top rows: hold F1 8ve below / F2 8ve above; Alt+F1 = sticky −8ve always, F1 to exit"
            )
            emit("                LCtrl/LAlt −2/−1; F3/F4 tap ±1 oct")
            emit(
                "  Bottom rows: hold RCtrl +1 oct or Left arrow +2 oct; tap F5/F6 ±1 oct (stack)"
            )
        emit("  Fn lock if F-keys control brightness/volume.")
        if bool((cfg.get("hall_effect") or {}).get("enabled", False)):
            if bool(cfg.get("scale_fun_keys", layout.strip().lower() == "extended_janko")):
                emit("  Transpose     Map controls (F7–F12 remapped when scale_fun_keys)")
            else:
                emit("  Velocity      Tap F7–F8 for sticky presets (F9/F10 transpose; F11/F12 bend)")
        else:
            emit("  Velocity      Tap F7–F12 for sticky presets (see config velocity.presets)")
        if dual_channel:
            emit(
                f"  Dual channel  number+Q → ch {midi.channel + 1}, "
                f"A–Z letters → ch {channel_high_rows + 1} (not Tab/Caps/Shift notes)"
            )
        emit("  Mouse         Side buttons = row sustain (low / high); swap 4/5 in config if reversed")
        if mouse_wheel_pitch:
            emit("  Wheel         Pitch bend (snaps to center); middle-click latches bend")
        elif wheel_cc_arg is not None:
            emit(f"  Wheel         CC {wheel_cc_arg} (not pitch bend; see mouse_wheel_pitch in config)")
        else:
            emit("  Wheel         disabled (mouse_wheel_cc null)")
    emit("  Scroll Lock   Show / hide keyboard map")
    emit("  Close window  Quit application")
    emit("")
    if per_keyboard:
        if not channel_slots:
            emit(
                "different_midi_channels_per_keyboard is true but Windows lists "
                f"{len(kb_devices)} keyboard device(s); sharing channel {channel + 1}."
            )
        else:
            if dual_channel:
                daw_chs = ", ".join(f"{ch + 1}/{high + 1}" for ch, high in channel_slots)
            else:
                daw_chs = ", ".join(str(ch + 1) for ch, _high in channel_slots)
            emit(f"Per-keyboard MIDI: {len(kb_devices)} devices → ch {daw_chs}")
            emit(
                "Keys are NOT swallowed. Focus another window, not Ableton, "
                "or A/S/etc. will still hit the DAW."
            )
    elif len(kb_devices) > 1:
        emit(
            f"Windows lists {len(kb_devices)} keyboard devices; they share MIDI "
            f"channel {channel + 1}. Set different_midi_channels_per_keyboard true "
            "to split channels (keys will type into the focused window)."
        )


class MidiRuntime:
    """Owns hooks, raw input, hall reader, and the 1 ms hall poll message loop."""

    def __init__(
        self,
        cfg: dict,
        *,
        on_status: Callable[[str], None],
        use_console_ctrl_handler: bool = False,
        gui_raw_keyboard: bool = False,
    ) -> None:
        self._cfg = cfg
        self._on_status = on_status
        self._use_console_ctrl_handler = use_console_ctrl_handler
        self._gui_raw_keyboard = bool(gui_raw_keyboard)
        self._thread: threading.Thread | None = None
        self._ready = threading.Event()
        self._stopped = threading.Event()
        self._shutdown_lock = threading.Lock()
        self._did_shutdown = False
        self.controller: KeyboardController | None = None
        self._mouse: RawMouseListener | None = None
        self._hall_reader: Any = None
        self._scale_worker: Any = None
        self._midi: MidiOut | None = None
        self._runtime_tid: int | None = None
        self._pending_shutdown_reason = "unknown"
        self._ctrl_handler: Any = None
        self._winmm: Any = None
        self._user32: Any = None
        self._kernel32: Any = None
        self._bootstrap_error: BaseException | None = None

    @property
    def stopped(self) -> bool:
        return self._stopped.is_set()

    def start(self) -> None:
        if self._thread is not None:
            raise RuntimeError("MidiRuntime already started")
        self._thread = threading.Thread(
            target=self._thread_main,
            name="midi-runtime",
            daemon=False,
        )
        self._thread.start()
        self._ready.wait()
        if self._bootstrap_error is not None:
            raise self._bootstrap_error

    def join(self, timeout: float | None = None) -> None:
        thread = self._thread
        if thread is not None and thread.is_alive():
            thread.join(timeout=timeout)

    def request_stop(self) -> None:
        tid = self._runtime_tid
        if tid is not None and self._user32 is not None:
            self._user32.PostThreadMessageW(tid, WM_QUIT, 0, 0)

    def request_shutdown(self, reason: str = "unknown") -> None:
        """Safe from any thread; cleanup runs on the runtime thread."""
        with self._shutdown_lock:
            if self._did_shutdown:
                return
            self._pending_shutdown_reason = reason
        self.request_stop()

    def shutdown(self, reason: str = "unknown") -> None:
        """Run on the runtime thread only (``run_blocking`` / message loop thread)."""
        with self._shutdown_lock:
            if self._did_shutdown:
                return
            self._did_shutdown = True
        if self._kernel32 is not None and self._ctrl_handler is not None:
            self._kernel32.SetConsoleCtrlHandler(self._ctrl_handler, False)
        if self._winmm is not None:
            self._winmm.timeEndPeriod(1)
        if self._scale_worker is not None:
            self._scale_worker.stop()
            self._scale_worker = None
        if self._mouse is not None:
            self._mouse.close()
            self._mouse = None
        if self.controller is not None:
            self.controller.uninstall()
        if self._hall_reader is not None:
            self._hall_reader.stop()
            self._hall_reader = None
        if self._midi is not None:
            self._midi.close()
            self._midi = None
        gc.enable()
        self._stopped.set()

    def run_blocking(self) -> None:
        """Run bootstrap and message loop on the current thread (``--console`` mode)."""
        try:
            self._run_loop()
        except BaseException as exc:
            self._bootstrap_error = exc
            self._ready.set()
            raise
        if self._bootstrap_error is not None:
            raise self._bootstrap_error

    def _thread_main(self) -> None:
        try:
            self._run_loop()
        except BaseException as exc:
            self._bootstrap_error = exc
            self._ready.set()
            raise

    def _run_loop(self) -> None:
        if sys.platform != "win32":
            raise RuntimeError("MidiRuntime requires Windows")

        user32 = ctypes.WinDLL("user32")
        kernel32 = ctypes.WinDLL("kernel32")
        winmm = ctypes.WinDLL("winmm")
        self._user32 = user32
        self._kernel32 = kernel32
        self._winmm = winmm

        kernel32.SetPriorityClass.argtypes = [wintypes.HANDLE, wintypes.DWORD]
        kernel32.SetPriorityClass.restype = wintypes.BOOL
        kernel32.GetCurrentProcess.restype = wintypes.HANDLE
        kernel32.GetCurrentThread.restype = wintypes.HANDLE
        kernel32.GetCurrentThreadId.restype = wintypes.DWORD
        kernel32.SetThreadPriority.argtypes = [wintypes.HANDLE, ctypes.c_int]
        kernel32.SetThreadPriority.restype = wintypes.BOOL
        kernel32.SetConsoleCtrlHandler.argtypes = [ctypes.c_void_p, wintypes.BOOL]
        kernel32.SetConsoleCtrlHandler.restype = wintypes.BOOL
        winmm.timeBeginPeriod.argtypes = [wintypes.UINT]
        winmm.timeBeginPeriod.restype = wintypes.UINT
        winmm.timeEndPeriod.argtypes = [wintypes.UINT]
        winmm.timeEndPeriod.restype = wintypes.UINT
        user32.MsgWaitForMultipleObjects.argtypes = [
            wintypes.DWORD,
            ctypes.c_void_p,
            wintypes.BOOL,
            wintypes.DWORD,
            wintypes.DWORD,
        ]
        user32.MsgWaitForMultipleObjects.restype = wintypes.DWORD
        user32.PostThreadMessageW.argtypes = [
            wintypes.DWORD,
            wintypes.UINT,
            wintypes.WPARAM,
            wintypes.LPARAM,
        ]

        class POINT(ctypes.Structure):
            _fields_ = [("x", wintypes.LONG), ("y", wintypes.LONG)]

        class MSG(ctypes.Structure):
            _fields_ = [
                ("hwnd", wintypes.HWND),
                ("message", wintypes.UINT),
                ("wParam", wintypes.WPARAM),
                ("lParam", wintypes.LPARAM),
                ("time", wintypes.DWORD),
                ("pt", POINT),
            ]

        user32.PeekMessageW.argtypes = [
            ctypes.POINTER(MSG),
            wintypes.HWND,
            wintypes.UINT,
            wintypes.UINT,
            wintypes.UINT,
        ]
        user32.PeekMessageW.restype = wintypes.BOOL
        user32.DispatchMessageW.argtypes = [ctypes.POINTER(MSG)]

        kernel32.SetPriorityClass(kernel32.GetCurrentProcess(), HIGH_PRIORITY_CLASS)
        kernel32.SetThreadPriority(kernel32.GetCurrentThread(), THREAD_PRIORITY_HIGHEST)
        winmm.timeBeginPeriod(1)
        gc.disable()

        cfg = self._cfg
        emit = self._on_status
        cc_y_raw = cfg.get("mouse_cc_y", 11)
        cc_y = None if cc_y_raw in (None, "null") else int(cc_y_raw)
        mouse_pitch_bend = bool(cfg.get("mouse_pitch_bend", True))
        mouse_wheel_pitch = bool(cfg.get("mouse_wheel_pitch", False))
        wheel_cc = cfg.get("mouse_wheel_cc", 1)
        wheel_cc_arg = None if wheel_cc in (None, "null") else int(wheel_cc)

        channel = int(cfg.get("channel", 0))
        dual_channel = bool(cfg.get("dual_channel", False))
        channel_high_rows = int(cfg.get("channel_high_rows", 1))
        space_sustain_both = bool(cfg.get("space_sustain_both", True))
        kb_devices = list_keyboards()
        per_keyboard = bool(cfg.get("different_midi_channels_per_keyboard", False))
        channel_slots: list[tuple[int, int]] = []
        extra: list[int] = [channel_high_rows] if dual_channel else []
        if per_keyboard and len(kb_devices) >= 2:
            channel_slots, extra = assign_keyboard_channels(
                len(kb_devices), channel, channel_high_rows, dual_channel
            )

        midi = MidiOut(cfg["port"], channel, extra_channels=extra or None)
        self._midi = midi
        log_startup_banner(
            cfg,
            midi,
            dual_channel=dual_channel,
            channel_high_rows=channel_high_rows,
            kb_devices=kb_devices,
            per_keyboard=per_keyboard,
            channel_slots=channel_slots,
            channel=channel,
            mouse_wheel_pitch=mouse_wheel_pitch,
            wheel_cc_arg=wheel_cc_arg,
            emit=emit,
        )

        debug = bool(cfg.get("debug", False))
        if debug:
            emit("debug=true: printing every note-key down/up. Ghosted keys never show a down.")
            emit("")

        layout = str(cfg.get("layout", "column"))
        musescore = layout.strip().lower() == "musescore"
        hall_cfg = cfg.get("hall_effect") or {}
        overlay_cfg = cfg.get("overlay") if isinstance(cfg.get("overlay"), dict) else {}
        scale_light_cfg = (
            cfg.get("scale_light") if isinstance(cfg.get("scale_light"), dict) else {}
        )

        hall_reader = hall_reader_from_config(hall_cfg)
        self._hall_reader = hall_reader
        if hall_reader is not None:
            if hall_reader.start():
                emit(
                    f"Hall-effect reader OK (board {hall_reader.identity}, "
                    f"VID {hall_reader.vid:04x} PID {hall_reader.pid:04x}, "
                    f"input={hall_reader.input_backend})"
                )
            else:
                emit(f"Hall-effect reader failed: {hall_reader.error}")
                hall_reader.stop()
                self._hall_reader = None
                hall_reader = None

        controller = KeyboardController(
            midi=midi,
            root_note=int(cfg.get("root_note", 46)),
            velocities=cfg.get("velocity", {}),
            on_status=emit,
            debug=debug,
            layout=layout,
            mouse_cc_y=cc_y,
            mouse_pitch_bend=mouse_pitch_bend,
            mouse_sensitivity=float(cfg.get("mouse_sensitivity", 0.4)),
            mouse_pitch_sensitivity=float(cfg.get("mouse_pitch_sensitivity", 24.0)),
            mouse_wheel_cc=wheel_cc_arg,
            mouse_wheel_sensitivity=float(cfg.get("mouse_wheel_sensitivity", 8.0)),
            mouse_wheel_pitch=bool(cfg.get("mouse_wheel_pitch", False)),
            mouse_wheel_pitch_sensitivity=float(
                cfg.get("mouse_wheel_pitch_sensitivity", 512.0)
            ),
            mouse_wheel_pitch_snap_ms=int(cfg.get("mouse_wheel_pitch_snap_ms", 120)),
            mouse_xbutton_low_rows=int(cfg.get("mouse_xbutton_low_rows", 5)),
            mouse_xbutton_high_rows=int(cfg.get("mouse_xbutton_high_rows", 4)),
            dual_channel=dual_channel,
            channel_high_rows=channel_high_rows,
            space_sustain_both=space_sustain_both,
            channel_slots=channel_slots,
            hall_analog=hall_reader,
            hall_effect=hall_cfg,
            aftertouch=cfg.get("aftertouch"),
            del_cc=cfg.get("del_cc"),
            pgup_pitch=cfg.get("pgup_pitch"),
            pgdn_pitch=cfg.get("pgdn_pitch"),
            f11_cc=cfg.get("f11_cc"),
            f12_cc=cfg.get("f12_cc"),
            scale_fun_keys=cfg.get("scale_fun_keys"),
            nav_keys=cfg.get("nav_keys"),
            space_pedal=cfg.get("space_pedal"),
            lctrl_cc=cfg.get("lctrl_cc"),
            lctrl_pitch=cfg.get("lctrl_pitch"),
            rctrl_pitch=cfg.get("rctrl_pitch") or cfg.get("fn_pitch"),
            win_pitch=cfg.get("win_pitch"),
            f11_pitch=cfg.get("f11_pitch"),
            f12_pitch=cfg.get("f12_pitch"),
            octave_zones=cfg.get("octave_zones"),
            arrow_cc=cfg.get("arrow_cc"),
            overlay_visible=bool(overlay_cfg.get("enabled", False)),
            arm_chord_vk=cfg.get("arm_chord_vk", "a"),
            start_armed=bool(cfg.get("start_armed", True)),
            bottom_rows_semitones=int(cfg.get("bottom_rows_semitones", 2)),
            scale_light=scale_light_cfg,
            gui_raw_keyboard=self._gui_raw_keyboard,
        )
        self.controller = controller

        from scale_light_worker import ScaleLightWorker, scale_light_from_config

        if hall_reader is not None and bool(hall_cfg.get("enabled")):
            sl_full = scale_light_from_config(scale_light_cfg)
            scale_worker = ScaleLightWorker(hall_reader, controller, sl_full)
            self._scale_worker = scale_worker
            controller.bind_scale_light_worker(scale_worker)
            scale_worker.start()

        controller.install()
        if not musescore:
            mouse = RawMouseListener(
                controller.on_mouse_delta,
                controller.on_mouse_wheel,
                on_key=controller.on_raw_key,
            )
            self._mouse = mouse
            controller.set_raw_input(mouse)

        self._runtime_tid = kernel32.GetCurrentThreadId()
        self._ready.set()

        HandlerRoutine = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.DWORD)

        def _on_console_ctrl(ctrl_type: int) -> bool:
            if ctrl_type in (
                CTRL_C_EVENT,
                CTRL_BREAK_EVENT,
                CTRL_CLOSE_EVENT,
                CTRL_LOGOFF_EVENT,
                CTRL_SHUTDOWN_EVENT,
            ):
                reason = f"console_ctrl_{ctrl_type}"
                self.request_shutdown(reason=reason)
                if ctrl_type in (CTRL_C_EVENT, CTRL_BREAK_EVENT):
                    user32.PostThreadMessageW(self._runtime_tid, WM_QUIT, 0, 0)
                    return True
                # Close/logoff/shutdown kill the process soon after this returns.
                self.shutdown(reason=reason)
                return False
            return False

        if self._use_console_ctrl_handler:
            self._ctrl_handler = HandlerRoutine(_on_console_ctrl)
            kernel32.SetConsoleCtrlHandler(self._ctrl_handler, True)
            atexit.register(lambda: self.request_shutdown(reason="atexit"))

        msg = MSG()
        try:
            while True:
                with self._shutdown_lock:
                    if self._did_shutdown:
                        break
                wait_ms = controller.message_loop_wait_ms()
                timeout = INFINITE if wait_ms is None else wait_ms
                user32.MsgWaitForMultipleObjects(0, None, False, timeout, QS_ALLINPUT)
                while user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, PM_REMOVE):
                    if msg.message == WM_QUIT:
                        with self._shutdown_lock:
                            reason = self._pending_shutdown_reason
                        self.shutdown(reason=reason)
                        return
                    user32.DispatchMessageW(ctypes.byref(msg))
                controller.poll_wheel_snap()
                controller.poll_hall()
        finally:
            with self._shutdown_lock:
                pending = not self._did_shutdown
                reason = self._pending_shutdown_reason
            if pending:
                self.shutdown(reason=reason)


def app_base_dir() -> Path:
    """Directory for user data (config beside the exe when frozen)."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


def _bundled_config_candidates() -> list[Path]:
    out: list[Path] = []
    if getattr(sys, "frozen", False):
        meipass = getattr(sys, "_MEIPASS", None)
        if meipass:
            out.append(Path(meipass) / "config.json")
        base = app_base_dir()
        out.append(base / "_internal" / "config.json")
    dev = Path(__file__).resolve().parent / "config.json"
    out.append(dev)
    seen: set[Path] = set()
    unique: list[Path] = []
    for p in out:
        key = p.resolve()
        if key in seen:
            continue
        seen.add(key)
        unique.append(p)
    return unique


def resolve_config_path() -> Path:
    """``config.json`` next to the exe (editable); seed from PyInstaller bundle on first run."""
    import shutil

    beside = app_base_dir() / "config.json"
    if beside.is_file():
        return beside
    for bundled in _bundled_config_candidates():
        if not bundled.is_file():
            continue
        try:
            shutil.copy2(bundled, beside)
            return beside
        except OSError:
            return bundled
    return beside