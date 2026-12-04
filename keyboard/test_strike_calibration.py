import unittest

from strike_calibration import (
    StrikeCalibration,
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

    def test_map_endpoints(self) -> None:
        calib = StrikeCalibration(
            enabled=True,
            midi_soft=50,
            midi_hard=100,
            signal_soft=10.0,
            signal_hard=30.0,
        )
        self.assertEqual(map_calibrated_velocity(10.0, calib), 50)
        self.assertEqual(map_calibrated_velocity(30.0, calib), 100)


if __name__ == "__main__":
    unittest.main()