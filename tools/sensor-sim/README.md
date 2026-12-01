# argos-sensor-sim

**한국어** · [English](README.en.md)

합성 Argos Pi 측정값을 만드는 호스트 쪽 CLI다. 결정론적 센서 모델 하나가 JSON stdout,
iOS 인터페이스와 맞는 인증된 HTTP 엔드포인트, Pi의 UDP 폰 피드를 모두 공급한다. 앞으로 만들
시뮬레이터 앱의 CLI 계층이다.

작업 공간에서 유일한 시뮬레이터다. iOS 앱의 시뮬레이션 모드, 단위 테스트, UI 테스트는
`argos-sensor-sim serve`를 상대로 돈다. `apps/ios/docs/SIMULATION.md`를 본다.

## 여기서 시작

이 디렉터리에서 `make install`을 실행하면 `argos-sensor-sim`이 `~/.local/bin`(PATH에 있어야
한다)에 링크된다. 설치 스크립트는 관련 없는 기존 명령을 덮어쓰지 않는다. Python 3.10 이상이
필요하며, CLI는 표준 라이브러리만 쓴다.

```sh
argos-sensor-sim                                # all sensors for 10 seconds
argos-sensor-sim sensors
argos-sensor-sim scenarios
argos-sensor-sim sample
argos-sensor-sim run --duration 30
argos-sensor-sim run --scenario approach --sensors gps,uwb,radar --duration 40
argos-sensor-sim run --duration 0                 # until Ctrl+C
```

`run`의 모든 줄은 `schema_version`, `synthetic`, `run_id`, `sensor`, `rider_id`,
`sequence`, `elapsed_ms`, `sampled_at_ms`, `scenario`, `subject`, `data`를 담은 완전한 JSON
측정값이다. stdout에는 배너도 마지막 요약도 없다. JSON이 기본이며 `--json`도 받는다. 오류는
stderr에 JSON으로 나온다. 잘못된 인수는 종료 코드 2, 전송 실패는 3이다. 정상 종료, Ctrl+C,
SIGTERM, 출력 파이프가 닫힌 경우는 0을 돌려준다. `--help`는 사람이 읽는 형식이다.

기계가 읽을 수 있는 인터페이스, 이벤트 JSON Schema, 단위, 전송 의미, 엔드포인트 목록은
`argos-sensor-sim schema`로 본다.

## 측정값과 시나리오

| 센서 | 기본 주기 | 시뮬레이션하는 값 |
| --- | --- | --- |
| GPS | 1 Hz | 위도, 경도, 고도, 속도, 진행 방향, UTC 시각, fix 상태, 위성 수, HDOP |
| UWB | 2 Hz | 다른 라이더까지의 거리, AA01/AA02 주소, SNR, 최신성 |
| 후방 레이더 | 5 Hz | LD2451 각도, 거리, 방향, 상대 속도, SNR, TTC, 경고, 수신기 상태 |
| LoRa | 5초마다 | STM32 온도, 습도, 밝기 패킷, 송신자, RSSI, 보고된 SNR |
| Vision | 2 Hz | Nano의 사람, 자동차, 자전거, 오토바이, 합산 이륜차, 추론 메타데이터 |

두 라이더는 녹화된 일산호수공원 자전거 경로를 일정한 18 km/h로 달린다.
`argos_sensor_sim/ilsan.geojson`에는 OSRM 자전거 라우터가 37.650984, 126.770795에서
37.657503, 126.766874까지 1.19 km 경로에 대해 돌려준 점 76개가 들어 있다(요청, 출처, 가져온
날짜는 파일 안에 있다). `route.py`는 그 점들을 따라 보간하며, 실행 중에 경로를 탐색하지 않는다.
끝에 닿으면 라이더는 돌아서 같은 경로를 되돌아온다. 편도는 약 3분 58초이며, 두 끝을 직선으로
잇는 일은 없다. `--once`를 주면 대신 마지막 점에서 멈춘다. 라이더 2는 도로를 따라 32 m 앞에
있다. UWB는 실제 간격에 15 cm 노이즈를 더해 센티미터 단위로 반올림한 값이다.
`--speed-kmh 0`은 두 라이더를 멈춰 둔다. `--rider-id 2`는 로컬과 상대 역할을 맞바꾼다. 경로
데이터는 © [OpenStreetMap contributors](https://www.openstreetmap.org/copyright)이며 ODbL을
따른다. 경로 탐색은 [OSRM / FOSSGIS](https://map.project-osrm.org/about.html)가 했다.

`healthy`는 유효한 측정값을 낸다. `approach`는 후방 차량을 자전거 쪽으로 다가오게 해
CAUTION/WARNING/DANGER를 거쳐 추월하고, 범위를 벗어나 멀어지게 한다. 경고와 TTC 계산은 Pi
수신기의 임계값을 쓴다. `radar-danger`는 차량 하나를 8 m 뒤에서 다가오는 상태로 붙잡아 두어
DANGER가 계속된다. `radar-empty`는 표적이 0개인 새 SAFE 프레임을 낸다. `radar-stale`,
`gps-loss`, `peer-gps-loss`, `uwb-loss`, `lora-loss`, `vision-loss`, `offline`은 측정값을 쓸 수
없는 상황을 시험한다. `offscreen`은 폰의 지도 밖 마커를 위해 상대를 로컬 라이더 북쪽 1.4 km,
UWB 범위 밖에 둔다. `phone-gps-loss`는 시뮬레이션 iPhone에서만 fix를 없앤다. `cycle`은 각
시나리오를 15초씩 돌린 뒤 healthy로 돌아온다. 빠진 값은 null이며, 0이라는 측정값을 지어내지
않는다. `argos-sensor-sim scenarios`가 모두 보여 준다.

스냅샷은 고정된 기본 epoch를 쓰고, 스트림과 서버는 기본으로 현재 UTC 시각을 쓴다. 시드, epoch,
실행 ID를 고정하면 스트림을 똑같이 반복할 수 있다.

```sh
argos-sensor-sim sample --at 22 --scenario approach
argos-sensor-sim sample --at 22 --scenario approach --api
argos-sensor-sim run --fast --duration 60 --seed 42 \
  --epoch-ms 1800000000000 --run-id replay-42 > /tmp/argos-readings.ndjson
```

`--fast`는 잠들지 않고 시뮬레이션 시각을 진행시킨다. 파일 생성과 격리된 파이프라인 테스트용이다.
최신성 검사에는 실시간 모드와 현재 epoch를 쓴다. 지속 시간은 끝점을 포함하지 않는다. 10초면
GPS 10개, UWB 20개, 레이더 50개, LoRa 2개, vision 20개 측정값이 나온다. `data`에는 원본
페이로드가 들어 있고, 바깥의 `sampled_at_ms`는 그 센서를 쓸 수 없을 때도 예정된 틱을 나타낸다.

## 시뮬레이터 앱과 iOS를 위한 HTTP

```sh
argos-sensor-sim serve --scenario healthy
# Another terminal:
argos-sensor-sim status
argos-sensor-sim scenario radar-stale
argos-sensor-sim scenario healthy
argos-sensor-sim restart                          # riders back to the start of the route
```

기본 주소는 `http://127.0.0.1:28766`으로, 8766의 Pi API와 다르다. `serve --port 0`은 빈 포트를
할당하며, stdout의 첫 줄은 실제 호스트, 포트, 실행 ID를 담은 `server.ready`다. 서버는
포그라운드에 머문다. 네이티브 앱은 이 실행 파일을 띄우고, 그 줄을 읽고, `status` /
`scenario NAME --url URL`을 실행하고, SIGTERM으로 자식 프로세스를 멈춰야 한다. 차트용으로는
`run` NDJSON을 쓰거나 `/sim/sensors`를 GET할 수 있다. 데몬이나 PID 파일은 없다. `scenario`는
경과 시간과 라이더 움직임을 유지한다. `restart`는 타임스탬프를 이어 가면서 라이더를 경로
시작점으로 되돌리므로 측정값은 계속 최신이다. 기록 중인 주행이 있으면 먼저 끝낸다. 그렇지
않으면 그 순간 이동이 주행에 들어간다.

요청에는 `Authorization: Bearer <token>`이 필요하다. 로컬 기본 토큰은
`argos-simulation-only`다. `ARGOS_SIM_TOKEN`이 서버와 제어 명령 모두에서 이를 덮어쓰며, 출력되지
않는다. 루프백 밖에 바인딩할 때는 사용자 지정 토큰이 필요하다. 예를 들어 실제 iPhone을 위한
`--host 0.0.0.0`이 그렇다. 개발용 iOS 설정에는 그 Mac 주소, 포트, 시뮬레이터 토큰을 쓴다.

| 엔드포인트 | 사용처 |
| --- | --- |
| `GET /v1/state` | iOS `PiState`. GPS 최신성과 no-fix 동작 포함 |
| `GET /v1/rear-radar` | iOS `RearRadarSnapshot` |
| `GET /v1/team` | iOS `TeamSnapshot`. 상대 GPS와 스칼라 UWB 거리 포함 |
| `POST /v1/team` | 공유 임대 `{session, sequence, enabled}`; 수명 15초 |
| `GET /sim/phone` | iOS `SimulatedPhoneLocation`: 로컬 라이더 위치에 있는 가짜 iPhone GPS fix |
| `GET /sim/sensors` | 앞으로 만들 시뮬레이터 앱을 위한 모든 센서 페이로드 |
| `GET /sim/uwb`, `/sim/lora`, `/sim/vision` | 개별 추가 페이로드 |
| `GET /sim/status` | 실행 ID, 경과 시간, 시나리오, 경로 길이, 속도, `loop`, 요청 수 |
| `POST /sim/control` | 본문 `{"scenario": NAME}`; `scenario` 명령 |
| `POST /sim/restart` | 라이더를 경로 시작점으로 되돌림; `restart` 명령 |

iOS 팀 클라이언트는 공유 임대를 갱신한다. 임대 전에는 `/v1/team`이 멤버를 돌려주지 않는다.
시퀀스 번호는 늦게 온 요청이 비활성화를 되돌리지 못하게 막는다. `offline` 동안 Pi
엔드포인트(`/v1/...`)는 503을 돌려주지만 시뮬레이터 제어와 `/sim/phone`은 계속 닿는다. 장애는
폰이 아니라 Pi의 것이다.

`/sim/phone`은 `synthetic`, `timestamp`(Unix 초), `fix_valid`, `lat`, `lon`, `speed_mps`,
`horizontal_accuracy`(3 m), `course_deg`를 1초에 한 번 돌려준다. 시뮬레이션 모드에서 iOS 앱은
CoreLocation 대신 이것으로 주행을 기록하므로, 폰과 Pi가 같은 도로를 보고한다. `fix_valid`를
지우는 시나리오는 `phone-gps-loss`뿐이다.

### 폰 피드 (UDP)

iOS Telemetry 화면의 입력은 하나다. Pi가 포트 8770으로 폰에 보내는 데이터그램이다
(`devices/pi/docs/STREAM.md`). `serve --phone-udp`는 같은 데이터그램을 보낸다. Pi의
`ARGOS_PHONE_UDP`처럼, 설정하지 않으면 꺼져 있다.

```sh
argos-sensor-sim serve --phone-udp 127.0.0.1:8770          # iOS Simulator
argos-sensor-sim serve --phone-udp IPHONE_TAILSCALE_IPV4:8770
```

대상은 루프백이나 Tailscale 주소여야 한다. 레이더는 1초에 두 번, GPS, UWB, LoRa는 1초에 한 번
간다. 봉투에는 라이더 1이면 `pi0805`, 라이더 2면 `pi2305`가 적히고, 실행 ID가 세션이 된다.
본문에는 Pi가 보내는 필드가 들어 있다. `receiver_reporting`을 포함한 GPS 측정값
(`devices/pi/src/sensor_stream.c`의 `gps_payload()`와 같은 필드 집합; fix가 없는 측정값은 좌표가
null이고 속도, 진행 방향, 고도, HDOP가 없다), 필드 네 개짜리 UWB 거리, 수신기 진단을 뺀 레이더
프레임, 그리고 `connected`, `received_at_ms`, 상대의 fix를 담은 LoRa 본문이다. UWB 거리를
잃으면 데이터그램을 보내지 않고, `offline`이면 아무것도 보내지 않는다. 앱의 시뮬레이션 모드는
`pi0805`를 읽으므로 기본값인 라이더 1을 쓴다. HTTP 어댑터는 실시간 텔레메트리용이며, 저장된
주행의 페이지 넘김은 구현하지 않는다. 이 CLI는 CoreLocation을 건드리거나 로그인을 우회하지
않는다. `/sim/phone`을 읽기로 선택하는 것은 앱의 Debug 시뮬레이션 모드다.

## Subject 레이블

각 측정값에는 `subject` 레이블이 붙는다. 기본값은 `sim.argos.rider1.<suffix>`이다(`gps.live`,
`uwb.range`, `rear-radar.latest`, `lora.received`, `vision.counts`). `--namespace`는 접두사를
바꾸며 `sim.`으로 시작해야 한다. `--rider-id 2`는 `rider2`를 쓴다. 레이블은 이름일 뿐이다.
`publish` 명령과 그 NATS 클라이언트는 아무도 구독하지 않아 2026-10-12에 제거되었다. Mac
파이프라인을 처음부터 끝까지 시험하려면 실제 `argos-sensor-stream`을 돌리는
[sim-stack](../sim-stack/README.md)을 쓴다.

이 도구는 직렬 포트나 BLE에 접근하지 않고, GPSD에 주입하지 않고, 실운영 Pi 데이터베이스를 바꾸지
않으며, 실운영 자격 증명을 쓰지 않는다. GPS 과거 protobuf 배치와 OSRM 출력은 파이프라인에서
파생되는 산출물이며, 이 첫 버전의 범위 밖이다. Vision 개수는 `source_kind=validation`이 붙은
JSON 투영이지, 실제 Nano 수신기로 보내는 영상이나 protobuf POST가 아니다. LoRa 데이터는 수신된
패킷을 기술하며, 무선 송신이나 상대의 수신 확인을 주장하지 않는다.

## 검증

```sh
make test
```

테스트는 결정론적 재생, 서로 독립적인 주기, 물리적으로 일관된 GPS/UWB, 실제 Pi 레이더
파서와 임계값, LoRa 패킷 필드, 개수 불변식, 끊김과 복구, JSON 오류, 실시간 속도 조절, 프로세스
종료, HTTP 인증/제어/임대/재시작, 녹화된 경로와 그 경로를 끝내는 두 방식, 시뮬레이션 iPhone fix,
폰 피드의 본문, 봉투, UDP 전달을 다룬다. 첫 버전의 점검(제거된 NATS 발행기 포함)은
[../../docs/records/argos-sensor-sim/](../../docs/records/argos-sensor-sim/validation-20261012.md)에 있다.
