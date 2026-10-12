-- Back up argos and pause API/ingest writers before applying with their matching release.
-- JetStream and Pi publishers stay running; reuse the existing consumer durables afterward.
BEGIN;
SET LOCAL lock_timeout = '5s';
SET LOCAL statement_timeout = '30s';
LOCK TABLE app.gps_points IN ACCESS EXCLUSIVE MODE;

ALTER TABLE app.gps_points DROP CONSTRAINT gps_points_raw_source_check;

-- Recover the phone's ride assignment, including paused and delayed uploads.
-- Prefer the originally uploaded ride to the rider's present-day Pi assignment.
UPDATE app.gps_points p
SET device = CASE COALESCE(
    (SELECT s.device FROM app.sessions s
     WHERE s.user_id=p.user_id
       AND (p.source_session_id='iphone-'||s.session_id OR p.session_id=s.session_id)
     ORDER BY (p.source_session_id='iphone-'||s.session_id) DESC LIMIT 1),
    (SELECT u.userpi FROM app.users u WHERE u.user_id=p.user_id))
    WHEN 'pi0805' THEN 'iphone08'
    WHEN 'pi2304' THEN 'iphone23'
    ELSE p.device END
WHERE p.device='iphone';

-- An unmappable legacy phone aborts the transaction rather than losing its identity.
ALTER TABLE app.gps_points ADD CONSTRAINT gps_points_device_check
 CHECK (device IN ('pi0805','pi2304','iphone08','iphone23'));
ALTER TABLE app.gps_points ADD CONSTRAINT gps_points_raw_source_check CHECK (
 NOT is_raw
 OR ((device IS NULL OR device NOT IN ('iphone08','iphone23'))
     AND satellites_used IS NOT NULL AND fix_quality IS NOT NULL)
 OR (device IN ('iphone08','iphone23') AND point_time IS NOT NULL
     AND lat IS NOT NULL AND horizontal_accuracy_m IS NOT NULL));

-- Historical collection metadata had no consumer beyond copying it into new rows.
ALTER TABLE app.gps_points DROP COLUMN source_first_received_at RESTRICT;
COMMENT ON COLUMN app.gps_points.device IS 'GPS source: pi0805 or pi2304; paired rider phone iphone08 or iphone23 respectively. Assigned by the authenticated ride, not a hardware identifier.';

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
COMMIT;
