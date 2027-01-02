"""Win32 message loop, MIDI hooks, and cooperative shutdown (background thread in GUI mode)."""

from __future__ import annotations

import atexit
import ctypes
import gc
import sys
import threading
import time
from ctypes import wintypes
from pathlib import Path
from typing import Any, Callable

from attackshark_analog import from_config as hall_reader_from_config
from hook import KeyboardController
from midi_out import MidiOut
from raw_mouse import RawMouseListener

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


def log_startup_banner(
    cfg: dict,
    midi: MidiOut,
    *,
    dual_channel: bool,
    channel_high_rows: int,
    channel: int,
    emit: Callable[[str], None],
) -> None:
    layout = str(cfg.get("layout", "extended_janko"))
    true_janko = bool(cfg.get("true_janko", False))
    root_note = int(cfg.get("root_note", 48))
    root_key = "`" if layout.strip().lower() == "extended_janko" else "1"
    if dual_channel:
        emit(
            f"Opened {cfg['port']!r} (device {midi.device_id}), "
            f"top rows ch {midi.channel + 1}, bottom rows ch {channel_high_rows + 1}"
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
    tj = " true_janko" if true_janko else ""
    emit(f"  Layout        {layout!r}{tj}  root_note={root_note} (MIDI for {root_key})")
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
            f"  Dual channel  top rows → ch {midi.channel + 1}, "
            f"bottom rows → ch {channel_high_rows + 1}"
        )
    emit("  Ctrl+Shift+M  Show / hide keyboard map")
    emit("  Close window  Quit application")
    emit("")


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
            if not self._ready.is_set():
                self._bootstrap_error = exc
            self._ready.set()
            raise
        if self._bootstrap_error is not None:
            raise self._bootstrap_error

    def _thread_main(self) -> None:
        try:
            self._run_loop()
        except BaseException as exc:
            if not self._ready.is_set():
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

        channel = int(cfg.get("channel", 0))
        mpe = bool(cfg.get("mpe", False))
        dual_channel = bool(cfg.get("dual_channel", False)) and not mpe
        channel_high_rows = int(cfg.get("channel_high_rows", 1))
        extra: list[int] = [channel_high_rows] if dual_channel else []

        from midi_out import canonical_port_name

        cfg["port"] = canonical_port_name(cfg.get("port"))
        midi = MidiOut(cfg["port"], channel, extra_channels=extra or None)
        self._midi = midi
        log_startup_banner(
            cfg,
            midi,
            dual_channel=dual_channel,
            channel_high_rows=channel_high_rows,
            channel=channel,
            emit=emit,
        )

        debug = bool(cfg.get("debug", False))
        if debug:
            emit("debug=true: printing every note-key down/up. Ghosted keys never show a down.")
            emit("")

        layout = str(cfg.get("layout", "extended_janko"))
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
            true_janko=bool(cfg.get("true_janko", False)),
            dual_channel=dual_channel,
            channel_high_rows=channel_high_rows,
            mpe=mpe,
            chord_slide_ms=int(cfg.get("chord_slide_ms", 300)),
            chord_slide_smooth_ms=int(cfg.get("chord_slide_smooth_ms", 20)),
            legato_glide_grace_ms=int(cfg.get("legato_glide_grace_ms", 100)),
            legato_glide_finish_on_release=bool(
                cfg.get("legato_glide_finish_on_release", True)
            ),
            freeze_cc_grace_ms=int(cfg.get("freeze_cc_grace_ms", 30)),
            freeze_cc_pickup_tolerance=int(cfg.get("freeze_cc_pickup_tolerance", 5)),
            strum_fast_ms=int(cfg.get("strum_fast_ms", 10)),
            strum_slow_ms=int(cfg.get("strum_slow_ms", 85)),
            strum_auto_fret_grace_ms=int(
                cfg.get("strum_auto_fret_grace_ms", 100)
            ),
            strum_silent_fret=bool(cfg.get("strum_silent_fret", False)),
            mpe_pb_range=float(cfg.get("mpe_pb_range", 48.0)),
            hall_analog=hall_reader,
            hall_effect=hall_cfg,
            aftertouch=cfg.get("aftertouch"),
            scale_fun_keys=cfg.get("scale_fun_keys"),
            space_pedal=cfg.get("space_pedal"),
            overlay_visible=bool(overlay_cfg.get("enabled", False)),
            arm_chord_vk=cfg.get("arm_chord_vk", "a"),
            start_armed=bool(cfg.get("start_armed", True)),
            bottom_rows_semitones=int(cfg.get("bottom_rows_semitones", 2)),
            transpose=int(cfg.get("transpose", 0)),
            scale_light=scale_light_cfg,
            gui_raw_keyboard=self._gui_raw_keyboard,
            key_remaps=cfg.get("key_remaps"),
        )
        self.controller = controller
        self._cfg = cfg
        controller.bind_config_storage(cfg, resolve_config_path())
        first_launch = not bool(cfg.get("first_run_initialized", True))
        if first_launch:
            from settings_reset import apply_first_launch_defaults

            chosen_port = str(cfg.get("port", "")).strip()
            apply_first_launch_defaults(
                controller,
                hall_hardware_ready=bool(hall_reader is not None),
            )
            if chosen_port:
                controller.set_midi_port_name(chosen_port)
            cfg["first_run_initialized"] = True
            controller._persist_config()

        from scale_light_worker import ScaleLightWorker, scale_light_from_config

        if hall_reader is not None and bool(hall_cfg.get("enabled")):
            sl_full = scale_light_from_config(scale_light_cfg)
            scale_worker = ScaleLightWorker(hall_reader, controller, sl_full)
            self._scale_worker = scale_worker
            controller.bind_scale_light_worker(scale_worker)
            scale_worker.start()
            if first_launch and controller.scale_light_enabled and not controller._manual_kb_rgb:
                scale_worker.request_refresh(force=True)

        controller.install()
        mouse = RawMouseListener(
            lambda _dx, _dy: None,
            lambda _delta: None,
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
        last_poll_error_at: float | None = None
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
                try:
                    controller.poll_hall()
                except Exception as exc:
                    now = time.monotonic()
                    if last_poll_error_at is None or now - last_poll_error_at >= 2.0:
                        last_poll_error_at = now
                        emit(f"poll error: {exc}")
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
    for candidate in out:
        key = candidate.resolve()
        if key in seen:
            continue
        seen.add(key)
        unique.append(candidate)
    return unique


def _dir_is_writable(directory: Path) -> bool:
    import os
    import uuid

    probe = directory / f".lq_write_test_{os.getpid()}_{uuid.uuid4().hex}"
    try:
        if not directory.is_dir():
            return False
        fd = os.open(probe, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        try:
            os.close(fd)
        finally:
            try:
                os.unlink(probe)
            except OSError:
                pass
        return True
    except OSError:
        return False


def _user_config_path() -> Path:
    import os

    root = os.environ.get("LOCALAPPDATA") or os.environ.get("APPDATA")
    base = Path(root) if root else Path.home() / "AppData" / "Local"
    return base / "LinearQwertyMidi" / "config.json"


def _seed_config(target: Path, sources: list[Path]) -> Path:
    import shutil

    for src in sources:
        if not src.is_file():
            continue
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src, target)
            return target
        except OSError:
            continue
    for src in sources:
        if src.is_file():
            return src
    return target


def resolve_config_path() -> Path:
    """Return writable ``config.json`` beside the exe, or per-user when install dir is read-only."""
    beside = app_base_dir() / "config.json"
    if not getattr(sys, "frozen", False) or _dir_is_writable(beside.parent):
        if beside.is_file():
            return beside
        return _seed_config(beside, _bundled_config_candidates())

    user_cfg = _user_config_path()
    if user_cfg.is_file():
        return user_cfg
    sources: list[Path] = []
    if beside.is_file():
        sources.append(beside)
    sources.extend(_bundled_config_candidates())
    return _seed_config(user_cfg, sources)
