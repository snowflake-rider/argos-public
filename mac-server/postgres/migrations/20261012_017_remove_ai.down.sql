-- Restore the archived rows from the private pre-change backup after this step.
BEGIN;
ALTER TABLE app.telemetry DROP CONSTRAINT telemetry_kind_check;
ALTER TABLE app.telemetry ADD CONSTRAINT telemetry_kind_check
 CHECK(kind IN ('detections','uwb','radar','lora','video','ai','other'));
COMMIT;
