"""Hall strike velocity: mean speed since motion onset (motion-anchored segment)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Sequence

from strike_velocity import SampleStrikeCurve

_SAMPLE_PAIR = tuple[float, int]


@dataclass(frozen=True)
class StrikeEstimatorSettings:
    stroke_max_ms: float = 200.0

    @classmethod
    def from_dict(cls, hall: dict[str, Any] | None) -> StrikeEstimatorSettings:
        root = dict(hall or {})
        strike_root = root.get("strike")
        block = dict(strike_root) if isinstance(strike_root, dict) else {}
        stroke_max = float(block.get("stroke_max_ms", 200.0))
        if stroke_max < 2.0:
            stroke_max = 2.0
        return cls(stroke_max_ms=stroke_max)


@dataclass(frozen=True)
class StrikeFeatures:
    velocity: int
    delta_raw: float
    window_ms: float
    speed_raw_per_ms: float
    raw_peak: int
    travel: float
    v_stroke: float
    v_peak: float

    def legacy_tuple(self) -> tuple[int, float, float, float, int, float]:
        return (
            self.velocity,
            self.delta_raw,
            self.window_ms,
            self.speed_raw_per_ms,
            self.raw_peak,
            self.travel,
        )

    def log_suffix(self) -> str:
        return (
            f" v_mean={self.v_stroke:.1f} v_pk={self.v_peak:.1f}/ms"
        )


def _segment_mean_peak(samples: Sequence[_SAMPLE_PAIR]) -> tuple[float, float]:
    if len(samples) < 2:
        return (0.0, 0.0)
    t_first, r_first = samples[0]
    t_last, r_last = samples[-1]
    dt_ms = (t_last - t_first) * 1000.0
    mean = max(0.0, (r_last - r_first) / max(0.5, dt_ms))
    peak = 0.0
    for i in range(1, len(samples)):
        t0, r0 = samples[i - 1]
        t1, r1 = samples[i]
        dt = (t1 - t0) * 1000.0
        if dt <= 0:
            continue
        peak = max(peak, max(0.0, (r1 - r0) / dt))
    return (mean, peak)


def select_segment(
    samples: Sequence[_SAMPLE_PAIR],
    *,
    now: float,
    motion_t0: float,
    motion_rest_raw: int,
    stroke_max_ms: float,
) -> list[_SAMPLE_PAIR]:
    if not samples:
        return [(now, 0)]
    max_s = stroke_max_ms / 1000.0
    if motion_t0 > 0:
        t_start = max(motion_t0, now - max_s)
    else:
        t_start = now - max_s
    seg = [(t, r) for t, r in samples if t_start <= t <= now + 1e-9]
    if motion_t0 <= 0 and motion_rest_raw > 0:
        seg = [(t, r) for t, r in seg if r > motion_rest_raw]
    if not seg:
        last = samples[-1]
        seg = [(now, last[1])]
    if len(seg) < 2 and len(samples) >= 2:
        in_span = [(t, r) for t, r in samples if seg[0][0] <= t <= now + 1e-9]
        if len(in_span) >= 2:
            seg = in_span[-2:]
        else:
            wider = [(t, r) for t, r in samples if t <= now + 1e-9]
            if len(wider) >= 2:
                seg = wider[-2:]
    return seg


def estimate_strike(
    *,
    samples: Sequence[_SAMPLE_PAIR],
    now: float,
    raw_inst: int,
    motion_t0: float,
    motion_rest_raw: int,
    stroke_peak_raw: int,
    scale: int,
    curve: SampleStrikeCurve,
    settings: StrikeEstimatorSettings,
) -> StrikeFeatures:
    del stroke_peak_raw
    seg = select_segment(
        samples,
        now=now,
        motion_t0=motion_t0,
        motion_rest_raw=motion_rest_raw,
        stroke_max_ms=settings.stroke_max_ms,
    )
    raw_lo = min(r for _t, r in seg)
    raw_hi = max(r for _t, r in seg)
    raw_hi = max(raw_hi, raw_inst)
    t_lo = min(t for t, _r in seg)
    dt_ms = max(0.5, (now - t_lo) * 1000.0)
    delta = raw_hi - raw_lo

    mean_s, peak_s = _segment_mean_peak(seg)
    if mean_s <= 0.0 and motion_t0 > 0:
        r_start = motion_rest_raw
        for t, r in samples:
            if t >= motion_t0 - 1e-9:
                r_start = r
                break
        span_ms = (now - motion_t0) * 1000.0
        mean_s = max(0.0, (raw_inst - r_start) / max(0.5, span_ms))
        peak_s = max(peak_s, mean_s)

    vel = int(curve.velocity_from_speed_depth(mean_s, 0.0))
    travel_t = raw_hi / scale if scale else 0.0
    return StrikeFeatures(
        velocity=vel,
        delta_raw=float(delta),
        window_ms=dt_ms,
        speed_raw_per_ms=mean_s,
        raw_peak=int(raw_hi),
        travel=min(1.0, travel_t),
        v_stroke=mean_s,
        v_peak=peak_s,
    )