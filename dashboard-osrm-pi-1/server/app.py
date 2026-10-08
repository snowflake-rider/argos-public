#!/usr/bin/env python3
"""Serve the OSRM frontend, proxy the local bicycle engine, and expose Pi metrics."""
import argparse
import csv
import json
import os
from pathlib import Path
import re
import threading
import time
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

from resources import Sampler, card, read

ROOT = Path(__file__).resolve().parents[1]
FRAME = None
FRAME_LOCK = threading.Lock()
BACKEND = "http://127.0.0.1:5000"
GPS_STATE_URL = "http://127.0.0.1:8766/v1/state"
SAMPLE_CSV = ROOT.parent / "dashboard-lvgl-pi-1/results/sample-points.csv"


def process_metrics(pid, proportional=False):
    try:
        stat = read(f"/proc/{pid}/stat").rsplit(")", 1)[-1].split()
        ticks = int(stat[11]) + int(stat[12])
        source = read(f"/proc/{pid}/smaps_rollup") if proportional else read(f"/proc/{pid}/status")
        name = "Pss" if proportional else "VmRSS"
        match = re.search(rf"^{name}:\s+(\d+)", source, re.MULTILINE)
        return (int(match.group(1)) if match else 0), ticks
    except (ValueError, IndexError):
        return 0, 0


def process_tree(pid):
    result, pending = [], [pid]
    while pending:
        current = pending.pop()
        if current in result or not Path(f"/proc/{current}").exists():
            continue
        result.append(current)
        pending.extend(int(value) for value in read(f"/proc/{current}/task/{current}/children").split())
    return result


def collect_resources():
    global FRAME
    sampler = Sampler(os.getpid())
    previous = {}
    while True:
        started = time.monotonic()
        try:
            frame = sampler.sample()
            frame["cards"]["server"] = frame["cards"]["app"]
            frame["cards"]["server"]["extra"] = "HTTP + resource sampler / resident RAM"
            pid_text = read(ROOT / "results/chromium.pid")
            browser_pid = int(pid_text) if pid_text.isdigit() else 0
            expected = str(ROOT / "data/chromium-profile")
            browser_active = browser_pid and expected in read(f"/proc/{browser_pid}/cmdline")
            browser_pids = process_tree(browser_pid) if browser_active else []
            osrm_pids = [int(p.parent.name) for p in Path('/proc').glob('[0-9]*/comm') if read(p) == 'osrm-routed']
            for key, pids, proportional in (("app", browser_pids, True), ("osrm", osrm_pids, False)):
                if not pids:
                    frame["cards"][key] = card("Not running", "No local Chromium process" if key == "app" else "No local OSRM process", "")
                    previous.pop(key, None)
                    continue
                measurements = [process_metrics(pid, proportional) for pid in pids]
                memory = sum(value[0] for value in measurements) / 1024
                ticks = sum(value[1] for value in measurements)
                now = time.monotonic()
                old = previous.get(key)
                usage = None
                if old and ticks >= old[0] and now > old[1]:
                    usage = (ticks - old[0]) / sampler.hz / (now - old[1]) / sampler.cores * 100
                previous[key] = (ticks, now)
                frame["cards"][key] = card(f"{memory:.1f} MiB", f"CPU: {usage:.2f}% of device" if usage is not None else "CPU: sampling...",
                                           f"{len(pids)} Chromium processes / PSS" if key == "app" else "Local bicycle engine / resident RAM")
            with FRAME_LOCK:
                FRAME = frame
        except (OSError, ValueError) as error:
            print(f"Resource sampling failed: {error}", flush=True)
        time.sleep(max(.05, 1 - (time.monotonic() - started)))


def read_samples(path):
    with open(path, newline="") as file:
        rows = list(csv.DictReader(file))
    points = []
    for row in rows:
        lat, lon = float(row["latitude"]), float(row["longitude"])
        if not (37.3 <= lat <= 37.8 and 126.5 <= lon <= 127.4):
            raise ValueError("Sample coordinates outside the Seoul demo area")
        points.append({"id": int(row["id"]), "zone": row["zone"], "lat": lat, "lon": lon, "status": row["status"]})
    if len(points) != 48:
        raise ValueError("Expected 48 sample GPS points")
    return points


def gps_state(authorization):
    """Forward the caller's existing credential; never load or expose the Pi token."""
    if not authorization.startswith('Bearer ') or not authorization[7:].strip() or len(authorization) > 1024:
        return 401, {"error": "GPS API token required"}
    try:
        request = Request(GPS_STATE_URL, headers={"Authorization": authorization})
        with urlopen(request, timeout=3) as response:
            data = json.load(response)
        position = data.get('position')
        if position:
            position = {key: position.get(key) for key in ('lat', 'lon', 'timestamp', 'speed_kmh', 'course_deg', 'fix_valid')}
        return 200, {"mode": data.get('mode'), "stale": data.get('stale', True),
                     "fix_valid": data.get('fix_valid', False), "sample_age_s": data.get('sample_age_s'),
                     "position": position}
    except HTTPError as error:
        code = error.code
        error.close()
        return (401, {"error": "GPS API token required or incorrect"}) if code == 401 else (503, {"error": "Pi GPS API unavailable"})
    except (OSError, URLError, ValueError, TypeError, AttributeError):
        return 503, {"error": "Pi GPS API unavailable"}


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(ROOT / "dist"), **kwargs)

    def log_message(self, format_string, *args):
        if self.path.startswith(('/api/gps', '/osrm/')):
            return
        if args and str(args[1] if len(args) > 1 else "").startswith(('4', '5')):
            super().log_message(format_string, *args)

    def send_payload(self, code, body, content_type="application/json"):
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def send_json(self, code, value):
        self.send_payload(code, json.dumps(value).encode())

    def do_GET(self):
        path = urlsplit(self.path).path
        if path == "/api/gps":
            status, state = gps_state(self.headers.get('Authorization', ''))
            return self.send_json(status, state)
        if path == "/config.js":
            config = {"OSRM_CENTER": "37.5435,126.9895", "OSRM_ZOOM": 13,
                      "OSRM_DEFAULT_LAYER": "osm", "OSRM_LANGUAGE": "en",
                      "OSRM_MODES": [{"name": "Bicycle / Seoul", "url": "/osrm", "profile": "bike"}],
                      "OSRM_GEOCODERS": [{"name": "GPS coordinates", "url": ""}]}
            return self.send_payload(200, ("window.osrmConfig=" + json.dumps(config) + ";").encode(), "application/javascript")
        if path == "/api/resources":
            with FRAME_LOCK:
                result = dict(FRAME) if FRAME else None
            if result is None:
                return self.send_json(503, {"error": "First sample pending"})
            result["age_seconds"] = max(0, time.monotonic() - result["time"])
            return self.send_json(200, result)
        if path == "/api/samples":
            try:
                return self.send_json(200, {"source": "LVGL sample CSV", "points": read_samples(SAMPLE_CSV)})
            except (OSError, ValueError, KeyError) as error:
                return self.send_json(503, {"error": str(error)})
        if path == "/api/health":
            try:
                with urlopen(BACKEND + "/nearest/v1/bike/126.978,37.5665", timeout=2) as response:
                    result = json.load(response)
                return self.send_json(200, {"ok": result.get("code") == "Ok", "profile": "bicycle", "backend": "local OSRM"})
            except (OSError, URLError, ValueError):
                return self.send_json(200, {"ok": False, "profile": "bicycle"})
        if path.startswith("/osrm/"):
            if not re.match(r"^/osrm/(route|nearest|match|table|trip|tile)/v1/", path) or len(self.path) > 16384:
                return self.send_json(400, {"code": "InvalidUrl"})
            try:
                request = Request(BACKEND + self.path[len('/osrm'):], headers={"User-Agent": "ArgosSeoulOSRMFrontend/1.0"})
                with urlopen(request, timeout=30) as response:
                    payload = response.read(16 * 1024 * 1024 + 1)
                    if len(payload) > 16 * 1024 * 1024:
                        return self.send_json(502, {"code": "ResponseTooLarge"})
                    return self.send_payload(response.status, payload, response.headers.get("Content-Type", "application/json"))
            except HTTPError as error:
                return self.send_payload(error.code, error.read(65536))
            except (OSError, URLError):
                return self.send_json(503, {"code": "BackendUnavailable", "message": "The local bicycle OSRM service is unavailable"})
        return super().do_GET()


def main():
    global BACKEND, SAMPLE_CSV
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--listen", action="append", default=[])
    parser.add_argument("--port", type=int, default=9966)
    parser.add_argument("--backend", default="http://127.0.0.1:5000")
    parser.add_argument("--sample-csv", type=Path, default=SAMPLE_CSV)
    args = parser.parse_args()
    BACKEND, SAMPLE_CSV = args.backend.rstrip('/'), args.sample_csv
    if not (ROOT / "dist/bundle.js").exists():
        parser.error("Build frontend assets first with scripts/build.sh")
    servers = [ThreadingHTTPServer((host, args.port), Handler) for host in (args.listen or ['127.0.0.1'])]
    threading.Thread(target=collect_resources, daemon=True).start()
    for server in servers[1:]:
        threading.Thread(target=server.serve_forever, daemon=True).start()
    print(f"Argos OSRM frontend listening on {args.listen or ['127.0.0.1']}:{args.port}", flush=True)
    try:
        servers[0].serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        for server in servers:
            server.server_close()


if __name__ == '__main__':
    main()
