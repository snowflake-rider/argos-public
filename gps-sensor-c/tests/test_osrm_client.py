"""Exercise the C OSRM client against a local HTTP fixture; no GPS hardware."""
import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import socket
import subprocess
import tempfile
import threading
import time
from urllib.parse import parse_qs, urlsplit

ROOT = Path(__file__).resolve().parents[1]
BODY = json.dumps({"code": "Ok", "routes": [{"distance": 861.6,
    "duration": 279.4, "geometry": {"type": "LineString",
    "coordinates": [[127.099, 37.513], [127.105, 37.515]]},
    "legs": [{"steps": []}]}]}).encode()


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *_args):
        pass

    def do_GET(self):
        self.server.paths.append(self.path)
        mode = self.server.mode
        if mode == "timeout":
            time.sleep(2)
        body = b'{"code":"NoRoute"}' if mode == "no-route" else BODY
        self.send_response(400 if mode == "no-route" else 200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        try:
            # Deliberately fragment the response across writes.
            for i in range(0, len(body), 7):
                self.wfile.write(body[i:i+7])
                self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError):
            pass


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", type=Path,
                        default=ROOT / "build/linux/arm64/release/test-osrm-client")
    args = parser.parse_args()
    binary = str(args.binary.resolve())
    subprocess.run([binary], check=True)
    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server, \
            tempfile.TemporaryDirectory(prefix="argos-osrm-test-") as temp:
        server.paths = []
        server.mode = "ok"
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        # The client must ignore user curl configuration and proxy variables.
        Path(temp, ".curlrc").write_text("output = /dev/null\n")
        env = {**os.environ, "CURL_HOME": temp, "http_proxy": "http://127.0.0.1:1",
               "ALL_PROXY": "http://127.0.0.1:1", "NO_PROXY": ""}

        def request(expected=0, capacity=4096, timeout=3, latitude="37.513", port=None):
            return subprocess.run([binary, str(port or server.server_port),
                str(expected), str(capacity), str(timeout), latitude],
                env=env, check=True, capture_output=True, timeout=8).stdout

        try:
            assert request() == BODY
            original = urlsplit(server.paths[-1])
            assert original.path == "/route/v1/bike/127.09900000,37.51300000;127.10500000,37.51500000"
            assert parse_qs(original.query) == {
                "overview": ["full"], "geometries": ["geojson"], "steps": ["true"],
                "alternatives": ["false"], "radiuses": ["500;500"]}
            # A reroute updates the origin and preserves the destination.
            assert request(latitude="37.514") == BODY
            assert "/127.09900000,37.51400000;127.10500000,37.51500000?" in server.paths[-1]
            assert request(capacity=len(BODY)+1) == BODY  # exact fit plus NUL
            assert request(expected=5, capacity=len(BODY)) == b""
            server.mode = "no-route"
            assert json.loads(request(expected=3))["code"] == "NoRoute"
            server.mode = "timeout"
            assert request(expected=4, timeout=1) == b""
            with socket.socket() as unavailable:
                unavailable.bind(("127.0.0.1", 0))  # reserved, not listening
                assert request(expected=2, port=unavailable.getsockname()[1]) == b""
        finally:
            server.shutdown()
            thread.join(timeout=3)
    print("PASS: OSRM URL/order, rerouting, fragmented JSON, buffer limits, HTTP errors, "
          "timeout, unavailable service, curl config/proxy isolation")


if __name__ == "__main__":
    main()
