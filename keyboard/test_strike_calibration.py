import unittest

from strike_calibration import (
    StrikeCalibKnot,
    StrikeCalibration,
    bias_knots,
    build_knots_from_sweep,
    build_knots_quantile_map,
    map_calibrated_velocity,
    merge_overlapping_clusters,
    refine_knots_with_clusters,
    strike_signal,
    summarize_cluster,
)
from strike_estimators import StrikeFeatures


def _features(**kwargs: float) -> StrikeFeatures:
    base = dict(
        velocity=80,
        delta_raw=10.0,
        window_ms=8.0,
        speed_raw_per_ms=20.0,
        raw_peak=200,
        travel=0.5,
        v_stroke=20.0,
        v_peak=25.0,
    )
    base.update(kwargs)
    return StrikeFeatures(**base)  # type: ignore[arg-type]


class TestStrikeCalibration(unittest.TestCase):
    def test_signal_uses_mean_speed(self) -> None:
        f = _features(speed_raw_per_ms=10.0, v_stroke=22.0)
        self.assertEqual(strike_signal(f), 22.0)

    def test_map_endpoints_linear_legacy(self) -> None:
        calib = StrikeCalibration(
            enabled=True,
            midi_soft=50,
            midi_hard=100,
            signal_soft=10.0,
            signal_hard=30.0,
            knots=[],
        )
        self.assertEqual(map_calibrated_velocity(10.0, calib), 50)
        self.assertEqual(map_calibrated_velocity(30.0, calib), 100)

    def test_piecewise_map_mid_segment(self) -> None:
        calib = StrikeCalibration(
            knots=[
                StrikeCalibKnot(signal=10.0, midi=40),
                StrikeCalibKnot(signal=20.0, midi=80),
                StrikeCalibKnot(signal=30.0, midi=120),
            ]
        )
        self.assertEqual(map_calibrated_velocity(5.0, calib), 40)
        self.assertEqual(map_calibrated_velocity(35.0, calib), 120)
        mid = map_calibrated_velocity(20.0, calib)
        self.assertEqual(mid, 80)
        between = map_calibrated_velocity(15.0, calib)
        self.assertGreater(between, 40)
        self.assertLess(between, 80)

    def test_from_dict_migrates_soft_hard_to_knots(self) -> None:
        cal = StrikeCalibration.from_dict(
            {
                "midi_soft": 44,
                "midi_hard": 110,
                "signal_soft": 8.0,
                "signal_hard": 40.0,
            }
        )
        self.assertEqual(len(cal.knots), 2)
        self.assertAlmostEqual(cal.knots[0].signal, 8.0)
        self.assertEqual(cal.knots[0].midi, 44)

    def test_build_knots_from_sweep_monotone(self) -> None:
        samples = [10 + i * 2 + (0.3 if i % 2 else -0.2) for i in range(24)]
        result = build_knots_from_sweep(
            samples, midi_lo=50, midi_hi=100, n_bins=5
        )
        self.assertGreaterEqual(len(result.knots), 2)
        signals = [k.signal for k in result.knots]
        self.assertEqual(signals, sorted(signals))
        midis = [k.midi for k in result.knots]
        self.assertEqual(midis, sorted(midis))

    def test_build_knots_rejects_short_session(self) -> None:
        result = build_knots_from_sweep([1.0, 2.0], midi_lo=1, midi_hi=127, n_bins=5)
        self.assertEqual(result.knots, [])
        self.assertTrue(result.warnings)

    def test_quantile_map_ignores_single_extreme_outlier(self) -> None:
        samples = [5.0 + i * 1.0 for i in range(60)] + [500.0]
        result = build_knots_quantile_map(
            samples, midi_lo=20, midi_hi=120, n_knots=7
        )
        self.assertGreaterEqual(len(result.knots), 5)
        self.assertLess(result.knots[-1].signal, 100.0)
        self.assertEqual(result.knots[0].midi, 20)
        self.assertEqual(result.knots[-1].midi, 120)

    def test_quantile_map_shapes_nonuniform_distribution(self) -> None:
        # Dense soft/mid cluster (5..20) + sparse hard tail (30..100).
        samples = [5.0 + (i % 15) for i in range(30)] + [30.0 + i * 7.0 for i in range(10)]
        result = build_knots_quantile_map(
            samples, midi_lo=20, midi_hi=120, n_knots=5
        )
        self.assertEqual(len(result.knots), 5)
        # Median (q=0.5) sits inside the dense soft/mid cluster, not at midpoint (52.5).
        self.assertLess(result.knots[2].signal, 25.0)
        self.assertEqual(result.knots[2].midi, 70)

    def test_cluster_merge_and_refine_compresses_noisy_band(self) -> None:
        knots = [
            StrikeCalibKnot(signal=10.0, midi=20),
            StrikeCalibKnot(signal=30.0, midi=53),
            StrikeCalibKnot(signal=50.0, midi=87),
            StrikeCalibKnot(signal=70.0, midi=120),
        ]
        # Noisy cluster around signal=20 vs tight cluster around signal=60.
        noisy = summarize_cluster([12.0, 15.0, 20.0, 25.0, 28.0])
        tight = summarize_cluster([59.5, 60.0, 60.2, 59.8, 60.5])
        refined = refine_knots_with_clusters(
            knots, [noisy, tight], midi_lo=20, midi_hi=120
        )
        self.assertEqual(refined[0].midi, 20)
        self.assertEqual(refined[-1].midi, 120)
        # Noisy first segment [10, 30] should get smaller MIDI span than tight last segment [50, 70].
        dm_noisy = refined[1].midi - refined[0].midi
        dm_tight = refined[3].midi - refined[2].midi
        self.assertLess(dm_noisy, dm_tight)

    def test_merge_overlapping_clusters(self) -> None:
        c1 = summarize_cluster([10.0, 12.0, 14.0])
        c2 = summarize_cluster([11.0, 13.0, 15.0])
        c3 = summarize_cluster([50.0, 51.0, 52.0])
        merged = merge_overlapping_clusters([c1, c2, c3], kappa=0.5)
        self.assertEqual(len(merged), 2)

    def test_bias_knots_lighter_and_stronger(self) -> None:
        knots = [
            StrikeCalibKnot(signal=10.0, midi=20),
            StrikeCalibKnot(signal=30.0, midi=70),
            StrikeCalibKnot(signal=50.0, midi=120),
        ]
        lighter = bias_knots(knots, gamma=0.85)
        stronger = bias_knots(knots, gamma=1.18)
        self.assertEqual(lighter[0].midi, 20)
        self.assertEqual(lighter[-1].midi, 120)
        self.assertGreater(lighter[1].midi, 70)
        self.assertLess(stronger[1].midi, 70)


if __name__ == "__main__":
    unittest.main()