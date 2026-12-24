"""Match raw GPS fixes to the bicycle network and store the inferred points.

For each rider this worker reads the raw fixes newly committed during a ride
from app.gps_points, asks the local OSRM engine about each consecutive pair, and
appends the path between them as `is_raw=false` rows. Fixes outside a ride are
not matched: nothing reads their path and they are deleted after a minute.
Every GPS source is matched as its own chain: a rider's Pi and paired phone are
never mixed in one pair.

A fix is a dict with `row` (its point_id), `ts_ms`, `latitude`, `longitude`,
`session` (its source_session_id), `ride` (its session_id), `device` and
`resumed_at` (the end of the last pause before this fix, if any). Database
fixes keep the exact `point_time` too. Phone fixes carry `accuracy` in metres.

The timestamp method and stored row format come from the former Pi matcher.
See MATCHED.md for the current quality policy.
"""
import asyncio
from collections import OrderedDict
from contextlib import suppress
from datetime import datetime, timedelta, timezone
import http.client
from itertools import pairwise
import json
import logging
import math
import os
import socket
import threading
import time
from urllib.parse import urlsplit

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
MAX_SNAP_DISTANCE_M = 50
MIN_CONFIDENCE = 0.5
MAX_MATCH_POINTS = 20000
MAX_RESPONSE_BYTES = 512 * 1024
# The worker loop: raw rows read per step, and retries before a pair is skipped.
BATCH_ROWS = 200
MAX_DEFERRALS = 30
ARRIVAL_LOOKBACK = timedelta(minutes=10)
RECENT_SOURCES_PER_DEVICE = 32
FINAL_SCAN_SECONDS = 10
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
    if a["resumed_at"] != b["resumed_at"]:
        return "pause"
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
    # Finite bounds also reject NaN and infinities without converting huge JSON ints to float.
    return type(value) in (int, float) and low <= value <= high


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


def snap_too_far(fix, location):
    lon, lat = location
    return distance(fix["latitude"], fix["longitude"], lat, lon) > MAX_SNAP_DISTANCE_M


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
    if not isinstance(routes, list) or not routes:
        return "invalid_response"
    if len(routes) != 1:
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
        if point is None:
            return "unmatched_point"
        if (not isinstance(point, dict)
                or not number(point.get("matchings_index"), 0, 0)
                or not number(point.get("waypoint_index"), i, i)
                or not coordinate(point.get("location"))
                or not number(point.get("distance"), 0, 1e9)):
            return "invalid_response"
        if point["distance"] > MAX_SNAP_DISTANCE_M or snap_too_far((a, b)[i], point["location"]):
            return "snap_too_far"
    return validate_leg(legs[0], a, b)


def validate_leg(leg, a, b):
    """Check the actual path we store, including its endpoints and step boundaries."""
    if not isinstance(leg, dict):
        return "invalid_response"
    steps = leg.get("steps")
    if not number(leg.get("distance"), 0, 1e7) or not isinstance(steps, list) or not steps:
        return "invalid_response"
    max_distance = MAX_SPEED_MPS * (b["ts_ms"] - a["ts_ms"]) / 1000
    if leg["distance"] > max_distance:
        return "implausible_speed"
    length, end = 0, None
    for step in steps:
        if not isinstance(step, dict) or not isinstance(step.get("mode"), str):
            return "invalid_response"
        if step["mode"] not in ("cycling", "pushing bike"):
            return "non_bicycle_mode"
        if not line(step.get("geometry")):
            return "invalid_response"
        points = step["geometry"]["coordinates"]
        if end is None and snap_too_far(a, points[0]):
            return "snap_too_far"
        if end is not None and points[0] != end:
            return "invalid_response"
        length += sum(distance(y1, x1, y2, x2) for (x1, y1), (x2, y2) in pairwise(points))
        end = points[-1]
    if snap_too_far(b, end):
        return "snap_too_far"
    if length > max_distance:
        return "implausible_speed"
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

    Ride history (server/api/argos_api/history.py) reads `after_row` and
    `before_row` from `details`: the point_ids of the two raw fixes the points
    lie between. The rows keep the device and source session of those fixes.
    """
    event_id = f"r{rider}:{a['session']}:{a['row']}:{b['row']}:bike-v2"
    details = Jsonb({"event_id": event_id, "after_row": a["row"], "before_row": b["row"],
                     "confidence": confidence})
    # Rounding can move a fix outside its ride or into a pause. Restore the
    # measured time for every coordinate sharing an endpoint's millisecond.
    endpoints = {f["ts_ms"]: f["point_time"] for f in (a, b) if "point_time" in f}
    with db.connect(dsn) as conn:
        conn.execute("SET LOCAL statement_timeout = '15s'")
        conn.execute("SET LOCAL lock_timeout = '5s'")
        db.lock_gps_write(conn, rider)
        received = conn.execute("SELECT clock_timestamp()").fetchone()[0]
        with conn.cursor() as cur:
            cur.executemany(INSERT, [
                (rider, a["device"], a["session"],
                 endpoints.get(ts_ms) or EPOCH + timedelta(milliseconds=ts_ms), received, lat, lon, details)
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
    url = (f"{base_url}/match/v1/bike/{positions}"
           "?overview=full&geometries=geojson&steps=true&tidy=false&gaps=ignore"
           f"&timestamps={seconds}")
    # OSRM treats a radius as measurement uncertainty. HDOP is dimensionless,
    # so leave Pi fixes at the engine's GPS default. Empty entries do the same
    # for phone fixes without a positive radius at millimetre precision.
    if fixes[0]["device"] in PHONE_DEVICES:
        radiuses = [f'{f["accuracy"]:.3f}' if f.get("accuracy", 0) >= 0.001 else "" for f in fixes]
        if any(radiuses):
            url += "&radiuses=" + ";".join(radiuses)
    return _fetch_match(url, timeout)


def _fetch_match(url, timeout):
    """Call the configured engine directly, with one deadline for headers and body."""
    connection = timer = None
    try:
        target = urlsplit(url)
        if target.scheme not in ("http", "https") or not target.hostname or target.username is not None:
            return False, None
        client = http.client.HTTPSConnection if target.scheme == "https" else http.client.HTTPConnection
        connection = client(target.hostname, target.port, timeout=timeout)
        deadline = time.monotonic() + timeout
        connection.connect()
        transport = connection.sock

        def expire():
            # A socket timeout alone restarts each time a slow reply sends more bytes.
            with suppress(OSError):
                transport.shutdown(socket.SHUT_RDWR)

        timer = threading.Timer(deadline - time.monotonic(), expire)
        timer.daemon = True
        timer.start()
        connection.request("GET", f"{target.path}?{target.query}", headers={"Connection": "close"})
        with connection.getresponse() as reply:
            if reply.status not in (200, 400):
                return False, None
            header = reply.getheader("Content-Length")
            length = int(header) if header is not None else None
            if length is not None and not 0 <= length <= MAX_RESPONSE_BYTES:
                return False, None
            body = reply.read(MAX_RESPONSE_BYTES + 1)
            if (time.monotonic() >= deadline or len(body) > MAX_RESPONSE_BYTES
                    or (length is not None and length != len(body))):
                return False, None
            return reply.status == 200, json.loads(body)
    except (OSError, http.client.HTTPException, ValueError, RecursionError):
        return False, None
    finally:
        if timer is not None:
            timer.cancel()
        if connection is not None:
            connection.close()


def resolve_pair(a, b, base_url):
    """Resolve one pair without storage. Return status, confidence and timed geometry."""
    status = boundary(a, b)
    if status:
        return status, None, None
    ok, response = request_match(base_url, [a, b])
    status = validate(response, a, b)
    if (not ok and status != "no_match") or status == "invalid_response":
        return None, None, None
    if status == "low_confidence":
        return status, response["matchings"][0]["confidence"], None
    if status != "matched":
        return status, None, None
    points = timed_points(response, a, b)
    if points is None:
        return "invalid_geometry", None, None
    return "matched", response["matchings"][0]["confidence"], points


def match_pair(rider, a, b, base_url, dsn):
    """Store a match. A missing status asks the worker to retry the same pair."""
    status, confidence, points = resolve_pair(a, b, base_url)
    if status != "matched":
        return status
    event_id = store(dsn, rider, a, b, confidence, points)
    log.info("Matched %s (%d points, confidence=%.3f)", event_id, len(points), confidence)
    return "matched"


def start_state(conn, rider):
    """Begin at the newest raw point; earlier history is never backfilled.

    The cursor skips rows already committed. Use the same initial arrival
    cutoff for both scans: an in-flight batch may have its received_at set
    before this query but commit afterward. Then `since` trails the last raw
    row to allow for small adjustments of the database clock. The point ID
    determines which rows have already been processed.
    """
    row = conn.execute(
        """WITH lookback AS (SELECT now() - %s::interval AS since)
           SELECT coalesce((SELECT max(point_id) FROM app.gps_points
                            WHERE user_id=%s AND is_raw AND received_at >= since), 0), since
           FROM lookback""",
        (ARRIVAL_LOOKBACK, rider)).fetchone()
    return {"cursor": row[0], "since": row[1], "previous": {}, "recent": {}, "deferrals": 0}


def remember_fix(state, fix, received_at):
    """Keep a replay from replacing a newer fix, even after a source or ride change."""
    device = fix["device"]
    source = (fix["session"], fix["ride"])
    recent = state["recent"].setdefault(device, OrderedDict())
    latest = recent.get(source)
    # A previous fix still ahead of receipt can be replaced after a GPS clock correction.
    if latest is not None and fix["point_time"] <= latest <= received_at:
        return
    state["previous"][device] = fix
    recent[source] = fix["point_time"]
    recent.move_to_end(source)
    if len(recent) > RECENT_SOURCES_PER_DEVICE:
        recent.popitem(last=False)


def usable(device, lat, lon, point_time, hdop, accuracy):
    """True for a raw row with a position, a time and good enough quality."""
    if lat is None or lon is None or point_time is None:
        return False
    # A Pi receiver reports HDOP; a phone reports an accuracy radius instead.
    if device in PHONE_DEVICES:
        return accuracy is not None and 0 <= accuracy <= MAX_PHONE_ACCURACY_M
    return hdop is not None and 0 <= hdop <= MAX_HDOP


def step(rider, state, base_url, dsn, *, interrupted=None):
    """Process the raw points newly committed during a ride of one rider.

    Returns (state, caught_up).

    `caught_up` is True when the loop should wait before the next step.
    """
    with db.connect(dsn) as conn:
        conn.execute("SET statement_timeout = '10s'")
        if state is None:
            state = start_state(conn, rider)
        # Both ends of a pause have the same ride ID, even when no fixes
        # arrived during the pause. Keep each continuous recording separate.
        rows = conn.execute(
            """SELECT point_id, received_at, point_time, lat, lon,
                      CASE WHEN p.fix_quality > 0 THEN p.hdop END, source_session_id,
                      p.device, horizontal_accuracy_m, p.session_id,
                      (SELECT max(upper(pause)) FROM unnest(s.pauses) AS pause
                       WHERE upper(pause) <= p.point_time) AS resumed_at
               FROM app.gps_points p JOIN app.sessions s ON s.session_id = p.session_id
               WHERE p.user_id=%s AND is_raw AND p.session_id IS NOT NULL
                 AND received_at >= %s AND point_id > %s
               ORDER BY point_id LIMIT %s""",
            (rider, state["since"], state["cursor"], BATCH_ROWS)).fetchall()
    for point_id, received_at, point_time, lat, lon, hdop, session, device, accuracy, ride, resumed_at in rows:
        if interrupted is not None and interrupted():
            return state, True
        if usable(device, lat, lon, point_time, hdop, accuracy):
            fix = {"row": point_id, "ts_ms": int(point_time.timestamp() * 1000 + 0.5),
                   "point_time": point_time, "latitude": lat, "longitude": lon, "session": session, "ride": ride,
                   "device": device, "resumed_at": resumed_at, "accuracy": accuracy}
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
            remember_fix(state, fix, received_at)
            state["deferrals"] = 0
        state["cursor"] = point_id
        state["since"] = received_at - ARRIVAL_LOOKBACK
    return state, len(rows) < BATCH_ROWS


async def _wait(stop):
    """Wait a second for new points or database recovery, unless asked to stop."""
    try:
        await asyncio.wait_for(stop.wait(), 1)
    except asyncio.TimeoutError:
        pass


async def prepare(stop, dsn):
    """Snapshot both riders before either GPS consumer can drain its backlog."""
    def snapshot():
        with db.connect(dsn) as conn:
            conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
            conn.execute("SET LOCAL statement_timeout = '10s'")
            return {rider: start_state(conn, rider) for rider in RIDERS}

    while not stop.is_set():
        try:
            return await asyncio.to_thread(snapshot)
        except psycopg.Error as exc:
            log.error("Waiting for GPS database at startup: %s", type(exc).__name__)
            await _wait(stop)


async def run(stop, dsn, base_url=None, *, initial_states):
    """Match every rider. The service sets `stop` after the final GPS writes finish."""
    if base_url is None:
        base_url = os.environ.get("ARGOS_OSRM_URL", "http://host.docker.internal:15000")
    base_url = base_url.rstrip("/")

    async def rider_loop(rider):
        state = initial_states[rider]
        deadline = None

        def expired():
            return deadline is not None and time.monotonic() >= deadline

        while not expired():
            # Read once more after the writers close, continuing the same cursor
            # across pages. Check the budget between pairs so a write stays atomic.
            if deadline is None and stop.is_set():
                deadline = time.monotonic() + FINAL_SCAN_SECONDS
            caught_up = True
            try:
                state, caught_up = await asyncio.to_thread(
                    step, rider, state, base_url, dsn,
                    interrupted=stop.is_set if deadline is None else expired)
            except psycopg.Error as exc:
                log.error("Rider %s matching deferred: %s", rider, type(exc).__name__)
            if caught_up:
                if deadline is not None:
                    return
                await _wait(stop)

    log.info("Ready: Mac map matching through %s", base_url)
    await asyncio.gather(*(rider_loop(rider) for rider in RIDERS))
