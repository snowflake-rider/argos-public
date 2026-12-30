"""Shared iOS and web ride controls and iPhone GPS uploads.

A ride is one row of app.sessions. The Pis keep collecting whatever the ride
state is. Each change revisits samples whose ride membership may have changed.
"""
from datetime import datetime, timedelta, timezone
from typing import NamedTuple

from psycopg.types.json import Jsonb

from .devices import PHONE_DEVICE_BY_PI


# The state each command leads to.
TARGET_STATUS = {'pause': 'paused', 'resume': 'recording', 'finish': 'finished'}
PHONE_BACKLOG = timedelta(days=7)
PHONE_LEAD = timedelta(minutes=2)


class SessionConflict(ValueError):
    """The command does not fit the ride's current state (HTTP 409)."""


class PhoneReceipt(NamedTuple):
    stored: int
    replayed: bool = False


def phone_times_valid(rows, now):
    return all(-PHONE_BACKLOG <= row[0] - now <= PHONE_LEAD for row in rows)


class PhoneTimeRangeError(ValueError):
    """The batch has no stored receipt and cannot be inserted as submitted."""

    def __init__(self, now):
        super().__init__('Point time out of range.')
        elapsed = now - datetime(1970, 1, 1, tzinfo=timezone.utc)
        ms = timedelta(milliseconds=1)
        # Round the inclusive limits inward at the phone's integer precision.
        self.min_t_ms = -((PHONE_BACKLOG - elapsed) // ms)
        self.max_t_ms = (elapsed + PHONE_LEAD) // ms


def milliseconds(value):
    """A timestamp as UTC Unix milliseconds, or None."""
    if value is None:
        return None
    return round(value.timestamp() * 1000)


def session_json(row):
    """An app.sessions row as the API's session object."""
    if row is None:
        return None
    if row['stopped_at']:
        status = 'finished'
    elif row['paused_at']:
        status = 'paused'
    else:
        status = 'recording'
    return dict(id=row['session_id'], device=row['device'], revision=row['revision'],
                started_at_ms=milliseconds(row['started_at']),
                stopped_at_ms=milliseconds(row['stopped_at']),
                paused_at_ms=milliseconds(row['paused_at']),
                status=status)


class Sessions:
    def __init__(self, store):
        self.store = store

    @staticmethod
    def _lock(conn, user_id):
        """Serialize this rider's ride changes until the transaction ends."""
        conn.execute('SELECT pg_advisory_xact_lock(8767,%s)', (user_id,))

    @staticmethod
    def _relink(conn, ride, since):
        """Only the interval from this transition to the ride limit can change.

        Already stored samples can be ahead of the server clock. Later arrivals
        go through the insert trigger, including late uploads from before a pause.
        """
        for table, time in [('gps_points', 'point_time'), ('telemetry', 'sample_time')]:
            conn.execute(
                f'''UPDATE app.{table}
                    SET session_id=app.session_at(user_id,device,COALESCE({time},received_at))
                    WHERE user_id=%s AND COALESCE({time},received_at)
                          BETWEEN %s AND %s::timestamptz + interval '12 hours'
                      AND session_id IS DISTINCT FROM
                          app.session_at(user_id,device,COALESCE({time},received_at))''',
                (ride['user_id'], since, ride['started_at']))

    def _lock_and_expire(self, conn, user_id):
        """Use one instant for expiry and the command, after any wait for this rider."""
        self._lock(conn, user_id)
        stamp = conn.execute('SELECT clock_timestamp() AS stamp').fetchone()['stamp']
        expired = conn.execute(
            '''UPDATE app.sessions
                SET stopped_at=started_at+interval '12 hours', paused_at=NULL,
                    pauses=CASE WHEN paused_at IS NULL OR paused_at>=started_at+interval '12 hours'
                      THEN pauses ELSE
                      pauses + tstzmultirange(
                        tstzrange(paused_at,started_at+interval '12 hours','[)')) END,
                    revision=revision+1
                WHERE user_id=%s AND stopped_at IS NULL AND started_at <= %s::timestamptz-interval '12 hours'
                RETURNING user_id,started_at,stopped_at''',
            (user_id, stamp)).fetchone()
        if expired:
            # session_at already capped this ride. Closing a pause at the
            # inclusive end can only change membership at that exact instant.
            self._relink(conn, expired, expired['stopped_at'])
        return stamp

    def current(self, rider, session_id=None):
        """Return one owned ride or the rider's latest ride, after applying expiry."""
        user = rider['user_id']
        with self.store.connection(write=True) as conn:
            if session_id is None:
                return session_json(self.latest_locked(conn, user))
            # A second client may have stopped this ride and started another.
            # The recording phone still needs the first ride's exact cutoff.
            self._lock_and_expire(conn, user)
            row = conn.execute(
                'SELECT * FROM app.sessions WHERE user_id=%s AND session_id=%s',
                (user, session_id)).fetchone()
            return session_json(row)

    def latest_locked(self, conn, user):
        """Keep expiry, revision and any incremental trail read in the same transaction."""
        self._lock_and_expire(conn, user)
        return conn.execute(
            'SELECT * FROM app.sessions WHERE user_id=%s ORDER BY started_at DESC, session_id DESC LIMIT 1',
            (user,)).fetchone()

    def active(self, rider, session_id):
        """Read one owned, unfinished ride without expiring or relinking samples.

        Narration checks this before and after synthesis. Each check releases its
        read-only connection immediately; model inference never holds a DB lock.
        """
        with self.store.connection() as conn:
            row = conn.execute(
                """SELECT * FROM app.sessions
                   WHERE user_id=%s AND session_id=%s AND stopped_at IS NULL
                     AND started_at > now()-interval '12 hours' AND started_at <= now()""",
                (rider['user_id'], session_id)).fetchone()
            return session_json(row)

    def change(self, rider, action, **fields):
        return session_json(self.change_row(rider, action, **fields))

    def change_row(self, rider, action, *, request_id=None, session_id=None, revision=None):
        """Apply start, pause, resume or finish.

        Returns the session, or None when the session is not the rider's.
        Raises SessionConflict for a command that no longer fits.
        """
        user = rider['user_id']
        with self.store.connection(write=True) as conn:
            stamp = self._lock_and_expire(conn, user)
            if action == 'start':
                return self._start(conn, user, rider['userpi'], request_id, stamp)
            row = conn.execute(
                '''SELECT *, GREATEST(started_at, paused_at, upper(pauses)) AS last_change
                   FROM app.sessions WHERE user_id=%s AND session_id=%s''',
                (user, session_id)).fetchone()
            if row is None:
                return None
            status = session_json(row)['status']
            target = TARGET_STATUS[action]
            # A lost reply can repeat exactly one transition. Older commands
            # cannot pause/resume a later revision or another phone's action.
            if row['revision'] == revision + 1 and status == target:
                return row
            if row['revision'] == revision and status != 'finished':
                if status == target:
                    return row
                if stamp < row['last_change']:
                    raise SessionConflict('Server clock precedes the last ride change. Try again later.')
                row = self._transition(conn, action, session_id, stamp)
                self._relink(conn, row, stamp)
                return row
        # A stale command must not roll back automatic expiry.
        raise SessionConflict('Session changed. Refresh before trying again.')

    def _start(self, conn, user, device, request_id, stamp):
        """The ride this Start request created earlier, or a new one."""
        row = conn.execute(
            'SELECT * FROM app.sessions WHERE user_id=%s AND start_request_id=%s',
            (user, request_id)).fetchone()
        if row is not None:
            return row
        conflict = conn.execute(
            '''SELECT stopped_at FROM app.sessions
               WHERE user_id=%s AND (stopped_at IS NULL OR stopped_at >= %s) LIMIT 1''',
            (user, stamp)).fetchone()
        if conflict is not None:
            if conflict['stopped_at'] is not None:
                raise SessionConflict('Server clock overlaps a finished ride. Try again later.')
            raise SessionConflict('An unfinished session already exists. Refresh to continue it.')
        row = conn.execute(
            '''INSERT INTO app.sessions(user_id,device,start_request_id,started_at)
               VALUES (%s,%s,%s,%s) RETURNING *''',
            (user, device, request_id, stamp)).fetchone()
        self._relink(conn, row, stamp)
        return row

    @staticmethod
    def _transition(conn, action, session_id, stamp):
        """Write a pause, resume or finish at the instant checked for expiry."""
        if action == 'pause':
            return conn.execute(
                '''UPDATE app.sessions SET paused_at=%s,revision=revision+1
                   WHERE session_id=%s RETURNING *''',
                (stamp, session_id)).fetchone()
        if action == 'resume':
            # The pause that ends now joins the completed pause ranges.
            return conn.execute(
                '''UPDATE app.sessions
                   SET pauses=pauses+tstzmultirange(tstzrange(paused_at,%s,'[)')),
                       paused_at=NULL,revision=revision+1
                   WHERE session_id=%s RETURNING *''',
                (stamp, session_id)).fetchone()
        # Finish, including while paused.
        return conn.execute(
            '''UPDATE app.sessions SET stopped_at=%s,
                   pauses=CASE WHEN paused_at IS NULL THEN pauses ELSE
                     pauses+tstzmultirange(tstzrange(paused_at,%s,'[)')) END,
                   paused_at=NULL,revision=revision+1
               WHERE session_id=%s RETURNING *''',
            (stamp, stamp, session_id)).fetchone()

    @staticmethod
    def _replayed(conn, user, source, key, rows, *, include_old):
        """Look up this explicit request ID under the same lock as the insert.

        The original count and ordinal survive on every point. Retention may
        have removed part of an upload taken outside the ride or during a pause.
        Compare the remaining typed values, independent of JSON field order.
        Ordinary uploads only need eight days of receipts. For an expired
        request check all retained rows before allowing a smaller retry.
        """
        prior = conn.execute(
            """SELECT source_session_id, details->'upload_index' AS i,
                      details->'upload_size' AS n, point_time, lat, lon, altitude_m,
                      ground_speed_kmh, course_deg, horizontal_accuracy_m
               FROM app.gps_points
               WHERE user_id=%s AND is_raw AND details ? 'upload_id'
                 AND details->>'upload_id'=%s
                 AND (%s OR received_at >= now() - interval '8 days')
               LIMIT 201""", (user, key, include_old)).fetchall()
        for point in prior:
            i = point['i']
            values = (point['point_time'], point['lat'], point['lon'], point['altitude_m'],
                      point['ground_speed_kmh'], point['course_deg'], point['horizontal_accuracy_m'])
            if (point['source_session_id'] != source or point['n'] != len(rows)
                    or type(i) is not int or not 0 <= i < len(rows) or values != rows[i]):
                raise SessionConflict('Upload key already used for a different request.')
        return bool(prior)

    def add_phone_points(self, rider, session_id, rows, *, upload_id=None):
        """Append iPhone GPS for one of the rider's own rides, or outside a ride
        when session_id is None, so the other rider still sees this one.

        Returns a receipt, or None when the ride is not the rider's. Only
        explicit retries share a receipt. Equal measurements still append.
        The insert trigger links each point to the ride containing its time.
        """
        user = rider['user_id']
        with self.store.connection(write=True) as conn:
            self._lock(conn, user)
            if session_id is None:
                pi, source = rider['userpi'], 'iphone'
            else:
                ride = conn.execute(
                    'SELECT device FROM app.sessions WHERE user_id=%s AND session_id=%s',
                    (user, session_id)).fetchone()
                if ride is None:
                    return None
                pi, source = ride['device'], 'iphone-' + session_id
            # Use the owned ride's or the rider's assignment, never a caller-supplied device name.
            device = PHONE_DEVICE_BY_PI[pi]
            # The matcher advances by point ID and receipt time. The column's
            # default now() predates any Pi batch we waited for at the rider
            # lock. Stamp this upload once after the lock, as Pi ingest does.
            received = conn.execute('SELECT clock_timestamp() AS received_at').fetchone()['received_at']
            if upload_id:
                eligible = phone_times_valid(rows, received)
                if self._replayed(conn, user, source, upload_id, rows, include_old=not eligible):
                    return PhoneReceipt(len(rows), replayed=True)
                if not eligible:
                    raise PhoneTimeRangeError(received)

            def details(index):
                fields = {'source': 'iphone'}
                if upload_id:
                    fields.update(upload_id=upload_id, upload_index=index, upload_size=len(rows))
                return Jsonb(fields)

            with conn.cursor() as cursor:
                cursor.executemany(
                    """INSERT INTO app.gps_points (source_session_id,user_id,device,is_raw,received_at,point_time,lat,lon,
                           altitude_m,ground_speed_kmh,course_deg,horizontal_accuracy_m,details)
                       VALUES (%s,%s,%s,true,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                    [(source, user, device, received, *row, details(i)) for i, row in enumerate(rows)])
            return PhoneReceipt(len(rows))
