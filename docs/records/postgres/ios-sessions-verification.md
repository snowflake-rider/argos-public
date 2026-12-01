# iOS 세션 전환 검증 — 2026-10-12 (KST)

주행 제어는 `argos-ios` 네이티브 앱의
Start / Pause / Resume / Finish로 통일했습니다. 앱은 Google ID token으로
Mac `/v1/session`에 직접 요청하고 PostgreSQL이 session_id를 생성합니다.
기존 내부 GPS 조회와 Pi의 상시 수집은 유지합니다.

## 운영 반영

- AI 테스트 telemetry 8건을 제거했습니다. 현재 0건이며 kind 제약에서도 제외했습니다.
- 작업/결과 stream 2개, 해당 consumer 및 worker 자격/코드/문서를 제거했습니다.
  과거 task subject가 다시 전달돼도 센서 DB에 저장하지 않습니다.
- 이전 클라이언트 전용 API, 이메일 헤더 인증, broker 읽기 계정,
  sensor-bridge LaunchAgent, 배포 helper와 관련 문서를 제거했습니다.
- 세션에 paused_at, pauses, revision, start_request_id를 추가했습니다.
  session_id의 기본값은 gen_random_uuid()::text입니다.
- API 두 복제본과 현재 통합 ingest를 배포했습니다. 기존 HTTPS 서비스
  이름/인증서/노드와 DB/JetStream 영속 볼륨은 유지합니다.
- 네이티브 앱을 연결된 kafka-iphone에 서명 빌드로 설치하고 실행했습니다.
  iPhone GPS 경로·통계는 계정별 로컬 저장을 유지합니다.
  최초 서버 세션 전환 때 기존 로컬 경로도 계정별 보관 파일로 남깁니다.

## 데이터 보존과 수신

전환 직전 스냅샷의 기존 주행 5개와 GPS 68,871행, AI를 제외한
telemetry 29,041행이 전환 뒤에도 동일합니다. 센서 행별 해시를 비교했습니다.
AI를 제외한 원본 측정값·바이트·수신 시각은 바뀌지 않았습니다.

두 Pi의 최신 GPS DB 수신 지연은 검증 시점에 1초 미만이었습니다.
두 Pi의 UWB·LoRa 및 pi0805 radar 새 커밋을 확인했습니다.
확인한 두 GPS durable과 telemetry durable은 pending 0으로 적체가 없었습니다.
실시간 수신 중 ack_pending은 검증 순간에 0~1건이었습니다.
새로운 GPS fix나 pi2304 radar 복구를 주장하지 않습니다.

공개 HTTPS와 Mac loopback 모두 health 및 내부 latest-GPS 읽기가 200입니다.
세션 endpoint의 토큰 누락·잘못된 Google 토큰·기존 내부 reader 토큰은 401,
폐기된 주행 endpoint는 404입니다. 내부 reader 토큰으로 주행을 변경할 수 없습니다.

## 기능 검증

- iOS 단위/회귀: 84개 실행, 80개 통과, 환경 조건에 따른 4개 생략.
  Start/Pause/Resume/Finish의 서버 확인, 중복 탭, 실패 표시, 재실행 시 Start
  재시도 키 복원, 계정 분리와 서버 상태 복원을 검증했습니다.
  이후 로컬 경로 보존을 추가하고 세션/저장 테스트 8개도 모두 통과했습니다.
- Mac API: 25개 통과. 실제 격리 PostgreSQL과 API 역할로 세션 생성·정지·재개·종료,
  늦은 센서 도착, 정지 구간 제외, 동시 수집/종료, 12시간 만료,
  다른 사용자의 접근 차단, 위조 이메일 헤더 무시, 명령 재전송을 검증했습니다.
- 수집기 회귀: 46개 실행, 40개 통과, 별도 matched fixture 조건의 6개 생략.
  분리된 JetStream과 DB에서 telemetry/GPS 실패·ACK 유실·재개를 확인했습니다.
- Google 검증은 로컬 서명 인증서 fixture로 실제 JWT 검증 함수를 실행하여
  서명, audience, issuer, 만료와 인증서 요청 timeout을 확인했습니다.
- 실제 운영 계정의 기존 주행을 끝내거나 테스트 주행을 만들지는 않았습니다.
  실제 휴대폰 로그인으로 버튼을 누르는 전 과정은 위 격리 테스트와 구분합니다.

세션 제어에는 API 연결이 필요합니다. 통신 실패 시 성공으로 표시하지 않고
마지막 확인 상태와 오류를 표시합니다. Start 재요청은 같은 retry key를 사용합니다.
활성 주행의 iPhone GPS는 잠금/백그라운드에서 기존 방식으로 계속 동작합니다.

## 복구

전체 pg_dump를 별도 DB에 복원하고 016/017 전진 및 역방향 migration을
실행했습니다. 삭제 대상 행 복원 후 세션·GPS·telemetry 전체 해시가 원본과
같았습니다. 기존 schema 역사와 폐기한 도구는 아래 비공개 보관본에 있습니다.

`/Users/alexpereira/.local/state/argos/database-maintenance/ios-only-20261011T161526Z/`

argos-before.dump, source-before.tar.gz, 이전 이미지 목록, 삭제된 queue 메시지,
원본 행 해시, migration-rehearsal.txt와 live-verification.json을 보관했습니다.
롤백 전에는 이후에 쌓인 데이터와 pause 기록도 추가 백업해야 합니다.
