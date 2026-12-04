#!/usr/bin/env python3
"""Time a single gen2 USERPIC upload (same path as the live scale-light worker).

Windows + USB keyboard required:

  py -3 benchmark_scale_upload.py
  py -3 benchmark_scale_upload.py --read-mode
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

from scale_modes import parse_tonic
from scale_rgb import build_scale_rgb_blob


def _load_config(path: Path) -> dict:
    if not path.is_file():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))


def main() -> int:
    parser = argparse.ArgumentParser(description="Benchmark R85 HE scale-light HID upload")
    parser.add_argument("--config", type=Path, default=Path(__file__).with_name("config.json"))
    parser.add_argument("--mode", default="ionian")
    parser.add_argument("--tonic", default="C")
    parser.add_argument("--read-mode", action="store_true", help="only run GET_LEDPARAM timing")
    args = parser.parse_args()

    if sys.platform != "win32":
        print("Requires Windows.", file=sys.stderr)
        return 1

    from attackshark_analog import AttackSharkAnalogReader
    from ry5088_light import (
        FlashPace,
        format_upload_timing,
        needs_per_key_mode_activation,
        write_per_key_gen2,
    )
    from scale_light_worker import flash_pace_from_config

    cfg = _load_config(args.config)
    sl = cfg.get("scale_light") if isinstance(cfg.get("scale_light"), dict) else {}
    pace = flash_pace_from_config(sl)

    layout = str(cfg.get("layout", "extended_janko"))
    root_note = int(cfg.get("root_note", 48))
    bottom = int(cfg.get("bottom_rows_semitones", 0))
    tonic_pc = parse_tonic(args.tonic)

    blob = build_scale_rgb_blob(
        layout=layout,
        root_note=root_note,
        tonic_pc=tonic_pc,
        mode=str(args.mode),
        bottom_rows_semitones=bottom,
    )

    reader = AttackSharkAnalogReader()
    if not reader.start():
        print(reader.error or "Hall reader failed to start", file=sys.stderr)
        return 1

    phases: list[tuple[str, float]] = []

    def on_phase(phase: str, seconds: float) -> None:
        phases.append((phase, seconds))
        print(f"  {phase}: {seconds:.3f}s")

    try:
        if args.read_mode:
            t0 = time.perf_counter()
            mode = reader.read_per_key_led_mode()
            print(f"GET_LEDPARAM mode={mode!r} ({time.perf_counter() - t0:.3f}s)")
            return 0

        h = reader.vendor_hid_handle()
        if h is None:
            print("No vendor handle", file=sys.stderr)
            return 1

        mode = reader.read_per_key_led_mode()
        activate = needs_per_key_mode_activation(mode)
        print(f"activate mode 13: {activate} (current mode={mode!r})")

        def send(pkt: bytearray) -> bool:
            return reader.vendor_set_feature(h, pkt)

        print("Uploading…")
        t_wall = time.perf_counter()
        timing = write_per_key_gen2(send, blob, activate=activate, pace=pace, on_phase=on_phase)
        wall = time.perf_counter() - t_wall
        print(format_upload_timing(timing))
        print(f"wall_clock={wall:.3f}s")
    finally:
        reader.stop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())