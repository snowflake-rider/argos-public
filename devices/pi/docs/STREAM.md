# 센서 직접 스트리밍

**한국어** · [English](STREAM.en.md)

pi0805(라이더 1)와 pi2305(라이더 2, pi2304를 대신함)의 현재 흐름:

`GPSD -> argos-sensor-stream (C) -> Mac JetStream -> Mac PostgreSQL`

`UWB / rear radar / LoRa -> argos-sensor-stream (C) -> rider's phone (UDP)`, Mac으로는 절대 가지 않는다

`argos-jetstream` 사용자 서비스 하나가 센서마다 스레드를 둔 프로세스 하나를 돌리고
(GPSD를 통한 GPS, UWB, LoRa, 후방 레이더) GPS protobuf를
`argos.riderN.gps.batch`에 발행한다. Mac의 원시 GPS consumer가 모든 점을
약 1초 안에 `app.gps_points`에 저장하므로 별도의 실시간 채널은 없다.
`gps.live` 주제와 그 발행기는 2026-10-12에 제거되었다. Mac으로 보내는 것은
GPS뿐이다. 2026-10-12부터 UWB 거리, 레이더 프레임, LoRa 링크
스냅샷은 JetStream에 발행하지 않는다(`argos.riderN.telemetry.*`는 더 이상
쓰지 않는다). 이들은 아래의 폰 피드와 로컬 상태 스냅샷으로만 간다.
Pi에서 SQLite에 쓰는 것은 없다.

맵매칭은 여기서 하지 않는다. Mac이 저장한 원시 GPS를 자체 OSRM 엔진으로
매칭하므로, 이 프로세스에는 OSRM 터널이나 지도 매니페스트가 필요 없다. no-fix GPS도
여전히 스트리밍되며, 좌표는 null이고 위치를 지어내지 않는다.

직접 바이너리는 SQLite를 링크하거나 열지 않는다. 원시 GPS는 크기가 제한된
RAM 큐(메시지 2,048개 / 4 MiB)에서 기다린다. 메시지는 PubAck까지 정확한
페이로드와 메시지 ID를 유지한다. 큐가 차면 새 측정값을 버리고, 그 카운터는
`argosctl doctor`에서 보인다. 대기 중인 메시지는 덮어쓰지 않는다. 재시작이나 전원 차단이 일어나면
발행되지 않은 RAM 내용은 사라진다.

페이로드는 정확히 `src/proto/gps.proto`에 선언된 `GpsBatch`다.
세션별 시퀀스는 JetStream 메시지 ID(`r<N>:<session>:gps:<seq>`)에만
실리며, 브로커는 이것으로 재전송을 버린다. 예전에 끝에 붙던 protobuf 필드 5
(`source_row_id`)는 더 이상 보내지 않으며, Mac은 이를 읽은 적이 없다. 각 프로세스는
새 무작위 세션을 만들어 재시작 뒤의 충돌을 막는다. 원시 세션 이름에는
늘 쓰던 `r2-` 접두사가 붙는다.

`argosctl`은 tmpfs의 `/run/user/<uid>/argos-stream/status.json` 아래에 있는,
덮어쓰는 상태 스냅샷 하나를 읽고 GPS/UWB 진단을 스트림 서비스에
연결한다. 그 `gps` 멤버는 아래 폰 피드의 GPS 본문과 똑같다
(`fix_valid`는 양쪽 모두 boolean이다. `argosctl`은 2026-10-12 이전에 빌드된 스트림이 쓰던
숫자도 여전히 받아들인다). 스냅샷이 없으면 더 오래된 측정값이 아니라 unavailable로 보고한다.
예전 배포의 추적되지 않는 `config/direct-jetstream` 표시 파일은 더 이상 읽지 않는다.

기준 `config/systemd/argos-jetstream.service`를
`~/.config/argos/direct-stream.env`(예제 참고)와 함께 배포한다. 이 서비스는
기존의 비공개 라이더 NATS 자격 증명과 GPSD 장치 소유권을 그대로 유지한다.

초기 브로커 연결 재시도는 2초마다, 상태 갱신은 1초마다 단조 시계를 기준으로 실행한다.
시스템 시각이 바뀌어도 두 작업은 지연되지 않는다. 측정 시각은 계속 UTC로 기록한다.

## 프로세스 하나 안의 센서

| 센서 | 스레드 | 필수 여부 | 실패 시 |
| --- | --- | --- | --- |
| GPS | GPSD 클라이언트 | GPSD(`Requires=`) | fix가 없는 것은 실패가 아니다. no-fix 측정값도 계속 스트리밍된다 |
| UWB | `UWB_DEVICE` 시리얼 리더 | 아니오(설정 자체는 여전히 필요) | 스트림을 멈추지 않는다. 열리지 않는 포트나 읽기 오류는 1초마다 다시 시도한다 |
| LoRa | `LORA_PORT`의 `src/lora_link.c` | 아니오(설정 자체는 여전히 필요) | 스트림을 멈추지 않는다. 응답하지 않는 모듈은 1초마다 다시 시도한다. 모듈 리셋이나 명령 3회 실패 시 다시 열고 다시 설정한다 |
| 후방 레이더 | `src/radar_receiver.c`, GLib/BlueZ | 아니오(`RADAR_ADDRESS`) | 스스로 다시 연결한다. 설정하지 않으면 상태는 `disabled` |

UWB는 선택 사항이다. 거리가 들어오면 폰에 표시된다. 스트림은
모듈에 명령을 보내지 않고 시작할 때 점검하지도 않는다(AT 모드 시작
점검은 2026-10-12에 제거되었다). 연결되었지만 조용한 모듈은
감지되지 않으며, 자동으로 복구하는 것도 없다. watchdog은 더 이상
UWB에 대해 동작하지 않는다. 멈춘 모듈은 직접 복구한다([watchdog/README.md](../watchdog/README.md#멈춘-uwb-모듈)).

스레드들이 최신 측정값을 메모리에서 공유하므로, 구성 요소 사이에 로컬 HTTP나
상태 파일 폴링이 없다. LoRa는 스트림의 최신 GPS 점을 보내므로
GPSD 클라이언트는 하나만 돈다. LoRa는 기존
`~/.config/argos-lora/device.env`에서 `LORA_PORT`(그리고 선택적으로
`ARGOS_RIDER_ID`와 같아야 하는 `LORA_RIDER`)를,
`~/.config/argos-lora/pair.key`에서 키를 읽는다. 예전 `argos-lora`와
`argos-rear-radar` 서비스는 두 Pi에서 제거되었고, 스트림 유닛은 더 이상
이들이나 예전 GPS 유닛을 충돌 대상으로 나열하지 않는다. Pi에서 UART나
BLE 링크를 여는 다른 것은 없다. fail-fast 재시작은 다른 재시작과 마찬가지로
발행되지 않은 RAM 메시지를 잃는다.

상태 스냅샷에는 `gps`, `uwb`, `lora`, `radar`, `publishing`이 들어 있다.
`lora`와 `radar`는 예전 독립 서비스의 필드 이름을 그대로 쓴다.

소스는 `src/`에 있다. `make -C src`로 빌드하고 `make -C src test`를 실행한다. 바이너리는 libgps API 14와
`~/.local/share/argos-stream-test` 아래의 nats.c 정적 라이브러리를 쓴다
(`NATS_ROOT`로 재정의). Python 런타임이나 SQLite 라이브러리는 필요 없다. 자격 증명은
`~/.config/argos/jetstream.env`에서 온다. 브로커 URL은 `nats://127.0.0.1:14222`로,
Mac이 유지하는 루프백 SSH 터널이다([Tailscale 네트워킹](TAILSCALE.md)).

`src/build/test-direct-runtime`은 `sim.direct.*`, `SIM_DIRECT_*` 스트림,
`synthetic=true`에 고정된 별도의 테스트 전용 빌드다. 일반
브로커 포트는 거부한다. `src/build/test-direct-pipeline`은 이 실행 파일을 가짜 GPSD,
의사 터미널 UWB와 LoRa 소스(가짜 REYAX 모듈), fixture 파일
(`DIRECT_TEST_FIXTURE`), 빈 일회용 JetStream 브로커와 함께 쓴다. 쓸 수 있는 스트림이 없을 때의
버퍼링, 그 뒤의 GPS PubAck 전달, UWB·레이더·LoRa
텔레메트리가 JetStream에 닿지 않는지, UWB·LoRa·disabled 레이더 상태 섹션을 확인한다.
네이티브 파이프라인 통합 테스트를 운영 NATS에 대고 돌리지 않는다.

## 폰 피드 (UDP)

`direct-stream.env`에 `ARGOS_PHONE_UDP=<Tailscale IPv4>:<port>`가 있으면 스트림은
각 최신 측정값을 UDP 데이터그램 하나로 라이더의 폰에도 보낸다. GPS는
GPSD 보고마다, UWB는 거리마다, 레이더 프레임은 1초에 두 번, LoRa
스냅샷은 1초에 한 번이다. Pi는 보내기만 한다. 수신 포트를 열지 않고
응답도 기대하지 않는다. 데이터그램은 평문이고 암호화와 접근 제어를 Tailscale에
기대므로, 대상은 Tailscale 주소(`100.64.0.0/10`)여야 한다.
다른 주소면 서비스가 시작할 때 멈춘다. 설정하지 않으면 피드는 꺼진다.

```json
{"v":1,"kind":"gps|uwb|radar|lora","device":"pi0805","rider_id":1,"session":"…",
 "seq":42,"sent_at_ms":1791733853332,"body":{}}
```

`body`는 센서의 측정값이다. GPS와 UWB는 상태 스냅샷이 담는 것과 같은 객체,
레이더는 수신기 진단을 뺀 레이더 프레임, LoRa는 짧은 요약이다.
fix가 있는 GPS 본문:

```json
{"event_id":"r1:0123456789abcdef0123456789abcdef:gps:4821","rider_id":1,
 "device":"/dev/argos-gps","session":"0123456789abcdef0123456789abcdef",
 "sequence":4821,"synthetic":false,"fix_valid":true,
 "received_at_ms":1791800000000,"ts_ms":1791799999000,
 "latitude":37.6555,"longitude":126.765,"speed_kmh":18.4,"course_deg":271.5,
 "altitude_m":18.2,"satellites_used":11,"fix_quality":1,"hdop":0.8,
 "receiver_reporting":true}
```

| GPS 필드 | 의미 |
| --- | --- |
| `event_id` | `r<N>:<session>:gps:<sequence>`, 같은 측정값의 JetStream 메시지 ID이기도 하다 |
| `rider_id`, `device`, `session`, `sequence` | 라이더, GPSD 장치 경로, 이번 실행의 세션, 그 안에서의 측정값 번호 |
| `synthetic` | Pi에서는 `false`. 테스트 빌드(`test-direct-runtime`)에서만 `true` |
| `fix_valid` | Boolean: 측정값에 위치가 있다 |
| `received_at_ms` | GPSD에서 측정값을 받은 시점의 Pi 시계 |
| `ts_ms` | 수신기 자체의 UTC 시각. 수신기가 보고하지 않았으면 `null` |
| `latitude`, `longitude` | 도 단위. fix가 없으면 `null` |
| `speed_kmh`, `course_deg`, `altitude_m`, `hdop` | 수신기가 보고했을 때만 있다 |
| `satellites_used`, `fix_quality` | GPSD에서 온다. 모르면 0 |
| `receiver_age_ms` | 해당 수신기가 마지막으로 보낸 GPSD 위치 보고 이후의 경과 시간(밀리초). 첫 보고 전에는 `null`이다. |
| `receiver_reporting` | 최근 3초 안에 GPSD가 수신기의 보고를 전달했으면 fix 여부와 상관없이 true다. 그래서 폰이 실내에 있는 수신기와 없는 수신기를 구별할 수 있다 |

fix가 없으면 `latitude`와 `longitude`는 `null`이고 선택 측정값은
없다. 은퇴한 설계의 필드(`schema_version`,
`type`, `source`, `row_id`, `inferred`, `recorded_at_ms`)는
2026-10-12에 제거되었다. 이를 읽는 쪽은 없었다. 읽는 쪽은 모르는 필드를 무시해야 하므로,
그 날짜 이전의 폰이나 `argosctl` 빌드도 새 본문을 읽고,
현재 빌드도 예전 본문을 읽는다.

UWB 본문에는 필드가 세 개다. 수신 측(pi2305)의 LoRa 본문에는 최대
여섯 개가 있다(마지막 세 개는 상대에게 GPS fix가 있을 때만). 송신 측(pi0805)에서는
`connected: false`, `fix_valid: false`, 마지막 송신 시각인 `transmitted_at_ms`다:

```json
{"peer_address":"AA02","received_at_ms":1791764698683,"distance_m":0.41}
{"connected":true,"received_at_ms":1791765155653,"fix_valid":true,
 "latitude":37.65,"longitude":126.77,"fix_at_ms":1791765155000}
```

LoRa 링크 카운터와 신호 세기는 `argosctl`을 위해 상태 스냅샷에 남는다. `seq`는
한 세션 안에서 모든 종류에 걸쳐 증가한다. 잃어버린 데이터그램은 다시 보내지 않는다. 다음 것이
대신하며, 폰은 조용한 피드를 오래된 것으로 다룬다. `argosctl status`는
`publishing.phone_push`, `phone_push_sent`, `phone_push_failed`를 보고한다. iOS 앱은
포트 8770에서 듣는다.

## 제거된 구성 요소

SQLite 포워더와 매처(`gps_forwarder.c`, `gps_matcher.c`)와 그
테스트는 직접 스트림의 Mac PostgreSQL 전달이 2026-10-12에 확인된 뒤
제거되었다. 마지막으로 있던 커밋은 `ae756f6`이다.
