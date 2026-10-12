-- Additive migration; run after setup.sql. Safe to reapply.
BEGIN;
CREATE SCHEMA IF NOT EXISTS gps_ingest;

-- Source IDs are opaque strings; do not cast them to the legacy bigint IDs.
CREATE TABLE IF NOT EXISTS gps_ingest.sessions (
  session_id text PRIMARY KEY CHECK (session_id <> ''),
  user_id integer NOT NULL REFERENCES public.users(user_id),
  first_received_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS gps_ingest.batches (
  batch_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  session_id text NOT NULL REFERENCES gps_ingest.sessions(session_id),
  schema_version bigint NOT NULL CHECK (schema_version = 1),
  payload_sha256 bytea NOT NULL UNIQUE CHECK (octet_length(payload_sha256) = 32),
  payload bytea NOT NULL,
  received_at timestamptz NOT NULL DEFAULT now(),
  point_count integer NOT NULL CHECK (point_count >= 0)
);

CREATE TABLE IF NOT EXISTS gps_ingest.points (
  batch_id bigint NOT NULL REFERENCES gps_ingest.batches(batch_id),
  point_index integer NOT NULL CHECK (point_index >= 0),
  latitude_deg double precision CHECK (latitude_deg BETWEEN -90 AND 90),
  longitude_deg double precision CHECK (longitude_deg BETWEEN -180 AND 180),
  altitude_m double precision,
  speed_kmh double precision,
  course_deg double precision,
  utc_year integer,
  utc_month integer,
  utc_day integer,
  utc_hour integer,
  utc_minute integer,
  utc_second double precision,
  satellites_used integer NOT NULL,
  fix_quality integer NOT NULL,
  hdop double precision,
  location geometry(Point, 4326) GENERATED ALWAYS AS (
    CASE WHEN latitude_deg IS NOT NULL AND longitude_deg IS NOT NULL
      THEN ST_SetSRID(ST_MakePoint(longitude_deg, latitude_deg), 4326)
    END
  ) STORED,
  PRIMARY KEY (batch_id, point_index),
  CHECK ((latitude_deg IS NULL) = (longitude_deg IS NULL)),
  CHECK (num_nonnulls(utc_year, utc_month, utc_day, utc_hour, utc_minute, utc_second) IN (0, 6))
);
CREATE INDEX IF NOT EXISTS gps_batches_session_idx
  ON gps_ingest.batches(session_id, batch_id);
COMMIT;
