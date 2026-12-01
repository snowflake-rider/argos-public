"""Read-only, rider-owned history. Playback uses measurement time, never receipt order."""
from datetime import datetime, timezone
import math

from .devices import PHONE_DEVICE_BY_PI
from .sessions import session_json


# A Pi fix is used only when the phone has no usable fix this close in time.
PHONE_COVER_SECONDS = 5


def instant(value):
    """Parse a cursor timestamp (ISO 8601 with a zone); ValueError when it is not one."""
    if not isinstance(value, str) or len(value) > 40:
        raise ValueError('Invalid history cursor.')
    result = datetime.fromisoformat(value)
    if result.tzinfo is None or not 2000 <= result.year <= 2200:
        raise ValueError('Invalid history cursor.')
    return result


# One finished ride of one rider.
SESSION_SQL = '''
    SELECT * FROM app.sessions
    WHERE user_id = %(user)s AND session_id = %(session)s
      AND started_at IS NOT NULL AND stopped_at IS NOT NULL'''

# Finished rides, newest first, each with whether it holds synthetic points.
# `after_time`/`after_id` continue after the last ride of the previous page.
SESSIONS_SQL = '''
    SELECT s.*, EXISTS (
        SELECT FROM app.gps_points p
        WHERE p.session_id = s.session_id AND p.user_id = s.user_id
          AND p.details->>'synthetic' = 'true'
    ) AS synthetic
    FROM app.sessions s
    WHERE user_id = %(user)s AND started_at IS NOT NULL AND stopped_at IS NOT NULL
      AND (%(after_time)s::timestamptz IS NULL
           OR (started_at, session_id) < (%(after_time)s, %(after_id)s))
    ORDER BY started_at DESC, session_id DESC
    LIMIT %(rows)s'''

# Does the ride have a usable phone fix that had arrived by the snapshot?
PHONE_FIX_SQL = '''
    SELECT EXISTS (
        SELECT FROM app.gps_points
        WHERE user_id = %(user)s AND session_id = %(session)s AND device = %(phone)s AND is_raw
          AND point_time IS NOT NULL AND lat IS NOT NULL AND lon IS NOT NULL
          AND horizontal_accuracy_m <= 25 AND received_at <= %(snapshot)s
    ) AS available'''

# The route of one ride, one page of it.
#
# Both GPS sources are used. The phone is preferred; the Pi fills the times
# where the phone has no usable fix within `cover` seconds. Road-matched points
# replace the measured fixes they were inferred from; fixes no match covers are
# returned as measured. Speed stays the measured one. Only rows received by
# `snapshot` count, so the pages of one route all see the same points.
ROUTE_SQL = '''
    WITH usable AS (
        -- Measured fixes of the ride from the Pi and the phone that are good
        -- enough to draw: a position, a Pi fix quality above 0, a phone
        -- accuracy radius of 25 m or better.
        SELECT point_id, point_time, lat, lon, ground_speed_kmh, device,
               details->>'synthetic' = 'true' AS synthetic
        FROM app.gps_points
        WHERE user_id = %(user)s AND session_id = %(session)s
          AND device IN (%(phone)s, %(pi)s) AND is_raw
          AND point_time BETWEEN %(started)s AND COALESCE(%(stopped)s, %(snapshot)s)
          AND received_at <= %(snapshot)s
          AND lat IS NOT NULL AND lon IS NOT NULL
          AND (fix_quality IS NULL OR fix_quality > 0)
          AND (horizontal_accuracy_m IS NULL OR horizontal_accuracy_m <= 25)
    ), measured AS (
        -- Every phone fix, plus each Pi fix with no phone fix close to it in time.
        SELECT * FROM usable u
        WHERE u.device = %(phone)s OR NOT EXISTS (
            SELECT FROM usable p
            WHERE p.device = %(phone)s
              AND p.point_time BETWEEN u.point_time - %(cover)s * interval '1 second'
                                   AND u.point_time + %(cover)s * interval '1 second')
    ), matched AS (
        -- Road-matched points whose two neighbouring measured fixes (after_row,
        -- before_row) are both in `measured`.
        SELECT m.point_id, m.point_time, m.lat, m.lon,
               (m.details->>'after_row')::bigint AS after_row,
               (m.details->>'before_row')::bigint AS before_row,
               m.details->>'synthetic' = 'true' AS synthetic
        FROM app.gps_points m
        WHERE m.user_id = %(user)s AND m.session_id = %(session)s
          AND m.device IN (%(phone)s, %(pi)s) AND NOT m.is_raw
          AND m.point_time BETWEEN %(started)s AND COALESCE(%(stopped)s, %(snapshot)s)
          AND m.received_at <= %(snapshot)s
          AND m.lat IS NOT NULL AND m.lon IS NOT NULL
          AND EXISTS (SELECT FROM measured r WHERE r.point_id = (m.details->>'after_row')::bigint)
          AND EXISTS (SELECT FROM measured r WHERE r.point_id = (m.details->>'before_row')::bigint)
    )
    SELECT * FROM (
        -- Matched points, with the speed of the measured fix they follow.
        SELECT m.point_id, m.point_time, m.lat, m.lon, s.ground_speed_kmh,
               m.synthetic OR COALESCE(s.synthetic, false) AS synthetic, true AS matched
        FROM matched m LEFT JOIN measured s ON s.point_id = m.after_row
        UNION ALL
        -- Measured fixes that no matched point was inferred from.
        SELECT r.point_id, r.point_time, r.lat, r.lon, r.ground_speed_kmh, r.synthetic, false
        FROM measured r
        WHERE NOT EXISTS (
            SELECT FROM matched m WHERE r.point_id IN (m.after_row, m.before_row))
    ) p
    -- By measurement time, continuing after the last point of the previous page.
    WHERE (point_time, point_id) > (%(after_time)s, %(after_id)s)
    ORDER BY point_time, point_id
    LIMIT %(rows)s'''


def point_json(row):
    """A route row as the API's point object."""
    speed = row['ground_speed_kmh']
    if speed is None or not math.isfinite(speed) or speed < 0:
        speed = None
    return dict(id=str(row['point_id']), time_ms=row['point_time'].timestamp() * 1000,
                lat=row['lat'], lon=row['lon'], speed_kmh=speed,
                synthetic=bool(row['synthetic']), matched=bool(row['matched']))


class History:
    def __init__(self, store):
        self.store = store

    def sessions(self, user, after, limit):
        """Up to limit + 1 finished rides of the rider, newest first.

        `after` is (started_at, session_id) of the last ride already returned, or None.
        The extra row tells the caller whether another page exists.
        """
        after_time, after_id = after if after else (None, None)
        with self.store.connection() as conn:
            return conn.execute(SESSIONS_SQL, dict(
                user=user, after_time=after_time, after_id=after_id, rows=limit + 1)).fetchall()

    @staticmethod
    def summary(row):
        """A finished ride as the API's session object, with its synthetic flag."""
        return {**session_json(row), 'synthetic': bool(row.get('synthetic', False))}

    def route(self, user, session_id, cursor, limit):
        """One page of a finished ride's route, or None when it is not the rider's.

        `cursor` is None for the first page, else (time, point id, snapshot,
        source) from the previous page. Raises ValueError for a cursor whose
        source does not belong to this ride.
        """
        with self.store.connection() as conn:
            session = conn.execute(SESSION_SQL, dict(user=user, session=session_id)).fetchone()
            if session is None:
                return None
            ride = dict(user=user, session=session_id, pi=session['device'],
                        phone=PHONE_DEVICE_BY_PI[session['device']])
            if cursor:
                after_time, after_id, snapshot, source = cursor
                if source not in ('iphone', session['device']):
                    raise ValueError('Invalid history source.')
            else:
                # First page: fix the receipt cutoff and the source for all pages.
                after_time, after_id = session['started_at'], 0
                snapshot = datetime.now(timezone.utc)
                has_phone_fix = conn.execute(
                    PHONE_FIX_SQL, dict(ride, snapshot=snapshot)).fetchone()['available']
                # `source` keeps the iOS category: 'iphone' when any phone fix is used.
                source = 'iphone' if has_phone_fix else session['device']
            rows = conn.execute(ROUTE_SQL, dict(
                ride, started=session['started_at'], stopped=session['stopped_at'],
                snapshot=snapshot, cover=PHONE_COVER_SECONDS,
                after_time=after_time, after_id=after_id, rows=limit + 1)).fetchall()

        visible = rows[:limit]
        more = len(rows) > limit
        next_value = None
        if more:
            last = visible[-1]
            next_value = [last['point_time'].isoformat(), str(last['point_id']),
                          snapshot.isoformat(), source]
        return dict(session=self.summary(session), source=source,
                    pauses=self.pauses(session, snapshot),
                    snapshot_at_ms=snapshot.timestamp() * 1000,
                    points=[point_json(row) for row in visible],
                    next_value=next_value, more=more)

    @staticmethod
    def pauses(session, snapshot):
        """The ride's pauses as [start_ms, end_ms) pairs."""
        result = [[r.lower.timestamp() * 1000, r.upper.timestamp() * 1000]
                  for r in session['pauses'] if r.lower is not None and r.upper is not None]
        if session['paused_at'] is not None:
            result.append([session['paused_at'].timestamp() * 1000, snapshot.timestamp() * 1000])
        return result
