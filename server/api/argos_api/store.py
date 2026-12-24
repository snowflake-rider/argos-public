"""The API's PostgreSQL pool and its plain reads.

`Store.connection()` gives a read-only transaction; `connection(write=True)`
gives the write transaction used by sessions.py (rides and phone GPS).
Every query is parameterized and bounded. No schema changes happen here.
"""
from contextlib import contextmanager

from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

from .devices import has_assigned_pi

# A report this far ahead of receipt cannot be live on both clocks.
STALE_AFTER_SECONDS = 10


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
        """One transaction: a read-only snapshot, or read-write when `write` is true."""
        mode = "READ COMMITTED, READ WRITE" if write else "REPEATABLE READ, READ ONLY"
        with self.pool.connection() as conn:
            conn.execute("SET TRANSACTION ISOLATION LEVEL " + mode)
            yield conn

    def health(self):
        """Raise unless the tables the API uses are installed and readable."""
        with self.connection() as conn:
            conn.execute("SELECT user_id FROM app.users LIMIT 0")
            conn.execute("SELECT session_id FROM app.sessions LIMIT 0")
            conn.execute("SELECT point_id, is_raw, point_time FROM app.gps_points LIMIT 0")
            conn.execute("SELECT received_at FROM app.environment LIMIT 0")

    def rider_for_email(self, email):
        """The active rider registered with this email, or None."""
        with self.connection() as conn:
            return self._rider_for_email(conn, email)

    @staticmethod
    def _rider_for_email(conn, email):
        rows = conn.execute(
            """SELECT user_id, userpi FROM app.users
               WHERE lower(userid) = %s AND user_active IS TRUE LIMIT 2""",
            (email,),
        ).fetchall()
        # Ambiguous identities fail closed; no automatic account registration.
        return rows[0] if len(rows) == 1 else None

    def latest(self, user_id, *, pi_email=None):
        """The rider's newest measured GPS point, for GET /v1/gps/latest.

        Returns None for an unknown user and a row of NULLs (besides user_id)
        for a known user without points. Newest means by measurement time, so
        a late upload of an old point does not win. Clock errors of at least
        ten seconds cannot hide a corrected reading. Points outside a ride and
        points from the phone count. The column names are the API's field
        names: batch_id is the point's ID and point_index is always 0. The web
        map requests only the current Pi of an active account, in the same
        snapshot as the assignment check.
        """
        with self.connection() as conn:
            pi = None
            if pi_email is not None:
                rider = self._rider_for_email(conn, pi_email)
                if not has_assigned_pi(rider) or rider['user_id'] != user_id:
                    return None
                pi = rider['userpi']
            return conn.execute(
                """SELECT u.user_id, latest.*
                   FROM app.users u
                   LEFT JOIN LATERAL (
                       WITH reports AS NOT MATERIALIZED (
                           SELECT p.session_id, p.source_session_id,
                                  p.point_id AS batch_id, 0 AS point_index,
                                  p.point_time AS recorded_at, p.received_at,
                                  p.lat AS latitude_deg, p.lon AS longitude_deg, p.altitude_m,
                                  p.ground_speed_kmh AS speed_kmh, p.course_deg,
                                  p.satellites_used, p.fix_quality, p.hdop
                           FROM app.gps_points p
                           WHERE p.user_id = u.user_id AND p.is_raw
                             AND (%(pi)s::text IS NULL OR
                                  (p.device = %(pi)s AND p.details->>'synthetic' IS DISTINCT FROM 'true'))
                       ), plausible AS (
                           SELECT * FROM reports
                           WHERE received_at <= now()
                             AND (recorded_at IS NULL OR recorded_at < received_at + %(ttl)s * interval '1 second')
                           ORDER BY COALESCE(recorded_at, received_at) DESC, received_at DESC, batch_id DESC
                           LIMIT 1
                       )
                       SELECT * FROM plausible
                       UNION ALL
                       -- Preserve a stale diagnostic report when it is all we have.
                       (SELECT * FROM reports WHERE NOT EXISTS (SELECT FROM plausible)
                        ORDER BY COALESCE(recorded_at, received_at) DESC, received_at DESC, batch_id DESC
                        LIMIT 1)
                   ) latest ON true
                   WHERE u.user_id = %(user)s""",
                dict(pi=pi, user=user_id, ttl=STALE_AFTER_SECONDS),
            ).fetchone()

    def environment(self):
        """The newest STM32 room reading of the last day, or None."""
        with self.connection() as conn:
            return conn.execute(
                """SELECT device, temperature_c::float8 AS temperature_c, humidity_pct, light_pct,
                          (extract(epoch FROM received_at) * 1000)::bigint AS received_at_ms,
                          extract(epoch FROM clock_timestamp() - received_at)::float8 AS age_seconds
                   FROM app.environment
                   WHERE device='stm32' AND received_at > now() - interval '1 day' AND received_at <= now()
                   ORDER BY received_at DESC LIMIT 1""").fetchone()

    def recent_fixes(self, seconds):
        """Usable raw fixes of every active rider, oldest first, from the Pi or the phone."""
        with self.connection() as conn:
            return conn.execute(
                """SELECT u.user_id, u.username, p.t, p.lat, p.lon, p.speed_kmh,
                          p.device, p.source_session_id
                   FROM app.users u
                   LEFT JOIN LATERAL (
                       WITH reports AS (
                           SELECT point_time AS t, lat, lon, ground_speed_kmh AS speed_kmh,
                                  received_at, point_id, device, source_session_id, horizontal_accuracy_m,
                                  -- A no-fix report, including one without GPS time,
                                  -- retires older fixes from this receiver only.
                                  count(*) FILTER (WHERE fix_quality <= 0) OVER (
                                      PARTITION BY device ORDER BY COALESCE(point_time,received_at) DESC,
                                      received_at DESC, point_id DESC) AS losses
                           FROM app.gps_points
                           WHERE user_id = u.user_id AND is_raw
                             AND received_at BETWEEN now() - %(window)s * interval '1 second' AND now()
                             AND COALESCE(point_time, received_at)
                                 BETWEEN now() - %(window)s * interval '1 second' AND now()
                             AND (point_time IS NULL OR point_time < received_at + %(ttl)s * interval '1 second')
                             AND details->>'synthetic' IS DISTINCT FROM 'true'
                       )
                       SELECT * FROM reports
                       WHERE losses = 0 AND t IS NOT NULL AND lat IS NOT NULL
                         AND (horizontal_accuracy_m IS NULL OR horizontal_accuracy_m <= 25)
                       ORDER BY t DESC, received_at DESC, point_id DESC
                       LIMIT 200
                   ) p ON true
                   WHERE u.user_active IS TRUE
                   ORDER BY u.user_id, p.t, p.received_at, p.point_id""",
                dict(window=seconds, ttl=STALE_AFTER_SECONDS),
            ).fetchall()
