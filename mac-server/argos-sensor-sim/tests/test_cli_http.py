import argparse
import http.client
import json
import os
from pathlib import Path
import selectors
import signal
import socket
import subprocess
import sys
import threading
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from argos_sensor_sim.cli import phone_target, schema
from argos_sensor_sim.model import Config, SCENARIOS, Simulation
from argos_sensor_sim.route import ROUTE
from argos_sensor_sim.server import DEFAULT_TOKEN, SimulatorServer


def cli(*args, **kwargs):
    return subprocess.run([sys.executable, str(ROOT / "argos-sensor-sim"), *args], text=True,
                          capture_output=True, timeout=10, **kwargs)


class CLITests(unittest.TestCase):
    def test_discovery_and_deterministic_sample(self):
        for command in ("schema", "sensors", "scenarios", "sample"):
            result = cli(command, "--json")
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIsInstance(json.loads(result.stdout), dict)
            self.assertEqual(result.stderr, "")
        self.assertEqual(cli("sample", "--at", "12.5").stdout, cli("sample", "--at", "12.5").stdout)
        api = json.loads(cli("sample", "--api").stdout)
        self.assertEqual(api["/v1/state"]["position"]["timestamp"], 1_700_000_000)
        self.assertEqual(api["/sim/phone"]["speed_mps"], 5)
        self.assertEqual(json.loads(cli("sample", "--api", "--once", "--at", "300").stdout)["/sim/phone"]["speed_mps"], 0)

    def test_ndjson_contract_and_filter(self):
        result = cli("run", "--fast", "--duration", "2", "--epoch-ms", "1000", "--run-id", "replay", "--sensors", "gps,radar")
        self.assertEqual(result.returncode, 0, result.stderr)
        lines = [json.loads(line) for line in result.stdout.splitlines()]
        self.assertEqual(len(lines), 12)
        required = set(schema()["event_schema"]["required"])
        for line in lines:
            self.assertEqual(set(line), required)
            self.assertTrue(line["synthetic"])
            self.assertEqual(line["sampled_at_ms"], 1000 + line["elapsed_ms"])
            self.assertIn(line["sensor"], ("gps", "radar"))
            self.assertTrue(line["subject"].startswith("sim.argos."))

    def test_errors_are_json_no_output_and_no_traceback(self):
        for arguments in (("run", "--duration", "nan"), ("run", "--duration", "-1"),
                          ("run", "--fast", "--duration", "0"), ("sample", "--at", "inf"),
                          ("sample", "--speed-kmh", "100"), ("sample", "--sensors", "gps,gps"),
                          ("sample", "--sensors", "imu"), ("sample", "--namespace", "argos.rider1"),
                          ("sample", "--api", "--sensors", "gps"), ("serve", "--port", "70000"),
                          ("unknown",)):
            result = cli(*arguments)
            self.assertEqual(result.returncode, 2, (arguments, result.stderr))
            self.assertEqual(result.stdout, "")
            self.assertEqual(json.loads(result.stderr)["error"]["code"], "invalid_argument")

    def test_invalid_environment_token_is_never_echoed(self):
        result = cli("status", env={**os.environ, "ARGOS_SIM_TOKEN": "private-test-token\ninvalid"})
        self.assertEqual(result.returncode, 2)
        self.assertNotIn("private-test-token", result.stderr)
        self.assertEqual(result.stdout, "")

    def test_bare_command_emits_all_sensors(self):
        process = subprocess.Popen([sys.executable, str(ROOT / "argos-sensor-sim")],
                                   stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        try:
            with self.assertRaises(subprocess.TimeoutExpired):
                process.communicate(timeout=.8)
            process.terminate()
            out, err = process.communicate(timeout=5)
            readings = [json.loads(line) for line in out.splitlines()]
            self.assertEqual({reading["sensor"] for reading in readings}, {"gps", "uwb", "radar", "lora", "vision"})
            self.assertTrue(all(reading["synthetic"] for reading in readings))
            self.assertEqual(process.returncode, 0, err)
            self.assertEqual(err, "")
        finally:
            if process.poll() is None:
                process.kill()
                process.communicate()

    def test_closed_output_pipe_stops_without_traceback(self):
        process = subprocess.Popen([sys.executable, str(ROOT / "argos-sensor-sim"), "run", "--duration", "0"],
                                   stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        try:
            with selectors.DefaultSelector() as selector:
                selector.register(process.stdout, selectors.EVENT_READ)
                self.assertTrue(selector.select(5))
            process.stdout.close()
            self.assertEqual(process.wait(timeout=5), 0)
            self.assertEqual(process.stderr.read(), b"")
        finally:
            if process.poll() is None:
                process.kill()
                process.wait()
            process.stderr.close()

    def test_run_realtime_paces_and_term_stops_cleanly(self):
        started = time.monotonic()
        result = cli("run", "--sensors", "radar", "--duration", ".5")
        elapsed = time.monotonic() - started
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertGreaterEqual(elapsed, .39)
        self.assertLess(elapsed, 3)
        process = subprocess.Popen([sys.executable, str(ROOT / "argos-sensor-sim"), "run", "--duration", "0"],
                                   stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        try:
            with selectors.DefaultSelector() as selector:
                selector.register(process.stdout, selectors.EVENT_READ)
                self.assertTrue(selector.select(5))
            self.assertEqual(json.loads(process.stdout.readline())["type"], "sensor.reading")
            process.send_signal(signal.SIGTERM)
            _, err = process.communicate(timeout=5)
            self.assertEqual(process.returncode, 0, err)
            self.assertEqual(err, "")
        finally:
            if process.poll() is None:
                process.kill()
                process.communicate()

    def test_server_cli_controls_and_cleanup(self):
        process = subprocess.Popen([sys.executable, str(ROOT / "argos-sensor-sim"), "serve", "--port", "0"],
                                   stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        try:
            with selectors.DefaultSelector() as selector:
                selector.register(process.stdout, selectors.EVENT_READ)
                self.assertTrue(selector.select(5))
            ready = json.loads(process.stdout.readline())
            self.assertEqual(ready["type"], "server.ready")
            url = f"http://127.0.0.1:{ready['port']}"
            result = cli("status", "--url", url)
            self.assertEqual(json.loads(result.stdout)["scenario"], "healthy")
            result = cli("scenario", "radar-stale", "--url", url)
            self.assertEqual(json.loads(result.stdout)["scenario"], "radar-stale")
            result = cli("status", "--url", url)
            self.assertEqual(json.loads(result.stdout)["active_scenario"], "radar-stale")
            self.assertEqual(json.loads(cli("restart", "--url", url).stdout)["elapsed_s"], 0)
            process.terminate()
            _, err = process.communicate(timeout=5)
            self.assertEqual(process.returncode, 0, err)
            with socket.socket() as probe:
                self.assertNotEqual(probe.connect_ex(("127.0.0.1", ready["port"])), 0)
        finally:
            if process.poll() is None:
                process.kill()
                process.communicate()


class HTTPTests(unittest.TestCase):
    def setUp(self):
        self.now = 100.0
        self.server = SimulatorServer(("127.0.0.1", 0), Simulation(), clock=lambda: self.now)
        self.worker = threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": .01}, daemon=True)
        self.worker.start()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.worker.join(timeout=3)

    def request(self, path, method="GET", body=None, token=DEFAULT_TOKEN, extra=None, raw=None):
        connection = http.client.HTTPConnection(*self.server.server_address, timeout=3)
        headers = {"Authorization": "Bearer " + token, **(extra or {})}
        try:
            connection.request(method, path, body=raw if raw is not None else None if body is None else json.dumps(body), headers=headers)
            response = connection.getresponse()
            self.assertEqual(response.getheader("Content-Type"), "application/json")
            return response.status, json.loads(response.read())
        finally:
            connection.close()

    def test_auth_and_bad_requests(self):
        self.assertEqual(self.request("/v1/state", token="wrong")[0], 401)
        self.assertEqual(self.request("/sim/status", extra={"Origin": "https://example.test"})[0], 403)
        self.assertEqual(self.request("/unknown")[0], 404)
        for raw in ("{", "[]", '{"scenario":NaN}', " " * 8193):
            self.assertEqual(self.request("/sim/control", "POST", raw=raw)[0], 400)
        self.assertEqual(self.request("/sim/control", "POST", body={"scenario": []})[0], 400)
        self.assertEqual(self.request("/v1/state", "POST")[0], 405)

    def test_ios_contract_freshness_and_independent_failures(self):
        self.now += .75
        status, state = self.request("/v1/state")
        self.assertEqual(status, 200)
        self.assertEqual(state["mode"], "GPS")
        self.assertEqual(state["sample_age_s"], .75)
        self.assertTrue(state["position"]["fix_valid"])
        radar = self.request("/v1/rear-radar")[1]
        self.assertAlmostEqual(radar["age_seconds"], .15)
        self.assertEqual(radar["target_count"], len(radar["targets"]))
        self.request("/sim/control", "POST", {"scenario": "radar-stale"})
        radar = self.request("/v1/rear-radar")[1]
        self.assertEqual(radar["status"], "stale")
        self.assertIsNone(radar["target_count"])
        self.assertTrue(self.request("/v1/state")[1]["fix_valid"])
        self.request("/sim/control", "POST", {"scenario": "offline"})
        for path in ("/v1/state", "/v1/team", "/v1/rear-radar"):
            self.assertEqual(self.request(path)[0], 503)
        # The outage is the Pi's: the simulator's controls and the phone's own GPS go on.
        self.assertEqual(self.request("/sim/status")[0], 200)
        self.assertEqual(self.request("/sim/phone")[0], 200)
        self.request("/sim/control", "POST", {"scenario": "healthy"})
        self.assertEqual(self.request("/v1/state")[0], 200)

    def test_every_route_answers_and_status_describes_the_ride(self):
        for path in ("/v1/state", "/v1/team", "/v1/rear-radar", "/sim/phone", "/sim/sensors", "/sim/uwb", "/sim/lora", "/sim/vision"):
            status, body = self.request(path)
            self.assertEqual((status, body["synthetic"]), (200, True), path)
        # Telemetry is only pushed as datagrams, as on the Pi.
        for path in ("/v1/telemetry", "/v1/lora", "/feed"):
            self.assertEqual(self.request(path)[0], 404)
        status = self.request("/sim/status")[1]
        self.assertEqual((status["route"], status["distance_m"], status["speed_kmh"], status["loop"]),
                         ("Ilsan Lake Park", 1189.5, 18, True))
        for scenario in SCENARIOS:
            self.assertEqual(self.request("/sim/control", "POST", {"scenario": scenario})[1]["scenario"], scenario)
            self.assertEqual(self.request("/sim/phone")[1]["fix_valid"], scenario != "phone-gps-loss")
        self.assertEqual(self.request("/sim/control", "POST", {"phase": "healthy"})[0], 400)

    def test_restart_returns_to_the_route_start_and_time_carries_on(self):
        self.now += 70
        before = self.request("/sim/phone")[1]
        self.assertEqual(self.request("/sim/restart", "POST", token="wrong")[0], 401)
        self.assertEqual(self.request("/sim/restart", "POST")[1], {"ok": True, "synthetic": True, "elapsed_s": 0})
        after = self.request("/sim/phone")[1]
        self.assertEqual((after["lat"], after["lon"]), ROUTE.points[0])
        self.assertNotEqual(before["lat"], after["lat"])
        self.assertEqual(after["timestamp"], before["timestamp"])
        self.assertEqual(self.request("/sim/status")[1]["elapsed_s"], 0)
        self.now += 1
        self.assertEqual(self.request("/sim/phone")[1]["timestamp"], after["timestamp"] + 1)
        # The feed's envelope sequence never restarts, so the phone accepts what follows.
        self.assertEqual([json.loads(value)["seq"] for value in self.server.datagrams()], [1, 2, 3, 4])
        self.request("/sim/restart", "POST")
        self.assertEqual(json.loads(self.server.datagrams()[0])["seq"], 5)

    def test_phone_feed_datagrams_follow_the_pi_envelope_and_stop_while_offline(self):
        self.now += 12.75
        values = [json.loads(value) for value in self.server.datagrams()]
        self.assertEqual([value["kind"] for value in values], ["gps", "uwb", "radar", "lora"])
        for index, value in enumerate(values):
            self.assertEqual(set(value), {"v", "kind", "device", "rider_id", "session", "seq", "sent_at_ms", "body"})
            self.assertEqual((value["v"], value["device"], value["rider_id"], value["session"], value["seq"]),
                             (1, "pi0805", 1, "sample", index + 1))
            self.assertEqual(value["sent_at_ms"], 1_700_000_012_750)
            # Rider 1's LoRa only sends, so its body carries its last send time instead.
            stamp = "transmitted_at_ms" if value["kind"] == "lora" else "received_at_ms"
            self.assertLessEqual(value["body"][stamp], value["sent_at_ms"])
            self.assertLess(len(json.dumps(value)), 1252)
        self.request("/sim/control", "POST", {"scenario": "uwb-loss"})
        self.assertEqual([json.loads(value)["kind"] for value in self.server.datagrams()], ["gps", "radar", "lora"])
        self.request("/sim/control", "POST", {"scenario": "offline"})
        self.assertEqual(self.server.datagrams(), [])
        rider2 = SimulatorServer(("127.0.0.1", 0), Simulation(Config(rider_id=2)))
        try:
            value = json.loads(rider2.datagrams(("uwb",))[0])
            self.assertEqual((value["device"], value["rider_id"], value["body"]["peer_address"]), ("pi2304", 2, "AA01"))
        finally:
            rider2.server_close()

    def test_phone_feed_is_sent_as_udp_only_to_loopback_or_tailscale(self):
        stop = threading.Event()
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as phone:
            phone.bind(("127.0.0.1", 0))
            phone.settimeout(3)
            sender = threading.Thread(target=self.server.push, args=(phone.getsockname(), stop), daemon=True)
            sender.start()
            try:
                kinds = [json.loads(phone.recv(4096))["kind"] for _ in range(5)]
            finally:
                stop.set()
                sender.join()
        self.assertEqual(kinds, ["gps", "uwb", "radar", "lora", "radar"])
        self.assertEqual(phone_target("100.64.10.1:8770"), ("100.64.10.1", 8770))
        for text in ("192.168.0.2:8770", "8.8.8.8:8770", "127.0.0.1", "127.0.0.1:0", "phone:8770"):
            with self.assertRaises(argparse.ArgumentTypeError):
                phone_target(text)

    def test_team_lease_expiry_and_out_of_order_disable(self):
        self.assertFalse(self.request("/v1/team")[1]["enabled"])
        body = {"session": "ios", "sequence": 1, "enabled": True}
        self.assertTrue(self.request("/v1/team", "POST", body)[1]["enabled"])
        team = self.request("/v1/team")[1]
        self.assertEqual(len(team["members"]), 1)
        self.now += 16
        self.assertFalse(self.request("/v1/team", "POST", body)[1]["enabled"])
        body["sequence"] = 2
        self.assertTrue(self.request("/v1/team", "POST", body)[1]["enabled"])
        self.assertFalse(self.request("/v1/team", "POST", {**body, "sequence": 3, "enabled": False})[1]["enabled"])
        self.assertFalse(self.request("/v1/team", "POST", body)[1]["enabled"])
        self.assertEqual(self.request("/v1/team", "POST", {**body, "sequence": True})[0], 400)
        self.assertEqual(self.request("/v1/team")[1]["members"], [])

    def test_network_binding_requires_custom_token(self):
        with self.assertRaises(ValueError):
            SimulatorServer(("0.0.0.0", 0), Simulation())
        with self.assertRaises(ValueError):
            SimulatorServer(("127.0.0.1", 0), Simulation(), token="")


if __name__ == "__main__":
    unittest.main()
