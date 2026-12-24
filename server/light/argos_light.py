#!/usr/bin/env python3
"""Turn the Matter bulb on while either rider is riding. See README.md."""
import argparse
from datetime import datetime, timezone
import http.client
import json
import math
import os
from pathlib import Path
import select
import shutil
import signal
import subprocess
import sys
import time
import urllib.request

API = "http://127.0.0.1:8767"
TOKEN_FILE = Path.home() / ".config/argos/api/api.env"
STATUS_FILE = Path.home() / ".local/state/argos/light/status.json"
# The bulb was commissioned on 2026-10-10 with this matter.js shell as node 1,
# endpoint 1. Its fabric lives in ~/.matter/shell-535; reuse it, never re-pair here.
SHELL = Path.home() / ".local/share/argos-matter-test/node_modules/@matter/nodejs-shell/dist/esm/app.js"
SHELL_ID = "535"
RIDERS = (1, 2)
MOVING_KMH = 5.0
FRESH_SECONDS = 15
ON_AFTER_SECONDS = 10
OFF_AFTER_SECONDS = 180
POLL_SECONDS = 3
RETRY_SECONDS = 30
MAX_GPS_BYTES = 65536
COMMANDS = {
    "on": ("commands onoff on 1 1", "Command On 1/1/6/1 invoked"),
    "off": ("commands onoff off 1 1", "Command Off 1/1/6/0 invoked"),
    "probe": ("attributes onoff read onoff 1 1", "Attribute value for onOff 1/1/6/0"),
}


def moving(reading):
    """True only for a fresh, valid fix at riding speed. Missing data is not riding."""
    try:
        speed, age = reading["point"]["speed_kmh"], reading["age_seconds"]
        # The first rider's measurement can expire while the second poll is in flight.
        now = datetime.now(timezone.utc)
        for field in ("recorded_at", "received_at"):
            stamp = reading["point"][field]
            if not isinstance(stamp, str):
                return False
            when = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
            if not 0 <= (now - when).total_seconds() <= FRESH_SECONDS:
                return False
        return (reading["has_fix"] is True and type(age) in (int, float)
                and 0 <= age <= FRESH_SECONDS
                and type(speed) in (int, float) and math.isfinite(speed) and speed >= MOVING_KMH)
    except (KeyError, TypeError, ValueError, OverflowError):
        return False


class Decider:
    """On after sustained movement; off only for a light this program turned on."""

    def __init__(self):
        self.moving_since = self.last_moving = None
        self.on = False

    def step(self, any_moving, now):
        if any_moving:
            if self.moving_since is None:
                self.moving_since = now
            self.last_moving = now
            if not self.on and now - self.moving_since >= ON_AFTER_SECONDS:
                return "on"
        else:
            self.moving_since = None
            if self.on and now - self.last_moving >= OFF_AFTER_SECONDS:
                return "off"
        return None


def matter(command, timeout=30):
    """Run one command in the matter.js shell; True only when the bulb confirmed it."""
    line, marker = COMMANDS[command]
    node = os.environ.get("ARGOS_LIGHT_NODE") or shutil.which("node")
    if not node or not SHELL.is_file():
        return False
    process = subprocess.Popen(
        [node, str(SHELL), SHELL_ID, "--netInterface", os.environ.get("ARGOS_LIGHT_INTERFACE", "en0")],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    confirmed, output, deadline = False, b"", time.monotonic() + timeout
    try:
        process.stdin.write(line.encode() + b"\n")
        process.stdin.flush()
        while time.monotonic() < deadline and not confirmed:
            if select.select([process.stdout], [], [], 1)[0]:
                chunk = os.read(process.stdout.fileno(), 65536)
                if not chunk:
                    break
                output = (output + chunk)[-65536:]
                confirmed = marker.encode() in output
        process.stdin.write(b"exit\n")
        process.stdin.flush()
        process.wait(timeout=10)
    except (OSError, subprocess.TimeoutExpired):
        pass
    finally:
        if process.poll() is None:
            process.kill()
            process.wait()
    return confirmed


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def read_riders(token):
    readings = dict.fromkeys(RIDERS)
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
    for rider in RIDERS:
        try:
            request = urllib.request.Request(f"{API}/v1/gps/latest?user_id={rider}",
                                             headers={"Authorization": "Bearer " + token})
            with opener.open(request, timeout=5) as response:
                if response.status != 200:
                    continue
                header = response.getheader("Content-Length")
                length = int(header) if header is not None else None
                if length is not None and not 0 <= length <= MAX_GPS_BYTES:
                    continue
                body = response.read(MAX_GPS_BYTES + 1)
            if len(body) > MAX_GPS_BYTES or (length is not None and len(body) != length):
                continue
            data = json.loads(body)
            if isinstance(data, dict) and type(data.get("user_id")) is int and data["user_id"] == rider:
                readings[rider] = data
        except (OSError, http.client.HTTPException, ValueError, RecursionError):
            continue
    return readings


def write_status(status):
    STATUS_FILE.parent.mkdir(parents=True, exist_ok=True)
    temporary = STATUS_FILE.with_suffix(".tmp")
    temporary.write_text(json.dumps(status, indent=2) + "\n")
    os.replace(temporary, STATUS_FILE)


def log(message):
    print(datetime.now().astimezone().isoformat(timespec="seconds"), message, flush=True)


def run():
    token = dict(line.split("=", 1) for line in TOKEN_FILE.read_text().splitlines()
                 if "=" in line and not line.startswith("#"))["ARGOS_API_TOKEN"]
    stopping = []
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, lambda *_: stopping.append(True))
    decider, retry_at = Decider(), 0
    status = {"bulb_reachable": matter("probe"), "light_on_by_argos": False,
              "last_command": None, "last_command_at": None, "last_error": None}
    log(f"started; bulb reachable: {status['bulb_reachable']}")
    while not stopping:
        readings = read_riders(token)
        riding = {str(rider): moving(reading) for rider, reading in readings.items()}
        now = time.monotonic()
        command = decider.step(any(riding.values()), now)
        if command and now >= retry_at:
            ok = matter(command)
            status.update(last_command=command, bulb_reachable=ok,
                          last_command_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
                          last_error=None if ok else "bulb did not confirm the command")
            if ok:
                decider.on = command == "on"
            else:
                retry_at = time.monotonic() + RETRY_SECONDS
            log(f"light {command}: {'confirmed' if ok else 'not confirmed; will retry'}")
        status.update(updated_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
                      api_reachable=any(reading is not None for reading in readings.values()),
                      riding=riding, light_on_by_argos=decider.on)
        write_status(status)
        time.sleep(POLL_SECONDS)
    log("stopped; the bulb is left as it is")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--send", choices=sorted(COMMANDS), help="send one command to the bulb and exit")
    args = parser.parse_args()
    if args.send:
        ok = matter(args.send)
        print(f"{args.send}: {'confirmed' if ok else 'not confirmed'}")
        return 0 if ok else 1
    run()
    return 0


if __name__ == "__main__":
    sys.exit(main())
