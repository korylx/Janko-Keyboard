"""Post-build checks for dist/LinearQwertyMidi (run on Windows after PyInstaller)."""

from __future__ import annotations

import sys
from pathlib import Path


def main() -> int:
    if len(sys.argv) < 2:
        dist = Path(__file__).resolve().parent.parent / "dist" / "LinearQwertyMidi"
    else:
        dist = Path(sys.argv[1])
    exe = dist / "LinearQwertyMidi.exe"
    errors: list[str] = []
    if not exe.is_file():
        errors.append(f"missing exe: {exe}")
    cfg = dist / "config.json"
    if not cfg.is_file():
        errors.append(f"missing config.json next to exe: {cfg}")
    internal = dist / "_internal"
    if not internal.is_dir():
        errors.append(f"missing _internal folder: {internal}")
    bundled_cfg = internal / "config.json" if internal.is_dir() else None
    if bundled_cfg is not None and not bundled_cfg.is_file():
        errors.append(
            f"config.json not in _internal (runtime will seed from bundle): {bundled_cfg}"
        )
    if internal.is_dir():
        for asset in ("checkmark.svg", "arrow_up.svg", "arrow_down.svg"):
            asset_path = internal / asset
            if not asset_path.is_file():
                errors.append(f"missing UI SVG asset in _internal: {asset_path}")
    if errors:
        print("verify_dist FAILED:", file=sys.stderr)
        for line in errors:
            print(f"  - {line}", file=sys.stderr)
        return 1
    print(f"verify_dist OK: {exe}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())