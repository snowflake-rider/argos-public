-- One-time Rider 2 hardware replacement. Back up the database first.
-- Stop the old Pi publisher and drain rider2-postgres before applying: ingest
-- assigns the current app.users.userpi when it consumes a queued GPS packet.
-- Deploy the API's pi2305 current-rider mapping in the same maintenance window.
-- Historical sessions, points, phone labels, streams and consumers stay intact.
BEGIN;
SET LOCAL lock_timeout = '5s';
SET LOCAL statement_timeout = '30s';
-- Match ingest's lock order before taking schema locks; an in-flight Rider 1
-- insert must finish its session lookup before the sessions table is locked.
SELECT pg_advisory_xact_lock(8767, 71);
SELECT pg_advisory_xact_lock(8767, 2);

DO $$
BEGIN
 IF NOT EXISTS (SELECT FROM app.users WHERE user_id=1 AND userpi='pi0805')
    OR NOT EXISTS (SELECT FROM app.users WHERE user_id=2 AND userpi IN ('pi2304','pi2305') AND user_active) THEN
  RAISE EXCEPTION 'Unexpected rider assignment; inspect before replacing Rider 2 hardware';
 END IF;
 IF EXISTS (SELECT FROM app.sessions WHERE user_id=2 AND stopped_at IS NULL) THEN
  RAISE EXCEPTION 'Finish Rider 2 active session before replacing its Pi';
 END IF;
END $$;

-- Fresh databases originally used PostgreSQL's default name; the live database
-- uses sessions_unified_device_check. Accept either without touching other checks.
ALTER TABLE app.sessions
 DROP CONSTRAINT IF EXISTS sessions_device_check,
 DROP CONSTRAINT IF EXISTS sessions_unified_device_check;
ALTER TABLE app.sessions ADD CONSTRAINT sessions_unified_device_check
 CHECK (device IN ('pi0805','pi2304','pi2305'));
ALTER TABLE app.gps_points DROP CONSTRAINT gps_points_device_check;
ALTER TABLE app.gps_points ADD CONSTRAINT gps_points_device_check
 CHECK (device IN ('pi0805','pi2304','pi2305','iphone08','iphone23'));

CREATE OR REPLACE FUNCTION app.session_at(owner integer, device_name text, sampled_at timestamptz)
RETURNS text LANGUAGE sql STABLE AS $$
 SELECT session_id FROM app.sessions
 WHERE user_id=owner AND (device=device_name
   OR (device='pi0805' AND device_name='iphone08')
   OR (device IN ('pi2304','pi2305') AND device_name='iphone23')) AND sampled_at >= started_at
   AND sampled_at <= COALESCE(stopped_at, started_at + interval '12 hours')
   AND (paused_at IS NULL OR sampled_at < paused_at)
   AND NOT sampled_at <@ pauses
 ORDER BY started_at DESC,session_id LIMIT 1
$$;

COMMENT ON COLUMN app.gps_points.device IS 'GPS source: pi0805, pi2305, or historical pi2304; paired rider phone iphone08 for pi0805, iphone23 for pi2304/pi2305. Phone labels identify the pairing, not phone hardware.';

UPDATE app.users
 SET userpi='pi2305', tailnet_magicdns='pi2305.example-tailnet.ts.net',
     tailnet_ipv4='100.64.10.3', tailnet_ipv6='fd7a:115c:a1e0::a02'
 WHERE user_id=2;
COMMIT;
