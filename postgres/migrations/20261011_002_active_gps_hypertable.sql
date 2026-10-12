-- Replace the empty legacy session/GPS model with the active ingestion model.
-- Convert active GPS storage to a TimescaleDB hypertable; keep PostGIS geometry.
-- Prerequisite: 20261011_001_simplified_views.sql, PostgreSQL 18, TimescaleDB 2.30.
BEGIN;
SET LOCAL lock_timeout = '3s';
SET LOCAL statement_timeout = '60s';

-- Follow the writer's parent-to-child order. These locks also satisfy the
-- referenced-table locking requirement for TimescaleDB migrate_data.
LOCK TABLE public.users, gps_ingest.sessions, gps_ingest.batches
    IN SHARE ROW EXCLUSIVE MODE;
LOCK TABLE gps_ingest.points, public.sessions, public.gps_points, public.telemetry
    IN ACCESS EXCLUSIVE MODE;

DO $guard$
BEGIN
    IF EXISTS (SELECT 1 FROM public.sessions)
       OR EXISTS (SELECT 1 FROM public.gps_points)
       OR EXISTS (SELECT 1 FROM public.telemetry)
    THEN
        RAISE EXCEPTION 'Legacy sessions, GPS, or telemetry contain data; an explicit ID/data migration is required';
    END IF;
END;
$guard$;

-- Retain an exact, transaction-local copy for before/after row comparison.
-- It includes the expected new receipt timestamp from the parent batch.
CREATE TEMP TABLE gps_before_hypertable ON COMMIT DROP AS
SELECT p.*, b.received_at
FROM gps_ingest.points p
JOIN gps_ingest.batches b USING (batch_id);

-- Telemetry is empty: switch its FK to the canonical text session ID.
-- RESTRICT is intentional: unexpected consumers/dependencies abort the change.
DROP VIEW app.telemetry;
ALTER TABLE public.telemetry DROP CONSTRAINT telemetry_session_id_fkey;
ALTER TABLE public.telemetry ALTER COLUMN session_id TYPE text USING session_id::text;
ALTER TABLE public.telemetry ADD CONSTRAINT telemetry_session_id_fkey
    FOREIGN KEY (session_id) REFERENCES gps_ingest.sessions(session_id);

DROP TABLE public.gps_points;
DROP TABLE public.sessions;

-- Receiver UTC is optional, so partition by the real batch receipt timestamp.
ALTER TABLE gps_ingest.points ADD COLUMN received_at timestamptz;
UPDATE gps_ingest.points p SET received_at=b.received_at
FROM gps_ingest.batches b WHERE b.batch_id=p.batch_id;
ALTER TABLE gps_ingest.points ALTER COLUMN received_at SET NOT NULL;
ALTER TABLE gps_ingest.points ALTER COLUMN received_at SET DEFAULT now();
COMMENT ON COLUMN gps_ingest.points.received_at IS
    'Timescale partition time, identical to the parent batch receipt time. The current writer inserts batch and points in one transaction, so their now() defaults match. Other writers must supply the parent batch received_at explicitly.';

-- Every hypertable unique key includes the time dimension. The composite FK
-- fixes each batch to one receipt time, preserving global (batch_id,point_index)
-- identity even though the hypertable primary key also contains received_at.
ALTER TABLE gps_ingest.batches ADD CONSTRAINT batches_batch_id_received_at_key
    UNIQUE (batch_id, received_at);
ALTER TABLE gps_ingest.points DROP CONSTRAINT points_batch_id_fkey;
ALTER TABLE gps_ingest.points DROP CONSTRAINT points_pkey;
ALTER TABLE gps_ingest.points ADD CONSTRAINT points_pkey
    PRIMARY KEY (batch_id, point_index, received_at);
ALTER TABLE gps_ingest.points ADD CONSTRAINT points_batch_received_at_fkey
    FOREIGN KEY (batch_id, received_at)
    REFERENCES gps_ingest.batches(batch_id, received_at);

SELECT create_hypertable(
    'gps_ingest.points', by_range('received_at', INTERVAL '1 day'),
    migrate_data => true
);
CREATE INDEX points_location_gist ON gps_ingest.points USING gist (location);

-- Expose the actual partition column so time filters can prune GPS chunks.
CREATE OR REPLACE VIEW app.gps_points WITH (security_invoker = true) AS
SELECT
    b.session_id,
    CASE
        WHEN p.utc_year BETWEEN 1 AND 9999
         AND p.utc_month BETWEEN 1 AND 12
         AND p.utc_day BETWEEN 1 AND 31
         AND p.utc_hour BETWEEN 0 AND 23
         AND p.utc_minute BETWEEN 0 AND 59
         AND p.utc_second >= 0 AND p.utc_second < 61
         AND pg_input_is_valid(
             lpad(p.utc_year::text, 4, '0') || '-' ||
             lpad(p.utc_month::text, 2, '0') || '-' ||
             lpad(p.utc_day::text, 2, '0'), 'date'
         )
        THEN make_timestamptz(
                 p.utc_year, p.utc_month, p.utc_day,
                 p.utc_hour, p.utc_minute, 0, 'UTC'
             ) + make_interval(secs => p.utc_second)
        ELSE NULL::timestamptz
    END AS recorded_at,
    p.received_at,
    p.latitude_deg,
    p.longitude_deg,
    p.altitude_m,
    p.speed_kmh,
    p.course_deg,
    p.satellites_used,
    p.fix_quality,
    p.hdop,
    p.location,
    p.batch_id,
    p.point_index
FROM gps_ingest.points p
JOIN gps_ingest.batches b
    ON b.batch_id=p.batch_id AND b.received_at=p.received_at;

CREATE VIEW app.telemetry WITH (security_invoker = true) AS
SELECT
    t.record_id,
    t.session_id,
    s.user_id,
    t.sample_time AS recorded_at,
    t.humans,
    t.bikes,
    t.cars
FROM public.telemetry t
JOIN gps_ingest.sessions s ON s.session_id=t.session_id;

COMMENT ON VIEW app.telemetry IS
    'Detection counts in the telemetry hypertable; text session_id references the same sessions as GPS. Row identity is (recorded_at,record_id).';
COMMENT ON COLUMN app.telemetry.session_id IS
    'Canonical text GPS session ID, referencing gps_ingest.sessions and app.sessions.';
COMMENT ON COLUMN app.telemetry.user_id IS 'User associated with the canonical session; references app.users.';
COMMENT ON VIEW app.gps_points IS
    'Live GPS points from the PostGIS-enabled TimescaleDB hypertable. Logical row identity remains (batch_id,point_index); use received_at filters for chunk pruning.';
COMMENT ON COLUMN app.gps_points.received_at IS
    'Batch receipt timestamp and GPS hypertable partition key; separate from optional receiver recorded_at.';
COMMENT ON SCHEMA app IS
    'Simplified views over users, canonical sessions, PostGIS GPS data, and TimescaleDB GPS/telemetry hypertables.';
GRANT SELECT ON app.telemetry TO argos_viewer, grafana_reader;

DO $verify$
BEGIN
    IF (SELECT count(*) FROM gps_before_hypertable)
       <> (SELECT count(*) FROM gps_ingest.points)
       OR EXISTS (
           (SELECT * FROM gps_before_hypertable EXCEPT ALL SELECT * FROM gps_ingest.points)
           UNION ALL
           (SELECT * FROM gps_ingest.points EXCEPT ALL SELECT * FROM gps_before_hypertable)
       )
    THEN
        RAISE EXCEPTION 'GPS row values changed or rows were lost during migration';
    END IF;
    IF (SELECT count(*) FROM app.gps_points)
       <> (SELECT count(*) FROM gps_ingest.points)
    THEN
        RAISE EXCEPTION 'Simplified GPS view lost rows';
    END IF;
    IF EXISTS (
        SELECT 1 FROM gps_ingest.points p
        WHERE p.location IS NOT NULL AND (
            ST_SRID(p.location) <> 4326 OR ST_GeometryType(p.location) <> 'ST_Point'
            OR ST_X(p.location) IS DISTINCT FROM p.longitude_deg
            OR ST_Y(p.location) IS DISTINCT FROM p.latitude_deg
        )
    ) THEN
        RAISE EXCEPTION 'PostGIS coordinate validation failed';
    END IF;
    IF (SELECT count(*) FROM timescaledb_information.hypertables
        WHERE (hypertable_schema,hypertable_name)
              IN (('gps_ingest','points'),('public','telemetry'))) <> 2
       OR to_regclass('public.sessions') IS NOT NULL
       OR to_regclass('public.gps_points') IS NOT NULL
    THEN
        RAISE EXCEPTION 'Hypertable/legacy-table postconditions failed';
    END IF;
END;
$verify$;

SELECT 'GPS rows preserved exactly' AS verification, count(*) AS rows
FROM gps_before_hypertable;
COMMIT;
