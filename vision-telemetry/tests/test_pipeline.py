import json
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.error
import urllib.request
import uuid

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from codec import Codec
from detector import count_classes


def sample():
    return dict(schema_version=1, source_id="nano08", session_id=str(uuid.uuid4()),
                sequence=1, captured_at_ms=int(time.time() * 1000), humans=2,
                bicycles=1, motorcycles=2, bikes=3, cars=4, inference_ms=15.5,
                processing_fps=20.0, frame_width=640, frame_height=480,
                model="yolov8n-tensorrt-fp16-320", source_kind="webcam")


class PipelineTest(unittest.TestCase):
    def test_coco_counts_and_zero(self):
        self.assertEqual(count_classes([0, 0, 1, 2, 3, 3, 5]),
                         dict(humans=2, bicycles=1, motorcycles=2, bikes=3, cars=1))
        self.assertEqual(sum(count_classes([]).values()), 0)

    def test_nanopb_roundtrip_and_rejection(self):
        codec = Codec()
        data = sample()
        encoded = codec.encode_json(json.dumps(data))
        self.assertEqual(codec.decode(encoded), data)
        self.assertLess(len(encoded), len(json.dumps(data)))
        for payload in (b"", b"garbage", encoded[:-1], b"x" * 1025):
            with self.assertRaises(ValueError):
                codec.decode(payload)
        for key, value in (("humans", -1), ("cars", 2**32), ("bikes", 99),
                           ("model", "x" * 64), ("processing_fps", float("nan"))):
            invalid = dict(data, **{key: value})
            with self.assertRaises(ValueError):
                codec.encode_json(json.dumps(invalid))

    def test_http_storage_dedup_and_restart(self):
        import socket
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        with tempfile.TemporaryDirectory() as directory:
            db = Path(directory) / "counts.sqlite3"
            command = [sys.executable, "receiver.py", "--bind", "127.0.0.1",
                       "--sender-ip", "127.0.0.1", "--port", str(port), "--database", str(db)]
            base = "http://127.0.0.1:{}".format(port)
            def start():
                process = subprocess.Popen(command, cwd=str(Path(__file__).resolve().parents[1]),
                                           stdout=subprocess.DEVNULL)
                for _ in range(50):
                    try:
                        with urllib.request.urlopen(base + "/health", timeout=0.2):
                            return process
                    except OSError:
                        time.sleep(0.05)
                process.terminate()
                process.wait()
                self.fail("receiver did not start")
            def post(payload):
                return urllib.request.urlopen(urllib.request.Request(
                    base + "/v1/counts", data=payload,
                    headers={"Content-Type": "application/x-protobuf"}), timeout=3)
            process = start()
            data = sample()
            payload = Codec().encode_json(json.dumps(data))
            try:
                for _ in range(2):
                    with post(payload) as response:
                        self.assertTrue(json.load(response)["stored"])
                with self.assertRaises(urllib.error.HTTPError) as error:
                    post(b"invalid")
                self.assertEqual(error.exception.code, 400)
                error.exception.close()
                with sqlite3.connect(str(db)) as connection:
                    self.assertEqual(connection.execute("SELECT COUNT(*) FROM counts").fetchone()[0], 1)
            finally:
                process.terminate()
                process.wait()
            process = start()
            try:
                with urllib.request.urlopen(base + "/latest") as response:
                    latest = json.load(response)
                self.assertEqual(latest["counts"], data)
                self.assertFalse(latest["stale"])
                data["source_kind"] = "validation"
                data["sequence"] = 2
                with post(Codec().encode_json(json.dumps(data))):
                    pass
                with urllib.request.urlopen(base + "/latest") as response:
                    self.assertEqual(json.load(response)["counts"]["sequence"], 1)
            finally:
                process.terminate()
                process.wait()


if __name__ == "__main__":
    unittest.main()
