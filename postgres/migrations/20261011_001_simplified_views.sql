-- Add the app read interface without moving or rewriting source data.
-- PostgreSQL 18; run once against the existing Argos database.
BEGIN;
SET TRANSACTION ISOLATION LEVEL REPEATABLE READ;
SET LOCAL lock_timeout = '3s';
SET LOCAL statement_timeout = '30s';

CREATE SCHEMA app;
COMMENT ON SCHEMA app IS
    'Simplified application views. Source tables and ingestion remain in their existing schemas.';

CREATE VIEW app.users WITH (security_invoker = true) AS
SELECT
    user_id,
    username,
    userid AS email,
    userpi AS pi_hostname,
    tailnet_magicdns,
    tailnet_ipv4,
    tailnet_ipv6,
    user_created AS created_at,
    user_active AS is_active
FROM public.users;

COMMENT ON VIEW app.users IS 'Registered users with readable field names; one row per user_id.';
COMMENT ON COLUMN app.users.email IS 'Email identifier, formerly public.users.userid.';

CREATE VIEW app.sessions WITH (security_invoker = true) AS
SELECT session_id, user_id, first_received_at
FROM gps_ingest.sessions;

COMMENT ON VIEW app.sessions IS
    'GPS ingestion sessions; text session_id is preserved and user_id references app.users.';
COMMENT ON COLUMN app.sessions.first_received_at IS
    'Server time of first receipt; this is not an inferred recording start time.';

CREATE VIEW app.gps_points WITH (security_invoker = true) AS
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
             lpad(p.utc_day::text, 2, '0'),
             'date'
         )
        THEN make_timestamptz(
                 p.utc_year, p.utc_month, p.utc_day,
                 p.utc_hour, p.utc_minute, 0, 'UTC'
             ) + make_interval(secs => p.utc_second)
        ELSE NULL::timestamptz
    END AS recorded_at,
    b.received_at,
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
FROM gps_ingest.points AS p
JOIN gps_ingest.batches AS b ON b.batch_id = p.batch_id;

COMMENT ON VIEW app.gps_points IS
    'One row per ingested GPS point, identified by (batch_id, point_index); session_id references app.sessions.';
COMMENT ON COLUMN app.gps_points.recorded_at IS
    'Receiver UTC time at PostgreSQL microsecond precision; NULL for missing or invalid time. Leap seconds normalize into the next minute. Exact source components remain in gps_ingest.points.';
COMMENT ON COLUMN app.gps_points.received_at IS
    'Server receipt time of the batch; never substituted for a missing recorded_at.';
COMMENT ON COLUMN app.gps_points.location IS
    'Existing generated PostGIS point in SRID 4326; a missing fix stays NULL.';
COMMENT ON COLUMN app.gps_points.batch_id IS
    'Together with point_index, preserves source identity and API cursor ordering.';

CREATE VIEW app.telemetry WITH (security_invoker = true) AS
SELECT
    t.record_id,
    t.session_id AS legacy_session_id,
    s.user_id,
    t.sample_time AS recorded_at,
    t.humans,
    t.bikes,
    t.cars
FROM public.telemetry AS t
JOIN public.sessions AS s ON s.session_id = t.session_id;

COMMENT ON VIEW app.telemetry IS
    'Detection counts from public.telemetry, identified by (recorded_at, record_id). Legacy session IDs are not mapped to GPS session IDs.';
COMMENT ON COLUMN app.telemetry.legacy_session_id IS
    'Numeric public.sessions.session_id. Do not join this to app.sessions.session_id: no mapping exists yet.';
COMMENT ON COLUMN app.telemetry.user_id IS
    'User associated with the legacy session; references app.users.user_id.';

-- Use existing reader roles and preserve all underlying table/column grants.
-- security_invoker prevents these views from bypassing source permissions/RLS.
GRANT USAGE ON SCHEMA app TO argos_viewer, grafana_reader, argos_api_reader;
GRANT SELECT ON app.users, app.sessions, app.gps_points, app.telemetry
    TO argos_viewer, grafana_reader;
GRANT SELECT ON app.users, app.sessions, app.gps_points TO argos_api_reader;

COMMIT;
