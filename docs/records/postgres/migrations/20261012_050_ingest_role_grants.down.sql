-- Restores the grants argos_matched_ingest had on 2026-10-12 before migration 050:
-- USAGE on schema app, SELECT on app.users and app.sessions, SELECT and INSERT on
-- app.gps_points, USAGE on its point_id sequence. Functions stay executable through
-- PUBLIC, as before. Deploy the previous ingest image first: the current one
-- writes app.telemetry as this role.
BEGIN;
REVOKE ALL ON ALL TABLES IN SCHEMA app FROM argos_matched_ingest;
REVOKE ALL ON ALL SEQUENCES IN SCHEMA app FROM argos_matched_ingest;
REVOKE EXECUTE ON ALL FUNCTIONS IN SCHEMA app FROM argos_matched_ingest;
GRANT USAGE ON SCHEMA app TO argos_matched_ingest;
GRANT SELECT ON app.users, app.sessions TO argos_matched_ingest;
GRANT SELECT, INSERT ON app.gps_points TO argos_matched_ingest;
DO $$ BEGIN EXECUTE format('GRANT USAGE ON SEQUENCE %s TO argos_matched_ingest', pg_get_serial_sequence('app.gps_points','point_id')); END $$;
COMMIT;
