"""iOS-controlled ride boundaries, independent of continuous Pi ingestion."""
PHONE_DEVICE_BY_PI = {'pi0805': 'iphone08', 'pi2304': 'iphone23'}


class SessionConflict(ValueError):
    pass


def session_json(row):
    if row is None:
        return None
    def milliseconds(value):
        return round(value.timestamp()*1000) if value is not None else None
    return dict(id=row['session_id'], device=row['device'], revision=row['revision'],
                started_at_ms=milliseconds(row['started_at']),
                stopped_at_ms=milliseconds(row['stopped_at']),
                paused_at_ms=milliseconds(row['paused_at']),
                status='finished' if row['stopped_at'] else 'paused' if row['paused_at'] else 'recording')


class Sessions:
    def __init__(self, store):
        self.store = store

    @staticmethod
    def _relink(conn, user_id, start):
        for table, time in [('gps_points', 'point_time'), ('telemetry', 'sample_time')]:
            conn.execute(f'''UPDATE app.{table}
                SET session_id=app.session_at(user_id,device,COALESCE({time},received_at))
                WHERE user_id=%s AND COALESCE({time},received_at)>=%s
                  AND session_id IS DISTINCT FROM app.session_at(user_id,device,COALESCE({time},received_at))''',
                (user_id, start))

    @staticmethod
    def _expire(conn, user_id):
        rows = conn.execute('''UPDATE app.sessions
            SET stopped_at=started_at+interval '12 hours', paused_at=NULL,
                pauses=CASE WHEN paused_at IS NULL THEN pauses ELSE
                  pauses + tstzmultirange(tstzrange(paused_at,started_at+interval '12 hours','[)')) END,
                revision=revision+1
            WHERE user_id=%s AND stopped_at IS NULL AND started_at < now()-interval '12 hours'
            RETURNING started_at''', (user_id,)).fetchall()
        if rows:
            Sessions._relink(conn, user_id, min(r['started_at'] for r in rows))

    def current(self, rider):
        with self.store.connection(write=True) as conn:
            conn.execute('SELECT pg_advisory_xact_lock(8767,%s)', (rider['user_id'],))
            self._expire(conn, rider['user_id'])
            row = conn.execute('SELECT * FROM app.sessions WHERE user_id=%s ORDER BY started_at DESC LIMIT 1',
                               (rider['user_id'],)).fetchone()
            return session_json(row)

    def change(self, rider, action, *, request_id=None, session_id=None, revision=None):
        with self.store.connection(write=True) as conn:
            user = rider['user_id']
            conn.execute('SELECT pg_advisory_xact_lock(8767,%s)', (user,))
            self._expire(conn, user)
            if action == 'start':
                row = conn.execute('SELECT * FROM app.sessions WHERE user_id=%s AND start_request_id=%s',
                                   (user, request_id)).fetchone()
                if row is None:
                    row = conn.execute('SELECT * FROM app.sessions WHERE user_id=%s AND stopped_at IS NULL',
                                       (user,)).fetchone()
                    if row is not None:
                        raise SessionConflict('An unfinished session already exists. Refresh to continue it.')
                if row is None:
                    row = conn.execute('''INSERT INTO app.sessions(user_id,device,start_request_id)
                        VALUES (%s,%s,%s) RETURNING *''', (user, rider['userpi'], request_id)).fetchone()
            else:
                row = conn.execute('SELECT * FROM app.sessions WHERE user_id=%s AND session_id=%s',
                                   (user, session_id)).fetchone()
                if row is None:
                    return None
                state = session_json(row)['status']
                target = {'pause':'paused', 'resume':'recording', 'finish':'finished'}[action]
                # A lost reply can repeat exactly one transition. Older commands
                # cannot pause/resume a later revision or another phone's action.
                if row['revision'] == revision+1 and state == target:
                    return session_json(row)
                if row['revision'] != revision or state == 'finished':
                    raise SessionConflict('Session changed. Refresh before trying again.')
                if state == target:
                    return session_json(row)
                stamp = conn.execute('SELECT clock_timestamp() AS stamp').fetchone()['stamp']
                if action == 'pause':
                    row = conn.execute('''UPDATE app.sessions SET paused_at=%s,revision=revision+1
                        WHERE session_id=%s RETURNING *''', (stamp, session_id)).fetchone()
                elif action == 'resume':
                    row = conn.execute('''UPDATE app.sessions
                        SET pauses=pauses+tstzmultirange(tstzrange(paused_at,%s,'[)')),
                            paused_at=NULL,revision=revision+1 WHERE session_id=%s RETURNING *''',
                        (stamp, session_id)).fetchone()
                else:
                    row = conn.execute('''UPDATE app.sessions SET stopped_at=%s,
                        pauses=CASE WHEN paused_at IS NULL THEN pauses ELSE
                          pauses+tstzmultirange(tstzrange(paused_at,%s,'[)')) END,
                        paused_at=NULL,revision=revision+1 WHERE session_id=%s RETURNING *''',
                        (stamp, stamp, session_id)).fetchone()
            self._relink(conn, user, row['started_at'])
            return session_json(row)

    def add_phone_points(self, rider, session_id, rows):
        """Append iPhone GPS for one of the rider's own rides.

        Append-only like Pi GPS: an upload repeated after a lost reply is stored again.
        The insert trigger links each point to the ride containing its time.
        """
        with self.store.connection(write=True) as conn:
            user = rider['user_id']
            conn.execute('SELECT pg_advisory_xact_lock(8767,%s)', (user,))
            ride = conn.execute('SELECT device FROM app.sessions WHERE user_id=%s AND session_id=%s',
                                (user, session_id)).fetchone()
            if ride is None:
                return None
            # Use the owned ride's assignment, never a caller-supplied device name.
            device = PHONE_DEVICE_BY_PI[ride['device']]
            with conn.cursor() as cursor:
                cursor.executemany(
                    """INSERT INTO app.gps_points (source_session_id,user_id,device,is_raw,point_time,lat,lon,
                           altitude_m,ground_speed_kmh,course_deg,horizontal_accuracy_m,details)
                       VALUES (%s,%s,%s,true,%s,%s,%s,%s,%s,%s,%s,'{"source":"iphone"}')""",
                    [('iphone-' + session_id, user, device, *row) for row in rows])
            return len(rows)
