"""Argos rear radar: ESP32 NUS notifications to a read-only local JSON API."""

import argparse
import asyncio
import contextlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import logging
import math
import signal
import threading
import time

from protocol import Decoder, assess

BLE_NAME = "LJH_RADAR"
NUS_SERVICE = "6e400001-b5a3-f393-e0a9-e50e24dcca9e"
NUS_TX = "6e400003-b5a3-f393-e0a9-e50e24dcca9e"
LOG = logging.getLogger("rear-radar")


class RadarState:
    def __init__(self, stale_after=2.0):
        self.lock = threading.Lock()
        self.stale_after = stale_after
        self.connected = False
        self.address = None
        self.frame = None
        self.received_at_ms = None
        self.received_monotonic = None
        self.frames_received = 0
        self.invalid_frames = 0
        self.connections = 0
        self.last_error = None

    def connection(self, connected, address=None, error=None):
        with self.lock:
            self.connected = connected
            self.last_error = error
            if connected:
                self.connections += 1
                self.address = address
            # Never reuse measurements across BLE sessions or after disconnect.
            self.frame = None
            self.received_at_ms = self.received_monotonic = None

    def accept(self, frame):
        with self.lock:
            self.frame = frame
            self.received_at_ms = time.time_ns() // 1_000_000
            self.received_monotonic = time.monotonic()
            self.frames_received += 1

    def errors(self, count):
        with self.lock:
            self.invalid_frames += count

    def snapshot(self):
        with self.lock:
            age = None if self.received_monotonic is None else max(0, time.monotonic() - self.received_monotonic)
            stale = age is None or age >= self.stale_after
            if not self.connected:
                status = "disconnected"
            elif self.frame is None:
                status = "waiting"
            elif stale:
                status = "stale"
            elif not self.frame["radar_present"]:
                status = "radar_missing"
            else:
                status = "ok"
            usable = status == "ok"
            warning, targets = assess(self.frame["targets"]) if usable else ("UNKNOWN", [])
            return {
                "schema_version": 1, "source": "rear-radar", "sensor": "LD2451",
                "status": status, "connected": self.connected, "device_address": self.address,
                "stale": stale, "radar_present": self.frame["radar_present"] if not stale and self.connected else None,
                "received_at_ms": self.received_at_ms,
                "age_seconds": round(age, 3) if age is not None else None,
                "sequence": self.frame["sequence"] if self.frame else None,
                "alarm": self.frame["alarm"] if usable else None,
                "warning": warning, "target_count": len(targets) if usable else None,
                "targets": targets, "frames_received": self.frames_received,
                "invalid_frames": self.invalid_frames, "connections": self.connections,
                "last_error": self.last_error,
            }


class Handler(BaseHTTPRequestHandler):
    def setup(self):
        self.request.settimeout(3)
        super().setup()

    def log_message(self, *_):
        pass

    def do_GET(self):
        if self.path in ("/latest", "/v1/rear-radar", "/health"):
            value = self.server.radar.snapshot()
            code = 503 if self.path == "/health" and value["status"] != "ok" else 200
        else:
            code, value = 404, {"error": "not found"}
        body = json.dumps(value, separators=(",", ":")).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        with contextlib.suppress(BrokenPipeError, ConnectionResetError):
            self.wfile.write(body)


async def receive(state, args, scanner=None, client_factory=None):
    if scanner is None:
        from bleak import BleakClient, BleakScanner
        scanner, client_factory = BleakScanner, BleakClient
    while True:
        try:
            if args.address:
                device = await scanner.find_device_by_address(args.address, timeout=10)
            else:
                # Firmware advertises its name, but does not advertise the NUS UUID.
                device = await scanner.find_device_by_filter(
                    lambda d, adv: adv.local_name == args.name, timeout=10)
            if device is None:
                raise RuntimeError("radar ESP32 not found")
            disconnected = asyncio.Event()

            def on_disconnect(_):
                state.connection(False)
                disconnected.set()

            decoder = Decoder()  # Partial bytes must not cross connection boundaries.

            def on_data(_, data):
                errors_before = decoder.errors
                for frame in decoder.feed(data):
                    state.accept(frame)
                state.errors(decoder.errors - errors_before)

            async with client_factory(device, disconnected_callback=on_disconnect, timeout=15) as client:
                service = client.services.get_service(NUS_SERVICE)
                if service is None or service.get_characteristic(NUS_TX) is None:
                    raise RuntimeError("ESP32 does not expose the expected radar NUS characteristic")
                state.connection(True, device.address)
                await client.start_notify(NUS_TX, on_data)
                LOG.info("Subscribed to %s (%s)", args.name, device.address)
                last_valid = state.frames_received
                silent_since = time.monotonic()
                while not disconnected.is_set():
                    try:
                        await asyncio.wait_for(disconnected.wait(), timeout=0.5)
                    except TimeoutError:
                        pass
                    if state.frames_received != last_valid:
                        last_valid = state.frames_received
                        silent_since = time.monotonic()
                    if time.monotonic() - silent_since >= args.reconnect_after:
                        raise RuntimeError("no valid radar packets; reconnecting")
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            state.connection(False, error=str(exc))
            LOG.warning("BLE receiver: %s", exc)
        finally:
            # Preserve the diagnostic set by the error handler.
            with state.lock:
                state.connected = False
                state.frame = None
                state.received_at_ms = state.received_monotonic = None
        await asyncio.sleep(3)


async def run(args):
    state = RadarState(args.stale_after)
    server = ThreadingHTTPServer((args.bind, args.port), Handler)
    server.radar = state
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    LOG.info("Rear radar API at http://%s:%s/latest", args.bind, args.port)
    task = asyncio.create_task(receive(state, args))
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(sig, task.cancel)
    try:
        await task
    finally:
        server.shutdown()
        server.server_close()
        worker.join()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--name", default=BLE_NAME)
    parser.add_argument("--address", help="pin an ESP32 Bluetooth MAC address")
    parser.add_argument("--bind", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8768)
    parser.add_argument("--stale-after", type=float, default=2.0)
    parser.add_argument("--reconnect-after", type=float, default=12.0)
    args = parser.parse_args()
    if not math.isfinite(args.stale_after) or not math.isfinite(args.reconnect_after) or not 0 < args.stale_after < args.reconnect_after:
        parser.error("timeouts must be finite with 0 < stale-after < reconnect-after")
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    with contextlib.suppress(asyncio.CancelledError, KeyboardInterrupt):
        asyncio.run(run(args))


if __name__ == "__main__":
    main()
