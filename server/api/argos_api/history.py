"""Read-only, rider-owned history. Playback uses measurement time, never receipt order."""
from datetime import datetime, timedelta, timezone
import math

from .devices import PHONE_DEVICE_BY_PI
from .sessions import session_json


# A Pi fix is used only when the phone has no usable fix this close in time.
PHONE_COVER_SECONDS = 5
MAX_POINT_ID = 2**63 - 1
# The matcher accepts gaps up to 120 seconds after rounding to milliseconds.
# Include the receiver preference window beyond both ends of each match.
MAX_MATCH_GAP = timedelta(seconds=120, milliseconds=1)
PAGE_MARGIN = MAX_MATCH_GAP + timedelta(seconds=PHONE_COVER_SECONDS, milliseconds=1)


def instant(value):
    """Parse a cursor timestamp (ISO 8601 with a zone); ValueError when it is not one."""
    if not isinstance(value, str) or len(value) > 40:
        raise ValueError('Invalid history cursor.')
    result = datetime.fromisoformat(value)
    if result.tzinfo is None or not 2000 <= result.year <= 2200:
        raise ValueError('Invalid history cursor.')
    return result


# A route and the ride list must agree about synthetic data, including when
# the labelled fixes are hidden by phone preference or map matching.
FINISHED_SQL = '''
    SELECT s.*, EXISTS (
        SELECT FROM app.gps_points p
        WHERE p.session_id = s.session_id AND p.user_id = s.user_id
          AND p.details->>'synthetic' = 'true' AND p.received_at <= %(snapshot)s
          AND p.point_id <= %(upper_id)s
    ) AS synthetic
    FROM app.sessions s
    WHERE user_id = %(user)s AND started_at IS NOT NULL AND stopped_at IS NOT NULL'''

SESSION_SQL = FINISHED_SQL + ' AND session_id = %(session)s'

# Finished rides, newest first. Continue after the last ride of the previous page.
SESSIONS_SQL = FINISHED_SQL + '''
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
# where the phone has no usable fix within `cover` seconds of the same
# continuous recording segment. Road-matched points
# replace the measured fixes they were inferred from; fixes no match covers are
# returned as measured. Speed stays the measured one. Both receipt time and
# the last committed point ID are pinned on the first page.
ROUTE_SQL = '''
    WITH fixes AS (
        -- Measured fixes of the ride from the Pi and the phone that are good
        -- enough to draw: a position, a Pi fix quality above 0, a phone
        -- accuracy radius of 25 m or better.
        SELECT point_id, point_time, lat, lon, ground_speed_kmh, device, source_session_id,
               details->>'synthetic' = 'true' AS synthetic,
               (SELECT max(upper(pause)) FROM unnest(%(pauses)s::tstzmultirange) AS pause
                WHERE upper(pause) <= point_time) AS resumed_at
        FROM app.gps_points
        WHERE user_id = %(user)s AND session_id = %(session)s
          AND device IN (%(phone)s, %(pi)s) AND is_raw
          AND point_time IS NOT NULL
          AND COALESCE(point_time, received_at) BETWEEN %(started)s AND %(stopped)s
          AND received_at <= %(snapshot)s AND point_id <= %(upper_id)s
          AND lat IS NOT NULL AND lon IS NOT NULL
          AND (fix_quality IS NULL OR fix_quality > 0)
          AND (horizontal_accuracy_m IS NULL OR horizontal_accuracy_m <= 25)
    ), usable AS (
        -- One sliding window per recording segment. A phone fix on the other
        -- side of a short pause cannot replace a Pi fix in this segment.
        SELECT *, count(*) FILTER (WHERE device = %(phone)s) OVER (
                   PARTITION BY resumed_at ORDER BY point_time
                   RANGE BETWEEN %(cover)s * interval '1 second' PRECEDING
                             AND %(cover)s * interval '1 second' FOLLOWING
               ) AS nearby_phones
        FROM fixes
    ), measured AS (
        -- Every phone fix, plus each Pi fix with no phone fix close to it in time.
        -- Rank distinct times so repeats do not split a matched interval.
        SELECT *, dense_rank() OVER (PARTITION BY resumed_at ORDER BY point_time) AS fix_number
        FROM usable WHERE device = %(phone)s OR nearby_phones = 0
    ), inferred AS MATERIALIZED (
        -- Read this ride's paths once. With several rides the planner can
        -- otherwise repeat a source/time index scan for every pair of fixes.
        SELECT point_id, point_time, lat, lon, device, source_session_id,
               details->>'after_row' AS first_id, details->>'before_row' AS last_id,
               details->>'synthetic' = 'true' AS synthetic
        FROM app.gps_points
        WHERE user_id = %(user)s AND session_id = %(session)s
          AND device IN (%(phone)s, %(pi)s) AND NOT is_raw
          AND point_time IS NOT NULL
          AND COALESCE(point_time, received_at) BETWEEN %(started)s AND %(stopped)s
          AND received_at <= %(snapshot)s AND point_id <= %(upper_id)s
          AND lat IS NOT NULL AND lon IS NOT NULL
    ), matched AS (
        SELECT m.point_id, m.point_time, m.lat, m.lon,
               a.point_id AS after_row, b.point_id AS before_row, a.ground_speed_kmh,
               a.point_time AS first_time, b.point_time AS last_time,
               m.synthetic OR a.synthetic OR b.synthetic AS synthetic
        FROM inferred m
        -- Compare the canonical ID text so an invalid legacy reference is
        -- skipped instead of aborting the query with a bigint cast error.
        JOIN measured a ON a.point_id::text = m.first_id AND a.device = m.device
        JOIN measured b ON b.point_id::text = m.last_id AND b.device = m.device
        WHERE a.source_session_id = m.source_session_id AND b.source_session_id = m.source_session_id
          AND a.point_id < b.point_id
          -- Older matches rounded endpoints to milliseconds.
          AND m.point_time BETWEEN a.point_time - interval '1 ms' AND b.point_time + interval '1 ms'
          -- A later upload or the other receiver may have filled this gap.
          -- Never draw an inferred path over those fixes or across a pause.
          AND b.fix_number = a.fix_number + 1
          AND b.point_time - a.point_time <= %(max_gap)s
          AND a.resumed_at IS NOT DISTINCT FROM b.resumed_at
    ), covered AS (
        -- An old rounded endpoint can fall into a pause or outside the ride.
        -- A surviving interior point does not replace the missing endpoint.
        -- Keep this set uncorrelated so cached plans only scan it once.
        SELECT after_row AS point_id FROM matched
        WHERE point_time IN (first_time, first_time::timestamptz(3))
        UNION ALL
        SELECT before_row FROM matched
        WHERE point_time IN (last_time, last_time::timestamptz(3))
    )
    SELECT * FROM (
        -- Matched points, with the speed of the measured fix they follow.
        SELECT point_id, point_time, lat, lon, ground_speed_kmh, synthetic, true AS matched
        FROM matched
        UNION ALL
        -- Measured fixes that no matched point was inferred from.
        SELECT r.point_id, r.point_time, r.lat, r.lon, r.ground_speed_kmh, r.synthetic, false
        FROM measured r
        WHERE r.point_id NOT IN (SELECT point_id FROM covered)
    ) p
    -- By measurement time, continuing after the last point of the previous page.
    WHERE (point_time, point_id) > (%(after_time)s, %(after_id)s)
      AND point_time <= %(through)s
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
                user=user, snapshot=datetime.now(timezone.utc), upper_id=MAX_POINT_ID,
                after_time=after_time, after_id=after_id, rows=limit + 1)).fetchall()

    @staticmethod
    def summary(row):
        """Use the same precision as points and pauses at both playback edges."""
        return dict(session_json(row), synthetic=row['synthetic'],
                    started_at_ms=row['started_at'].timestamp() * 1000,
                    stopped_at_ms=row['stopped_at'].timestamp() * 1000)

    def route(self, user, session_id, cursor, limit):
        """One page of a finished ride's route, or None when it is not the rider's.

        `cursor` is None for the first page, else (time, point id, snapshot,
        source, last committed point id) from the previous page. Raises
        ValueError for a cursor whose source does not belong to this ride.
        """
        with self.store.connection() as conn:
            snapshot = cursor[2] if cursor else datetime.now(timezone.utc)
            upper_id = cursor[4] if cursor else None
            if upper_id is None:
                # A writer can have set received_at before this snapshot and
                # commit after it. Writers allocate IDs under the rider lock.
                # Capture the last visible ID in this repeatable-read transaction.
                upper_id = conn.execute(
                    """SELECT coalesce(max(point_id), 0) AS last_id FROM app.gps_points
                       WHERE user_id=%s AND session_id=%s AND received_at<=%s""",
                    (user, session_id, snapshot)).fetchone()['last_id']
            session = conn.execute(SESSION_SQL, dict(
                user=user, session=session_id, snapshot=snapshot, upper_id=upper_id)).fetchone()
            if session is None:
                return None
            ride = dict(user=user, session=session_id, pi=session['device'],
                        phone=PHONE_DEVICE_BY_PI[session['device']])
            if cursor:
                after_time, after_id, _, source, _ = cursor
                if source not in ('iphone', session['device']):
                    raise ValueError('Invalid history source.')
            else:
                # First page: fix the receipt cutoff and the source for all pages.
                after_time, after_id = session['started_at'], 0
                has_phone_fix = conn.execute(
                    PHONE_FIX_SQL, dict(ride, snapshot=snapshot)).fetchone()['available']
                # `source` keeps the iOS category: 'iphone' when any phone fix is used.
                source = 'iphone' if has_phone_fix else session['device']
            # At 1 Hz an hour usually fills a page. Use the user/time index
            # and include neighbouring fixes outside the visible time range.
            # A sparse ride or a long pause needs at most one extra query.
            def read(start, point_id, through, count):
                return conn.execute(ROUTE_SQL, dict(
                    ride, started=max(session['started_at'], start - PAGE_MARGIN),
                    stopped=min(session['stopped_at'], through + PAGE_MARGIN),
                    snapshot=snapshot, upper_id=upper_id, cover=PHONE_COVER_SECONDS,
                    max_gap=MAX_MATCH_GAP, pauses=session['pauses'],
                    after_time=start, after_id=point_id, through=through, rows=count)).fetchall()

            end = session['stopped_at']
            through = min(end, after_time + timedelta(hours=1))
            rows = read(after_time, after_id, through, limit + 1)
            if len(rows) <= limit and through < end:
                rows.extend(read(through, MAX_POINT_ID, end, limit + 1 - len(rows)))

        visible = rows[:limit]
        more = len(rows) > limit
        next_value = None
        if more:
            last = visible[-1]
            next_value = [last['point_time'].isoformat(), str(last['point_id']),
                          snapshot.isoformat(), source, str(upper_id)]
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
