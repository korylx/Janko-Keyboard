#!/usr/bin/env python3
"""Upload D major scale colors to Attack Shark R85 HE (gen2 USERPIC + mode 13).

Run on Windows with the keyboard on USB (close sharkfin / HallJoy if open fails):

  py -3 prove_d_major_rgb.py

Uses layout/root_note from config.json by default (green = in D major, red = out).
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from attackshark_analog import PID_R85_HE, VID_ATTACK_SHARK
from ry5088_light import format_upload_timing, needs_per_key_mode_activation
from scale_modes import parse_tonic
from scale_rgb import blob_stats, build_scale_rgb_blob


def _load_config(path: Path) -> dict:
    if not path.is_file():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))


def main() -> int:
    parser = argparse.ArgumentParser(description="Paint D major on R85 HE per-key RGB")
    parser.add_argument("--config", type=Path, default=Path(__file__).with_name("config.json"))
    parser.add_argument("--layout", default=None, help="override config layout")
    parser.add_argument("--root-note", type=int, default=None, help="override config root_note")
    parser.add_argument(
        "--tonic",
        default="D",
        help="scale tonic name (default D)",
    )
    parser.add_argument("--no-activate", action="store_true", help="upload only, skip mode 13")
    parser.add_argument("--time", action="store_true", help="print per-phase upload timings")
    args = parser.parse_args()

    if sys.platform != "win32":
        print("Requires Windows (HidD_SetFeature).", file=sys.stderr)
        return 1

    cfg = _load_config(args.config)
    sl = cfg.get("scale_light") if isinstance(cfg.get("scale_light"), dict) else {}
    layout = args.layout or str(cfg.get("layout", "extended_janko"))
    root_note = args.root_note if args.root_note is not None else int(cfg.get("root_note", 48))
    bottom = int(cfg.get("bottom_rows_semitones", 0))
    tonic_pc = parse_tonic(args.tonic)

    blob = build_scale_rgb_blob(
        layout=layout,
        root_note=root_note,
        tonic_pc=tonic_pc,
        mode="ionian",
        bottom_rows_semitones=bottom,
    )
    stats = blob_stats(blob)
    print(
        f"D major on keyboard  layout={layout!r}  root_note={root_note}  "
        f"green={stats['in_scale']}  red={stats['out_of_scale']}  off={stats['off']}"
    )

    from attackshark_analog import (  # noqa: PLC0415 — after platform check
        _close_h,
        _find_device_path,
        _get_feature_report,
        _open_device,
        _set_feature_report,
    )
    from ry5088_light import read_per_key_mode_windows, write_per_key_windows
    from scale_light_worker import flash_pace_from_config

    path, hint = _find_device_path(VID_ATTACK_SHARK, PID_R85_HE)
    if not path:
        print(hint or "No R85 HE vendor interface.", file=sys.stderr)
        return 1
    handle = _open_device(path)
    if handle is None:
        print("Could not open vendor HID.", file=sys.stderr)
        return 1
    pace = flash_pace_from_config(sl)

    def set_feature(h: int, req: bytearray) -> bool:
        return _set_feature_report(h, req, pre_sleep=False)

    try:
        activate = True
        if not args.no_activate:
            mode = read_per_key_mode_windows(
                handle,
                set_feature=set_feature,
                get_feature=_get_feature_report,
            )
            activate = needs_per_key_mode_activation(mode)
            print(f"current LED mode={mode!r}  activate={activate}")
        else:
            activate = False

        print("Uploading pattern…")
        timing = write_per_key_windows(
            handle,
            blob,
            set_feature=set_feature,
            activate=activate,
            pace=pace,
            on_phase=(lambda phase, s: print(f"  {phase}: {s:.3f}s")) if args.time else None,
        )
        if args.time:
            print(format_upload_timing(timing))
        print("Done. Keys should show green (D major) and red (other notes).")
    except OSError as exc:
        print(f"Failed: {exc}", file=sys.stderr)
        return 1
    finally:
        _close_h(handle)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())