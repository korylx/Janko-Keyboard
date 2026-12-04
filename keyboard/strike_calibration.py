"""User strike calibration → MIDI velocity (linear endpoints or binned sweep knots)."""

from __future__ import annotations

import statistics
from dataclasses import dataclass, field
from typing import Any, Sequence

from velocity_sample import clamp_velocity

from strike_estimators import StrikeFeatures

MIN_SWEEP_SAMPLES = 15
MIN_SAMPLES_PER_BIN = 3


@dataclass(frozen=True)
class StrikeCalibKnot:
    signal: float
    midi: int


@dataclass
class SweepBuildResult:
    knots: list[StrikeCalibKnot]
    warnings: list[str]
    bin_signals: list[list[float]]


@dataclass
class StrikeCalibration:
    enabled: bool = False
    midi_soft: int = 45
    midi_hard: int = 108
    signal_soft: float = 0.0
    signal_hard: float = 50.0
    knots: list[StrikeCalibKnot] = field(default_factory=list)
    ready_hint: str = ""

    def ready(self) -> bool:
        if len(self.knots) >= 2:
            return True
        return self.signal_hard > self.signal_soft + 1e-3

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> StrikeCalibration:
        block = dict(data or {})
        knots_raw = block.get("knots")
        knots: list[StrikeCalibKnot] = []
        if isinstance(knots_raw, list):
            for item in knots_raw:
                if not isinstance(item, dict):
                    continue
                try:
                    knots.append(
                        StrikeCalibKnot(
                            signal=float(item["signal"]),
                            midi=clamp_velocity(item.get("midi", 64)),
                        )
                    )
                except (KeyError, TypeError, ValueError):
                    continue
        knots = _sort_knots(knots)
        midi_soft = clamp_velocity(block.get("midi_soft", 45))
        midi_hard = clamp_velocity(block.get("midi_hard", 108))
        signal_soft = float(block.get("signal_soft", 0.0))
        signal_hard = float(block.get("signal_hard", 50.0))
        if len(knots) < 2:
            lo_m = min(midi_soft, midi_hard)
            hi_m = max(midi_soft, midi_hard)
            if signal_hard > signal_soft + 1e-3:
                knots = [
                    StrikeCalibKnot(signal=signal_soft, midi=lo_m),
                    StrikeCalibKnot(signal=signal_hard, midi=hi_m),
                ]
        cal = cls(
            enabled=bool(block.get("enabled", False)),
            midi_soft=midi_soft,
            midi_hard=midi_hard,
            signal_soft=signal_soft,
            signal_hard=signal_hard,
            knots=knots,
        )
        cal._sync_legacy_signals_from_knots()
        return cal

    def _sync_legacy_signals_from_knots(self) -> None:
        if len(self.knots) >= 2:
            self.signal_soft = float(self.knots[0].signal)
            self.signal_hard = float(self.knots[-1].signal)

    def set_knots(self, knots: Sequence[StrikeCalibKnot]) -> None:
        self.knots = _sort_knots(list(knots))
        self._sync_legacy_signals_from_knots()

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "enabled": bool(self.enabled),
            "midi_soft": int(clamp_velocity(self.midi_soft)),
            "midi_hard": int(clamp_velocity(self.midi_hard)),
            "signal_soft": round(float(self.signal_soft), 3),
            "signal_hard": round(float(self.signal_hard), 3),
        }
        if self.knots:
            out["knots"] = [
                {"signal": round(float(k.signal), 3), "midi": int(clamp_velocity(k.midi))}
                for k in self.knots
            ]
        return out


def _sort_knots(knots: list[StrikeCalibKnot]) -> list[StrikeCalibKnot]:
    return sorted(knots, key=lambda k: k.signal)


def strike_signal(features: StrikeFeatures) -> float:
    """Calibration axis: mean stroke speed (raw/ms)."""
    return max(float(features.speed_raw_per_ms), float(features.v_stroke))


def map_calibrated_velocity(signal: float, calib: StrikeCalibration) -> int:
    knots = calib.knots
    if len(knots) >= 2:
        return _map_piecewise_linear(signal, knots)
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


def _map_piecewise_linear(signal: float, knots: Sequence[StrikeCalibKnot]) -> int:
    if not knots:
        return 64
    s = float(signal)
    if s <= knots[0].signal:
        return clamp_velocity(knots[0].midi)
    if s >= knots[-1].signal:
        return clamp_velocity(knots[-1].midi)
    for i in range(len(knots) - 1):
        a, b = knots[i], knots[i + 1]
        if a.signal <= s <= b.signal + 1e-12:
            span = b.signal - a.signal
            if span <= 1e-9:
                return clamp_velocity(b.midi)
            t = (s - a.signal) / span
            return clamp_velocity(a.midi + t * (b.midi - a.midi))
    return clamp_velocity(knots[-1].midi)


def _median(vals: Sequence[float]) -> float:
    if not vals:
        return 0.0
    return float(statistics.median(vals))


def _split_equal_count(sorted_vals: list[float], n_bins: int) -> list[list[float]]:
    n = len(sorted_vals)
    if n_bins < 1:
        return [sorted_vals]
    bins: list[list[float]] = []
    start = 0
    for i in range(n_bins):
        end = start + (n - start) // (n_bins - i)
        chunk = sorted_vals[start:end]
        if chunk:
            bins.append(chunk)
        start = end
    return bins


def _merge_small_bins(bins: list[list[float]], min_count: int) -> list[list[float]]:
    if not bins:
        return []
    out: list[list[float]] = []
    pending: list[float] = []
    for b in bins:
        pending.extend(b)
        if len(pending) >= min_count:
            out.append(pending)
            pending = []
    if pending:
        if out:
            out[-1].extend(pending)
        else:
            out.append(pending)
    return out


def build_knots_from_sweep(
    samples: Sequence[float],
    *,
    midi_lo: int,
    midi_hi: int,
    n_bins: int = 7,
    min_total: int = MIN_SWEEP_SAMPLES,
    min_per_bin: int = MIN_SAMPLES_PER_BIN,
) -> SweepBuildResult:
    """Equal-count bins on sorted signals → median signal, evenly spaced MIDI."""
    vals = [float(v) for v in samples if v >= 0.0]
    warnings: list[str] = []
    if len(vals) < min_total:
        return SweepBuildResult(
            knots=[],
            warnings=[f"Need at least {min_total} strikes (have {len(vals)})"],
            bin_signals=[],
        )
    vals.sort()
    n_bins = max(2, min(int(n_bins), 9))
    raw_bins = _split_equal_count(vals, n_bins)
    merged = _merge_small_bins(raw_bins, min_per_bin)
    if len(merged) < 2:
        return SweepBuildResult(
            knots=[],
            warnings=["Not enough spread for 2 bins; play softer and harder strikes"],
            bin_signals=merged,
        )
    lo_m = min(midi_lo, midi_hi)
    hi_m = max(midi_lo, midi_hi)
    nb = len(merged)
    knots: list[StrikeCalibKnot] = []
    for i, bin_vals in enumerate(merged):
        if nb == 1:
            t = 0.5
        else:
            t = i / (nb - 1)
        midi = clamp_velocity(lo_m + t * (hi_m - lo_m))
        knots.append(StrikeCalibKnot(signal=_median(bin_vals), midi=midi))

    knots = _sort_knots(knots)
    sig_span = knots[-1].signal - knots[0].signal
    if sig_span > 1e-6 and len(knots) >= 2:
        top_gap = knots[-1].signal - knots[-2].signal
        if top_gap / sig_span < 0.05:
            warnings.append("flat top: hardest bins look saturated")
    for i, bin_vals in enumerate(merged):
        if len(bin_vals) < 2:
            continue
        try:
            q = statistics.quantiles(bin_vals, n=4, method="inclusive")
            iqr = q[2] - q[0]
        except statistics.StatisticsError:
            iqr = max(bin_vals) - min(bin_vals)
        if sig_span > 1e-6 and iqr / sig_span > 0.35:
            warnings.append(f"wide bin {i + 1}: inconsistent strikes in that band")

    return SweepBuildResult(knots=knots, warnings=warnings, bin_signals=merged)


def apply_calibration(features: StrikeFeatures, calib: StrikeCalibration) -> int:
    if not calib.enabled:
        return int(features.velocity)
    return map_calibrated_velocity(strike_signal(features), calib)