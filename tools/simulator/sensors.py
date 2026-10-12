import math

from .route import distance

PHASES = ("healthy", "radar-danger", "radar-stale", "radar-empty", "gps-loss",
          "peer-gps-loss", "uwb-loss", "lora-loss", "offscreen", "phone-gps-loss", "offline")


def active_phase(phase, elapsed):
    return PHASES[int(elapsed // 10) % len(PHASES)] if phase == "cycle" else phase


def readings(route, elapsed, epoch, speed_kmh=18, phase="healthy", loop=False, session="simulation"):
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
    # The Pi's phone feed (argos-pi/docs/STREAM.md): the body of each datagram kind
    # as argos-sensor-stream sends it, or None where a real Pi sends nothing.
    stamp = int(timestamp * 1000)
    # GPS has the fields of gps_payload() in argos-pi/src/sensor_stream.c; the route has no
    # altitude, and the Pi leaves out a measurement the receiver did not report.
    gps = {"event_id": f"r1:{session}:gps:{tick + 1}", "rider_id": 1, "device": "sim://gps",
           "session": session, "sequence": tick + 1, "synthetic": True, "fix_valid": gps_valid,
           "received_at_ms": stamp, "ts_ms": stamp,
           "latitude": point["lat"] if gps_valid else None, "longitude": point["lon"] if gps_valid else None,
           "satellites_used": 8 if gps_valid else 0, "fix_quality": int(gps_valid),
           # The receiver still reports to GPSD without a fix.
           "receiver_reporting": True}
    if gps_valid:
        gps.update(speed_kmh=point["speed_kmh"], course_deg=point["course_deg"], hdop=0.9)
    # A lost range sends no datagram; the phone ages the last one.
    uwb = {"sequence": tick + 1, "peer_address": "AA02", "received_at_ms": stamp,
           "distance_m": round(team["members"][0]["uwb"]["distance_m"], 2)} if uwb_valid else None
    # A stale frame keeps its receipt time and loses its targets, as in the Pi's receiver.
    stale = phase == "radar-stale"
    frame_time = epoch - 5 if stale else epoch + math.floor(elapsed * 2) / 2
    frame = {"synthetic": True, "schema_version": 1, "source": "rear-radar",
             "status": "stale" if stale else "ok", "connected": True, "stale": stale,
             "radar_present": None if stale else True, "received_at_ms": int(frame_time * 1000),
             "age_seconds": round(epoch + elapsed - frame_time, 3), "sequence": radar["sequence"],
             "warning": "UNKNOWN" if stale else warning, "target_count": None if stale else len(targets),
             "targets": [] if stale else targets}
    # The paired radio reports every five seconds; its position needs the peer's fix.
    lora_valid = phase != "lora-loss"
    radio_time = int((epoch + math.floor(elapsed / 5) * 5 if lora_valid else epoch - 20) * 1000)
    lora = {"connected": lora_valid, "received_at_ms": radio_time, "fix_valid": lora_valid and peer_valid}
    if lora["fix_valid"]:
        lora.update(latitude=peer[0], longitude=peer[1], fix_at_ms=radio_time)
    return {"/v1/state": state, "/v1/team": team, "/v1/rear-radar": radar, "/sim/phone": phone,
            "feed": {"gps": gps, "uwb": uwb, "radar": frame, "lora": lora}}
