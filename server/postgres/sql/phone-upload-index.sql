-- Existing installations only. The API also works without this lookup index.
-- Run as the database owner. A busy writer should make the build fail fast.
BEGIN;
SET LOCAL lock_timeout = '3s';
CREATE INDEX IF NOT EXISTS gps_points_phone_upload ON app.gps_points(user_id, (details->>'upload_id'))
    WHERE is_raw AND details ? 'upload_id';
COMMIT;
