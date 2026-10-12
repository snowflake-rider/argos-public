-- Recreate the two compatibility read views exactly as they were before
-- 20261012_040_drop_location_views.sql: same definitions, options, owner (the
-- role running this file, as before) and SELECT grants. Neither had a comment.
BEGIN;
SET LOCAL lock_timeout='5s';
CREATE VIEW app.location WITH (security_invoker=true) AS
SELECT point_time AS recorded_at, received_at, lat AS latitude_deg, lon AS longitude_deg,
       ground_speed_kmh AS speed_kmh, altitude_m, course_deg, satellites_used, fix_quality, hdop,
       session_id, COALESCE((details->>'legacy_batch_id')::bigint,point_id) AS batch_id,
       COALESCE((details->>'legacy_point_index')::integer,0) AS point_index,
       (details->'utc'->>0)::integer AS utc_year, (details->'utc'->>1)::integer AS utc_month,
       (details->'utc'->>2)::integer AS utc_day, (details->'utc'->>3)::integer AS utc_hour,
       (details->'utc'->>4)::integer AS utc_minute, (details->'utc'->>5)::double precision AS utc_second,
       point_id,user_id,device,source_session_id
FROM app.gps_points WHERE is_raw;
CREATE VIEW app.matched_gps_points WITH (security_invoker=true) AS
SELECT p.user_id, COALESCE(p.details->>'source_session',p.source_session_id) AS source_session,
       p.details->>'event_id' AS event_id, (p.details->>'point_index')::integer AS point_index,
       (p.details->>'ts_ms')::bigint AS ts_ms, p.point_time AS recorded_at, p.received_at,
       p.lat AS latitude_deg, p.lon AS longitude_deg,
       (p.details->>'after_row')::bigint AS after_row, (p.details->>'before_row')::bigint AS before_row,
       true AS inferred, true AS timestamps_inferred,
       p.details->>'timestamp_method' AS timestamp_method,
       (p.details->>'synthetic')::boolean AS synthetic,
       (p.details->>'confidence')::double precision AS confidence,p.point_id,p.session_id
FROM app.gps_points p WHERE NOT p.is_raw;
DO $$ DECLARE reader text; BEGIN
 FOREACH reader IN ARRAY ARRAY['grafana_reader','argos_viewer','argos_api_reader'] LOOP
  IF EXISTS (SELECT FROM pg_roles WHERE rolname=reader) THEN
   EXECUTE format('GRANT SELECT ON app.location,app.matched_gps_points TO %I',reader);
  END IF;
 END LOOP;
END $$;
COMMENT ON SCHEMA app IS 'Argos application storage: users, sessions (user rides), gps_points and telemetry. location and matched_gps_points are compatibility views; rides lists the GPS points of each ride.';
COMMIT;
