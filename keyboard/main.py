"""Run the QWERTY MIDI controller (Windows Python, not WSL)."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from app_runtime import MidiRuntime, resolve_config_path


def load_config() -> dict:
    path = resolve_config_path()
    if not path.is_file():
        raise FileNotFoundError(
            f"config.json not found at {path}\n"
            "Place config.json next to LinearQwertyMidi.exe, or reinstall from a full build zip."
        )
    with path.open(encoding="utf-8") as f:
        return json.load(f)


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


def _parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Linear QWERTY MIDI controller")
    parser.add_argument(
        "--console",
        action="store_true",
        help="No GUI; run the message loop in this console (Ctrl+C to quit)",
    )
    parser.add_argument(
        "--send-test",
        action="store_true",
        help="Send MIDI CC/pitch/note test and exit",
    )
    return parser.parse_args(argv)


def _run_send_test(cfg: dict) -> int:
    import gc
    from ctypes import WinDLL
    from ctypes import wintypes

    from midi_out import MidiOut

    winmm = WinDLL("winmm")
    winmm.timeBeginPeriod.argtypes = [wintypes.UINT]
    winmm.timeEndPeriod.argtypes = [wintypes.UINT]
    winmm.timeBeginPeriod(1)

    cc_y_raw = cfg.get("mouse_cc_y", 11)
    cc_y = None if cc_y_raw in (None, "null") else int(cc_y_raw)
    mouse_pitch_bend = bool(cfg.get("mouse_pitch_bend", True))
    wheel_cc = cfg.get("mouse_wheel_cc", 1)
    wheel_cc_arg = None if wheel_cc in (None, "null") else int(wheel_cc)
    channel = int(cfg.get("channel", 0))
    dual_channel = bool(cfg.get("dual_channel", False))
    channel_high_rows = int(cfg.get("channel_high_rows", 1))
    extra: list[int] = [channel_high_rows] if dual_channel else []
    midi = MidiOut(cfg["port"], channel, extra_channels=extra or None)
    try:
        send_cc_test(midi, cc_y, wheel_cc_arg, mouse_pitch_bend)
    finally:
        midi.close()
        winmm.timeEndPeriod(1)
        gc.enable()
    return 0


def _run_console(cfg: dict) -> int:
    runtime = MidiRuntime(
        cfg,
        on_status=print,
        use_console_ctrl_handler=True,
    )
    try:
        runtime.run_blocking()
    except KeyboardInterrupt:
        print("\nQuitting.")
        runtime.request_shutdown(reason="keyboard_interrupt")
        if not runtime.stopped:
            runtime.shutdown(reason="keyboard_interrupt")
    return 0


def _detach_console_for_gui() -> None:
    """Drop the allocating console so focus/arm chord are not tied to cmd.exe."""
    if sys.platform != "win32":
        return
    try:
        import ctypes

        kernel32 = ctypes.WinDLL("kernel32")
        get_hwnd = getattr(kernel32, "GetConsoleWindow", None)
        if get_hwnd is None:
            return
        if get_hwnd():
            kernel32.FreeConsole()
    except OSError:
        pass


def _run_gui(cfg: dict) -> int:
    from overlay_ui import AppWindow
    from status_sink import StatusSink

    _detach_console_for_gui()
    overlay_cfg = cfg.get("overlay") if isinstance(cfg.get("overlay"), dict) else {}
    sink = StatusSink()
    runtime = MidiRuntime(
        cfg,
        on_status=sink.write,
        use_console_ctrl_handler=False,
        gui_raw_keyboard=True,
    )
    runtime.start()
    assert runtime.controller is not None

    def on_quit() -> None:
        runtime.request_shutdown(reason="window_close")

    app = AppWindow(
        runtime.controller,
        always_on_top=bool(overlay_cfg.get("always_on_top", False)),
        status_sink=sink,
        on_quit=on_quit,
    )
    try:
        app.run()
    finally:
        runtime.request_shutdown(reason="gui_exit")
        runtime.join(timeout=8.0)
    return 0


def main(argv: list[str] | None = None) -> int:
    if sys.platform != "win32":
        print(
            "This program uses a Windows keyboard hook and WinMM MIDI.\n"
            "Run it with Windows Python (py -3 main.py), not from WSL.",
            file=sys.stderr,
        )
        return 1

    args = _parse_args(argv if argv is not None else sys.argv[1:])
    cfg = load_config()

    if args.send_test:
        return _run_send_test(cfg)
    if args.console:
        return _run_console(cfg)
    return _run_gui(cfg)


if __name__ == "__main__":
    raise SystemExit(main())