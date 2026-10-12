import hmac
import json
import socket
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

from .route import Route
from .sensors import PHASES, active_phase, readings

DEFAULT_TOKEN = "argos-simulation-only"


class Simulator(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, address, token=DEFAULT_TOKEN, speed=18, phase="healthy", loop=False, clock=time.monotonic):
        if not token or phase not in (*PHASES, "cycle"):
            raise ValueError("A token and valid phase are required")
        self.route = Route()
        self.route.sample(0, speed)
        self.token, self.speed, self.phase, self.loop = token, speed, phase, loop
        self.clock, self.started, self.epoch = clock, clock(), time.time()
        self.lock, self.leases, self.counts = threading.Lock(), {}, {}
        self.session, self.sequence = "sim-" + uuid.uuid4().hex[:12], 0
        super().__init__(address, Handler)

    def datagrams(self, kinds=("gps", "uwb", "radar", "lora")):
        """The Pi's phone feed as pi0805: one datagram per reading, none during an outage."""
        with self.lock:
            elapsed = max(0, self.clock() - self.started)
            phase = active_phase(self.phase, elapsed)
            if phase == "offline":
                return []
            bodies = readings(self.route, elapsed, self.epoch, self.speed, phase, self.loop, self.session)["feed"]
            result = []
            for kind in kinds:
                if bodies[kind] is not None:
                    self.sequence += 1
                    result.append(json.dumps({
                        "v": 1, "kind": kind, "device": "pi0805", "rider_id": 1, "session": self.session,
                        "seq": self.sequence, "sent_at_ms": int((self.epoch + elapsed) * 1000),
                        "body": bodies[kind]}, allow_nan=False, separators=(",", ":")).encode())
            return result

    def push(self, target, stop):
        """Send like the Pi: the radar twice a second, the other readings once a second."""
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sender:
            tick = 0
            while not stop.wait(0.5):
                for datagram in self.datagrams() if tick % 2 == 0 else self.datagrams(("radar",)):
                    try:
                        sender.sendto(datagram, target)
                    except OSError:
                        pass  # Like the Pi, a failed send is not retried.
                tick += 1

    def enabled(self):
        return any(enabled and expires > self.clock() for _, enabled, expires in self.leases.values())

    def dispatch(self, method, path, body):
        with self.lock:
            key = method + " " + path
            self.counts[key] = self.counts.get(key, 0) + 1
            elapsed = max(0, self.clock() - self.started)
            phase = active_phase(self.phase, elapsed)
            if method == "GET" and path == "/sim/status":
                return 200, {"synthetic": True, "scenario": self.route.scenario,
                    "distance_m": self.route.length, "elapsed_s": elapsed, "speed_kmh": self.speed, "loop": self.loop,
                    "phase": phase, "selected_phase": self.phase, "sharing": self.enabled(),
                    "requests": dict(self.counts)}
            if method == "POST" and path == "/sim/restart":
                self.started, self.epoch = self.clock(), time.time()
                return 200, {"synthetic": True, "elapsed_s": 0}
            if method == "POST" and path == "/sim/control":
                if body.get("phase") not in (*PHASES, "cycle"):
                    return 400, {"error": "Unknown phase", "phases": [*PHASES, "cycle"]}
                self.phase = body["phase"]
                return 200, {"synthetic": True, "phase": self.phase}
            if phase == "offline":
                return 503, {"error": "Simulated Pi outage", "synthetic": True}
            if method == "POST" and path == "/v1/team":
                session, sequence, enabled = body.get("session"), body.get("sequence"), body.get("enabled")
                if not isinstance(session, str) or not 0 < len(session) <= 128 or type(sequence) is not int or sequence < 0 or type(enabled) is not bool:
                    return 400, {"error": "Expected session, nonnegative sequence, and enabled boolean"}
                previous = self.leases.get(session)
                if previous is None or sequence > previous[0]:
                    self.leases[session] = (sequence, enabled, self.clock() + 5)
                return 200, {"enabled": self.enabled()}
            if method == "GET":
                payload = readings(self.route, elapsed, self.epoch, self.speed, phase, self.loop).get(path)
                if payload is not None:
                    if path == "/v1/team":
                        payload["enabled"] = self.enabled()
                        if not payload["enabled"]:
                            payload["members"] = []
                    return 200, payload
            return 404, {"error": "Unknown simulator endpoint"}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def do_GET(self):
        self.respond("GET")

    def do_POST(self):
        self.respond("POST")

    def respond(self, method):
        self.connection.settimeout(3)
        if self.headers.get("Origin"):
            code, value = 403, {"error": "Browser control is disabled; use the CLI"}
        elif not hmac.compare_digest(self.headers.get("Authorization", ""), "Bearer " + self.server.token):
            code, value = 401, {"error": "Simulator token required"}
        else:
            try:
                length = int(self.headers.get("Content-Length", 0))
                if not 0 <= length <= 8192:
                    raise ValueError("Invalid body length")
                body = json.loads(self.rfile.read(length)) if length else {}
                if not isinstance(body, dict):
                    raise ValueError("Expected an object")
                code, value = self.server.dispatch(method, urlsplit(self.path).path, body)
            except (ValueError, TimeoutError):
                code, value = 400, {"error": "Invalid JSON request"}
        data = json.dumps(value, allow_nan=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)
