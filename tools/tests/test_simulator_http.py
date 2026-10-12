import json
import socket
import sys
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from simulator.server import Simulator


class HTTPTests(unittest.TestCase):
    def setUp(self):
        self.now = 100
        self.server = Simulator(("127.0.0.1", 0), token="test-only", clock=lambda: self.now)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.url = "http://127.0.0.1:" + str(self.server.server_port)

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()

    def request(self, path, body=None, token="test-only", origin=None):
        headers = {"Authorization": "Bearer " + token}
        if origin:
            headers["Origin"] = origin
        request = urllib.request.Request(self.url + path,
            data=json.dumps(body).encode() if body is not None else None, headers=headers)
        try:
            with urllib.request.urlopen(request, timeout=2) as response:
                return response.status, json.load(response)
        except urllib.error.HTTPError as error:
            with error:
                return error.code, json.load(error)

    def test_real_http_endpoints_auth_and_control(self):
        self.assertEqual(self.request("/v1/state", token="wrong")[0], 401)
        self.assertEqual(self.request("/v1/state", origin="https://example.com")[0], 403)
        for path in ("/v1/state", "/v1/team", "/v1/rear-radar", "/sim/phone"):
            code, body = self.request(path)
            self.assertEqual(code, 200)
            self.assertTrue(body["synthetic"])
        # Telemetry is only pushed as datagrams, as on the Pi.
        for path in ("/unknown", "/v1/telemetry", "/v1/lora", "/feed"):
            self.assertEqual(self.request(path)[0], 404)
        self.assertEqual(self.request("/sim/control", {"phase": "unknown"})[0], 400)
        self.request("/sim/control", {"phase": "offline"})
        self.assertEqual(self.request("/v1/state")[0], 503)
        self.assertEqual(self.request("/sim/phone")[0], 503)
        self.assertEqual(self.request("/sim/status")[1]["phase"], "offline")
        self.request("/sim/control", {"phase": "healthy"})
        self.assertEqual(self.request("/v1/state")[0], 200)

    def test_feed_datagrams_follow_the_pi_envelope_and_stop_while_offline(self):
        self.now += 12.25
        first = [json.loads(value) for value in self.server.datagrams()]
        self.assertEqual([value["kind"] for value in first], ["gps", "uwb", "radar", "lora"])
        for index, value in enumerate(first):
            self.assertEqual(set(value), {"v", "kind", "device", "rider_id", "session", "seq", "sent_at_ms", "body"})
            self.assertEqual((value["v"], value["device"], value["rider_id"], value["seq"]), (1, "pi0805", 1, index + 1))
            self.assertTrue(value["session"].startswith("sim-"))
            self.assertLessEqual(value["body"]["received_at_ms"], value["sent_at_ms"])
            self.assertLess(len(json.dumps(value)), 1252)
        self.assertEqual(json.loads(self.server.datagrams(("radar",))[0])["seq"], 5)
        self.request("/sim/control", {"phase": "uwb-loss"})
        self.assertEqual([json.loads(value)["kind"] for value in self.server.datagrams()], ["gps", "radar", "lora"])
        self.request("/sim/control", {"phase": "offline"})
        self.assertEqual(self.server.datagrams(), [])
        self.request("/sim/control", {"phase": "healthy"})
        self.assertEqual(json.loads(self.server.datagrams()[0])["seq"], 9)

    def test_feed_is_sent_as_udp_datagrams(self):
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

    def test_sharing_leases_expire_and_out_of_order_requests_do_not_undo_state(self):
        self.assertFalse(self.request("/v1/team")[1]["enabled"])
        self.request("/v1/team", {"session": "one", "sequence": 1, "enabled": True})
        self.assertEqual(len(self.request("/v1/team")[1]["members"]), 1)
        self.request("/v1/team", {"session": "one", "sequence": 3, "enabled": False})
        self.request("/v1/team", {"session": "one", "sequence": 2, "enabled": True})
        self.assertFalse(self.request("/v1/team")[1]["enabled"])
        self.request("/v1/team", {"session": "two", "sequence": 1, "enabled": True})
        self.assertTrue(self.request("/v1/team")[1]["enabled"])
        self.now += 6
        self.assertEqual(self.request("/v1/team")[1]["members"], [])
        self.assertEqual(self.request("/v1/team", {"enabled": "yes"})[0], 400)

    def test_restart_returns_to_the_bike_route_start_with_a_fresh_clock(self):
        self.now += 70
        before = self.request("/sim/phone")[1]
        self.assertEqual(self.request("/sim/restart", {}, token="wrong")[0], 401)
        self.assertEqual(self.request("/sim/restart", {})[0], 200)
        after = self.request("/sim/phone")[1]
        self.assertNotEqual(before["lat"], after["lat"])
        self.assertEqual((after["lat"], after["lon"]), self.server.route.points[0])
        self.assertEqual(after["timestamp"], self.server.epoch)
        self.assertEqual(self.request("/sim/status")[1]["elapsed_s"], 0)
        self.now += 1
        self.assertEqual(self.request("/sim/phone")[1]["timestamp"], after["timestamp"] + 1)


if __name__ == "__main__":
    unittest.main()
