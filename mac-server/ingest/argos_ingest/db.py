"""PostgreSQL logins and advisory locks of the ingest service."""
import os

import psycopg
from psycopg.conninfo import make_conninfo

# The map matcher logs in as the restricted role argos_matched_ingest. An empty
# connection string makes libpq take everything from the environment: PGHOST,
# PGPORT, PGDATABASE, PGUSER and PGPASSWORD (see nats/compose.yaml).
MATCHER_DSN = ""

# Advisory locks are (namespace, number) pairs, released at commit. The API
# takes the same per-user lock (mac-server/api/argos_api/sessions.py), so these
# numbers must not change.
LOCK_NAMESPACE = 8767
LOCK_GPS_INSERTS = 71
LOCK_TELEMETRY_INSERTS = 72


def writer_dsn():
    """Login of the GPS and clip-event consumers: the database owner.

    The user and password come from postgres.env (POSTGRES_USER and
    POSTGRES_PASSWORD), because PGUSER and PGPASSWORD belong to the matcher.
    libpq still takes the host and port from PGHOST and PGPORT.
    """
    return make_conninfo(
        dbname=os.environ.get("PGDATABASE", "argos"),
        user=os.environ["POSTGRES_USER"],
        password=os.environ["POSTGRES_PASSWORD"],
    )


def connect(dsn):
    """Open a connection. `with connect(dsn) as conn:` is one transaction."""
    return psycopg.connect(dsn, connect_timeout=5)


def lock_gps_inserts(conn):
    """Let one transaction of this service insert GPS points at a time.

    Raw batches and matched points then commit in point_id order, which the
    matcher relies on when it reads new raw rows by ascending point_id.
    """
    conn.execute("SELECT pg_advisory_xact_lock(%s, %s)", (LOCK_NAMESPACE, LOCK_GPS_INSERTS))


def lock_telemetry_inserts(conn):
    """Let one transaction insert a clip event at a time.

    The check for an already stored delivery and the insert then cannot
    interleave with another delivery of the same message.
    """
    conn.execute("SELECT pg_advisory_xact_lock(%s, %s)", (LOCK_NAMESPACE, LOCK_TELEMETRY_INSERTS))


def lock_user(conn, user_id):
    """Take the per-user lock the API takes for Start, Pause, Stop and phone uploads.

    A ride cannot start or stop while this user's rows are being inserted and
    linked to the ride that contains their time.
    """
    conn.execute("SELECT pg_advisory_xact_lock(%s, %s)", (LOCK_NAMESPACE, user_id))
