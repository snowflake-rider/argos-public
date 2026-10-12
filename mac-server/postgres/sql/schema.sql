-- Current schema for a NEW empty Argos database. Existing DBs use numbered migrations.
CREATE EXTENSION IF NOT EXISTS timescaledb;
CREATE EXTENSION IF NOT EXISTS postgis;

SET statement_timeout = 0;
SET lock_timeout = 0;
SET idle_in_transaction_session_timeout = 0;
SET transaction_timeout = 0;
SET client_encoding = 'UTF8';
SET standard_conforming_strings = on;
SELECT pg_catalog.set_config('search_path', '', false);
SET check_function_bodies = false;
SET xmloption = content;
SET client_min_messages = warning;
SET row_security = off;

CREATE SCHEMA app;

COMMENT ON SCHEMA app IS 'Argos application storage: users, sessions (user rides), gps_points and telemetry. location and matched_gps_points are compatibility views; rides lists the GPS points of each ride.';

SET default_tablespace = '';

SET default_table_access_method = heap;

CREATE TABLE app.sessions (
    session_id text PRIMARY KEY DEFAULT gen_random_uuid()::text CHECK(session_id<>''),
    user_id integer NOT NULL,
    device text NOT NULL CHECK(device IN ('pi0805','pi2304')),
    started_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    stopped_at timestamptz CHECK(stopped_at>=started_at),
    start_request_id uuid,
    paused_at timestamptz,
    pauses tstzmultirange NOT NULL DEFAULT '{}',
    revision integer NOT NULL DEFAULT 0 CHECK(revision>=0),
    CHECK(paused_at IS NULL OR (paused_at>=started_at AND stopped_at IS NULL)),
    UNIQUE(user_id,start_request_id)
);

CREATE TABLE app.users (
    user_id integer NOT NULL,
    username text NOT NULL,
    userid text,
    userpi text,
    tailnet_magicdns text,
    tailnet_ipv4 inet,
    tailnet_ipv6 inet,
    user_created timestamp with time zone DEFAULT CURRENT_TIMESTAMP NOT NULL,
    user_active boolean DEFAULT true NOT NULL,
    CONSTRAINT users_tailnet_ipv4_check CHECK ((family(tailnet_ipv4) = 4)),
    CONSTRAINT users_tailnet_ipv6_check CHECK ((family(tailnet_ipv6) = 6)),
    CONSTRAINT users_user_id_check CHECK ((user_id > 0)),
    CONSTRAINT users_username_check CHECK ((btrim(username) <> ''::text))
);

COMMENT ON COLUMN app.users.userid IS 'Email identifier; user_id remains the internal numeric key.';

COMMENT ON COLUMN app.users.userpi IS 'Assigned Raspberry Pi hostname.';

COMMENT ON COLUMN app.users.user_created IS 'Registration timestamp with timezone; display in the client timezone.';


ALTER TABLE ONLY app.users
    ADD CONSTRAINT users_pkey PRIMARY KEY (user_id);


CREATE UNIQUE INDEX one_active_session ON app.sessions USING btree (user_id) WHERE (stopped_at IS NULL);


CREATE UNIQUE INDEX users_userid_unique ON app.users USING btree (userid);

CREATE INDEX sessions_user_time ON app.sessions USING btree (user_id, started_at DESC);

ALTER TABLE ONLY app.sessions
    ADD CONSTRAINT sessions_user_id_fkey FOREIGN KEY (user_id) REFERENCES app.users(user_id);


INSERT INTO app.users(user_id,username) VALUES (1,'rider1'),(2,'rider2') ON CONFLICT DO NOTHING;

CREATE TABLE app.gps_points (
    point_id bigint GENERATED ALWAYS AS IDENTITY,
    session_id text REFERENCES app.sessions(session_id),
    source_session_id text NOT NULL,
    user_id integer NOT NULL REFERENCES app.users(user_id),
    device text CONSTRAINT gps_points_device_check CHECK (device IN ('pi0805','pi2304','iphone08','iphone23')),
    point_time timestamptz,
    received_at timestamptz NOT NULL DEFAULT now(),
    is_raw boolean NOT NULL,
    lat double precision,
    lon double precision,
    altitude_m double precision,
    ground_speed_kmh double precision,
    course_deg double precision,
    satellites_used integer,
    fix_quality integer,
    hdop double precision,
    horizontal_accuracy_m double precision CHECK (horizontal_accuracy_m >= 0 AND horizontal_accuracy_m < 'Infinity'::float8),
    details jsonb NOT NULL DEFAULT '{}'::jsonb,
    PRIMARY KEY (point_id, received_at),
    CHECK ((lat IS NULL) = (lon IS NULL)),
    CHECK (lat BETWEEN -90 AND 90),
    CHECK (lon BETWEEN -180 AND 180),
    -- A Pi raw row reports satellites and fix quality; an iPhone raw row reports a position and its accuracy.
    CONSTRAINT gps_points_raw_source_check CHECK (
        NOT is_raw
        OR ((device IS NULL OR device NOT IN ('iphone08','iphone23')) AND satellites_used IS NOT NULL AND fix_quality IS NOT NULL)
        OR (device IN ('iphone08','iphone23') AND point_time IS NOT NULL AND lat IS NOT NULL AND horizontal_accuracy_m IS NOT NULL)),
    CHECK (is_raw OR (point_time IS NOT NULL AND lat IS NOT NULL AND lon IS NOT NULL))
);
SELECT public.create_hypertable('app.gps_points', public.by_range('received_at', INTERVAL '1 day'));
CREATE INDEX gps_points_arrival ON app.gps_points(received_at DESC,point_id DESC);
CREATE INDEX gps_points_session_cursor ON app.gps_points(source_session_id,point_id);
CREATE INDEX gps_points_ride_cursor ON app.gps_points(session_id,point_id);
CREATE INDEX gps_points_user_time ON app.gps_points(user_id,COALESCE(point_time,received_at) DESC);
CREATE INDEX gps_points_session_time ON app.gps_points(source_session_id,point_time DESC);
COMMENT ON TABLE app.gps_points IS 'All received GPS points. is_raw=true is measured; false is map-matched/inferred. Repeated deliveries append new rows.';
COMMENT ON COLUMN app.gps_points.point_time IS 'UTC measurement time for raw points, inferred time for matched points; NULL when the receiver supplies no time.';
COMMENT ON COLUMN app.gps_points.received_at IS 'Database arrival time and Timescale partition key. Sort descending to see new arrivals.';
COMMENT ON COLUMN app.gps_points.device IS 'GPS source: pi0805 or pi2304; paired rider phone iphone08 or iphone23 respectively. Assigned by the authenticated ride, not a hardware identifier.';
COMMENT ON COLUMN app.gps_points.horizontal_accuracy_m IS 'iPhone Core Location horizontal accuracy radius in metres. NULL for Pi receivers, which report hdop instead; the two are not interchangeable.';
COMMENT ON COLUMN app.gps_points.details IS 'Original UTC components (including leap seconds/fraction), migration identity, or map-matching provenance. Not a deduplication key.';
-- Compatibility read views only: all GPS storage is in gps_points.
CREATE VIEW app.location WITH (security_invoker=true) AS
SELECT point_time AS recorded_at, received_at, lat AS latitude_deg, lon AS longitude_deg,
       ground_speed_kmh AS speed_kmh, altitude_m, course_deg, satellites_used, fix_quality, hdop,
       session_id, COALESCE((details->>'legacy_batch_id')::bigint,point_id) AS batch_id,
       COALESCE((details->>'legacy_point_index')::integer,0) AS point_index,
       (details->'utc'->>0)::integer AS utc_year, (details->'utc'->>1)::integer AS utc_month,
       (details->'utc'->>2)::integer AS utc_day, (details->'utc'->>3)::integer AS utc_hour,
       (details->'utc'->>4)::integer AS utc_minute, (details->'utc'->>5)::double precision AS utc_second,
       point_id,user_id,device,source_session_id
FROM app.gps_points WHERE is_raw;
CREATE VIEW app.matched_gps_points WITH (security_invoker=true) AS
SELECT p.user_id, COALESCE(p.details->>'source_session',p.source_session_id) AS source_session,
       p.details->>'event_id' AS event_id, (p.details->>'point_index')::integer AS point_index,
       (p.details->>'ts_ms')::bigint AS ts_ms, p.point_time AS recorded_at, p.received_at,
       p.lat AS latitude_deg, p.lon AS longitude_deg,
       (p.details->>'after_row')::bigint AS after_row, (p.details->>'before_row')::bigint AS before_row,
       true AS inferred, true AS timestamps_inferred,
       p.details->>'timestamp_method' AS timestamp_method,
       (p.details->>'synthetic')::boolean AS synthetic,
       (p.details->>'confidence')::double precision AS confidence,p.point_id,p.session_id
FROM app.gps_points p WHERE NOT p.is_raw;
-- One row per GPS point recorded during a ride, with its rider and ride times.
CREATE VIEW app.rides WITH (security_invoker=true) AS
SELECT s.session_id, u.username, s.started_at, s.stopped_at, p.point_time, p.device, p.is_raw,
       p.lat, p.lon, p.altitude_m, p.ground_speed_kmh, p.course_deg
FROM app.sessions s
JOIN app.users u ON u.user_id = s.user_id
JOIN app.gps_points p ON p.session_id = s.session_id;
COMMENT ON VIEW app.rides IS 'GPS points that belong to an iOS ride, with the rider name and ride start/stop. Points outside a ride are not listed. device tells the Pi from the paired iPhone; is_raw tells measured from map-matched.';


CREATE TABLE app.telemetry (
    received_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    sample_time timestamptz,
    record_id uuid NOT NULL DEFAULT gen_random_uuid(),
    kind text NOT NULL DEFAULT 'detections',
    device text,
    session_id text REFERENCES app.sessions(session_id),
    source_session_id text,
    user_id integer REFERENCES app.users(user_id),
    humans bigint CHECK (humans BETWEEN 0 AND 4294967295),
    bikes bigint CHECK (bikes BETWEEN 0 AND 4294967295),
    cars bigint CHECK (cars BETWEEN 0 AND 4294967295),
    stream text,
    sequence bigint,
    subject text,
    event_id text,
    payload jsonb,
    raw_payload bytea,
    error text,
    PRIMARY KEY (received_at, record_id),
    CHECK (kind IN ('detections','video','other')),
    CHECK ((stream IS NULL AND sequence IS NULL AND subject IS NULL AND raw_payload IS NULL)
        OR (stream IS NOT NULL AND sequence IS NOT NULL AND subject IS NOT NULL AND raw_payload IS NOT NULL))
);
SELECT public.create_hypertable('app.telemetry', public.by_range('received_at', INTERVAL '1 day'));
CREATE INDEX telemetry_ride_arrival ON app.telemetry(session_id,received_at DESC);
CREATE INDEX telemetry_kind_arrival ON app.telemetry(kind,received_at DESC);
CREATE INDEX telemetry_device_arrival ON app.telemetry(device,received_at DESC);
CREATE INDEX telemetry_delivery ON app.telemetry(stream,sequence) WHERE stream IS NOT NULL;
CREATE INDEX telemetry_identity ON app.telemetry(subject,event_id) WHERE event_id IS NOT NULL;
COMMENT ON TABLE app.telemetry IS 'Detection counts and video references. kind identifies each record; payload and raw_payload retain original messages.';
COMMENT ON COLUMN app.telemetry.sample_time IS 'Source observation time when supplied; NULL when unknown.';
COMMENT ON COLUMN app.telemetry.received_at IS 'Mac database receipt time; sort descending for new arrivals. Imported legacy detection counts use migration time because original receipt time was not recorded.';
COMMENT ON COLUMN app.telemetry.session_id IS 'Existing canonical GPS session when its rider ownership matches. Unmatched source session identifiers remain in payload; no synthetic sessions are created.';
COMMENT ON COLUMN app.telemetry.payload IS 'Complete original JSON, including sensor status, timestamps, synthetic/inferred flags and video file references.';

-- STM32 room readings: a fixed device, not a rider sample.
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

DO $$ BEGIN
 IF EXISTS (SELECT FROM pg_roles WHERE rolname='argos_viewer') THEN
  GRANT USAGE ON SCHEMA app TO argos_viewer;
  GRANT SELECT ON ALL TABLES IN SCHEMA app TO argos_viewer;
 END IF;
 IF EXISTS (SELECT FROM pg_roles WHERE rolname='grafana_reader') THEN
  GRANT USAGE ON SCHEMA app TO grafana_reader;
  GRANT SELECT ON app.users,app.sessions,app.gps_points,app.location,app.matched_gps_points,app.rides,app.telemetry,app.environment TO grafana_reader;
 END IF;
 IF EXISTS (SELECT FROM pg_roles WHERE rolname='argos_api_reader') THEN
  GRANT USAGE ON SCHEMA app TO argos_api_reader;
  GRANT SELECT ON app.users,app.sessions,app.gps_points,app.location,app.matched_gps_points TO argos_api_reader;
  GRANT SELECT,INSERT,UPDATE ON app.sessions TO argos_api_reader;
  GRANT INSERT ON app.gps_points TO argos_api_reader;
  EXECUTE format('GRANT USAGE ON SEQUENCE %s TO argos_api_reader',pg_get_serial_sequence('app.gps_points','point_id'));
  GRANT SELECT ON app.telemetry,app.environment TO argos_api_reader;
  GRANT UPDATE(session_id) ON app.gps_points,app.telemetry TO argos_api_reader;
 END IF;
 IF EXISTS (SELECT FROM pg_roles WHERE rolname='argos_environment_writer') THEN
  GRANT USAGE ON SCHEMA app TO argos_environment_writer;
  GRANT INSERT ON app.environment TO argos_environment_writer;
 END IF;
 IF EXISTS (SELECT FROM pg_roles WHERE rolname='argos_matched_ingest') THEN
  GRANT USAGE ON SCHEMA app TO argos_matched_ingest;
  GRANT SELECT ON app.users TO argos_matched_ingest;
  GRANT SELECT,INSERT ON app.gps_points TO argos_matched_ingest;
  GRANT SELECT ON app.sessions TO argos_matched_ingest;
  EXECUTE format('GRANT USAGE ON SEQUENCE %s TO argos_matched_ingest',pg_get_serial_sequence('app.gps_points','point_id'));
 END IF;
END $$;

-- Shared by fresh installs and the journey-session migration.
CREATE OR REPLACE FUNCTION app.session_at(owner integer, device_name text, sampled_at timestamptz)
RETURNS text LANGUAGE sql STABLE AS $$
 SELECT session_id FROM app.sessions
 WHERE user_id=owner AND (device=device_name
   OR (device='pi0805' AND device_name='iphone08')
   OR (device='pi2304' AND device_name='iphone23')) AND sampled_at >= started_at
   AND sampled_at <= COALESCE(stopped_at, started_at + interval '12 hours')
   AND (paused_at IS NULL OR sampled_at < paused_at)
   AND NOT sampled_at <@ pauses
 ORDER BY started_at DESC,session_id LIMIT 1
$$;

CREATE OR REPLACE FUNCTION app.assign_sample_session() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE sampled_at timestamptz;
BEGIN
 -- Explicit detection-count inserts may identify a ride directly.
 IF NEW.user_id IS NULL AND NEW.session_id IS NOT NULL THEN
  SELECT user_id,device INTO NEW.user_id,NEW.device
  FROM app.sessions WHERE session_id=NEW.session_id;
 END IF;
 IF NEW.device IS NULL AND NEW.user_id IS NOT NULL THEN
  SELECT userpi INTO NEW.device FROM app.users WHERE user_id=NEW.user_id;
 END IF;
 IF TG_TABLE_NAME='gps_points' OR TG_ARGV[0]='gps' THEN
  sampled_at := COALESCE(NEW.point_time,NEW.received_at);
 ELSE
  sampled_at := COALESCE(NEW.sample_time,NEW.received_at);
 END IF;
 NEW.session_id := app.session_at(NEW.user_id,NEW.device,sampled_at);
 RETURN NEW;
END $$;

CREATE TRIGGER gps_session_link BEFORE INSERT ON app.gps_points
 FOR EACH ROW EXECUTE FUNCTION app.assign_sample_session('gps');
CREATE TRIGGER telemetry_session_link BEFORE INSERT ON app.telemetry
 FOR EACH ROW EXECUTE FUNCTION app.assign_sample_session('telemetry');

-- GPS points outside a ride serve only the current position; they are removed
-- after config.keep. Points that belong to a ride are never deleted here.
CREATE PROCEDURE app.delete_points_outside_rides(job_id integer, config jsonb)
LANGUAGE plpgsql AS $$
BEGIN
 DELETE FROM app.gps_points
 WHERE session_id IS NULL AND received_at < now() - (config->>'keep')::interval;
END $$;
SELECT public.add_job('app.delete_points_outside_rides', INTERVAL '1 minute', config => '{"keep":"1 minute"}');

COMMENT ON TABLE app.sessions IS 'One iOS ride: Start, Pause, Resume, Finish. PostgreSQL generates session_id; Pi collection continues independently.';
COMMENT ON COLUMN app.gps_points.session_id IS 'User ride containing measurement time (receipt time if unknown); NULL outside a ride. Source process identity is source_session_id.';
COMMENT ON COLUMN app.gps_points.source_session_id IS 'Original Pi collection/process session ID, preserved independently of the user ride.';
COMMENT ON COLUMN app.telemetry.session_id IS 'User ride containing sample_time (received_at if unknown); NULL outside a ride or when ownership is unknown.';
COMMENT ON COLUMN app.telemetry.source_session_id IS 'Collection process identity where known. Original source identifiers also remain in payload.';
