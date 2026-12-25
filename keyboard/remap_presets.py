"""Built-in and file-backed key-remap presets."""

from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path

from key_remaps import (
    VK_DELETE,
    VK_F11,
    VK_F12,
    VK_NEXT,
    VK_PRIOR,
    VK_RSHIFT,
    KeyRemap,
    default_key_remaps,
    key_remaps_to_config,
    parse_key_remaps_config,
)

BUILTIN_PRESET_DEFAULT = "Non-Hall Effect default"
BUILTIN_PRESET_HE = "Hall-Effect Default"
BUILTIN_PRESET_CHORD_SLIDE = "Legato chord MPE slide"
BUILTIN_PRESET_NAMES: tuple[str, ...] = (
    BUILTIN_PRESET_DEFAULT,
    BUILTIN_PRESET_HE,
    BUILTIN_PRESET_CHORD_SLIDE,
)

DEFAULT_PRESETS_DIR = Path(__file__).resolve().parent / "remap_presets"


def builtin_presets() -> dict[str, dict[int, KeyRemap]]:
    """Return the built-in key-remap presets."""
    return {
        BUILTIN_PRESET_DEFAULT: default_key_remaps(),
        BUILTIN_PRESET_HE: {
            32: KeyRemap(action="sustain", target_rows="both", sustain_mode="analog"),
            VK_PRIOR: KeyRemap(action="pitch_bend", direction="up"),
            VK_NEXT: KeyRemap(action="pitch_bend", direction="down"),
            37: KeyRemap(action="chord_slide"),
            VK_DELETE: KeyRemap(action="freeze_cc"),
            118: KeyRemap(action="cc", cc=13),
            119: KeyRemap(action="cc", cc=14),
            120: KeyRemap(action="cc", cc=16),
            121: KeyRemap(action="cc", cc=17),
            122: KeyRemap(action="cc", cc=12),
            VK_F12: KeyRemap(action="cc", cc=15),
        },
        BUILTIN_PRESET_CHORD_SLIDE: {
            **default_key_remaps(),
            VK_RSHIFT: KeyRemap(action="chord_slide"),
        },
    }


def _safe_filename(name: str) -> str:
    cleaned = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', "_", name.strip()).strip(". ")
    if not cleaned:
        raise ValueError("Preset name cannot be empty")
    return cleaned


def _presets_root(presets_dir: Path | None) -> Path:
    return DEFAULT_PRESETS_DIR if presets_dir is None else Path(presets_dir)


def _user_presets_root(presets_dir: Path | None) -> Path:
    if presets_dir is not None:
        return Path(presets_dir)
    if getattr(sys, "frozen", False):
        return (
            Path(os.environ.get("APPDATA") or str(Path.home()))
            / "LinearQwertyMidi"
            / "remap_presets"
        )
    return DEFAULT_PRESETS_DIR


def _search_roots(presets_dir: Path | None) -> list[Path]:
    if presets_dir is not None:
        return [Path(presets_dir)]
    user_root = _user_presets_root(None)
    if user_root == DEFAULT_PRESETS_DIR:
        return [DEFAULT_PRESETS_DIR]
    return [user_root, DEFAULT_PRESETS_DIR]


def list_remap_preset_names(presets_dir: Path | None = None) -> list[str]:
    """List built-in presets followed by saved JSON presets."""
    names = list(BUILTIN_PRESET_NAMES)
    user_names: list[str] = []
    for root in _search_roots(presets_dir):
        if not root.is_dir():
            continue
        for path in sorted(root.glob("*.json"), key=lambda p: p.stem.lower()):
            display = path.stem
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                if (
                    isinstance(data, dict)
                    and isinstance(data.get("name"), str)
                    and data["name"].strip()
                ):
                    display = data["name"].strip()
            except Exception:
                pass
            if display not in names and display not in user_names:
                user_names.append(display)
    return names + user_names


def load_remap_preset(name: str, presets_dir: Path | None = None) -> dict[int, KeyRemap]:
    """Load a saved or built-in preset by display name (saved overrides built-in)."""
    for root in _search_roots(presets_dir):
        if not root.is_dir():
            continue
        for path in sorted(root.glob("*.json")):
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
            except Exception:
                continue
            if not isinstance(data, dict):
                continue
            stored_name = str(data.get("name") or path.stem).strip()
            if stored_name == name or path.stem == name:
                raw_map = data.get("key_remaps")
                if isinstance(raw_map, dict):
                    return parse_key_remaps_config(raw_map)
                return parse_key_remaps_config(data)
    builtins = builtin_presets()
    if name in builtins:
        return dict(builtins[name])
    raise FileNotFoundError(f"Preset not found: {name!r}")


def save_remap_preset(
    name: str,
    remaps: dict[int, KeyRemap],
    presets_dir: Path | None = None,
) -> Path:
    """Save ``remaps`` as a named JSON preset."""
    clean = name.strip()
    if not clean:
        raise ValueError("Preset name cannot be empty")
    root = _user_presets_root(presets_dir)
    root.mkdir(parents=True, exist_ok=True)
    path = root / f"{_safe_filename(clean)}.json"
    payload = {
        "name": clean,
        "key_remaps": key_remaps_to_config(remaps),
    }
    path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    return path
