import asyncio
import json
from pathlib import Path
import sys
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import urlopen

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from protocol import Decoder, assess, parse_frame
from receiver import Handler, NUS_SERVICE, NUS_TX, RadarState, ThreadingHTTPServer, receive


class ProtocolTests(unittest.TestCase):
    def test_fragmented_and_combined_notifications(self):
        wire = b"T,42,2,1,-5,15,1,30,120,8,50,0,20,90\nN,43\nT,44,0,0\r\n"
        expected = [42, 43, 44]
        for chunk_size in range(1, len(wire) + 1):
            decoder = Decoder()
            frames = []
            for i in range(0, len(wire), chunk_size):
                frames.extend(decoder.feed(wire[i:i + chunk_size]))
            self.assertEqual([f["sequence"] for f in frames], expected)
            self.assertEqual(frames[0]["targets"][0]["angle_deg"], -5)
            self.assertFalse(frames[1]["radar_present"])
            self.assertTrue(frames[2]["radar_present"])
            self.assertEqual(decoder.errors, 0)

    def test_invalid_frames_and_overflow_recover(self):
        invalid = [b"T,1,1,0", b"T,1,11,0", b"N,1,0", b"N,-1", b"N,4294967296",
                   b"T,1,1,0,128,2,1,20,10", b"T,1,1,0,0,2,2,20,10",
                   b"T,1,1,0,0,-1,1,20,10", b"T,1,0,0,extra", b"N, 2", b"N,\xff"]
        decoder = Decoder()
        self.assertEqual(decoder.feed(b"\n".join(invalid) + b"\n"), [])
        self.assertEqual(decoder.errors, len(invalid))
        self.assertEqual(decoder.feed(b"x" * 10000 + b"N,3\n"), [])
        self.assertEqual(len(decoder.buffer), 0)
        self.assertEqual(decoder.feed(b"N,4\n")[0]["sequence"], 4)

    def test_maximum_targets_and_sequence(self):
        frame = parse_frame(b"T,4294967295,10,255" + b",127,255,1,255,255" * 10)
        self.assertEqual(len(frame["targets"]), 10)
        self.assertEqual(parse_frame(b"T,0,0,0")["sequence"], 0)

    def test_warning_distance_ttc_and_direction(self):
        for distance, speed, direction, expected in [
            (60, 30, 1, "CAUTION"), (30, 2, 1, "WARNING"),
            (10, 2, 1, "DANGER"), (40, 72, 1, "DANGER"),
            (40, 36, 1, "WARNING"), (1, 30, 0, "SAFE"), (1, 0, 1, "SAFE")]:
            frame = parse_frame(f"T,1,1,0,0,{distance},{direction},{speed},100".encode())
            self.assertEqual(assess(frame["targets"])[0], expected)


class StateTests(unittest.TestCase):
    def test_empty_missing_stale_disconnect_and_reconnect(self):
        state = RadarState()
        self.assertEqual(state.snapshot()["warning"], "UNKNOWN")
        state.connection(True, "test")
        self.assertEqual(state.snapshot()["status"], "waiting")
        with patch("receiver.time.monotonic", return_value=100):
            state.accept(parse_frame(b"T,1,0,0"))
            self.assertEqual(state.snapshot()["warning"], "SAFE")
        with patch("receiver.time.monotonic", return_value=103):
            snapshot = state.snapshot()
            self.assertEqual(snapshot["status"], "stale")
            self.assertIsNone(snapshot["radar_present"])
            self.assertIsNone(snapshot["target_count"])
            self.assertEqual(snapshot["warning"], "UNKNOWN")
        state.accept(parse_frame(b"N,2"))
        self.assertEqual(state.snapshot()["status"], "radar_missing")
        self.assertFalse(state.snapshot()["radar_present"])
        state.accept(parse_frame(b"T,3,1,1,-5,5,1,30,100"))
        self.assertEqual(state.snapshot()["warning"], "DANGER")
        state.connection(False)
        self.assertEqual(state.snapshot()["targets"], [])
        state.connection(True, "test")
        self.assertEqual(state.snapshot()["status"], "waiting")
        self.assertEqual(state.snapshot()["connections"], 2)

    def test_http_health_and_latest(self):
        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        server.radar = RadarState()
        thread = threading.Thread(target=server.serve_forever)
        thread.start()
        url = f"http://127.0.0.1:{server.server_port}"
        try:
            with urlopen(url + "/latest") as response:
                self.assertEqual(json.load(response)["status"], "disconnected")
                self.assertEqual(response.headers["Cache-Control"], "no-store")
            with self.assertRaises(HTTPError) as error:
                urlopen(url + "/health")
            self.assertEqual(error.exception.code, 503)
            error.exception.close()
            server.radar.connection(True, "test")
            server.radar.accept(parse_frame(b"T,1,0,0"))
            with urlopen(url + "/health") as response:
                self.assertEqual(response.status, 200)
            with self.assertRaises(HTTPError) as error:
                urlopen(url + "/unknown")
            self.assertEqual(error.exception.code, 404)
            error.exception.close()
        finally:
            server.shutdown()
            server.server_close()
            thread.join()


class BLETests(unittest.IsolatedAsyncioTestCase):
    async def test_subscription_receive_and_shutdown(self):
        state = RadarState()
        subscribed = asyncio.Event()
        device = SimpleNamespace(address="test")

        class Scanner:
            @staticmethod
            async def find_device_by_filter(predicate, timeout):
                self.assertTrue(predicate(device, SimpleNamespace(local_name="LJH_RADAR")))
                return device

        class Client:
            def __init__(self, found, disconnected_callback, timeout):
                self.callback = disconnected_callback
                self.services = self

            def get_service(self, uuid):
                return self if uuid == NUS_SERVICE else None

            def get_characteristic(self, uuid):
                return self if uuid == NUS_TX else None

            async def __aenter__(self):
                return self

            async def __aexit__(self, *_):
                self.callback(self)

            async def start_notify(self, uuid, callback):
                callback(None, bytearray(b"T,1,1,0,-5,10,"))
                callback(None, bytearray(b"1,30,100\ninvalid\n"))
                subscribed.set()

        args = SimpleNamespace(address=None, name="LJH_RADAR", reconnect_after=12)
        task = asyncio.create_task(receive(state, args, Scanner, Client))
        await asyncio.wait_for(subscribed.wait(), 2)
        self.assertEqual(state.snapshot()["warning"], "DANGER")
        self.assertEqual(state.snapshot()["invalid_frames"], 1)
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task
        self.assertEqual(state.snapshot()["status"], "disconnected")


if __name__ == "__main__":
    unittest.main()
