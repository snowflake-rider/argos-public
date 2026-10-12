"""Match raw GPS fixes to the bicycle network and store the inferred points.

For each rider this worker reads the raw fixes newly committed during a ride
from app.gps_points, asks the local OSRM engine about each consecutive pair, and
appends the path between them as `is_raw=false` rows. Fixes outside a ride are
not matched: nothing reads their path and they are deleted after a minute.
Every GPS source is matched as its own chain: a rider's Pi and paired phone are
never mixed in one pair.

A fix is a dict with `row` (its point_id), `ts_ms`, `latitude`, `longitude`,
`session` (its source_session_id), `ride` (its session_id) and `device`.

The policy, timestamp method and stored row format are those of the former Pi
matcher (argos-pi jetstream/src/gps_match.c). See MATCHED.md.
"""
import asyncio
from datetime import datetime, timedelta, timezone
import json
import logging
import math
import os
import urllib.error
import urllib.request

import psycopg
from psycopg.types.json import Jsonb

from . import db
from .config import PHONE_DEVICES, RIDERS

# Which fixes are usable, and which pairs of them may be joined.
MAX_HDOP = 10
MAX_PHONE_ACCURACY_M = 25
MAX_GAP_MS = 120000
MAX_SPEED_MPS = 15.0
# How OSRM is asked, how far it may move a fix onto a road, and which answer is used.
SNAP_RADIUS_M = 15
MAX_SNAP_DISTANCE_M = 50
MIN_CONFIDENCE = 0.5
MAX_MATCH_POINTS = 20000
MAX_RESPONSE_BYTES = 512 * 1024
# The worker loop: raw rows read per step, and retries before a pair is skipped.
BATCH_ROWS = 200
MAX_DEFERRALS = 30
EPOCH = datetime(1970, 1, 1, tzinfo=timezone.utc)
log = logging.getLogger(__name__)

INSERT = """
    INSERT INTO app.gps_points
        (user_id, device, source_session_id, point_time, received_at, is_raw,
         lat, lon, details)
    VALUES (%s, %s, %s, %s, %s, false, %s, %s, %s)"""


def distance(lat1, lon1, lat2, lon2):
    """Great-circle distance in metres (haversine)."""
    rad = math.pi / 180
    a = math.sin((lat2 - lat1) * rad / 2)
    b = math.sin((lon2 - lon1) * rad / 2)
    h = a * a + math.cos(lat1 * rad) * math.cos(lat2 * rad) * b * b
    return 12742000 * math.asin(math.sqrt(min(1, h)))


def boundary(a, b):
    """Why fixes a and b must not be joined, or None when they may be.

    None means a bounded, plausible transition; otherwise never bridge it.
    """
    if a["session"] != b["session"]:
        return "session_change"
    if a["ride"] != b["ride"]:
        return "ride_change"
    if b["ts_ms"] // 1000 <= a["ts_ms"] // 1000:
        return "non_monotonic"
    gap = b["ts_ms"] - a["ts_ms"]
    if gap > MAX_GAP_MS:
        return "gap_too_long"
    metres = distance(a["latitude"], a["longitude"], b["latitude"], b["longitude"])
    if metres / (gap / 1000) > MAX_SPEED_MPS:
        return "implausible_speed"
    return None


def number(value, low, high):
    """True for a finite int or float (not a bool) between low and high."""
    return type(value) in (int, float) and math.isfinite(value) and low <= value <= high


def coordinate(value):
    """True for a [longitude, latitude] pair, the order OSRM uses."""
    return (isinstance(value, list) and len(value) == 2
            and number(value[0], -180, 180) and number(value[1], -90, 90))


def line(value):
    """True for a GeoJSON LineString with a usable number of coordinates."""
    if not isinstance(value, dict) or value.get("type") != "LineString":
        return False
    points = value.get("coordinates")
    return (isinstance(points, list) and 2 <= len(points) <= MAX_MATCH_POINTS
            and all(coordinate(p) for p in points))


def validate(response, a, b):
    """Classify OSRM's answer for the pair of fixes a and b. Returns a status string.

    Only "matched" permits using the returned geometry as an inference.
    """
    if not isinstance(response, dict):
        return "invalid_response"
    if response.get("code") in ("NoMatch", "NoSegment"):
        return "no_match"
    if response.get("code") != "Ok":
        return "invalid_response"
    routes = response.get("matchings")
    trace = response.get("tracepoints")
    # One matching means OSRM joined the two fixes into a single path.
    if not isinstance(routes, list) or len(routes) != 1:
        return "split_match"
    route = routes[0] if isinstance(routes[0], dict) else {}
    legs = route.get("legs")
    if not number(route.get("confidence"), 0, 1):
        return "invalid_response"
    if route["confidence"] < MIN_CONFIDENCE:
        return "low_confidence"
    # One tracepoint per fix and one leg between them.
    if (not isinstance(trace, list) or len(trace) != 2
            or not isinstance(legs, list) or len(legs) != 1
            or not line(route.get("geometry"))):
        return "invalid_response"
    for i, point in enumerate(trace):
        if not isinstance(point, dict):
            return "unmatched_point"
        if (not number(point.get("matchings_index"), 0, 0)
                or not number(point.get("waypoint_index"), i, i)
                or not coordinate(point.get("location"))
                or not number(point.get("distance"), 0, 1e9)):
            return "invalid_response"
        if point["distance"] > MAX_SNAP_DISTANCE_M:
            return "snap_too_far"
    leg = legs[0] if isinstance(legs[0], dict) else {}
    steps = leg.get("steps")
    if not number(leg.get("distance"), 0, 1e7) or not isinstance(steps, list) or not steps:
        return "invalid_response"
    if leg["distance"] / ((b["ts_ms"] - a["ts_ms"]) / 1000) > MAX_SPEED_MPS:
        return "implausible_speed"
    for step in steps:
        if not isinstance(step, dict) or step.get("mode") not in ("cycling", "pushing bike"):
            return "non_bicycle_mode"
        if not line(step.get("geometry")):
            return "invalid_response"
    return "matched"


def leg_coordinates(leg):
    """The coordinates along one leg; a step's start repeating the previous end is dropped.

    Returns None when the leg has no coordinates or too many.
    """
    coordinates = []
    for step in leg["steps"]:
        for position in step["geometry"]["coordinates"]:
            if coordinates and coordinates[-1] == position:
                continue
            coordinates.append(position)
            if len(coordinates) > MAX_MATCH_POINTS:
                return None
    if not coordinates:
        return None
    if len(coordinates) == 1:
        # A stationary pair still gets a point at each of its two times.
        coordinates.append(coordinates[0])
    return coordinates


def timed_points(response, a, b):
    """Give every coordinate of a validated OSRM path a time.

    Returns (ts_ms, latitude, longitude) tuples, or None when the path cannot be
    used. Time is uniform per coordinate between the two fixes, rounded to the
    ms: coordinate j of n receives t0 + round(j * (t1 - t0) / (n - 1)). A
    stationary pair keeps both times.
    """
    coordinates = leg_coordinates(response["matchings"][0]["legs"][0])
    if coordinates is None:
        return None
    n = len(coordinates)
    elapsed = b["ts_ms"] - a["ts_ms"]
    # Integer arithmetic for round(elapsed * j / (n - 1)).
    return [(a["ts_ms"] + (elapsed * j + (n - 1) // 2) // (n - 1), lat, lon)
            for j, (lon, lat) in enumerate(coordinates)]


def store(dsn, rider, a, b, confidence, points):
    """Append the points of one match in one transaction. Returns its event ID.

    Ride history (mac-server/api/argos_api/history.py) reads `after_row` and
    `before_row` from `details`: the point_ids of the two raw fixes the points
    lie between. The rows keep the device and source session of those fixes.
    """
    event_id = f"r{rider}:{a['session']}:{a['row']}:{b['row']}:bike-v2"
    details = Jsonb({"event_id": event_id, "after_row": a["row"], "before_row": b["row"],
                     "confidence": confidence})
    with db.connect(dsn) as conn:
        conn.execute("SET LOCAL statement_timeout = '15s'")
        conn.execute("SET LOCAL lock_timeout = '5s'")
        db.lock_gps_inserts(conn)
        db.lock_user(conn, rider)
        received = conn.execute("SELECT clock_timestamp()").fetchone()[0]
        with conn.cursor() as cur:
            cur.executemany(INSERT, [
                (rider, a["device"], a["session"], EPOCH + timedelta(milliseconds=ts_ms),
                 received, lat, lon, details)
                for ts_ms, lat, lon in points])
    return event_id


def request_match(base_url, fixes, timeout=10):
    """Ask OSRM to match `fixes`. Returns (ok, response).

    OSRM answers NoMatch/NoSegment with HTTP 400 and a JSON body, so `ok` is
    False with a response then. The response is None when OSRM is unreachable
    or its answer is too large or not JSON.
    """
    positions = ";".join(f"{f['longitude']:.8f},{f['latitude']:.8f}" for f in fixes)
    seconds = ";".join(str(f["ts_ms"] // 1000) for f in fixes)
    radiuses = ";".join(str(SNAP_RADIUS_M) for _ in fixes)
    url = (f"{base_url}/match/v1/bike/{positions}"
           "?overview=full&geometries=geojson&steps=true&tidy=false&gaps=ignore"
           f"&timestamps={seconds}&radiuses={radiuses}")
    # No proxy: OSRM is a local service.
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(url, timeout=timeout) as reply:
            body = reply.read(MAX_RESPONSE_BYTES + 1)
            ok = True
    except urllib.error.HTTPError as error:
        body = error.read(MAX_RESPONSE_BYTES + 1)
        ok = False
    except OSError:
        return False, None
    if len(body) > MAX_RESPONSE_BYTES:
        return ok, None
    try:
        return ok, json.loads(body)
    except ValueError:
        return ok, None


def match_pair(rider, a, b, base_url, dsn):
    """Match fixes a and b and store the path between them.

    Returns a status string, or None to retry the same pair later.
    """
    status = boundary(a, b)
    if status:
        return status
    ok, response = request_match(base_url, [a, b])
    status = validate(response, a, b)
    if (not ok and status != "no_match") or status == "invalid_response":
        return None
    if status != "matched":
        return status
    points = timed_points(response, a, b)
    if points is None:
        return "invalid_geometry"
    confidence = response["matchings"][0]["confidence"]
    event_id = store(dsn, rider, a, b, confidence, points)
    log.info("Matched %s (%d points, confidence=%.3f)", event_id, len(points), confidence)
    return "matched"


def start_state(conn, rider):
    """Begin at the newest raw point; earlier history is never backfilled.

    The state of one rider's loop: `cursor` and `since` are the point_id and
    arrival time of the last raw row read, `previous` the last usable fix of
    each device, `deferrals` how often the current pair has been retried.
    """
    row = conn.execute(
        """SELECT coalesce(max(point_id), 0), clock_timestamp() FROM app.gps_points
           WHERE user_id=%s AND is_raw
             AND received_at > clock_timestamp() - interval '10 minutes'""",
        (rider,)).fetchone()
    return {"cursor": row[0], "since": row[1], "previous": {}, "deferrals": 0}


def usable(device, lat, lon, point_time, hdop, accuracy):
    """True for a raw row with a position, a time and good enough quality."""
    if lat is None or lon is None or point_time is None:
        return False
    # A Pi receiver reports HDOP; a phone reports an accuracy radius instead.
    if device in PHONE_DEVICES:
        return accuracy is not None and accuracy <= MAX_PHONE_ACCURACY_M
    return hdop is not None and hdop <= MAX_HDOP


def step(rider, state, base_url, dsn):
    """Process the raw points newly committed during a ride of one rider.

    Returns (state, caught_up).

    `caught_up` is True when the loop should wait before the next step.
    """
    with db.connect(dsn) as conn:
        conn.execute("SET statement_timeout = '10s'")
        if state is None:
            state = start_state(conn, rider)
        rows = conn.execute(
            """SELECT point_id, received_at, point_time, lat, lon, hdop, source_session_id,
                      device, horizontal_accuracy_m, session_id
               FROM app.gps_points
               WHERE user_id=%s AND is_raw AND session_id IS NOT NULL
                 AND received_at >= %s AND point_id > %s
               ORDER BY point_id LIMIT %s""",
            (rider, state["since"], state["cursor"], BATCH_ROWS)).fetchall()
    for point_id, received_at, point_time, lat, lon, hdop, session, device, accuracy, ride in rows:
        if usable(device, lat, lon, point_time, hdop, accuracy):
            fix = {"row": point_id, "ts_ms": int(point_time.timestamp() * 1000 + 0.5),
                   "latitude": lat, "longitude": lon, "session": session, "ride": ride,
                   "device": device}
            previous = state["previous"].get(device)
            if previous is not None:
                status = match_pair(rider, previous, fix, base_url, dsn)
                if status is None and state["deferrals"] < MAX_DEFERRALS:
                    # Leave the cursor before this row, so the pair is tried again.
                    state["deferrals"] += 1
                    return state, True
                if status is None:
                    log.error("Rider %s pair %s-%s skipped: OSRM gave no usable answer",
                              rider, previous["row"], point_id)
                elif status != "matched":
                    log.info("Rider %s %s pair %s-%s not matched: %s",
                             rider, device, previous["row"], point_id, status)
            state["previous"][device] = fix
            state["deferrals"] = 0
        state["cursor"] = point_id
        state["since"] = received_at
    return state, len(rows) < BATCH_ROWS


async def run(stop, dsn, base_url=None):
    """Match every rider until `stop` is set. OSRM is at `base_url` or ARGOS_OSRM_URL."""
    if base_url is None:
        base_url = os.environ.get("ARGOS_OSRM_URL", "http://host.docker.internal:15000")
    base_url = base_url.rstrip("/")

    async def rider_loop(rider):
        state = None
        while not stop.is_set():
            caught_up = True
            try:
                state, caught_up = await asyncio.to_thread(step, rider, state, base_url, dsn)
            except psycopg.Error as exc:
                log.error("Rider %s matching deferred: %s", rider, type(exc).__name__)
            if caught_up:
                # Wait a second for new points, or less if asked to stop.
                try:
                    await asyncio.wait_for(stop.wait(), 1)
                except asyncio.TimeoutError:
                    pass

    log.info("Ready: Mac map matching through %s", base_url)
    await asyncio.gather(*(rider_loop(rider) for rider in RIDERS))
