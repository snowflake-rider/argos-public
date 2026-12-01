--
-- PostgreSQL database dump
--

\restrict NkdjflKEn3Lv5haXJWONBEaEW8EJ807uTAe17E2dtHfA6yhzyr6hGsMEU5AJxnq

-- Dumped from database version 18.6 (Ubuntu 18.6-1.pgdg22.04+2)
-- Dumped by pg_dump version 18.6 (Ubuntu 18.6-1.pgdg22.04+2)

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

--
-- Name: timescaledb; Type: EXTENSION; Schema: -; Owner: -
--

CREATE EXTENSION IF NOT EXISTS timescaledb WITH SCHEMA public;


--
-- Name: EXTENSION timescaledb; Type: COMMENT; Schema: -; Owner: -
--

COMMENT ON EXTENSION timescaledb IS 'Enables scalable inserts and complex queries for time-series data (Community Edition)';


--
-- Name: gps_ingest; Type: SCHEMA; Schema: -; Owner: -
--

CREATE SCHEMA gps_ingest;


--
-- Name: messaging; Type: SCHEMA; Schema: -; Owner: -
--

CREATE SCHEMA messaging;


--
-- Name: timescaledb_toolkit; Type: EXTENSION; Schema: -; Owner: -
--

CREATE EXTENSION IF NOT EXISTS timescaledb_toolkit WITH SCHEMA public;


--
-- Name: EXTENSION timescaledb_toolkit; Type: COMMENT; Schema: -; Owner: -
--

COMMENT ON EXTENSION timescaledb_toolkit IS 'Library of analytical hyperfunctions, time-series pipelining, and other SQL utilities';


--
-- Name: postgis; Type: EXTENSION; Schema: -; Owner: -
--

CREATE EXTENSION IF NOT EXISTS postgis WITH SCHEMA public;


--
-- Name: EXTENSION postgis; Type: COMMENT; Schema: -; Owner: -
--

COMMENT ON EXTENSION postgis IS 'PostGIS geometry and geography spatial types and functions';


SET default_tablespace = '';

SET default_table_access_method = heap;

--
-- Name: batches; Type: TABLE; Schema: gps_ingest; Owner: -
--

CREATE TABLE gps_ingest.batches (
    batch_id bigint NOT NULL,
    session_id text NOT NULL,
    schema_version bigint NOT NULL,
    payload_sha256 bytea NOT NULL,
    payload bytea NOT NULL,
    received_at timestamp with time zone DEFAULT now() NOT NULL,
    point_count integer NOT NULL,
    CONSTRAINT batches_payload_sha256_check CHECK ((octet_length(payload_sha256) = 32)),
    CONSTRAINT batches_point_count_check CHECK ((point_count >= 0)),
    CONSTRAINT batches_schema_version_check CHECK ((schema_version = 1))
);


--
-- Name: batches_batch_id_seq; Type: SEQUENCE; Schema: gps_ingest; Owner: -
--

ALTER TABLE gps_ingest.batches ALTER COLUMN batch_id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME gps_ingest.batches_batch_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: points; Type: TABLE; Schema: gps_ingest; Owner: -
--

CREATE TABLE gps_ingest.points (
    batch_id bigint NOT NULL,
    point_index integer NOT NULL,
    latitude_deg double precision,
    longitude_deg double precision,
    altitude_m double precision,
    speed_kmh double precision,
    course_deg double precision,
    utc_year integer,
    utc_month integer,
    utc_day integer,
    utc_hour integer,
    utc_minute integer,
    utc_second double precision,
    satellites_used integer NOT NULL,
    fix_quality integer NOT NULL,
    hdop double precision,
    location public.geometry(Point,4326) GENERATED ALWAYS AS (
CASE
    WHEN ((latitude_deg IS NOT NULL) AND (longitude_deg IS NOT NULL)) THEN public.st_setsrid(public.st_makepoint(longitude_deg, latitude_deg), 4326)
    ELSE NULL::public.geometry
END) STORED,
    CONSTRAINT points_check CHECK (((latitude_deg IS NULL) = (longitude_deg IS NULL))),
    CONSTRAINT points_check1 CHECK ((num_nonnulls(utc_year, utc_month, utc_day, utc_hour, utc_minute, utc_second) = ANY (ARRAY[0, 6]))),
    CONSTRAINT points_latitude_deg_check CHECK (((latitude_deg >= ('-90'::integer)::double precision) AND (latitude_deg <= (90)::double precision))),
    CONSTRAINT points_longitude_deg_check CHECK (((longitude_deg >= ('-180'::integer)::double precision) AND (longitude_deg <= (180)::double precision))),
    CONSTRAINT points_point_index_check CHECK ((point_index >= 0))
);


--
-- Name: sessions; Type: TABLE; Schema: gps_ingest; Owner: -
--

CREATE TABLE gps_ingest.sessions (
    session_id text NOT NULL,
    user_id integer NOT NULL,
    first_received_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT sessions_session_id_check CHECK ((session_id <> ''::text))
);


--
-- Name: events; Type: TABLE; Schema: messaging; Owner: -
--

CREATE TABLE messaging.events (
    stream text NOT NULL,
    sequence bigint NOT NULL,
    subject text NOT NULL,
    event_id text,
    payload jsonb,
    raw_payload bytea NOT NULL,
    error text,
    received_at timestamp with time zone DEFAULT now() NOT NULL
);


--
-- Name: gps_points; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.gps_points (
    session_id bigint NOT NULL,
    point_time timestamp with time zone NOT NULL,
    is_raw boolean NOT NULL,
    lat double precision NOT NULL,
    lon double precision NOT NULL,
    location public.geometry(Point,4326) GENERATED ALWAYS AS (public.st_setsrid(public.st_makepoint(lon, lat), 4326)) STORED,
    CONSTRAINT gps_points_lat_check CHECK (((lat >= ('-90'::integer)::double precision) AND (lat <= (90)::double precision))),
    CONSTRAINT gps_points_lon_check CHECK (((lon >= ('-180'::integer)::double precision) AND (lon <= (180)::double precision)))
);


--
-- Name: sessions; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.sessions (
    session_id bigint NOT NULL,
    user_id integer NOT NULL,
    started_at timestamp with time zone NOT NULL,
    ended_at timestamp with time zone,
    CONSTRAINT sessions_check CHECK (((ended_at IS NULL) OR (ended_at > started_at))),
    CONSTRAINT sessions_session_id_check CHECK ((session_id > 0))
);


--
-- Name: telemetry; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.telemetry (
    sample_time timestamp with time zone NOT NULL,
    record_id uuid NOT NULL,
    session_id bigint NOT NULL,
    humans bigint NOT NULL,
    bikes bigint NOT NULL,
    cars bigint NOT NULL,
    CONSTRAINT telemetry_bikes_check CHECK (((bikes >= 0) AND (bikes <= '4294967295'::bigint))),
    CONSTRAINT telemetry_cars_check CHECK (((cars >= 0) AND (cars <= '4294967295'::bigint))),
    CONSTRAINT telemetry_humans_check CHECK (((humans >= 0) AND (humans <= '4294967295'::bigint)))
);


--
-- Name: users; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.users (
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


--
-- Name: COLUMN users.userid; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON COLUMN public.users.userid IS 'Email identifier; user_id remains the internal numeric key.';


--
-- Name: COLUMN users.userpi; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON COLUMN public.users.userpi IS 'Assigned Raspberry Pi hostname.';


--
-- Name: COLUMN users.user_created; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON COLUMN public.users.user_created IS 'Registration timestamp with timezone; display in the client timezone.';


--
-- Name: batches batches_payload_sha256_key; Type: CONSTRAINT; Schema: gps_ingest; Owner: -
--

ALTER TABLE ONLY gps_ingest.batches
    ADD CONSTRAINT batches_payload_sha256_key UNIQUE (payload_sha256);


--
-- Name: batches batches_pkey; Type: CONSTRAINT; Schema: gps_ingest; Owner: -
--

ALTER TABLE ONLY gps_ingest.batches
    ADD CONSTRAINT batches_pkey PRIMARY KEY (batch_id);


--
-- Name: points points_pkey; Type: CONSTRAINT; Schema: gps_ingest; Owner: -
--

ALTER TABLE ONLY gps_ingest.points
    ADD CONSTRAINT points_pkey PRIMARY KEY (batch_id, point_index);


--
-- Name: sessions sessions_pkey; Type: CONSTRAINT; Schema: gps_ingest; Owner: -
--

ALTER TABLE ONLY gps_ingest.sessions
    ADD CONSTRAINT sessions_pkey PRIMARY KEY (session_id);


--
-- Name: events events_pkey; Type: CONSTRAINT; Schema: messaging; Owner: -
--

ALTER TABLE ONLY messaging.events
    ADD CONSTRAINT events_pkey PRIMARY KEY (stream, sequence);


--
-- Name: gps_points gps_points_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.gps_points
    ADD CONSTRAINT gps_points_pkey PRIMARY KEY (session_id, point_time, is_raw);


--
-- Name: sessions sessions_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.sessions
    ADD CONSTRAINT sessions_pkey PRIMARY KEY (session_id);


--
-- Name: telemetry telemetry_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.telemetry
    ADD CONSTRAINT telemetry_pkey PRIMARY KEY (sample_time, record_id);


--
-- Name: users users_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.users
    ADD CONSTRAINT users_pkey PRIMARY KEY (user_id);


--
-- Name: gps_batches_session_idx; Type: INDEX; Schema: gps_ingest; Owner: -
--

CREATE INDEX gps_batches_session_idx ON gps_ingest.batches USING btree (session_id, batch_id);


--
-- Name: messaging_event_identity; Type: INDEX; Schema: messaging; Owner: -
--

CREATE UNIQUE INDEX messaging_event_identity ON messaging.events USING btree (subject, event_id) WHERE (event_id IS NOT NULL);


--
-- Name: gps_points_point_time_idx; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX gps_points_point_time_idx ON public.gps_points USING btree (point_time DESC);


--
-- Name: telemetry_sample_time_idx; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX telemetry_sample_time_idx ON public.telemetry USING btree (sample_time DESC);


--
-- Name: users_userid_unique; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX users_userid_unique ON public.users USING btree (userid);


--
-- Name: batches batches_session_id_fkey; Type: FK CONSTRAINT; Schema: gps_ingest; Owner: -
--

ALTER TABLE ONLY gps_ingest.batches
    ADD CONSTRAINT batches_session_id_fkey FOREIGN KEY (session_id) REFERENCES gps_ingest.sessions(session_id);


--
-- Name: points points_batch_id_fkey; Type: FK CONSTRAINT; Schema: gps_ingest; Owner: -
--

ALTER TABLE ONLY gps_ingest.points
    ADD CONSTRAINT points_batch_id_fkey FOREIGN KEY (batch_id) REFERENCES gps_ingest.batches(batch_id);


--
-- Name: sessions sessions_user_id_fkey; Type: FK CONSTRAINT; Schema: gps_ingest; Owner: -
--

ALTER TABLE ONLY gps_ingest.sessions
    ADD CONSTRAINT sessions_user_id_fkey FOREIGN KEY (user_id) REFERENCES public.users(user_id);


--
-- Name: gps_points gps_points_session_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.gps_points
    ADD CONSTRAINT gps_points_session_id_fkey FOREIGN KEY (session_id) REFERENCES public.sessions(session_id);


--
-- Name: sessions sessions_user_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.sessions
    ADD CONSTRAINT sessions_user_id_fkey FOREIGN KEY (user_id) REFERENCES public.users(user_id);


--
-- Name: telemetry telemetry_session_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.telemetry
    ADD CONSTRAINT telemetry_session_id_fkey FOREIGN KEY (session_id) REFERENCES public.sessions(session_id);


--
-- PostgreSQL database dump complete
--

\unrestrict NkdjflKEn3Lv5haXJWONBEaEW8EJ807uTAe17E2dtHfA6yhzyr6hGsMEU5AJxnq

