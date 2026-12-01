# Argos PostgreSQL schema

[한국어](schema.md) · **English**

Live, read-only schema inspection on 2026-10-11 (Asia/Seoul).

- Database: `argos` at `127.0.0.1:5432`.
- PostgreSQL version: `18.6 (Ubuntu 18.6-1.pgdg22.04+2)`.
- Database-reported capture time: `2026-10-11 14:08:30 Asia/Seoul`.
- Application tables: **8** across `public`, `gps_ingest`, and `messaging`.
- Scope: columns, types, nullability, defaults, generated columns, keys, constraints, indexes, sequences, extensions, and hypertable settings. No application rows were retrieved.

## Application table inventory

| Table | Columns | Primary key |
|---|---:|---|
| `gps_ingest.batches` | 7 | `PRIMARY KEY (batch_id)` |
| `gps_ingest.points` | 17 | `PRIMARY KEY (batch_id, point_index)` |
| `gps_ingest.sessions` | 3 | `PRIMARY KEY (session_id)` |
| `messaging.events` | 8 | `PRIMARY KEY (stream, sequence)` |
| `public.gps_points` | 6 | `PRIMARY KEY (session_id, point_time, is_raw)` |
| `public.sessions` | 4 | `PRIMARY KEY (session_id)` |
| `public.telemetry` | 6 | `PRIMARY KEY (sample_time, record_id)` |
| `public.users` | 9 | `PRIMARY KEY (user_id)` |

## Relationships

```mermaid
erDiagram
    public_users ||--o{ public_sessions : user_id
    public_users ||--o{ gps_ingest_sessions : user_id
    public_sessions ||--o{ public_gps_points : session_id
    public_sessions ||--o{ public_telemetry : session_id
    gps_ingest_sessions ||--o{ gps_ingest_batches : session_id
    gps_ingest_batches ||--o{ gps_ingest_points : batch_id
```

`messaging.events` has no foreign keys. The two session tables are separate: `public.sessions.session_id` is `bigint`; `gps_ingest.sessions.session_id` is `text`. There is no foreign key connecting them.

## Extensions and time-series storage

| Extension | Version |
|---|---|
| `plpgsql` | 1.0 |
| `postgis` | 3.6.4 |
| `timescaledb` | 2.30.2 |
| `timescaledb_toolkit` | 1.26.0 |

| Hypertable | Time column | Chunk interval | Current chunks | Compression enabled |
|---|---|---|---:|---|
| `public.gps_points` | `point_time` | 1 day | 0 | No |
| `public.telemetry` | `sample_time` | 1 day | 0 | No |

## Application sequences

```json
[
  {
    "name": "batches_batch_id_seq",
    "cycle": false,
    "schema": "gps_ingest",
    "data_type": "bigint",
    "max_value": 9223372036854775807,
    "min_value": 1,
    "cache_size": 1,
    "start_value": 1,
    "increment_by": 1
  }
]
```

## gps_ingest.batches

| Column | Type | Nullable | Default / generation |
|---|---|---|---|
| `batch_id` | `bigint` | No | `GENERATED ALWAYS AS IDENTITY` |
| `session_id` | `text` | No | — |
| `schema_version` | `bigint` | No | — |
| `payload_sha256` | `bytea` | No | — |
| `payload` | `bytea` | No | — |
| `received_at` | `timestamp with time zone` | No | `now()` |
| `point_count` | `integer` | No | — |

**Keys and constraints**

- `batches_payload_sha256_check`: `CHECK (octet_length(payload_sha256) = 32)`.
- `batches_point_count_check`: `CHECK (point_count >= 0)`.
- `batches_schema_version_check`: `CHECK (schema_version = 1)`.
- `batches_session_id_fkey`: `FOREIGN KEY (session_id) REFERENCES gps_ingest.sessions(session_id)`.
- `batches_pkey`: `PRIMARY KEY (batch_id)`.
- `batches_payload_sha256_key`: `UNIQUE (payload_sha256)`.

**Indexes**

```sql
CREATE UNIQUE INDEX batches_payload_sha256_key ON gps_ingest.batches USING btree (payload_sha256);
CREATE UNIQUE INDEX batches_pkey ON gps_ingest.batches USING btree (batch_id);
CREATE INDEX gps_batches_session_idx ON gps_ingest.batches USING btree (session_id, batch_id);
```

Row-level security: disabled. Non-internal triggers: 0.

## gps_ingest.points

| Column | Type | Nullable | Default / generation |
|---|---|---|---|
| `batch_id` | `bigint` | No | — |
| `point_index` | `integer` | No | — |
| `latitude_deg` | `double precision` | Yes | — |
| `longitude_deg` | `double precision` | Yes | — |
| `altitude_m` | `double precision` | Yes | — |
| `speed_kmh` | `double precision` | Yes | — |
| `course_deg` | `double precision` | Yes | — |
| `utc_year` | `integer` | Yes | — |
| `utc_month` | `integer` | Yes | — |
| `utc_day` | `integer` | Yes | — |
| `utc_hour` | `integer` | Yes | — |
| `utc_minute` | `integer` | Yes | — |
| `utc_second` | `double precision` | Yes | — |
| `satellites_used` | `integer` | No | — |
| `fix_quality` | `integer` | No | — |
| `hdop` | `double precision` | Yes | — |
| `location` | `geometry(Point,4326)` | Yes | `GENERATED ALWAYS AS ( CASE     WHEN ((latitude_deg IS NOT NULL) AND (longitude_deg IS NOT NULL)) THEN st_setsrid(st_makepoint(longitude_deg, latitude_deg), 4326)     ELSE NULL::geometry END) STORED` |

**Keys and constraints**

- `points_check`: `CHECK ((latitude_deg IS NULL) = (longitude_deg IS NULL))`.
- `points_check1`: `CHECK (num_nonnulls(utc_year, utc_month, utc_day, utc_hour, utc_minute, utc_second) = ANY (ARRAY[0, 6]))`.
- `points_latitude_deg_check`: `CHECK (latitude_deg >= '-90'::integer::double precision AND latitude_deg <= 90::double precision)`.
- `points_longitude_deg_check`: `CHECK (longitude_deg >= '-180'::integer::double precision AND longitude_deg <= 180::double precision)`.
- `points_point_index_check`: `CHECK (point_index >= 0)`.
- `points_batch_id_fkey`: `FOREIGN KEY (batch_id) REFERENCES gps_ingest.batches(batch_id)`.
- `points_pkey`: `PRIMARY KEY (batch_id, point_index)`.

**Indexes**

```sql
CREATE UNIQUE INDEX points_pkey ON gps_ingest.points USING btree (batch_id, point_index);
```

Row-level security: disabled. Non-internal triggers: 0.

## gps_ingest.sessions

| Column | Type | Nullable | Default / generation |
|---|---|---|---|
| `session_id` | `text` | No | — |
| `user_id` | `integer` | No | — |
| `first_received_at` | `timestamp with time zone` | No | `now()` |

**Keys and constraints**

- `sessions_session_id_check`: `CHECK (session_id <> ''::text)`.
- `sessions_user_id_fkey`: `FOREIGN KEY (user_id) REFERENCES users(user_id)`.
- `sessions_pkey`: `PRIMARY KEY (session_id)`.

**Indexes**

```sql
CREATE UNIQUE INDEX sessions_pkey ON gps_ingest.sessions USING btree (session_id);
```

Row-level security: disabled. Non-internal triggers: 0.

## messaging.events

| Column | Type | Nullable | Default / generation |
|---|---|---|---|
| `stream` | `text` | No | — |
| `sequence` | `bigint` | No | — |
| `subject` | `text` | No | — |
| `event_id` | `text` | Yes | — |
| `payload` | `jsonb` | Yes | — |
| `raw_payload` | `bytea` | No | — |
| `error` | `text` | Yes | — |
| `received_at` | `timestamp with time zone` | No | `now()` |

**Keys and constraints**

- `events_pkey`: `PRIMARY KEY (stream, sequence)`.

**Indexes**

```sql
CREATE UNIQUE INDEX events_pkey ON messaging.events USING btree (stream, sequence);
CREATE UNIQUE INDEX messaging_event_identity ON messaging.events USING btree (subject, event_id) WHERE (event_id IS NOT NULL);
```

Row-level security: disabled. Non-internal triggers: 0.

## public.gps_points

| Column | Type | Nullable | Default / generation |
|---|---|---|---|
| `session_id` | `bigint` | No | — |
| `point_time` | `timestamp with time zone` | No | — |
| `is_raw` | `boolean` | No | — |
| `lat` | `double precision` | No | — |
| `lon` | `double precision` | No | — |
| `location` | `geometry(Point,4326)` | Yes | `GENERATED ALWAYS AS (st_setsrid(st_makepoint(lon, lat), 4326)) STORED` |

**Keys and constraints**

- `gps_points_lat_check`: `CHECK (lat >= '-90'::integer::double precision AND lat <= 90::double precision)`.
- `gps_points_lon_check`: `CHECK (lon >= '-180'::integer::double precision AND lon <= 180::double precision)`.
- `gps_points_session_id_fkey`: `FOREIGN KEY (session_id) REFERENCES sessions(session_id)`.
- `gps_points_pkey`: `PRIMARY KEY (session_id, point_time, is_raw)`.

**Indexes**

```sql
CREATE UNIQUE INDEX gps_points_pkey ON public.gps_points USING btree (session_id, point_time, is_raw);
CREATE INDEX gps_points_point_time_idx ON public.gps_points USING btree (point_time DESC);
```

Row-level security: disabled. Non-internal triggers: 0.

## public.sessions

| Column | Type | Nullable | Default / generation |
|---|---|---|---|
| `session_id` | `bigint` | No | — |
| `user_id` | `integer` | No | — |
| `started_at` | `timestamp with time zone` | No | — |
| `ended_at` | `timestamp with time zone` | Yes | — |

**Keys and constraints**

- `sessions_check`: `CHECK (ended_at IS NULL OR ended_at > started_at)`.
- `sessions_session_id_check`: `CHECK (session_id > 0)`.
- `sessions_user_id_fkey`: `FOREIGN KEY (user_id) REFERENCES users(user_id)`.
- `sessions_pkey`: `PRIMARY KEY (session_id)`.

**Indexes**

```sql
CREATE UNIQUE INDEX sessions_pkey ON public.sessions USING btree (session_id);
```

Row-level security: disabled. Non-internal triggers: 0.

## public.telemetry

| Column | Type | Nullable | Default / generation |
|---|---|---|---|
| `sample_time` | `timestamp with time zone` | No | — |
| `record_id` | `uuid` | No | — |
| `session_id` | `bigint` | No | — |
| `humans` | `bigint` | No | — |
| `bikes` | `bigint` | No | — |
| `cars` | `bigint` | No | — |

**Keys and constraints**

- `telemetry_bikes_check`: `CHECK (bikes >= 0 AND bikes <= '4294967295'::bigint)`.
- `telemetry_cars_check`: `CHECK (cars >= 0 AND cars <= '4294967295'::bigint)`.
- `telemetry_humans_check`: `CHECK (humans >= 0 AND humans <= '4294967295'::bigint)`.
- `telemetry_session_id_fkey`: `FOREIGN KEY (session_id) REFERENCES sessions(session_id)`.
- `telemetry_pkey`: `PRIMARY KEY (sample_time, record_id)`.

**Indexes**

```sql
CREATE UNIQUE INDEX telemetry_pkey ON public.telemetry USING btree (sample_time, record_id);
CREATE INDEX telemetry_sample_time_idx ON public.telemetry USING btree (sample_time DESC);
```

Row-level security: disabled. Non-internal triggers: 0.

## public.users

| Column | Type | Nullable | Default / generation |
|---|---|---|---|
| `user_id` | `integer` | No | — |
| `username` | `text` | No | — |
| `userid` | `text` | Yes | — |
| `userpi` | `text` | Yes | — |
| `tailnet_magicdns` | `text` | Yes | — |
| `tailnet_ipv4` | `inet` | Yes | — |
| `tailnet_ipv6` | `inet` | Yes | — |
| `user_created` | `timestamp with time zone` | No | `CURRENT_TIMESTAMP` |
| `user_active` | `boolean` | No | `true` |

**Column notes**

- `userid`: Email identifier; user_id remains the internal numeric key.
- `userpi`: Assigned Raspberry Pi hostname.
- `user_created`: Registration timestamp with timezone; display in the client timezone.

**Keys and constraints**

- `users_tailnet_ipv4_check`: `CHECK (family(tailnet_ipv4) = 4)`.
- `users_tailnet_ipv6_check`: `CHECK (family(tailnet_ipv6) = 6)`.
- `users_user_id_check`: `CHECK (user_id > 0)`.
- `users_username_check`: `CHECK (btrim(username) <> ''::text)`.
- `users_pkey`: `PRIMARY KEY (user_id)`.

**Indexes**

```sql
CREATE UNIQUE INDEX users_pkey ON public.users USING btree (user_id);
CREATE UNIQUE INDEX users_userid_unique ON public.users USING btree (userid);
```

Row-level security: disabled. Non-internal triggers: 0.

## Extension-owned reference table

`public.spatial_ref_sys` is maintained by PostGIS.

## public.spatial_ref_sys

| Column | Type | Nullable | Default / generation |
|---|---|---|---|
| `srid` | `integer` | No | — |
| `auth_name` | `character varying(256)` | Yes | — |
| `auth_srid` | `integer` | Yes | — |
| `srtext` | `character varying(2048)` | Yes | — |
| `proj4text` | `character varying(2048)` | Yes | — |

**Keys and constraints**

- `spatial_ref_sys_srid_check`: `CHECK (srid > 0 AND srid <= 998999)`.
- `spatial_ref_sys_pkey`: `PRIMARY KEY (srid)`.

**Indexes**

```sql
CREATE UNIQUE INDEX spatial_ref_sys_pkey ON public.spatial_ref_sys USING btree (srid);
```

Row-level security: disabled. Non-internal triggers: 0.

## Extension and infrastructure inventory

The application inventory above excludes PostgreSQL system catalogs and the extension objects below. Full column definitions, keys, indexes, and view definitions for all objects below are included in `schema.json`.

| Object | Kind | Columns | Extension dependency |
|---|---|---:|---|
| `_timescaledb_cache.cache_inval_bgw_job` | table | 0 | timescaledb |
| `_timescaledb_cache.cache_inval_extension` | table | 0 | timescaledb |
| `_timescaledb_cache.cache_inval_hypertable` | table | 0 | timescaledb |
| `_timescaledb_catalog.bgw_job` | table | 17 | timescaledb |
| `_timescaledb_catalog.chunk` | table | 6 | timescaledb |
| `_timescaledb_catalog.chunk_column_stats` | table | 7 | timescaledb |
| `_timescaledb_catalog.chunk_constraint` | view | 4 | timescaledb |
| `_timescaledb_catalog.chunk_rewrite` | table | 2 | timescaledb |
| `_timescaledb_catalog.compression_algorithm` | table | 4 | timescaledb |
| `_timescaledb_catalog.compression_chunk_size` | table | 11 | timescaledb |
| `_timescaledb_catalog.compression_settings` | table | 7 | timescaledb |
| `_timescaledb_catalog.continuous_agg` | table | 12 | timescaledb |
| `_timescaledb_catalog.continuous_aggs_bucket_function` | table | 7 | timescaledb |
| `_timescaledb_catalog.continuous_aggs_hypertable_invalidation_log` | table | 4 | timescaledb |
| `_timescaledb_catalog.continuous_aggs_invalidation_threshold` | table | 2 | timescaledb |
| `_timescaledb_catalog.continuous_aggs_jobs_refresh_ranges` | table | 6 | timescaledb |
| `_timescaledb_catalog.continuous_aggs_materialization_invalidation_log` | table | 4 | timescaledb |
| `_timescaledb_catalog.continuous_aggs_materialization_ranges` | table | 3 | timescaledb |
| `_timescaledb_catalog.continuous_aggs_tenant_tracking` | table | 5 | timescaledb |
| `_timescaledb_catalog.continuous_aggs_watermark` | table | 2 | timescaledb |
| `_timescaledb_catalog.dimension` | table | 12 | timescaledb |
| `_timescaledb_catalog.dimension_slice` | table | 5 | timescaledb |
| `_timescaledb_catalog.hypertable` | table | 12 | timescaledb |
| `_timescaledb_catalog.hypertable_cagg_settings` | table | 4 | timescaledb |
| `_timescaledb_catalog.metadata` | table | 3 | timescaledb |
| `_timescaledb_catalog.tablespace` | table | 3 | timescaledb |
| `_timescaledb_config.bgw_job` | view | 17 | timescaledb |
| `_timescaledb_internal.bgw_job_stat` | table | 15 | timescaledb |
| `_timescaledb_internal.bgw_job_stat_history` | table | 7 | timescaledb |
| `_timescaledb_internal.bgw_policy_chunk_stats` | table | 4 | timescaledb |
| `_timescaledb_internal.compressed_chunk_stats` | view | 13 | timescaledb |
| `_timescaledb_internal.hypertable_chunk_local_size` | view | 14 | timescaledb |
| `public.geography_columns` | view | 7 | postgis |
| `public.geometry_columns` | view | 7 | postgis |
| `public.spatial_ref_sys` | table | 5 | postgis |
| `timescaledb_experimental.policies` | view | 8 | timescaledb |
| `timescaledb_information.chunk_columnstore_settings` | view | 5 | timescaledb |
| `timescaledb_information.chunk_compression_settings` | view | 5 | timescaledb |
| `timescaledb_information.chunks` | view | 13 | timescaledb |
| `timescaledb_information.compression_settings` | view | 7 | timescaledb |
| `timescaledb_information.continuous_aggregates` | view | 10 | timescaledb |
| `timescaledb_information.dimensions` | view | 10 | timescaledb |
| `timescaledb_information.hypertable_columnstore_settings` | view | 5 | timescaledb |
| `timescaledb_information.hypertable_compression_settings` | view | 5 | timescaledb |
| `timescaledb_information.hypertables` | view | 9 | timescaledb |
| `timescaledb_information.job_errors` | view | 8 | timescaledb |
| `timescaledb_information.job_history` | view | 11 | timescaledb |
| `timescaledb_information.job_stats` | view | 12 | timescaledb |
| `timescaledb_information.jobs` | view | 18 | timescaledb |
| `timescaledb_information.stat_chunk_activity` | view | 45 | timescaledb |

## Snapshot files

- `schema.md`: readable schema reference.
- `schema.json`: catalog snapshot, including extension tables and views.
- `schema.sql`: PostgreSQL schema-only dump without owners or privileges. Hypertable settings are recorded separately in this report and the JSON snapshot.

The schema-only dump completed successfully and includes all eight application tables. `pg_dump` also emitted a TimescaleDB `continuous_agg` circular-foreign-key warning; retain this as a schema reference, with restore procedures requiring separate verification.
