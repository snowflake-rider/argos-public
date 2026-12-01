# Argos Pi 아키텍처

**한국어** · [English](ARCHITECTURE.en.md)

지금 각 Raspberry Pi에서 무엇이 돌고, 어디서 읽으면 되는지 정리한다. Pi는 보내기만 한다.
저장, 맵매칭, API는 Mac에 있다(상위 작업 공간의 `AGENTS.md`를 본다).
운영 세부 사항은 [docs/STREAM.md](docs/STREAM.md)에 있다.

## 프로세스 하나, 센서마다 스레드 하나

`argos-jetstream.service`는 바이너리 하나, `src/build/argos-sensor-stream`을 돌린다
([`src/sensor_stream.c`](src/sensor_stream.c)의 `main()`). 디스크에 상태를 두지
않는다. 측정값은 RAM에 있고, 쓰는 파일은 tmpfs 위의 상태 스냅샷 하나뿐이다.

```mermaid
flowchart LR
  GPSD[argos-gpsd.service<br>gpsd on :2947] --> G[read_gps thread]
  UWB[USB UWB module] --> U[read_uwb thread]
  LORA[REYAX LoRa UART] <--> L[read_lora thread]
  BLE[Rear radar, BLE via BlueZ] --> R[read_radar thread]
  G -->|protobuf| Q[RAM queue] --> M[main loop] -->|JetStream publish, SSH tunnel 127.0.0.1:14222| MAC[(Mac broker)]
  G -->|latest fix| L
  G & U -->|JSON datagram| PH[Rider's phone, UDP over Tailscale]
  L & R --> P[push_phone_feed thread] -->|JSON datagram| PH
  M -->|every second| ST[/run/user/UID/argos-stream/status.json/]
  ST --> CTL[argosctl] --> WD[argos-watchdog.timer]
```

| 스레드 | 하는 일 | 보내는 곳 |
| --- | --- | --- |
| `read_gps` | GPSD에서 초당 `gps_data_point` 하나를 읽는다. fix가 있든 없든 읽는다 | Mac(protobuf)과 폰(`gps`) |
| `read_uwb` | USB 모듈의 거리 줄을 읽고, 상대 라이더의 주소(라이더 1은 `AA02`, 라이더 2는 `AA01`)로 거른다 | 폰(`uwb`) |
| `read_lora` | 단방향 LoRa. 라이더 1이 최신 GPS 지점을 5초마다 보내고, 라이더 2는 듣는다 | 공유 상태, 그다음 폰 |
| `read_radar` | `RADAR_ADDRESS`가 설정된 경우에만 동작한다. 후방 레이더의 BLE 알림을 받는다 | 공유 상태, 그다음 폰 |
| `push_phone_feed` | 타이머. 레이더 스냅샷을 초당 두 번, LoRa 상대 상태를 초당 한 번 보낸다 | 폰(`radar`, `lora`) |
| 메인 루프 | 큐의 맨 앞을 JetStream에 발행하고, 다시 연결하고, 상태 스냅샷을 쓴다 | Mac, 상태 파일 |

### Mac으로 가는 GPS

- 측정값마다 지점 하나를 담은 `argos.GpsBatch` protobuf로 인코딩한다
  (`gps_protobuf.c`). 실행별 순번은 페이로드에 없고, 메시지 ID에 실려 간다.
- subject는 `argos.rider<N>.gps.batch`, 기대하는 stream은 `ARGOS_RIDER<N>_GPS`다.
  메시지 ID `r<N>:<session>:gps:<seq>` 덕분에 브로커가 재전송을 버릴 수 있다.
- 큐는 최대 2048개 메시지 또는 4 MiB를 담는다. 메인 루프는 맨 앞을 동기식으로
  발행하고, 브로커가 확인 응답을 보낸 뒤에만 지운다. 발행에 실패한 메시지는
  RAM에 남고 1초 뒤에 다시 시도한다. 큐가 가득 차면 새 측정값은 버리고 그 수를
  센다(`dropped_messages`).
- 브로커는 `NATS_URL`(`nats://127.0.0.1:14222`)로 닿는다. Mac이 Tailscale 위의
  SSH로 포워딩하는 루프백 포트다. 멈추거나 다시 시작하면 아직 큐에 있던 것은
  잃는다. 그 수는 로그에 남는다.

### 폰으로 가는 모든 것

`ARGOS_PHONE_UDP`가 설정되어 있으면 모든 측정값을 JSON 데이터그램 하나로도
보낸다(`v`, `kind`, `device`, `rider_id`, `session`, `seq`, `sent_at_ms`, `body`).
GPS `body`는 측정값마다 `gps_payload()`가 한 번 만들며, 상태 스냅샷이 저장하는
것과 같은 객체다. 필드 목록은
[docs/STREAM.md](docs/STREAM.md#폰-피드-udp)에 있다.
이 소켓으로는 아무것도 받지 않고, 아무것도 다시 시도하지 않는다. 잃어버린
데이터그램은 다음 데이터그램이 대신한다. 피드가 평문이므로 대상은 Tailscale
주소(100.64.0.0/10)나 루프백이어야 한다. UWB, 레이더, LoRa는 이 경로로만 Pi를
떠난다.

### 상태 스냅샷

메인 루프는 1초에 한 번 `ARGOS_STREAM_STATUS`
(`/run/user/<uid>/argos-stream/status.json`)를 최신 GPS, UWB, LoRa, 레이더
측정값과 발행 카운터로 덮어쓴다. `argosctl`은 이 파일을 읽는다. 스트림이 돌고
있지 않으면 `unavailable`을 보고하며, 예전 측정값을 보여 주지 않는다.

### 빠른 실패 규칙

| 상황 | 결과 |
| --- | --- |
| 환경 변수가 없거나 잘못됨(`GPSD_DEVICE`, `UWB_DEVICE`, `LORA_PORT`, `LORA_KEY_FILE`, `ARGOS_STREAM_STATUS`, 라이더, 레이더 또는 폰 주소) | 하드웨어를 열기 전에 코드 2로 종료 |
| 시작할 때 LoRa 모듈을 설정할 수 없음 | 코드 1로 종료 |
| LoRa 모듈이 리셋되거나, 명령 세 개가 연속으로 실패함 | 코드 1로 종료 |
| GPS fix 없음, GPSD 중단, UWB 포트 없음 또는 실패, 레이더 없음, 브로커에 닿지 않음 | 계속 돌며 다시 시도 |

유닛의 `Restart=always`가 5초 뒤에 프로세스를 다시 띄운다.

## `src/` 읽는 순서

| 파일 | 하는 일 |
| --- | --- |
| `sensor_stream.c` | `main()`, 위의 스레드들, RAM 큐, 폰 데이터그램, 상태 스냅샷. 여기서 시작한다. |
| `gps_bus.c` | `ARGOS_RIDER_ID`를 읽고, `NATS_URL`, `NATS_USER`, `NATS_PASSWORD`로 NATS 연결과 JetStream 컨텍스트를 연다. |
| `gps_data.h` | `gps_data_point`: 유일한 측정 타입이며, 필드마다 `*_valid` 플래그가 있다. |
| `gpsd_reader.c` | libgps 클라이언트. TPV와 SKY 보고를 약 1초 동안 모아 지점 하나를 돌려주고, 3초보다 오래된 값은 만료시키며, 2초마다 다시 연결한다. |
| `gps_protobuf.c`, `generated/gps.pb.*`, `proto/` | nanopb로 `argos.GpsBatch`를 검증하며 인코딩·디코딩한다. `generated/`는 저장소에 들어 있고, `tools/generate-protobuf.sh`가 다시 만든다. |
| `gps_session.c` | `getrandom`으로 만든 UUID v4. 실행별 세션 ID로 쓴다. |
| `uwb_sensor.c` | UWB 시리얼 포트를 열고 잠그며, 줄을 읽고, 거리 보고를 파싱하고, AT 명령을 보낸다. |
| `lora_link.c` | REYAX 모듈을 다룬다. 무선 설정을 강제하고, 키를 불러오며, 라이더 1은 5초마다 보고를 보내고 라이더 2는 받는다. 무선 구간에서는 아무것도 확인 응답하지 않는다. |
| `lora_protocol.c` | LoRa 교환의 패킷 인코딩, 디코딩, 재전송 방지, 최신성 규칙만 담은 순수 코드. |
| `radar_receiver.c` | D-Bus(GLib)로 BlueZ를 다룬다. 고정된 주소를 찾아 연결하고, Nordic UART 알림을 구독하며, 스레드 안전한 스냅샷을 유지한다. |
| `radar_protocol.c` | 레이더 프레임과 대상별 경고 단계를 해석하는 순수 줄 디코더. |
| `third_party/nanopb`, `third_party/cjson` | vendored protobuf 런타임과 JSON 라이브러리. |

스트림 바이너리에 들어가지 않는 것: `find_module.c` + `find_module_main.c`
(`find-modules`, GPS, UWB, LoRa 포트의 읽기 전용 목록)와
`uwb_main.c`(`uwb-sensor`, 작업대에서 쓰는 독립 UWB 리더). 스트림과 모든
테스트처럼 둘 다 `src/Makefile`이 빌드한다.
`src/tests/`에는 C 테스트가 있다. `test_sensor_stream.c`는
`sensor_stream.c`를 포함하고, 의사 터미널과 루프백 소켓으로 이를 구동한다.

## 스트림 주변

| 경로 | 역할 |
| --- | --- |
| `gps-logger/run-gpsd` | `argos-gpsd.service`의 런처. GPS 수신기에서 사용자 로컬 `gpsd`를 시작한다. pi0805는 `config/pi0805/argos-gpsd.service.d/`에서 장치를 재정의한다. 스트림 유닛은 이 서비스를 필요로 한다. |
| `cli/` | `argosctl`: 읽기 전용 점검. 상태 스냅샷, `systemctl`, `journalctl`, 장치 탐색을 JSON으로 합친다(`status`, `doctor`, `sensors`, `logs`). 아무것도 다시 시작하거나 다시 설정하지 않는다. |
| `watchdog/` | `argos-watchdog`. `argos-watchdog.timer`가 1분마다 실행한다. `argosctl status --json`을 읽고, 실패한 서비스나 GPS가 오래된 스트림을 다시 시작한다. 선택 사항인 UWB에는 절대 손대지 않는다. |
| `config/systemd/` | 유닛 템플릿 네 개: `argos-gpsd.service`, `argos-jetstream.service`, `argos-watchdog.service`, `argos-watchdog.timer`. |
| `config/*.env.example` | `jetstream.env`(브로커 URL, 자격 증명, 라이더), `direct-stream.env`(장치 경로, 레이더 주소, 폰 대상). |
| `config/pi0805/`, `config/device-links.json` | 장치별 재정의와 레이더 짝 맞춤 표. |
| `config/sensors-package.files`, `tests/` | `make package-sensors`의 허용 목록과 그 구성 테스트. |
