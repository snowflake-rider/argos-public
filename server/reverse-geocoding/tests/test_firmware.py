"""Python-produced Protobuf -> actual nanopb C decoder, with memory sanitizers."""
from datetime import datetime, timezone
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from argos_reverse import location_pb2 as pb
from argos_reverse.model import enrich, location_from_gps
from fixtures import gps, naver_payload

ROOT = Path(__file__).resolve().parents[1]


class FirmwareTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not shutil.which("clang"):
            raise unittest.SkipTest("clang required for firmware host tests")
        cls.temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.temp.cleanup)
        cls.runner = Path(cls.temp.name) / "decoder"
        sources = ["tests/decoder_harness.c", "firmware/reverse_http.c", "firmware/generated/location.pb.c",
                   "firmware/nanopb/pb_common.c", "firmware/nanopb/pb_decode.c"]
        subprocess.run(["clang", "-std=c11", "-Wall", "-Wextra", "-Werror", "-g",
                        "-fsanitize=address,undefined", "-fno-omit-frame-pointer", "-Ifirmware",
                        "-Ifirmware/generated", "-Ifirmware/nanopb", *sources, "-o", str(cls.runner)],
                       cwd=ROOT, check=True, capture_output=True)

    def setUp(self):
        class Provider:
            def reverse(self, latitude, longitude):
                return pb.OK, naver_payload()
        # Take the reference time after both simulated GPS receipts.
        samples = [gps(user) for user in (1, 2)]
        now = datetime.now(timezone.utc)
        locations = [enrich(location_from_gps(sample["user_id"], sample, now), Provider())
                     for sample in samples]
        self.assertEqual([item.state for item in locations], [pb.LIVE, pb.LIVE])
        self.packet = pb.LocationResponse(schema_version=1, generated_at=now.isoformat(),
                                           locations=locations, poll_after_ms=10000)

    def framed(self, body=None, headers=None):
        if body is None:
            body = self.packet.SerializeToString()
        if headers is None:
            headers = f"Content-Length: {len(body)}\r\nContent-Type: application/x-protobuf\r\n"
        return b"HTTP/1.1 200 OK\r\n" + headers.encode() + b"\r\n" + body

    def decode(self, data, chunk=512, expected=0):
        source = Path(self.temp.name) / "synthetic.http"
        source.write_bytes(data)
        result = subprocess.run([str(self.runner), str(source), str(chunk)], capture_output=True, text=True)
        self.assertEqual(result.returncode, expected, result.stderr)
        self.assertNotIn("runtime error", result.stderr)
        return result.stdout

    def test_korean_and_uint64_survive_every_fragment_size(self):
        for chunk in (1, 7, 512, 4096, 10000):
            with self.subTest(chunk=chunk):
                output = self.decode(self.framed(), chunk)
                self.assertIn("2 1 2 9007199254740993", output)
                self.assertIn("경기도 테스트시 테스트로 10-2", output)

    def test_bounds_truncation_and_header_rejection(self):
        valid = self.framed()
        for headers in ("Content-Length: 7000\r\nContent-Type: application/x-protobuf\r\n",
                        "Content-Length: 1\r\nContent-Length: 1\r\nContent-Type: application/x-protobuf\r\n",
                        "Content-Length: 1\r\nContent-Type: application/json\r\n",
                        "Content-Length: 1\r\nContent-Type: application/x-protobuf\r\nTransfer-Encoding: chunked\r\n",
                        "X-Padding: " + "a" * 1100 + "\r\n"):
            self.decode(self.framed(headers=headers), expected=23)
        self.decode(valid[:-1], expected=24)
        self.decode(valid + b"extra", chunk=10000, expected=23)
        self.decode(valid.replace(b"200 OK", b"503 Unavailable"), expected=23)
        self.decode(self.framed(body=b"invalid protobuf"), expected=23)

    def test_semantic_errors_and_oversized_strings_are_rejected(self):
        original = self.packet.SerializeToString()
        mutations = [lambda p: setattr(p, "schema_version", 2),
                     lambda p: setattr(p.locations[1], "user_id", 1),
                     lambda p: setattr(p.locations[0].point, "latitude_deg", float("nan")),
                     lambda p: setattr(p.locations[0], "display_text", "가" * 81),
                     lambda p: setattr(p.locations[0], "display_text", "bad\naddress"),
                     lambda p: setattr(p.locations[0], "age_seconds", 11)]
        for mutate in mutations:
            self.packet.ParseFromString(original)
            mutate(self.packet)
            self.decode(self.framed(), expected=23)

    def test_busy_response_is_drained_without_decoding_or_losing_framing(self):
        body = b'{"error":{"code":"busy","message":"Retry later"}}'
        response = (b"HTTP/1.1 429 TOO MANY REQUESTS\r\nContent-Type: application/json\r\n"
                    + f"Content-Length: {len(body)}\r\n\r\n".encode() + body)
        for chunk in (1, 7, 512, 10000):
            with self.subTest(chunk=chunk):
                self.decode(response, chunk=chunk, expected=25)
        self.decode(response[:-1], expected=24)
        self.decode(response + b"extra", chunk=10000, expected=23)
        self.decode(response.replace(b"application/json", b"application/x-protobuf"), expected=23)

    def test_request_format_and_injection_rejection(self):
        subprocess.run([str(self.runner), "request"], check=True, capture_output=True)
