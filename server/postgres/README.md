# Argos PostgreSQL

**한국어** · [English](README.en.md)

Mac의 유일한 데이터베이스다. 컨테이너 `argos-postgres-postgres-1`(TimescaleDB/PostGIS
이미지), 데이터베이스 `argos`, 애플리케이션 스키마 `app`이며, Mac 루프백 포트 5432에서 돈다.
[db-viewer](../db-viewer/README.md)에 설명된 읽기 전용 로그인으로 Beekeeper Studio에서
살펴본다.

## 파일

| 파일 | 용도 |
|---|---|
| `sql/schema.sql` | 현재 스키마 전체. 새 빈 데이터베이스의 유일한 원본이며, 시뮬레이션 스택이 마운트하고 ingest와 API 테스트가 불러온다 |
| `compose.yaml`, `environment.yaml` | 컨테이너. 실행 중인 컨테이너가 두 파일로 만들어졌으므로 두 파일을 함께 넘긴다 |
| `postgres.env` | 관리자 자격 증명 (Git에 없음) |
| `apply-schema.sh` | `sql/schema.sql`을 빈 `argos` 데이터베이스에 불러온다. 테이블이 있으면 거부한다 |
| `verify_sessions.sql`, `verify_telemetry.sql`, `verify_gps_points.sql` | 라이브 스키마의 읽기 전용 점검 |
| `roles.py`, `sql/roles/` | 데이터베이스 로그인마다 하나씩 있는 정의(속성, 설정, 권한)와 이를 비밀번호와 함께 적용하는 헬퍼 |
| [SCHEMA_REVIEW.md](SCHEMA_REVIEW.md) | 무엇이 저장되는지 한 문단으로 요약 |

적용된 마이그레이션, 검증 보고서, 일산 시연 데이터는 기록으로
[../../docs/records/postgres/](../../docs/records/postgres/)에 보관한다.

## 실행과 점검

`server/postgres`에서:

```sh
docker compose -f compose.yaml -f environment.yaml up -d
docker compose -f compose.yaml -f environment.yaml ps
# Read-only checks, as the administrator inside the container:
docker compose exec -T postgres sh -c 'exec psql -X -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d argos' < verify_sessions.sql
```

데이터는 외부 Docker 볼륨 `argos-postgres-data`에 있다.
이 폴더에는 테스트 묶음이 없다. 스키마는 `sql/schema.sql`을 일회용 데이터베이스에
불러오는 [ingest](../ingest/README.md)와 [API](../api/README.md) 테스트, 그리고
[시뮬레이션 스택](../../tools/sim-stack/README.md)이 검증한다.

## 테이블

| 테이블 | 내용 |
|---|---|
| users | 등록된 사용자, 활성 상태, 배정된 Raspberry Pi |
| sessions | 네이티브 iOS 주행 하나. Start/Pause/Resume/Finish로 제어한다 |
| gps_points | 수신된 모든 원시 또는 추론 GPS 포인트: Pi 수신기(`pi0805`, `pi2305`, 과거의 `pi2304`)와, 기록 중인 주행 동안에는 짝지은 iPhone(`pi0805`에는 `iphone08`, `pi2304`/`pi2305`에는 `iphone23`, 위성 수/fix/hdop 대신 `horizontal_accuracy_m`) |
| telemetry | 탐지 수와 영상 클립 참조 (UWB, 레이더, LoRa는 2026-10-12에 제거되었다. 측정값 참고) |
| environment | STM32 실내 온도, 습도, 상대 조도. 보드 폴링마다 한 행이며 라이더나 주행에 묶이지 않는다 |

뷰는 `rides`와 `ride_paths`뿐이며, 자체 행을 저장하지 않는다.
`ride_paths`가 PostGIS를 쓰는 유일한 곳이다. 주행마다 한 행으로 `distance_m`,
`moving_s`, 경로 선 `path`를 담으며, 한 GPS 소스(데이터가 있으면 짝지은 폰, 없으면 Pi)의
측정 포인트로 계산한다. Grafana 라이더 통계 대시보드가 여기서 거리를 읽는다.
예전 `location`과 `matched_gps_points` 호환 뷰는 삭제되었다(마이그레이션 040).
`gps_points`를 읽고 `is_raw`로 거른다.
주행 밖의 GPS 포인트는 1분 동안 보관된 뒤 매분 실행되는 작업
`app.delete_points_outside_rides`가 지운다(`timescaledb_information.jobs` 참고). 주행에
속한 포인트는 보관된다.
`rides`는 주행 중에 기록된 GPS 포인트만, 라이더 이름과 주행 시작·종료 시각과 함께
나열한다. 한 주행만 보려면 `session_id`로 거른다.
PostgreSQL, PostGIS, TimescaleDB 내부 객체는 시스템이 관리하도록 둔다.

## 기존 데이터베이스의 선택 인덱스

[업로드 재시도](sql/phone-upload-index.sql)와 [합성 GPS 기록 조회](sql/history-synthetic-index.sql)
인덱스는 새 설치에 포함된다. 기존 시스템은 주행이 없는 시간에 소유자 권한으로 적용한다.

## 주행 세션

iOS 앱은 Google ID 토큰을 Mac `/v1/session` API로 보낸다. API는 네이티브 클라이언트
audience와 활성 등록 계정을 확인한 뒤, 사용자에게 배정된 Pi를 선택한다. 이 동작에는
호출자가 넣는 이메일 헤더나 사용자 ID가 없다.

PostgreSQL이 `gen_random_uuid()::text`로 `session_id`를 생성한다. iPhone은
재시도 키인 `start_request_id`만 만든다. `started_at`과 `stopped_at`은 서버 시각이다.
`paused_at`은 현재 일시정지를 가리키고, `pauses`는 끝난 일시정지 구간을 보관한다.
`revision`은 재시도나 두 번째 폰에서 온 오래된 명령을 막는다.

- Start는 기록 세션 하나를 만든다. 사용자 한 명은 끝나지 않은 세션을 하나만 가질 수 있다.
- Pause는 세션을 열어 둔 채 이후 샘플을 주행에서 제외한다.
- Resume은 일시정지 구간을 닫고 같은 세션 ID를 유지한다.
- Finish는 일시정지 중일 때도 stopped_at을 설정한다. 새 Start는 새 ID를 받는다.
- 끝나지 않은 세션은 이전 제한을 그대로 유지해 12시간 뒤 만료된다.

GPS와 텔레메트리는 자체 `user_id`와 `device`를 유지한다. 삽입 트리거는 측정 시각을
기준으로 샘플을 해당 기록 구간에 붙인다. 측정 시각을 모르면 소속 계산에만 수신 시각을
쓴다. 늦게 도착한 데이터도 모든 일시정지 구간을 따른다. 일시정지 중이거나 세션 밖의
데이터는 session_id가 NULL이며, 최신 위치를 읽는 쪽에서 계속 쓸 수 있다. Pi 프로세스
식별자는 `source_session_id`에 남는다. 프로세스가 다시 시작되어도 주행이 생기지 않는다.

Start/Pause/Resume/Finish는 Pi의 수집을 제어하지 않는다. 폰도 기록된 GPS를 Mac API에
올린다. 그 기기 라벨은 늦은 업로드를 포함해 소유한 주행의 Pi 배정을 따른다.
[API 계약](../api/README.md).

## 측정값

GPS 전달은 불확실한 ACK 뒤의 반복을 포함해 추가 전용이다. 저장되는 모든 행에
`point_id`가 생성된다. `source_session_id`는 프로세스 재시작을 거치며 생기는 소유권
충돌과 맵매칭 충돌을 막는다. 사용되지 않던 예전
`source_first_received_at` 열은 제거되었다(마이그레이션 020).
`is_raw`는 측정 포인트와
맵매칭/추론 포인트를 구분한다. 알 수 없는 센서 값은 NULL로 남고, 유효한 0은 0으로
남는다. 사용되지 않던 생성 열 `location` geometry와 그 공간 인덱스는
제거되었다(마이그레이션 030). `received_at`은
데이터베이스 도착 시각이고, `point_time`은 원래 측정 시각 그대로다.

| telemetry kind | 필드 |
|---|---|
| detections | humans, bikes, cars |
| video | payload 안의 원본 파일 경로, 체크섬, 크기, 시각 |
| other | 인식되지 않은 이벤트 데이터 |

`uwb`, `radar`, `lora` kind와 그 열(`distance_m`,
`target_count`, `connected`, `delivery_confirmed`)은 Pi가 Mac으로 보내기를 멈춘 뒤인
2026-10-12에 제거되었다. 해당 80,891행은
`../backups/postgres-rows-20261012/telemetry-uwb-radar-lora-20261012.csv.gz`에 있다.

`payload`는 원본 JSON을, `raw_payload`는 원본 바이트를 보존한다.
GPS가 아닌 이벤트는 기존의 전달/이벤트 식별 재시도 검사를 유지한다.
데이터베이스 커밋이 JetStream 확인 응답보다 먼저 일어난다. 영상 파일은 녹화 볼륨에
남고, 데이터베이스는 그 참조를 담는다.

```sql
SELECT session_id,user_id,device,started_at,paused_at,stopped_at,pauses,revision
FROM app.sessions ORDER BY started_at DESC;
SELECT received_at,kind,device,session_id,payload
FROM app.telemetry ORDER BY received_at DESC LIMIT 100;
```

## Rider 2 하드웨어 교체

현재 Rider 2 배정은 `pi2305`이고, 폰 라벨은 그대로 `iphone23`이다.
이전 주행과 GPS는 `pi2304`를 유지한다. 두 Pi 이름 모두 기기 검사, 폰 짝짓기 함수,
API의 과거 기록 읽기에서 계속 유효하다.

기존 데이터베이스에서는 `sql/assign-rider2-pi2305.sql`이 이 변경을 트랜잭션 하나로
수행한다. 예상치 못한 라이더 배정이나 끝나지 않은 Rider 2 주행이 있으면 거부한다.
적용하기 전에 데이터베이스를 백업하고, 이전 Pi 발행기를 멈추고, 기존
`rider2-postgres` 컨슈머에 대기 중이거나 확인되지 않은 패킷이 없는지 확인한다. Ingest는
패킷을 소비할 때 각 Pi 패킷에 라이더의 현재 `userpi`를 배정하므로, 재배정 전에
대기열의 패킷이 모두 빠져야 한다.

이 디렉터리에서, 맞는 API 이미지를 배포하는 것과 같은 유지보수 시간에:

```sh
docker exec -i argos-postgres-postgres-1 sh -c \
  'exec psql -X -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d argos' \
  < sql/assign-rider2-pi2305.sql
```

스크립트는 현재 사용자 배정과 tailnet 주소만 바꾼다.
기존 세션과 GPS 행은 건드리지 않는다. Rider 2 스트림, subject,
자격 증명, durable 컨슈머는 그대로 둔다. 새 durable 컨슈머를 만들면 보관된
GPS를 다시 재생해 중복 행이 추가된다. ingest나 매처를 다시 시작할 필요는 없다.

## 새 빈 데이터베이스

`sql/schema.sql`이 유일한 설치 원본이다. 새 Docker 볼륨은 이를 자동으로 불러온다
(`compose.yaml` 참고). 이미 있는 빈 `argos` 데이터베이스에는
`sh apply-schema.sh`를 실행한다. 데이터가 있는 데이터베이스 위에 절대 불러오지 말고,
`../../docs/records/postgres/migrations/`의 과거 마이그레이션도 다시 실행하지 않는다. 이들은 이미
라이브 데이터베이스에 적용되었고 `schema.sql`에 포함되어 있다.

**새로 설치한 뒤 반드시 할 일: 각 라이더의 Google 이메일을 설정한다.**
`schema.sql`은 사용자 1을 `pi0805`에, 사용자 2를 `pi2305`에 만들어 두므로, Pi 포인트는
곧바로 기기를 얻고 주행에 합류한다. 그래도 API는 `userid`에 라이더의 Google 이메일이
들어가기 전까지 그 라이더의 로그인을 거부한다. 관리자로:

```sql
UPDATE app.users SET userid='<rider Google email>' WHERE user_id=1;  -- and user 2
```

시뮬레이션 스택은 라이브 `app.users` 행을 이 두 행 위에 복사한다
(`../../tools/sim-stack/simctl`의 `database()`). 스키마에는 로그인이나 권한이 없다. 다섯 개의 서비스 로그인은 각각
`sql/roles/<role>.sql`에 한 번만 정의되고(속성, 설정, 권한, 비밀번호 없음),
비밀번호 파일을 보관하는 각 서비스의 설정 스크립트에서 `roles.py`로 적용된다:

| 로그인 | 설정 스크립트 |
| --- | --- |
| `argos_matched_ingest` | `../ingest/setup-matched-role.py` |
| `argos_api_reader` | `../api/setup.py` |
| `argos_environment_writer` | `../reverse-geocoding/tools/install.py` |
| `grafana_reader` | `../grafana-cloud/setup-db-role.py` |
| `argos_viewer` | `../db-viewer/setup.py` |

이 스크립트들은 반복 실행해도 안전하다. 새 데이터베이스에 스키마를 불러온 뒤
다시 실행해 로그인이 새 테이블에 대한 권한을 받게 한다.

## 라이브 스키마 변경

그 객체를 무엇이 읽는지 확인하고, 먼저 전체 `pg_dump`를 뜨고, 영향을 받는 쓰기 주체만
멈추고, 변경을 적용하고, `sql/schema.sql`을 그에 맞게 고친 다음,
`verify_*.sql` 점검을 실행하고 수집을 확인한다. 라이브 데이터베이스를 오래된
전체 데이터베이스 덤프로 덮어쓰지 말고, 폐기된 테이블이나 저장 스키마를 다시 만들지
않는다. 롤백 파일과 검증 보고서를 포함한 이전 마이그레이션은
[../../docs/records/postgres/](../../docs/records/postgres/)에 있다. iOS 세션의 원래 배포 기록은
[ios-sessions-verification.md](../../docs/records/postgres/ios-sessions-verification.md)다.
