-- Apply only after the task-result consumer has been retired and a backup saved.
BEGIN;
SET LOCAL lock_timeout = '5s';
DELETE FROM app.telemetry WHERE kind='ai' OR subject LIKE '%.ai.%' OR stream LIKE 'ARGOS_AI_%';
DO $$ DECLARE item record; BEGIN
 FOR item IN SELECT conname FROM pg_constraint WHERE conrelid='app.telemetry'::regclass
   AND contype='c' AND pg_get_constraintdef(oid) LIKE '%kind%' LOOP
  EXECUTE format('ALTER TABLE app.telemetry DROP CONSTRAINT %I',item.conname);
 END LOOP;
END $$;
ALTER TABLE app.telemetry ADD CONSTRAINT telemetry_kind_check
 CHECK(kind IN ('detections','uwb','radar','lora','video','other'));
COMMENT ON TABLE app.telemetry IS 'Non-GPS sensor measurements, detection counts and video references. Original payload and bytes are retained.';
COMMENT ON COLUMN app.telemetry.payload IS 'Original sensor/status JSON or video metadata; missing values are unknown.';
COMMIT;
