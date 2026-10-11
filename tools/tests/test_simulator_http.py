import json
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
        for path in ("/v1/state", "/v1/team", "/v1/rear-radar", "/v1/lora", "/v1/telemetry", "/sim/phone"):
            code, body = self.request(path)
            self.assertEqual(code, 200)
            self.assertTrue(body["synthetic"])
        self.assertEqual(self.request("/unknown")[0], 404)
        self.assertEqual(self.request("/sim/control", {"phase": "unknown"})[0], 400)
        self.request("/sim/control", {"phase": "offline"})
        self.assertEqual(self.request("/v1/state")[0], 503)
        self.assertEqual(self.request("/v1/lora")[0], 503)
        self.assertEqual(self.request("/v1/telemetry")[0], 503)
        self.assertEqual(self.request("/sim/phone")[0], 503)
        self.assertEqual(self.request("/sim/status")[1]["phase"], "offline")
        self.request("/sim/control", {"phase": "healthy"})
        self.assertEqual(self.request("/v1/state")[0], 200)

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
