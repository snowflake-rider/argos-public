# 통합 GPS 저장소 — 2026-10-12

**한국어** · [English](gps-points-verification.en.md)

운영 전환은 2026-10-11T14:54:52.625506+00:00 (UTC)에 시작했다. 업데이트된 consumer/API는
9.707초 만에 healthy가 되었다. Pi와 JetStream은 계속 실행되었다.

- **원시 GPS 행 56782개**와 **추론 좌표 1022개**를 보존했다.
- 전환 전에 투영한 모든 소스 행이 양방향 EXCEPT ALL로 대체본과 일치했다. 원래
  envelope와 이벤트 레코드는 체크섬이 확인된 바이너리 복구 아카이브와, 일시 정지한
  전환의 전체 덤프에 남아 있다.
- 기존 사용자, 세션, 주행이 전환 전 스냅샷과 일치했다.
- 두 Pi raw 스트림 모두 수신 경과 시간 1초 미만으로 재개했다. 따라잡은 뒤 GPS
  durable consumer 네 개 모두 대기/미확인 메시지가 0이었다.
- 격리된 테스트 브로커에 대한 동시 반복 raw 전달, 반복 matched 전달, 메시지 전체
  롤백, 잃어버린 ACK, 브로커 재시도, 오프라인 재개를 포함해 **테스트 90개가 모두
  통과했다**. 건너뛴 테스트는 없다.
- 실제로 다시 빌드한 컨테이너도 복원된 데이터베이스에서 제한된 writer/API 역할
  점검을 통과했다. 현재의 no-fix Pi 판독값은 새 matched 좌표를 만들지 않는다.
  matched 쓰기는 격리된 저장소에서 Pi 픽스처로 검증했다.
- 전체 백업 복원, 확장 역방향/순방향, 전환 역방향/순방향, 축소 후 바이너리 복원을
  리허설했다. 롤백은 새 데이터를 덮어쓰지 않고, 전환 뒤 추가된 지점을 통합 스테이징
  테이블에 유지했다.
- 인증된 health/users/sessions/latest API 요청이 200을 돌려주었고, 원격 Tailscale
  API health도 마찬가지였다. 로컬 Grafana SQL 패널 다섯 개가 데이터를 돌려주었고,
  업데이트된 Cloud 대시보드에 두 Pi 모두 FLOWING으로 눈에 띄게 표시되었다.
- gps_batches, matched_events, matched_points, 마이그레이션 스테이징 저장소는
  reader/writer 검증을 마친 뒤에만 RESTRICT로 제거했다.
- Beekeeper를 새로 고쳐 실제 앱 테이블 여섯 개를 보았다. gps_points를 열어
  received_at 내림차순으로 정렬했다. 호환성 뷰 두 개는 중복 데이터를 저장하지 않는다.

읽기 전용 스키마, 출처, 뷰 범위, 역할, 수신 점검은 [verify_gps_points.sql](../../../server/postgres/verify_gps_points.sql)을
실행한다. 복구 지침은 [README.md](../../../server/postgres/README.md)에 있다.

비공개 증거와 복구 위치:

`/Users/alexpereira/.local/state/argos/database-maintenance/20261011T234343-gps-points-unified/`
