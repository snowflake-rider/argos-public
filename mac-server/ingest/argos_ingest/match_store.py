"""Check one map-matching result and append its points to app.gps_points.

The matcher (matcher.py) calls `store` with the GPS fixes it sent to OSRM, the
confidence OSRM reported and the timed points it derived from OSRM's path.
`check` is the last guard against a wrong path: nothing is stored unless the
points run through the fixes in order and in time.

A fix is a dict with `row` (its point_id), `ts_ms`, `latitude`, `longitude`,
`session` (its source_session_id) and `device`. A timed point is a dict with
`point_index`, `after_row`, `before_row`, `ts_ms`, `latitude` and `longitude`.
"""
from datetime import datetime, timedelta, timezone
import math

from psycopg.types.json import Jsonb

from . import db
from .config import MAX_GAP_MS, MAX_MATCH_POINTS, MAX_SESSION_ID_BYTES, MIN_CONFIDENCE

EPOCH = datetime(1970, 1, 1, tzinfo=timezone.utc)
LAST_TS_MS = 253402300799999  # 9999-12-31 23:59:59.999 UTC
TIMESTAMP_METHOD = "uniform_index_v1"

INSERT = """
    INSERT INTO app.gps_points
        (user_id, device, source_session_id, point_time, received_at, is_raw,
         lat, lon, details)
    VALUES (%s, %s, %s, %s, %s, false, %s, %s, %s)"""


class InvalidMatch(ValueError):
    """The result is not a consistent path through its fixes; it is not stored."""


def require(condition, message):
    if not condition:
        raise InvalidMatch(message)


def whole(value, low, high=2**53 - 1):
    """True for an int (not a bool) between low and high."""
    return type(value) is int and low <= value <= high


def within(value, bound):
    """True for a finite number between -bound and bound."""
    return type(value) in (int, float) and math.isfinite(value) and -bound <= value <= bound


def check(fixes, confidence, points):
    """Raise InvalidMatch unless `points` is a usable path through `fixes`."""
    require(len(fixes) >= 2, "a match needs at least two GPS fixes")
    session = fixes[0]["session"]
    require(isinstance(session, str) and 0 < len(session.encode()) <= MAX_SESSION_ID_BYTES,
            "invalid source session")
    previous_row = 0
    for fix in fixes:
        require(whole(fix["row"], previous_row + 1), "invalid observation order")
        require(whole(fix["ts_ms"], 1, LAST_TS_MS), "invalid observation time")
        previous_row = fix["row"]
    require(type(confidence) in (int, float) and math.isfinite(confidence)
            and MIN_CONFIDENCE <= confidence <= 1, "invalid matching confidence")
    require(2 <= len(points) <= MAX_MATCH_POINTS, "invalid points")

    # Each consecutive pair of fixes, by its two rows, with the time it spans.
    pairs = {(a["row"], b["row"]): (a["ts_ms"], b["ts_ms"]) for a, b in zip(fixes, fixes[1:])}
    require(all(0 < end - start <= MAX_GAP_MS for start, end in pairs.values()),
            "unbounded observation gap")

    previous_time = 0
    used_pairs = []
    for index, point in enumerate(points):
        require(whole(point["point_index"], index, index), "invalid point ordering")
        require(whole(point["after_row"], 1) and whole(point["before_row"], 1),
                "invalid source rows")
        pair = (point["after_row"], point["before_row"])
        require(pair in pairs, "point has no source pair")
        if not used_pairs or pair != used_pairs[-1]:
            used_pairs.append(pair)
        # A point lies in time between its two fixes and never before the previous point.
        start, end = pairs[pair]
        require(whole(point["ts_ms"], max(start, previous_time), end),
                "point time outside its GPS pair")
        require(within(point["latitude"], 90) and within(point["longitude"], 180),
                "invalid coordinate")
        previous_time = point["ts_ms"]
    require(used_pairs == list(pairs), "missing or reordered source pairs")
    require(points[0]["ts_ms"] == fixes[0]["ts_ms"] and points[-1]["ts_ms"] == fixes[-1]["ts_ms"],
            "path endpoints must keep GPS times")


def event_id(rider, fixes):
    """The identity shared by all points of one match."""
    return f"r{rider}:{fixes[0]['session']}:{fixes[0]['row']}:{fixes[-1]['row']}:bike-v2"


def point_rows(rider, device, session, received, fixes, confidence, points):
    """The INSERT values for every point of one match.

    `details` is what ride history reads (mac-server/api/argos_api/history.py):
    after_row and before_row are the point_ids of the two raw fixes a point
    lies between.
    """
    identity = event_id(rider, fixes)
    return [
        (rider, device, session, EPOCH + timedelta(milliseconds=point["ts_ms"]), received,
         point["latitude"], point["longitude"],
         Jsonb({
             "event_id": identity,
             "source_session": fixes[0]["session"],
             "point_index": point["point_index"],
             "after_row": point["after_row"],
             "before_row": point["before_row"],
             "ts_ms": point["ts_ms"],
             "confidence": confidence,
             "synthetic": False,
             "timestamp_method": TIMESTAMP_METHOD,
         }))
        for point in points]


def stored_session_id(conn, rider, session):
    """The source_session_id for the matched rows: the one their raw rows have.

    The matcher read `session` from a raw row, so normally a row with that ID
    exists and the ID is used unchanged. The raw rows can be gone by now only
    outside a ride, where the database deletes points a minute after arrival.
    The matched rows then go under `r<rider>-<session>`, the form of Pi session
    IDs, or under whichever of the two forms still has rows.
    """
    prefix = f"r{rider}-"
    prefixed = session if session.startswith(prefix) else prefix + session
    found = conn.execute(
        """SELECT source_session_id, user_id FROM app.gps_points
           WHERE source_session_id IN (%s, %s)
           ORDER BY (source_session_id = %s) DESC, point_id LIMIT 1""",
        (session, prefixed, session)).fetchone()
    require(found is None or found[1] == rider, "source session belongs to another user")
    return found[0] if found else prefixed


def store(dsn, rider, fixes, confidence, points):
    """Check one match and append its points in one transaction. Returns its event ID."""
    check(fixes, confidence, points)
    with db.connect(dsn) as conn:
        conn.execute("SET LOCAL statement_timeout = '15s'")
        conn.execute("SET LOCAL lock_timeout = '5s'")
        db.lock_gps_inserts(conn)
        db.lock_user(conn, rider)
        user = conn.execute("SELECT userpi FROM app.users WHERE user_id=%s", (rider,)).fetchone()
        require(user is not None, "user is not registered")
        session = stored_session_id(conn, rider, fixes[0]["session"])
        received = conn.execute("SELECT clock_timestamp()").fetchone()[0]
        # Matched rows keep the GPS source they came from: the Pi or the paired phone.
        device = fixes[0].get("device") or user[0]
        with conn.cursor() as cur:
            cur.executemany(INSERT, point_rows(rider, device, session, received,
                                               fixes, confidence, points))
    return event_id(rider, fixes)
