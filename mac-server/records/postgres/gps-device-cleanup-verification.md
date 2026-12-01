# GPS 기기 이름과 쓰지 않는 메타데이터 — 2026-10-12

**한국어** · [English](gps-device-cleanup-verification.en.md)

**02:43:05 KST**에 실제 `argos` 데이터베이스에 마이그레이션
`20261012_020_gps_device_names.sql`을 적용했다. 업데이트된 API 복제본과 ingestion은
02:43:11에 실행 중이었다.

## 결과

- `app.gps_points.device`는 `pi0805`, `pi2304`, `iphone08`, `iphone23`을 받는다.
  폰 업로드는 인증된 사용자가 소유한 주행에서 레이블을 도출한다:
  pi0805 → iphone08, pi2304 → iphone23. 이것은 짝지어진 라이더 레이블이지,
  하드웨어 식별자가 아니다. 클라이언트는 레이블을 직접 넣을 수 없다.
- 폰 이력은 기존 `source='iphone'` API 범주와 커서 형식을 유지하면서, 대응하는
  저장된 기기를 선택한다.
- 실제 테이블, 표준 스키마, raw 및 matched 기록기, 현재 검증 쿼리에서
  `source_first_received_at`을 제거했다. GPS는 이제 19개 열이다.
- `source_session_id`는 유지했다. ingestion이 소스 소유권 확인에 쓰고, 맵매칭이
  수집 프로세스 재시작을 가로지르는 연결을 거부하는 데 쓴다.
- `received_at`은 유지했다. Timescale이 이것으로 파티션을 나누고, ingestion 커서,
  경로 스냅샷 페이지 나누기, 최신 수신 점검, GPS 시각 없는 관측이 이를 쓴다.

## 검증

- 두 폰 레이블, 교차 사용자 거부, 호출자가 넣은 기기 거부, 반복 추가, 일시 정지
  구간, 폰 경로 페이지 나누기를 포함해 API 테스트 34개가 모두 통과했다. 기존 GPS
  reader와 Google 신원 테스트도 통과했다.
- 실제 PostgreSQL raw 및 추론 쓰기, 소유권 점검, 롤백, 반복 전달, 저장된 네이티브
  Pi 매처 픽스처를 포함해 선택한 ingestion/매칭 테스트 39개가 모두 통과했다.
  브로커 장애 시나리오는 이 변경에서 다시 실행하지 않았다.
- 변경 전 전체 백업을 일회용 데이터베이스로 복원했다. 원래 GPS 행 7,748개와 다른
  모든 원래 애플리케이션 행이 마이그레이션 전 해시와 일치했다. 레거시 폰 픽스처는
  주행 안팎 모두에서 올바르게 대응되었으며, Pi가 사용자의 현재 배정과 달랐던 과거
  주행도 포함한다.
- 리허설에서 제거한 수신 메타데이터를 저장해 둔 사본으로부터 정확히 복구했다.
- API/ingestion 기록기를 일시 정지한 상태에서 전체 백업을 한 번 더 했다. 기존 GPS
  행 **8,535개** 모두가 마이그레이션 후와 ingestion 재개 후에 유지된 열에 대한 같은
  해시를 유지했다. 이름을 바꿔야 하는 운영 폰 행은 없었다.
- 02:44:44 KST에 pi0805와 pi2304는 각각 GPS 행 101개와 100개를 더 추가했다.
  최신 데이터베이스 수신 경과 시간은 0.12 s와 0.25 s였다. 운영 환경에 합성 GPS를
  삽입하지 않았다. 두 API 복제본 모두 healthy였고, HTTP `/health`는 200을 돌려주었다.
- 실제 `verify_gps_points.sql`과 `verify_sessions.sql`이 통과했다. 기존 JetStream
  durable 세 개 모두 대기 메시지가 0이었고, 점검 순간에 GPS 메시지 하나가 전송 중이었다.
  전환 동안 브로커와 Pi 발행기는 계속 실행되었다.
- 실행 중인 API와 ingestion 소스 해시는 검증된 릴리스와 일치한다.

## 복구

비공개 소스 스냅샷, 이전 이미지 ID, 전체 `before.dump`와 `cutover.dump` 백업,
체크섬, 정확한 `source-receipts.csv`, 테스트 로그, 검증 증거:

`/Users/alexpereira/.local/state/argos/database-maintenance/20261012T023242-gps-device-cleanup/`

롤백하려면 먼저 새 백업을 보존한다. 전환 백업을 별도 데이터베이스로 복원하고
원래 `source_first_received_at` 값을 `(point_id, received_at)` 기준으로 추출한다.
예전 데이터베이스 전체로 실제 데이터를 덮어쓰지 않는다. 기록기/스키마 호환성은
함께 복원한다. 전환 이후의 행에는 원래 수집 최초 타임스탬프가 없다. 재구성한 값을
원래 관측인 것처럼 나타내지 말고, 알 수 없음으로 두거나 명시적으로 도출한다. 보관된
소스 스냅샷과 이미지는 복구용이며, 같은 시기에 API에 가해진 관련 없는 변경을
되돌리라는 지침이 아니다.

복원 리허설은 [Timescale 논리 백업 절차](https://www.tigerdata.com/docs/deploy/self-hosted/backup-and-restore/logical-backup)를 따랐다.
