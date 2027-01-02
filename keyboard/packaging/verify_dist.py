"""Post-build checks for dist/Silt (run on Windows after PyInstaller)."""

from __future__ import annotations

import sys
from pathlib import Path


def _bundled_file(dist: Path, name: str) -> Path | None:
    for candidate in (dist / name, dist / "_internal" / name):
        if candidate.is_file():
            return candidate
    return None


def main() -> int:
    if len(sys.argv) < 2:
        dist = Path(__file__).resolve().parent.parent / "dist" / "Silt"
    else:
        dist = Path(sys.argv[1])
    exe = dist / "Silt.exe"
    errors: list[str] = []
    if not exe.is_file():
        errors.append(f"missing exe: {exe}")
    cfg = dist / "config.json"
    if not cfg.is_file():
        errors.append(f"missing config.json next to exe: {cfg}")
    else:
        try:
            import json

            parsed = json.loads(cfg.read_text(encoding="utf-8"))
            if parsed.get("first_run_initialized", True) is not False:
                errors.append(
                    "shipped config.json must have first_run_initialized=false"
                )
            if parsed.get("port") != "Silt":
                errors.append(
                    "shipped config.json must default port to 'Silt'"
                )
        except Exception as exc:
            errors.append(f"invalid config.json: {exc}")
    internal = dist / "_internal"
    if not internal.is_dir():
        errors.append(f"missing _internal folder: {internal}")
    bundled_cfg = internal / "config.json" if internal.is_dir() else None
    if bundled_cfg is not None and not bundled_cfg.is_file():
        errors.append(
            f"config.json not in _internal (runtime will seed from bundle): {bundled_cfg}"
        )
    for native_name in (
        "lq_midi.dll",
        "Windows.Devices.Midi2.dll",
        "Windows.Devices.Midi2.pri",
    ):
        if _bundled_file(dist, native_name) is None:
            errors.append(f"missing bundled MIDI runtime: {native_name}")
    if internal.is_dir():
        for asset in (
            "checkmark.svg",
            "arrow_up.svg",
            "arrow_down.svg",
            "silt.ico",
            "remap_presets/Hall-Effect Default.json",
            "remap_presets/Non-Hall Effect default.json",
            "docs/ableton_options_settings.png",
            "docs/ableton_silt_midi.png",
        ):
            asset_path = internal / asset
            if not asset_path.is_file():
                errors.append(f"missing bundled asset in _internal: {asset_path}")
        for stale_name in (
            "docs/loopmidi_create_port.png",
            "docs/ableton_midi_settings.png",
        ):
            leftover = internal / stale_name
            if leftover.is_file():
                errors.append(f"stale MIDI setup image must not ship: {leftover}")
    if errors:
        print("verify_dist FAILED:", file=sys.stderr)
        for line in errors:
            print(f"  - {line}", file=sys.stderr)
        return 1
    print(f"verify_dist OK: {exe}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
