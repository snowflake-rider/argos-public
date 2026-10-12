"""Validate and store one map-matching result atomically. Called by the Mac matcher."""
import json
import logging
import math
from datetime import datetime, timedelta, timezone

import psycopg
from psycopg.types.json import Jsonb

log = logging.getLogger(__name__)
MAX_BYTES = 512 * 1024


class InvalidMatch(ValueError):
    pass


def require(condition, message):
    if not condition:
        raise InvalidMatch(message)


def integer(value, low=0, high=2**53 - 1):
    return type(value) is int and low <= value <= high


def coordinate(value, bound):
    return type(value) in (int, float) and math.isfinite(value) and -bound <= value <= bound


def decode(payload, subject, *, allow_synthetic=False):
    require(len(payload) <= MAX_BYTES, "payload too large")
    try:
        event = json.loads(payload)
    except (ValueError, UnicodeError, RecursionError) as exc:
        raise InvalidMatch("invalid JSON") from exc
    require(isinstance(event, dict), "event must be an object")
    require(type(event.get("schema_version")) is int and event["schema_version"] == 2,
            "expected matched schema version 2")
    require(event.get("type") == "gps.bicycle_match" and event.get("inferred") is True,
            "expected an inferred bicycle match")
    rider = event.get("rider_id")
    require(integer(rider, 1, 2), "invalid rider")
    synthetic = event.get("synthetic")
    require(type(synthetic) is bool and (allow_synthetic or not synthetic), "synthetic data is disabled")
    suffix = "match.test" if synthetic else "matched"
    require(subject == f"argos.rider{rider}.gps.{suffix}", "subject/rider mismatch")
    session = event.get("source_session")
    require(isinstance(session, str) and 0 < len(session.encode()) <= 64, "invalid source session")
    observations = event.get("observations")
    require(isinstance(observations, list) and 2 <= len(observations) <= 24, "invalid observations")
    previous_row = 0
    for item in observations:
        require(isinstance(item, dict), "invalid observation")
        require(integer(item.get("source_row"), previous_row + 1), "invalid observation order")
        require(integer(item.get("ts_ms"), 1, 253402300799999), "invalid observation time")
        require(coordinate(item.get("latitude"), 90) and coordinate(item.get("longitude"), 180),
                "invalid observed coordinate")
        previous_row = item["source_row"]
    expected_id = f"r{rider}:{session}:{observations[0]['source_row']}:{previous_row}:bike-v2"
    require(event.get("event_id") == expected_id, "invalid event identity")
    require(isinstance(event.get("status"), str) and 0 < len(event["status"]) <= 64, "invalid status")
    points = event.get("timed_points", [])
    require(isinstance(points, list) and len(points) <= 20000, "invalid points")
    accepted = event["status"] == "matched"
    require(event.get("timestamps_inferred") is accepted, "invalid timestamp provenance")
    require(event.get("timestamp_method") == ("uniform_index_v1" if accepted else "none"),
            "invalid timestamp method")
    if not accepted:
        require(not points and "geometry" not in event, "rejected matches cannot contain inferred points")
        return event
    require(len(points) >= 2, "accepted match has no points")
    confidence = event.get("confidence")
    require(type(confidence) in (int, float) and math.isfinite(confidence) and 0.5 <= confidence <= 1,
            "invalid matching confidence")
    pairs = {(a["source_row"], b["source_row"]): (a["ts_ms"], b["ts_ms"])
             for a, b in zip(observations, observations[1:])}
    require(all(0 < end - start <= 120000 for start, end in pairs.values()), "unbounded observation gap")
    previous_time = 0
    used_pairs = []
    for index, point in enumerate(points):
        require(isinstance(point, dict) and integer(point.get("point_index")) and point["point_index"] == index,
                "invalid point ordering")
        require(integer(point.get("after_row"), 1) and integer(point.get("before_row"), 1), "invalid source rows")
        pair = (point["after_row"], point["before_row"])
        require(pair in pairs, "point has no source pair")
        if not used_pairs or pair != used_pairs[-1]:
            used_pairs.append(pair)
        start, end = pairs[pair]
        require(integer(point.get("ts_ms"), max(start, previous_time), end), "point time outside its GPS pair")
        require(coordinate(point.get("latitude"), 90) and coordinate(point.get("longitude"), 180), "invalid coordinate")
        previous_time = point["ts_ms"]
    require(used_pairs == list(pairs), "missing or reordered source pairs")
    require(points[0]["ts_ms"] == observations[0]["ts_ms"] and points[-1]["ts_ms"] == observations[-1]["ts_ms"],
            "path endpoints must keep GPS times")
    return event


def ingest(dsn, payload, subject, *, allow_synthetic=False):
    event = decode(payload, subject, allow_synthetic=allow_synthetic)
    points = event.get("timed_points", [])
    if not points:
        log.info("Match result event=%s status=%s confidence=%s points=0",
                 event["event_id"],event["status"],event.get("confidence"))
        return {"event_id":event["event_id"],"points":0,"status":event["status"]}
    with psycopg.connect(dsn, connect_timeout=5) as conn:
        conn.execute("SET LOCAL statement_timeout = '15s'")
        conn.execute("SET LOCAL lock_timeout = '5s'")
        conn.execute("SELECT pg_advisory_xact_lock(8767,71)")
        conn.execute("SELECT pg_advisory_xact_lock(8767,%s)", (event['rider_id'],))
        user = conn.execute("SELECT userpi FROM app.users WHERE user_id=%s", (event['rider_id'],)).fetchone()
        require(user is not None,"user is not registered")
        source = event["source_session"]
        prefixed = source if source.startswith(f"r{event['rider_id']}-") else f"r{event['rider_id']}-{source}"
        found = conn.execute("""SELECT source_session_id,user_id FROM app.gps_points
            WHERE source_session_id IN (%s,%s)
            ORDER BY (source_session_id=%s) DESC,point_id LIMIT 1""",(source,prefixed,source)).fetchone()
        require(found is None or found[1]==event['rider_id'],"source session belongs to another user")
        session = found[0] if found else prefixed
        received = conn.execute("SELECT clock_timestamp()").fetchone()[0]
        # Inferred rows keep the GPS source they were matched from (Pi or paired phone).
        device = event.get("device") or user[0]
        with conn.cursor() as cur:
            cur.executemany("""INSERT INTO app.gps_points
                (user_id,device,source_session_id,point_time,received_at,is_raw,lat,lon,details) VALUES (%s,%s,%s,%s,%s,false,%s,%s,%s)""",
                [(event['rider_id'],device,session,datetime(1970,1,1,tzinfo=timezone.utc)+timedelta(milliseconds=p['ts_ms']),received,p['latitude'],p['longitude'],
                  Jsonb(dict(event_id=event['event_id'],source_session=source,point_index=p['point_index'],
                    after_row=p['after_row'],before_row=p['before_row'],ts_ms=p['ts_ms'],
                    confidence=event['confidence'],synthetic=event['synthetic'],timestamp_method=event['timestamp_method'])))
                 for p in points])
    return {"event_id":event["event_id"],"points":len(points),"status":event['status']}
