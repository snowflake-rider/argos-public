"""Read the Argos receiver without opening another ESP32 BLE connection."""

import json
from urllib.request import urlopen

DEFAULT_API = "http://127.0.0.1:8768/latest"


def read_latest(url):
    with urlopen(url, timeout=1) as response:
        snapshot = json.load(response)
    if snapshot.get("schema_version") != 1 or snapshot.get("source") != "rear-radar":
        raise ValueError("not an Argos rear-radar API")
    return snapshot


def legacy_targets(snapshot):
    if snapshot["status"] != "ok" or snapshot["stale"]:
        return []
    return [{"angle": t["angle_deg"], "dist": t["distance_m"],
             "dir": t["direction"], "speed": t["speed_kmh"], "snr": t["snr"]}
            for t in snapshot["targets"]]
