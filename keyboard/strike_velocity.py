"""Note-on velocity from recent raw delta (speed) and depth past actuation."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from velocity_sample import clamp_velocity

if TYPE_CHECKING:
    from strike_estimators import StrikeEstimatorSettings


@dataclass(frozen=True)
class SampleStrikeCurve:
    """Harder = faster raw rise over a short window + deeper past actuation_raw."""

    min_vel: int = 1
    max_vel: int = 127
    window_ms: float = 12.0
    actuation_raw: int = 80
    speed_raw_per_ms_full: float = 35.0
    speed_weight: float = 1.0
    depth_weight: float = 0.0  # ignored at note-on; kept for config compat

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None, *, hall: dict[str, Any] | None = None) -> SampleStrikeCurve:
        block = dict(data or {})
        root = dict(hall or {})
        act = int(root.get("actuation_raw", block.get("actuation_raw", 80)))
        window = float(root.get("strike_window_ms", block.get("strike_window_ms", 12.0)))
        speed_full = float(
            root.get("speed_raw_per_ms_full", block.get("speed_raw_per_ms_full", 35.0))
        )
        if window < 2.0:
            window = 2.0
        if speed_full < 1.0:
            speed_full = 1.0
        sw = float(block.get("speed_weight", 1.0))
        dw = float(block.get("depth_weight", 0.0))
        total = sw + dw
        if total <= 0:
            sw, dw = 1.0, 0.0
        else:
            sw, dw = sw / total, dw / total
        return cls(
            min_vel=clamp_velocity(block.get("min", 1)),
            max_vel=clamp_velocity(block.get("max", 127)),
            window_ms=window,
            actuation_raw=max(1, act),
            speed_raw_per_ms_full=speed_full,
            speed_weight=sw,
            depth_weight=dw,
        )

    def velocity_from_speed_depth(self, speed_raw_per_ms: float, depth_norm: float) -> int:
        speed_norm = min(1.0, max(0.0, speed_raw_per_ms / self.speed_raw_per_ms_full))
        depth_norm = min(1.0, max(0.0, depth_norm))
        combined = self.speed_weight * speed_norm + self.depth_weight * depth_norm
        lo = min(self.min_vel, self.max_vel)
        hi = max(self.min_vel, self.max_vel)
        return clamp_velocity(lo + combined * (hi - lo))


@dataclass(frozen=True)
class HallStrikeConfig:
    """MIDI strike curve plus optional motion-anchored estimator (hall_effect.strike)."""

    curve: SampleStrikeCurve
    estimator: StrikeEstimatorSettings  # noqa: F821

    @classmethod
    def from_dict(
        cls,
        data: dict[str, Any] | None,
        *,
        hall: dict[str, Any] | None = None,
    ) -> HallStrikeConfig:
        from strike_estimators import StrikeEstimatorSettings

        return cls(
            curve=SampleStrikeCurve.from_dict(data, hall=hall),
            estimator=StrikeEstimatorSettings.from_dict(hall),
        )

    def __getattr__(self, name: str) -> Any:
        """Delegate curve fields for callers that still use _strike_curve.window_ms etc."""
        return getattr(self.curve, name)
