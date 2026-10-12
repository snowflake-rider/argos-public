BEGIN;
SET LOCAL lock_timeout = '5s';
ALTER TABLE app.sessions
 ALTER COLUMN session_id SET DEFAULT gen_random_uuid()::text,
 ADD COLUMN start_request_id uuid,
 ADD COLUMN paused_at timestamptz,
 ADD COLUMN pauses tstzmultirange NOT NULL DEFAULT '{}',
 ADD COLUMN revision integer NOT NULL DEFAULT 0 CHECK(revision>=0),
 ADD CONSTRAINT sessions_pause_time CHECK(paused_at IS NULL OR
   (paused_at>=started_at AND stopped_at IS NULL));
CREATE UNIQUE INDEX sessions_start_request ON app.sessions(user_id,start_request_id);
CREATE OR REPLACE FUNCTION app.session_at(owner integer, device_name text, sampled_at timestamptz)
RETURNS text LANGUAGE sql STABLE AS $$
 SELECT session_id FROM app.sessions
 WHERE user_id=owner AND device=device_name AND sampled_at >= started_at
   AND sampled_at <= COALESCE(stopped_at, started_at + interval '12 hours')
   AND (paused_at IS NULL OR sampled_at < paused_at)
   AND NOT sampled_at <@ pauses
 ORDER BY started_at DESC,session_id LIMIT 1
$$;
COMMENT ON TABLE app.sessions IS 'One iOS ride: Start, Pause, Resume, Finish. PostgreSQL generates session_id; Pi collection continues independently.';
COMMENT ON COLUMN app.sessions.start_request_id IS 'iOS retry key; not the session ID. Unique per user to prevent duplicate Start after a lost response.';
COMMENT ON COLUMN app.sessions.pauses IS 'Completed pause intervals excluded from sample membership; current pause begins at paused_at.';
COMMIT;
