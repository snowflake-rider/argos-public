# Pi 없이 앱 실행하기

**한국어** · [English](SIMULATION.en.md)

작업 공간에는 시뮬레이터가 하나 있다. `argos-sensor-sim`이다. Python 3
표준 라이브러리만 쓰는 프로그램으로, Argos iOS가 보내는 Pi 요청에 응답하고,
Telemetry 화면을 채우는 Pi의 UDP 폰 피드를 보내며, 기록과 지도 시험을 위해
가짜임이 분명히 표시된 iPhone GPS fix를 제공한다. Pi, 데이터베이스, 서비스,
하드웨어 설정은 아무것도 바뀌지 않는다.

이 프로그램은 이 저장소가 아니라 상위 작업 공간에 있다. 이 저장소는
`mac-server/` 옆에 있다고 가정하므로, 여기서 보면 프로그램 경로는
`../mac-server/argos-sensor-sim/argos-sensor-sim`이다. 그 폴더에서 `make install`을
실행하면 `~/.local/bin`에 링크가 생기고, 그 뒤로는 어디서든 `argos-sensor-sim`만으로
실행된다. 아래 명령은 이 이름을 쓴다. 모든 명령, 측정값, 필드는 시뮬레이터 자체의
[README](../../mac-server/argos-sensor-sim/README.md)에 설명되어 있다.

## 경로

시뮬레이션된 두 라이더는 사용자의 [OSRM Bike 기준 경로](https://map.project-osrm.org/?z=17&center=37.654250%2C126.770300&loc=37.650984%2C126.770795&loc=37.657503%2C126.766874&hl=en&alt=0&scale=metric&ly=openstreetmap.de&profile=1)를
따라 일산 호수공원을 지난다. 37.650984, 126.770795에서 37.657503,
126.766874까지 **1.189 km**이며, FOSSGIS OSRM **bike** 백엔드가 준 76개 점으로
이루어진다. 18 km/h로 가면 약 **3분 58초**가 걸린다. fix는 1 Hz로 지도상의
경로를 따르며, 재생 중에는 경로 탐색 서비스를 호출하지 않는다.

시뮬레이터는 `mac-server/argos-sensor-sim/argos_sensor_sim/ilsan.geojson`을 읽는다.
`Tests/ilsan.geojson`은 그 파일의 사본으로, 지도 레이아웃과 기록 테스트
(`ReferenceBikeRouteTests`, `LayoutTests`)가 독립된 클론에서도 빌드되도록 여기에
둔다. 두 파일은 함께 바꾼다. 경로 데이터는 ©
[OpenStreetMap contributors](https://www.openstreetmap.org/copyright)이며
ODbL을 따른다. 경로 탐색은 [OSRM / FOSSGIS](https://map.project-osrm.org/about.html)가 제공한다.
파일에는 정확한 요청, 출처, 가져온 날짜가 들어 있다.

## 시작과 제어

```sh
# Mac and iOS Simulator, bound to localhost
argos-sensor-sim serve --phone-udp 127.0.0.1:8770

# Instead, a physical iPhone over Tailscale (a custom token is required off localhost)
ARGOS_SIM_TOKEN=choose-one argos-sensor-sim serve --host 0.0.0.0 --phone-udp IPHONE_TAILSCALE_IPV4:8770
```

`--phone-udp`는 텔레메트리 데이터그램을 보낼 곳이다. 이 옵션이 없으면 아무것도
보내지 않으므로 Telemetry는 비어 있다. Pi의 `ARGOS_PHONE_UDP`처럼 루프백이나
Tailscale 주소만 받는다.

그 터미널은 열어 둔다. Ctrl-C로 멈춘다. 포트는 28766으로, 실제 Pi의 8766과
분리되어 있다(`--port`로 바꾼다). bearer 토큰은 `argos-simulation-only`이며
이 가짜 피드에만 쓴다. 다른 토큰을 쓰려면 서버와 앱 환경 양쪽에
`ARGOS_SIM_TOKEN`을 설정한다. 이 개발용 서비스는 자체 TLS가 없으므로 신뢰하는
네트워크 안에서만 쓴다.

다른 터미널에서:

```sh
argos-sensor-sim status
argos-sensor-sim scenario radar-danger
argos-sensor-sim scenario healthy
argos-sensor-sim restart
argos-sensor-sim sample --api --at 120 --scenario uwb-loss
```

`status`는 활성 시나리오, 경과 시간, 경로 길이, 속도, 공유 임대(lease), 요청 수를
보여 준다. `sample --api`는 서버 없이 한 시점의 결정적인 HTTP 응답을 출력한다.
라이더는 경로 끝에서 돌아서 되돌아오며, 이를 끝없이 반복한다. `serve --once`를
쓰면 마지막 점에서 멈춘다. `restart`는 타임스탬프를 이어 가면서 라이더를 첫 점으로
돌려보낸다. 이 도약이 주행에 들어가지 않도록 재시작 전에 진행 중인 기록을 마친다.
제어 명령에 `--url URL`을 주면 다른 호스트나 포트를 대상으로 한다.

## 가짜 입력으로 실제 iOS 앱 열기

**Debug** 빌드와 실제 Google 로그인을 쓴다. Xcode 스킴의 Run 인자에 두 개의
인자를 추가한다.

```text
--pi-simulator
http://127.0.0.1:28766
```

실제 iPhone에서는 localhost를 Mac의 전체 Tailscale MagicDNS 이름으로 바꾼다.
이 작업 공간의 Mac은 `http://mac-m3max.example-tailnet.ts.net:28766`이다. 두
장치 모두 Tailscale 연결을 유지한다. Debug 환경 변수 `ARGOS_SIMULATOR_URL`을
실행 인자 대신 써도 된다.

주황색 **SIMULATED DATA** 배너가 보여야 한다. 그러면 모든 Pi 요청이 시뮬레이터로
간다. Telemetry는 UDP 포트 8770에서 `pi0805`, 즉 시뮬레이터가 자신을 내세우는
장치의 데이터그램을 듣는다. 실제 pi0805가 같은 폰에 데이터를 보내면 그 화면에 섞이므로,
실제 피드는 시험용 폰에 보내지 않는다. 청록색 화살표는 시뮬레이션된 폰을 나타낸다.
방향은 GPS 진행 방향이며, 시뮬레이션된 자력계가 아니다. **Start**를 눌러 움직이는
궤적을 기록하고, **Route**를 눌러 기록된 경로 전체를 본다. 레이더는 보이는 상태로
시작하며 기존의 탭으로 최소화하기와 끌기 동작을 지원한다. Metrics, Telemetry,
Settings는 평소 운용과 같은 앱 코드를 쓴다.

시뮬레이션은 환경설정, 누적값, 저장된 경로를 따로 둔다. 시험 서버나 토큰을 실제
Pi 설정 위에 저장하지 않는다. 이 모드에서는 **Connect Pi**가 비활성화된다. 같은
시뮬레이션 인자로 다시 열면 가짜 경로가 복원된다. 새로 시험하려면
`--reset-simulated-ride`를 추가해 시뮬레이션된 주행 데이터만 지우고, 재실행 복구를
시험하기 전에는 이 인자를 뺀다. 하드웨어로 돌아가려면 시뮬레이션 인자나 환경 변수를
빼고 다시 실행한다. Release 빌드에는 시뮬레이션 모드가 없다. Google 인증은 절대
가짜로 만들지 않는다.

## 앱이 읽는 것

| 피드 | 내용 |
| --- | --- |
| `GET /v1/state` | 지도 마커용으로 1 Hz로 오는 Pi의 GPS 위치, fix 유효성, 경과 시간 |
| `POST /v1/team` | 세션별 GPS 공유 임대, 갱신, 해제, 시퀀스 순서 |
| `GET /v1/team` | 도로를 따라 32 m 앞에 있는 라이더 2의 위치와 그까지의 UWB 거리 |
| `GET /v1/rear-radar` | 5 Hz 레이더 프레임: 각도, 거리, 방향, 속도, SNR, 충돌까지 남은 시간이 있는 목표물과 경고 |
| `--phone-udp`로 가는 UDP | `pi0805`로서 보내는 Pi의 폰 피드: `gps`, `uwb`, `lora` 데이터그램은 초당 한 번, `radar`는 초당 두 번이며, 본문은 `argos-sensor-stream`이 보내는 것과 같다 |
| `GET /sim/phone` | 가짜 iPhone fix: 좌표, 정확도, 속도, 타임스탬프, 진행 방향을 1 Hz로 제공하며 `synthetic`으로 표시된다 |
| `GET /sim/status`, `POST /sim/control`, `POST /sim/restart` | CLI 명령이 쓰는 대로 상태 확인, 시나리오 선택, 시작점으로 되돌리기 |

모든 HTTP 요청에는 시뮬레이션 bearer 토큰이 필요하다. 데이터그램은 상위 작업 공간의
`argos-pi/docs/STREAM.md`를 따른다. 시뮬레이터는 보내기만 하고, UWB 거리를 잃으면
데이터그램을 보내지 않으며, `offline` 동안에는 아무것도 보내지 않는다. 팀원은 앱이
공유 임대를 갱신하는 동안에만 나타난다. 목표물이 없는 레이더 프레임은 유효한
측정값이지만 오래된 프레임은 그렇지 않으며, 앱은 마지막 유효 레이더 화면을 유지한다.

하드웨어에서는 레이더 패널과 지도 위치가 UDP 피드에서 온다. 시뮬레이션 모드에서는
앱이 이를 HTTP로 폴링하며(`v1/rear-radar`, `v1/state`), 데이터그램은 Telemetry만
읽는다.

| 시나리오 | 예상 동작 |
| --- | --- |
| `healthy` | 실시간 폰 및 Pi GPS, 팀원, UWB, LoRa. 차량 한 대가 57~73 m 뒤에서 따라온다 |
| `approach` | 40초마다 차량 한 대가 90 m에서 다가오며 CAUTION, WARNING, DANGER를 거쳐 지나간 뒤 멀어진다 |
| `radar-danger` | 가까이 접근하는 목표물과 긴급 후방 경고 |
| `radar-stale` | 레이더 화면이 멈춘다. BLE는 연결되어 레이더를 기다리며, 최신 레이더 데이터는 오래된 상태다 |
| `radar-empty` | 빈 레이더 화면. 최신 레이더 데이터는 실시간이며 목표물은 0개다 |
| `gps-loss` | GPS 수신기는 감지되었고 위성을 기다리는 중이다. 폰의 경로는 계속 이어진다 |
| `peer-gps-loss` | 라이더 2의 위치를 잃는다. 마커와 빛은 숨겨지고 UWB는 여전히 읽힌다 |
| `uwb-loss` | UWB 거리는 8초 후 오래된 상태가 되고, USB 상태는 15초 후 알 수 없음이 된다. 팀원은 GPS로만 표시된다 |
| `lora-loss` | LoRa가 오래된 상태가 되고 무선기는 더 이상 응답 중으로 표시되지 않는다(시뮬레이션된 Pi는 송신 측인 라이더 1이므로 송신이 멈춘다). 다른 센서는 각자의 상태를 유지한다 |
| `vision-loss` | 앱에는 아무 변화가 없다. Nano 집계는 폰에 표시되지 않는다 |
| `offscreen` | 팀원이 북쪽 1.4 km에 있고 UWB 거리가 없다. 일반 따라가기 보기에서 주황색 방향성 가장자리 빛이 보인다 |
| `phone-gps-loss` | 폰의 경로가 더 이상 늘지 않는다. 복구되면 별도의 구간이 시작된다 |
| `offline` | Pi 요청은 503을 반환하고 데이터그램은 보내지 않는다. 6초 후 장치 상태는 알 수 없음이 된다. 날짜가 붙은 텔레메트리 측정값과 레이더 화면은 유지된다. 꺼진 Pi 옆에서처럼 폰 자체의 fix는 계속된다 |
| `cycle` | 위의 각 시나리오를 15초씩 차례로 |

앱에는 카메라 스트리밍이 없으므로 가짜 영상도 없다. 시뮬레이션은 앱의 처리를
점검할 뿐, BLE, 무선, GPS 하드웨어, 실제 나침반 동작, 잠긴 화면에서의 Core Location
전달은 점검하지 않는다. 이것들은 여전히 실제 주행이 필요하다.

## 테스트

시뮬레이터 자체 테스트는 `../mac-server/argos-sensor-sim`에서 `make test`로 돌린다.

일반 단위 테스트 묶음은 서버 없이 돈다. 시뮬레이터 기반 테스트는
`ARGOS_SIMULATOR_URL`이 닿지 않으면 건너뛴다. `xcodebuild`는 `TEST_RUNNER_`로
시작하는 변수를 접두사를 뗀 채 테스트에 넘기므로, 서버를 시작하고 다음을 실행한다.

```sh
argos-sensor-sim serve --phone-udp 127.0.0.1:8770

TEST_RUNNER_ARGOS_SIMULATOR_URL=http://127.0.0.1:28766 \
xcodebuild -project Argos.xcodeproj -scheme Argos \
  -destination 'platform=iOS Simulator,name=Argos iPhone 15 Pro Max' \
  -parallel-testing-enabled NO \
  -only-testing:ArgosTests/SimulationIntegrationTests \
  -only-testing:ArgosUITests/SimulationUITests test
```

서버가 사용자 지정 토큰을 쓰면 `TEST_RUNNER_ARGOS_SIM_TOKEN=...`을 추가한다.
Xcode에서는 대신 스킴의 Test 환경에 같은 변수를 (접두사 없이) 설정한다. 서버를
먼저 시작한다. 텔레메트리 테스트가 `127.0.0.1:8770`에서 데이터그램을 듣기 때문이다.
시나리오를 바꾸는 테스트나 CLI 명령을 한 서버에 동시에 돌리지 않는다.

`SimulationIntegrationTests`는 로그인이 필요 없다. `SimulationUITests`는 장치에
기존의 실제 Google 세션이 있어야 한다. 이 테스트는 일반 모드와 시뮬레이션 모드를
모두 실행하고, 센서 장애를 일으키고, 경로를 기록하고, 일시정지 및 완료 상태의 재실행
복구를 확인하며, 오염을 잡아내기 위해 실제 전체 주행 지표를 전후로 비교한다. 장치는
테스트가 선택한 화면에 그대로 둔다. 실제 iPhone에서는
`-destination 'platform=iOS,name=...'`, Mac의 Tailscale URL, 그리고
`--host 0.0.0.0`, 사용자 지정 토큰, iPhone의 Tailscale 주소로 설정한 `--phone-udp`로
시작한 서버를 쓴다.

기준 경로 전체를 점검하려면 `serve --once --phone-udp ...`로 전용 서버를 시작하고,
`TEST_RUNNER_ARGOS_FULL_ROUTE_TEST=1`을 추가한 뒤
`ArgosUITests/SimulationUITests/testFullReferenceBikeRouteRemainsVisibleAfterRelaunch`를
선택한다.
이 테스트는 재생을 다시 시작하고, HTTP 폰 fix로 18 km/h에서 경로 전체를 기록하고,
주행을 마치고, 궤적을 화면에 맞춘 뒤 앱을 다시 실행해도 남는지 확인한다. 약 5분이
걸린다. 테스트는 격리된 시뮬레이션 주행만 지운다.

실제 주행은 여전히 받아들인 iPhone GPS fix를 표시한다. 시뮬레이터는 주행을
업로드하거나, OSRM을 호출하거나, 목적지 계획이나 턴 안내를 추가하지 않는다.
