-- Current schema for a NEW empty Argos database. Existing DBs use reviewed one-time migrations.
-- Five tables in schema app: users, sessions, gps_points, telemetry, environment.
-- Two views: rides and ride_paths (PostGIS). gps_points, telemetry and environment are TimescaleDB hypertables.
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

COMMENT ON SCHEMA app IS 'Argos application storage: users, sessions (user rides), gps_points, telemetry and environment. The rides view lists the GPS points of each ride.';

SET default_tablespace = '';

SET default_table_access_method = heap;

CREATE TABLE app.sessions (
    session_id text PRIMARY KEY DEFAULT gen_random_uuid()::text CHECK(session_id<>''),
    user_id integer NOT NULL,
    device text NOT NULL CONSTRAINT sessions_unified_device_check CHECK(device IN ('pi0805','pi2304','pi2305')),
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


-- Each rider and the Pi assigned to them. userid (the Google sign-in email) is set after installation.
INSERT INTO app.users(user_id,username,userpi) VALUES (1,'rider1','pi0805'),(2,'rider2','pi2305') ON CONFLICT DO NOTHING;

CREATE TABLE app.gps_points (
    point_id bigint GENERATED ALWAYS AS IDENTITY,
    session_id text REFERENCES app.sessions(session_id),
    source_session_id text NOT NULL,
    user_id integer NOT NULL REFERENCES app.users(user_id),
    device text CONSTRAINT gps_points_device_check CHECK (device IN ('pi0805','pi2304','pi2305','iphone08','iphone23')),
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
CREATE INDEX gps_points_phone_upload ON app.gps_points(user_id, (details->>'upload_id'))
    WHERE is_raw AND details ? 'upload_id';
CREATE INDEX gps_points_synthetic_session ON app.gps_points(session_id)
    WHERE details->>'synthetic' = 'true';
COMMENT ON TABLE app.gps_points IS 'All received GPS points. is_raw=true is measured; false is map-matched/inferred. Repeated deliveries append new rows.';
COMMENT ON COLUMN app.gps_points.point_time IS 'UTC measurement time for raw points, inferred time for matched points; NULL when the receiver supplies no time.';
COMMENT ON COLUMN app.gps_points.received_at IS 'Database arrival time and Timescale partition key. Sort descending to see new arrivals.';
COMMENT ON COLUMN app.gps_points.device IS 'GPS source: pi0805, pi2305, or historical pi2304; paired rider phone iphone08 for pi0805, iphone23 for pi2304/pi2305. Phone labels identify the pairing, not phone hardware.';
COMMENT ON COLUMN app.gps_points.horizontal_accuracy_m IS 'iPhone Core Location horizontal accuracy radius in metres. NULL for Pi receivers, which report hdop instead; the two are not interchangeable.';
COMMENT ON COLUMN app.gps_points.details IS 'Original UTC components (including leap seconds/fraction), migration identity, or map-matching provenance. Not a deduplication key.';
-- One row per GPS point recorded during a ride, with its rider and ride times.
CREATE VIEW app.rides WITH (security_invoker=true) AS
SELECT s.session_id, u.username, s.started_at, s.stopped_at, p.point_time, p.device, p.is_raw,
       p.lat, p.lon, p.altitude_m, p.ground_speed_kmh, p.course_deg
FROM app.sessions s
JOIN app.users u ON u.user_id = s.user_id
JOIN app.gps_points p ON p.session_id = s.session_id;
COMMENT ON VIEW app.rides IS 'GPS points that belong to an iOS ride, with the rider name and ride start/stop. Points outside a ride are not listed. device tells the Pi from the paired iPhone; is_raw tells measured from map-matched.';
-- One row per ride: its distance, moving time and route line, computed with PostGIS.
CREATE OR REPLACE VIEW app.ride_paths WITH (security_invoker=true) AS
WITH pts AS (
  SELECT p.session_id, p.device, p.point_time, p.point_id, s.pauses,
         public.ST_SetSRID(public.ST_MakePoint(p.lon, p.lat), 4326) AS geom
  FROM app.gps_points p
  JOIN app.sessions s ON s.session_id = p.session_id AND s.user_id = p.user_id
  WHERE p.is_raw AND p.lat IS NOT NULL
    AND p.point_time BETWEEN s.started_at AND coalesce(s.stopped_at, now())
    AND (s.paused_at IS NULL OR p.point_time < s.paused_at) AND NOT p.point_time <@ s.pauses
    AND (p.fix_quality IS NULL OR p.fix_quality > 0)
    AND (p.horizontal_accuracy_m IS NULL OR p.horizontal_accuracy_m <= 25)
), seg AS (
  SELECT session_id, device, point_time, point_id, geom,
         extract(epoch FROM point_time - lag(point_time) OVER w)::double precision AS dt,
         pauses && tstzrange(lag(point_time) OVER w, point_time, '[)') AS paused,
         public.ST_Distance(geom::public.geography, (lag(geom) OVER w)::public.geography) AS m
  FROM pts
  WINDOW w AS (PARTITION BY session_id, device ORDER BY point_time, point_id)
), steps AS (
  -- A pause, a gap over 10 seconds or a jump over 72 km/h starts a new line.
  -- An identical repeated fix at the same instant contributes zero.
  SELECT session_id, device, point_time, point_id, geom, dt,
         CASE WHEN NOT paused AND dt <= 10 AND m <= 20 * dt THEN m END AS step_m
  FROM seg
), parts AS (
  SELECT *, count(*) FILTER (WHERE step_m IS NULL)
            OVER (PARTITION BY session_id, device ORDER BY point_time, point_id) AS part
  FROM steps
), legs AS (
  SELECT session_id, device, part, count(*) AS points,
         sum(step_m) AS distance_m,
         sum(dt) FILTER (WHERE step_m >= 0.5 * dt) AS moving_s,
         CASE WHEN sum(step_m) > 0 THEN public.ST_MakeLine(geom ORDER BY point_time, point_id) END AS path
  FROM parts GROUP BY session_id, device, part
), per AS (
  SELECT session_id, device, sum(points)::bigint AS points, sum(distance_m) AS distance_m,
         sum(moving_s) AS moving_s,
         public.ST_Collect(path ORDER BY part) AS paths
  FROM legs GROUP BY session_id, device
), best AS (
  -- Prefer the paired phone with at least 11 fixes. Otherwise use the most fixes.
  SELECT DISTINCT ON (session_id) * FROM per
  ORDER BY session_id, (device LIKE 'iphone%' AND points >= 11) DESC, points DESC, device
)
SELECT s.session_id, u.username, s.started_at, s.stopped_at, b.device,
       coalesce(b.points, 0) AS points,
       coalesce(b.distance_m, 0)::double precision AS distance_m,
       coalesce(b.moving_s, 0)::double precision AS moving_s,
       CASE WHEN public.ST_NumGeometries(b.paths) = 1 THEN public.ST_GeometryN(b.paths, 1)
            ELSE b.paths END AS path
FROM app.sessions s
JOIN app.users u ON u.user_id = s.user_id
LEFT JOIN best b ON b.session_id = s.session_id;
COMMENT ON VIEW app.ride_paths IS 'Measured distance and moving time from one GPS source per ride. Pauses, gaps over 10 s and jumps over 72 km/h split the path (LineString or MultiLineString, SRID 4326). Rides without movement have a NULL path.';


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

-- Database logins and their grants are not part of the schema: each is defined in
-- roles/<role>.sql and applied by ../roles.py (see ../README.md).

-- Shared by fresh installs and the journey-session migration.
CREATE OR REPLACE FUNCTION app.session_at(owner integer, device_name text, sampled_at timestamptz)
RETURNS text LANGUAGE sql STABLE AS $$
 SELECT session_id FROM app.sessions
 WHERE user_id=owner AND (device=device_name
   OR (device='pi0805' AND device_name='iphone08')
   OR (device IN ('pi2304','pi2305') AND device_name='iphone23')) AND sampled_at >= started_at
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
