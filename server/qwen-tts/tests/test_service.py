import http.client
import io
import json
from pathlib import Path
import socket
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
import wave

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from backend import MAX_TOKENS, QwenBackend, SynthesisError, pcm16_wav
from server import MAX_BODY_BYTES, SpeechServer, read_env, validate_text

TOKEN = "test-only-token-" + "x" * 32


def fixture_wav():
    output = io.BytesIO()
    with wave.open(output, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(24000)
        wav.writeframes(b"\x01\x00" * 24000)
    return output.getvalue()


class FakeBackend:
    def __init__(self):
        self.calls = []
        self.started = threading.Event()
        self.release = threading.Event()
        self.release.set()
        self.failure = False

    def synthesize(self, text):
        self.calls.append(text)
        self.started.set()
        self.release.wait(3)
        if self.failure:
            raise SynthesisError("private summary must not reach the response")
        return fixture_wav()


class HTTPTests(unittest.TestCase):
    def setUp(self):
        self.backend = FakeBackend()
        self.server = SpeechServer(("127.0.0.1", 0), self.backend, TOKEN)
        self.thread = threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.backend.release.set()
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(2)

    def request(self, body=None, headers=None, method="POST", path="/synthesize"):
        connection = http.client.HTTPConnection(*self.server.server_address, timeout=4)
        supplied = {"Authorization": f"Bearer {TOKEN}", "Content-Type": "application/json"}
        if headers:
            supplied.update(headers)
        if body is None and method == "POST":
            body = json.dumps({"text": "주행 요약을 알려 줄게."}).encode()
        connection.request(method, path, body=body, headers=supplied)
        response = connection.getresponse()
        result = response.status, dict(response.getheaders()), response.read()
        connection.close()
        return result

    def test_health_is_public_and_does_not_include_secret_or_text(self):
        status, headers, raw = self.request(method="GET", path="/health", headers={"Authorization": ""})
        self.assertEqual(status, 200)
        self.assertTrue(json.loads(raw)["ready"])
        self.assertNotIn(TOKEN.encode(), raw)
        self.assertEqual(headers["Cache-Control"], "no-store")

    def test_missing_and_wrong_auth_never_run_backend(self):
        for authorization in ("", "Bearer wrong", f"Basic {TOKEN}"):
            self.assertEqual(self.request(headers={"Authorization": authorization})[0], 401)
        self.assertEqual(self.backend.calls, [])

    def test_output_is_pcm16_mono_24k_wav(self):
        status, headers, raw = self.request()
        self.assertEqual(status, 200)
        self.assertEqual(headers["Content-Type"], "audio/wav")
        self.assertEqual(headers["Cache-Control"], "no-store")
        with wave.open(io.BytesIO(raw), "rb") as wav:
            self.assertEqual((wav.getnchannels(), wav.getsampwidth(), wav.getframerate()), (1, 2, 24000))

    def test_bad_json_invalid_text_and_extra_fields_do_not_run_model(self):
        for payload in (b"{", b"\xff", b"[]", b'{"text":null}', b'{"text":""}',
                        json.dumps({"text": "가" * 401}).encode(), b'{"text":"a\\u0000b"}',
                        b'{"text":"hello","reference":"https://example.com/voice.wav"}'):
            self.assertEqual(self.request(body=payload)[0], 400)
        self.assertEqual(self.backend.calls, [])

    def test_body_and_content_type_are_bounded_before_model(self):
        self.assertEqual(self.request(body=b"x" * (MAX_BODY_BYTES + 1))[0], 413)
        self.assertEqual(self.request(headers={"Content-Type": "text/plain"})[0], 415)
        self.assertEqual(self.request(headers={"Transfer-Encoding": "chunked"})[0], 400)
        self.assertEqual(self.request(headers={"Expect": "100-continue"})[0], 400)
        self.assertEqual(self.backend.calls, [])

    def test_duplicate_content_length_is_rejected(self):
        with socket.create_connection(self.server.server_address, timeout=2) as connection:
            connection.sendall((f"POST /synthesize HTTP/1.0\r\nAuthorization: Bearer {TOKEN}\r\n"
                                "Content-Type: application/json\r\nContent-Length: 2\r\nContent-Length: 2\r\n\r\n{}").encode())
            self.assertIn(b" 411 ", connection.recv(4096))
        self.assertEqual(self.backend.calls, [])

    def test_busy_is_immediate_and_health_stays_available(self):
        self.backend.release.clear()
        first = []
        request = threading.Thread(target=lambda: first.append(self.request()))
        request.start()
        self.assertTrue(self.backend.started.wait(2))
        started = time.monotonic()
        status, headers, raw = self.request()
        self.assertEqual(status, 503)
        self.assertEqual(json.loads(raw), {"error": "busy"})
        self.assertEqual(headers["Retry-After"], "2")
        self.assertLess(time.monotonic() - started, 0.5)
        health = self.request(method="GET", path="/health")
        self.assertTrue(json.loads(health[2])["busy"])
        self.backend.release.set()
        request.join(2)
        self.assertEqual(first[0][0], 200)
        self.assertEqual(len(self.backend.calls), 1)

    def test_failure_returns_no_audio_and_gate_recovers(self):
        self.backend.failure = True
        status, _, raw = self.request()
        self.assertEqual(status, 502)
        self.assertEqual(json.loads(raw), {"error": "synthesis_failed"})
        self.assertNotIn(b"private", raw)
        self.backend.failure = False
        self.assertEqual(self.request()[0], 200)


class ValidationTests(unittest.TestCase):
    def test_exact_text_limit_and_unicode(self):
        self.assertEqual(validate_text({"text": "가" * 400}), "가" * 400)
        self.assertEqual(validate_text({"text": "  테스트.  "}), "테스트.")
        for value in ({"text": "\u200b"}, {"text": "one\ntwo"}, {"text": "\ud800"}):
            with self.assertRaises(ValueError):
                validate_text(value)

    def test_env_is_literal_and_does_not_accept_paths_or_shell(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "test.env"
            path.write_text("ARGOS_TTS_TOKEN=$(do-not-execute)\nARGOS_TTS_PORT=18769\n")
            self.assertEqual(read_env(path)["ARGOS_TTS_TOKEN"], "$(do-not-execute)")
            path.write_text("ARGOS_TTS_REFERENCE=/etc/passwd\n")
            with self.assertRaises(ValueError):
                read_env(path)

    def test_audio_rejects_silence_nonfinite_stereo_and_oversize(self):
        import numpy as np
        for value in (np.zeros(24000), np.full(24000, np.nan), np.full(24000, np.inf),
                      np.ones((24000, 2)), np.ones(24000 * 120 + 1), np.ones(10)):
            with self.assertRaises(SynthesisError):
                pcm16_wav(value)

    def test_pcm_conversion_attenuates_clipping_and_does_not_boost(self):
        import numpy as np
        for amplitude in (0.25, 2.0):
            raw = pcm16_wav(np.full(24000, amplitude))
            with wave.open(io.BytesIO(raw), "rb") as wav:
                samples = np.frombuffer(wav.readframes(wav.getnframes()), dtype="<i2")
            expected = round(min(amplitude, 0.99) * 32767)
            self.assertTrue(np.all(samples == expected))

    def test_token_cap_is_rejected_before_audio_conversion(self):
        from types import SimpleNamespace
        backend = QwenBackend.__new__(QwenBackend)
        backend.reference = object()
        backend.reference_text = "reference"
        backend.model = SimpleNamespace(generate=lambda **kwargs: iter([SimpleNamespace(token_count=MAX_TOKENS)]))
        fake_mx = SimpleNamespace(random=SimpleNamespace(seed=lambda _: None), clear_cache=lambda: None)
        with patch.dict(sys.modules, {"mlx.core": fake_mx, "mlx": SimpleNamespace(core=fake_mx)}):
            with self.assertRaisesRegex(SynthesisError, "finish naturally"):
                backend.synthesize("test")


if __name__ == "__main__":
    unittest.main()
