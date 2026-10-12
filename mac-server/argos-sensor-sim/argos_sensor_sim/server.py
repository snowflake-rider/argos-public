"""Pi-compatible HTTP projection, phone feed and process-local simulator controls."""
from dataclasses import replace
import hmac
import ipaddress
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import socket
import threading
import time
from urllib.parse import urlsplit

from .model import FEED_KINDS, SCENARIOS, Simulation
from .route import ROUTE

DEFAULT_TOKEN = "argos-simulation-only"


def validate_token(token):
    if not token or not token.isascii() or any(ord(char) < 33 or ord(char) > 126 for char in token):
        raise ValueError("ARGOS_SIM_TOKEN must be nonempty printable ASCII without spaces")
    return token


class SimulatorServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, address, simulation, scenario="healthy", token=DEFAULT_TOKEN, clock=time.monotonic):
        if scenario not in SCENARIOS:
            raise ValueError("Unknown scenario")
        validate_token(token)
        host = address[0]
        try:
            loopback = ipaddress.ip_address(host).is_loopback
        except ValueError:
            loopback = host == "localhost"
        if not loopback and token == DEFAULT_TOKEN:
            raise ValueError("Set a custom ARGOS_SIM_TOKEN when binding beyond loopback")
        self.simulation, self.scenario, self.token = simulation, scenario, token
        self.clock, self.started = clock, clock()
        self.lock = threading.Lock()
        self.leases, self.requests, self.pushed = {}, {}, 0
        super().__init__(address, Handler)

    def datagrams(self, kinds=FEED_KINDS):
        """The Pi's phone feed: one datagram per reading, none during an outage."""
        with self.lock:
            elapsed = max(0, self.clock() - self.started)
            bodies, config, result = self.simulation.feed(elapsed, self.scenario), self.simulation.config, []
            for kind in kinds:
                if bodies[kind] is not None:
                    self.pushed += 1
                    result.append(json.dumps({
                        "v": 1, "kind": kind, "device": "pi0805" if config.rider_id == 1 else "pi2304",
                        "rider_id": config.rider_id, "session": config.run_id, "seq": self.pushed,
                        "sent_at_ms": config.epoch_ms + round(elapsed * 1000), "body": bodies[kind]},
                        allow_nan=False, separators=(",", ":")).encode())
            return result

    def push(self, target, stop):
        """Send like the Pi: the radar twice a second, the other readings once a second."""
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sender:
            tick = 0
            while not stop.wait(.5):
                for datagram in self.datagrams() if tick % 2 == 0 else self.datagrams(("radar",)):
                    try:
                        sender.sendto(datagram, target)
                    except OSError:
                        pass  # Like the Pi, a failed send is not retried.
                tick += 1

    def _sharing(self, now):
        # Remember sequence numbers for an hour so delayed enable requests do
        # not override an explicit disable. Bound clients to keep memory finite.
        self.leases = {key: value for key, value in self.leases.items() if now - value[3] < 3600}
        return any(enabled and expiry > now for _, enabled, expiry, _ in self.leases.values())

    def dispatch(self, method, path, body):
        with self.lock:
            now = self.clock()
            elapsed = max(0, now - self.started)
            phase, _ = self.simulation.phase(self.scenario, elapsed)
            sharing = self._sharing(now)
            if method == "GET" and path == "/sim/status":
                config = self.simulation.config
                return 200, {"schema_version": 1, "synthetic": True, "ok": True,
                             "run_id": config.run_id, "elapsed_s": round(elapsed, 3),
                             "scenario": self.scenario, "active_scenario": phase, "sharing": sharing,
                             "route": ROUTE.name, "distance_m": round(ROUTE.length, 1),
                             "speed_kmh": config.speed_kmh, "loop": config.loop,
                             "requests": dict(self.requests)}
            if method == "POST" and path == "/sim/restart":
                # Back to the start of the route. Timestamps carry on from where they were,
                # so the app sees fresh readings; finish any recording before calling this.
                config = self.simulation.config
                self.simulation = Simulation(replace(config, epoch_ms=config.epoch_ms + round(elapsed * 1000)))
                self.started = now
                return 200, {"ok": True, "synthetic": True, "elapsed_s": 0}
            if method == "POST" and path == "/sim/control":
                if set(body) != {"scenario"} or not isinstance(body["scenario"], str) or body["scenario"] not in SCENARIOS:
                    return 400, {"ok": False, "error": "Expected one supported scenario"}
                self.scenario = body["scenario"]
                return 200, {"ok": True, "synthetic": True, "scenario": self.scenario}
            # Limit counters to known endpoints; arbitrary requests do not grow state.
            paths = ("/v1/state", "/v1/rear-radar", "/v1/team", "/sim/phone", "/sim/sensors", "/sim/uwb", "/sim/lora", "/sim/vision")
            if path not in paths:
                return 404, {"ok": False, "error": "Unknown endpoint"}
            key = f"{method} {path}"
            self.requests[key] = self.requests.get(key, 0) + 1
            if phase == "offline" and path.startswith("/v1/"):
                return 503, {"ok": False, "synthetic": True, "error": "Simulated Pi outage"}
            if method == "POST" and path == "/v1/team":
                session, sequence, enabled = body.get("session"), body.get("sequence"), body.get("enabled")
                if not isinstance(session, str) or not 0 < len(session) <= 128 or type(sequence) is not int or not 0 <= sequence <= 2**53 - 1 or type(enabled) is not bool:
                    return 400, {"ok": False, "error": "Expected session, nonnegative integer sequence and boolean enabled"}
                previous = self.leases.get(session)
                if previous is None and len(self.leases) >= 1024:
                    return 429, {"ok": False, "error": "Too many simulator sessions"}
                if previous is None or sequence > previous[0]:
                    self.leases[session] = (sequence, enabled, now + 15, now)
                return 200, {"synthetic": True, "enabled": self._sharing(now)}
            if method != "GET":
                return 405, {"ok": False, "error": "Method not allowed"}
            if path == "/sim/sensors":
                return 200, self.simulation.snapshot(elapsed, self.scenario)
            return 200, self.simulation.api(elapsed, self.scenario, sharing)[path]


class Handler(BaseHTTPRequestHandler):
    def setup(self):
        self.request.settimeout(3)
        super().setup()

    def log_message(self, *_):
        pass

    def do_GET(self):
        self.respond("GET")

    def do_POST(self):
        self.respond("POST")

    def respond(self, method):
        supplied = self.headers.get("Authorization", "").encode("utf-8")
        expected = ("Bearer " + self.server.token).encode("ascii")
        if self.headers.get("Origin"):
            code, result = 403, {"ok": False, "error": "Use the CLI or a native client"}
        elif not hmac.compare_digest(supplied, expected):
            code, result = 401, {"ok": False, "error": "Simulator bearer token required"}
        else:
            try:
                lengths = self.headers.get_all("Content-Length", [])
                if len(lengths) > 1 or self.headers.get("Transfer-Encoding"):
                    raise ValueError("Unsupported request framing")
                length = int(lengths[0]) if lengths else 0
                if not 0 <= length <= 8192:
                    raise ValueError("Body too large")
                raw = self.rfile.read(length)
                if len(raw) != length:
                    raise ValueError("Truncated body")
                body = json.loads(raw, parse_constant=lambda _: (_ for _ in ()).throw(ValueError())) if raw else {}
                if not isinstance(body, dict):
                    raise ValueError("Body must be an object")
                code, result = self.server.dispatch(method, urlsplit(self.path).path, body)
            except (ValueError, UnicodeError, TimeoutError, RecursionError):
                code, result = 400, {"ok": False, "error": "Invalid JSON request"}
        raw = json.dumps(result, allow_nan=False, separators=(",", ":")).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        try:
            self.wfile.write(raw)
        except (BrokenPipeError, ConnectionResetError, TimeoutError):
            pass
