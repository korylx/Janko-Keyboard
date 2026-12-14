"""Read/write ``config.json`` beside the app."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any


def save_config(path: Path, cfg: dict[str, Any]) -> None:
    text = json.dumps(cfg, indent=2, ensure_ascii=False) + "\n"
    tmp = path.with_name(f".{path.name}.tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


def set_scale_light_config(
    cfg: dict[str, Any],
    *,
    enabled: bool,
    mode: str,
    tonic_pc: int,
    lock_tonic_position: bool | None = None,
) -> None:
    """Store the current scale selection in the config object."""
    from scale_modes import TONIC_UI_CHOICES

    sl = cfg.setdefault("scale_light", {})
    if not isinstance(sl, dict):
        sl = cfg["scale_light"] = {}
    sl["enabled"] = bool(enabled)
    sl["mode"] = str(mode)
    sl["tonic"] = TONIC_UI_CHOICES[int(tonic_pc) % 12]
    if lock_tonic_position is not None:
        sl["lock_tonic_position"] = bool(lock_tonic_position)
