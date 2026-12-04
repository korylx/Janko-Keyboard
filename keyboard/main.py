"""Run the QWERTY MIDI controller (Windows Python, not WSL)."""

from __future__ import annotations

import json
import sys
from pathlib import Path

CONFIG_PATH = Path(__file__).resolve().parent / "config.json"


def send_cc_test(
    midi,
    cc_y: int | None,
    wheel_cc: int | None,
    pitch_bend: bool = True,
) -> None:
    import time

    print(
        "Sending MIDI test (expression/pitch only if enabled).\n"
        "Ableton MIDI Map only hears this if the loopMIDI input has Track AND Remote enabled\n"
        "(Preferences > Link, Tempo & MIDI).\n"
    )
    if cc_y is not None:
        for value in range(0, 128, 8):
            midi.control_change(cc_y, value)
            print(f"  sent CC{cc_y}={value:3d}")
            time.sleep(0.04)
        midi.control_change(cc_y, 127)
    if pitch_bend:
        for pb in (0, 4096, 8192, 12288, 16383):
            midi.pitch_bend(pb)
            print(f"  sent pitch bend={pb}")
            time.sleep(0.04)
        midi.pitch_bend(8192)
    if wheel_cc is not None:
        for value in (0, 64, 127):
            midi.control_change(wheel_cc, value)
            print(f"  sent CC{wheel_cc}={value}")
            time.sleep(0.04)
    midi.note_on(60, 100)
    print("  sent note-on  60 vel=100")
    time.sleep(0.25)
    midi.note_off(60)
    print("  sent note-off 60")
    print("Done.")


def load_config() -> dict:
    with CONFIG_PATH.open(encoding="utf-8") as f:
        return json.load(f)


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


def main() -> int:
    if sys.platform != "win32":
        print(
            "This program uses a Windows keyboard hook and WinMM MIDI.\n"
            "Run it with Windows Python (py -3 main.py), not from WSL.",
            file=sys.stderr,
        )
        return 1

    import atexit
    import ctypes
    import gc
    import threading
    from ctypes import wintypes

    from hook import KeyboardController
    from midi_out import MidiOut, list_outputs
    from overlay_ui import KeyboardOverlay
    from raw_mouse import RawMouseListener, list_keyboards
    from attackshark_analog import from_config as hall_reader_from_config

    user32 = ctypes.WinDLL("user32")
    kernel32 = ctypes.WinDLL("kernel32")
    winmm = ctypes.WinDLL("winmm")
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

    kernel32.SetPriorityClass(kernel32.GetCurrentProcess(), HIGH_PRIORITY_CLASS)
    kernel32.SetThreadPriority(kernel32.GetCurrentThread(), THREAD_PRIORITY_HIGHEST)
    winmm.timeBeginPeriod(1)
    gc.disable()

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
    kernel32.GetConsoleWindow.argtypes = []
    kernel32.GetConsoleWindow.restype = wintypes.HWND
    user32.SetForegroundWindow.argtypes = [wintypes.HWND]
    user32.SetForegroundWindow.restype = wintypes.BOOL

    cfg = load_config()
    cc_y_raw = cfg.get("mouse_cc_y", 11)
    cc_y = None if cc_y_raw in (None, "null") else int(cc_y_raw)
    mouse_pitch_bend = bool(cfg.get("mouse_pitch_bend", True))
    mouse_wheel_pitch = bool(cfg.get("mouse_wheel_pitch", False))
    wheel_cc = cfg.get("mouse_wheel_cc", 1)
    if wheel_cc is None or wheel_cc == "null":
        wheel_cc_arg = None
    else:
        wheel_cc_arg = int(wheel_cc)
    print("MIDI outputs:")
    for index, name in list_outputs():
        print(f"  {index}: {name}")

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
    if dual_channel:
        print(
            f"Opened {cfg['port']!r} (device {midi.device_id}), "
            f"chords ch {midi.channel + 1}, lead ch {channel_high_rows + 1}"
        )
    else:
        print(f"Opened {cfg['port']!r} (device {midi.device_id}), channel {midi.channel + 1}")

    if "--send-test" in sys.argv:
        try:
            send_cc_test(midi, cc_y, wheel_cc_arg, mouse_pitch_bend)
        finally:
            midi.close()
            winmm.timeEndPeriod(1)
            gc.enable()
        return 0
    layout = str(cfg.get("layout", "column"))
    musescore = layout.strip().lower() == "musescore"
    root_note = int(cfg.get("root_note", 48))
    root_key = "`" if layout.strip().lower() in ("extended_janko", "true_janko_extended") else "1"
    print()
    print("Linear QWERTY MIDI — essential controls")
    print("  Ctrl+Shift+A      Arm / disarm (starts OFF)")
    print(f"  Layout        {layout!r}  root_note={root_note} (MIDI for {root_key})")
    if musescore:
        print("  MuseScore     Space = sustain; F1/F2 hold top 8ve below/above; F3/F4 tap top oct; F5/F6 tap bottom oct")
    else:
        print("  Space         Sustain (CC 64) — or hall travel → CC 64 when space_pedal enabled")
        print("  Left Alt        Top rows −1 oct (unchanged)")
        print("  Left Ctrl       Top rows −2 oct (unchanged)")
        print("  Right Alt       Velocity delta when HE is off")
        print("  Right Ctrl      Hold bottom rows +1 oct (no depth zones)")
        if bool((cfg.get("hall_effect") or {}).get("enabled", False)):
            print("  F11 / F12       Hall pitch bend down / up")
        print("  Arrows        Hold Left = bottom +2 oct; up/down = octave per keyboard (no Right transpose)")
        print("                Overlay Transpose dropdown; F9/F10 = transpose −1/+1 semitone")
        print("                Win+1 = transpose mode (default); Win+2 = hall-rate CC on arrows")
        if bool(cfg.get("scale_fun_keys", layout.strip().lower() == "extended_janko")):
            print(
                "  Scale fun     Esc–F6 = keys 1–7 one 8ve down (1→Esc … 7→F6); RGB follows layout"
            )
            print(
                "                Alt+F1 sticky −8ve on top row; F7/F8 top oct tap; F9/F10 bottom oct"
            )
            print("                PgUp/PgDn fixed bend; F11/F12 CC; Del CC (see config)")
        else:
            print(
                "  Top rows: hold F1 8ve below / F2 8ve above; Alt+F1 = sticky −8ve always, F1 to exit"
            )
            print("                LCtrl/LAlt −2/−1; F3/F4 tap ±1 oct")
            print("  Bottom rows: hold RCtrl +1 oct or Left arrow +2 oct; tap F5/F6 ±1 oct (stack)")
        print("  Fn lock if F-keys control brightness/volume.")
        if bool((cfg.get("hall_effect") or {}).get("enabled", False)):
            if bool(cfg.get("scale_fun_keys", layout.strip().lower() == "extended_janko")):
                print("  Transpose     Overlay dropdown (F7–F12 remapped when scale_fun_keys)")
            else:
                print("  Velocity      Tap F7–F8 for sticky presets (F9/F10 transpose; F11/F12 bend)")
        else:
            print("  Velocity      Tap F7–F12 for sticky presets (see config velocity.presets)")
        if dual_channel:
            print(
                f"  Dual channel  number+Q → ch {midi.channel + 1}, "
                f"A–Z letters → ch {channel_high_rows + 1} (not Tab/Caps/Shift notes)"
            )
        print("  Mouse         Side buttons = row sustain (low / high); swap 4/5 in config if reversed")
        if mouse_wheel_pitch:
            print("  Wheel         Pitch bend (snaps to center); middle-click latches bend")
        elif wheel_cc_arg is not None:
            print(f"  Wheel         CC {wheel_cc_arg} (not pitch bend; see mouse_wheel_pitch in config)")
        else:
            print("  Wheel         disabled (mouse_wheel_cc null)")
    print("  Scroll Lock = show/hide keyboard map")
    print("  Quit          Ctrl+C in this console")
    print()
    if per_keyboard:
        if not channel_slots:
            print(
                "different_midi_channels_per_keyboard is true but Windows lists "
                f"{len(kb_devices)} keyboard device(s); sharing channel {channel + 1}."
            )
        else:
            if dual_channel:
                daw_chs = ", ".join(
                    f"{ch + 1}/{high + 1}" for ch, high in channel_slots
                )
            else:
                daw_chs = ", ".join(str(ch + 1) for ch, _high in channel_slots)
            print(f"Per-keyboard MIDI: {len(kb_devices)} devices → ch {daw_chs}")
            print(
                "Keys are NOT swallowed. Focus Notepad (or this console), not Ableton, "
                "or A/S/etc. will still hit the DAW."
            )
    elif len(kb_devices) > 1:
        print(
            f"Windows lists {len(kb_devices)} keyboard devices; they share MIDI "
            f"channel {channel + 1}. Set different_midi_channels_per_keyboard true "
            "to split channels (keys will type into the focused window)."
        )

    debug = bool(cfg.get("debug", False))
    if debug:
        print("debug=true: printing every note-key down/up. Ghosted keys never show a down.\n")

    hall_cfg = cfg.get("hall_effect") or {}
    overlay_cfg = cfg.get("overlay") if isinstance(cfg.get("overlay"), dict) else {}
    scale_light_cfg = cfg.get("scale_light") if isinstance(cfg.get("scale_light"), dict) else {}

    hall_reader = hall_reader_from_config(hall_cfg)
    if hall_reader is not None:
        if hall_reader.start():
            print(
                f"Hall-effect reader OK (board {hall_reader.identity}, "
                f"VID {hall_reader.vid:04x} PID {hall_reader.pid:04x}, "
                f"input={hall_reader.input_backend})"
            )
        else:
            print(f"Hall-effect reader failed: {hall_reader.error}")
            hall_reader.stop()
            hall_reader = None

    controller = KeyboardController(
        midi=midi,
        root_note=int(cfg.get("root_note", 46)),
        velocities=cfg.get("velocity", {}),
        on_status=print,
        debug=debug,
        layout=layout,
        mouse_cc_y=cc_y,
        mouse_pitch_bend=mouse_pitch_bend,
        mouse_sensitivity=float(cfg.get("mouse_sensitivity", 0.4)),
        mouse_pitch_sensitivity=float(cfg.get("mouse_pitch_sensitivity", 24.0)),
        mouse_wheel_cc=wheel_cc_arg,
        mouse_wheel_sensitivity=float(cfg.get("mouse_wheel_sensitivity", 8.0)),
        mouse_wheel_pitch=bool(cfg.get("mouse_wheel_pitch", False)),
        mouse_wheel_pitch_sensitivity=float(cfg.get("mouse_wheel_pitch_sensitivity", 512.0)),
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
        bottom_rows_semitones=int(cfg.get("bottom_rows_semitones", 2)),
        scale_light=scale_light_cfg,
    )
    from scale_light_worker import ScaleLightWorker, scale_light_from_config

    scale_worker = None
    if hall_reader is not None and bool(hall_cfg.get("enabled")):
        sl_full = scale_light_from_config(scale_light_cfg)
        scale_worker = ScaleLightWorker(hall_reader, controller, sl_full)
        controller.bind_scale_light_worker(scale_worker)
        scale_worker.start()
    controller.install()
    console_hwnd = kernel32.GetConsoleWindow()
    if console_hwnd:
        user32.SetForegroundWindow(console_hwnd)
    overlay = KeyboardOverlay(
        controller,
        always_on_top=bool(overlay_cfg.get("always_on_top", False)),
    )
    overlay.start()
    mouse = None
    if not musescore:
        mouse = RawMouseListener(
            controller.on_mouse_delta,
            controller.on_mouse_wheel,
            on_key=controller.on_raw_key,
        )
        controller.set_raw_input(mouse)

    main_tid = kernel32.GetCurrentThreadId()
    HandlerRoutine = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.DWORD)
    shutdown_lock = threading.Lock()
    did_shutdown = False

    def shutdown(reason: str = "unknown") -> None:
        nonlocal did_shutdown, mouse, hall_reader, scale_worker
        with shutdown_lock:
            if did_shutdown:
                return
            did_shutdown = True
            kernel32.SetConsoleCtrlHandler(ctrl_handler, False)
            winmm.timeEndPeriod(1)
            if scale_worker is not None:
                scale_worker.stop()
            overlay.stop()
            if mouse is not None:
                mouse.close()
                mouse = None
            controller.uninstall()
            if hall_reader is not None:
                hall_reader.stop()
                hall_reader = None
            midi.close()
            gc.enable()

    def _on_console_ctrl(ctrl_type: int) -> bool:
        # Close/logoff/shutdown kill the process soon after this returns, so
        # Caps Lock and stuck keys must be restored here — not via WM_QUIT.
        if ctrl_type in (
            CTRL_C_EVENT,
            CTRL_BREAK_EVENT,
            CTRL_CLOSE_EVENT,
            CTRL_LOGOFF_EVENT,
            CTRL_SHUTDOWN_EVENT,
        ):
            shutdown(reason=f"console_ctrl_{ctrl_type}")
            if ctrl_type in (CTRL_C_EVENT, CTRL_BREAK_EVENT):
                user32.PostThreadMessageW(main_tid, WM_QUIT, 0, 0)
                return True
            return False
        return False

    ctrl_handler = HandlerRoutine(_on_console_ctrl)
    kernel32.SetConsoleCtrlHandler(ctrl_handler, True)
    atexit.register(shutdown)

    msg = MSG()
    try:
        while True:
            wait_ms = controller.message_loop_wait_ms()
            timeout = INFINITE if wait_ms is None else wait_ms
            user32.MsgWaitForMultipleObjects(0, None, False, timeout, QS_ALLINPUT)
            while user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, PM_REMOVE):
                if msg.message == WM_QUIT:
                    raise KeyboardInterrupt
                user32.DispatchMessageW(ctypes.byref(msg))
            controller.poll_wheel_snap()
            controller.poll_hall()
    except KeyboardInterrupt:
        print("\nQuitting.")
    finally:
        shutdown(reason="finally_keyboard_interrupt")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
