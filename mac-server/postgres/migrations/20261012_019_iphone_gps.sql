-- Accept iPhone GPS in gps_points. Existing rows are unchanged. Back up first.
BEGIN;
SET LOCAL lock_timeout = '5s';
ALTER TABLE app.gps_points ADD COLUMN horizontal_accuracy_m double precision
 CHECK (horizontal_accuracy_m >= 0 AND horizontal_accuracy_m < 'Infinity'::float8);
ALTER TABLE app.gps_points DROP CONSTRAINT gps_points_unified_check1;
-- A Pi raw row reports satellites and fix quality; an iPhone raw row reports a position and its accuracy.
ALTER TABLE app.gps_points ADD CONSTRAINT gps_points_raw_source_check CHECK (
 NOT is_raw
 OR (device IS DISTINCT FROM 'iphone' AND satellites_used IS NOT NULL AND fix_quality IS NOT NULL)
 OR (device = 'iphone' AND point_time IS NOT NULL AND lat IS NOT NULL AND horizontal_accuracy_m IS NOT NULL));
COMMENT ON COLUMN app.gps_points.horizontal_accuracy_m IS 'iPhone Core Location horizontal accuracy radius in metres. NULL for Pi receivers, which report hdop instead; the two are not interchangeable.';
COMMENT ON COLUMN app.gps_points.device IS 'pi0805 or pi2304 for a Pi GPS receiver; iphone for the rider''s phone during a recorded ride.';

-- A ride belongs to the rider; its device names the assigned Pi. Phone points join the rider's ride.
CREATE OR REPLACE FUNCTION app.session_at(owner integer, device_name text, sampled_at timestamptz)
RETURNS text LANGUAGE sql STABLE AS $$
 SELECT session_id FROM app.sessions
 WHERE user_id=owner AND (device=device_name OR device_name='iphone') AND sampled_at >= started_at
   AND sampled_at <= COALESCE(stopped_at, started_at + interval '12 hours')
   AND (paused_at IS NULL OR sampled_at < paused_at)
   AND NOT sampled_at <@ pauses
 ORDER BY started_at DESC,session_id LIMIT 1
$$;

DO $$ BEGIN
 IF EXISTS (SELECT FROM pg_roles WHERE rolname='argos_api_reader') THEN
  GRANT INSERT ON app.gps_points TO argos_api_reader;
  EXECUTE format('GRANT USAGE ON SEQUENCE %s TO argos_api_reader',pg_get_serial_sequence('app.gps_points','point_id'));
 END IF;
END $$;
COMMIT;
