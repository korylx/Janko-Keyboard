"""Continuous Hall-effect expression bindings (CC and Pitch Bend)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from mpe_chord_slide import he_bottom_threshold
from mouse_cc import PITCH_CENTER
from travel_curve import TravelCurve, cc127_from_raw_range, pitch_bend_from_raw_range


@dataclass
class _HallCcBinding:
    vk: int
    cc_num: int
    channel: int | None
    curve: TravelCurve
    raw_min: int
    deadzone_raw: int = 0
    debug: bool = False
    invert: bool = False
    is_remap_cc: bool = False
    mode: str = "continuous"
    toggle_on: bool = False
    toggle_rearmed: bool = True
    down: bool = False
    stroke_peak: int = 0
    press_ceiling: int = 0
    last_value: int = -1
    frozen_value: int | None = None
    freeze_until: float = 0.0
    freeze_armed_pickup: bool = False


@dataclass
class _HallPitchBinding:
    vk: int
    channel: int | None
    curve: TravelCurve
    raw_min: int
    deadzone_raw: int = 0
    semitones: float = 2.0
    direction: int = 1
    fixed_bend: bool = False
    debug: bool = False
    down: bool = False
    stroke_peak: int = 0
    press_ceiling: int = 0
    last_pitch: int = -1


def hall_cc_binding_from_config(
    block: dict | None,
    vk: int,
    default_cc: int,
    vel_block: dict,
    *,
    hall_rest_raw: int,
    continuous_deadzone: float,
) -> _HallCcBinding | None:
    cfg = dict(block or {})
    if not cfg.get("enabled", False):
        return None
    ch = cfg.get("channel")
    channel = None if ch in (None, "null") else int(ch)
    raw_min = cfg.get("raw_min")
    rest = hall_rest_raw if raw_min in (None, "null") else max(0, int(raw_min))
    dz_cfg = cfg.get("deadzone_raw")
    if dz_cfg in (None, "null"):
        deadzone_raw = max(0, hall_rest_raw + 6)
    else:
        deadzone_raw = max(0, int(dz_cfg))
    norm_dead = float(cfg.get("deadzone", continuous_deadzone))
    curve = TravelCurve.from_dict({**vel_block, "deadzone": norm_dead})
    return _HallCcBinding(
        vk=vk,
        cc_num=int(cfg.get("cc", default_cc)),
        channel=channel,
        curve=curve,
        raw_min=rest,
        deadzone_raw=deadzone_raw,
        debug=bool(cfg.get("debug", False)),
        invert=bool(cfg.get("invert", False)),
    )


def hall_cc_value(binding: _HallCcBinding, value: int) -> int:
    v = max(0, min(127, int(value)))
    return 127 - v if binding.invert else v


def hall_binding_set_down(
    binding: _HallCcBinding | _HallPitchBinding, hall_analog: Any
) -> None:
    binding.down = True
    _t, raw, _slot = hall_analog.read_travel_detail(binding.vk)
    binding.stroke_peak = max(0, raw)
    scale = hall_analog.travel_scale_max()
    effective_floor = binding.raw_min + binding.deadzone_raw
    binding.press_ceiling = max(
        he_bottom_threshold(scale, effective_floor), effective_floor + 200
    )
    hall_analog.set_key_pressed(binding.vk, True)


def hall_binding_release(
    binding: _HallCcBinding | _HallPitchBinding, hall_analog: Any
) -> None:
    binding.down = False
    binding.stroke_peak = 0
    binding.press_ceiling = 0
    if hall_analog is not None:
        hall_analog.set_key_pressed(binding.vk, False)


def _binding_raw_bounds(
    binding: _HallCcBinding | _HallPitchBinding, raw: int
) -> tuple[int, int, int]:
    binding.stroke_peak = max(binding.stroke_peak, raw)
    effective_floor = binding.raw_min + binding.deadzone_raw
    raw_max = max(binding.press_ceiling, effective_floor + 1)
    return binding.raw_min, effective_floor, raw_max


def compute_cc_for_binding(
    binding: _HallCcBinding, raw: int, release_raw: int
) -> tuple[int, int]:
    """Return ``(mapped_cc, effective_floor)`` for ``raw``."""
    raw_min, effective_floor, raw_max = _binding_raw_bounds(binding, raw)
    if raw <= release_raw or raw <= effective_floor:
        value = 0
    else:
        value = cc127_from_raw_range(
            raw, raw_min, raw_max, binding.curve, deadzone_raw=binding.deadzone_raw
        )
    return hall_cc_value(binding, value), effective_floor


def compute_pitch_semitones_for_binding(
    binding: _HallPitchBinding, raw: int, release_raw: int
) -> tuple[float, int]:
    """Return ``(signed_semitones, effective_floor)`` for ``raw``."""
    raw_min, effective_floor, raw_max = _binding_raw_bounds(binding, raw)
    if raw <= release_raw or raw <= effective_floor:
        return 0.0, effective_floor
    floor = max(0, int(raw_min)) + max(0, int(binding.deadzone_raw))
    ceiling = max(floor + 1, int(raw_max))
    r = int(raw)
    if r <= floor:
        return 0.0, effective_floor
    t = max(0.0, min(1.0, (r - floor) / float(ceiling - floor)))
    t = binding.curve.normalized_travel(t)
    signed = float(binding.direction) * float(binding.semitones) * t
    return signed, effective_floor


def compute_pitch_for_binding(
    binding: _HallPitchBinding, raw: int, release_raw: int
) -> tuple[int, int]:
    """Return ``(pitch_14bit, effective_floor)`` for ``raw``."""
    raw_min, effective_floor, raw_max = _binding_raw_bounds(binding, raw)
    if raw <= release_raw or raw <= effective_floor:
        return PITCH_CENTER, effective_floor
    pitch = pitch_bend_from_raw_range(
        raw,
        raw_min,
        raw_max,
        binding.curve,
        deadzone_raw=binding.deadzone_raw,
        semitones=binding.semitones,
        direction=binding.direction,
    )
    return pitch, effective_floor
