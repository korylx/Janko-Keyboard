"""Stateful strike-calibration workflow controller (sweep, clusters, knots, bias)."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import Any

from strike_calibration import (
    MIN_CLUSTER_SAMPLES,
    MIN_SWEEP_SAMPLES,
    RepeatCluster,
    StrikeCalibKnot,
    StrikeCalibration,
    apply_calibration,
    bias_knots,
    build_knots_quantile_map,
    refine_knots_with_clusters,
    strike_signal,
    summarize_cluster,
)
from strike_estimators import StrikeFeatures
from velocity_sample import clamp_velocity


class StrikeCalibrationController:
    """Manages interactive strike calibration state and curve updates."""

    def __init__(
        self,
        calib_block: dict[str, Any],
        *,
        on_persist: Callable[[StrikeCalibration], None],
    ) -> None:
        self.calibration = StrikeCalibration.from_dict(calib_block)
        self._on_persist = on_persist
        self._capture: str | None = None
        self.sweep_active = False
        self._sweep_samples: list[float] = []
        self._sweep_bin_count = 12
        self._base_knots: list[StrikeCalibKnot] = list(self.calibration.knots)
        self.cluster_active = False
        self._cluster_samples: list[float] = []
        self._clusters: list[RepeatCluster] = []

    def midi_velocity(self, features: StrikeFeatures) -> int:
        self._consume_capture(features)
        return apply_calibration(features, self.calibration)

    def _consume_capture(self, features: StrikeFeatures) -> None:
        sig = strike_signal(features)
        which = self._capture
        unit = " raw/ms"
        if which in ("soft", "hard"):
            if which == "soft":
                self.calibration.signal_soft = sig
            else:
                self.calibration.signal_hard = sig
            self.calibration.ready_hint = f"{which}={sig:.2f}{unit}"
            self._capture = None
            self._sync_two_knots()
            self._on_persist(self.calibration)
        if self.sweep_active:
            self._sweep_samples.append(sig)
            if len(self._sweep_samples) > 256:
                self._sweep_samples.pop(0)
            n = len(self._sweep_samples)
            self.calibration.ready_hint = (
                f"sweep {n}/{MIN_SWEEP_SAMPLES}…"
                if n < MIN_SWEEP_SAMPLES
                else f"sweep {n} — Finish when ready"
            )
        if self.cluster_active:
            self._cluster_samples.append(sig)
            if len(self._cluster_samples) > 64:
                self._cluster_samples.pop(0)
            n = len(self._cluster_samples)
            self.calibration.ready_hint = (
                f"cluster {n}/{MIN_CLUSTER_SAMPLES}…"
                if n < MIN_CLUSTER_SAMPLES
                else f"cluster {n} — Finish when ready"
            )

    def _sync_two_knots(self) -> None:
        lo_s = float(self.calibration.signal_soft)
        hi_s = float(self.calibration.signal_hard)
        if hi_s <= lo_s + 1e-3:
            return
        midi_lo = min(self.calibration.midi_soft, self.calibration.midi_hard)
        midi_hi = max(self.calibration.midi_soft, self.calibration.midi_hard)
        self.calibration.set_knots(
            [
                StrikeCalibKnot(signal=lo_s, midi=midi_lo),
                StrikeCalibKnot(signal=hi_s, midi=midi_hi),
            ]
        )

    def request_capture(self, which: str) -> None:
        w = str(which).strip().lower()
        if w not in ("soft", "hard"):
            return
        self._capture = w
        self.calibration.ready_hint = f"Play one {w} strike…"

    def set_enabled(self, enabled: bool) -> None:
        self.calibration.enabled = bool(enabled)
        self._on_persist(self.calibration)

    def set_midi(self, *, midi_soft: int, midi_hard: int) -> None:
        self.calibration.midi_soft = clamp_velocity(midi_soft)
        self.calibration.midi_hard = clamp_velocity(midi_hard)
        if self.calibration.ready() and len(self.calibration.knots) == 2:
            self._sync_two_knots()
        self._on_persist(self.calibration)

    def start_sweep(self, *, n_bins: int = 12) -> None:
        self.sweep_active = True
        self.cluster_active = False
        self._sweep_samples.clear()
        self._sweep_bin_count = max(2, min(15, int(n_bins)))
        self._capture = None
        self.calibration.ready_hint = (
            f"Play freely soft→hard ({MIN_SWEEP_SAMPLES}+ notes)…"
        )

    def finish_sweep(self) -> str:
        self.sweep_active = False
        midi_lo = int(self.calibration.midi_soft)
        midi_hi = int(self.calibration.midi_hard)
        result = build_knots_quantile_map(
            self._sweep_samples,
            midi_lo=midi_lo,
            midi_hi=midi_hi,
            n_knots=self._sweep_bin_count,
        )
        if result.knots:
            self._base_knots = list(result.knots)
            knots = result.knots
            if self._clusters:
                knots = refine_knots_with_clusters(
                    knots, self._clusters, midi_lo=midi_lo, midi_hi=midi_hi
                )
            self.calibration.set_knots(knots)
            self.calibration.enabled = True
            hint = f"quantile OK: {len(knots)} knots"
            if self._clusters:
                hint = f"{hint} + {len(self._clusters)} cluster(s)"
            if result.warnings:
                hint = f"{hint} — {'; '.join(result.warnings)}"
            self.calibration.ready_hint = hint
            self._on_persist(self.calibration)
            return hint
        err = "; ".join(result.warnings) if result.warnings else "sweep failed"
        self.calibration.ready_hint = err
        return err

    def start_cluster(self) -> None:
        self.cluster_active = True
        self.sweep_active = False
        self._cluster_samples.clear()
        self._capture = None
        self.calibration.ready_hint = (
            f"Repeat same dynamic ({MIN_CLUSTER_SAMPLES}+ notes)…"
        )

    def finish_cluster(self) -> str:
        self.cluster_active = False
        if len(self._cluster_samples) < MIN_CLUSTER_SAMPLES:
            err = (
                f"Need at least {MIN_CLUSTER_SAMPLES} repeats "
                f"(have {len(self._cluster_samples)})"
            )
            self.calibration.ready_hint = err
            return err
        cluster = summarize_cluster(self._cluster_samples)
        self._clusters.append(cluster)
        self._cluster_samples.clear()
        base = self._base_knots or list(self.calibration.knots)
        if len(base) >= 2:
            refined = refine_knots_with_clusters(
                base,
                self._clusters,
                midi_lo=int(self.calibration.midi_soft),
                midi_hi=int(self.calibration.midi_hard),
            )
            self.calibration.set_knots(refined)
            self.calibration.enabled = True
            self._on_persist(self.calibration)
        hint = (
            f"{len(self._clusters)} cluster(s): "
            f"μ={cluster.median:.1f}, σ={cluster.spread:.1f}"
        )
        self.calibration.ready_hint = hint
        return hint

    def clear_clusters(self) -> None:
        self.cluster_active = False
        self._cluster_samples.clear()
        self._clusters.clear()
        if len(self._base_knots) >= 2:
            self.calibration.set_knots(self._base_knots)
            self._on_persist(self.calibration)
        self.calibration.ready_hint = "clusters cleared"

    def bias(self, direction: str) -> None:
        if len(self.calibration.knots) < 2:
            self.calibration.ready_hint = "Run sweep first to bias curve"
            return
        d = str(direction).strip().lower()
        gamma = {"lighter": 0.85, "stronger": 1.18}.get(d)
        if gamma is None:
            return
        biased = bias_knots(self.calibration.knots, gamma=gamma)
        self._base_knots = list(biased)
        self.calibration.set_knots(biased)
        self.calibration.ready_hint = f"biased {d}"
        self._on_persist(self.calibration)

    def set_knots(self, knots: Sequence[tuple[float, int]]) -> None:
        pts = sorted((float(s), clamp_velocity(m)) for s, m in knots)
        if len(pts) < 2:
            return
        monotone: list[StrikeCalibKnot] = []
        for s, m in pts:
            if monotone:
                if s <= monotone[-1].signal + 1e-3:
                    s = monotone[-1].signal + 1e-3
                if m < monotone[-1].midi:
                    m = monotone[-1].midi
            monotone.append(StrikeCalibKnot(signal=s, midi=m))
        self._base_knots = list(monotone)
        self.calibration.set_knots(monotone)
        self.calibration.enabled = True
        self.calibration.ready_hint = f"manual curve: {len(monotone)} knots"
        self._on_persist(self.calibration)

    def cancel_sweep(self) -> None:
        self.sweep_active = False
        self._sweep_samples.clear()
        self.calibration.ready_hint = ""

    def sweep_samples(self) -> tuple[float, ...]:
        return tuple(self._sweep_samples)

    def cluster_samples_count(self) -> int:
        return len(self._cluster_samples)

    def cluster_summaries(self) -> tuple[tuple[float, float], ...]:
        return tuple((float(c.median), float(c.spread)) for c in self._clusters)
