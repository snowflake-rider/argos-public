# Argos PostgreSQL 스키마

**한국어** · [English](schema.en.md)

2026-10-11 (Asia/Seoul)에 실제 데이터베이스에서 읽기 전용으로 수행한 스키마 점검이다.

- 데이터베이스: `127.0.0.1:5432`의 `argos`.
- PostgreSQL 버전: `18.6 (Ubuntu 18.6-1.pgdg22.04+2)`.
- 데이터베이스가 보고한 캡처 시각: `2026-10-11 14:08:30 Asia/Seoul`.
- 애플리케이션 테이블: `public`, `gps_ingest`, `messaging`에 걸쳐 **8**개.
- 범위: 열, 타입, NULL 허용 여부, 기본값, 생성 열, 키, 제약 조건, 인덱스, 시퀀스, 확장, 하이퍼테이블 설정. 애플리케이션 행은 조회하지 않았다.

## 애플리케이션 테이블 목록

| 테이블 | 열 | 기본 키 |
|---|---:|---|
| `gps_ingest.batches` | 7 | `PRIMARY KEY (batch_id)` |
| `gps_ingest.points` | 17 | `PRIMARY KEY (batch_id, point_index)` |
| `gps_ingest.sessions` | 3 | `PRIMARY KEY (session_id)` |
| `messaging.events` | 8 | `PRIMARY KEY (stream, sequence)` |
| `public.gps_points` | 6 | `PRIMARY KEY (session_id, point_time, is_raw)` |
| `public.sessions` | 4 | `PRIMARY KEY (session_id)` |
| `public.telemetry` | 6 | `PRIMARY KEY (sample_time, record_id)` |
| `public.users` | 9 | `PRIMARY KEY (user_id)` |

## 관계

```mermaid
erDiagram
    public_users ||--o{ public_sessions : user_id
    public_users ||--o{ gps_ingest_sessions : user_id
    public_sessions ||--o{ public_gps_points : session_id
    public_sessions ||--o{ public_telemetry : session_id
    gps_ingest_sessions ||--o{ gps_ingest_batches : session_id
    gps_ingest_batches ||--o{ gps_ingest_points : batch_id
```

`messaging.events`에는 외래 키가 없다. 두 세션 테이블은 별개다. `public.sessions.session_id`는 `bigint`이고, `gps_ingest.sessions.session_id`는 `text`다. 둘을 잇는 외래 키는 없다.

## 확장과 시계열 저장소

| 확장 | 버전 |
|---|---|
| `plpgsql` | 1.0 |
| `postgis` | 3.6.4 |
| `timescaledb` | 2.30.2 |
| `timescaledb_toolkit` | 1.26.0 |

| 하이퍼테이블 | 시간 열 | 청크 간격 | 현재 청크 | 압축 사용 |
|---|---|---|---:|---|
| `public.gps_points` | `point_time` | 1일 | 0 | 아니요 |
| `public.telemetry` | `sample_time` | 1일 | 0 | 아니요 |

## 애플리케이션 시퀀스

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

| 열 | 타입 | NULL 허용 | 기본값 / 생성 |
|---|---|---|---|
| `batch_id` | `bigint` | 아니요 | `GENERATED ALWAYS AS IDENTITY` |
| `session_id` | `text` | 아니요 | — |
| `schema_version` | `bigint` | 아니요 | — |
| `payload_sha256` | `bytea` | 아니요 | — |
| `payload` | `bytea` | 아니요 | — |
| `received_at` | `timestamp with time zone` | 아니요 | `now()` |
| `point_count` | `integer` | 아니요 | — |

**키와 제약 조건**

- `batches_payload_sha256_check`: `CHECK (octet_length(payload_sha256) = 32)`.
- `batches_point_count_check`: `CHECK (point_count >= 0)`.
- `batches_schema_version_check`: `CHECK (schema_version = 1)`.
- `batches_session_id_fkey`: `FOREIGN KEY (session_id) REFERENCES gps_ingest.sessions(session_id)`.
- `batches_pkey`: `PRIMARY KEY (batch_id)`.
- `batches_payload_sha256_key`: `UNIQUE (payload_sha256)`.

**인덱스**

```sql
CREATE UNIQUE INDEX batches_payload_sha256_key ON gps_ingest.batches USING btree (payload_sha256);
CREATE UNIQUE INDEX batches_pkey ON gps_ingest.batches USING btree (batch_id);
CREATE INDEX gps_batches_session_idx ON gps_ingest.batches USING btree (session_id, batch_id);
```

행 수준 보안: 비활성화. 내부용이 아닌 트리거: 0.

## gps_ingest.points

| 열 | 타입 | NULL 허용 | 기본값 / 생성 |
|---|---|---|---|
| `batch_id` | `bigint` | 아니요 | — |
| `point_index` | `integer` | 아니요 | — |
| `latitude_deg` | `double precision` | 예 | — |
| `longitude_deg` | `double precision` | 예 | — |
| `altitude_m` | `double precision` | 예 | — |
| `speed_kmh` | `double precision` | 예 | — |
| `course_deg` | `double precision` | 예 | — |
| `utc_year` | `integer` | 예 | — |
| `utc_month` | `integer` | 예 | — |
| `utc_day` | `integer` | 예 | — |
| `utc_hour` | `integer` | 예 | — |
| `utc_minute` | `integer` | 예 | — |
| `utc_second` | `double precision` | 예 | — |
| `satellites_used` | `integer` | 아니요 | — |
| `fix_quality` | `integer` | 아니요 | — |
| `hdop` | `double precision` | 예 | — |
| `location` | `geometry(Point,4326)` | 예 | `GENERATED ALWAYS AS ( CASE     WHEN ((latitude_deg IS NOT NULL) AND (longitude_deg IS NOT NULL)) THEN st_setsrid(st_makepoint(longitude_deg, latitude_deg), 4326)     ELSE NULL::geometry END) STORED` |

**키와 제약 조건**

- `points_check`: `CHECK ((latitude_deg IS NULL) = (longitude_deg IS NULL))`.
- `points_check1`: `CHECK (num_nonnulls(utc_year, utc_month, utc_day, utc_hour, utc_minute, utc_second) = ANY (ARRAY[0, 6]))`.
- `points_latitude_deg_check`: `CHECK (latitude_deg >= '-90'::integer::double precision AND latitude_deg <= 90::double precision)`.
- `points_longitude_deg_check`: `CHECK (longitude_deg >= '-180'::integer::double precision AND longitude_deg <= 180::double precision)`.
- `points_point_index_check`: `CHECK (point_index >= 0)`.
- `points_batch_id_fkey`: `FOREIGN KEY (batch_id) REFERENCES gps_ingest.batches(batch_id)`.
- `points_pkey`: `PRIMARY KEY (batch_id, point_index)`.

**인덱스**

```sql
CREATE UNIQUE INDEX points_pkey ON gps_ingest.points USING btree (batch_id, point_index);
```

행 수준 보안: 비활성화. 내부용이 아닌 트리거: 0.

## gps_ingest.sessions

| 열 | 타입 | NULL 허용 | 기본값 / 생성 |
|---|---|---|---|
| `session_id` | `text` | 아니요 | — |
| `user_id` | `integer` | 아니요 | — |
| `first_received_at` | `timestamp with time zone` | 아니요 | `now()` |

**키와 제약 조건**

- `sessions_session_id_check`: `CHECK (session_id <> ''::text)`.
- `sessions_user_id_fkey`: `FOREIGN KEY (user_id) REFERENCES users(user_id)`.
- `sessions_pkey`: `PRIMARY KEY (session_id)`.

**인덱스**

```sql
CREATE UNIQUE INDEX sessions_pkey ON gps_ingest.sessions USING btree (session_id);
```

행 수준 보안: 비활성화. 내부용이 아닌 트리거: 0.

## messaging.events

| 열 | 타입 | NULL 허용 | 기본값 / 생성 |
|---|---|---|---|
| `stream` | `text` | 아니요 | — |
| `sequence` | `bigint` | 아니요 | — |
| `subject` | `text` | 아니요 | — |
| `event_id` | `text` | 예 | — |
| `payload` | `jsonb` | 예 | — |
| `raw_payload` | `bytea` | 아니요 | — |
| `error` | `text` | 예 | — |
| `received_at` | `timestamp with time zone` | 아니요 | `now()` |

**키와 제약 조건**

- `events_pkey`: `PRIMARY KEY (stream, sequence)`.

**인덱스**

```sql
CREATE UNIQUE INDEX events_pkey ON messaging.events USING btree (stream, sequence);
CREATE UNIQUE INDEX messaging_event_identity ON messaging.events USING btree (subject, event_id) WHERE (event_id IS NOT NULL);
```

행 수준 보안: 비활성화. 내부용이 아닌 트리거: 0.

## public.gps_points

| 열 | 타입 | NULL 허용 | 기본값 / 생성 |
|---|---|---|---|
| `session_id` | `bigint` | 아니요 | — |
| `point_time` | `timestamp with time zone` | 아니요 | — |
| `is_raw` | `boolean` | 아니요 | — |
| `lat` | `double precision` | 아니요 | — |
| `lon` | `double precision` | 아니요 | — |
| `location` | `geometry(Point,4326)` | 예 | `GENERATED ALWAYS AS (st_setsrid(st_makepoint(lon, lat), 4326)) STORED` |

**키와 제약 조건**

- `gps_points_lat_check`: `CHECK (lat >= '-90'::integer::double precision AND lat <= 90::double precision)`.
- `gps_points_lon_check`: `CHECK (lon >= '-180'::integer::double precision AND lon <= 180::double precision)`.
- `gps_points_session_id_fkey`: `FOREIGN KEY (session_id) REFERENCES sessions(session_id)`.
- `gps_points_pkey`: `PRIMARY KEY (session_id, point_time, is_raw)`.

**인덱스**

```sql
CREATE UNIQUE INDEX gps_points_pkey ON public.gps_points USING btree (session_id, point_time, is_raw);
CREATE INDEX gps_points_point_time_idx ON public.gps_points USING btree (point_time DESC);
```

행 수준 보안: 비활성화. 내부용이 아닌 트리거: 0.

## public.sessions

| 열 | 타입 | NULL 허용 | 기본값 / 생성 |
|---|---|---|---|
| `session_id` | `bigint` | 아니요 | — |
| `user_id` | `integer` | 아니요 | — |
| `started_at` | `timestamp with time zone` | 아니요 | — |
| `ended_at` | `timestamp with time zone` | 예 | — |

**키와 제약 조건**

- `sessions_check`: `CHECK (ended_at IS NULL OR ended_at > started_at)`.
- `sessions_session_id_check`: `CHECK (session_id > 0)`.
- `sessions_user_id_fkey`: `FOREIGN KEY (user_id) REFERENCES users(user_id)`.
- `sessions_pkey`: `PRIMARY KEY (session_id)`.

**인덱스**

```sql
CREATE UNIQUE INDEX sessions_pkey ON public.sessions USING btree (session_id);
```

행 수준 보안: 비활성화. 내부용이 아닌 트리거: 0.

## public.telemetry

| 열 | 타입 | NULL 허용 | 기본값 / 생성 |
|---|---|---|---|
| `sample_time` | `timestamp with time zone` | 아니요 | — |
| `record_id` | `uuid` | 아니요 | — |
| `session_id` | `bigint` | 아니요 | — |
| `humans` | `bigint` | 아니요 | — |
| `bikes` | `bigint` | 아니요 | — |
| `cars` | `bigint` | 아니요 | — |

**키와 제약 조건**

- `telemetry_bikes_check`: `CHECK (bikes >= 0 AND bikes <= '4294967295'::bigint)`.
- `telemetry_cars_check`: `CHECK (cars >= 0 AND cars <= '4294967295'::bigint)`.
- `telemetry_humans_check`: `CHECK (humans >= 0 AND humans <= '4294967295'::bigint)`.
- `telemetry_session_id_fkey`: `FOREIGN KEY (session_id) REFERENCES sessions(session_id)`.
- `telemetry_pkey`: `PRIMARY KEY (sample_time, record_id)`.

**인덱스**

```sql
CREATE UNIQUE INDEX telemetry_pkey ON public.telemetry USING btree (sample_time, record_id);
CREATE INDEX telemetry_sample_time_idx ON public.telemetry USING btree (sample_time DESC);
```

행 수준 보안: 비활성화. 내부용이 아닌 트리거: 0.

## public.users

| 열 | 타입 | NULL 허용 | 기본값 / 생성 |
|---|---|---|---|
| `user_id` | `integer` | 아니요 | — |
| `username` | `text` | 아니요 | — |
| `userid` | `text` | 예 | — |
| `userpi` | `text` | 예 | — |
| `tailnet_magicdns` | `text` | 예 | — |
| `tailnet_ipv4` | `inet` | 예 | — |
| `tailnet_ipv6` | `inet` | 예 | — |
| `user_created` | `timestamp with time zone` | 아니요 | `CURRENT_TIMESTAMP` |
| `user_active` | `boolean` | 아니요 | `true` |

**열 메모**

- `userid`: 이메일 식별자. user_id는 계속 내부 숫자 키다.
- `userpi`: 배정된 Raspberry Pi 호스트 이름.
- `user_created`: 시간대가 포함된 등록 타임스탬프. 클라이언트 시간대로 표시한다.

**키와 제약 조건**

- `users_tailnet_ipv4_check`: `CHECK (family(tailnet_ipv4) = 4)`.
- `users_tailnet_ipv6_check`: `CHECK (family(tailnet_ipv6) = 6)`.
- `users_user_id_check`: `CHECK (user_id > 0)`.
- `users_username_check`: `CHECK (btrim(username) <> ''::text)`.
- `users_pkey`: `PRIMARY KEY (user_id)`.

**인덱스**

```sql
CREATE UNIQUE INDEX users_pkey ON public.users USING btree (user_id);
CREATE UNIQUE INDEX users_userid_unique ON public.users USING btree (userid);
```

행 수준 보안: 비활성화. 내부용이 아닌 트리거: 0.

## 확장이 소유한 참조 테이블

`public.spatial_ref_sys`는 PostGIS가 관리한다.

## public.spatial_ref_sys

| 열 | 타입 | NULL 허용 | 기본값 / 생성 |
|---|---|---|---|
| `srid` | `integer` | 아니요 | — |
| `auth_name` | `character varying(256)` | 예 | — |
| `auth_srid` | `integer` | 예 | — |
| `srtext` | `character varying(2048)` | 예 | — |
| `proj4text` | `character varying(2048)` | 예 | — |

**키와 제약 조건**

- `spatial_ref_sys_srid_check`: `CHECK (srid > 0 AND srid <= 998999)`.
- `spatial_ref_sys_pkey`: `PRIMARY KEY (srid)`.

**인덱스**

```sql
CREATE UNIQUE INDEX spatial_ref_sys_pkey ON public.spatial_ref_sys USING btree (srid);
```

행 수준 보안: 비활성화. 내부용이 아닌 트리거: 0.

## 확장 및 인프라 목록

위의 애플리케이션 목록은 PostgreSQL 시스템 카탈로그와 아래의 확장 객체를 제외한다. 아래 모든 객체의 전체 열 정의, 키, 인덱스, 뷰 정의는 `schema.json`에 들어 있다.

| 객체 | 종류 | 열 | 확장 의존성 |
|---|---|---:|---|
| `_timescaledb_cache.cache_inval_bgw_job` | 테이블 | 0 | timescaledb |
| `_timescaledb_cache.cache_inval_extension` | 테이블 | 0 | timescaledb |
| `_timescaledb_cache.cache_inval_hypertable` | 테이블 | 0 | timescaledb |
| `_timescaledb_catalog.bgw_job` | 테이블 | 17 | timescaledb |
| `_timescaledb_catalog.chunk` | 테이블 | 6 | timescaledb |
| `_timescaledb_catalog.chunk_column_stats` | 테이블 | 7 | timescaledb |
| `_timescaledb_catalog.chunk_constraint` | 뷰 | 4 | timescaledb |
| `_timescaledb_catalog.chunk_rewrite` | 테이블 | 2 | timescaledb |
| `_timescaledb_catalog.compression_algorithm` | 테이블 | 4 | timescaledb |
| `_timescaledb_catalog.compression_chunk_size` | 테이블 | 11 | timescaledb |
| `_timescaledb_catalog.compression_settings` | 테이블 | 7 | timescaledb |
| `_timescaledb_catalog.continuous_agg` | 테이블 | 12 | timescaledb |
| `_timescaledb_catalog.continuous_aggs_bucket_function` | 테이블 | 7 | timescaledb |
| `_timescaledb_catalog.continuous_aggs_hypertable_invalidation_log` | 테이블 | 4 | timescaledb |
| `_timescaledb_catalog.continuous_aggs_invalidation_threshold` | 테이블 | 2 | timescaledb |
| `_timescaledb_catalog.continuous_aggs_jobs_refresh_ranges` | 테이블 | 6 | timescaledb |
| `_timescaledb_catalog.continuous_aggs_materialization_invalidation_log` | 테이블 | 4 | timescaledb |
| `_timescaledb_catalog.continuous_aggs_materialization_ranges` | 테이블 | 3 | timescaledb |
| `_timescaledb_catalog.continuous_aggs_tenant_tracking` | 테이블 | 5 | timescaledb |
| `_timescaledb_catalog.continuous_aggs_watermark` | 테이블 | 2 | timescaledb |
| `_timescaledb_catalog.dimension` | 테이블 | 12 | timescaledb |
| `_timescaledb_catalog.dimension_slice` | 테이블 | 5 | timescaledb |
| `_timescaledb_catalog.hypertable` | 테이블 | 12 | timescaledb |
| `_timescaledb_catalog.hypertable_cagg_settings` | 테이블 | 4 | timescaledb |
| `_timescaledb_catalog.metadata` | 테이블 | 3 | timescaledb |
| `_timescaledb_catalog.tablespace` | 테이블 | 3 | timescaledb |
| `_timescaledb_config.bgw_job` | 뷰 | 17 | timescaledb |
| `_timescaledb_internal.bgw_job_stat` | 테이블 | 15 | timescaledb |
| `_timescaledb_internal.bgw_job_stat_history` | 테이블 | 7 | timescaledb |
| `_timescaledb_internal.bgw_policy_chunk_stats` | 테이블 | 4 | timescaledb |
| `_timescaledb_internal.compressed_chunk_stats` | 뷰 | 13 | timescaledb |
| `_timescaledb_internal.hypertable_chunk_local_size` | 뷰 | 14 | timescaledb |
| `public.geography_columns` | 뷰 | 7 | postgis |
| `public.geometry_columns` | 뷰 | 7 | postgis |
| `public.spatial_ref_sys` | 테이블 | 5 | postgis |
| `timescaledb_experimental.policies` | 뷰 | 8 | timescaledb |
| `timescaledb_information.chunk_columnstore_settings` | 뷰 | 5 | timescaledb |
| `timescaledb_information.chunk_compression_settings` | 뷰 | 5 | timescaledb |
| `timescaledb_information.chunks` | 뷰 | 13 | timescaledb |
| `timescaledb_information.compression_settings` | 뷰 | 7 | timescaledb |
| `timescaledb_information.continuous_aggregates` | 뷰 | 10 | timescaledb |
| `timescaledb_information.dimensions` | 뷰 | 10 | timescaledb |
| `timescaledb_information.hypertable_columnstore_settings` | 뷰 | 5 | timescaledb |
| `timescaledb_information.hypertable_compression_settings` | 뷰 | 5 | timescaledb |
| `timescaledb_information.hypertables` | 뷰 | 9 | timescaledb |
| `timescaledb_information.job_errors` | 뷰 | 8 | timescaledb |
| `timescaledb_information.job_history` | 뷰 | 11 | timescaledb |
| `timescaledb_information.job_stats` | 뷰 | 12 | timescaledb |
| `timescaledb_information.jobs` | 뷰 | 18 | timescaledb |
| `timescaledb_information.stat_chunk_activity` | 뷰 | 45 | timescaledb |

## 스냅샷 파일

- `schema.md`: 읽기 쉬운 스키마 참조.
- `schema.json`: 확장 테이블과 뷰를 포함한 카탈로그 스냅샷.
- `schema.sql`: 소유자나 권한 없이 스키마만 담은 PostgreSQL 덤프. 하이퍼테이블 설정은 이 보고서와 JSON 스냅샷에 따로 기록되어 있다.

스키마 전용 덤프는 성공적으로 끝났고 애플리케이션 테이블 여덟 개를 모두 포함한다. `pg_dump`는 TimescaleDB `continuous_agg` 순환 외래 키 경고도 냈다. 이 덤프는 스키마 참조로 보관하며, 복원 절차는 별도로 검증해야 한다.
