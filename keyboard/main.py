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


def _parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Linear QWERTY MIDI controller")
    parser.add_argument(
        "--console",
        action="store_true",
        help="No GUI; run the message loop in this console (Ctrl+C to quit)",
    )
    return parser.parse_args(argv)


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

    _detach_console_for_gui()
    overlay_cfg = cfg.get("overlay") if isinstance(cfg.get("overlay"), dict) else {}
    runtime = MidiRuntime(
        cfg,
        on_status=lambda _line: None,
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

    if args.console:
        return _run_console(cfg)
    return _run_gui(cfg)


if __name__ == "__main__":
    raise SystemExit(main())