"""Run the QWERTY MIDI controller (Windows Python, not WSL)."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from single_instance import acquire_single_instance, notify_instance_running


def load_config() -> dict:
    from app_runtime import resolve_config_path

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
    parser.add_argument(
        "--debug",
        action="store_true",
        help="Print detailed hook, note, and sustain debug logs",
    )
    parser.add_argument(
        "--keep-console",
        action="store_true",
        help="Keep console attached in GUI mode for live debug output",
    )
    parser.add_argument(
        "--log-file",
        default="",
        help="Write debug/status output to this file (cleared on launch)",
    )
    return parser.parse_args(argv)


def _make_status_sink(
    *, echo_stdout: bool, log_file: str
) -> tuple[callable, object | None]:
    handle = None
    if log_file:
        p = Path(log_file)
        if not p.is_absolute():
            p = Path(__file__).resolve().parent / p
        p.parent.mkdir(parents=True, exist_ok=True)
        handle = p.open("w", encoding="utf-8", buffering=1)

    def _emit(line: str) -> None:
        if echo_stdout:
            print(line, flush=True)
        if handle is not None:
            try:
                handle.write(f"{line}\n")
                handle.flush()
            except Exception:
                pass

    return _emit, handle


def _run_console(cfg: dict, *, log_file: str = "") -> int:
    from app_runtime import MidiRuntime

    emit, handle = _make_status_sink(echo_stdout=True, log_file=log_file)
    runtime = MidiRuntime(
        cfg,
        on_status=emit,
        use_console_ctrl_handler=True,
    )
    try:
        runtime.run_blocking()
    except KeyboardInterrupt:
        print("\nQuitting.")
        runtime.request_shutdown(reason="keyboard_interrupt")
        if not runtime.stopped:
            runtime.shutdown(reason="keyboard_interrupt")
    finally:
        if handle is not None:
            handle.close()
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


def _run_gui(cfg: dict, *, keep_console: bool = False, log_file: str = "") -> int:
    from app_runtime import MidiRuntime, resolve_config_path
    from overlay_ui import AppWindow
    from setup_wizard import ensure_midi_port_or_prompt

    if not keep_console:
        _detach_console_for_gui()
    ok, wizard_outcome = ensure_midi_port_or_prompt(cfg, resolve_config_path())
    if not ok:
        return 0
    is_first_launch = not bool(cfg.get("first_run_initialized", True))
    emit, handle = _make_status_sink(echo_stdout=keep_console, log_file=log_file)
    overlay_cfg = cfg.get("overlay") if isinstance(cfg.get("overlay"), dict) else {}
    runtime = MidiRuntime(
        cfg,
        on_status=emit,
        use_console_ctrl_handler=keep_console,
        gui_raw_keyboard=True,
    )
    runtime.start()
    assert runtime.controller is not None
    if wizard_outcome == "disarmed":
        runtime.controller.set_armed(False)
    elif is_first_launch and wizard_outcome is None:
        runtime.controller.set_armed(False)

    def on_quit() -> None:
        runtime.request_shutdown(reason="window_close")

    app = AppWindow(
        runtime.controller,
        always_on_top=bool(overlay_cfg.get("always_on_top", False)),
        on_quit=on_quit,
        show_setup_on_launch=bool(is_first_launch and wizard_outcome is None),
    )
    try:
        app.run()
    finally:
        runtime.request_shutdown(reason="gui_exit")
        runtime.join(timeout=8.0)
        if handle is not None:
            handle.close()
    return 0


def main(argv: list[str] | None = None) -> int:
    if sys.platform != "win32":
        print(
            "This program uses a Windows keyboard hook and Windows MIDI Services.\n"
            "Run it with Windows Python (py -3 main.py), not from WSL.",
            file=sys.stderr,
        )
        return 1

    from midi_out import windows_build_supported

    if not windows_build_supported():
        print(
            "Linear QWERTY MIDI requires 64-bit Windows 11 25H2 or later.",
            file=sys.stderr,
        )
        return 1

    args = _parse_args(argv if argv is not None else sys.argv[1:])
    try:
        if not acquire_single_instance():
            notify_instance_running(console=args.console or args.keep_console)
            return 0
    except OSError as exc:
        print(f"Could not establish the single-instance lock: {exc}", file=sys.stderr)
        return 1

    cfg = load_config()
    if args.debug:
        cfg["debug"] = True

    if args.console:
        return _run_console(cfg, log_file=args.log_file)
    return _run_gui(cfg, keep_console=args.keep_console, log_file=args.log_file)


if __name__ == "__main__":
    raise SystemExit(main())
