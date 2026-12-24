# 장치와 최신 데이터 텔레메트리

**한국어** · [English](TELEMETRY.en.md)

선택한 Pi가 GPS, UWB, LoRa, Rear Radar를 제공한다. 센서마다 서로 독립된 필드가
두 개 있으며, 색뿐 아니라 텍스트와 아이콘으로도 표시한다. 일반 운용에서는 절대
합성 측정값으로 대체하지 않는다.

| 센서 | 장치 근거 | 최신 데이터 |
| --- | --- | --- |
| GPS | `receiver_reporting`, fix 또는 사용 중인 위성(`Receiver detected`) | 유효한 fix 또는 위성 대기 중. 가능하면 위성 수 |
| UWB | 최근 15초 안에 받은 거리값(`USB connected`) | 마지막으로 측정한 상대방과의 거리 |
| LoRa | 라이더 2(수신 측): 상대방의 새 패킷. 라이더 1(송신 측): 무선기가 받아들인 새 송신(`Responding`) | 라이더 2: 새것일 때 `Peer connected`, 아니면 마지막 패킷 수신. 라이더 1: 새것일 때 `Sending position`, 아니면 `Position sent` |
| Rear Radar | BLE 연결과 레이더 존재 | 0을 포함한 유효 목표물 수 |

no-fix GPS 보고만으로는 수신기의 존재를 증명하지 **못한다**. UWB 거리값은 어댑터를
15초 동안 보여 주지만, 실시간 거리 측정으로는 8초 동안만 인정된다. 모든 최신성
근거에는 만료가 있다.

녹색은 감지됨/연결됨/응답 중 또는 실시간 데이터를 뜻한다. 호박색은 대기 중이거나
오래된 상태, 빨간색은 감지된 연결 끊김, 회색은 알 수 없음/사용 불가를 뜻한다.
화면에는 상대적인 경과 시간과 폰의 현지 시간대 기준 절대 타임스탬프가 함께 나온다.
모든 센서는 Pi 시계 기준의 `received_at_ms`를 쓴다. 경과 시간은 가장 새 데이터그램을
보낼 때의 Pi 측 경과 시간에 그 데이터그램이 도착한 뒤 지난 시간을 더한 값이므로,
Pi 시계와 폰 시계를 절대 섞지 않는다.
GPS 데이터는 3초, UWB는 8초, LoRa는 15초, 레이더는 2초 후 만료된다.

검증된 마지막 측정값은 데이터가 끊기거나 탭 전환·백그라운드로 멈춘 동안에도
오래됨/사용 불가로 표시된 채 계속 보인다. 이 값은 이 화면 모델의 메모리에만 있으며,
Pi나 자격 증명이 바뀌거나 스트림이 재시작하거나 Pi 시계가 1초 넘게 뒤로 가거나 모델이 해제되면 지워진다. 형식이 잘못되었거나 빠진 센서가
있어도 나머지 센서를 가리지 않는다. 없거나, 미래 시각이거나, 유효하지 않거나,
다른 상대방의 측정값은 실시간 측정값이 될 수 없다.

## 입력은 하나: Pi의 UDP 피드

화면은 `argos-sensor-stream`이 포트 8770으로 폰에 보내는 데이터그램만으로
채워진다(상위 작업 공간의 `devices/pi/docs/STREAM.md`, "Phone feed (UDP)" 참고).
앱은 듣기만 하며, 이 화면을 위해 Pi API 경로를 호출하지 않는다. `PiFeed`는 각 Pi에
대해 종류별 최신 데이터그램을 보관하고, `TelemetryModel`은 본문 필드를 직접 읽는다.

| 종류 | 사용하는 필드 |
| --- | --- |
| `gps` | `fix_valid`, `received_at_ms`, `latitude`, `longitude`, `satellites_used`, `receiver_reporting` |
| `uwb` | `received_at_ms`, `distance_m`, `peer_address` (pi0805에서는 `AA02`, pi2305에서는 `AA01`) |
| `radar` | `status`, `connected`, `stale`, `radar_present`, `received_at_ms`, `age_seconds`, `target_count`, `targets` |
| `lora` | `connected`, `received_at_ms`, `transmitted_at_ms` |

주행 지도의 보조 Pi 위치(`PiFeedState.position`)도 같은 `gps` 본문을 읽는다.
`fix_valid`, `received_at_ms`, `latitude`, `longitude`, `speed_kmh`이다. 본문의 다른
필드(`event_id`, `rider_id`, `device`, `session`, `sequence`, `synthetic`, `ts_ms`,
`course_deg`, `altitude_m`, `fix_quality`, `hdop`)는 앱이 읽지 않으며, 알 수 없는
필드는 무시한다.
2026-10-12에 Pi는 `gps` 본문에서 `schema_version`, `type`, `source`, `row_id`,
`inferred`, `recorded_at_ms`를 더 이상 보내지 않게 되었다. 앱은 이 필드를 읽은 적이
없으므로, 그 날짜 이전과 이후의 빌드 모두 두 본문을 똑같이 읽는다
(`PiFeedTests.testOldAndNewPiGPSDatagramsDecodeToTheSameReading`, 두 Pi 인코더에서
캡처한 데이터그램 사용).

LoRa 링크는 단방향이며 수신 확인이 없다. 라이더 1의 Pi는 송신만 하고 라이더 2의
Pi는 수신만 한다. 라이더 2에서는 상대방의 새 패킷이 링크의 증거이고, 라이더 1에서는
무선기가 마지막으로 받아들인 송신인 `transmitted_at_ms`가 증거다. 데이터그램이
6초 동안 하나도 없으면 Pi는 사용 불가로, 모든 장치는 알 수 없음으로 표시된다.
오래된 레이더 프레임에는 `radar_present`가 없으므로 장치는
`BLE connected · awaiting radar`로 표시된다.

화면은 보이고 포그라운드일 때 피드를 초당 두 번 읽는다. 팀 공유 가능 여부나
Navigation 레이더 표시 여부와는 독립적이다.

로컬 시뮬레이터(`argos-sensor-sim serve --phone-udp 127.0.0.1:8770`)는 pi0805로서
같은 데이터그램을 보내므로, 시뮬레이션과 실제 텔레메트리가 같은 코드를 거친다.
[SIMULATION.md](SIMULATION.md)를 본다.

이 화면이 2026-10-12까지 쓰던 Pi API의 `GET /v1/telemetry`와 `GET /v1/lora`
경로는 `gps-api`와 두 Pi에서 모두 제거되었다.

## 웹 대시보드

계정별로 센서 공유를 켠 경우에만 등록된 Pi의 UDP 송신자를 확인한 뒤 웹에 전송한다.
거리와 목표물 수, 링크 상태만 공유하고 원시 프레임이나 개별 목표물 정보는 전송하지 않는다.

## 검증

- Swift 단위 테스트(`TelemetryTests`, `PiFeedTests`)는 독립적인 장치/데이터 상태,
  두 Pi, no-fix 보고, 목표물 0개 레이더, 오래된 레이더와 연결 끊긴 레이더,
  타임스탬프 경과, 조용한 피드, 끊김 동안의 유지, 형식이 잘못되었거나 빠진 센서,
  유효하지 않거나 미래인 타임스탬프, 잘못된 UWB 상대방, LoRa 상대방의 무응답을
  다룬다. 레이아웃 테스트는 다른 앱 레이아웃과 함께 스크롤 화면을 iPhone SE에서
  렌더링한다.
- `SimulationIntegrationTests.testTelemetryFollowsTheUDPFeedAndRetainsDatedReadingsWhileStopped`는
  iOS Simulator에서 실제 리스너를 `argos-sensor-sim serve`에 대해 돌린다.
  정상, GPS 손실, LoRa 손실, 오래된 레이더, 장애, 복구, 정지를 거친다.
- `tools/sensor-sim`의 `make test`는 시뮬레이션 데이터그램을 다룬다.
- 실제 기기에서의 UI 상호작용 검증은 아직 확인되지 않았다.

![명시적으로 합성 데이터를 쓴 iPhone SE의 스크롤 가능한 장치 및 최신 데이터 행](screenshots/telemetry-four-sensors-se.png)
