# Argos 메시징: NATS JetStream

**한국어** · [English](README.en.md)

Mac의 메시지 브로커, 컨테이너 `argos-jetstream-broker`다. 각 Pi는 SSH 터널을 거쳐 여기에
GPS를 게시한다.
`argos-ingest`([../ingest/](../ingest/README.md))가 이를 읽어 PostgreSQL에 쓴다.

## 파일

| 파일 | 용도 |
|---|---|
| `compose.yaml` | 브로커(`nats`)와 수신 컨테이너(`ingest`, `../ingest`에서 빌드) |
| `setup.py` | 자격 증명과 브로커 설정을 만들고, 브로커를 시작하고, 없는 스트림을 만든 뒤 `ingest`를 빌드해 시작한다 |
| `verify.py` | 읽기 전용 권한 점검. 보고서를 `validation.json`에 쓴다 |
| `validation.json` | 최신 `verify.py` 보고서 |

2026-10-10 SQLite 포워더 배포 기록과 그 복구 도구는 이제 이력이며,
[../../docs/records/nats/](../../docs/records/nats/)에 있다.

```text
pi0805 / pi2304 GPSD → argos-sensor-stream (C, bounded RAM retry queue)
                              SSH tunnel over Tailscale
                                      ↓
                               NATS JetStream → PostgreSQL argos
```

## 실행 중인 구성 요소

| 자원 | 값 |
|---|---|
| 마스터 브로커 | Mac loopback `127.0.0.1:4222`, 인증 필요 |
| Pi 브로커 엔드포인트 | Pi loopback `127.0.0.1:14222`, Mac으로 포워딩 |
| Pi 서비스 | 사용자 서비스 `argos-jetstream` |
| 터널 | LaunchAgent `com.argos.tailscale-ingest-tunnel`(pi0805)과 `com.argos.pi2304-ingest-tunnel`(pi2304) |
| 라이브 GPS 스트림 | `ARGOS_RIDER1_GPS` / `ARGOS_RIDER2_GPS`, subject `argos.rider1.gps.batch` / `argos.rider2.gps.batch` |
| 중앙 데이터베이스 | `argos` |

Mac은 설정된 `pi0805`와 `pi2304` Tailscale 별칭으로 기존 identity와 호스트 키 검증을 써서
SSH를 연다. 포워딩된 포트는 Pi loopback에서만 듣는다.
Mac 브로커는 계속 loopback 전용이고, 접근은 기존 SSH 터널로 한다.
터널은 Mac 사용자 세션이 돌고 있는 동안 자동으로 다시 연결된다. 이 Mac은 Docker와
Tailscale이 연결된 채로 깨어 있게 둔다.
이것은 고가용성 클러스터가 아니라 단일 마스터 파일럿이다.

## 데이터 보기

- GPS 행: 데이터베이스 `argos`의 `app` 스키마.
  [db-viewer](../db-viewer/README.md)에 설명된 읽기 전용 viewer 로그인을 쓴다.
- 웹캠 기록기와 그 `ARGOS_EVENTS` 스트림은 2026-10-12에 제거했다.
  MP4 클립과 spool은
  [../backups/webcam-recording-20261012/](../backups/README.md)에 보관되어 있다.

## 시작과 배포

Argos 작업 공간에서, 기존 PostgreSQL 컨테이너가 돌고 있는 상태로:

```sh
server/ingest/.venv/bin/python server/nats/setup.py   # broker, credentials, streams, ingest
```

`setup.py`에는 `server/ingest/.venv`의 Python 환경이 필요하다.
스트림을 만드는 것은 이것뿐이다. `argos-ingest`는 만들지 않는다. 스트림이 없는 브로커를
상대로 시작하면 `JetStream stream ... does not
exist`로 종료하고, `setup.py`가 실행될 때까지 Docker가 다시 시작한다. 그래서
`setup.py`는 `ingest`를 시작하기 전에 브로커를 시작하고 스트림을 만든다.
자격 증명은 작업 공간 밖의 `~/.config/argos/jetstream`(디렉터리 모드 700)에 만들고, 각
서비스의 개별 자격 증명 파일을 읽기 전용으로 바인드한다.
파일은 컨테이너 서비스 UID가 읽을 수 있고, 호스트의 상위 디렉터리는 비공개다.
Pi 자격 증명은 `~/.config/argos/jetstream.env`(모드 600)에 있다.
Pi 쪽은 각 Pi에서 `argos-pi` 저장소로 빌드해 설치한다
(`make -C src` 후 `argos-jetstream.service` 재시작). 예전 `install-pi.py`는 제거된 SQLite
포워더를 배포하던 것이라 폐기했다.

Pi 자격 증명은 자기 라이더의 GPS subject에만 게시할 수 있고(텔레메트리 subject는 Pi가 보내지
않게 된 2026-10-12에 닫았다), 자기 reply inbox 접두사에만 구독할 수 있다. 스트림이나 다른
클라이언트의 inbox는 읽을 수 없다.
각 라이더 GPS consumer는 자기 숫자 사용자 ID(`1` 또는 `2`)를 강제한다. 브로커 subject만으로는
페이로드 소유권을 검증하지 않는다.
내부 수신/관리 역할은 신뢰하는 마스터 역할로 남는다. 앞으로 늘어날 라이더와 작업 서버는
각자 자격 증명과 inbox 접두사가 필요하다. rider1 자격 증명을 rider2와 나눠 쓰지 않는다.
pi0805와 pi2304 GPS 파이프라인은 모두 배포되어 있다. 물리적 LAN 격리는
이 설정의 범위 밖이다.

## 전달과 보존

- 두 Pi 모두 `argos-sensor-stream`을 direct 모드로 돌린다(pi0805와 pi2304에서
  2026-10-12에 확인). GPSD 측정값은 들어오는 대로 게시된다. Pi에는 디스크에 쓰는 것이 없다.
  SQLite 기록기, 포워더, outbox는 2026-10-12에 제거했다.
- 확인 응답을 받지 못한 메시지는 크기가 제한된 RAM 큐(메시지 2,048개 / 4 MiB)에서 기다리며
  PubAck를 받을 때까지 다시 보내진다. 큐가 가득 차면 새 측정값은 버리고 그 수를 센다.
  재시작하거나 전원이 끊기면 아직 큐에 있던 것은 잃는다.
- Protobuf 필드 5, `source_row_id`는 프로세스별 일련번호이고, 프로세스가 시작할 때마다 새
  소스 세션이 생긴다. GPS 저장은 덧붙이기 전용이다.
- JetStream 확인 응답은 브로커 저장을 뜻한다. GPS consumer는 PostgreSQL 커밋 뒤에 따로
  확인 응답한다. 잘못되었거나 소유자가 틀린 GPS 메시지는 종료(terminate)되지만 스트림에는
  남는다. fix 없는 행은 GPS fix가 있었다는 증거가 아니다.
- GPS 스트림은 파일 저장소를 쓰며, 각각 최대 1 GiB이고 가득 차면 새 메시지를 거부한다
  (`setup.py`는 자기가 만드는 스트림에 하루 보관 기간 제한도 준다. 이미 있는 스트림은 그대로
  둔다). 긴 파일럿 전에는 용량과 보존을 지켜본다. 두 스트림 모두 복제본은 하나다.

## 스트림

브로커는 `ARGOS_RIDER1_GPS`와 `ARGOS_RIDER2_GPS`를 둘 다 디스크에 담고 있다.
2026-10-12부터 Pi는 GPS만 게시한다. `ARGOS_EVENTS`(비디오 클립 이벤트)는 그날 웹캠 기록기와
함께 지웠다. `ARGOS_GPS`, `ARGOS_GPS_MATCHED`, `ARGOS_GPS_LIVE` 스트림과
그 준비 스크립트는 2026-10-12에 제거했다. 맵매칭은 채널 없이 Mac에서 돌고, 현재 위치는
데이터베이스에서 읽는다.

## iPhone 실시간 메시지

공유에 동의한 라이더의 UWB 거리, 레이더 대상 수, LoRa 상태를
`argos.riderN.phone.sensors`로 전달한다. 각 API 복제본은 최신 값만 15초간
메모리에 보관한다. JetStream이나 PostgreSQL에는 저장하지 않는다.


두 스트림 외에도 브로커는 `argos.rider1.phone.gps`와 `argos.rider2.phone.gps`에서 일반
메시지(스트림 없음, 보관 안 함)를 나른다. 각 iPhone 업로드의 가장 새로운 점을
`GET /v1/gps/latest`의 필드 이름으로 된 JSON으로 담는다.

| 로그인 | 파일 | 권한 |
|---|---|---|
| `api` | `api.json`, API 복제본에 마운트 | `argos.*.phone.gps` 게시, 구독 없음 |
| `stm32-subscriber` | `stm32-subscriber.json`, STM32 피드가 읽음 | `argos.*.phone.gps` 구독, 게시 없음 |

`setup.py`가 둘 다 만든다. 아무도 듣지 않을 때 보낸 메시지는 사라진다. 기록은 API가 쓴
데이터베이스 행이다.

## 점검과 테스트

```sh
server/ingest/.venv/bin/python server/nats/verify.py
```

익명 접속이 거부되는지, 그리고 라이더 자격 증명이 다른 라이더의 GPS나 텔레메트리 subject에
게시하거나 다른 inbox를 읽을 수 없는지 확인한다. 스트림에는 아무것도 저장하지 않으며
`validation.json`을 최신 보고서로 다시 쓴다.
이 폴더에는 단위 테스트가 없다. consumer는
[../ingest/tests](../ingest/README.md)에서 테스트한다. Pi 런타임 코드와 그 테스트는
`devices/pi/` 아래의 네이티브 C다.

런타임 상태 보기:

```sh
docker compose -f server/nats/compose.yaml ps
docker compose -f server/nats/compose.yaml logs --tail 20 ingest
```

## 직접 센서 스트림(두 Pi 모두)

두 Pi 모두 SQLite 기록기, outbox, 매처 데이터베이스 없이 GPSD의 GPS를 C로 직접 게시한다.
2026-10-12부터 Pi가 Mac에 보내는 것은 GPS뿐이다.
UWB, 레이더, LoRa 측정값은 UDP로 라이더의 폰과 Pi의 로컬 상태 스냅샷(`argosctl`)으로 가며,
`argos.riderN.telemetry.*`는 더 이상 게시되지 않는다. `app.telemetry`에서 그 종류의 행은
그 날짜로 끝난다.
Pi는 크기가 제한된 RAM에서만 재시도한다. 재시작이나 전원 차단, 큐가 가득 찰 때 게시되지
않은 데이터는 잃는다. 브로커 보존은 JetStream PubAck 이후에 시작된다.
