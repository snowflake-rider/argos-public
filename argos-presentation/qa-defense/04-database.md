# 04. 데이터베이스 (PostgreSQL · TimescaleDB)

> 커밋 `83db76c` 기준이다. 메인 작업 폴더의 미커밋 변경과 다른 점은 [00-overview.md](00-overview.md#커밋되지-않은-변경과의-차이)에 있다.

## 한 줄 요약

Mac 의 컨테이너 하나(`timescale/timescaledb-ha:pg18`)에 있는 데이터베이스 `argos` 의 `app` 스키마가
테이블 5개(`users`, `sessions`, `gps_points`, `telemetry`, `environment`)와 뷰 2개(`rides`, `ride_paths`)로 모든 영속
데이터를 보관하고, 점을 주행에 연결하는 일은 INSERT 트리거가, 주행 밖 점을 지우는 일은 TimescaleDB job 이 한다.

## 역할과 경계

**하는 일**

- GPS 점(raw 와 맵매칭 결과)을 한 테이블 `app.gps_points` 에 append-only 로 저장한다.
- iOS 주행(Start/Pause/Resume/Finish)을 `app.sessions` 한 행으로 표현하고, 들어오는 점의 측정 시각이
  어느 주행 구간에 속하는지 트리거로 계산해 `session_id` 를 채운다.
- 주행에 속하지 않는 점(`session_id IS NULL`)을 도착 1분 뒤 삭제한다.
- 영상 클립 참조와 검출 수를 `app.telemetry`, STM32 실내 온습도·조도를 `app.environment` 에 저장한다.
- 로그인 역할별로 권한을 나눈다(읽기 전용 뷰어, insert 전용 환경 기록자, 매처 전용 등).

**하지 않는 일**

- 맵매칭 계산, 메시지 디코딩, 인증은 하지 않는다. 각각 ingest 와 API 가 한다.
- GPS 중복 제거를 하지 않는다. 같은 메시지가 다시 오면 행이 다시 추가된다.
- 압축 정책, 보존(retention) 정책, continuous aggregate 는 `schema.sql` 에 없다.
- geometry 컬럼이나 공간 인덱스를 저장하지 않는다. PostGIS 는 `ride_paths` 뷰 한 곳에서만 쓴다.
- 자동 백업 스크립트는 이 폴더에 없다. `backups/` 는 2026-10-12 에 지운 행의 복구 사본 두 개뿐이다.

**앞뒤 연결**

- 쓰는 쪽: `argos-ingest`(GPS 배치, 매칭 점, 클립 이벤트), `argos-api`(세션, iPhone GPS, 재연결 UPDATE),
  `argos-reverse-geocoding`(환경 값).
- 읽는 쪽: `argos-api`(최신 위치, 이력), 매처(새 raw 점), Beekeeper Studio(`argos_viewer`), Grafana Cloud(`grafana_reader`).
- 다른 컨테이너는 Docker 네트워크 `argos-postgres_default` 에서 호스트 이름 `postgres` 로 접속한다
  ([nats/compose.yaml:26](../../mac-server/nats/compose.yaml#L26), [api/compose.yaml:41](../../mac-server/api/compose.yaml#L41)).
  호스트에는 `127.0.0.1:5432` 로만 열려 있다([compose.yaml:9](../../mac-server/postgres/compose.yaml#L9)).

## 파일 지도

| 파일 | 줄 수 | 책임 |
| --- | --- | --- |
| [postgres/sql/schema.sql](../../mac-server/postgres/sql/schema.sql) | 272 | 현재 스키마 전체. 새 빈 DB 의 유일한 설치 원본 |
| [postgres/compose.yaml](../../mac-server/postgres/compose.yaml) | 25 | 컨테이너 이미지, 볼륨, 포트, healthcheck |
| [postgres/environment.yaml](../../mac-server/postgres/environment.yaml) | 5 | 포트 바인딩 재정의(같은 `127.0.0.1:5432`) |
| [postgres/apply-schema.sh](../../mac-server/postgres/apply-schema.sh) | 16 | 빈 DB 에만 `schema.sql` 적용. 테이블이 있으면 거부 |
| [postgres/verify_sessions.sql](../../mac-server/postgres/verify_sessions.sql) | 26 | 읽기 전용 점검: 활성 주행 1개, 주행 소속 일치 |
| [postgres/verify_gps_points.sql](../../mac-server/postgres/verify_gps_points.sql) | 46 | 읽기 전용 점검: 폐기 객체 부재, 역할 권한 |
| [postgres/verify_telemetry.sql](../../mac-server/postgres/verify_telemetry.sql) | 37 | 읽기 전용 점검: 이벤트 중복 없음, 하이퍼테이블 차원 |
| [postgres/README.md](../../mac-server/postgres/README.md), [SCHEMA_REVIEW.md](../../mac-server/postgres/SCHEMA_REVIEW.md) | 158, 16 | 계약 설명 |
| `backups/postgres-rows-20261012/*.csv.gz` | 2개 | 주행 밖 GPS 행, UWB/radar/LoRa telemetry 행의 복구 사본(내용은 분석하지 않음) |
| [ingest/argos_ingest/db.py](../../mac-server/ingest/argos_ingest/db.py) | 47 | ingest 의 로그인과 advisory lock 번호 |
| [ingest/argos_ingest/store.py](../../mac-server/ingest/argos_ingest/store.py) | 68 | raw GPS 배치 INSERT |
| [ingest/argos_ingest/match_store.py](../../mac-server/ingest/argos_ingest/match_store.py) | 159 | 매칭 점 검증과 INSERT(`is_raw=false`) |
| [ingest/argos_ingest/events.py](../../mac-server/ingest/argos_ingest/events.py) | 168 | `ARGOS_EVENTS` → `app.telemetry` |
| [api/argos_api/store.py](../../mac-server/api/argos_api/store.py) | 112 | API 연결 풀, 최신 위치·환경 읽기 |
| [api/argos_api/sessions.py](../../mac-server/api/argos_api/sessions.py) | 189 | 세션 상태 전이, 재연결 UPDATE, iPhone GPS INSERT |
| [api/argos_api/history.py](../../mac-server/api/argos_api/history.py) | 197 | 주행 목록과 경로 쿼리 |
| [postgres/sql/roles/](../../mac-server/postgres/sql/roles/), [postgres/roles.py](../../mac-server/postgres/roles.py) | 5개 파일, 34 | 로그인 역할 5개의 정의(역할당 한 파일)와 이를 적용하는 도우미 |
| [argos_reverse/clients.py](../../mac-server/reverse-geocoding/argos_reverse/clients.py) | 96~111행 | `app.environment` INSERT |
| [db-viewer/setup.py](../../mac-server/db-viewer/setup.py) | 30 | `argos_viewer` 의 로그인 파일을 만들고 역할 정의를 적용 |
| `mac-server/records/postgres/` | — | 적용이 끝난 migration 과 검증 기록. 실행하지 않는다 |

## 테이블 지도

| 객체 | 종류 | 핵심 컬럼 | 누가 쓰고 누가 읽는가 |
| --- | --- | --- | --- |
| `app.users` | 일반 테이블, PK `user_id` | `username`, `userid`(이메일, unique), `userpi`(배정된 Pi), `user_active` | 쓰기: 초기 2행은 `schema.sql:80` 이 `userpi` 까지 넣고, `userid`(이메일)는 설치 뒤 관리자 수동 SQL. 읽기: ingest(`userpi`), API(로그인, 최신 위치), 트리거 |
| `app.sessions` | 일반 테이블, PK `session_id`(text, `gen_random_uuid()`) | `user_id`, `device`(`pi0805`/`pi2304`), `started_at`, `stopped_at`, `paused_at`, `pauses`(tstzmultirange), `revision`, `start_request_id` | 쓰기: API `sessions.py`. 읽기: `app.session_at`, API 이력, 매처 역할(SELECT 권한) |
| `app.gps_points` | 하이퍼테이블, 청크 1일(`received_at`), PK `(point_id, received_at)` | `session_id`, `source_session_id`, `user_id`, `device`, `point_time`, `received_at`, `is_raw`, 좌표·속도, `hdop`/`horizontal_accuracy_m`, `details`(jsonb) | 쓰기: ingest `store.py`(raw), `match_store.py`(매칭), API `add_phone_points`(iPhone), API `_relink`(`session_id` UPDATE), 삭제 job. 읽기: API, 매처, 뷰어 |
| `app.telemetry` | 하이퍼테이블, 청크 1일, PK `(received_at, record_id)` | `kind`(`detections`/`video`/`other`), `stream`, `sequence`, `subject`, `event_id`, `payload`, `raw_payload`, `error` | 쓰기: ingest `events.py`, API `_relink`. 읽기: 뷰어, Grafana |
| `app.environment` | 하이퍼테이블, 청크 7일, PK `(device, received_at)` | `temperature_c` numeric(4,1), `humidity_pct`, `light_pct` | 쓰기: reverse-geocoding(`argos_environment_writer`). 읽기: API `store.environment` |
| `app.rides` | 뷰(`security_invoker=true`) | sessions ⋈ users ⋈ gps_points, 주행 중 점 1개당 1행 | 쓰기 없음. 읽기: 뷰어, Grafana. API 코드는 이 뷰를 읽지 않는다 |
| `app.session_at` / `app.assign_sample_session` | SQL 함수 / 트리거 함수 | 시각 → 주행 ID | 트리거 2개와 API `_relink`, `verify_sessions.sql` |
| `app.delete_points_outside_rides` | 프로시저 + TimescaleDB job | `config.keep` | 1분마다 실행 |

## 핵심 흐름

Pi 의 GPS 점 하나가 저장되고 읽히기까지:

1. ingest 가 디코딩한 배치를 받아 트랜잭션을 연다. `statement_timeout` 은 10초다
   ([store.py:49-50](../../mac-server/ingest/argos_ingest/store.py#L49)).
2. advisory lock 두 개를 잡는다: 전역 GPS insert 잠금 `(8767, 71)` 과 사용자별 잠금 `(8767, user_id)`
   ([db.py:13-15](../../mac-server/ingest/argos_ingest/db.py#L13), [db.py:29](../../mac-server/ingest/argos_ingest/db.py#L29), [db.py:47](../../mac-server/ingest/argos_ingest/db.py#L47)).
3. `app.users.userpi` 를 읽어 `device` 로 쓴다. 사용자가 없으면 `UnknownUser`, 같은 `source_session_id` 를
   다른 사용자가 이미 쓰고 있으면 `SessionConflict` 로 아무것도 저장하지 않는다
   ([store.py:53-62](../../mac-server/ingest/argos_ingest/store.py#L53)).
4. `clock_timestamp()` 를 한 번 읽어 배치 전체의 `received_at` 으로 쓰고 `executemany` 로 INSERT 한다
   ([store.py:64-67](../../mac-server/ingest/argos_ingest/store.py#L64)).
5. 행마다 `BEFORE INSERT` 트리거 `gps_session_link` 가 실행되어 `COALESCE(point_time, received_at)` 이
   속하는 주행을 `app.session_at` 으로 찾아 `session_id` 를 채운다. 없으면 NULL 이다
   ([schema.sql:233-243](../../mac-server/postgres/sql/schema.sql#L233)).
6. TimescaleDB 가 `received_at` 기준 1일 청크에 행을 넣는다([schema.sql:112](../../mac-server/postgres/sql/schema.sql#L112)).
7. 매처가 `point_id` 오름차순으로 새 raw 행을 읽고(이 컴포넌트 밖), 결과를 같은 테이블에 `is_raw=false` 로
   추가한다. `details` 에 두 원본 fix 의 `point_id`(`after_row`, `before_row`)가 들어간다
   ([match_store.py:24-28](../../mac-server/ingest/argos_ingest/match_store.py#L24), [match_store.py:108-118](../../mac-server/ingest/argos_ingest/match_store.py#L108)).
8. `session_id IS NULL` 인 행은 도착 1분이 지나면 1분 주기 job 이 삭제한다
   ([schema.sql:249-255](../../mac-server/postgres/sql/schema.sql#L249)).
9. API 의 최신 위치는 `user_id` 로 가장 새 raw 행 하나를 읽고([store.py:61-80](../../mac-server/api/argos_api/store.py#L61)),
   이력은 `session_id` 로 주행의 행을 읽어 페이지로 돌려준다([history.py:60-114](../../mac-server/api/argos_api/history.py#L60)).

주행 상태가 바뀔 때(Start/Pause/Resume/Finish, 12시간 만료)는 API 가 같은 사용자 잠금을 잡고
`app.sessions` 를 고친 뒤, 그 주행 시작 이후의 `gps_points`·`telemetry` 행에 대해 `session_id` 를 다시 계산해
달라진 행만 UPDATE 한다([sessions.py:52-61](../../mac-server/api/argos_api/sessions.py#L52), [sessions.py:119](../../mac-server/api/argos_api/sessions.py#L119)).

## 핵심 코드

### 1. `gps_points` 정의와 하이퍼테이블

```sql
CREATE TABLE app.gps_points (
    point_id bigint GENERATED ALWAYS AS IDENTITY,
    session_id text REFERENCES app.sessions(session_id),
    source_session_id text NOT NULL,
    user_id integer NOT NULL REFERENCES app.users(user_id),
    device text CONSTRAINT gps_points_device_check CHECK (device IN ('pi0805','pi2304','iphone08','iphone23')),
    point_time timestamptz,
    received_at timestamptz NOT NULL DEFAULT now(),
    is_raw boolean NOT NULL,
    ...
    details jsonb NOT NULL DEFAULT '{}'::jsonb,
    PRIMARY KEY (point_id, received_at),
    ...
);
SELECT public.create_hypertable('app.gps_points', public.by_range('received_at', INTERVAL '1 day'));
```

[schema.sql:82-112](../../mac-server/postgres/sql/schema.sql#L82). 파티션 키는 측정 시각이 아니라 DB 도착 시각
`received_at` 이다. `point_time` 은 NULL 일 수 있어(수신기가 시각을 주지 않을 때) 파티션 키로 쓸 수 없다.
기본 키에 `received_at` 이 들어간 것은 하이퍼테이블의 유일 인덱스가 파티션 컬럼을 포함해야 하기 때문이다.
따라서 `point_id` 단독의 유일성은 제약이 아니라 IDENTITY 생성으로만 보장된다. `session_id` 는 주행,
`source_session_id` 는 Pi 프로세스의 수집 세션으로 서로 독립이다.

### 2. raw 행의 출처별 CHECK

```sql
CONSTRAINT gps_points_raw_source_check CHECK (
    NOT is_raw
    OR ((device IS NULL OR device NOT IN ('iphone08','iphone23')) AND satellites_used IS NOT NULL AND fix_quality IS NOT NULL)
    OR (device IN ('iphone08','iphone23') AND point_time IS NOT NULL AND lat IS NOT NULL AND horizontal_accuracy_m IS NOT NULL)),
CHECK (is_raw OR (point_time IS NOT NULL AND lat IS NOT NULL AND lon IS NOT NULL))
```

[schema.sql:106-110](../../mac-server/postgres/sql/schema.sql#L106). 한 테이블에 세 종류의 행이 있으므로 종류별
필수 컬럼을 CHECK 로 강제한다. Pi raw 행은 위성 수와 fix quality 가 있어야 하고(좌표는 NULL 가능: fix 없는
점도 저장된다), iPhone raw 행은 시각·좌표·정확도 반경이 있어야 하며, 매칭 행은 시각과 좌표가 있어야 한다.

### 3. 시각 → 주행: `app.session_at`

```sql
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
```

[schema.sql:209-219](../../mac-server/postgres/sql/schema.sql#L209). 주행 소속의 유일한 정의다. 조건은 네 가지다:
같은 사용자이고 기기가 그 주행의 Pi 이거나 짝지어진 폰 라벨일 것, 시각이 `[started_at, stopped_at]` 안일 것
(끝나지 않은 주행은 시작 후 12시간까지), 현재 일시정지 중이면 `paused_at` 이전일 것, 끝난 일시정지 구간
`pauses` 에 들어 있지 않을 것. 일시정지 구간은 `tstzmultirange` 한 컬럼에 `[시작, 끝)` 범위로 쌓이고
`<@`(포함) 연산자 하나로 검사한다.

### 4. INSERT 트리거

```sql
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
```

[schema.sql:225-239](../../mac-server/postgres/sql/schema.sql#L225). `gps_points` 와 `telemetry` 가 같은 함수를 쓴다
([schema.sql:242-245](../../mac-server/postgres/sql/schema.sql#L242)). 마지막 대입은 무조건 실행되므로, 쓰는 쪽이
`session_id` 를 넣어 보내도 트리거가 계산한 값으로 덮어쓴다. 넣어 보낸 `session_id` 는 `user_id` 가 NULL 일 때
사용자와 기기를 찾는 데만 쓰인다(`gps_points.user_id` 는 NOT NULL 이라 이 분기는 telemetry 용이다).
측정 시각이 없으면 도착 시각으로 소속을 계산한다. 트리거는 INSERT 에만 걸려 있어 이후 세션이 바뀌면
API 의 `_relink` 가 UPDATE 로 맞춘다.

### 5. 주행 밖 점 삭제 job

```sql
CREATE PROCEDURE app.delete_points_outside_rides(job_id integer, config jsonb)
LANGUAGE plpgsql AS $$
BEGIN
 DELETE FROM app.gps_points
 WHERE session_id IS NULL AND received_at < now() - (config->>'keep')::interval;
END $$;
SELECT public.add_job('app.delete_points_outside_rides', INTERVAL '1 minute', config => '{"keep":"1 minute"}');
```

[schema.sql:249-255](../../mac-server/postgres/sql/schema.sql#L249). TimescaleDB 의 사용자 정의 job 이다. 청크 단위
`drop_chunks` 가 아니라 행 단위 `DELETE` 다(같은 청크에 주행 점과 주행 밖 점이 섞여 있기 때문이다).
`is_raw` 조건이 없으므로 주행 밖의 매칭 행도 지운다. 보관 기간은 job 의 `config` 에 있어 `alter_job` 으로 바꾼다.
한 점이 실제로 남아 있는 시간은 1분~2분 사이다(1분 경과 조건 + 1분 주기).

### 6. 세션 제약과 일시정지 기록

```sql
    paused_at timestamptz,
    pauses tstzmultirange NOT NULL DEFAULT '{}',
    revision integer NOT NULL DEFAULT 0 CHECK(revision>=0),
    CHECK(paused_at IS NULL OR (paused_at>=started_at AND stopped_at IS NULL)),
    UNIQUE(user_id,start_request_id)
);
...
CREATE UNIQUE INDEX one_active_session ON app.sessions USING btree (user_id) WHERE (stopped_at IS NULL);
```

[schema.sql:34-39](../../mac-server/postgres/sql/schema.sql#L34), [schema.sql:68](../../mac-server/postgres/sql/schema.sql#L68).
사용자당 끝나지 않은 주행은 부분 유일 인덱스로 하나만 허용된다. `UNIQUE(user_id,start_request_id)` 는 Start
재전송을 같은 주행으로 돌려주는 근거다([sessions.py:125-129](../../mac-server/api/argos_api/sessions.py#L125)).
Resume 은 `pauses=pauses+tstzmultirange(tstzrange(paused_at,now,'[)'))` 로 구간을 합치고 `paused_at` 을 NULL 로
돌린다([sessions.py:151-156](../../mac-server/api/argos_api/sessions.py#L151)). 일시정지 중 Finish 도 같은 방식으로
구간을 닫는다([sessions.py:158-164](../../mac-server/api/argos_api/sessions.py#L158)).

### 7. 최신 위치 쿼리와 그 인덱스

```sql
CREATE INDEX gps_points_user_time ON app.gps_points(user_id,COALESCE(point_time,received_at) DESC);
```
```sql
FROM app.gps_points p
WHERE p.user_id = u.user_id AND p.is_raw
ORDER BY COALESCE(p.point_time, p.received_at) DESC,
         p.received_at DESC, p.point_id DESC
LIMIT 1
```

[schema.sql:116](../../mac-server/postgres/sql/schema.sql#L116), [store.py:72-76](../../mac-server/api/argos_api/store.py#L72).
인덱스의 식과 쿼리의 첫 정렬 식이 같다. `device` 나 `session_id` 로 거르지 않으므로 Pi 점이든 iPhone 점이든,
주행 중이든 아니든 가장 새 raw 점이 나온다. 실제 실행 계획은 이 분석에서 확인하지 않았다.

## 설계 결정과 근거

| 결정 | 버린 대안 | 이유 | 근거 코드 |
| --- | --- | --- | --- |
| raw 와 매칭 점을 한 테이블에 두고 `is_raw` 로 구분 | `matched_points` 등 별도 테이블 | 두 종류가 같은 주행·사용자·시각 축을 공유하고, 이력 쿼리가 둘을 한 번에 합친다. 소속 계산(트리거)과 삭제 job 도 한 벌이면 된다 | [schema.sql:90](../../mac-server/postgres/sql/schema.sql#L90), [history.py:99-110](../../mac-server/api/argos_api/history.py#L99), [verify_gps_points.sql:15-19](../../mac-server/postgres/verify_gps_points.sql#L15) |
| GPS 는 append-only, 중복 제거 없음 | 해시/이벤트 ID 유일 제약 | ACK 가 불확실할 때 재전송을 그대로 받아 유실을 피한다. `details` 주석이 "Not a deduplication key" 라고 명시한다 | [store.py:1-4](../../mac-server/ingest/argos_ingest/store.py#L1), [schema.sql:118](../../mac-server/postgres/sql/schema.sql#L118), [schema.sql:123](../../mac-server/postgres/sql/schema.sql#L123) |
| 파티션 키는 `received_at` | `point_time` | `point_time` 은 NULL 가능하고 늦게 올 수 있다. 도착 시각은 항상 있고 단조에 가깝다 | [schema.sql:88-89](../../mac-server/postgres/sql/schema.sql#L88), [schema.sql:120](../../mac-server/postgres/sql/schema.sql#L120) |
| 주행 소속을 DB 트리거로 계산 | 쓰는 서비스마다 계산 | 쓰는 경로가 셋(ingest raw, 매처, API 폰 업로드)이라 규칙을 한 곳에 둔다 | [schema.sql:242-245](../../mac-server/postgres/sql/schema.sql#L242) |
| 주행 ID 는 DB 가 생성, Pi 의 ID 는 `source_session_id` 로 분리 | Pi 프로세스 ID 로 주행 생성 | Pi 재시작이 주행을 만들지 않게 한다 | [schema.sql:28](../../mac-server/postgres/sql/schema.sql#L28), [schema.sql:259](../../mac-server/postgres/sql/schema.sql#L259) |
| 일시정지를 `tstzmultirange` 한 컬럼에 | 별도 `pauses` 테이블 | 소속 판정이 `<@` 한 번이고 세션 행 하나만 읽으면 된다 | [schema.sql:35](../../mac-server/postgres/sql/schema.sql#L35), [schema.sql:217](../../mac-server/postgres/sql/schema.sql#L217) |
| 주행 밖 점은 1분 뒤 행 삭제 | 전부 보관 / 청크 보존 정책 | 주행 밖 점은 현재 위치용일 뿐이다. 주행 점은 같은 청크에 있어 청크 삭제를 쓸 수 없다 | [schema.sql:247-255](../../mac-server/postgres/sql/schema.sql#L247) |
| iPhone 점은 `device` 라벨로 구분, 라벨은 서버가 정함 | 클라이언트가 보낸 기기명 | 라벨은 Pi 와의 짝을 뜻하며 인증된 주행의 Pi 에서 유도한다 | [sessions.py:181-182](../../mac-server/api/argos_api/sessions.py#L181), [schema.sql:121](../../mac-server/postgres/sql/schema.sql#L121) |
| `hdop` 와 `horizontal_accuracy_m` 을 별도 컬럼 | 하나의 "정확도" 컬럼 | 단위와 의미가 달라 서로 바꿔 쓸 수 없다 | [schema.sql:122](../../mac-server/postgres/sql/schema.sql#L122) |
| 순서와 경합은 advisory lock 으로 | 직렬화 격리 수준 | GPS insert 를 한 번에 한 트랜잭션으로 줄여 커밋 순서를 `point_id` 순서와 맞추고, 사용자 잠금으로 세션 변경과 insert 를 직렬화한다 | [db.py:23-29](../../mac-server/ingest/argos_ingest/db.py#L23), [sessions.py:49](../../mac-server/api/argos_api/sessions.py#L49) |
| 역할을 용도별로 분리 | 모든 서비스가 소유자 로그인 | 뷰어와 환경 기록자가 다른 테이블을 건드릴 수 없게 한다 | [postgres/sql/roles/](../../mac-server/postgres/sql/roles/) |

**왜 PostgreSQL + TimescaleDB 인가.** 코드에서 확인되는 근거는 세 가지다. (1) 세션·사용자는 관계형
제약(FK, 부분 유일 인덱스, CHECK, multirange)이 필요하고, 점과 세션을 한 트랜잭션·한 트리거로 묶는다.
(2) 시계열 세 테이블은 시간 청크로 나뉘고 주기 작업을 DB 안의 job 으로 돌린다. (3) 읽는 쪽이 전부 표준 SQL 이다
(LATERAL, CTE, 행 비교 커서). 다른 시계열 DB 와의 성능 비교는 하지 않았다.

**인덱스와 받치는 쿼리**

| 인덱스 | 쿼리 |
| --- | --- |
| `gps_points_user_time (user_id, COALESCE(point_time,received_at) DESC)` | 최신 위치([store.py:72-76](../../mac-server/api/argos_api/store.py#L72)), 최근 fix([store.py:103-107](../../mac-server/api/argos_api/store.py#L103)), `_relink` 의 범위 조건([sessions.py:58](../../mac-server/api/argos_api/sessions.py#L58)) |
| `gps_points_ride_cursor (session_id, point_id)` | 주행 이력의 `session_id = ...` 조건([history.py:68](../../mac-server/api/argos_api/history.py#L68), [history.py:91](../../mac-server/api/argos_api/history.py#L91)), `rides` 뷰 조인 |
| `gps_points_session_cursor (source_session_id, point_id)` | 수집 세션 소유자 확인([store.py:58-59](../../mac-server/ingest/argos_ingest/store.py#L58), [match_store.py:134-136](../../mac-server/ingest/argos_ingest/match_store.py#L134)) |
| `gps_points_arrival (received_at DESC, point_id DESC)` | 뷰어의 최근 도착 조회([db-viewer/README.md:34-38](../../mac-server/db-viewer/README.en.md#L36)) |
| `gps_points_session_time (source_session_id, point_time DESC)` | 읽은 Python 코드에서 이 순서를 쓰는 쿼리는 찾지 못함 |
| `sessions_user_time (user_id, started_at DESC)` | 현재 주행([sessions.py:86](../../mac-server/api/argos_api/sessions.py#L86)), 주행 목록([history.py:38-41](../../mac-server/api/argos_api/history.py#L38)) |
| `telemetry_delivery (stream, sequence)`, `telemetry_identity (subject, event_id)` | 이벤트 재전달·중복 발행 확인([events.py:119-126](../../mac-server/ingest/argos_ingest/events.py#L119)) |

**역할과 권한**(2026-10-12 이후 역할당 한 파일 `postgres/sql/roles/<역할>.sql` 에만 정의한다. `schema.sql` 에는 GRANT 가 없고, 각 서비스의 setup 스크립트가 `postgres/roles.py` 로 그 파일을 적용하며 비밀번호를 설정한다)

| 역할 | 권한 | 근거 |
| --- | --- | --- |
| `argos_viewer` | `app` 의 모든 테이블·뷰 SELECT. 역할 기본값 `default_transaction_read_only=on`, `statement_timeout='30s'` | [argos_viewer.sql](../../mac-server/postgres/sql/roles/argos_viewer.sql) |
| `grafana_reader` | `app` 의 모든 테이블·뷰 SELECT. 연결 10개 제한, 읽기 전용 기본값, `statement_timeout='15s'` | [grafana_reader.sql](../../mac-server/postgres/sql/roles/grafana_reader.sql) |
| `argos_api_reader` | 읽기 + `sessions` INSERT/UPDATE + `gps_points` INSERT + `session_id` 컬럼 UPDATE. `rides` 뷰 권한은 없다 | [argos_api_reader.sql:23-28](../../mac-server/postgres/sql/roles/argos_api_reader.sql#L23) |
| `argos_environment_writer` | `app.environment` INSERT 만(SELECT 없음) | [argos_environment_writer.sql](../../mac-server/postgres/sql/roles/argos_environment_writer.sql) |
| `argos_matched_ingest` | ingest 프로세스 전체(GPS·이벤트 consumer, 매처)의 유일한 로그인. `app` 의 모든 테이블·시퀀스에 ALL, 함수 EXECUTE. 슈퍼유저가 아니고 `app` 밖 권한은 없다 | [argos_matched_ingest.sql:10-13](../../mac-server/postgres/sql/roles/argos_matched_ingest.sql#L10), [db.py:4-8](../../mac-server/ingest/argos_ingest/db.py#L4) |
| DB 소유자(`POSTGRES_USER`) | ingest 는 더 이상 쓰지 않는다(커밋 `83db76c` 이전에는 GPS·이벤트 consumer 가 썼다). 스키마 적용과 역할 생성에 쓴다 | [20261012_050_ingest_role_grants.sql](../../mac-server/records/postgres/migrations/20261012_050_ingest_role_grants.sql) |

## 실패 시 동작

- **DB 컨테이너 재시작**: `restart: unless-stopped`, 데이터는 외부 볼륨 `argos-postgres-data` 에 있다
  ([compose.yaml:5](../../mac-server/postgres/compose.yaml#L5), [compose.yaml:22-25](../../mac-server/postgres/compose.yaml#L22)).
  `schema.sql` 은 `docker-entrypoint-initdb.d` 에 마운트되어 새 볼륨에서만 실행된다([compose.yaml:14](../../mac-server/postgres/compose.yaml#L14)).
- **쓰는 중 DB 끊김**: GPS 배치는 한 트랜잭션이라 전부 저장되거나 전혀 저장되지 않는다. 커밋이 ACK 보다 먼저이므로
  실패하면 브로커가 다시 전달한다(재전달 처리는 ingest 문서 범위). 이벤트는 실패 시 5초 뒤 재전달을 요청한다
  ([events.py:151-153](../../mac-server/ingest/argos_ingest/events.py#L151)).
- **커밋은 됐는데 ACK 가 유실**: GPS 는 같은 배치가 다시 저장되어 행이 중복된다(새 `point_id`). 이벤트는
  `(stream, sequence)` 조회로 걸러 다시 저장하지 않는다([events.py:119-121](../../mac-server/ingest/argos_ingest/events.py#L119)).
- **잘못된 입력**: 범위를 벗어난 좌표, 허용되지 않은 `device`, 필수 값이 빠진 raw 행은 CHECK 위반으로 그 트랜잭션
  전체가 실패한다([schema.sql:102-110](../../mac-server/postgres/sql/schema.sql#L102)). JSON 이 아닌 이벤트는 버리지 않고
  `raw_payload` 와 `error` 로 저장한다([events.py:59-61](../../mac-server/ingest/argos_ingest/events.py#L59)).
- **늦게 도착한 점**: 소속은 `point_time` 으로 계산되므로 주행 구간의 점은 늦게 와도 그 주행에 붙고, 일시정지
  구간의 점은 붙지 않는다. 주행에 붙지 않으면 도착 1분 뒤 삭제 대상이 된다.
- **`userpi` 가 비어 있으면**: `device` 가 NULL 로 저장되고 `session_at` 의 기기 조건을 만족하지 못해 어떤 주행에도
  붙지 않는다. `schema.sql:80` 이 두 라이더의 `userpi` 를 넣으므로 새 설치에서는 생기지 않는다. 설치 뒤 남는 필수
  단계는 `userid`(Google 이메일) 설정이다([README.md:131-134](../../mac-server/postgres/README.en.md#L133)).
- **세션 명령 재전송/경합**: 사용자 잠금 안에서 `revision` 을 비교해, 정확히 한 단계 뒤의 같은 상태면 기존 결과를
  돌려주고 그 밖의 불일치는 충돌로 거부한다([sessions.py:112-117](../../mac-server/api/argos_api/sessions.py#L112)).
- **Finish 없이 방치된 주행**: 시작 12시간 뒤부터 `session_at` 이 더 이상 점을 붙이지 않는다. 행의 `stopped_at` 은
  그 사용자의 다음 API 호출 때 `_expire` 가 채운다([sessions.py:64-77](../../mac-server/api/argos_api/sessions.py#L64)).
- **환경 값 INSERT 실패**: 연결 2초, 문장 3초 제한 후 예외를 올리고 호출 쪽이 경고만 남긴다. 재시도 큐는 없다
  ([clients.py:104-111](../../mac-server/reverse-geocoding/argos_reverse/clients.py#L104)).

## 한계와 알려진 문제

- **GPS 중복 행**: 유일 제약이 없어 재전달된 배치와 재업로드된 폰 점이 그대로 두 번 들어간다. 이력 쿼리에도
  중복 제거가 없다. 매칭 행도 같은 구간을 다시 매칭하면 `details.event_id` 가 같은 행이 또 생긴다.
- **일시정지 중의 점은 보존되지 않는다**: `session_id` 가 NULL 이므로 삭제 job 대상이다. Resume 뒤 `_relink` 는
  남아 있는 행만 다시 붙일 수 있고, 지워진 행은 되살릴 수 없다. 일시정지 구간을 나중에 줄이는 기능은 없다.
- **압축·보존 정책 없음**: 주행 점은 영구히 남고 압축되지 않는다. `telemetry` 는 원본 JSON 과 원본 바이트를
  둘 다 보관한다. 행 단위 DELETE 는 죽은 튜플을 남기며 정리는 autovacuum 에 맡겨져 있다(설정은 기본값, 확인하지 못함).
- **ingest 역할의 권한이 넓다**: 프로세스 전체가 `argos_matched_ingest` 로 로그인하고 이 역할은 `app` 전체에 ALL 을
  가진다([argos_matched_ingest.sql:10-13](../../mac-server/postgres/sql/roles/argos_matched_ingest.sql#L10)). 슈퍼유저는 아니지만, 매처만 좁은 권한을 쓰던 분리는 없어졌다. `argos_api_reader` 는
  API 가 쓰는 것만 받는다(위 표).
- **`argos_viewer` 의 읽기 전용 기본값은 강제가 아니다**: `default_transaction_read_only` 는 세션에서 바꿀 수 있는
  기본값이고, 실제 차단은 SELECT 권한만 부여한 데서 나온다.
- **백업**: 자동 백업이나 PITR 설정은 이 폴더에 없다. README 는 변경 전 수동 `pg_dump` 를 요구한다.
- **미검증**: 실제 야외 주행 데이터로 `is_raw=false` 행이 쌓이는지와 이력 표시는 AGENTS.md 의 Open items 에
  미검증으로 남아 있다. 이 분석은 DB 에 접속하지 않았으므로 행 수, 청크 수, 쿼리 계획, job 실행 이력은 확인하지 않았다.
- **테스트**: 이 폴더에 테스트는 없다. 스키마는 ingest/API 테스트와 sim-stack 이 `schema.sql` 을 일회용 DB 에
  올려 검증한다([README.md:35-38](../../mac-server/postgres/README.en.md#L37)). 삭제 job 을 다루는 테스트는 찾지 못했다.

## 문서와 다른 점

- [postgres/README.md:80-81](../../mac-server/postgres/README.en.md#L82) 과 SCHEMA_REVIEW.md 는 일시정지/주행 밖 데이터가
  "remains available/queryable" 이라고 쓰지만, 코드상 `gps_points` 의 그런 행은 도착 1분 뒤 삭제된다
  ([schema.sql:252-253](../../mac-server/postgres/sql/schema.sql#L252)). 같은 README 53~55행은 삭제를 설명한다.
  `telemetry` 의 주행 밖 행은 삭제되지 않는다.
- [verify_sessions.sql:5](../../mac-server/postgres/verify_sessions.sql#L5) 는 `app.rides` 가 존재하면 예외를 낸다
  (옛 `rides` 테이블 점검). 현재 스키마는 같은 이름의 뷰를 만들고([schema.sql:125](../../mac-server/postgres/sql/schema.sql#L125)),
  [verify_gps_points.sql:31](../../mac-server/postgres/verify_gps_points.sql#L31) 은 그 뷰가 없으면 예외를 낸다.
  두 점검이 서로 모순되며, 읽은 대로라면 `verify_sessions.sql` 은 현재 스키마에서 실패한다(실행해 보지는 않았다).
- 분석 당시 `argos_api_reader` 의 권한이 두 파일에서 달랐다(`schema.sql` 은 좁은 권한, `api/sql/reader.sql` 은 `app` 전체 ALL).
  2026-10-12 에 좁은 쪽 하나로 통일됐다. 운영 DB 의 실제 권한도 좁은 쪽이었다(통일 작업에서 확인).
- 분석 당시 `db-viewer/setup.py` 는 `ALTER DEFAULT PRIVILEGES FOR ROLE root` 로 소유자 이름을 `root` 로 가정했다.
  지금의 [argos_viewer.sql:14](../../mac-server/postgres/sql/roles/argos_viewer.sql#L14) 은 `FOR ROLE` 없이 실행하는 소유자 기준으로 적용한다.

## 예상 질문과 답변

**Q1. 왜 raw 점과 맵매칭 점을 한 테이블에 두었는가?**
둘 다 "어느 사용자의 어느 시각 좌표"이고 같은 주행 소속 규칙을 따른다. 한 테이블이면 트리거, 삭제 job, 권한이
한 벌이고 이력 쿼리가 `is_raw` 로 갈라 읽은 뒤 합친다([history.py:99-110](../../mac-server/api/argos_api/history.py#L99)).
종류별로 다른 필수 컬럼은 CHECK 두 개로 강제한다([schema.sql:106-110](../../mac-server/postgres/sql/schema.sql#L106)).
대가로 매칭 행에서는 위성 수·hdop 같은 컬럼이 NULL 로 남는다.

**Q2. 같은 GPS 메시지가 두 번 오면 어떻게 되는가?**
두 번 저장된다. `store.py` 는 중복을 확인하지 않고([store.py:1-4](../../mac-server/ingest/argos_ingest/store.py#L1)),
테이블에는 `(point_id, received_at)` 외의 유일 제약이 없다. 유실보다 중복을 택한 것이며, 중복 행은 서로 다른
`point_id` 와 `received_at` 을 갖는다. 이력 쿼리는 이를 제거하지 않으므로 같은 시각의 점이 두 번 나올 수 있다.
반면 영상 이벤트는 `(stream, sequence)` 와 `(subject, event_id)` 조회로 걸러진다([events.py:119-131](../../mac-server/ingest/argos_ingest/events.py#L119)).

**Q3. 이벤트 중복 확인을 유일 인덱스가 아니라 SELECT 로 하는 이유는?**
`telemetry` 는 `received_at` 으로 나뉜 하이퍼테이블이라 유일 인덱스에 `received_at` 이 들어가야 하고, 그러면
`(stream, sequence)` 만의 유일성을 제약으로 표현할 수 없다. 그래서 일반 인덱스 두 개로 조회하고
([schema.sql:162-163](../../mac-server/postgres/sql/schema.sql#L162)), 조회와 INSERT 사이의 경합은 advisory lock
`(8767, 72)` 로 막는다([db.py:32-38](../../mac-server/ingest/argos_ingest/db.py#L32)). 이 잠금을 잡지 않는 다른
쓰기 경로가 생기면 보장이 깨진다.

**Q4. 점이 어느 주행에 속하는지는 정확히 어떻게 정해지는가?**
`BEFORE INSERT` 트리거가 `COALESCE(point_time, received_at)` 을 `app.session_at` 에 넘긴다
([schema.sql:233-238](../../mac-server/postgres/sql/schema.sql#L233)). 함수는 같은 사용자·같은 Pi(또는 짝 폰)의 주행 중
시각이 시작~종료 사이이고 일시정지 구간 밖인 것을 고른다([schema.sql:211-218](../../mac-server/postgres/sql/schema.sql#L211)).
기준이 도착 시각이 아니라 측정 시각이라 늦게 도착한 점도 올바른 주행에 붙는다. 쓰는 쪽이 보낸 `session_id` 는
트리거가 덮어쓴다.

**Q5. 점이 먼저 들어오고 세션 상태가 나중에 바뀌면?**
트리거는 INSERT 시점의 세션 상태만 본다. 그래서 API 가 상태를 바꿀 때마다 주행 시작 이후의 그 사용자 행에 대해
`session_at` 을 다시 계산하고 값이 달라진 행만 UPDATE 한다([sessions.py:52-61](../../mac-server/api/argos_api/sessions.py#L52)).
ingest 와 API 가 같은 사용자 advisory lock `(8767, user_id)` 을 잡으므로 insert 와 상태 변경이 섞이지 않는다
([db.py:41-47](../../mac-server/ingest/argos_ingest/db.py#L41), [sessions.py:49](../../mac-server/api/argos_api/sessions.py#L49)).
단, 이미 삭제된 주행 밖 행은 다시 붙일 수 없다.

**Q6. 일시정지는 어떻게 저장하고, 여러 번 일시정지하면?**
현재 일시정지는 `paused_at` 한 값, 끝난 일시정지는 `pauses`(tstzmultirange)에 `[시작, 끝)` 범위로 누적된다
([schema.sql:34-35](../../mac-server/postgres/sql/schema.sql#L34), [sessions.py:151-156](../../mac-server/api/argos_api/sessions.py#L151)).
횟수 제한은 없고 판정은 `NOT sampled_at <@ pauses` 한 줄이다. CHECK 가 `paused_at` 은 시작 이후이고 종료된 주행에는
없도록 강제한다([schema.sql:37](../../mac-server/postgres/sql/schema.sql#L37)). 일시정지 중의 점은 주행에 붙지 않고
1분 뒤 삭제된다.

**Q7. 주행 밖 점을 1분 만에 지우면 현재 위치는 어떻게 보여 주는가?**
현재 위치는 사용자의 가장 새 raw 행 하나만 있으면 되고, 그 쿼리는 `session_id` 를 보지 않는다
([store.py:72-76](../../mac-server/api/argos_api/store.py#L72)). Pi 가 계속 보내는 동안에는 지난 1분 안의 행이 항상 있다.
Pi 가 1~2분 이상 멈추면 주행 밖 사용자의 행이 모두 사라져 최신 위치가 NULL 로 나온다(주행 중 점은 남는다).
보관 기간은 `alter_job` 의 `config.keep` 으로 바꾼다([schema.sql:255](../../mac-server/postgres/sql/schema.sql#L255)).

**Q8. TimescaleDB 의 어떤 기능을 실제로 쓰는가? 압축이나 보존 정책은?**
쓰는 것은 두 가지다: 시간 청크 분할(`gps_points`·`telemetry` 1일, `environment` 7일 —
[schema.sql:112](../../mac-server/postgres/sql/schema.sql#L112), [157](../../mac-server/postgres/sql/schema.sql#L158), [178](../../mac-server/postgres/sql/schema.sql#L179))과
job 스케줄러(`add_job`). 압축 정책, `add_retention_policy`, continuous aggregate 는 `schema.sql` 에 없다.
청크 분할의 이득은 `received_at` 범위 조건이 있는 쿼리와 향후 청크 단위 압축·삭제를 붙일 수 있다는 점이며,
현재 데이터 규모에서의 성능 차이는 측정하지 않았다.

**Q9. 기본 키가 왜 `(point_id, received_at)` 인가? `point_id` 만으로 충분하지 않은가?**
하이퍼테이블의 유일 인덱스는 파티션 컬럼을 포함해야 해서다([schema.sql:101](../../mac-server/postgres/sql/schema.sql#L101)).
`point_id` 는 `GENERATED ALWAYS AS IDENTITY` 라 값 자체는 겹치지 않지만 제약으로 보장되는 것은 쌍의 유일성이다.
매처와 이력 커서는 `point_id` 를 순서 키로 쓰며, 커밋 순서가 `point_id` 순서와 어긋나지 않도록 전역 insert 잠금을
둔다([db.py:23-29](../../mac-server/ingest/argos_ingest/db.py#L23)). API 의 폰 업로드는 사용자 잠금만 잡고 이 전역
잠금은 잡지 않는다([sessions.py:174-175](../../mac-server/api/argos_api/sessions.py#L174)).

**Q10. `device` 의 `iphone08`/`iphone23` 은 무엇인가? 폰을 바꾸면?**
폰 하드웨어 식별자가 아니라 "pi0805 의 짝 폰", "pi2304 의 짝 폰" 이라는 라벨이다
([schema.sql:121](../../mac-server/postgres/sql/schema.sql#L121)). API 가 인증된 주행의 `device` 에서 라벨을 정하고
클라이언트가 보낸 이름은 쓰지 않는다([sessions.py:181-182](../../mac-server/api/argos_api/sessions.py#L181)).
같은 짝 관계가 `session_at` 에도 하드코딩되어 있어([schema.sql:213-214](../../mac-server/postgres/sql/schema.sql#L213))
Pi 를 추가하려면 CHECK, 함수, API 의 `devices.py` 를 함께 고쳐야 한다. 폰을 바꿔도 라벨은 같다.

**Q11. PostGIS 를 쓰는가?**
한 곳에서 쓴다. 뷰 `app.ride_paths` 가 주행 한 건당 한 행으로 거리(`distance_m`), 이동 시간(`moving_s`),
경로 선(`path`)을 `ST_Distance`(geography)와 `ST_MakeLine` 으로 계산하고, Grafana rider-stats 대시보드의
합계·일별 거리·평균 속도·주행 표가 이 뷰를 읽는다(2026-10-12 추가, Argos 커밋 `8fff6dc`). 10초 넘는 간격과
72 km/h 넘는 점프는 거리에서 뺀다. 좌표 저장은 여전히 `lat`/`lon` double precision 두 컬럼이고, ingest·API·
reverse-geocoding 코드에는 `ST_` 함수 호출이 없다. 생성 geometry
컬럼과 공간 인덱스는 쓰이지 않아 migration 030 에서 제거됐고 `verify_gps_points.sql:4-7` 이 그 부재를 점검한다.
공간 연산(맵매칭)은 OSRM 이 한다.

**Q12. 보안: 뷰어 계정이 유출되면 무엇이 가능한가?**
`argos_viewer` 는 `app` 의 SELECT 만 있어 읽기는 전부 가능하고 쓰기는 불가능하다
([argos_viewer.sql:11-12](../../mac-server/postgres/sql/roles/argos_viewer.sql#L11), [verify_gps_points.sql:34-37](../../mac-server/postgres/verify_gps_points.sql#L34)).
포트는 `127.0.0.1` 에만 바인딩되어 Mac 밖에서는 직접 접속할 수 없다([compose.yaml:9](../../mac-server/postgres/compose.yaml#L9)).
읽을 수 있는 내용에는 라이더의 위치 이력과 이메일(`users.userid`)이 포함된다. 더 약한 부분은 ingest 와 API 의 역할이
`app` 스키마 전체에 쓰기 권한을 가진 것이다.

**Q13. 데이터가 얼마나 빨리 늘어나는가?**
실측 수치는 없다. 추정에 필요한 요소는 다음과 같다. `gps_points` 한 행: bigint 1, timestamptz 2, double 7, integer 3,
boolean 1, text 3(`session_id` 는 UUID 문자열 36자, `source_session_id` 는 가변, `device` 6~8자), jsonb `details`
(raw 는 `{"utc":[6개 값]}`, 폰은 `{"source":"iphone"}`, 매칭은 키 9개 — [match_store.py:108-118](../../mac-server/ingest/argos_ingest/match_store.py#L108)),
여기에 튜플 헤더와 인덱스 6개(PK + 5)의 항목이 더해진다. 행 수는 (Pi 점 주기 + 폰 점 주기 + 매칭 점 수) × 주행 시간이고,
주행 밖 점은 1분 뒤 지워지므로 누적되는 것은 주행 중 점뿐이다. Pi 의 전송 주기는 이 컴포넌트 코드에서 확인하지 못했다.

**Q14. 가장 약한 부분은?**
세 가지다. GPS 중복을 저장 단계에서도 읽기 단계에서도 걸러내지 않는 점, 자동 백업이 없는 단일 컨테이너·단일 볼륨인 점,
그리고 권한 분리가 일부만 적용된 점(ingest 와 API 의 역할이 모두 `app` 전체 권한)이다. 삭제 job 은 테스트가 없고
일시정지 중 점까지 지운다는 부작용이 있다.

## 30초 답변

데이터베이스는 Mac 의 TimescaleDB 컨테이너 하나이고 `app` 스키마에 테이블 다섯 개와 뷰 두 개가 있다.
GPS 는 Pi 측정값, iPhone 측정값, 맵매칭 결과를 모두 `gps_points` 한 테이블에 append-only 로 쌓고 `is_raw` 와
`device` 로 구분하며, 중복 제거는 하지 않는다. 점이 들어올 때 트리거가 측정 시각으로 주행을 찾아 `session_id` 를
채우는데, 일시정지 구간은 multirange 컬럼으로 제외하고 세션이 바뀌면 API 가 다시 계산한다. 주행에 속하지 않는 점은
현재 위치용이라 1분 뒤 TimescaleDB job 이 지우고, 주행 점은 지우지 않는다. PostGIS 는 주행 거리를 계산하는 `ride_paths` 뷰에 쓰고, 그 값을 Grafana 가 읽는다. 압축·보존 정책과 자동 백업이
없다는 점이 현재의 한계다.
