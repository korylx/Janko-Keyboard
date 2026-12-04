"""Map normalized key travel (0..1) to MIDI velocity / pressure."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from velocity_sample import clamp_velocity


@dataclass(frozen=True)
class TravelCurve:
    min_vel: int = 1
    max_vel: int = 127
    deadzone: float = 0.02
    curve: str = "linear"

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> TravelCurve:
        block = dict(data or {})
        dead = float(block.get("deadzone", 0.02))
        if dead < 0:
            dead = 0.0
        if dead > 0.5:
            dead = 0.5
        curve = str(block.get("curve", "linear")).strip().lower()
        if curve not in ("linear", "square"):
            curve = "linear"
        return cls(
            min_vel=clamp_velocity(block.get("min", 1)),
            max_vel=clamp_velocity(block.get("max", 127)),
            deadzone=dead,
            curve=curve,
        )

    def normalized_travel(self, travel: float) -> float:
        t = max(0.0, min(1.0, float(travel)))
        if t <= self.deadzone:
            return 0.0
        span = 1.0 - self.deadzone
        if span <= 0:
            return 1.0
        t = (t - self.deadzone) / span
        if self.curve == "square":
            t = t * t
        return max(0.0, min(1.0, t))

    def velocity_from_travel(self, travel: float) -> int:
        t = self.normalized_travel(travel)
        lo = min(self.min_vel, self.max_vel)
        hi = max(self.min_vel, self.max_vel)
        if hi <= lo:
            return clamp_velocity(hi)
        value = lo + t * (hi - lo)
        return clamp_velocity(value)

    def pressure_from_travel(self, travel: float) -> int:
        return self.velocity_from_travel(travel)


def cc127_from_raw_range(
    raw: int,
    raw_min: int,
    raw_max: int,
    curve: TravelCurve,
    *,
    deadzone_raw: int = 0,
) -> int:
    """Map ADC raw to 0..127.

    ``deadzone_raw`` adds to ``raw_min`` in ADC units (rest flutter). Normalized
    ``curve.deadzone`` is optional extra on the 0..1 span (default off for CC).
    """
    from mouse_cc import cc_int

    floor = max(0, int(raw_min)) + max(0, int(deadzone_raw))
    ceiling = max(floor + 1, int(raw_max))
    r = int(raw)
    if r <= floor:
        return 0
    t = max(0.0, min(1.0, (r - floor) / float(ceiling - floor)))
    if curve.deadzone > 0:
        t = curve.normalized_travel(t)
    return cc_int(t * 127.0)


def pitch_bend_from_raw_range(
    raw: int,
    raw_min: int,
    raw_max: int,
    curve: TravelCurve,
    *,
    deadzone_raw: int = 0,
    semitones: float = 2.0,
    direction: int = 1,
) -> int:
    """Map ADC travel to MIDI pitch bend (14-bit). Rest → center; full press → max or min.

    ``semitones`` is ignored (kept for config compatibility). Synths interpret bend range
    themselves — we only send proportional values between center and the bend extremes.
    """
    del semitones  # not part of MIDI; do not scale bend range by "semitone" config
    from mouse_cc import PITCH_CENTER, PITCH_MAX

    t = cc127_from_raw_range(raw, raw_min, raw_max, curve, deadzone_raw=deadzone_raw) / 127.0
    if int(direction) >= 0:
        return PITCH_CENTER + int(t * (PITCH_MAX - PITCH_CENTER))
    return PITCH_CENTER - int(t * PITCH_CENTER)


def pitch_bend_up_from_raw_range(
    raw: int,
    raw_min: int,
    raw_max: int,
    curve: TravelCurve,
    *,
    deadzone_raw: int = 0,
    semitones: float = 2.0,
) -> int:
    """Map ADC to pitch bend upward from center; ``semitones`` at full press (2 = one whole tone)."""
    return pitch_bend_from_raw_range(
        raw,
        raw_min,
        raw_max,
        curve,
        deadzone_raw=deadzone_raw,
        semitones=semitones,
        direction=1,
    )


def raw_to_travel(raw: int, travel_max_raw: int = 4096) -> float:
    if travel_max_raw <= 0:
        return 0.0
    return max(0.0, min(1.0, float(raw) / float(travel_max_raw)))
