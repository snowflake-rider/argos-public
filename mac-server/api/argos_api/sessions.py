"""Rides controlled by the iOS app: Start, Pause, Resume, Finish, and phone GPS.

A ride is one row of app.sessions. The Pis keep collecting whatever the ride
state is; after every change the rider's samples are re-linked to the ride
that contains their time.
"""
from .devices import PHONE_DEVICE_BY_PI


# The state each command leads to.
TARGET_STATUS = {'pause': 'paused', 'resume': 'recording', 'finish': 'finished'}


class SessionConflict(ValueError):
    """The command does not fit the ride's current state (HTTP 409)."""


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
    def _relink(conn, user_id, start):
        """Point the rider's samples since `start` at the ride that contains their time."""
        for table, time in [('gps_points', 'point_time'), ('telemetry', 'sample_time')]:
            conn.execute(
                f'''UPDATE app.{table}
                    SET session_id=app.session_at(user_id,device,COALESCE({time},received_at))
                    WHERE user_id=%s AND COALESCE({time},received_at)>=%s
                      AND session_id IS DISTINCT FROM
                          app.session_at(user_id,device,COALESCE({time},received_at))''',
                (user_id, start))

    @staticmethod
    def _expire(conn, user_id):
        """Close the rider's unfinished rides that started more than 12 hours ago."""
        rows = conn.execute(
            '''UPDATE app.sessions
                SET stopped_at=started_at+interval '12 hours', paused_at=NULL,
                    pauses=CASE WHEN paused_at IS NULL THEN pauses ELSE
                      pauses + tstzmultirange(
                        tstzrange(paused_at,started_at+interval '12 hours','[)')) END,
                    revision=revision+1
                WHERE user_id=%s AND stopped_at IS NULL AND started_at < now()-interval '12 hours'
                RETURNING started_at''',
            (user_id,)).fetchall()
        if rows:
            Sessions._relink(conn, user_id, min(row['started_at'] for row in rows))

    def current(self, rider):
        """The rider's latest ride, or None. Writes: it first expires a stale ride."""
        user = rider['user_id']
        with self.store.connection(write=True) as conn:
            self._lock(conn, user)
            self._expire(conn, user)
            row = conn.execute(
                'SELECT * FROM app.sessions WHERE user_id=%s ORDER BY started_at DESC LIMIT 1',
                (user,)).fetchone()
            return session_json(row)

    def active(self, rider, session_id):
        """Read one owned, unfinished ride without expiring or relinking samples.

        Narration checks this before and after synthesis. Each check releases its
        read-only connection immediately; model inference never holds a DB lock.
        """
        with self.store.connection() as conn:
            row = conn.execute(
                """SELECT * FROM app.sessions
                   WHERE user_id=%s AND session_id=%s AND stopped_at IS NULL
                     AND started_at >= now()-interval '12 hours'""",
                (rider['user_id'], session_id)).fetchone()
            return session_json(row)

    def change(self, rider, action, *, request_id=None, session_id=None, revision=None):
        """Apply start, pause, resume or finish.

        Returns the session, or None when the session is not the rider's.
        Raises SessionConflict for a command that no longer fits.
        """
        user = rider['user_id']
        with self.store.connection(write=True) as conn:
            self._lock(conn, user)
            self._expire(conn, user)
            if action == 'start':
                row = self._start(conn, user, rider['userpi'], request_id)
            else:
                row = conn.execute(
                    'SELECT * FROM app.sessions WHERE user_id=%s AND session_id=%s',
                    (user, session_id)).fetchone()
                if row is None:
                    return None
                status = session_json(row)['status']
                target = TARGET_STATUS[action]
                # A lost reply can repeat exactly one transition. Older commands
                # cannot pause/resume a later revision or another phone's action.
                if row['revision'] == revision + 1 and status == target:
                    return session_json(row)
                if row['revision'] != revision or status == 'finished':
                    raise SessionConflict('Session changed. Refresh before trying again.')
                if status == target:
                    return session_json(row)
                row = self._transition(conn, action, session_id)
            self._relink(conn, user, row['started_at'])
            return session_json(row)

    @staticmethod
    def _start(conn, user, device, request_id):
        """The ride this Start request created earlier, or a new one."""
        row = conn.execute(
            'SELECT * FROM app.sessions WHERE user_id=%s AND start_request_id=%s',
            (user, request_id)).fetchone()
        if row is not None:
            return row
        unfinished = conn.execute(
            'SELECT 1 FROM app.sessions WHERE user_id=%s AND stopped_at IS NULL',
            (user,)).fetchone()
        if unfinished is not None:
            raise SessionConflict('An unfinished session already exists. Refresh to continue it.')
        return conn.execute(
            '''INSERT INTO app.sessions(user_id,device,start_request_id)
               VALUES (%s,%s,%s) RETURNING *''',
            (user, device, request_id)).fetchone()

    @staticmethod
    def _transition(conn, action, session_id):
        """Write a pause, resume or finish at the database's current time."""
        stamp = conn.execute('SELECT clock_timestamp() AS stamp').fetchone()['stamp']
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

    def add_phone_points(self, rider, session_id, rows):
        """Append iPhone GPS for one of the rider's own rides, or outside a ride
        when session_id is None, so the other rider still sees this one.

        Returns the number of stored rows, or None when the ride is not the rider's.
        Append-only like Pi GPS: an upload repeated after a lost reply is stored again.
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
            with conn.cursor() as cursor:
                cursor.executemany(
                    """INSERT INTO app.gps_points (source_session_id,user_id,device,is_raw,point_time,lat,lon,
                           altitude_m,ground_speed_kmh,course_deg,horizontal_accuracy_m,details)
                       VALUES (%s,%s,%s,true,%s,%s,%s,%s,%s,%s,%s,'{"source":"iphone"}')""",
                    [(source, user, device, *row) for row in rows])
            return len(rows)
