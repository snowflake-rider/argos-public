-- Shared by fresh installs and the journey-session migration.
CREATE OR REPLACE FUNCTION app.session_at(owner integer, device_name text, sampled_at timestamptz)
RETURNS text LANGUAGE sql STABLE AS $$
 SELECT session_id FROM app.sessions
 WHERE user_id=owner AND (device=device_name
   OR (device='pi0805' AND device_name='iphone08')
   OR (device='pi2304' AND device_name='iphone23')) AND sampled_at >= started_at
   AND sampled_at <= COALESCE(stopped_at, started_at + interval '12 hours')
   AND (paused_at IS NULL OR sampled_at < paused_at)
   AND NOT sampled_at <@ pauses
 ORDER BY started_at DESC,session_id LIMIT 1
$$;

CREATE OR REPLACE FUNCTION app.assign_sample_session() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE sampled_at timestamptz;
BEGIN
 -- Explicit detection-count inserts may identify a ride directly.
 IF NEW.user_id IS NULL AND NEW.session_id IS NOT NULL THEN
  SELECT user_id,device INTO NEW.user_id,NEW.device
  FROM app.sessions WHERE session_id=NEW.session_id;
 END IF;
 IF NEW.device IS NULL AND NEW.user_id IS NOT NULL THEN
  SELECT userpi INTO NEW.device FROM app.users WHERE user_id=NEW.user_id;
 END IF;
 IF TG_TABLE_NAME='gps_points' OR TG_ARGV[0]='gps' THEN
  sampled_at := COALESCE(NEW.point_time,NEW.received_at);
 ELSE
  sampled_at := COALESCE(NEW.sample_time,NEW.received_at);
 END IF;
 NEW.session_id := app.session_at(NEW.user_id,NEW.device,sampled_at);
 RETURN NEW;
END $$;

CREATE TRIGGER gps_session_link BEFORE INSERT ON app.gps_points
 FOR EACH ROW EXECUTE FUNCTION app.assign_sample_session('gps');
CREATE TRIGGER telemetry_session_link BEFORE INSERT ON app.telemetry
 FOR EACH ROW EXECUTE FUNCTION app.assign_sample_session('telemetry');

COMMENT ON TABLE app.sessions IS 'One iOS ride: Start, Pause, Resume, Finish. PostgreSQL generates session_id; Pi collection continues independently.';
COMMENT ON COLUMN app.gps_points.session_id IS 'User ride containing measurement time (receipt time if unknown); NULL outside a ride. Source process identity is source_session_id.';
COMMENT ON COLUMN app.gps_points.source_session_id IS 'Original Pi collection/process session ID, preserved independently of the user ride.';
COMMENT ON COLUMN app.telemetry.session_id IS 'User ride containing sample_time (received_at if unknown); NULL outside a ride or when ownership is unknown.';
COMMENT ON COLUMN app.telemetry.source_session_id IS 'Collection process identity where known. Original source identifiers also remain in payload.';
