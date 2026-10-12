"""Bounded, parameterized reads. No ingestion or schema changes here."""
from contextlib import contextmanager

from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool


POINT_COLUMNS = """p.latitude_deg, p.longitude_deg, p.altitude_m, p.speed_kmh,
    p.course_deg, p.utc_year, p.utc_month, p.utc_day, p.utc_hour, p.utc_minute,
    p.utc_second, p.satellites_used, p.fix_quality, p.hdop"""


class Store:
    def __init__(self, conninfo=""):
        self.pool = ConnectionPool(
            conninfo, min_size=1, max_size=4, timeout=5, max_waiting=8,
            kwargs={"connect_timeout": 5, "row_factory": dict_row,
                    "options": "-c default_transaction_read_only=on -c statement_timeout=5000"},
            check=ConnectionPool.check_connection, open=True,
        )

    def close(self):
        self.pool.close()

    @contextmanager
    def connection(self, *, write=False):
        with self.pool.connection() as conn:
            conn.execute("SET TRANSACTION ISOLATION LEVEL " + ("READ COMMITTED, READ WRITE" if write else "REPEATABLE READ, READ ONLY"))
            yield conn

    def health(self):
        with self.connection() as conn:
            # Also check that the expected schema is installed and readable.
            conn.execute("SELECT user_id FROM app.users LIMIT 0")
            conn.execute("SELECT session_id FROM app.sessions LIMIT 0")
            conn.execute("SELECT point_id,is_raw,point_time FROM app.gps_points LIMIT 0")
            conn.execute("SELECT point_index FROM app.location LIMIT 0")
            conn.execute("SELECT recorded_at FROM app.location LIMIT 0")

    def users(self, after, limit):
        with self.connection() as conn:
            return conn.execute(
                "SELECT user_id, username FROM app.users WHERE user_id > %s ORDER BY user_id LIMIT %s",
                (after, limit + 1),
            ).fetchall()

    def rider_for_email(self, email):
        with self.connection() as conn:
            rows = conn.execute(
                """SELECT user_id, userpi FROM app.users
                   WHERE lower(userid) = %s AND user_active IS TRUE LIMIT 2""",
                (email,),
            ).fetchall()
            # Ambiguous identities fail closed; no automatic account registration.
            return rows[0] if len(rows) == 1 else None

    def latest(self, user_id):
        with self.connection() as conn:
            # Preserve the newest measurement across sessions, even for a late
            # upload; a known user without samples is different from no user.
            return conn.execute(
                """SELECT u.user_id, latest.*
                   FROM app.users u
                   LEFT JOIN LATERAL (
                       SELECT p.session_id,p.source_session_id, p.batch_id, p.point_index,
                              p.recorded_at, p.received_at,
                              p.latitude_deg, p.longitude_deg, p.altitude_m,
                              p.speed_kmh, p.course_deg, p.satellites_used,
                              p.fix_quality, p.hdop
                       FROM app.location p
                       WHERE p.user_id = u.user_id
                       ORDER BY COALESCE(p.recorded_at, p.received_at) DESC,
                                p.received_at DESC, p.batch_id DESC, p.point_index DESC
                       LIMIT 1
                   ) latest ON true
                   WHERE u.user_id = %s""",
                (user_id,),
            ).fetchone()

    def environment(self):
        with self.connection() as conn:
            return conn.execute(
                """SELECT device, temperature_c::float8 AS temperature_c, humidity_pct, light_pct,
                          (extract(epoch FROM received_at) * 1000)::bigint AS received_at_ms,
                          extract(epoch FROM clock_timestamp() - received_at)::float8 AS age_seconds
                   FROM app.environment
                   WHERE device='stm32' AND received_at > now() - interval '1 day'
                   ORDER BY received_at DESC LIMIT 1""").fetchone()

    def recent_fixes(self, seconds):
        """Usable raw fixes of every active rider, oldest first, from the Pi or the phone."""
        with self.connection() as conn:
            return conn.execute(
                """SELECT u.user_id, u.username, p.t, p.lat, p.lon, p.speed_kmh
                   FROM app.users u
                   LEFT JOIN LATERAL (
                       SELECT COALESCE(point_time, received_at) AS t, lat, lon,
                              ground_speed_kmh AS speed_kmh
                       FROM app.gps_points
                       WHERE user_id = u.user_id AND is_raw AND lat IS NOT NULL
                         AND COALESCE(point_time, received_at) > now() - %s * interval '1 second'
                         AND (fix_quality IS NULL OR fix_quality > 0)
                         AND (horizontal_accuracy_m IS NULL OR horizontal_accuracy_m <= 25)
                       ORDER BY COALESCE(point_time, received_at) DESC LIMIT 200
                   ) p ON true
                   WHERE u.user_active IS TRUE
                   ORDER BY u.user_id, p.t""",
                (seconds,),
            ).fetchall()

    def sessions(self, user_id, after, limit):
        with self.connection() as conn:
            return conn.execute(
                """SELECT session_id, user_id, device, started_at, stopped_at,
                     (SELECT min(p.received_at) FROM app.gps_points p WHERE p.session_id=app.sessions.session_id) AS first_received_at
                   FROM app.sessions
                   WHERE (%s::integer IS NULL OR user_id = %s)
                     AND (%s::text IS NULL OR session_id COLLATE "C" > %s COLLATE "C")
                   ORDER BY session_id COLLATE "C" LIMIT %s""",
                (user_id, user_id, after, after, limit + 1),
            ).fetchall()

    def points(self, session_id, after, limit):
        with self.connection() as conn:
            if not conn.execute(
                "SELECT 1 FROM app.sessions WHERE session_id = %s", (session_id,)
            ).fetchone():
                return None
            # Ingestion serializes GPS writes before allocating point IDs and holds
            # the lock through commit. IDs therefore commit in order per session.
            return conn.execute(
                """SELECT p.batch_id, p.point_index, p.received_at, """ + POINT_COLUMNS + """
                   FROM app.location p
                   WHERE p.session_id = %s AND p.batch_id >= %s
                     AND (p.batch_id, p.point_index) > (%s, %s)
                   ORDER BY p.batch_id, p.point_index LIMIT %s""",
                (session_id, after[0], after[0], after[1], limit + 1),
            ).fetchall()
