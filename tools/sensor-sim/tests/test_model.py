import ctypes
import json
import math
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from argos_sensor_sim.model import Config, CYCLE, SCENARIOS, SENSORS, Simulation, separation
from argos_sensor_sim.route import ROUTE, distance


# Mirrors struct radar_target and struct radar_frame in devices/pi/src/radar_protocol.h.
class RadarTarget(ctypes.Structure):
    _fields_ = [(name, ctypes.c_int) for name in ("angle", "distance", "direction", "speed", "snr")]


class RadarFrame(ctypes.Structure):
    _fields_ = [("sequence", ctypes.c_uint32), ("present", ctypes.c_bool), ("count", ctypes.c_uint),
                ("alarm", ctypes.c_uint), ("targets", RadarTarget * 10)]


class ModelTests(unittest.TestCase):
    def test_replay_is_deterministic_and_read_order_independent(self):
        sim = Simulation()
        expected = sim.snapshot(12.75)
        for elapsed in (100, 2, 6000):
            sim.snapshot(elapsed, "cycle")
        self.assertEqual(expected, sim.snapshot(12.75))
        self.assertEqual(expected, Simulation().snapshot(12.75))
        different = Simulation(Config(seed=99)).snapshot(12.75)
        self.assertNotEqual(expected["sensors"]["uwb"]["distance_m"], different["sensors"]["uwb"]["distance_m"])

    def test_independent_cadence_order_and_exclusive_end(self):
        events = list(Simulation().events(10))
        self.assertEqual(len(events), 102)
        counts = {sensor: sum(event["sensor"] == sensor for event in events) for sensor in SENSORS}
        self.assertEqual(counts, {"gps": 10, "uwb": 20, "radar": 50, "lora": 2, "vision": 20})
        self.assertEqual([e["elapsed_ms"] for e in events], sorted(e["elapsed_ms"] for e in events))
        self.assertTrue(all(event["elapsed_ms"] < 10000 for event in events))
        for sensor in SENSORS:
            self.assertEqual([e["sequence"] for e in events if e["sensor"] == sensor], list(range(1, counts[sensor] + 1)))
        self.assertEqual([e["sensor"] for e in Simulation().events(.1, ["radar", "gps"])], ["radar", "gps"])

    def test_gps_motion_and_uwb_match_two_riders(self):
        sim = Simulation()
        previous = None
        for second in range(301):
            api = sim.api(second)
            gps, member = api["/v1/state"]["position"], api["/v1/team"]["members"][0]
            measured = separation(gps, member["position"])
            self.assertAlmostEqual(measured, member["uwb"]["distance_m"], delta=.155)
            # 32 m apart along the road: closer in a straight line round a bend or at the turn.
            self.assertLessEqual(measured, 32.01)
            self.assertEqual(gps["speed_kmh"], 18)
            self.assertEqual(api["/sim/phone"]["speed_mps"], 5)
            self.assertEqual((api["/sim/phone"]["lat"], api["/sim/phone"]["lon"]), (gps["lat"], gps["lon"]))
            self.assertEqual(api["/sim/phone"]["timestamp"], gps["timestamp"])
            if previous:
                # Five meters of road a second; no fix can teleport.
                self.assertLessEqual(separation(previous, gps), 5.01)
            previous = gps
        first, second = Simulation(), Simulation(Config(rider_id=2))
        self.assertEqual(first.api(8)["/v1/team"]["members"][0]["position"]["lat"], second.api(8)["/v1/state"]["position"]["lat"])
        uwb = second.snapshot()["sensors"]["uwb"]
        self.assertEqual((uwb["peer_address"], uwb["wire_address"]), ("AA01", "01AA"))

    def test_route_is_the_recorded_bicycle_path(self):
        # The same numbers argos-ios checks on its copy (Tests/ilsan.geojson).
        self.assertEqual(len(ROUTE.points), 76)
        self.assertLess(distance(ROUTE.points[0], (37.650984, 126.770795)), 1)
        self.assertLess(distance(ROUTE.points[-1], (37.657503, 126.766874)), 1)
        self.assertAlmostEqual(ROUTE.length, 1189.4, delta=2)
        self.assertGreater(ROUTE.length, distance(ROUTE.points[0], ROUTE.points[-1]) * 1.4)
        traveled = 0
        for point, length in zip(ROUTE.points, ROUTE.lengths):
            self.assertLess(distance(ROUTE.at(traveled), point), .001)
            traveled += length
        # Looping retraces the path; the two ends are never joined by a chord.
        for meters in (0, 1, 30, ROUTE.length / 2, ROUTE.length - 1, ROUTE.length):
            self.assertLess(distance(ROUTE.at(meters), ROUTE.at(2 * ROUTE.length - meters)), .001)
        sim, end = Simulation(), ROUTE.length / 5
        out, back = sim.position(end / 2, 1), sim.position(1.5 * end, 1)
        self.assertAlmostEqual((out["course_deg"] - back["course_deg"]) % 360, 180, delta=.01)
        self.assertEqual(sim.position(end + 60, 1)["speed_kmh"], 18)

    def test_once_stops_both_riders_at_the_end_of_the_route(self):
        sim, end = Simulation(Config(loop=False)), ROUTE.length / 5
        self.assertEqual(sim.position(end - 1, 1)["speed_kmh"], 18)
        for rider in (1, 2):
            stopped = sim.position(end + 1, rider)
            self.assertEqual((stopped["lat"], stopped["lon"], stopped["speed_kmh"]), (*ROUTE.points[-1], 0))
        phone = sim.api(end + 1)["/sim/phone"]
        self.assertEqual((phone["speed_mps"], phone["fix_valid"]), (0, True))
        self.assertTrue(0 <= phone["course_deg"] < 360)

    def test_phone_and_peer_scenarios_leave_the_pi_sensors_alone(self):
        sim = Simulation()
        lost = sim.api(12.25, "phone-gps-loss")
        self.assertFalse(lost["/sim/phone"]["fix_valid"])
        self.assertTrue(lost["/v1/state"]["fix_valid"])
        self.assertEqual(sim.feed(12.25, "phone-gps-loss"), sim.feed(12.25))
        self.assertTrue(sim.api(12.25, "gps-loss")["/sim/phone"]["fix_valid"])
        self.assertTrue(sim.api(12.25, "offline")["/sim/phone"]["fix_valid"])
        for elapsed in (0, 12.25, ROUTE.length / 5 + 1):
            api = sim.api(elapsed, "offscreen")
            far = api["/v1/team"]["members"][0]
            self.assertAlmostEqual(separation(api["/v1/state"]["position"], far["position"]), 1400, delta=.01)
            self.assertEqual((far["status"], far["uwb"]["status"], far["uwb"]["distance_m"]), ("live", "stale", None))
            self.assertIsNone(sim.feed(elapsed, "offscreen")["uwb"])
        for second in (0, 35, 80):
            radar = sim.reading("radar", second, "radar-danger")["data"]
            self.assertEqual((radar["warning"], radar["target_count"], radar["alarm"]), ("DANGER", 1, 1))
            self.assertEqual(radar["targets"][0]["ttc_seconds"], 1.6)

    def test_zero_speed_and_empty_radar_are_valid(self):
        sim = Simulation(Config(speed_kmh=0))
        a, b = sim.snapshot(0)["sensors"]["gps"], sim.snapshot(500)["sensors"]["gps"]
        self.assertEqual((a["latitude"], a["longitude"]), (b["latitude"], b["longitude"]))
        self.assertTrue(b["fix_valid"])
        self.assertEqual(b["speed_kmh"], 0)
        radar = sim.snapshot(1.1, "radar-empty")["sensors"]["radar"]
        self.assertEqual((radar["status"], radar["target_count"], radar["warning"]), ("ok", 0, "SAFE"))

    def test_loss_does_not_create_zero_measurements(self):
        sim = Simulation()
        gps = sim.snapshot(9, "gps-loss")["sensors"]["gps"]
        self.assertFalse(gps["fix_valid"])
        self.assertIsNone(gps["latitude"])
        self.assertIsNone(gps["speed_kmh"])
        for scenario, sensor, field in (("uwb-loss", "uwb", "distance_m"), ("lora-loss", "lora", "sensor"), ("vision-loss", "vision", "counts")):
            values = sim.snapshot(12.1, scenario)["sensors"]
            self.assertIsNone(values[sensor][field])
            self.assertTrue(values["gps"]["fix_valid"])
        radar = sim.snapshot(8, "radar-stale")["sensors"]["radar"]
        self.assertIsNone(radar["target_count"])
        self.assertEqual(radar["targets"], [])
        self.assertEqual(radar["warning"], "UNKNOWN")
        self.assertGreaterEqual(radar["age_seconds"], 2)
        team = sim.api(2, "peer-gps-loss")["/v1/team"]["members"][0]
        self.assertIsNone(team["position"])
        self.assertEqual(team["uwb"]["status"], "live")

    def test_approach_pass_and_warning_thresholds_match_production(self):
        # Production is the Pi's C receiver; build its protocol file and call it.
        source = ROOT.parents[1] / "devices/pi/src/radar_protocol.c"
        compiler = shutil.which("cc")
        if not compiler:
            self.skipTest("no C compiler to build devices/pi/src/radar_protocol.c")
        with tempfile.TemporaryDirectory() as folder:
            library = Path(folder) / "radar_protocol.so"
            subprocess.run([compiler, "-shared", "-fPIC", "-o", str(library), str(source)], check=True)
            pi = ctypes.CDLL(str(library))
        pi.radar_target_level.restype = ctypes.c_uint
        pi.radar_parse.restype = ctypes.c_bool
        names = (ctypes.c_char_p * 4).in_dll(pi, "radar_warnings")
        keys = ("angle_deg", "distance_m", "direction", "speed_kmh", "snr")
        sim, warnings = Simulation(), set()
        for tick in range(200):
            radar = sim.reading("radar", tick / 5, "approach")["data"]
            level = 0
            for target in radar["targets"]:
                ttc = ctypes.c_double()
                level = max(level, pi.radar_target_level(ctypes.byref(RadarTarget(*(target[key] for key in keys))), ctypes.byref(ttc)))
                if ttc.value < 0:
                    self.assertIsNone(target["ttc_seconds"])
                else:
                    self.assertAlmostEqual(target["ttc_seconds"], ttc.value, delta=.001)
            self.assertEqual(radar["warning"], names[level].decode())
            warnings.add(radar["warning"])
            fields = ["T", str(radar["sequence"]), str(radar["target_count"]), str(radar["alarm"])]
            for target in radar["targets"]:
                fields.extend(str(target[key]) for key in keys)
            frame = RadarFrame()
            self.assertTrue(pi.radar_parse(",".join(fields).encode(), ctypes.byref(frame)))
            self.assertEqual(frame.count, radar["target_count"])
            for decoded, target in zip(frame.targets, radar["targets"]):
                self.assertEqual([decoded.angle, decoded.distance, decoded.direction, decoded.speed, decoded.snr], [target[key] for key in keys])
        self.assertEqual(warnings, {"SAFE", "CAUTION", "WARNING", "DANGER"})
        self.assertEqual(sim.reading("radar", 26, "approach")["data"]["targets"], [])
        self.assertEqual(sim.reading("radar", 35, "approach")["data"]["targets"][0]["direction"], 0)

    def test_lora_payload_and_vision_counts(self):
        for event in Simulation().events(60, ["lora", "vision"]):
            data = event["data"]
            if event["sensor"] == "lora":
                parts = data["payload"].split(",")
                self.assertEqual(data["length"], len(data["payload"].encode()))
                self.assertEqual(int(parts[1]), data["sensor"]["sequence"])
                self.assertEqual([float(v) for v in parts[2:]], [data["sensor"][key] for key in ("temperature_c", "humidity_percent", "brightness_percent")])
                self.assertTrue(15 <= data["sensor"]["temperature_c"] <= 30)
                self.assertTrue(0 <= data["sensor"]["humidity_percent"] <= 100)
                self.assertTrue(0 <= data["sensor"]["brightness_percent"] <= 100)
            else:
                counts = data["counts"]
                self.assertEqual(counts["bikes"], counts["bicycles"] + counts["motorcycles"])
                self.assertEqual(counts["source_kind"], "validation")

    def test_phone_feed_bodies_match_the_pi_and_losses_send_no_invented_values(self):
        sim = Simulation()
        feed = sim.feed(12.75)
        self.assertEqual(set(feed["uwb"]), {"peer_address", "received_at_ms", "distance_m"})
        self.assertEqual(feed["uwb"]["distance_m"], sim.snapshot(12.75)["sensors"]["uwb"]["distance_m"])
        self.assertEqual(set(Simulation(Config(rider_id=2)).feed(12.75)["lora"]),
                         {"connected", "received_at_ms", "fix_valid", "latitude", "longitude", "fix_at_ms"})
        self.assertTrue(feed["gps"]["receiver_reporting"] and feed["gps"]["synthetic"] and feed["radar"]["synthetic"])
        # The key sets of argos-sensor-stream's GPS body, with and without a fix.
        no_fix = {"event_id", "rider_id", "device", "session", "sequence", "synthetic", "fix_valid", "received_at_ms",
                  "ts_ms", "latitude", "longitude", "satellites_used", "fix_quality", "receiver_reporting"}
        self.assertEqual(set(feed["gps"]), no_fix | {"speed_kmh", "course_deg", "altitude_m", "hdop"})
        self.assertEqual(set(sim.feed(2, "gps-loss")["gps"]), no_fix)
        self.assertEqual((feed["gps"]["session"], feed["gps"]["sequence"]), ("sample", 13))
        self.assertIsNone(sim.feed(2, "gps-loss")["gps"]["latitude"])
        self.assertFalse({"sensor", "device_address", "alarm", "frames_received", "last_error"} & set(feed["radar"]))
        self.assertIs(sim.feed(2, "gps-loss")["gps"]["fix_valid"], False)
        self.assertTrue(sim.feed(2, "gps-loss")["gps"]["receiver_reporting"])
        self.assertIsNone(sim.feed(2, "uwb-loss")["uwb"])
        self.assertEqual(sim.feed(2, "lora-loss")["lora"], {"connected": False, "fix_valid": False})
        # One-way LoRa: rider 1 only sends, rider 2 only listens.
        self.assertEqual(set(feed["lora"]), {"connected", "fix_valid", "transmitted_at_ms"})
        self.assertIs(feed["lora"]["connected"], False)
        listener = Simulation(Config(rider_id=2))
        self.assertEqual(listener.feed(2, "lora-loss")["lora"], {"connected": False, "fix_valid": False})
        self.assertEqual(set(listener.feed(2, "peer-gps-loss")["lora"]), {"connected", "received_at_ms", "fix_valid"})
        self.assertNotIn("transmitted_at_ms", listener.feed(12.75)["lora"])
        stale = sim.feed(2, "radar-stale")["radar"]
        self.assertEqual((stale["status"], stale["radar_present"], stale["target_count"]), ("stale", None, None))
        self.assertEqual(sim.feed(2, "offline"), {"gps": None, "uwb": None, "radar": None, "lora": None})

    def test_every_scenario_json_finite_and_recovers(self):
        sim = Simulation()
        for scenario in SCENARIOS:
            for elapsed in (0, .2, 29.999, 300, 86400):
                json.dumps(sim.snapshot(elapsed, scenario), allow_nan=False)
                json.dumps(sim.api(elapsed, scenario), allow_nan=False)
        for index, phase in enumerate(CYCLE):
            self.assertEqual(sim.snapshot(index * 15, "cycle")["scenario"], phase)
        self.assertEqual(sim.snapshot(len(CYCLE) * 15, "cycle")["scenario"], "healthy")

    def test_invalid_numeric_inputs_and_production_subjects_rejected(self):
        for value in (math.nan, math.inf, -1, 61):
            with self.assertRaises(ValueError):
                Config(speed_kmh=value)
        for namespace in ("argos", "argos.rider1", "sim.*", "sim.>", "sim.a b", "sim..x"):
            with self.assertRaises(ValueError):
                Config(namespace=namespace)
        for options in ({"epoch_ms": -1}, {"seed": -1}, {"run_id": "bad/id"}, {"rider_id": 3}):
            with self.assertRaises(ValueError):
                Config(**options)


if __name__ == "__main__":
    unittest.main()
