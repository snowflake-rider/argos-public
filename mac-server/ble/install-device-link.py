#!/usr/bin/env python3
"""Host-side installer: pin a Pi's rear-radar receiver to its registry entry.

The receiver runs inside argos-sensor-stream (argos-jetstream.service) and reads
RADAR_ADDRESS. This writes that address as the systemd drop-in
~/.config/systemd/user/argos-jetstream.service.d/90-radar.conf on the Pi.
"""
import argparse
import json
from pathlib import Path
import re
import subprocess

ROOT = Path(__file__).resolve().parents[2]
REGISTRY = ROOT / "argos-pi/config/device-links.json"
SERVICE = "6e400001-b5a3-f393-e0a9-e50e24dcca9e"
NOTIFY = "6e400003-b5a3-f393-e0a9-e50e24dcca9e"
UNIT = "argos-jetstream.service"
DROP_IN = f"~/.config/systemd/user/{UNIT}.d/90-radar.conf"


def validate(data):
    if data.get("schema_version") != 1 or not isinstance(data.get("links"), list):
        raise ValueError("Expected schema_version 1 and a links array")
    seen = {key: set() for key in ("pi", "device_id", "address")}
    for link in data["links"]:
        for key in seen:
            value = link.get(key)
            if key == "address" and value is None and link.get("enrollment") == "pending-usb-identification":
                continue
            pattern = r"(?:[0-9A-F]{2}:){5}[0-9A-F]{2}" if key == "address" else r"[a-z0-9][a-z0-9_-]*"
            if not isinstance(value, str) or not re.fullmatch(pattern, value):
                raise ValueError(f"Invalid {key}: {value!r}")
            if value in seen[key]:
                raise ValueError(f"Duplicate {key}: {value}; links must be one-to-one")
            seen[key].add(value)
        if (link.get("transport") != "ble" or
                link.get("policy") != "address-only-no-fallback" or
                link.get("bonding_enforced") is not False or
                link.get("service_uuid") != SERVICE or link.get("notify_uuid") != NOTIFY):
            raise ValueError("Unsupported receiver policy, bonding claim, or GATT service")
        # The Python receiver and the separate C radar service are retired.
        if link.get("receiver_runtime") != "c":
            raise ValueError("Unsupported receiver runtime")
    return data["links"]


def drop_in(link):
    if link["address"] is None:
        # An empty RADAR_ADDRESS disables the radar thread; the stream keeps running.
        return ("# Awaiting verified ESP32 address; do not select another rider's radar.\n"
                "[Service]\nEnvironment=RADAR_ADDRESS=\n")
    return ("# Matches config/device-links.json. Written by mac-server/ble/install-device-link.py.\n"
            f"[Service]\nEnvironment=RADAR_ADDRESS={link['address']}\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pi", required=True)
    parser.add_argument("--registry", type=Path, default=REGISTRY)
    parser.add_argument("--apply", action="store_true",
                        help="Write the drop-in on the Pi; the running stream is not restarted")
    parser.add_argument("--restart", action="store_true",
                        help=f"With --apply, also restart {UNIT} (GPS, UWB and LoRa pause briefly)")
    args = parser.parse_args()
    if args.restart and not args.apply:
        parser.error("--restart requires --apply")
    data = json.loads(args.registry.read_text())
    links = validate(data)
    link = next((item for item in links if item["pi"] == args.pi), None)
    if link is None:
        parser.error("Pi has no registered BLE device; refusing name-based discovery")
    config = drop_in(link)
    if not args.apply:
        print(config, end="")
        return
    ssh = ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=8", args.pi]

    def remote(command, content=None):
        return subprocess.run(ssh + [command], input=content, text=True, check=True,
                              capture_output=True).stdout

    if remote("hostname").strip() != args.pi:
        raise RuntimeError("SSH target hostname differs from registry Pi")
    remote(f"systemctl --user cat {UNIT} >/dev/null && "
           f"mkdir -p ~/.config/argos ~/.config/systemd/user/{UNIT}.d")
    # A deployed copy of the registry; the checkout's copy arrives with git pull.
    remote("umask 077; cat > ~/.config/argos/device-links.json.new && "
           "mv ~/.config/argos/device-links.json.new ~/.config/argos/device-links.json",
           json.dumps(data, indent=2) + "\n")
    remote(f"if test -f {DROP_IN}; then cp -p {DROP_IN} {DROP_IN}.previous; fi; "
           f"cat > {DROP_IN}.new && mv {DROP_IN}.new {DROP_IN}", config)
    remote("systemctl --user daemon-reload")
    if args.restart:
        remote(f"systemctl --user restart {UNIT}")
        print(remote(f"systemctl --user show {UNIT} -p ActiveState -p Result"), end="")
        print("Radar disabled until ESP32 identification." if link["address"] is None else
              "Address installed. An active service alone does not prove BLE data reception.")
    else:
        print(f"Drop-in written. It takes effect at the next restart of {UNIT}.")


if __name__ == "__main__":
    main()
