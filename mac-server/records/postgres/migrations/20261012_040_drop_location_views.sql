-- Drop the two compatibility read views. Nothing reads them any more: the API
-- reads app.gps_points directly, and app.rides (Grafana) does not depend on them.
-- Plain DROP, no CASCADE: this fails, and changes nothing, if anything unknown
-- still depends on either view. No table or row is touched.
-- Rollback: 20261012_040_drop_location_views.down.sql
BEGIN;
SET LOCAL lock_timeout='5s';
DROP VIEW app.location;
DROP VIEW app.matched_gps_points;
COMMENT ON SCHEMA app IS 'Argos application storage: users, sessions (user rides), gps_points, telemetry and environment. The rides view lists the GPS points of each ride.';
COMMIT;
