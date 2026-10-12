-- Start/Stop storage is provisioned by postgres/sql/schema.sql.
-- For existing databases follow postgres/sessions-migrate.py; do not recreate rides.
GRANT SELECT,INSERT,UPDATE ON app.sessions TO argos_api_reader;
GRANT SELECT ON app.telemetry TO argos_api_reader;
GRANT UPDATE(session_id) ON app.gps_points,app.telemetry TO argos_api_reader;
