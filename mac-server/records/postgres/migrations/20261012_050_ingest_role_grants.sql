-- The whole argos-ingest process now logs in as argos_matched_ingest ("the ingest
-- role") instead of the superuser, so the role also needs app.telemetry.
-- Prototype setting, as for the API role: full rights on schema app, nothing outside.
-- Run as the database owner (POSTGRES_USER) before deploying the new ingest image.
BEGIN;
GRANT USAGE ON SCHEMA app TO argos_matched_ingest;
GRANT ALL ON ALL TABLES IN SCHEMA app TO argos_matched_ingest;
GRANT ALL ON ALL SEQUENCES IN SCHEMA app TO argos_matched_ingest;
GRANT EXECUTE ON ALL FUNCTIONS IN SCHEMA app TO argos_matched_ingest;
COMMIT;
