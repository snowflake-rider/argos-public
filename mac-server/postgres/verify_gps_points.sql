-- Read-only verification of the unified GPS schema; never inserts fixture data.
BEGIN TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY;
DO $$ BEGIN
 IF EXISTS (SELECT FROM information_schema.columns WHERE table_schema='app'
   AND table_name='gps_points' AND column_name='location') THEN
  RAISE EXCEPTION 'Unused GPS geometry column remains';
 END IF;
 IF EXISTS (SELECT FROM information_schema.columns WHERE table_schema='app'
   AND table_name='gps_points' AND column_name='source_first_received_at') THEN
  RAISE EXCEPTION 'Unused collection receipt metadata remains';
 END IF;
 IF EXISTS (SELECT FROM app.gps_points WHERE device='iphone') THEN
  RAISE EXCEPTION 'Phone GPS is missing its paired device name';
 END IF;
 IF to_regclass('app.gps_batches') IS NOT NULL
 OR to_regclass('app.matched_events') IS NOT NULL
 OR to_regclass('app.matched_points') IS NOT NULL
 OR to_regclass('app.gps_points_before_unify') IS NOT NULL THEN
  RAISE EXCEPTION 'Retired physical GPS storage is still present';
 END IF;
 IF EXISTS(SELECT FROM app.gps_points p LEFT JOIN app.sessions s USING(session_id) WHERE p.session_id IS NOT NULL AND s.session_id IS NULL) THEN
  RAISE EXCEPTION 'GPS session relation is broken';
 END IF;
 IF EXISTS(SELECT FROM app.gps_points WHERE NOT is_raw AND
  (point_time IS NULL OR lat IS NULL OR lon IS NULL OR fix_quality IS NOT NULL OR satellites_used IS NOT NULL)) THEN
  RAISE EXCEPTION 'Inferred point provenance or unavailable sensor values changed';
 END IF;
 IF to_regclass('app.location') IS NOT NULL OR to_regclass('app.matched_gps_points') IS NOT NULL THEN
  RAISE EXCEPTION 'Retired compatibility views are still present';
 END IF;
 IF to_regclass('app.rides') IS NULL THEN
  RAISE EXCEPTION 'The rides view is missing';
 END IF;
 IF NOT has_table_privilege('argos_viewer','app.gps_points','SELECT')
 OR has_table_privilege('argos_viewer','app.gps_points','INSERT')
 OR NOT has_table_privilege('argos_matched_ingest','app.gps_points','INSERT') THEN
  RAISE EXCEPTION 'Reader/writer role privileges are incorrect';
 END IF;
END $$;
SELECT is_raw,count(*) AS rows,count(*) FILTER(WHERE lat IS NULL) AS no_coordinates
FROM app.gps_points GROUP BY is_raw;
SELECT p.user_id,max(p.received_at) AS latest_raw_arrival,
 extract(epoch FROM now()-max(p.received_at))::numeric(12,2) AS age_seconds
FROM app.gps_points p WHERE p.is_raw GROUP BY p.user_id;
SELECT hypertable_schema,hypertable_name,column_name FROM timescaledb_information.dimensions WHERE hypertable_schema='app';
ROLLBACK;
