"""Append every received GPS point; acknowledge only after the whole message commits."""
from datetime import datetime, timedelta, timezone
import psycopg
from psycopg.types.json import Jsonb
from .decoder import decode, point_values


class UnknownUser(ValueError):
    pass


class SessionConflict(ValueError):
    pass


def ingest(dsn: str, payload: bytes) -> dict:
    batch = decode(payload)
    with psycopg.connect(dsn, connect_timeout=5) as conn:
        conn.execute("SET LOCAL statement_timeout = '10s'")
        # Keep insertion cursors ordered; Start/Stop uses the same per-user lock.
        conn.execute("SELECT pg_advisory_xact_lock(8767,71)")
        conn.execute("SELECT pg_advisory_xact_lock(8767,%s)", (batch.user_id,))
        user = conn.execute("SELECT userpi FROM app.users WHERE user_id=%s", (batch.user_id,)).fetchone()
        if user is None:
            raise UnknownUser("user_id is not registered")
        source = conn.execute("""SELECT user_id FROM app.gps_points
            WHERE source_session_id=%s ORDER BY point_id LIMIT 1""", (batch.session_id,)).fetchone()
        if source and source[0] != batch.user_id:
            raise SessionConflict("source_session_id already belongs to another user")
        received = conn.execute("SELECT clock_timestamp()").fetchone()[0]
        rows = []
        for point in batch.points:
            lat,lon,altitude,speed,course,*rest = point_values(point)
            utc,satellites,fix,hdop = rest[:6],rest[6],rest[7],rest[8]
            stamp = (datetime(*utc[:5],tzinfo=timezone.utc)+timedelta(seconds=utc[5])
                     if utc[0] is not None else None)
            rows.append((batch.user_id,user[0],batch.session_id,stamp,received,lat,lon,altitude,speed,course,satellites,fix,hdop,Jsonb({'utc':utc})))
        with conn.cursor() as cur:
            cur.executemany("""INSERT INTO app.gps_points
                (user_id,device,source_session_id,point_time,received_at,is_raw,lat,lon,altitude_m,ground_speed_kmh,course_deg,satellites_used,fix_quality,hdop,details)
                VALUES (%s,%s,%s,%s,%s,true,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",rows)
    return {"session_id":batch.session_id,"point_count":len(rows)}
