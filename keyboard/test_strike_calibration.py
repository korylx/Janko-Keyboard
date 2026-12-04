import unittest

from strike_calibration import (
    StrikeCalibKnot,
    StrikeCalibration,
    build_knots_from_sweep,
    map_calibrated_velocity,
    strike_signal,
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


if __name__ == "__main__":
    unittest.main()