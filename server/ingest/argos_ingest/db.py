"""The PostgreSQL login and advisory locks of the ingest service."""
import psycopg

# Every worker logs in as the ingest role, argos_matched_ingest (not a
# superuser; setup-matched-role.py creates it). An empty connection string makes
# libpq take everything from the environment: PGHOST, PGPORT, PGDATABASE, PGUSER
# and PGPASSWORD (see nats/compose.yaml).
DSN = ""

# Advisory locks are (namespace, number) pairs, released at commit. The API
# takes the same per-user lock (server/api/argos_api/sessions.py), so these
# numbers must not change.
LOCK_NAMESPACE = 8767
LOCK_GPS_INSERTS = 71


def connect(dsn):
    """Open a connection. `with connect(dsn) as conn:` is one transaction."""
    return psycopg.connect(dsn, connect_timeout=5)


def lock_gps_write(conn, user_id):
    """Lock GPS inserts first, then the rider, for both raw and matched points.

    The global lock keeps commits in point_id order for the matcher. The
    rider lock serializes writes with API ride changes and phone uploads.
    """
    conn.execute("SELECT pg_advisory_xact_lock(%s, %s)", (LOCK_NAMESPACE, LOCK_GPS_INSERTS))
    conn.execute("SELECT pg_advisory_xact_lock(%s, %s)", (LOCK_NAMESPACE, user_id))
