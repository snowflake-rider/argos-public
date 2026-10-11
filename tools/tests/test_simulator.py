import math
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from simulator.route import Route, distance
from simulator.sensors import PHASES, active_phase, readings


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


class SensorTests(unittest.TestCase):
    def test_fresh_gps_and_uwb_describe_the_same_pair_of_riders(self):
        values = readings(Route(), 12.25, 1_700_000_000)
        gps = values["/v1/state"]
        phone = values["/sim/phone"]
        member = values["/v1/team"]["members"][0]
        self.assertEqual(gps["position"]["lat"], phone["lat"])
        self.assertEqual(gps["position"]["timestamp"], phone["timestamp"])
        measured = distance((phone["lat"], phone["lon"]), (member["position"]["lat"], member["position"]["lon"]))
        self.assertAlmostEqual(member["uwb"]["distance_m"], measured, delta=0.16)
        self.assertEqual(gps["sample_age_s"], 0.25)
        self.assertEqual(phone["speed_mps"], 5)

    def test_independent_dropouts_empty_and_danger(self):
        route = Route()
        self.assertFalse(readings(route, 2, 0, phase="gps-loss")["/v1/state"]["fix_valid"])
        lost_peer = readings(route, 2, 0, phase="peer-gps-loss")["/v1/team"]["members"][0]
        self.assertIsNone(lost_peer["position"])
        self.assertEqual(lost_peer["uwb"]["status"], "live")
        lost_uwb = readings(route, 2, 0, phase="uwb-loss")["/v1/team"]["members"][0]
        self.assertEqual(lost_uwb["status"], "live")
        self.assertGreater(lost_uwb["uwb"]["sample_age_s"], 8)
        self.assertTrue(readings(route, 2, 0, phase="radar-stale")["/v1/rear-radar"]["stale"])
        self.assertEqual(readings(route, 2, 0, phase="radar-empty")["/v1/rear-radar"]["targets"], [])
        for second in (0, 35, 80):
            self.assertEqual(readings(route, second, 0, phase="radar-danger")["/v1/rear-radar"]["warning"], "DANGER")
        for index, phase in enumerate(PHASES):
            self.assertEqual(active_phase("cycle", index * 10), phase)

    def test_all_phases_stay_within_ios_radar_contract(self):
        for phase in PHASES:
            for second in range(101):
                values = readings(Route(), second + 0.2, 1_700_000_000, phase=phase)
                radar = values["/v1/rear-radar"]
                self.assertEqual(radar["target_count"], len(radar["targets"]))
                self.assertIn(radar["warning"], ("SAFE", "CAUTION", "WARNING", "DANGER"))
                for target in radar["targets"]:
                    self.assertTrue(-128 <= target["angle_deg"] <= 127)
                    self.assertTrue(0 <= target["distance_m"] <= 255)
                    self.assertTrue(0 <= target["speed_kmh"] <= 255)


if __name__ == "__main__":
    unittest.main()
