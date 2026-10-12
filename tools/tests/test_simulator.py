import math
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from simulator.route import Route, distance
from simulator.sensors import PHASES, active_phase, readings


class RouteTests(unittest.TestCase):
    def test_full_bike_geometry_matches_the_osrm_reference(self):
        route = Route()
        self.assertEqual(route.scenario["profile"], "bike")
        self.assertEqual(len(route.points), 76)
        self.assertFalse(route.closed)
        self.assertLess(distance(route.points[0], (37.650984, 126.770795)), 1)
        self.assertLess(distance(route.points[-1], (37.657503, 126.766874)), 1)
        self.assertAlmostEqual(route.length, 1189.4, delta=2)
        self.assertIn((37.651636, 126.7677), route.points)
        self.assertGreater(route.length, distance(route.points[0], route.points[-1]) * 1.4)
        traveled = 0
        for point, length in zip(route.points, route.lengths):
            self.assertLess(distance(route.position(traveled), point), 0.001)
            traveled += length
        self.assertLess(distance(route.position(route.length), route.points[-1]), 0.001)
        self.assertEqual(route.sample(route.length / 5 + 1)["speed_kmh"], 0)

    def test_repeated_open_route_retraces_the_path_without_a_closing_chord(self):
        route = Route()
        for meters in (0, 1, 30, route.length / 2, route.length - 1, route.length):
            outbound = route.traveled_position(meters, loop=True)
            inbound = route.traveled_position(2 * route.length - meters, loop=True)
            self.assertLess(distance(outbound, inbound), 0.001)
        at_turn = route.sample(route.length / 5, loop=True)
        self.assertLess(distance((at_turn["lat"], at_turn["lon"]), route.points[-1]), 0.001)
        outbound = route.sample((route.length / 2) / 5, loop=True)
        inbound = route.sample((1.5 * route.length) / 5, loop=True)
        self.assertAlmostEqual((outbound["course_deg"] - inbound["course_deg"]) % 360, 180, delta=0.01)

    def test_full_out_and_back_is_finite_and_no_fix_can_teleport(self):
        route = Route()
        previous = route.sample(0, loop=True)
        for second in range(1, math.ceil(2 * route.length / 5) + 2):
            point = route.sample(second, loop=True)
            self.assertTrue(all(math.isfinite(value) for value in point.values()))
            self.assertLessEqual(distance((previous["lat"], previous["lon"]), (point["lat"], point["lon"])), 5.01)
            self.assertTrue(0 <= point["course_deg"] < 360)
            previous = point


class SensorTests(unittest.TestCase):
    def test_feed_bodies_match_the_pi_and_losses_keep_old_dates(self):
        route = Route()
        feed = readings(route, 12.25, 1_700_000_000)["feed"]
        self.assertEqual(set(feed["uwb"]), {"sequence", "peer_address", "received_at_ms", "distance_m"})
        self.assertEqual(set(feed["lora"]), {"connected", "received_at_ms", "fix_valid", "latitude", "longitude", "fix_at_ms"})
        self.assertFalse({"sensor", "device_address", "alarm", "frames_received"} & set(feed["radar"]))
        self.assertTrue(feed["gps"]["synthetic"] and feed["radar"]["synthetic"])
        # The key sets of argos-sensor-stream's GPS body, without and with a fix.
        no_fix_keys = {"event_id", "rider_id", "device", "session", "sequence", "synthetic", "fix_valid",
                       "received_at_ms", "ts_ms", "latitude", "longitude", "satellites_used", "fix_quality",
                       "receiver_reporting"}
        self.assertEqual(set(feed["gps"]), no_fix_keys | {"speed_kmh", "course_deg", "hdop"})
        self.assertEqual(feed["gps"]["event_id"], "r1:simulation:gps:13")
        self.assertIs(feed["gps"]["fix_valid"], True)
        self.assertEqual(feed["gps"]["received_at_ms"], 1_700_000_012_000)
        self.assertEqual(feed["radar"]["age_seconds"], 0.25)
        no_fix = readings(route, 12.25, 1_700_000_000, phase="gps-loss")["feed"]["gps"]
        self.assertIs(no_fix["fix_valid"], False)
        self.assertEqual(set(no_fix), no_fix_keys)
        self.assertTrue(no_fix["receiver_reporting"])
        self.assertIsNone(no_fix["latitude"])
        self.assertEqual(no_fix["satellites_used"], 0)
        # A real Pi sends no datagram for a range it did not measure.
        self.assertIsNone(readings(route, 12.25, 1_700_000_000, phase="uwb-loss")["feed"]["uwb"])
        for phase, sensor in [("radar-stale", "radar"), ("lora-loss", "lora")]:
            old = readings(route, 12.25, 1_700_000_000, phase=phase)["feed"][sensor]
            later = readings(route, 24.25, 1_700_000_000, phase=phase)["feed"][sensor]
            self.assertEqual(old["received_at_ms"], later["received_at_ms"])
            self.assertLess(old["received_at_ms"], 1_700_000_000_000)
        stale = readings(route, 12.25, 1_700_000_000, phase="radar-stale")["feed"]["radar"]
        self.assertEqual((stale["status"], stale["stale"], stale["radar_present"], stale["warning"]),
                         ("stale", True, None, "UNKNOWN"))
        self.assertEqual((stale["target_count"], stale["targets"], stale["age_seconds"]), (None, [], 17.25))

    def test_lora_link_is_independent_of_local_gps_and_uses_five_second_packets(self):
        route = Route()
        for phase in ("healthy", "gps-loss", "peer-gps-loss"):
            lora = readings(route, 12.25, 1_700_000_000, phase=phase)["feed"]["lora"]
            self.assertTrue(lora["connected"])
            self.assertEqual(lora["received_at_ms"], 1_700_000_010_000)
            # The packet carries the peer's position only while the peer has a fix.
            self.assertEqual(lora["fix_valid"], phase != "peer-gps-loss")
            self.assertEqual("latitude" in lora, phase != "peer-gps-loss")
        loss = readings(route, 12.25, 1_700_000_000, phase="lora-loss")
        self.assertEqual(loss["feed"]["lora"], {"connected": False, "received_at_ms": 1_699_999_980_000, "fix_valid": False})
        self.assertTrue(loss["/v1/state"]["fix_valid"])
        self.assertEqual(loss["/v1/team"]["members"][0]["uwb"]["status"], "live")

    def test_peer_stays_nearby_at_route_ends_and_offscreen_phase_is_far_away(self):
        route = Route()
        for loop in (False, True):
            for elapsed in (0, route.length / 5 - 1, route.length / 5 + 1, 2 * route.length / 5 + 1):
                values = readings(route, elapsed, 0, loop=loop)
                member = values["/v1/team"]["members"][0]
                self.assertLess(member["uwb"]["distance_m"], 41)
                far = readings(route, elapsed, 0, loop=loop, phase="offscreen")["/v1/team"]["members"][0]
                self.assertEqual(far["uwb"]["status"], "stale")
                self.assertAlmostEqual(far["uwb"]["distance_m"], 1400, delta=0.16)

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
