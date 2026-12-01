-- Read-only checks of app.telemetry. Nothing writes the table since 2026-10-12;
-- these confirm it is still in the shape the schema describes.
BEGIN READ ONLY;
SET LOCAL statement_timeout='15s';
DO $$ BEGIN
 IF to_regclass('app.events') IS NOT NULL
 OR to_regclass('app.telemetry_before_unify') IS NOT NULL
 OR to_regclass('app.telemetry_unified') IS NOT NULL THEN
  RAISE EXCEPTION 'Retired telemetry/event storage still exists';
 END IF;
 IF NOT has_table_privilege('argos_viewer','app.telemetry','SELECT') THEN
  RAISE EXCEPTION 'Viewer cannot read telemetry';
 END IF;
 IF EXISTS (SELECT 1 FROM app.telemetry t LEFT JOIN app.sessions s USING(session_id)
    WHERE t.session_id IS NOT NULL AND s.session_id IS NULL) THEN
  RAISE EXCEPTION 'Missing canonical session';
 END IF;
 IF NOT EXISTS (SELECT 1 FROM timescaledb_information.hypertables
    WHERE hypertable_schema='app' AND hypertable_name='telemetry'
    AND primary_dimension='received_at') THEN
  RAISE EXCEPTION 'Telemetry hypertable partition differs';
 END IF;
END $$;
SELECT kind,count(*) AS records,count(*) FILTER (WHERE error IS NOT NULL) AS errors,
       max(received_at) AS latest_receipt FROM app.telemetry GROUP BY kind ORDER BY kind;
SELECT device,kind,max(received_at) AS latest_receipt,
       now()-max(received_at) AS receipt_age FROM app.telemetry
WHERE device IS NOT NULL GROUP BY device,kind ORDER BY device,kind;
SELECT tablename FROM pg_tables WHERE schemaname='app' ORDER BY tablename;
ROLLBACK;
