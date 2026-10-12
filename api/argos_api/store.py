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
    def connection(self):
        with self.pool.connection() as conn:
            conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
            yield conn

    def health(self):
        with self.connection() as conn:
            # Also check that the expected schema is installed and readable.
            conn.execute("SELECT user_id FROM public.users LIMIT 0")
            conn.execute("SELECT session_id FROM gps_ingest.sessions LIMIT 0")
            conn.execute("SELECT batch_id FROM gps_ingest.batches LIMIT 0")
            conn.execute("SELECT point_index FROM gps_ingest.points LIMIT 0")
            conn.execute("SELECT recorded_at FROM app.gps_points LIMIT 0")
            conn.execute("SELECT road_code FROM geo.road_addresses LIMIT 0")

    def users(self, after, limit):
        with self.connection() as conn:
            return conn.execute(
                "SELECT user_id, username FROM public.users WHERE user_id > %s ORDER BY user_id LIMIT %s",
                (after, limit + 1),
            ).fetchall()

    def latest(self, user_id):
        with self.connection() as conn:
            # A LEFT JOIN distinguishes an unknown user from a known user who
            # has no points. Measurement time wins over a late historical upload;
            # when that time is unavailable, receipt time orders the sample.
            return conn.execute(
                """SELECT u.user_id, latest.*,
                          geo.lookup_road_address(latest.latitude_deg, latest.longitude_deg) AS address
                   FROM public.users u
                   LEFT JOIN LATERAL (
                       SELECT p.session_id, p.batch_id, p.point_index,
                              p.recorded_at, p.received_at,
                              p.latitude_deg, p.longitude_deg, p.altitude_m,
                              p.speed_kmh, p.course_deg, p.satellites_used,
                              p.fix_quality, p.hdop
                       FROM app.sessions s
                       JOIN app.gps_points p ON p.session_id = s.session_id
                       WHERE s.user_id = u.user_id
                       ORDER BY COALESCE(p.recorded_at, p.received_at) DESC,
                                p.received_at DESC, p.batch_id DESC, p.point_index DESC
                       LIMIT 1
                   ) latest ON true
                   WHERE u.user_id = %s""",
                (user_id,),
            ).fetchone()

    def sessions(self, user_id, after, limit):
        with self.connection() as conn:
            return conn.execute(
                """SELECT session_id, user_id, first_received_at
                   FROM gps_ingest.sessions
                   WHERE (%s::integer IS NULL OR user_id = %s)
                     AND (%s::text IS NULL OR session_id COLLATE "C" > %s COLLATE "C")
                   ORDER BY session_id COLLATE "C" LIMIT %s""",
                (user_id, user_id, after, after, limit + 1),
            ).fetchall()

    def points(self, session_id, after, limit):
        with self.connection() as conn:
            if not conn.execute(
                "SELECT 1 FROM gps_ingest.sessions WHERE session_id = %s", (session_id,)
            ).fetchone():
                return None
            # Ingestion locks the session before allocating a batch ID and holds
            # the lock through commit. IDs therefore commit in order per session.
            return conn.execute(
                """SELECT b.batch_id, p.point_index, b.received_at, """ + POINT_COLUMNS + """
                   FROM gps_ingest.batches b JOIN gps_ingest.points p USING (batch_id)
                   WHERE b.session_id = %s AND b.batch_id >= %s
                     AND (b.batch_id, p.point_index) > (%s, %s)
                   ORDER BY b.batch_id, p.point_index LIMIT %s""",
                (session_id, after[0], after[0], after[1], limit + 1),
            ).fetchall()
