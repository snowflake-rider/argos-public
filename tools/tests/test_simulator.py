import math
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from simulator.route import Route, distance


class RouteTests(unittest.TestCase):
    def test_notions_ten_anchors_and_closed_loop(self):
        route = Route()
        self.assertEqual(len(route.scenario["waypoints"]), 10)
        self.assertAlmostEqual(route.length, 4883.35, delta=1)
        traveled = 0
        for point, length in zip(route.points, route.lengths):
            self.assertLess(distance(route.position(traveled), point), 0.001)
            traveled += length
        self.assertLess(distance(route.position(route.length), route.points[0]), 0.001)
        self.assertEqual(route.sample(route.length / 5 + 1)["speed_kmh"], 0)

    def test_full_lap_is_finite_and_no_fix_can_teleport(self):
        route = Route()
        previous = route.sample(0)
        for second in range(1, math.ceil(route.length / 5) + 2):
            point = route.sample(second)
            self.assertTrue(all(math.isfinite(value) for value in point.values()))
            self.assertLessEqual(distance((previous["lat"], previous["lon"]), (point["lat"], point["lon"])), 5.01)
            self.assertTrue(0 <= point["course_deg"] < 360)
            previous = point


if __name__ == "__main__":
    unittest.main()
