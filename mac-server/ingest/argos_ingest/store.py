"""Append one decoded GPS batch to app.gps_points, all points in one transaction.

Every delivery is stored: a repeated message appends its points again.
"""
from datetime import datetime, timedelta, timezone

from psycopg.types.json import Jsonb

from . import db
from .decoder import point_values

INSERT = """
    INSERT INTO app.gps_points
        (user_id, device, source_session_id, point_time, received_at, is_raw,
         lat, lon, altitude_m, ground_speed_kmh, course_deg,
         satellites_used, fix_quality, hdop, details)
    VALUES (%s, %s, %s, %s, %s, true, %s, %s, %s, %s, %s, %s, %s, %s, %s)"""


class UnknownUser(ValueError):
    """The batch names a user_id that is not in app.users; it may be added later."""


class SessionConflict(ValueError):
    """The batch reuses a source session ID that another user already owns."""


def point_row(batch, device, received, point):
    """The INSERT values for one point of the batch."""
    (lat, lon, altitude, speed, course,
     year, month, day, hour, minute, second,
     satellites, fix_quality, hdop) = point_values(point)
    utc = [year, month, day, hour, minute, second]
    point_time = None
    if year is not None:
        # `second` carries the fraction, and may be 60 for a leap second.
        point_time = (datetime(year, month, day, hour, minute, tzinfo=timezone.utc)
                      + timedelta(seconds=second))
    return (batch.user_id, device, batch.session_id, point_time, received,
            lat, lon, altitude, speed, course,
            satellites, fix_quality, hdop, Jsonb({"utc": utc}))


def ingest(dsn, batch):
    """Store a batch returned by decoder.decode.

    Raises UnknownUser or SessionConflict; nothing is stored in either case.
    """
    with db.connect(dsn) as conn:
        conn.execute("SET LOCAL statement_timeout = '10s'")
        db.lock_gps_inserts(conn)
        db.lock_user(conn, batch.user_id)
        user = conn.execute("SELECT userpi FROM app.users WHERE user_id=%s",
                            (batch.user_id,)).fetchone()
        if user is None:
            raise UnknownUser("user_id is not registered")
        owner = conn.execute(
            """SELECT user_id FROM app.gps_points
               WHERE source_session_id=%s ORDER BY point_id LIMIT 1""",
            (batch.session_id,)).fetchone()
        if owner and owner[0] != batch.user_id:
            raise SessionConflict("source_session_id already belongs to another user")
        # One arrival time for the whole batch. The device is the rider's assigned Pi.
        received = conn.execute("SELECT clock_timestamp()").fetchone()[0]
        rows = [point_row(batch, user[0], received, point) for point in batch.points]
        with conn.cursor() as cur:
            cur.executemany(INSERT, rows)
    return {"session_id": batch.session_id, "point_count": len(rows)}
