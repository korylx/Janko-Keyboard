"""Read/write ``config.json`` beside the app."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any


def save_config(path: Path, cfg: dict[str, Any]) -> None:
    text = json.dumps(cfg, indent=2, ensure_ascii=False) + "\n"
    path.write_text(text, encoding="utf-8")