-- Read-only checks for journey sessions and always-on samples.
BEGIN TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY;
SET LOCAL statement_timeout='15s';
DO $$ BEGIN
 IF to_regclass('app.rides') IS NOT NULL OR to_regclass('app.sessions_before_unify') IS NOT NULL
 OR to_regclass('app.sessions_unified') IS NOT NULL THEN
  RAISE EXCEPTION 'Retired session storage remains';
 END IF;
 IF EXISTS (SELECT user_id FROM app.sessions WHERE stopped_at IS NULL GROUP BY user_id HAVING count(*)>1) THEN
  RAISE EXCEPTION 'Multiple active rides';
 END IF;
 IF EXISTS (SELECT FROM app.gps_points WHERE user_id IS NULL OR source_session_id IS NULL) THEN
  RAISE EXCEPTION 'Missing source provenance';
 END IF;
 IF EXISTS(SELECT FROM app.gps_points WHERE session_id IS DISTINCT FROM app.session_at(user_id,device,COALESCE(point_time,received_at)))
 OR EXISTS(SELECT FROM app.telemetry WHERE session_id IS DISTINCT FROM app.session_at(user_id,device,COALESCE(sample_time,received_at))) THEN
  RAISE EXCEPTION 'Incorrect ride membership';
 END IF;
 IF EXISTS(SELECT source_session_id FROM app.gps_points GROUP BY source_session_id HAVING count(DISTINCT user_id)>1) THEN
  RAISE EXCEPTION 'Source session ownership conflict';
 END IF;
END $$;
SELECT session_id,user_id,device,started_at,stopped_at FROM app.sessions ORDER BY started_at DESC;
SELECT user_id,count(*) AS gps_points,count(*) FILTER(WHERE session_id IS NULL) AS outside_rides,max(received_at) AS last_received FROM app.gps_points GROUP BY user_id;
SELECT kind,count(*) AS records,count(*) FILTER(WHERE session_id IS NULL) AS outside_rides FROM app.telemetry GROUP BY kind ORDER BY kind;
ROLLBACK;
