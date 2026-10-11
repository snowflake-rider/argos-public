import math

from .route import distance

PHASES = ("healthy", "radar-danger", "radar-stale", "radar-empty", "gps-loss",
          "peer-gps-loss", "uwb-loss", "lora-loss", "offscreen", "phone-gps-loss", "offline")


def active_phase(phase, elapsed):
    return PHASES[int(elapsed // 10) % len(PHASES)] if phase == "cycle" else phase


def readings(route, elapsed, epoch, speed_kmh=18, phase="healthy", loop=False):
    phase = active_phase(phase, elapsed)
    if phase not in PHASES:
        raise ValueError("Unknown sensor phase")
    tick = math.floor(elapsed)
    point = route.sample(tick, speed_kmh, loop)
    timestamp = epoch + tick
    gps_valid = phase != "gps-loss"
    meters = tick * speed_kmh / 3.6
    offset = 32 + 8 * math.sin(tick / 10)
    peer = route.traveled_position(meters + offset, loop)
    if phase == "offscreen":
        # Deliberately outside the follow camera, regardless of route length.
        peer = (point["lat"] + math.degrees(1400 / 6_371_008.8), point["lon"])
    separation = distance((point["lat"], point["lon"]), peer)
    peer_valid = phase != "peer-gps-loss"
    uwb_valid = phase not in ("uwb-loss", "offscreen")
    position = {"seq": tick + 1, "timestamp": timestamp, "segment": 0,
                "lat": point["lat"], "lon": point["lon"],
                "speed_kmh": point["speed_kmh"], "fix_valid": gps_valid}
    state = {"synthetic": True, "store_id": "argos-simulator-ilsan-bike-v2", "mode": "GPS",
             "timestamp": timestamp, "ride": {"id": "simulation"}, "sample_age_s": elapsed - tick,
             "stale": not gps_valid, "fix_valid": gps_valid, "position": position, "import_error": None}
    team = {"synthetic": True, "configured": True, "enabled": True, "members": [{
        "id": "rider2", "name": "Rider 2", "status": "live" if peer_valid else "waiting_for_gps",
        "position": {"lat": peer[0], "lon": peer[1]} if peer_valid else None,
        "sample_age_s": elapsed - tick if peer_valid else 10,
        "uwb": {"status": "live" if uwb_valid else "stale",
                "distance_m": max(0, separation + 0.15 * math.sin(tick)),
                "sample_age_s": elapsed - tick if uwb_valid else 20}}]}
    rear_distance = 8 if phase == "radar-danger" else max(3, 90 - (elapsed % 40) * 3)
    targets = [] if phase == "radar-empty" or elapsed % 40 >= 30 else [
        {"angle_deg": -8, "distance_m": rear_distance, "direction": 1, "speed_kmh": 10.8,
         "snr": 18, "ttc_seconds": rear_distance / 3},
        {"angle_deg": 18, "distance_m": 25 + elapsed % 40, "direction": 0, "speed_kmh": 7.2,
         "snr": 15, "ttc_seconds": None}]
    if phase == "radar-danger" and not targets:
        targets = [{"angle_deg": -8, "distance_m": 8, "direction": 1,
                    "speed_kmh": 18, "snr": 18, "ttc_seconds": 1.6}]
    warning = "SAFE" if not targets else "DANGER" if rear_distance <= 10 else "WARNING" if rear_distance <= 30 else "CAUTION"
    radar = {"synthetic": True, "schema_version": 1, "source": "rear-radar",
             "status": "stale" if phase == "radar-stale" else "ok", "connected": True,
             "stale": phase == "radar-stale", "radar_present": True,
             "age_seconds": 5 if phase == "radar-stale" else elapsed % 0.5,
             "sequence": int(elapsed * 2) % (2 ** 32), "warning": warning,
             "target_count": len(targets), "targets": targets}
    phone = {"synthetic": True, "timestamp": timestamp, "fix_valid": phase != "phone-gps-loss",
             "lat": point["lat"], "lon": point["lon"], "speed_mps": point["speed_kmh"] / 3.6,
             "horizontal_accuracy": 3, "course_deg": point["course_deg"]}
    # Match the paired radio's native argosctl contract and five-second cadence.
    lora_valid = phase != "lora-loss"
    radio_tick = math.floor(elapsed / 5) * 5
    radio_time = (epoch + radio_tick if lora_valid else epoch - 20) * 1000
    lora = {"synthetic": True, "schema_version": 1, "device": "pi0805", "ok": True,
            "observed_at_ms": (epoch + elapsed) * 1000,
            "data": {"sensor": "lora", "source": "lora:runtime-memory",
                     "state": "available" if lora_valid else "waiting",
                     "freshness": "fresh" if lora_valid else "stale",
                     "age_ms": (epoch + elapsed) * 1000 - radio_time,
                     "sample": {"rider_id": 1, "peer_rider_id": 2, "connected": lora_valid,
                                "delivery_confirmed": lora_valid, "last_ack_ms": radio_time,
                                "received_at_ms": radio_time, "sent_count": int(radio_tick / 5) + 1,
                                "fix_valid": gps_valid and peer_valid}}}
    observed = (epoch + elapsed) * 1000
    uwb_time = timestamp * 1000 if uwb_valid else (epoch - 20) * 1000
    radar_time = (epoch + math.floor(elapsed * 2) / 2) * 1000 if phase != "radar-stale" else (epoch - 5) * 1000
    native_sensors = {
        "gps": {"sensor": "gps", "source": "synthetic", "state": "fix" if gps_valid else "no_fix",
                "freshness": "fresh", "age_ms": observed - timestamp * 1000,
                "sample": {"recorded_at_ms": timestamp * 1000, "fix_valid": int(gps_valid),
                           "latitude": point["lat"] if gps_valid else None,
                           "longitude": point["lon"] if gps_valid else None,
                           "satellites_used": 8 if gps_valid else 0}},
        "uwb": {"sensor": "uwb", "source": "synthetic", "state": "available",
                "freshness": "fresh" if uwb_valid else "stale", "age_ms": observed - uwb_time,
                "sample": {"received_at_ms": uwb_time, "peer_address": "AA02",
                           "distance_m": team["members"][0]["uwb"]["distance_m"]}},
        "radar": {"sensor": "radar", "source": "synthetic", "state": radar["status"],
                  "freshness": "stale" if radar["stale"] else "fresh", "age_ms": observed - radar_time,
                  "sample": {"received_at_ms": radar_time, "connected": radar["connected"],
                             "stale": radar["stale"], "radar_present": radar["radar_present"],
                             "target_count": radar["target_count"], "targets": targets}},
        "lora": lora["data"]}
    telemetry = {"synthetic": True, "schema_version": 1, "device": "pi0805", "ok": True,
                 "observed_at_ms": observed, "data": {"inventory": {
                     "gps": {"state": "found"}, "uwb": {"state": "found"}, "lora": {"state": "configured"}},
                     "sensors": native_sensors}}
    return {"/v1/telemetry": telemetry, "/v1/state": state, "/v1/team": team, "/v1/rear-radar": radar,
            "/v1/lora": lora, "/sim/phone": phone}
