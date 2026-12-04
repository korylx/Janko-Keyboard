"""Velocity modes: fixed level, Gaussian humanize, Alt/Ctrl hold deltas, Shift level steps."""

from __future__ import annotations

import random
from dataclasses import dataclass
from typing import Any, Literal


def clamp_velocity(value: float | int) -> int:
    return max(1, min(127, int(round(float(value)))))


@dataclass(frozen=True)
class FixedVelocity:
    default: int

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> FixedVelocity:
        return cls(default=clamp_velocity(data.get("default", 80)))


@dataclass(frozen=True)
class HumanizeVelocity:
    mean: int
    sd: float
    correlation: float

    @classmethod
    def from_dict(cls, data: dict[str, Any], fallback_mean: int) -> HumanizeVelocity:
        mean = clamp_velocity(data.get("mean", data.get("default", fallback_mean)))
        sd = float(data.get("sd", data.get("spread", 10.0)))
        if sd < 0:
            sd = 0.0
        corr = float(data.get("correlation", 0.0))
        corr = max(0.0, min(0.99, corr))
        return cls(mean=mean, sd=sd, correlation=corr)


@dataclass(frozen=True)
class AltHoldDelta:
    """Added to base level while Alt or Ctrl is held (per row scope in hook)."""

    left: int
    right: int

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> AltHoldDelta:
        return cls(
            left=int(data.get("left_alt_delta", data.get("left_alt", -12))),
            right=int(data.get("right_alt_delta", data.get("right_alt", 12))),
        )


@dataclass(frozen=True)
class ShiftVelocitySteps:
    left_increment: int
    right_increment: int

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ShiftVelocitySteps:
        left = int(
            data.get(
                "left_shift_increment",
                data.get("left_shift_step", data.get("left_alt_increment", -12)),
            )
        )
        right = int(
            data.get(
                "right_shift_increment",
                data.get("right_shift_step", data.get("right_alt_increment", 12)),
            )
        )
        return cls(left_increment=left, right_increment=right)


class VelocityModel:
    """Samples or resolves MIDI note-on velocity from config."""

    def __init__(
        self,
        mode: str,
        fixed: FixedVelocity,
        humanize: HumanizeVelocity,
        alt_hold: AltHoldDelta,
        shift_steps: ShiftVelocitySteps,
        level: int,
        presets: list[int] | None = None,
    ) -> None:
        self.mode = mode
        self.fixed = fixed
        self.humanize = humanize
        self.alt_hold = alt_hold
        self.shift_steps = shift_steps
        self.presets: list[int] = list(presets or [])
        self._level = level
        self._last_deviation: float = 0.0

    @classmethod
    def from_config(cls, raw: dict[str, Any] | None) -> VelocityModel:
        data = dict(raw or {})
        fixed_block = data.get("fixed")
        humanize_block = data.get("humanize")
        if isinstance(fixed_block, dict):
            fixed = FixedVelocity.from_dict(fixed_block)
        else:
            fixed = FixedVelocity.from_dict(data)
        fallback_mean = fixed.default
        if isinstance(humanize_block, dict):
            humanize = HumanizeVelocity.from_dict(humanize_block, fallback_mean)
        else:
            humanize = HumanizeVelocity.from_dict({}, fallback_mean)
        alt_hold = AltHoldDelta.from_dict(data)
        shift_steps = ShiftVelocitySteps.from_dict(data)
        mode = str(data.get("mode", "humanize")).strip().lower()
        if mode not in ("fixed", "humanize"):
            mode = "humanize"
        if mode == "humanize":
            initial = humanize.mean
        else:
            initial = fixed.default
        raw_presets = data.get("presets", [])
        presets: list[int] = []
        if isinstance(raw_presets, list):
            presets = [clamp_velocity(p) for p in raw_presets[:6]]
        return cls(
            mode=mode,
            fixed=fixed,
            humanize=humanize,
            alt_hold=alt_hold,
            shift_steps=shift_steps,
            level=clamp_velocity(initial),
            presets=presets,
        )

    @property
    def level(self) -> int:
        return self._level

    def set_base_level(self, value: int) -> int:
        self._level = clamp_velocity(value)
        self._last_deviation = 0.0
        return self._level

    def nudge_shift(self, side: Literal["left", "right"]) -> int:
        delta = (
            self.shift_steps.left_increment
            if side == "left"
            else self.shift_steps.right_increment
        )
        self._level = clamp_velocity(self._level + delta)
        return self._level

    @staticmethod
    def hold_delta_from_modifiers(
        left: bool, right: bool, deltas: AltHoldDelta
    ) -> int:
        if right:
            return deltas.right
        if left:
            return deltas.left
        return 0

    def effective_mean(self, hold_delta: int = 0) -> int:
        return clamp_velocity(self._level + hold_delta)

    def sample(self, *, hold_delta: int = 0) -> int:
        mean = float(self._level + hold_delta)
        if self.mode == "fixed":
            return clamp_velocity(mean)
        sd = self.humanize.sd
        if sd <= 0:
            return clamp_velocity(mean)
        rho = self.humanize.correlation
        if rho > 0:
            innovation = random.gauss(0.0, sd)
            self._last_deviation = rho * self._last_deviation + (1.0 - rho) * innovation
            deviation = self._last_deviation
        else:
            deviation = random.gauss(0.0, sd)
        return clamp_velocity(mean + deviation)
