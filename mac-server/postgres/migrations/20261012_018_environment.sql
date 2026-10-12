-- STM32 room temperature, humidity and light. Additive: no existing object changes.
BEGIN;
SET LOCAL lock_timeout = '5s';
CREATE TABLE app.environment (
    received_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    device text NOT NULL,
    temperature_c numeric(4,1) NOT NULL CHECK (temperature_c BETWEEN -40 AND 80),
    humidity_pct smallint NOT NULL CHECK (humidity_pct BETWEEN 0 AND 100),
    light_pct smallint CHECK (light_pct BETWEEN 0 AND 100),
    PRIMARY KEY (device, received_at)
);
SELECT public.create_hypertable('app.environment', public.by_range('received_at', INTERVAL '7 days'));
COMMENT ON TABLE app.environment IS 'Fixed-device room readings (STM32 DHT11 and CDS light sensor). Not tied to a rider or ride session.';
COMMENT ON COLUMN app.environment.received_at IS 'Mac receipt time; the board has no clock. Readings are at most a few seconds older.';
COMMENT ON COLUMN app.environment.light_pct IS 'Relative CDS brightness, 0 dark to 100 bright; not lux. NULL when the ADC read failed.';
DO $$ DECLARE reader text; BEGIN
 FOREACH reader IN ARRAY ARRAY['argos_viewer','grafana_reader','argos_api_reader'] LOOP
  IF EXISTS (SELECT FROM pg_roles WHERE rolname=reader) THEN
   EXECUTE format('GRANT SELECT ON app.environment TO %I',reader);
  END IF;
 END LOOP;
 IF EXISTS (SELECT FROM pg_roles WHERE rolname='argos_environment_writer') THEN
  GRANT USAGE ON SCHEMA app TO argos_environment_writer;
  GRANT INSERT ON app.environment TO argos_environment_writer;
 END IF;
END $$;
COMMIT;
