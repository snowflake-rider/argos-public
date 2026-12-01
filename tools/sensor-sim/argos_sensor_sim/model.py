"""One deterministic timeline shared by the stdout and HTTP adapters.

Both riders follow the recorded bicycle route in route.py at a constant speed.
Hardware fields follow the Pi GPS live, UWB recorder, radar, LoRa and counts
contracts. Synthetic metadata is additive; it must never be stripped.
"""
from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import heapq
import math
import re

from .route import ROUTE, bearing, distance


SENSORS = {
    "gps": {"period_ms": 1000, "suffix": "gps.live", "units": "degrees, m, km/h"},
    "uwb": {"period_ms": 500, "suffix": "uwb.range", "units": "m, dB"},
    "radar": {"period_ms": 200, "suffix": "rear-radar.latest", "units": "degrees, m, km/h, s"},
    "lora": {"period_ms": 5000, "suffix": "lora.received", "units": "C, percent, dBm; SNR as reported"},
    "vision": {"period_ms": 500, "suffix": "vision.counts", "units": "counts per frame, ms, frames/s"},
}
SCENARIOS = {
    "healthy": "Two cyclists, steady traffic behind, valid readings from every sensor.",
    "approach": "A rear vehicle approaches, crosses warning thresholds, passes, then leaves range.",
    "radar-danger": "A rear vehicle stays 8 m behind and closing: a steady DANGER warning.",
    "radar-empty": "Fresh radar frames with zero targets (SAFE).",
    "radar-stale": "Radar stops delivering frames; warning becomes UNKNOWN.",
    "gps-loss": "Local receiver remains connected but has no valid position fix.",
    "peer-gps-loss": "Peer GPS is unavailable while UWB remains available.",
    "uwb-loss": "UWB ranges are unavailable while both GPS receivers work.",
    "offscreen": "The peer is 1.4 km north of the local rider, beyond UWB range.",
    "phone-gps-loss": "The simulated iPhone (/sim/phone) has no fix; every Pi sensor is healthy.",
    "lora-loss": "No LoRa environmental packets received.",
    "vision-loss": "No fresh Nano counts received.",
    "offline": "Pi sensor APIs return 503 and the phone feed is silent; simulator controls and /sim/phone remain available.",
    "cycle": "Cycle through the above scenarios, 15 seconds each, with recovery.",
}
CYCLE = tuple(name for name in SCENARIOS if name != "cycle")
FEED_KINDS = ("gps", "uwb", "radar", "lora")
# GPS measurements the Pi sends only when the receiver reported them.
GPS_OPTIONAL = ("speed_kmh", "course_deg", "altitude_m", "hdop")


def finite(value, low, high, name):
    if not isinstance(value, (int, float)) or isinstance(value, bool) or not math.isfinite(value) or not low <= value <= high:
        raise ValueError(f"{name} must be finite and between {low} and {high}")
    return value


def separation(a, b):
    return distance((a["lat"], a["lon"]), (b["lat"], b["lon"]))


def assess(targets):
    # Same thresholds as the Pi receiver (devices/pi/src/radar_protocol.c).
    severity = 0
    for target in targets:
        ttc = None
        if target["direction"] == 1 and target["speed_kmh"] > 0:
            ttc = target["distance_m"] / (target["speed_kmh"] / 3.6)
            level = 3 if target["distance_m"] <= 10 or ttc <= 2 else 2 if target["distance_m"] <= 30 or ttc <= 4 else 1
            severity = max(severity, level)
        target["ttc_seconds"] = None if ttc is None else round(ttc, 3)
    return ("SAFE", "CAUTION", "WARNING", "DANGER")[severity]


@dataclass(frozen=True)
class Config:
    seed: int = 1
    epoch_ms: int = 1_700_000_000_000
    speed_kmh: float = 18
    rider_id: int = 1
    run_id: str = "sample"
    namespace: str = "sim.argos"
    # False stops the riders at the end of the route instead of riding it out and back.
    loop: bool = True

    def __post_init__(self):
        finite(self.speed_kmh, 0, 60, "speed_kmh")
        if type(self.seed) is not int or not 0 <= self.seed <= 2**32 - 1:
            raise ValueError("seed must be an integer from 0 to 4294967295")
        if type(self.epoch_ms) is not int or not 0 <= self.epoch_ms <= 4_102_444_800_000:
            raise ValueError("epoch_ms must be an integer between 0 and the start of 2100")
        if type(self.rider_id) is not int or self.rider_id not in (1, 2):
            raise ValueError("rider_id must be 1 or 2")
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,36}", self.run_id):
            raise ValueError("run_id must be 1..36 letters, digits, underscores or hyphens")
        if not re.fullmatch(r"sim(?:\.[A-Za-z0-9_-]+){1,5}", self.namespace) or len(self.namespace) > 100:
            raise ValueError("namespace must begin sim. and contain 2..6 literal subject tokens")


class Simulation:
    def __init__(self, config=None):
        self.config = config or Config()

    def noise(self, channel, tick):
        digest = hashlib.sha256(f"{self.config.seed}:{channel}:{tick}".encode()).digest()
        return int.from_bytes(digest[:8], "big") / (2**64 - 1) * 2 - 1

    def phase(self, scenario, elapsed):
        if scenario not in SCENARIOS:
            raise ValueError("Unknown scenario; use scenarios to list supported names")
        finite(elapsed, 0, 31_536_000, "elapsed seconds")
        if scenario == "cycle":
            return CYCLE[int(elapsed // 15) % len(CYCLE)], elapsed % 15
        return scenario, elapsed

    def position(self, seconds, rider_id, phase="healthy"):
        # Rider 2 rides 32 m ahead of rider 1 along the same route.
        loop = self.config.loop
        meters = self.config.speed_kmh / 3.6 * seconds + (32 if rider_id == 2 else 0)
        here, ahead = ROUTE.at(meters, loop), ROUTE.at(meters + 1, loop)
        if phase == "offscreen" and rider_id != self.config.rider_id:
            # Far outside the phone's map view, wherever the local rider is.
            local = self.position(seconds, self.config.rider_id)
            here = (local["lat"] + math.degrees(1400 / 6_371_008.8), local["lon"])
        return {"lat": here[0], "lon": here[1],
                "speed_kmh": self.config.speed_kmh if loop or meters < ROUTE.length else 0,
                "course_deg": bearing(here, ahead) if here != ahead else 0}

    def _gps(self, elapsed, phase, rider_id):
        tick = int(elapsed)
        timestamp = self.config.epoch_ms + tick * 1000
        valid = phase != "offline" and phase != ("gps-loss" if rider_id == self.config.rider_id else "peer-gps-loss")
        point = self.position(tick, rider_id, phase)
        return {"event_id": f"sim:{self.config.run_id}:{rider_id}:{tick + 1}",
                "rider_id": rider_id, "device": f"sim-pi{rider_id}", "session": self.config.run_id,
                "sequence": tick + 1, "synthetic": True, "fix_valid": valid,
                "received_at_ms": timestamp, "ts_ms": timestamp,
                "connected": phase != "offline", "latitude": point["lat"] if valid else None,
                "longitude": point["lon"] if valid else None,
                "altitude_m": round(18 + .8 * math.sin(tick / 60), 2) if valid else None,
                "speed_kmh": round(point["speed_kmh"], 3) if valid else None,
                "course_deg": round(point["course_deg"], 3) if valid else None,
                "satellites_used": 12 + tick % 3 if valid else 0, "fix_quality": 1 if valid else 0,
                "hdop": round(.7 + .15 * abs(self.noise("gps", tick)), 2) if valid else None}

    def reading(self, sensor, elapsed, scenario="healthy"):
        if sensor not in SENSORS:
            raise ValueError("Unknown sensor; use sensors to list supported names")
        phase, phase_age = self.phase(scenario, elapsed)
        spec = SENSORS[sensor]
        tick = int(round(elapsed * 1000, 6) // spec["period_ms"])
        sample_time = tick * spec["period_ms"] / 1000
        timestamp = self.config.epoch_ms + tick * spec["period_ms"]
        age = round(max(0, elapsed - sample_time), 6)
        common = {"schema_version": 1, "synthetic": True}
        if sensor == "gps":
            data = self._gps(elapsed, phase, self.config.rider_id)
        elif sensor == "uwb":
            valid = phase not in ("uwb-loss", "offscreen", "offline")
            local = self.position(sample_time, self.config.rider_id)
            peer = self.position(sample_time, 3 - self.config.rider_id)
            measured = round(max(0, separation(local, peer) + .15 * self.noise("uwb", tick)), 2)
            data = {**common, "session": self.config.run_id, "source": "uwb", "port": "sim://uwb",
                    "status": "live" if valid else "stale", "received_at_ms": timestamp if valid else None,
                    "monotonic_ms": tick * spec["period_ms"] if valid else None,
                    "peer_address": "AA02" if self.config.rider_id == 1 else "AA01",
                    "wire_address": "02AA" if self.config.rider_id == 1 else "01AA",
                    "distance_m": measured if valid else None, "sample_age_s": age if valid else round(12 + phase_age, 3),
                    "snr_db": round(22 + self.noise("uwb-snr", tick), 2) if valid else None,
                    "slot": 0, "sleep_mode": 0, "raw": None}
        elif sensor == "radar":
            stale = phase in ("radar-stale", "offline")
            targets = []
            if phase != "radar-empty" and not stale:
                # A following vehicle gently varies its gap. Match relative
                # speed/direction to the derivative, quantized like LD2451.
                gap = round(65 + 8 * math.sin(sample_time / 8))
                direction = int(math.cos(sample_time / 8) < 0)
                speed = round(abs(math.cos(sample_time / 8)) * 3.6)
                if phase == "approach":
                    passing_time = sample_time % 40
                    gap = round(90 - passing_time * 14 / 3.6)
                    direction, speed = 1, 14
                    if passing_time >= 30:
                        gap, direction, speed = round(10 + (passing_time - 30) * 3), 0, 11
                    elif gap <= 0:
                        gap = None
                elif phase == "radar-danger":
                    gap, direction, speed = 8, 1, 18
                if gap is not None:
                    targets.append({"angle_deg": -8, "distance_m": gap, "direction": direction,
                                    "speed_kmh": speed, "snr": 18})
            warning = "UNKNOWN" if stale else assess(targets)
            data = {**common, "source": "rear-radar", "sensor": "LD2451",
                    "status": "disconnected" if phase == "offline" else "stale" if stale else "ok",
                    "connected": phase != "offline", "device_address": "sim-radar",
                    "stale": stale, "radar_present": None if stale else True,
                    "received_at_ms": None if stale else timestamp,
                    "age_seconds": round(3 + phase_age, 3) if stale else age,
                    "sequence": None if stale else (tick + 1) % 2**32,
                    "alarm": None if stale else int(warning == "DANGER"),
                    "warning": warning, "target_count": None if stale else len(targets), "targets": targets,
                    "frames_received": tick + 1, "invalid_frames": 0, "connections": 1, "last_error": None}
        elif sensor == "lora":
            valid = phase not in ("lora-loss", "offline")
            environment = {"sequence": tick + 1, "temperature_c": round(22 + 1.5 * math.sin(sample_time / 180), 2),
                           "humidity_percent": round(52 + 4 * math.sin(sample_time / 220), 2),
                           "brightness_percent": round(65 + 15 * math.sin(sample_time / 90), 2)}
            raw = f"D,{tick + 1},{environment['temperature_c']:.2f},{environment['humidity_percent']:.2f},{environment['brightness_percent']:.2f}"
            data = {**common, "source": "lora", "status": "live" if valid else "stale",
                    "time": datetime.fromtimestamp(timestamp / 1000, timezone.utc).isoformat() if valid else None,
                    "received_at_ms": timestamp if valid else None, "sender": 1,
                    "length": len(raw.encode()) if valid else None, "payload": raw if valid else None,
                    "rssi_dbm": round(-71 + 2 * self.noise("lora", tick)) if valid else None,
                    "snr_reported": 9 if valid else None, "sensor": environment if valid else None,
                    "sample_age_s": age if valid else round(15 + phase_age, 3)}
        else:
            valid = phase not in ("vision-loss", "offline")
            bicycles, motorcycles = (tick // 12) % 3, int(tick % 30 < 6)
            counts = {"schema_version": 1, "source_id": "sim-nano", "session_id": self.config.run_id,
                      "sequence": tick + 1, "captured_at_ms": timestamp, "humans": (tick // 8) % 5,
                      "bicycles": bicycles, "motorcycles": motorcycles, "cars": (tick // 10) % 3,
                      "bikes": bicycles + motorcycles, "inference_ms": round(42 + 3 * self.noise("vision", tick), 2),
                      "processing_fps": 20.0, "frame_width": 640, "frame_height": 480,
                      "model": "simulated-counts-v1", "source_kind": "validation"}
            data = {**common, "source": "vision", "stale": not valid,
                    "age_seconds": age if valid else round(6 + phase_age, 3),
                    "received_at_ms": timestamp if valid else None, "counts": counts if valid else None}
        return {"schema_version": 1, "type": "sensor.reading", "synthetic": True,
                "run_id": self.config.run_id, "sensor": sensor, "rider_id": self.config.rider_id,
                "sequence": tick + 1, "elapsed_ms": round(elapsed * 1000), "sampled_at_ms": timestamp,
                "scenario": phase, "subject": f"{self.config.namespace}.rider{self.config.rider_id}.{spec['suffix']}",
                "data": data}

    def snapshot(self, elapsed=0, scenario="healthy", sensors=None):
        phase, _ = self.phase(scenario, elapsed)
        return {"schema_version": 1, "synthetic": True, "run_id": self.config.run_id,
                "elapsed_ms": round(elapsed * 1000), "scenario": phase,
                "sensors": {sensor: self.reading(sensor, elapsed, scenario)["data"] for sensor in (sensors or SENSORS)}}

    def api(self, elapsed=0, scenario="healthy", sharing=True):
        phase, _ = self.phase(scenario, elapsed)
        values = self.snapshot(elapsed, scenario)["sensors"]
        gps = values["gps"]
        peer = self._gps(elapsed, phase, 3 - self.config.rider_id)
        age = round(elapsed % 1, 6)
        point = {"seq": gps["sequence"], "timestamp": gps["ts_ms"] / 1000, "segment": 0,
                 "lat": gps["latitude"], "lon": gps["longitude"], "speed_kmh": gps["speed_kmh"], "fix_valid": gps["fix_valid"]}
        state = {"synthetic": True, "store_id": f"sim-{self.config.run_id}", "mode": "GPS",
                 "timestamp": (self.config.epoch_ms + elapsed * 1000) / 1000,
                 "ride": {"id": self.config.run_id}, "sample_age_s": age, "stale": not gps["fix_valid"],
                 "fix_valid": gps["fix_valid"], "position": point, "import_error": None}
        uwb = values["uwb"]
        member = {"id": f"rider{peer['rider_id']}", "name": f"Simulated rider {peer['rider_id']}",
                  "status": "live" if peer["fix_valid"] else "waiting_for_gps",
                  "position": {"lat": peer["latitude"], "lon": peer["longitude"]} if peer["fix_valid"] else None,
                  "sample_age_s": age if peer["fix_valid"] else None,
                  "uwb": {key: uwb[key] for key in ("status", "distance_m", "sample_age_s")}}
        # The fake iPhone GPS that the iOS app's simulation mode reads instead of CoreLocation.
        # It rides with the local rider and has its own outage, independent of the Pi.
        here = self.position(int(elapsed), self.config.rider_id)
        phone = {"synthetic": True, "timestamp": gps["ts_ms"] / 1000, "fix_valid": phase != "phone-gps-loss",
                 "lat": here["lat"], "lon": here["lon"], "speed_mps": here["speed_kmh"] / 3.6,
                 "horizontal_accuracy": 3, "course_deg": here["course_deg"]}
        return {"/v1/state": state, "/v1/rear-radar": values["radar"],
                "/v1/team": {"synthetic": True, "configured": True, "enabled": sharing, "members": [member] if sharing else []},
                "/sim/phone": phone,
                "/sim/vision": values["vision"], "/sim/lora": values["lora"], "/sim/uwb": uwb}

    def feed(self, elapsed=0, scenario="healthy"):
        """Bodies of the Pi's phone-feed datagrams (devices/pi/docs/STREAM.md).

        None where a real Pi sends nothing: every kind while offline, UWB without a range.
        """
        phase, _ = self.phase(scenario, elapsed)
        if phase == "offline":
            return dict.fromkeys(FEED_KINDS)
        values = {sensor: self.reading(sensor, elapsed, scenario) for sensor in FEED_KINDS}
        # The Pi's GPS body (gps_payload in devices/pi/src/sensor_stream.c) leaves out a
        # measurement it does not have, has no link flag, and says the receiver reports.
        gps = {key: value for key, value in values["gps"]["data"].items()
               if key != "connected" and not (value is None and key in GPS_OPTIONAL)}
        gps["receiver_reporting"] = True
        uwb = values["uwb"]["data"]
        uwb = None if uwb["distance_m"] is None else {key: uwb[key] for key in ("peer_address", "received_at_ms", "distance_m")}
        # The Pi drops receiver diagnostics from the pushed radar frame.
        radar = {key: value for key, value in values["radar"]["data"].items() if key not in (
            "sensor", "device_address", "alarm", "frames_received", "invalid_frames", "connections", "last_error")}
        # The LoRa link is one-way. Rider 1's Pi only sends: its pushed body has no
        # peer, only when its radio last accepted a send. Rider 2's Pi listens: its
        # body says whether the peer is reachable and where it is.
        packet, peer = values["lora"]["data"], self._gps(elapsed, phase, 3 - self.config.rider_id)
        if self.config.rider_id == 1:
            lora = {"connected": False, "fix_valid": False}
            if packet["received_at_ms"] is not None:
                lora["transmitted_at_ms"] = packet["received_at_ms"]
            return {"gps": gps, "uwb": uwb, "radar": radar, "lora": lora}
        lora = {"connected": packet["received_at_ms"] is not None}
        if lora["connected"]:
            lora["received_at_ms"] = packet["received_at_ms"]
        lora["fix_valid"] = lora["connected"] and peer["fix_valid"]
        if lora["fix_valid"]:
            lora.update(latitude=peer["latitude"], longitude=peer["longitude"], fix_at_ms=packet["received_at_ms"])
        return {"gps": gps, "uwb": uwb, "radar": radar, "lora": lora}

    def events(self, duration=10, sensors=None, scenario="healthy"):
        finite(duration, 0, 86400, "duration seconds")
        self.phase(scenario, 0)
        names = list(sensors or SENSORS)
        if len(set(names)) != len(names) or any(name not in SENSORS for name in names):
            raise ValueError("Use unique sensor names from sensors")
        schedule = [(0, index, sensor) for index, sensor in enumerate(names)]
        heapq.heapify(schedule)
        while schedule:
            elapsed_ms, index, sensor = heapq.heappop(schedule)
            if duration and elapsed_ms >= duration * 1000:
                break
            yield self.reading(sensor, elapsed_ms / 1000, scenario)
            heapq.heappush(schedule, (elapsed_ms + SENSORS[sensor]["period_ms"], index, sensor))
