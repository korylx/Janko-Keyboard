"""User soft/hard strike calibration → MIDI velocity."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from velocity_sample import clamp_velocity

from strike_estimators import StrikeFeatures


@dataclass
class StrikeCalibration:
    enabled: bool = False
    midi_soft: int = 45
    midi_hard: int = 108
    signal_soft: float = 0.0
    signal_hard: float = 50.0
    ready_hint: str = ""

    def ready(self) -> bool:
        return self.signal_hard > self.signal_soft + 1e-3

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> StrikeCalibration:
        block = dict(data or {})
        return cls(
            enabled=bool(block.get("enabled", False)),
            midi_soft=clamp_velocity(block.get("midi_soft", 45)),
            midi_hard=clamp_velocity(block.get("midi_hard", 108)),
            signal_soft=float(block.get("signal_soft", 0.0)),
            signal_hard=float(block.get("signal_hard", 50.0)),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "enabled": bool(self.enabled),
            "midi_soft": int(clamp_velocity(self.midi_soft)),
            "midi_hard": int(clamp_velocity(self.midi_hard)),
            "signal_soft": round(float(self.signal_soft), 3),
            "signal_hard": round(float(self.signal_hard), 3),
        }


def strike_signal(features: StrikeFeatures) -> float:
    """Calibration axis: mean stroke speed (raw/ms)."""
    return max(float(features.speed_raw_per_ms), float(features.v_stroke))


def map_calibrated_velocity(signal: float, calib: StrikeCalibration) -> int:
    if not calib.ready():
        lo = min(calib.midi_soft, calib.midi_hard)
        hi = max(calib.midi_soft, calib.midi_hard)
        return clamp_velocity((lo + hi) // 2)
    lo_s = float(calib.signal_soft)
    hi_s = float(calib.signal_hard)
    span = hi_s - lo_s
    t = (float(signal) - lo_s) / span
    if t < 0.0:
        t = 0.0
    elif t > 1.0:
        t = 1.0
    midi_lo = min(calib.midi_soft, calib.midi_hard)
    midi_hi = max(calib.midi_soft, calib.midi_hard)
    return clamp_velocity(midi_lo + t * (midi_hi - midi_lo))


def apply_calibration(features: StrikeFeatures, calib: StrikeCalibration) -> int:
    if not calib.enabled:
        return int(features.velocity)
    return map_calibrated_velocity(strike_signal(features), calib)