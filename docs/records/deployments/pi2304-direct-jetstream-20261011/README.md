# pi2304 직접 JetStream 배포

**한국어** · [English](README.en.md)

요청에 따라 2026-10-11 약 19:33 KST에 활성화했다. 소스 커밋: argos-pi main의 `14d4607`. 범위: pi2304, 라이더 2. pi0805는 기존 배포를 유지한다.

## 결과

GPSD와 UWB -> 네이티브 C `argos-sensor-stream` 프로세스 하나 -> Mac NATS JetStream -> 기존 Mac PostgreSQL consumer. 새 센서 데이터는 더 이상 Pi SQLite에 쓰지 않는다.

`argos-gps-jetstream` 사용자 서비스가 이제 직접 바이너리를 실행한다. 기록기(`gps-sensor-gpsd`), 독립 실시간 발행기, SQLite 매처는 비활성화되었다. GPSD가 여전히 GPS UART를 소유한다. 새 스트림은 무선 설정을 바꾸지 않고 기존 UWB 장치를 소유한다. Mac API는 healthy 상태를 유지한다. `/v1/gps/live`는 라이더 2, `no_fix`, null 지점, 약 1초의 경과 시간으로 HTTP 200을 돌려주었다.

## 실제 운영 검증

새 소스 세션: `ae912369d0bc43ec85c6e3dae7387ef2`. 원시 세션: `r2-ae912369d0bc43ec85c6e3dae7387ef2`.

2026-10-11T19:34:11+09:00에 읽기 전용 쿼리로 다음을 확인했다:

- Mac `gps_ingest.points`에 **GPS 행 70개 커밋**, 28개에서 늘어남. 디코딩한 protobuf 소스 시퀀스 1–70, 연속, 라이더 2.
- Mac `messaging.events`에 **UWB 이벤트 140개 커밋**, 57개에서 늘어남. 페이로드 시퀀스 1–140, 연속, `synthetic=false`, ingestion 오류 없음.
- GPS에는 현재 위치 fix가 없다. 이것은 실제 no-fix 관측이며, 지어낸 좌표가 아니다. 실제 좌표가 도착할 때까지 이 세션에 대해 새로 수락된 운영 OSRM 경로를 주장하지 않는다.
- 런타임 큐 깊이와 버린 메시지 수는 0이었다. GPS와 UWB PubAck 카운터는 계속 늘었다.
- Mac DB 개수가 늘어나는 동안 Pi 기록기, 원시 outbox, 매처 SQLite 파일의 SHA-256 해시는 바뀌지 않았다. 멈춘 기록기에는 GPS 행 17,265개와 UWB 행 16,107개가 남아 있다.
- 실행 중인 직접 프로세스의 열린 파일 디스크립터에는 GPSD/NATS 소켓과 UWB 시리얼 장치가 있고, SQLite 파일은 없다. 동적 의존성에도 SQLite가 없다.

원시 GPS는 기존 protobuf subject `argos.rider2.gps.batch`를 유지한다. UWB는 `argos.rider2.telemetry.uwb`를 쓴다. `ARGOS_EVENTS`는 보존 정책을 바꾸거나 메시지를 지우지 않고 라이더 2 텔레메트리로 확장되었다. 기존 `events-postgres` consumer가 ACK 전에 이를 커밋한다. 실시간 GPS와 OSRM matched subject는 기존 계약을 유지한다.

독립 매처 스레드는 기존 네이티브 검증, 출처(provenance), 추론 타임스탬프 코드를 재사용하고, 기존 포트 15000 터널로 Mac OSRM을 호출한다. 바뀌지 않은 matched 스트림/consumer로 발행한다. OSRM 지연은 GPS와 UWB 리더를 막지 않는다.

## 테스트

- pi2304의 네이티브 직접 스트림 테스트: 원시 protobuf 계약, 라이더/세션 식별자, 서로 다른 반복 no-fix 판독값, UTC 밀리초, UWB 거리 0, 예전 대기 메시지를 보존하는 제한된 RAM 넘침.
- 네이티브 OSRM 검증과 레거시 매처 회귀 테스트: 수락된 시각 지점, 신뢰도 거부, 간격/세션 경계, 멱등성, 대기 데이터 보존. 공유 이벤트 구성은 matched 페이로드 계약을 바꾸지 않고 분리했다.
- 격리된 네이티브 통합: 시뮬레이터 CLI 픽스처 -> 가짜 GPSD와 의사 터미널 UWB -> 직접 테스트 실행 파일 -> 일회용 Mac JetStream. **GPS 8개, UWB 10개, matched/rejected 이벤트 6개**를 받았다. 원시 스트림은 처음에 없다가 생성되었고, 버퍼된 판독값이 큐 손실 없이 전달되었다. 워커는 실제 Mac OSRM에 접속했고, 거부되었거나 단조롭지 않은 경우를 수락된 경로로 취급하지 않고 레이블을 붙인 채 유지했다.
- 테스트 실행 파일은 `sim.direct.*`, 별도의 `SIM_DIRECT_*` 스트림, 합성 레이블을 하드코딩한다. 운영 브로커 포트를 쓸 수 없다. 테스트 브로커와 SSH 터널은 끝난 뒤 제거했다. 운영 환경에 합성 레코드는 들어가지 않았다.
- 네이티브 CLI 스냅샷과 회귀 테스트가 Mac과 Pi에서 통과했다. 직접 모드는 현재 센서 진단을 메모리 스냅샷에 대응시키며, 오래된 SQLite 레코드로 되돌아가지 않는다. 내장 스키마를 다시 빌드한 뒤 Mac 런처 테스트 12개가 모두 통과했다.
- 소스 패키지 포함/제외 테스트가 통과했다. Git 공백 점검도 통과했다.

## 메모리 의미론

영속적인 Pi outbox는 더 이상 없다. 발행 큐는 메시지 2,048개 / 대기 페이로드 4 MiB로 제한된다. 매처 입력은 유효한 fix 512개로 제한된다. 실패한 발행은 재시도를 위해 정확한 바이트와 메시지 ID를 RAM에 유지한다. 큐가 가득 차면 새 판독값은 버려지며, 진단 카운터가 남는다. 재시작이나 전원 손실은 발행되지 않은 RAM 내용을 버린다. JetStream은 PubAck 이후의 영속성을 제공한다. Mac consumer는 여전히 확인 응답 전에 자신의 데이터베이스 커밋을 검증한다.

유일한 로컬 상태 스냅샷은 tmpfs의 `/run/user/1000/argos-stream/status.json`에 덮어써진다. `argosctl`은 배포 표시 파일이 있으면 이를 읽는다. 원래 데이터베이스는 보존하고 백업했다. 새 파이프라인은 이를 쓰지 않는다. LoRa 활성화와 패킷 교환은 이 변경의 범위 밖이다.

## 복구와 증거

- `pi-before-migration-backup.tar.gz`: 전환 이전의 일관된 GPS/outbox/매처 데이터베이스, 예전 서비스, CLI 바이너리, 소스 파일, 서비스 상태. 라이더 자격 증명은 들어 있지 않다.
- `activate.sh`, `rollback.sh`: 정확한 전환 및 복구 단계. 복구는 일부러 이전 SQLite 경로를 다시 활성화하므로 필요할 때만 써야 한다.
- `activation.log`, `after-doctor.json`, `sqlite-unchanged-and-runtime.txt`: 배포/런타임 증거.
- `verify-mac-db.py`, `mac-db-first.json`, `mac-db-final.json`: 읽기 전용으로 디코딩한 원시 및 UWB 커밋 검증.
- `events-stream-change.json`: 새 라이더 2 subject와 함께 기존 subject/보존 정책이 유지됨.
- `direct-pipeline-tests.log`, `matcher-cli-tests.log`, `final-cli-tests.log`: 네이티브 테스트 결과.
- `synthetic-readings.ndjson`: 결정적 시뮬레이터 CLI 픽스처. 합성 레이블과 함께 보관한다.
- `test-cleanup.txt`: 격리된 테스트 브로커/터널 정리.

이 변경의 모든 소스, 의존성 아카이브, 백업, 보고서는 Dropbox에 남아 있다. 운영 인증 파일은 제자리에서 재사용했다.
