# NATS: 2026-10-10 SQLite 포워더 배포 (이력)

**한국어** · [English](2026-10-10-sqlite-forwarder-deployment.en.md)

2026-10-12에 `mac-server/nats/README.md`에서 옮겨 왔다. 각 Pi가 GPS를 SQLite에
기록하고 영속 outbox를 가진 C 포워더가 이를 발행하던, 첫 두-Pi 배포를 설명한다.
그 기록기, 포워더, outbox는 2026-10-12에 제거되었다. 이제 두 Pi 모두 SQLite 없이
`argos-sensor-stream`을 실행한다. 작업 공간 루트의 `RASPI.md`와 현재
[NATS 가이드](../../../server/nats/README.md)를 본다. 여기 있는 것은 현재 절차가 아니다.

이 폴더의 `pi_recovery_harness.py`는 그 outbox를 위한 Python 복구 테스트다
(예전 위치 `mac-server/nats/tests/archive/`). 아무것도 이를 실행하지 않는다.

## 공유 두-Pi 배포 (2026-10-10)

두 기기는 같은 `argos-pi` 저장소와 같은 네이티브 C 발행기 바이너리를 쓴다.
`ARGOS_RIDER_ID=1|2`가 고정된 사용자 ID, 세션 접두어, subject, 스트림, inbox를
선택한다. 임의의 subject/사용자는 프로필 옵션으로 받지 않는다. 각 영속 outbox는
자기 라이더에 묶여 있으며 맞지 않는 프로필을 거부한다. 기존 rider1 outbox는
체크포인트와 대기 페이로드를 유지한다.

| 설정 | pi0805 | pi2304 |
| --- | --- | --- |
| 사용자 | 1 | 2 |
| 세션 접두어 | r1- | r2- |
| 소스 SQLite | `~/argos-pi/gps-sensor-c/gps.db` | `~/.local/state/argos-gps/gps.db` |
| Subject | `argos.rider1.gps.batch` | `argos.rider2.gps.batch` |
| Mac 터널 LaunchAgent | `com.argos.mesh-ingest-tunnel` | `com.argos.pi2304-ingest-tunnel` |

(`com.argos.mesh-ingest-tunnel`은 나중에
`com.argos.tailscale-ingest-tunnel`로 대체되었다.)

네이티브 C 테스트가 두 사용자/프로필 인코딩과 영속 대기 바이트에 대해 통과했다.
20:24 KST에 pi2304의 첫 새 GPS 샘플 60개가 사용자 2로 PostgreSQL에 도착했다.
pi0805는 사용자 1로 ingestion을 재개하고 밀린 데이터를 비우기 시작했다.
두 기록기 바이너리와 두 발행기 바이너리의 SHA-256 해시가 서로 일치한다.
첫 배포는 새로 커밋된 행부터 따라간다. pi2304의 예전 로컬 이력은 소급해 채우지
않았다. fix 없이 도착하는 GPS 데이터는 전송을 증명할 뿐, 유효한 위치를 증명하지 않는다.

## 2026-10-10의 검증

2026-10-10에 확인한 것: ingestion 테스트 14개, 기록기/저장소 테스트 17개, 모의
연결 장애 뒤의 C outbox 재시작, 센서 이벤트 영속성. 실물 웹캠 실행은 저장소 변경
전에 클립 두 개에 걸쳐 프레임 114개를 저장했다. 파일 시스템 저장소로 바꾼 뒤, 레이블이
붙은 합성 30프레임 녹화가 저장되고, 디코딩되고, 체크섬이 확인되었으며, JetStream을
거쳐 PostgreSQL에서 발견되었다. 마지막 실물 카메라 탐지에서 `/dev/video0`이 없었으므로,
저장소 전환 뒤의 새 실시간 웹캠 캡처는 카메라를 다시 연결해야 가능하다.
