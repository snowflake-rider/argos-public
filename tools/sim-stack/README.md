# 시뮬레이션 Argos 스택

**한국어** · [English](README.en.md)

시뮬레이션된 라이더 1 Pi가 데이터를 넣는, 격리된 두 번째 Mac 파이프라인이다. 하드웨어
없이, 그리고 라이브 `argos` 데이터베이스에 합성 주행을 쓰지 않고 수집, 맵매칭, API,
iOS 앱을 시험할 때 쓴다.

```text
pi0805 container: synthetic sensors → argos-sensor-stream (unmodified C binary)
    → GPS → sim broker → argos-ingest → sim PostgreSQL ↔ live OSRM (read-only)
    → UWB, radar, LoRa → phone UDP feed only     ↑
                                        sim API on 127.0.0.1:28767
```

센서 입력을 빼면 모두 실제 구성 요소다. Pi 바이너리는 `devices/pi/src` 작업 트리에서
빌드하고, ingest와 API는 `../../server/ingest`와 `../../server/api`에서 빌드하며, 데이터베이스는
`../../server/postgres/sql/schema.sql`로 만든다. 시뮬레이션된 Pi는 호스트 이름 `pi0805`인
라이더 1로 발행하므로, Mac 쪽에서는 실제 Pi와 구별할 수 없다.

Pi에서와 마찬가지로 GPS만 Mac 쪽에 도달한다. UWB, 레이더, LoRa 값은
스트림의 상태 스냅샷과 폰 피드에만 있고, `app.telemetry`에 행을 추가하지 않는다.
2026-10-12 이전에 만든 시뮬레이션 데이터베이스에는 그 종류의 예전 행이 아직 남아 있다.

## 사용법

```sh
./simctl start      # create credentials, build, start, copy riders, create streams
./simctl status     # containers, scenario, GPS row counts, the Pi's UWB/LoRa/radar/phone feed state
./simctl scenario approach
./simctl stop
```

`start`는 반복해도 안전하다. 시나리오: `healthy`, `approach`(차량 한 대가 40초마다
뒤에서 다가오며 CAUTION/WARNING/DANGER를 거친다), `gps-loss`, `uwb-loss`,
`radar-stale`. 시나리오는 바꾸거나 Pi 컨테이너가 다시 시작될 때까지
유지된다.

| 서비스 | Mac 주소 | 라이브 대응 |
| --- | --- | --- |
| 브로커 | `127.0.0.1:24222` | `4222` |
| PostgreSQL | `127.0.0.1:25432` | `5432` |
| API | `127.0.0.1:28767` | `8767` |

자격 증명은 `~/.config/argos/sim/` 아래에 한 번 생성되며 라이브 자격 증명과
분리되어 있다. `start`는 라이브 데이터베이스에서 `app.users`만 복사하므로,
같은 Google 계정으로 로그인해 같은 라이더와 Pi에 연결된다. 주행 데이터는
복사하지 않는다. 시뮬레이션 데이터를 모두 버리려면 여기서 `docker compose down -v`.

## 무엇이 합성인가

`pi/feeder.py`는 Pi의 하드웨어만 대신하고 그 밖에는 아무것도 바꾸지 않는다. UWB와 LoRa는
바이너리에서 선택 사항이다. 바이너리는 가짜 무선 모듈을 실제 모듈처럼 설정하고,
가짜 UWB 모듈에서는 읽기만 한다.

| 입력 | Pi에서 | 여기서 |
| --- | --- | --- |
| GPS | TCP 2947의 GPSD | 가짜 GPSD: `pi/route.json`을 따라 1 Hz로 TPV와 SKY |
| UWB | 시리얼 모듈 (`UWB_DEVICE`) | 의사 터미널: 약 32 m 앞의 가상 라이더 2까지의 거리 줄을 2 Hz로 |
| LoRa | REYAX 시리얼 모듈 (`LORA_PORT`) | 의사 터미널: AT 설정 명령에 응답하고 보내는 위치를 매번 받아들인다. 링크는 단방향(라이더 1이 보내고 라이더 2가 듣는다)이므로 시뮬레이션된 라이더 1은 아무것도 받지 않는다 |
| 후방 레이더 | BlueZ를 통한 ESP32-C3 브리지 (`RADAR_ADDRESS`) | 가짜 `org.bluez`가 있는 비공개 D-Bus (`pi/bus.conf`, `DBUS_SYSTEM_BUS_ADDRESS`): 연결된 기기 하나의 Nordic UART characteristic이 5 Hz로 레이더 프레임을 notify한다 |

`radar_receiver.c`에는 테스트용이나 루프백 입력이 없으므로, 레이더는 Pi에서 쓰는 것과
같은 BlueZ D-Bus 인터페이스로 입력을 받는다. 컨테이너에는 Bluetooth가 없고
Mac의 Bluetooth에도 접근하지 않는다.

경로는 Mac OSRM 엔진에서 뽑은 일산호수공원 둘레 6.8 km 순환 자전거 경로이며,
18 km/h(`SIM_SPEED_KMH`)로 달리고 약 1.5 m의 위치 오차가 천천히 흔들린다.
수정하지 않은 바이너리가 Pi에서와 똑같이 라벨을 붙이므로 측정값에 합성 표시는 없다.
격리는 별도의 브로커와 데이터베이스로 이루어진다.

## 클라이언트 시험

- **iOS:** `ARGOS_SESSION_API_URL`이 시뮬레이션 API를 가리키도록 빌드한다.
  iOS Simulator는 `http://127.0.0.1:28767`에 닿는다. 실제 폰에서는
  `ARGOS_SIM_API_BIND_IP=<Mac Tailscale IPv4> ./simctl start`로 시작하고 그 주소를 쓴다.
- **폰 센서 피드:** `ARGOS_SIM_PHONE_UDP=<phone Tailscale IPv4>:8770 ./simctl start`는
  pi0805처럼 시뮬레이션된 Pi가 GPS, UWB, 레이더, LoRa 값을 폰으로 보내게 한다.
  바이너리는 Tailscale 주소(`100.64.0.0/10`)나 루프백만 받아들인다.
  `127.0.0.1:8770`을 쓰면 데이터그램이 Pi 컨테이너 안에 머물며,
  `docker exec`로 실행한 UDP 리스너로 읽을 수 있다.
- **시뮬레이션하지 않는 것:** 포트 8766의 Pi 폰 API(`gps-api`), 라이더 2의 Pi,
  카메라와 비전, 그리고 포트 8767의 라이브 API를 읽는 STM32 피드.
