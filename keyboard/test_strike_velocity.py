import unittest

from strike_velocity import SampleStrikeCurve


class TestSampleStrike(unittest.TestCase):
    def test_speed_and_depth(self) -> None:
        c = SampleStrikeCurve(
            min_vel=1,
            max_vel=127,
            actuation_raw=120,
            speed_raw_per_ms_full=35.0,
            speed_weight=1.0,
            depth_weight=0.0,
        )
        soft = c.velocity_from_speed_depth(5.0, 0.0)
        hard = c.velocity_from_speed_depth(35.0, 0.0)
        self.assertLess(soft, hard)
        self.assertGreater(hard, 100)

    def test_depth_at_actuation(self) -> None:
        c = SampleStrikeCurve(
            min_vel=30,
            max_vel=127,
            actuation_raw=500,
            speed_weight=0.0,
            depth_weight=1.0,
        )
        low = c.velocity_from_speed_depth(0.0, 0.01)
        high = c.velocity_from_speed_depth(0.0, 1.0)
        self.assertLess(low, high)


if __name__ == "__main__":
    unittest.main()
