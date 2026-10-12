"""Read-only, rider-owned history. Playback uses measurement time, never receipt order."""
from datetime import datetime, timezone
import math

from .sessions import PHONE_DEVICE_BY_PI, session_json


def instant(value):
    if not isinstance(value, str) or len(value) > 40:
        raise ValueError('Invalid history cursor.')
    result = datetime.fromisoformat(value)
    if result.tzinfo is None or not 2000 <= result.year <= 2200:
        raise ValueError('Invalid history cursor.')
    return result


# A Pi fix is used only when the phone has no usable fix this close in time.
PHONE_COVER_SECONDS = 5


class History:
    def __init__(self, store):
        self.store = store

    def sessions(self, user, after, limit):
        with self.store.connection() as conn:
            return conn.execute('''SELECT s.*, EXISTS (
                    SELECT FROM app.gps_points p WHERE p.session_id=s.session_id
                    AND p.user_id=s.user_id AND p.details->>'synthetic'='true'
                ) AS synthetic
                FROM app.sessions s WHERE user_id=%s AND started_at IS NOT NULL AND stopped_at IS NOT NULL
                AND (%s::timestamptz IS NULL OR (started_at,session_id) < (%s,%s))
                ORDER BY started_at DESC,session_id DESC LIMIT %s''',
                (user, after[0] if after else None, after[0] if after else None,
                 after[1] if after else None, limit + 1)).fetchall()

    @staticmethod
    def summary(row):
        return {**session_json(row), 'synthetic': bool(row.get('synthetic', False))}

    def route(self, user, session_id, cursor, limit):
        with self.store.connection() as conn:
            session = conn.execute('''SELECT * FROM app.sessions WHERE user_id=%s AND session_id=%s
                                   AND started_at IS NOT NULL AND stopped_at IS NOT NULL''',
                                   (user, session_id)).fetchone()
            if session is None:
                return None
            phone_device = PHONE_DEVICE_BY_PI[session['device']]
            if cursor:
                after_time, after_id, snapshot, source = cursor
                if source not in ('iphone', session['device']):
                    raise ValueError('Invalid history source.')
            else:
                snapshot = datetime.now(timezone.utc)
                after_time, after_id = session['started_at'], 0
                phone = conn.execute('''SELECT EXISTS (SELECT FROM app.gps_points
                    WHERE user_id=%s AND session_id=%s AND device=%s AND is_raw
                    AND point_time IS NOT NULL AND lat IS NOT NULL AND lon IS NOT NULL
                    AND horizontal_accuracy_m <= 25 AND received_at <= %s) AS available''',
                    (user, session_id, phone_device, snapshot)).fetchone()['available']
                source = 'iphone' if phone else session['device']
            # Both GPS sources are used. The phone is preferred; the Pi fills the
            # times where the phone has no usable fix within PHONE_COVER_SECONDS.
            # `source` keeps the iOS category: 'iphone' when any phone fix is used.
            # Road-matched points replace the measured fixes they were inferred from;
            # fixes no match covers are returned as measured. Speed stays the measured one.
            scope = (user, session_id, phone_device, session['device'],
                     session['started_at'], session['stopped_at'], snapshot, snapshot)
            rows = conn.execute('''WITH usable AS (
                    SELECT point_id,point_time,lat,lon,ground_speed_kmh,device,
                           details->>'synthetic'='true' AS synthetic
                    FROM app.gps_points
                    WHERE user_id=%s AND session_id=%s AND device IN (%s,%s) AND is_raw
                      AND point_time BETWEEN %s AND COALESCE(%s,%s)
                      AND received_at <= %s AND lat IS NOT NULL AND lon IS NOT NULL
                      AND (fix_quality IS NULL OR fix_quality > 0)
                      AND (horizontal_accuracy_m IS NULL OR horizontal_accuracy_m <= 25)
                ), measured AS (
                    SELECT * FROM usable u WHERE u.device=%s OR NOT EXISTS (
                        SELECT FROM usable p WHERE p.device=%s
                        AND p.point_time BETWEEN u.point_time - %s * interval '1 second'
                                             AND u.point_time + %s * interval '1 second')
                ), matched AS (
                    SELECT m.point_id,m.point_time,m.lat,m.lon,(m.details->>'after_row')::bigint AS after_row,
                           (m.details->>'before_row')::bigint AS before_row,
                           m.details->>'synthetic'='true' AS synthetic
                    FROM app.gps_points m
                    WHERE m.user_id=%s AND m.session_id=%s AND m.device IN (%s,%s) AND NOT m.is_raw
                      AND m.point_time BETWEEN %s AND COALESCE(%s,%s)
                      AND m.received_at <= %s AND m.lat IS NOT NULL AND m.lon IS NOT NULL
                      AND EXISTS (SELECT FROM measured r WHERE r.point_id=(m.details->>'after_row')::bigint)
                      AND EXISTS (SELECT FROM measured r WHERE r.point_id=(m.details->>'before_row')::bigint)
                )
                SELECT * FROM (
                    SELECT m.point_id,m.point_time,m.lat,m.lon,s.ground_speed_kmh,
                           m.synthetic OR COALESCE(s.synthetic,false) AS synthetic,true AS matched
                    FROM matched m LEFT JOIN measured s ON s.point_id=m.after_row
                    UNION ALL
                    SELECT r.point_id,r.point_time,r.lat,r.lon,r.ground_speed_kmh,r.synthetic,false
                    FROM measured r WHERE NOT EXISTS (
                        SELECT FROM matched m WHERE r.point_id IN (m.after_row,m.before_row))
                ) p WHERE (point_time,point_id) > (%s,%s)
                ORDER BY point_time,point_id LIMIT %s''',
                (*scope, phone_device, phone_device, PHONE_COVER_SECONDS, PHONE_COVER_SECONDS,
                 *scope, after_time, after_id, limit + 1)).fetchall()
            visible = rows[:limit]
            points = []
            for row in visible:
                speed = row['ground_speed_kmh']
                points.append(dict(id=str(row['point_id']), time_ms=row['point_time'].timestamp()*1000,
                                   lat=row['lat'], lon=row['lon'],
                                   speed_kmh=speed if speed is not None and math.isfinite(speed) and speed >= 0 else None,
                                   synthetic=bool(row['synthetic']), matched=bool(row['matched'])))
            pauses = [[r.lower.timestamp()*1000, r.upper.timestamp()*1000]
                      for r in session['pauses'] if r.lower is not None and r.upper is not None]
            if session['paused_at'] is not None:
                pauses.append([session['paused_at'].timestamp()*1000, snapshot.timestamp()*1000])
            next_value = ([visible[-1]['point_time'].isoformat(), str(visible[-1]['point_id']),
                           snapshot.isoformat(), source] if len(rows) > limit else None)
            return dict(session=self.summary(session), source=source, pauses=pauses,
                        snapshot_at_ms=snapshot.timestamp()*1000, points=points,
                        next_value=next_value, more=len(rows) > limit)
