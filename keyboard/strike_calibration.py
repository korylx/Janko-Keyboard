"""User strike calibration → MIDI velocity (quantile-map sweep, variance-aware refinement, or endpoints)."""

from __future__ import annotations

import statistics
from dataclasses import dataclass, field
from typing import Any, Sequence

from velocity_sample import clamp_velocity

from strike_estimators import StrikeFeatures

MIN_SWEEP_SAMPLES = 15
MIN_CLUSTER_SAMPLES = 3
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


@dataclass(frozen=True)
class RepeatCluster:
    samples: tuple[float, ...]
    median: float
    spread: float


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


def _percentile(sorted_vals: Sequence[float], q: float) -> float:
    """Linear-interpolated empirical quantile for q in [0.0, 1.0]."""
    n = len(sorted_vals)
    if n == 0:
        return 0.0
    if n == 1:
        return float(sorted_vals[0])
    q = max(0.0, min(1.0, float(q)))
    pos = q * (n - 1)
    lo = int(pos)
    hi = min(n - 1, lo + 1)
    frac = pos - lo
    return float(sorted_vals[lo]) * (1.0 - frac) + float(sorted_vals[hi]) * frac


def _dedupe_monotone_knots(knots: Sequence[StrikeCalibKnot]) -> list[StrikeCalibKnot]:
    if len(knots) <= 2:
        return _sort_knots(list(knots))
    ordered = _sort_knots(list(knots))
    out: list[StrikeCalibKnot] = [ordered[0]]
    for k in ordered[1:-1]:
        if k.signal > out[-1].signal + 1e-6:
            out.append(k)
    last = ordered[-1]
    if last.signal > out[-1].signal + 1e-6:
        out.append(last)
    elif len(out) >= 2:
        out[-1] = StrikeCalibKnot(signal=out[-1].signal, midi=max(out[-1].midi, last.midi))
    return out


def build_knots_quantile_map(
    samples: Sequence[float],
    *,
    midi_lo: int,
    midi_hi: int,
    n_knots: int = 12,
    min_total: int = MIN_SWEEP_SAMPLES,
    p_lo: float = 0.02,
    p_hi: float = 0.98,
) -> SweepBuildResult:
    """CSP-style quantile map: knots at empirical CDF quantiles → rank-preserving MIDI."""
    vals = [float(v) for v in samples if v >= 0.0]
    warnings: list[str] = []
    if len(vals) < min_total:
        return SweepBuildResult(
            knots=[],
            warnings=[f"Need at least {min_total} strikes (have {len(vals)})"],
            bin_signals=[],
        )
    vals.sort()
    p_lo = max(0.0, min(0.2, float(p_lo)))
    p_hi = max(p_lo + 0.1, min(1.0, float(p_hi)))
    sig_lo = _percentile(vals, p_lo)
    sig_hi = _percentile(vals, p_hi)
    if sig_hi - sig_lo <= 1e-6:
        return SweepBuildResult(
            knots=[],
            warnings=["Not enough spread for 2 knots; play softer and harder strikes"],
            bin_signals=[vals],
        )

    nk = max(2, min(int(n_knots), 15))
    lo_m = min(int(midi_lo), int(midi_hi))
    hi_m = max(int(midi_lo), int(midi_hi))
    raw_knots: list[StrikeCalibKnot] = []
    for i in range(nk):
        q = i / (nk - 1)
        p = p_lo + q * (p_hi - p_lo)
        sig = _percentile(vals, p)
        midi = clamp_velocity(lo_m + q * (hi_m - lo_m))
        raw_knots.append(StrikeCalibKnot(signal=sig, midi=midi))

    knots = _dedupe_monotone_knots(raw_knots)
    if len(knots) < 2:
        return SweepBuildResult(
            knots=[],
            warnings=["Not enough spread for 2 knots; play softer and harder strikes"],
            bin_signals=[vals],
        )

    sig_span = knots[-1].signal - knots[0].signal
    if sig_span > 1e-6 and len(knots) >= 2:
        top_gap = knots[-1].signal - knots[-2].signal
        if top_gap / sig_span < 0.05:
            warnings.append("flat top: hardest strikes look saturated")
        max_gap = max(
            knots[i + 1].signal - knots[i].signal for i in range(len(knots) - 1)
        )
        if max_gap / sig_span > 0.45:
            warnings.append("sparse gap in sweep; play a few mid-range strikes")

    return SweepBuildResult(knots=knots, warnings=warnings, bin_signals=[vals])


def build_knots_from_sweep(
    samples: Sequence[float],
    *,
    midi_lo: int,
    midi_hi: int,
    n_bins: int = 12,
    min_total: int = MIN_SWEEP_SAMPLES,
    min_per_bin: int = MIN_SAMPLES_PER_BIN,
) -> SweepBuildResult:
    """Deprecated alias for build_knots_quantile_map (replaces equal-count bins)."""
    del min_per_bin
    return build_knots_quantile_map(
        samples,
        midi_lo=midi_lo,
        midi_hi=midi_hi,
        n_knots=n_bins,
        min_total=min_total,
    )


def summarize_cluster(samples: Sequence[float]) -> RepeatCluster:
    """Compute robust center (median) and spread (half-IQR / MAD) for same-intent repeats."""
    vals = sorted(float(v) for v in samples if v >= 0.0)
    if not vals:
        return RepeatCluster(samples=(), median=0.0, spread=0.0)
    med = float(statistics.median(vals))
    if len(vals) < 2:
        return RepeatCluster(samples=tuple(vals), median=med, spread=0.0)
    q25 = _percentile(vals, 0.25)
    q75 = _percentile(vals, 0.75)
    half_iqr = 0.5 * max(0.0, q75 - q25)
    devs = sorted(abs(v - med) for v in vals)
    mad_scaled = 1.4826 * float(statistics.median(devs))
    spread = max(half_iqr, mad_scaled)
    return RepeatCluster(samples=tuple(vals), median=med, spread=spread)


def merge_overlapping_clusters(
    clusters: Sequence[RepeatCluster],
    *,
    kappa: float = 0.5,
) -> list[RepeatCluster]:
    """Merge adjacent repeat clusters whose centers are within kappa*(sigma_i + sigma_{i+1})."""
    valid = [c for c in clusters if len(c.samples) > 0]
    if len(valid) <= 1:
        return list(valid)
    ordered = sorted(valid, key=lambda c: c.median)
    merged: list[RepeatCluster] = [ordered[0]]
    for nxt in ordered[1:]:
        prev = merged[-1]
        thresh = max(0.0, float(kappa)) * (prev.spread + nxt.spread)
        if abs(nxt.median - prev.median) < thresh:
            merged[-1] = summarize_cluster(prev.samples + nxt.samples)
        else:
            merged.append(nxt)
    return merged


def refine_knots_with_clusters(
    knots: Sequence[StrikeCalibKnot],
    clusters: Sequence[RepeatCluster],
    *,
    midi_lo: int,
    midi_hi: int,
    alpha: float = 1.5,
) -> list[StrikeCalibKnot]:
    """Warp knot MIDI outputs: flatten slope where repeat spread is high, expand where reliable."""
    ordered = _sort_knots(list(knots))
    if len(ordered) < 2:
        return ordered
    merged = merge_overlapping_clusters(clusters)
    if not merged:
        return ordered

    lo_m = min(int(midi_lo), int(midi_hi))
    hi_m = max(int(midi_lo), int(midi_hi))
    total_midi = hi_m - lo_m
    if total_midi <= 0:
        return ordered

    sig_span = max(1e-6, ordered[-1].signal - ordered[0].signal)
    # Reference neighbor gap per cluster for normalizing spread.
    gaps: list[float] = []
    if len(merged) == 1:
        gaps.append(sig_span * 0.5)
    else:
        for i, c in enumerate(merged):
            d_left = c.median - merged[i - 1].median if i > 0 else float("inf")
            d_right = merged[i + 1].median - c.median if i + 1 < len(merged) else float("inf")
            gaps.append(max(1e-6, min(d_left, d_right)))

    seg_weights: list[float] = []
    for i in range(len(ordered) - 1):
        a, b = ordered[i], ordered[i + 1]
        base_dm = max(0.5, float(b.midi - a.midi))
        s_mid = 0.5 * (a.signal + b.signal)
        noise_ratio = 0.0
        for c, gap in zip(merged, gaps):
            band = max(c.spread, 1e-6)
            # Gaussian/triangular proximity to cluster band [median - spread, median + spread].
            dist = abs(s_mid - c.median)
            if dist <= 1.5 * band or (a.signal <= c.median <= b.signal):
                influence = max(0.25, 1.0 - dist / (2.0 * band))
                noise_ratio = max(noise_ratio, influence * (c.spread / gap))
        scale = 1.0 / (1.0 + max(0.0, float(alpha)) * noise_ratio)
        seg_weights.append(base_dm * scale)

    weight_sum = sum(seg_weights)
    if weight_sum <= 1e-9:
        return ordered

    warped: list[StrikeCalibKnot] = [StrikeCalibKnot(signal=ordered[0].signal, midi=lo_m)]
    acc = 0.0
    for i in range(len(ordered) - 2):
        acc += seg_weights[i]
        m = clamp_velocity(lo_m + (acc / weight_sum) * total_midi)
        m = max(warped[-1].midi, min(hi_m, m))
        warped.append(StrikeCalibKnot(signal=ordered[i + 1].signal, midi=m))
    warped.append(StrikeCalibKnot(signal=ordered[-1].signal, midi=hi_m))
    return warped


def bias_knots(
    knots: Sequence[StrikeCalibKnot],
    *,
    gamma: float,
) -> list[StrikeCalibKnot]:
    """CSP-style Stronger (gamma > 1) / Lighter (gamma < 1) curve bias keeping endpoints fixed."""
    ordered = _sort_knots(list(knots))
    if len(ordered) <= 2:
        return ordered
    g = max(0.25, min(4.0, float(gamma)))
    lo_m = ordered[0].midi
    hi_m = ordered[-1].midi
    span = hi_m - lo_m
    if span <= 0:
        return ordered
    out: list[StrikeCalibKnot] = [ordered[0]]
    for k in ordered[1:-1]:
        t = max(0.0, min(1.0, (k.midi - lo_m) / span))
        m = clamp_velocity(lo_m + (t ** g) * span)
        m = max(out[-1].midi, min(hi_m, m))
        out.append(StrikeCalibKnot(signal=k.signal, midi=m))
    out.append(ordered[-1])
    return out


def apply_calibration(features: StrikeFeatures, calib: StrikeCalibration) -> int:
    if not calib.enabled:
        return int(features.velocity)
    return map_calibrated_velocity(strike_signal(features), calib)