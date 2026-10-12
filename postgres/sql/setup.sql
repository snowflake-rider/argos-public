BEGIN;

CREATE EXTENSION IF NOT EXISTS timescaledb;
CREATE EXTENSION IF NOT EXISTS postgis;

CREATE TABLE IF NOT EXISTS public.users (
  user_id integer PRIMARY KEY CHECK (user_id > 0),
  username text NOT NULL CHECK (btrim(username) <> '')
);
INSERT INTO public.users (user_id, username)
VALUES (1, 'LJH'), (2, 'KHS')
ON CONFLICT (user_id) DO NOTHING;

CREATE TABLE IF NOT EXISTS public.sessions (
  session_id bigint PRIMARY KEY CHECK (session_id > 0),
  user_id integer NOT NULL REFERENCES public.users (user_id),
  started_at timestamptz NOT NULL,
  ended_at timestamptz,
  CHECK (ended_at IS NULL OR ended_at > started_at)
);

CREATE TABLE IF NOT EXISTS public.telemetry (
  -- When the counts were observed; preserve this timestamp on retries.
  sample_time timestamptz NOT NULL,
  record_id uuid NOT NULL,
  session_id bigint NOT NULL REFERENCES public.sessions (session_id),
  humans bigint NOT NULL CHECK (humans BETWEEN 0 AND 4294967295),
  bikes bigint NOT NULL CHECK (bikes BETWEEN 0 AND 4294967295),
  cars bigint NOT NULL CHECK (cars BETWEEN 0 AND 4294967295),
  PRIMARY KEY (sample_time, record_id)
);

SELECT create_hypertable(
  'public.telemetry',
  by_range('sample_time', INTERVAL '1 day'),
  if_not_exists => TRUE
);

CREATE TABLE IF NOT EXISTS public.gps_points (
  session_id bigint NOT NULL REFERENCES public.sessions (session_id),
  point_time timestamptz NOT NULL,
  is_raw boolean NOT NULL,
  lat double precision NOT NULL CHECK (lat BETWEEN -90 AND 90),
  lon double precision NOT NULL CHECK (lon BETWEEN -180 AND 180),
  location geometry(Point, 4326) GENERATED ALWAYS AS (
    ST_SetSRID(ST_MakePoint(lon, lat), 4326)
  ) STORED,
  PRIMARY KEY (session_id, point_time, is_raw)
);

SELECT create_hypertable(
  'public.gps_points',
  by_range('point_time', INTERVAL '1 day'),
  if_not_exists => TRUE
);

COMMIT;