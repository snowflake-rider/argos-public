# gps_points 컬럼 사용 점검

점검일: 2026-10-12, DB 표본 시각: 02:53:30 KST.

후속 반영: 사용자 선택에 따라 migration 030으로 `location` 컬럼과 공간 인덱스를 제거했다. `altitude_m`, `course_deg`는 유지한다. 아래 19개 컬럼 표는 제거 전 점검 기록이다.

현재 `argos.app.gps_points`에는 19개 컬럼이 있다. 현재 구현에서 기능 또는 운영에 직접 쓰이는 컬럼은 15개이며, `location`, `altitude_m`, `course_deg`, `satellites_used`는 기능을 유지하면서 정리할 후보다. 여기서 “후보”는 현재 스키마에서 즉시 DROP할 수 있다는 뜻이 아니다. 뷰, INSERT, API 응답, 제약조건의 의존성을 함께 정리해야 한다.

이 점검에서는 DB를 읽기 전용으로 조회했고, 스키마와 서비스 코드는 수정하지 않았다. 집계 근거는 [gps-columns-usage-snapshot.json](gps-columns-usage-snapshot.json)에 있다.

## 확인 범위

- 실행 중인 API 컨테이너 2개의 `argos_api` Python 소스 각 7개와 수집 컨테이너의 `argos_ingest` 소스 10개가 작업 폴더와 같은지 SHA-256으로 확인했다.
- LaunchAgent가 사용하는 reverse-geocoding 서비스의 `argos_reverse` Python 소스 7개가 작업 폴더와 같은지 확인했다. 조명 서비스의 실행 경로도 확인했다.
- iOS 주행 기록 화면, 전화기 GPS 업로드, Pi 직접 피드, STM32 화면, 조명 판단 코드를 확인했다. 설치된 iOS/STM32 바이너리와 소스의 일치 여부까지 검증한 것은 아니다.
- DB 컬럼, 뷰·함수 의존성, 공간 인덱스 통계와 저장된 Grafana Cloud 대시보드 SQL을 확인했다. Grafana Cloud의 원격 대시보드 정의를 이번에 다시 내려받지는 않았다.
- `pg_stat_statements`가 설치되어 있지 않아 모든 과거 SQL 실행을 조회할 수 없다. “사용 없음”은 확인한 현재 서비스 코드 범위의 판단이다.

## 19개 컬럼별 판단

| 컬럼 | 현재 사용처 | 판단 |
| --- | --- | --- |
| `point_id` | 기록의 식별자, API 페이지 구분, 주행 기록 재생, 매칭 처리 위치·원본 참조. `received_at`과 복합 PK 구성. | 유지 |
| `source_session_id` | 수집기에서 같은 원본 세션의 사용자 소유권 확인. 매칭기가 수집 프로세스 재시작 경계를 넘어 GPS 점을 연결하지 않도록 사용. Grafana 원본 세션 필터. | 유지 |
| `point_time` | 실제 측정 시각. 기록 정렬·재생, 측정값의 오래됨 판단, 주행 연결, 매칭 시각 계산. | 유지 |
| `received_at` | Timescale 시간 분할과 복합 PK, 도착 순서·수집 상태 확인, 매칭 처리 위치, 측정 시각 없는 값의 대체 시각. History는 조회 시작 후 도착한 점을 제외하는 데 사용. | 유지 |
| `is_raw` | 실측값과 추론값 구분. 최신 위치·History·매칭 입력은 실측값만 선택하고 매칭 결과는 false로 저장. | 유지 |
| `lat` | 지도와 기록 재생, 역지오코딩, STM32 좌표 표시, 유효 위치 판정, 경로 매칭. | 유지 |
| `lon` | `lat`과 함께 같은 기능에 사용. | 유지 |
| `altitude_m` | 수집·업로드 후 내부 GPS API가 반환하고 reverse-geocoding 서비스가 protobuf에 전달. 확인한 화면·판단 로직에서 이 DB 값을 소비하지 않음. | 정리 후보 |
| `ground_speed_kmh` | History 속도 재생, STM32 속도 표시, 조명 서비스의 이동 여부 판단. | 유지 |
| `course_deg` | 수집·업로드 후 내부 GPS API와 protobuf에서 전달. 현재 DB 값을 읽어 방향 표시나 경로 판단에 쓰는 소비자는 확인되지 않음. | 정리 후보 |
| `satellites_used` | Pi 원본 행의 NOT NULL 성격을 보장하는 CHECK, 내부 GPS API와 protobuf 전달. DB에서 읽은 수치로 화면·기능을 결정하는 소비자는 확인되지 않음. | 제약·응답 변경을 동반하는 정리 후보 |
| `fix_quality` | History가 0 이하의 GPS fix를 제외. Pi 원본 데이터 제약에도 사용. | 유지 |
| `hdop` | 실행 중인 매칭 코드가 값이 있고 10 이하인 점만 사용. | 유지 |
| `details` | `synthetic` 키가 History API와 iOS 모의 데이터 표시에 사용. UTC 분해값과 매칭 출처 등은 별도 평가 가능. | 필요한 키 유지, 내부 축소 검토 |
| `location` | `lat/lon`으로 자동 생성하는 PostGIS 좌표. 두 호환 뷰에 노출되지만 현재 서비스에서 이 컬럼을 읽거나 공간 연산에 쓰는 코드는 확인되지 않음. | 우선 정리 후보 |
| `user_id` | 사용자 소유권·접근 제한, 사용자별 최신 위치·주행 조회, 수집 및 매칭 처리. | 유지 |
| `device` | Pi와 이름 붙인 전화기 출처 구분, 주행 연결, History에서 전화기 또는 해당 Pi 경로 선택. | 유지 |
| `session_id` | iOS의 한 주행에 점들을 연결. 기록 조회와 주행 시간·일시정지 구간 처리. 주행 밖의 점은 NULL 허용. | 유지 |
| `horizontal_accuracy_m` | 전화기 위치 업로드 검증, History에서 정확도 25m 이하 전화기 경로 선택·필터링. | 유지 |

## 정리 후보에서 주의할 실제 의존성

`gps_points.location` **컬럼**과 `app.location` **뷰**는 별개다. 내부 GPS API는 `app.location` 뷰를 현재 사용한다. 뷰를 없애는 제안이 아니라, 뷰의 출력과 생성 컬럼·공간 인덱스에서 불필요한 geometry를 줄이는 제안이다. 매칭기는 DB geometry 대신 `lat/lon`과 자체 거리 계산 및 OSRM을 사용한다. 루트와 두 Timescale 청크의 geometry 인덱스 `idx_scan`은 모두 0이었다. 이 통계만으로 과거 모든 사용이 없었다고 단정하지는 않는다.

고도·방향·위성 수는 코드 참조가 없는 컬럼은 아니다. 현재 저장하고 API로 전달하므로 삭제할 경우 raw/phone INSERT, 호환 뷰, 내부 API SELECT·계약·검증을 함께 정리해야 한다. `satellites_used`는 raw 행 CHECK도 바꿔야 한다. protobuf의 기존 필드 번호를 재사용하면 안 된다.

iOS의 `PiFeed`가 위성 수로 센서 발견 상태를 표시하는 코드는 **Pi 직접 피드**를 읽는다. DB의 `satellites_used`를 읽는 것이 아니다. 전화기 자체의 Core Location 고도·방향 사용도 DB 컬럼 소비와 구분했다. 이 후보를 정리하더라도 Pi의 원본 센서 측정·로컬 저장·직접 전송까지 줄여야 한다는 뜻은 아니다.

## details 내부

- `synthetic`: 실제 기록과 모의 기록을 구분하는 현재 기능에 사용하므로 보존해야 한다.
- `utc`: 원본 시간 성분을 보존하고 `app.location`의 `utc_year` 등으로 펼쳐 내부 points API가 반환한다. 현재 화면의 기록 재생은 `point_time`을 사용한다. 호환 응답과 원본 윤초·소수초 보존 요구를 정리하면 축소 후보가 된다.
- `legacy_batch_id`, `legacy_point_index`: 뷰가 읽지만 현재 행에는 두 키가 모두 없다. 현재는 `point_id`와 0으로 대체된다. 호환 fallback 정리 후보다.
- `event_id`, `source_session`, `point_index`, `after_row`, `before_row`, `ts_ms`, `confidence`, `timestamp_method`: 매칭 결과 작성 코드와 호환 뷰에서 사용하는 출처 정보다. 확인한 현재 앱의 History는 원본 점만 읽는다. 운영 추적 필요와 호환 뷰 사용을 구분해서 축소할 수 있다.
- `altitude_unknown`, `dataset`, `generator`, `is_demo`, `route`, `sample_index`, `simulation_kind`, `synthetic_fix_fields`: 현재 모의 행에 들어 있는 출처·생성 설명이다. 확인한 활성 화면·판단 코드의 소비자는 없다. 이들 제거가 모의 표시인 `synthetic` 제거를 뜻하지 않도록 해야 한다.

## DB 표본

02:53:30 KST 기준 9,788행이며, 3,561행은 `synthetic=true`인 모의 데이터다.

- `altitude_m`: 값이 있는 행 0개.
- `course_deg`: 값이 있는 행 3,561개.
- `satellites_used`: 값이 있는 행 9,788개.
- `location`: 값이 있는 행 3,561개.
- 전화기 행 0개, `horizontal_accuracy_m` 값이 있는 행 0개.
- 매칭 결과 행 0개. 다만 매칭 서비스 코드의 사용 경로는 존재한다.

NULL 개수나 현재 행의 부재만으로 불필요하다고 판단하지 않았다. 특히 전화기 정확도와 원본/매칭 구분은 현재 서비스의 구현된 기능에 필요하다.

## 코드 근거

- [스키마·뷰·제약·인덱스](../../../server/postgres/sql/schema.sql)
- [내부 최신 위치·points 조회](../../../server/api/argos_api/store.py)
- [주행 경로·정확도·fix·synthetic 필터](../../../server/api/argos_api/history.py)
- [전화기 업로드·주행 연결](../../../server/api/argos_api/sessions.py)
- [원본 저장·세션 소유권](../../../server/ingest/argos_ingest/store.py)
- [매칭 입력·HDOP·세션 경계](../../../server/ingest/argos_ingest/matcher.py)
- [매칭 출처 기록](../../../server/ingest/argos_ingest/matched.py)
- [역지오코딩 응답·protobuf 전달](../../../server/reverse-geocoding/argos_reverse/model.py)
- [STM32 좌표·속도 표시](../../../devices/stm32-display/Core/Src/main.c)
- [조명 이동 판단](../../../server/light/argos_light.py)
- [iOS 주행 기록 데이터](../../../apps/ios/Sources/RideHistory.swift)
- [iOS Pi 직접 피드](../../../apps/ios/Sources/PiFeed.swift)
- [저장된 Grafana 대시보드](../../../server/grafana-cloud/pi-data-flow.json)
