"""Match raw GPS fixes to the bicycle network on the Mac and store the inferred points.

A port of the former Pi matcher (argos-pi jetstream/src/gps_match.c): the same
pair-by-pair policy, timestamp method and stored row format. The Pis only send
raw GPS; this worker reads committed raw fixes, asks the local OSRM engine and
appends `is_raw=false` rows through `matched.ingest`. Every GPS source is
matched, each as its own chain: a rider's Pi and paired phone are never mixed.
"""
import asyncio
import json
import logging
import math
import os
import urllib.error
import urllib.request

import psycopg

from . import matched

RIDERS = (1, 2)
MAX_GAP_MS = 120000
MAX_SPEED_MPS = 15.0
MAX_HDOP = 10
MAX_PHONE_ACCURACY_M = 25
SNAP_RADIUS_M = 15
MAX_SNAP_DISTANCE_M = 50
MAX_POINTS = 20000
BATCH = 200
MAX_DEFERRALS = 30
PHONES = ("iphone08", "iphone23")
log = logging.getLogger(__name__)


def distance(lat1, lon1, lat2, lon2):
    rad = 0.017453292519943295
    a, b = math.sin((lat2 - lat1) * rad / 2), math.sin((lon2 - lon1) * rad / 2)
    return 12742000 * math.asin(math.sqrt(min(1, a * a + math.cos(lat1 * rad) * math.cos(lat2 * rad) * b * b)))


def boundary(a, b):
    """None means a bounded, plausible transition; otherwise never bridge it."""
    if a["session"] != b["session"]:
        return "session_change"
    if b["ts_ms"] // 1000 <= a["ts_ms"] // 1000:
        return "non_monotonic"
    gap = b["ts_ms"] - a["ts_ms"]
    if gap > MAX_GAP_MS:
        return "gap_too_long"
    if distance(a["latitude"], a["longitude"], b["latitude"], b["longitude"]) / (gap / 1000) > MAX_SPEED_MPS:
        return "implausible_speed"
    return None


def number(value, low, high):
    return type(value) in (int, float) and math.isfinite(value) and low <= value <= high


def coordinate(value):
    return (isinstance(value, list) and len(value) == 2
            and number(value[0], -180, 180) and number(value[1], -90, 90))


def line(value):
    points = value.get("coordinates") if isinstance(value, dict) else None
    return (isinstance(value, dict) and value.get("type") == "LineString" and isinstance(points, list)
            and 2 <= len(points) <= MAX_POINTS and all(coordinate(p) for p in points))


def validate(response, fixes):
    """Only "matched" permits using the returned geometry as an inference."""
    count = len(fixes)
    if not isinstance(response, dict) or count < 2:
        return "invalid_response"
    if response.get("code") in ("NoMatch", "NoSegment"):
        return "no_match"
    if response.get("code") != "Ok":
        return "invalid_response"
    routes, trace = response.get("matchings"), response.get("tracepoints")
    if not isinstance(routes, list) or len(routes) != 1:
        return "split_match"
    route = routes[0] if isinstance(routes[0], dict) else {}
    legs = route.get("legs")
    if not number(route.get("confidence"), 0, 1):
        return "invalid_response"
    if route["confidence"] < 0.5:
        return "low_confidence"
    if (not isinstance(trace, list) or len(trace) != count or not isinstance(legs, list)
            or len(legs) != count - 1 or not line(route.get("geometry"))):
        return "invalid_response"
    for i, point in enumerate(trace):
        if not isinstance(point, dict):
            return "unmatched_point"
        if (not number(point.get("matchings_index"), 0, 0) or not number(point.get("waypoint_index"), i, i)
                or not coordinate(point.get("location")) or not number(point.get("distance"), 0, 1e9)):
            return "invalid_response"
        if point["distance"] > MAX_SNAP_DISTANCE_M:
            return "snap_too_far"
        if not i:
            continue
        leg = legs[i - 1] if isinstance(legs[i - 1], dict) else {}
        steps = leg.get("steps")
        if not number(leg.get("distance"), 0, 1e7) or not isinstance(steps, list) or not steps:
            return "invalid_response"
        if leg["distance"] / ((fixes[i]["ts_ms"] - fixes[i - 1]["ts_ms"]) / 1000) > MAX_SPEED_MPS:
            return "implausible_speed"
        for step in steps:
            if not isinstance(step, dict) or step.get("mode") not in ("cycling", "pushing bike"):
                return "non_bicycle_mode"
            if not line(step.get("geometry")):
                return "invalid_response"
    return "matched"


def timed_points(response, fixes):
    """Uniform time per coordinate between each observation pair, rounded to the ms.

    Shared step/leg endpoints are emitted once; stationary legs keep both times.
    Returns None when the path cannot be used.
    """
    result = []
    for i in range(1, len(fixes)):
        if boundary(fixes[i - 1], fixes[i]):
            return None
        coordinates, previous = [], None
        for step in response["matchings"][0]["legs"][i - 1]["steps"]:
            for position in step["geometry"]["coordinates"]:
                if previous is not None and previous == position:
                    continue
                coordinates.append(position)
                previous = position
                if len(coordinates) > MAX_POINTS:
                    return None
        if not coordinates:
            return None
        if len(coordinates) == 1:
            coordinates.append(coordinates[0])
        n, elapsed = len(coordinates), fixes[i]["ts_ms"] - fixes[i - 1]["ts_ms"]
        for j, (lon, lat) in enumerate(coordinates):
            # OSRM may trim adjacent legs to slightly different positions; only an
            # exactly repeated coordinate is dropped at the shared observation.
            if i > 1 and j == 0 and result[-1]["longitude"] == lon and result[-1]["latitude"] == lat:
                continue
            if len(result) >= MAX_POINTS:
                return None
            result.append({"point_index": len(result), "after_row": fixes[i - 1]["row"],
                           "before_row": fixes[i]["row"],
                           "ts_ms": fixes[i - 1]["ts_ms"] + (elapsed * j + (n - 1) // 2) // (n - 1),
                           "latitude": lat, "longitude": lon})
    return result


def build_event(rider, fixes, response):
    """The schema-v2 event `matched.ingest` validates and stores. Rows are Mac point IDs."""
    points = timed_points(response, fixes)
    if points is None:
        return None
    route = response["matchings"][0]
    return {
        "schema_version": 2, "type": "gps.bicycle_match", "rider_id": rider,
        "event_id": f"r{rider}:{fixes[0]['session']}:{fixes[0]['row']}:{fixes[-1]['row']}:bike-v2",
        "source_session": fixes[0]["session"], "device": fixes[0].get("device"),
        "status": "matched", "synthetic": False,
        "inferred": True, "timestamps_inferred": True, "timestamp_method": "uniform_index_v1",
        "confidence": route["confidence"], "geometry": route["geometry"],
        "observations": [{"source_row": f["row"], "ts_ms": f["ts_ms"], "latitude": f["latitude"],
                          "longitude": f["longitude"]} for f in fixes],
        "timed_points": points,
    }


def request_match(base_url, fixes, timeout=10):
    """Return (ok, response). OSRM answers NoMatch/NoSegment with HTTP 400 and JSON."""
    url = (f"{base_url}/match/v1/bike/" + ";".join(f"{f['longitude']:.8f},{f['latitude']:.8f}" for f in fixes)
           + "?overview=full&geometries=geojson&steps=true&tidy=false&gaps=ignore&timestamps="
           + ";".join(str(f["ts_ms"] // 1000) for f in fixes)
           + "&radiuses=" + ";".join(str(SNAP_RADIUS_M) for _ in fixes))
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(url, timeout=timeout) as reply:
            body, ok = reply.read(512 * 1024 + 1), True
    except urllib.error.HTTPError as error:
        body, ok = error.read(512 * 1024 + 1), False
    except OSError:
        return False, None
    try:
        return ok, json.loads(body) if len(body) <= 512 * 1024 else None
    except ValueError:
        return ok, None


def match_pair(rider, a, b, base_url, dsn=""):
    """Return a status string, or None to retry the same pair later."""
    status = boundary(a, b)
    if status:
        return status
    ok, response = request_match(base_url, [a, b])
    status = validate(response, [a, b])
    if (not ok and status != "no_match") or status == "invalid_response":
        return None
    if status != "matched":
        return status
    event = build_event(rider, [a, b], response)
    if event is None:
        return "invalid_geometry"
    try:
        matched.ingest(dsn, json.dumps(event).encode(), f"argos.rider{rider}.gps.matched")
    except matched.InvalidMatch as exc:
        log.error("Rider %s pair %s-%s not stored: %s", rider, a["row"], b["row"], exc)
        return "rejected_by_store"
    log.info("Matched %s (%d points, confidence=%.3f)", event["event_id"], len(event["timed_points"]),
             event["confidence"])
    return "matched"


def start_state(conn, rider):
    """Begin at the newest raw point; earlier history is never backfilled."""
    row = conn.execute("""SELECT coalesce(max(point_id),0), clock_timestamp() FROM app.gps_points
        WHERE user_id=%s AND is_raw AND received_at > clock_timestamp() - interval '10 minutes'""", (rider,)).fetchone()
    return {"cursor": row[0], "since": row[1], "previous": {}, "deferrals": 0}


def step(rider, state, base_url, dsn=""):
    """Process newly committed raw points for one rider. Returns (state, caught_up)."""
    with psycopg.connect(dsn, connect_timeout=5) as conn:
        conn.execute("SET statement_timeout = '10s'")
        if state is None:
            state = start_state(conn, rider)
        rows = conn.execute("""SELECT point_id, received_at, point_time, lat, lon, hdop, source_session_id,
                   device, horizontal_accuracy_m
            FROM app.gps_points WHERE user_id=%s AND is_raw AND received_at >= %s AND point_id > %s
            ORDER BY point_id LIMIT %s""", (rider, state["since"], state["cursor"], BATCH)).fetchall()
    for point_id, received_at, point_time, lat, lon, hdop, session, device, accuracy in rows:
        # A Pi receiver reports HDOP; a phone reports an accuracy radius instead.
        quality = (accuracy is not None and accuracy <= MAX_PHONE_ACCURACY_M) if device in PHONES else (
            hdop is not None and hdop <= MAX_HDOP)
        if quality and lat is not None and lon is not None and point_time is not None:
            fix = {"row": point_id, "ts_ms": int(point_time.timestamp() * 1000 + 0.5),
                   "latitude": lat, "longitude": lon, "session": session, "device": device}
            previous = state["previous"].get(device)
            if previous is not None:
                status = match_pair(rider, previous, fix, base_url, dsn)
                if status is None and state["deferrals"] < MAX_DEFERRALS:
                    state["deferrals"] += 1
                    return state, True
                if status is None:
                    log.error("Rider %s pair %s-%s skipped: OSRM gave no usable answer",
                              rider, previous["row"], point_id)
                elif status != "matched":
                    log.info("Rider %s %s pair %s-%s not matched: %s", rider, device, previous["row"], point_id, status)
            state["previous"][device], state["deferrals"] = fix, 0
        state["cursor"], state["since"] = point_id, received_at
    return state, len(rows) < BATCH


async def run(stop, base_url=None, dsn=""):
    """Match every rider until stopped. An empty DSN uses the PG* environment."""
    base_url = (base_url or os.environ.get("ARGOS_OSRM_URL", "http://host.docker.internal:15000")).rstrip("/")

    async def rider_loop(rider):
        state = None
        while not stop.is_set():
            caught_up = True
            try:
                state, caught_up = await asyncio.to_thread(step, rider, state, base_url, dsn)
            except psycopg.Error as exc:
                log.error("Rider %s matching deferred: %s", rider, type(exc).__name__)
            if caught_up:
                try:
                    await asyncio.wait_for(stop.wait(), 1)
                except asyncio.TimeoutError:
                    pass

    log.info("Ready: Mac map matching through %s", base_url)
    await asyncio.gather(*(rider_loop(rider) for rider in RIDERS))
