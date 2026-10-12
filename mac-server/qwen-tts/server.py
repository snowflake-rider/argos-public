#!/usr/bin/env python3
"""Internal authenticated speech service; summaries and output audio never touch disk."""

from __future__ import annotations

import argparse
import hmac
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import signal
import socket
import threading
import unicodedata

from backend import MODEL, MAX_WAV_BYTES, QwenBackend, SynthesisError

DEFAULT_CONFIG = Path.home() / ".config/argos/qwen-tts"
MAX_BODY_BYTES = 8_192
MAX_TEXT_CHARACTERS = 400
SOCKET_TIMEOUT = 5


def read_env(path: Path) -> dict[str, str]:
    """Read literal KEY=value pairs, never source shell code or interpolate values."""
    if not path.exists():
        return {}
    if path.stat().st_size > 16_384:
        raise ValueError("Qwen service environment file is unexpectedly large.")
    values = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line or line.startswith("#"):
            continue
        key, separator, value = line.partition("=")
        if not separator or key not in {"ARGOS_TTS_TOKEN", "ARGOS_TTS_PORT"} or key in values:
            raise ValueError("Invalid or duplicate Qwen service environment setting.")
        values[key] = value
    return values


def validate_token(value: str) -> str:
    if not (32 <= len(value) <= 256) or not value.isascii() or any(c.isspace() for c in value):
        raise ValueError("ARGOS_TTS_TOKEN must be 32–256 ASCII characters without whitespace.")
    if any(ord(c) < 33 or ord(c) > 126 for c in value):
        raise ValueError("ARGOS_TTS_TOKEN contains invalid characters.")
    return value


def validate_text(payload: object) -> str:
    if not isinstance(payload, dict) or set(payload) != {"text"} or not isinstance(payload["text"], str):
        raise ValueError("Expected a JSON object containing only a text string.")
    text = payload["text"].strip()
    if not 1 <= len(text) <= MAX_TEXT_CHARACTERS:
        raise ValueError("Text must contain 1–400 characters.")
    if any(unicodedata.category(c).startswith("C") for c in text):
        raise ValueError("Text cannot contain control characters.")
    return unicodedata.normalize("NFC", text)


class SpeechServer(ThreadingHTTPServer):
    daemon_threads = True
    block_on_close = False
    allow_reuse_address = True
    request_queue_size = 8

    def __init__(self, address, backend, token: str):
        self.backend = backend
        self.token = validate_token(token)
        self.gpu = threading.Lock()
        self.connections = threading.BoundedSemaphore(16)
        super().__init__(address, SpeechHandler)

    def get_request(self):
        connection, address = super().get_request()
        connection.settimeout(SOCKET_TIMEOUT)
        return connection, address

    def process_request(self, request, client_address):
        if not self.connections.acquire(blocking=False):
            try:
                request.sendall(b"HTTP/1.0 503 Service Unavailable\r\nContent-Length: 0\r\nConnection: close\r\n\r\n")
            except OSError:
                pass
            self.shutdown_request(request)
            return
        try:
            super().process_request(request, client_address)
        except BaseException:
            self.connections.release()
            raise

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self.connections.release()

    def handle_error(self, request, client_address):
        # Avoid standard tracebacks/request details retaining summary text in logs.
        print("Qwen HTTP handler failed.", flush=True)


class SpeechHandler(BaseHTTPRequestHandler):
    server: SpeechServer
    server_version = "ArgosQwenTTS"
    sys_version = ""

    def log_message(self, *args):
        pass

    def reply(self, status: int, body: bytes, content_type: str, *, busy: bool = False):
        self.close_connection = True
        try:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Connection", "close")
            if busy:
                self.send_header("Retry-After", "2")
            self.end_headers()
            self.wfile.write(body)
        except OSError:
            pass

    def error(self, status: int, code: str):
        self.reply(status, json.dumps({"error": code}).encode(), "application/json", busy=code == "busy")

    def do_GET(self):
        if self.path != "/health":
            self.error(404, "not_found")
            return
        self.reply(200, json.dumps({
            "service": "argos-qwen-tts", "ready": True,
            "busy": self.server.gpu.locked(), "model": MODEL,
        }).encode(), "application/json")

    def do_POST(self):
        if self.path != "/synthesize":
            self.error(404, "not_found")
            return
        authorizations = self.headers.get_all("Authorization", [])
        expected = f"Bearer {self.server.token}".encode("ascii")
        if len(authorizations) != 1 or not hmac.compare_digest(authorizations[0].encode("utf-8"), expected):
            self.error(401, "unauthorized")
            return
        if self.headers.get("Transfer-Encoding") or self.headers.get("Expect"):
            self.error(400, "unsupported_transfer")
            return
        if self.headers.get_content_type() != "application/json":
            self.error(415, "json_required")
            return
        lengths = self.headers.get_all("Content-Length", [])
        if len(lengths) != 1 or not lengths[0].isascii() or not lengths[0].isdigit():
            self.error(411, "content_length_required")
            return
        if len(lengths[0]) > 6 or not 1 <= int(lengths[0]) <= MAX_BODY_BYTES:
            self.error(413, "body_too_large")
            return
        if not self.server.gpu.acquire(blocking=False):
            self.error(503, "busy")
            return
        try:
            try:
                raw = self.rfile.read(int(lengths[0]))
            except (TimeoutError, socket.timeout, OSError):
                self.error(408, "body_timeout")
                return
            if len(raw) != int(lengths[0]):
                self.error(400, "incomplete_body")
                return
            try:
                text = validate_text(json.loads(raw.decode("utf-8")))
            except (ValueError, UnicodeError, RecursionError):
                self.error(400, "invalid_text")
                return
            try:
                audio = self.server.backend.synthesize(text)
                if not isinstance(audio, bytes) or len(audio) > MAX_WAV_BYTES:
                    raise SynthesisError("Invalid backend response.")
            except Exception as error:
                # Error classes are useful operationally; input and exception text are private.
                print(f"Qwen synthesis failed ({type(error).__name__}).", flush=True)
                self.error(502, "synthesis_failed")
                return
            self.reply(200, audio, "audio/wav")
        finally:
            self.server.gpu.release()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--env-file", type=Path, default=DEFAULT_CONFIG / "service.env")
    parser.add_argument("--port", type=int)
    parser.add_argument("--reference", type=Path, default=DEFAULT_CONFIG / "reference.wav")
    parser.add_argument("--reference-text", type=Path, default=DEFAULT_CONFIG / "reference.txt")
    args = parser.parse_args()
    try:
        config = read_env(args.env_file)
        token = validate_token(os.environ.get("ARGOS_TTS_TOKEN", config.get("ARGOS_TTS_TOKEN", "")))
        port = args.port or int(os.environ.get("ARGOS_TTS_PORT", config.get("ARGOS_TTS_PORT", "18769")))
        if not 1 <= port <= 65535:
            raise ValueError("Invalid Qwen service port.")
        # Offline operation also covers nested tokenizer loads in mlx-audio.
        os.environ["HF_HUB_OFFLINE"] = "1"
        os.environ["TRANSFORMERS_OFFLINE"] = "1"
        os.environ["HF_HUB_DISABLE_TELEMETRY"] = "1"
        print("Loading pinned Qwen voice model from the local cache.", flush=True)
        backend = QwenBackend(args.reference, args.reference_text)
        server = SpeechServer(("127.0.0.1", port), backend, token)
    except Exception as error:
        print(f"Qwen startup failed ({type(error).__name__}): {error}", flush=True)
        return 1

    def stop(*_):
        threading.Thread(target=server.shutdown, daemon=True).start()

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    print(f"Qwen ready on 127.0.0.1:{port}.", flush=True)
    try:
        server.serve_forever(poll_interval=0.2)
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
