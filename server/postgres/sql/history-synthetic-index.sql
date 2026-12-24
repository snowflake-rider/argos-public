-- Existing installations only. Run as the owner during a quiet period.
-- Keep the predicate in sync with the History lookup in argos_api/history.py.
BEGIN;
SET LOCAL lock_timeout = '3s';
CREATE INDEX IF NOT EXISTS gps_points_synthetic_session ON app.gps_points(session_id)
    WHERE details->>'synthetic' = 'true';
COMMIT;
