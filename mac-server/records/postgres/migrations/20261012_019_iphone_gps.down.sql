-- Fails while iPhone rows exist; export and delete them deliberately first.
BEGIN;
SET LOCAL lock_timeout = '5s';
REVOKE INSERT ON app.gps_points FROM argos_api_reader;
ALTER TABLE app.gps_points DROP CONSTRAINT gps_points_raw_source_check;
ALTER TABLE app.gps_points ADD CONSTRAINT gps_points_unified_check1
 CHECK (NOT is_raw OR (satellites_used IS NOT NULL AND fix_quality IS NOT NULL));
ALTER TABLE app.gps_points DROP COLUMN horizontal_accuracy_m;
CREATE OR REPLACE FUNCTION app.session_at(owner integer, device_name text, sampled_at timestamptz)
RETURNS text LANGUAGE sql STABLE AS $$
 SELECT session_id FROM app.sessions
 WHERE user_id=owner AND device=device_name AND sampled_at >= started_at
   AND sampled_at <= COALESCE(stopped_at, started_at + interval '12 hours')
   AND (paused_at IS NULL OR sampled_at < paused_at)
   AND NOT sampled_at <@ pauses
 ORDER BY started_at DESC,session_id LIMIT 1
$$;
COMMIT;
