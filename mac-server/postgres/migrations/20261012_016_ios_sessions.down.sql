-- Save a current backup before rollback. Pause metadata must be retained there.
BEGIN;
CREATE OR REPLACE FUNCTION app.session_at(owner integer, device_name text, sampled_at timestamptz)
RETURNS text LANGUAGE sql STABLE AS $$
 SELECT session_id FROM app.sessions
 WHERE user_id=owner AND device=device_name AND sampled_at >= started_at
   AND sampled_at <= COALESCE(stopped_at, started_at + interval '12 hours')
 ORDER BY started_at DESC,session_id LIMIT 1
$$;
ALTER TABLE app.sessions ALTER COLUMN session_id DROP DEFAULT,
 DROP COLUMN start_request_id, DROP COLUMN paused_at, DROP COLUMN pauses, DROP COLUMN revision;
UPDATE app.gps_points SET session_id=app.session_at(user_id,device,COALESCE(point_time,received_at));
UPDATE app.telemetry SET session_id=app.session_at(user_id,device,COALESCE(sample_time,received_at));
COMMIT;
