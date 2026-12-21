"""Per-key remapping data model, validation, and config serialization."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

VK_PRIOR = 0x21
VK_NEXT = 0x22
VK_DELETE = 0x2E
VK_F11 = 0x7A
VK_F12 = 0x7B
VK_SCROLL = 0x91
VK_RSHIFT = 0xA1
PROTECTED_VKS: frozenset[int] = frozenset({VK_SCROLL})


def default_key_remaps() -> dict[int, "KeyRemap"]:
    """Default remaps for Delete, PgUp, PgDn, F11, and F12."""
    return {
        VK_PRIOR: KeyRemap(action="pitch_bend", direction="up"),
        VK_NEXT: KeyRemap(action="pitch_bend", direction="down"),
        VK_DELETE: KeyRemap(action="cc", cc=11),
        VK_F11: KeyRemap(action="cc", cc=12),
        VK_F12: KeyRemap(action="cc", cc=15),
    }

REMAP_ACTIONS = frozenset(
    {
        "pitch",
        "octave_shift",
        "sustain",
        "cc",
        "pitch_bend",
        "chord_slide",
        "velocity_set",
        "velocity_delta",
        "off",
    }
)
OCTAVE_SEMITONES = frozenset({-24, -12, 12, 24})
OCTAVE_TARGET_ROWS = frozenset({"top", "bottom", "both"})
SUSTAIN_TARGET_ROWS = frozenset({"both", "low", "high"})
SUSTAIN_MODES = frozenset({"binary", "analog"})
PITCH_DIRECTIONS = frozenset({"up", "down"})

_MINUS = "\u2212"


@dataclass(frozen=True)
class KeyRemap:
    """Custom MIDI or meta-control override for a single virtual-key code."""

    action: str
    semitones: int = 0
    target_rows: str = "both"
    sustain_mode: str = "binary"
    cc: int = 11
    channel: int | None = None
    invert: bool = False
    direction: str = "up"
    semitones_bend: float = 2.0
    fixed_bend: bool = False
    velocity: int = 80
    velocity_delta: int = 24


def is_protected_vk(vk: int) -> bool:
    """Return True for keys that must never lose their system safety function."""
    return int(vk) in PROTECTED_VKS


def _parse_channel(raw: Any) -> int | None:
    if raw in (None, "null", ""):
        return None
    ch = int(raw)
    if not 0 <= ch <= 15:
        raise ValueError(f"MIDI channel must be 0..15, got {ch}")
    return ch


def parse_key_remap(raw: dict[str, Any] | None) -> KeyRemap | None:
    """Validate and normalize a remap dict; returns None for default pitch."""
    if not raw or not isinstance(raw, dict):
        return None
    action = str(raw.get("action", "pitch")).strip().lower()
    if action == "pitch":
        return None
    if action not in REMAP_ACTIONS:
        raise ValueError(f"Unknown key remap action: {action!r}")

    if action == "octave_shift":
        semi = int(raw.get("semitones", 12))
        if semi not in OCTAVE_SEMITONES:
            raise ValueError(f"Octave shift semitones must be in {sorted(OCTAVE_SEMITONES)}, got {semi}")
        rows = str(raw.get("target_rows", "both")).strip().lower()
        if rows not in OCTAVE_TARGET_ROWS:
            raise ValueError(f"Octave target_rows must be top/bottom/both, got {rows!r}")
        return KeyRemap(action="octave_shift", semitones=semi, target_rows=rows)

    if action == "sustain":
        rows = str(raw.get("target_rows", "both")).strip().lower()
        if rows not in SUSTAIN_TARGET_ROWS:
            raise ValueError(f"Sustain target_rows must be both/low/high, got {rows!r}")
        mode = str(raw.get("sustain_mode", "binary")).strip().lower()
        if mode not in SUSTAIN_MODES:
            raise ValueError(f"Sustain mode must be binary/analog, got {mode!r}")
        return KeyRemap(action="sustain", target_rows=rows, sustain_mode=mode)

    if action == "cc":
        cc = int(raw.get("cc", 11))
        if not 0 <= cc <= 127:
            raise ValueError(f"CC number must be 0..127, got {cc}")
        ch = _parse_channel(raw.get("channel"))
        inv = bool(raw.get("invert", False))
        return KeyRemap(action="cc", cc=cc, channel=ch, invert=inv)

    if action == "pitch_bend":
        direction = str(raw.get("direction", "up")).strip().lower()
        if direction not in PITCH_DIRECTIONS:
            raise ValueError(f"Pitch bend direction must be up/down, got {direction!r}")
        bend_semi = float(raw.get("semitones_bend", 2.0))
        if bend_semi <= 0.0:
            raise ValueError(f"Pitch bend semitones must be > 0, got {bend_semi}")
        ch = _parse_channel(raw.get("channel"))
        fixed = bool(raw.get("fixed_bend", False))
        return KeyRemap(
            action="pitch_bend",
            direction=direction,
            semitones_bend=bend_semi,
            channel=ch,
            fixed_bend=fixed,
        )

    if action == "chord_slide":
        return KeyRemap(action="chord_slide")

    if action == "velocity_set":
        vel = max(1, min(127, int(raw.get("velocity", 80))))
        return KeyRemap(action="velocity_set", velocity=vel)

    if action == "velocity_delta":
        delta = max(-127, min(127, int(raw.get("velocity_delta", 24))))
        rows = str(raw.get("target_rows", "both")).strip().lower()
        if rows not in OCTAVE_TARGET_ROWS:
            raise ValueError(
                f"Velocity delta target_rows must be top/bottom/both, got {rows!r}"
            )
        return KeyRemap(
            action="velocity_delta", velocity_delta=delta, target_rows=rows
        )

    return KeyRemap(action="off")


def key_remap_to_dict(remap: KeyRemap) -> dict[str, Any]:
    """Serialize a KeyRemap into a minimal JSON-safe dict."""
    if remap.action == "octave_shift":
        return {
            "action": "octave_shift",
            "semitones": int(remap.semitones),
            "target_rows": remap.target_rows,
        }
    if remap.action == "sustain":
        return {
            "action": "sustain",
            "target_rows": remap.target_rows,
            "sustain_mode": remap.sustain_mode,
        }
    if remap.action == "cc":
        return {
            "action": "cc",
            "cc": int(remap.cc),
            "channel": remap.channel,
            "invert": bool(remap.invert),
        }
    if remap.action == "pitch_bend":
        return {
            "action": "pitch_bend",
            "direction": remap.direction,
            "semitones_bend": float(remap.semitones_bend),
            "channel": remap.channel,
            "fixed_bend": bool(remap.fixed_bend),
        }
    if remap.action == "chord_slide":
        return {"action": "chord_slide"}
    if remap.action == "velocity_set":
        return {"action": "velocity_set", "velocity": int(remap.velocity)}
    if remap.action == "velocity_delta":
        return {
            "action": "velocity_delta",
            "velocity_delta": int(remap.velocity_delta),
            "target_rows": remap.target_rows,
        }
    if remap.action == "off":
        return {"action": "off"}
    return {"action": "pitch"}


def _parse_vk_key(key: Any) -> int:
    if isinstance(key, int):
        return key
    text = str(key).strip()
    if text.lower().startswith("0x"):
        return int(text, 16)
    return int(text, 10)


def parse_key_remaps_config(raw: dict[str, Any] | None) -> dict[int, KeyRemap]:
    """Parse ``config['key_remaps']`` into ``{vk: KeyRemap}``."""
    out: dict[int, KeyRemap] = {}
    if not raw or not isinstance(raw, dict):
        return out
    for k, v in raw.items():
        try:
            vk = _parse_vk_key(k)
        except (TypeError, ValueError):
            continue
        if is_protected_vk(vk):
            continue
        remap = parse_key_remap(v if isinstance(v, dict) else None)
        if remap is not None:
            out[vk] = remap
    return out


def key_remaps_to_config(remaps: dict[int, KeyRemap]) -> dict[str, dict[str, Any]]:
    """Serialize ``{vk: KeyRemap}`` for ``config.json``."""
    out: dict[str, dict[str, Any]] = {}
    for vk in sorted(remaps):
        if is_protected_vk(vk):
            continue
        remap = remaps[vk]
        if remap.action == "pitch":
            continue
        out[str(int(vk))] = key_remap_to_dict(remap)
    return out


def remap_short_label(remap: KeyRemap) -> str:
    """Short keycap label for the keyboard map and remap editor."""
    if remap.action == "octave_shift":
        octaves = remap.semitones // 12
        sign = f"{_MINUS}{abs(octaves)}" if octaves < 0 else f"+{octaves}"
        arrow = {"top": " \u2191", "bottom": " \u2193", "both": " \u2195"}.get(
            remap.target_rows, ""
        )
        return f"{sign} oct{arrow}"
    if remap.action == "sustain":
        base = {"both": "Sus", "low": "Sus \u2193", "high": "Sus \u2191"}.get(
            remap.target_rows, "Sus"
        )
        return f"{base} HE" if remap.sustain_mode == "analog" else base
    if remap.action == "cc":
        return f"CC{int(remap.cc)}"
    if remap.action == "pitch_bend":
        return "bend \u2193" if remap.direction == "down" else "bend \u2191"
    if remap.action == "chord_slide":
        return "Slide"
    if remap.action == "velocity_set":
        return f"Vel={int(remap.velocity)}"
    if remap.action == "velocity_delta":
        d = int(remap.velocity_delta)
        sign = f"{_MINUS}{abs(d)}" if d < 0 else f"+{d}"
        arrow = {"top": " \u2191", "bottom": " \u2193", "both": ""}.get(
            remap.target_rows, ""
        )
        return f"Vel {sign}{arrow}"
    if remap.action == "off":
        return "OFF"
    return ""
