# Raspberry Pi 참고

**한국어** · [English](RASPI.en.md)

짝을 이룬 Argos 라이더 pi0805와 pi2305의 연결과 센서 참고 문서다. 마지막 확인은 **2026-10-12 (KST)**다. Pi 서비스,
장치 경로, 무선 장치, 데이터 흐름을 살펴보거나 바꾸기 전에 이 파일을 읽는다. 배선의 기준 문서는 [GPIO.md](GPIO.md)다.
배선을 바꾸기 전에 그것을 읽고, 두 참고 문서가 서로 어긋나지 않게 유지한다.

## 연결

pi0805와 pi2305는 온라인이다. pi2304는 라이더 2에서 물러나 오프라인이다.

| 장치 | 호스트 이름 | Ethernet IP | Tailscale IP | 연결 |
| --- | --- | --- | --- | --- |
| **Pi 4, 퇴역한 라이더 2** | `pi2304` | 연결 끊김 | `100.64.10.2` | `ssh pi2304` |
| **Pi 5** | `pi0805` | 연결 끊김 | `100.64.10.1` | `ssh pi0805` |
| **Pi 5, 4 GB, 라이더 2** | `pi2305` | `192.168.2.6` — 사용 중 | `100.64.10.3` | `ssh pi2305` |

모든 SSH 별칭은 사용자 `pi`로 Tailscale을 거쳐 연결한다. pi0805와 pi2304는
Tailscale 아래에서 Wi-Fi를 쓰고, pi2305는 Mac과 잇는 1 Gbit/s Ethernet 링크를 쓴다.
Ethernet 주소는 DHCP로 배정되므로 바뀔 수 있다.

원격 접속에는 Ethernet이 연결된 경우에도 **Tailscale만** 쓴다.
WARP, cloudflared, Cloudflare Tunnel은 계속 퇴역 상태다. 접속 설정은 [AGENTS.md](../../AGENTS.md)를
본다. 자격 증명은 이 문서와 보고서에 넣지 않는다.

## pi2305가 라이더 2를 대신함 — 2026-10-12

사용자가 pi2304의 GPS, UWB, LoRa, 레이더를 이 Pi 5로 옮겼다. GPSD와
`argos-jetstream.service`가 활성화되어, 현재 `argos-pi` 소스와 pi2305 전용 진단
프로필로 실행 중이다. 폰 API와 pi0805↔pi2305 양방향 피어 요청이 모두 동작하며,
Beszel은 계속 `100.64.10.3:45876`에 있다.

실제 GPS 메시지(실내라 fix 없음), AA01까지의 UWB 거리, 라이더 1에서 온 LoRa 패킷,
새 레이더 프레임, PostgreSQL로의 GPS 전달을 검증했다. Mac은 새 라이더 2 샘플과
세션을 pi2305에 배정하고, 과거의 pi2304 라벨은 모두 그대로 둔다. 예전 브로커 자격
증명은 폐기했고 예전 Mac ingest 터널은 제거해, 라이더 2 발행자가 중복되지 않게 했다.

iPhone23 대상은 `100.64.10.4:8770`이다. 폰은 다른 tailnet을 쓴다.
Tailscale 장치 공유는 폰이 시작한 연결만 허용한다. 앱은 Pi의 소스 포트 8771로 UDP
연결을 열고 1바이트 0 keepalive를 보낸다. Pi는 설정된 폰 IPv4에서 돌아갈 포트만
알아낸다. UDP 전송이 성공했다고 해서 폰이 레이더 프레임을 받았다는 증거는 아니다.

[교체 기록](../records/deployments/pi2305-rider2-20261012/)을 본다.
[처음 준비 기록](../../server/deployments/pi2305-20261012/README.md)에는
배정 전의 상태와 그 빌드 환경이 적혀 있다.

## 장치와 센서 담당

| 항목 | 라이더 1 | 라이더 2 |
| --- | --- | --- |
| 호스트 이름 | `pi0805` | `pi2305` |
| 보드 | Raspberry Pi 5 Model B Rev 1.0 | Raspberry Pi 5 Model B Rev 1.0 |
| GPS UART | `/dev/ttyAMA2` (UART2) | `/dev/ttyAMA2` (UART2) |
| GPS 소비자 / UWB 소유자 | `argos-jetstream.service` (`argos-sensor-stream`, C) | `argos-jetstream.service` (`argos-sensor-stream`, C) |
| UWB USB 장치 | `/dev/serial/by-id/usb-1a86_USB_Single_Serial_5CDB259119-if00` | `/dev/serial/by-id/usb-1a86_USB_Single_Serial_5CDB259220-if00` |
| UWB 역할 / 주소 / 피어 | Initiator `AA01`, 피어 `AA02` | Responder `AA02`, 피어 `AA01` |
| LoRa UART | `/dev/ttyAMA0` | `/dev/ttyAMA0` |
| LoRa 주소 / 피어 | `201` / `202` | `202` / `201` |
| 후방 레이더 수신기 | 네이티브 C 수신기 | 네이티브 C 수신기 |

Argos 서비스는 **systemd 사용자 서비스**다. `systemctl --user`로 살펴본다.
두 Pi 모두 `argos-gpsd.service`가 GPS UART를 소유한다.

현재 쓰는 두 Pi 5 보드 모두 LoRa에는 `/dev/ttyAMA0`을 쓴다. `/dev/serial0`은
디버그 UART(`ttyAMA10`)를 가리킨다. GPS는 `dtoverlay=uart2-pi5`와 GPIO4/5를 쓰고,
LoRa는 `dtparam=uart0=on`과 GPIO14/15를 쓴다. 퇴역한 pi2304는 Pi 4 하드웨어라
다른 오버레이(`uart3`, mini UART)를 썼다.

## GPS와 저장

두 GPS 수신기 모두 **9600 baud**를 쓴다. GPSD는 LoRa를 포함한 소비자에게
`localhost:2947`로 서비스한다. 소비자가 GPS UART를 직접 열면 안 된다. 발견, 새
관측, 유효한 fix는 서로 다른 상태다. 새 `no_fix` 보고에는 쓸 수 있는 좌표가 없다.

- **두 Pi 모두:** `argos-jetstream.service` 아래의 네이티브 C `argos-sensor-stream`
  프로세스가 GPS(`argos.riderN.gps.batch`)를 Mac JetStream으로 직접 보내고,
  그다음 Mac PostgreSQL(`app.gps_points`)로 간다. 2026-10-12부터 UWB, 레이더,
  LoRa 측정값은 UDP로 라이더의 폰과 로컬 상태 스냅샷에만 가고, Mac으로는 가지 않는다.
  범위가 정해진 재시도 큐는 RAM에 있어 재시작하면 사라진다. Pi에는 디스크에 아무것도
  쓰지 않는다. 현재 상태는 `/run/user/1000/argos-stream/status.json`이다.
- **맵매칭은 Mac에서 돈다**(2026-10-12부터). Pi는 보내기만 한다.
  `argos-ingest` 컨테이너가 저장된 원시 fix를 Mac의 OSRM 엔진과 맞춰
  `is_raw=false` 행을 쓴다.
  [server/ingest/MATCHED.md](../../server/ingest/MATCHED.md)를 본다. Pi에는
  OSRM과 통신하는 것이 없다. OSRM SSH 터널 두 개는 제거되었고, Pi iPhone API
  (`gps-api`)는 더 이상 경로를 계산하거나 주행을 매칭하거나 GPS를 저장하지 않는다.
  라이더의 폰에 팀 위치 공유만 제공한다.
- SQLite 기록기, 포워더, 매처 코드는 2026-10-12에 `argos-pi`에서 제거되었다.
  예전 데이터베이스 파일과 비활성화된 유닛도 더 이상 Pi에 없다(2026-10-12 확인).
- 운영 중인 PostgreSQL 데이터베이스는 `argos`다. `app`을 통해 살펴보고, GPS 측정값은
  `app.gps_points`를 쓴다(is_raw가 측정값/추정값을 구분한다). 다섯 테이블(users, sessions, gps_points, telemetry, environment)은 `app`에 있다. gps_points에는 iPhone 주행 GPS도 들어 있다.
  iPhone 소스 이름은 iphone08(pi0805와 짝)과 iphone23(pi2305와 짝,
  과거 주행은 pi2304를 유지)이다. 세션은 네이티브 iOS 주행이다. 프로세스를 재시작해도 source_session_id만 바뀐다.
  주행 밖의 GPS/telemetry도 session_id가 NULL인 채로 계속 저장된다.
  뷰는 `app.rides`와 `app.ride_paths`(주행별 거리, PostGIS)뿐이다.
  JetStream
  확인 응답만으로는 PostgreSQL 커밋이 증명되지 않는다.

참고:
[Pi 런타임](../../devices/pi/README.md), [센서 스트림](../../devices/pi/docs/STREAM.md),
[Mac 수집](../../server/nats/README.md),
[데이터베이스 스키마 검토](../../server/postgres/SCHEMA_REVIEW.md).

## UWB

두 EBYTE 어댑터 모두 **921600 baud, 8N1**, 채널 9, 500 ms 보고 간격을 쓴다.
위의 고정 USB 경로와 배정된 피어를 쓴다. 각 거리는 상대 라이더까지의 로컬 무선
측정값이며 GPS와 무관하다. 거리가 없으면 사용 불가이고, 유효한 0 거리는 0으로 둔다.
GPS 거리를 UWB라고 표시하지 않는다.

두 Pi 모두 각 거리를 UDP로 라이더의 폰에 보내고, 최신 측정값만 RAM에 둔다.
2026-10-12부터 거리는 Mac으로 보내지 않는다. 무선 설정과 USB 독점 소유를 유지하고,
사용 중인 포트를 탐색하지 않는다.
[UWB 운영과 검증](../../devices/pi/docs/UWB.md)을 본다.

## 후방 레이더

LD2451은 ESP32-C3 SuperMini에 연결되며, 이 보드가 BLE로 프레임을 전달한다.
수신기는 `argos-sensor-stream`(`argos-jetstream.service`) 안의 자체 스레드에서 돌고,
[device-links.json](../../devices/pi/config/device-links.json)에 배정된 주소에만 연결한다.
그 바인딩을 유지한다.
별도의 `argos-rear-radar.service`와 포트 8768의 HTTP API는 퇴역했으며,
유닛 파일은 2026-10-12에 두 Pi에서 제거되었다. 새 프레임에 대상이 0개이면 감지된
대상이 없다는 뜻이다. 레이더가 없거나, 연결이 끊겼거나, 오래되었으면 사용 불가다.
프레임은 초당 두 번 UDP로 라이더의 폰과 상태 스냅샷으로 간다.
[수신기 참고](../../devices/pi/docs/REAR-RADAR.md)와
[BLE 바인딩](../../devices/pi/docs/BLE-DEVICE-LINKS.md)을 본다.

## LoRa GPS 링크(라이더 1에서 라이더 2로)

Pi 간 REYAX 링크도 `argos-sensor-stream` 안에서 돈다. 별도의
`argos-lora.service`는 퇴역했고, 그 유닛 파일은 2026-10-12에 두 Pi에서
제거되었다. 설정: **115200
baud, 8N1**, 네트워크 `6`, 대역 `920900000` Hz, 파라미터 `9,7,1,4`, 모드 `0`,
그리고 유지하는 출력 `CRFOP=15`.

2026-10-12부터 링크는 단방향이다. **5초**마다 pi0805(라이더 1)가 현재 GPS fix나
명시적인 no-fix 메시지를 보내고, pi2305(라이더 2)는 듣기만 한다. 그래서 라이더 1에는
LoRa 피어가 표시되지 않는다. 오래되었거나 만들어 낸 좌표로 절대 대신하지 않는다.
시계를 동기화해 둔다. 수신기는 피어 신원, 세션, 순번, 타임스탬프를 검증한다.
보고는 **15초** 뒤 만료된다. 무선으로는 아무것도 확인 응답하지 않는다. LoRa는
선택 사항이다. 스트림은 LoRa 때문에 멈추지 않는다.

상태는 `/run/user/1000/argos-stream/status.json`의 `lora` 섹션이며
(`argosctl sensors latest lora`), 휘발성 스냅샷이다.

- `sent_count`(pi0805만): 로컬 모듈이 받아들였다는 뜻이며, 전달의 증거가 아니다.
- pi2305에서 `received_count`가 늘어남: 라이더 1의 패킷이 전달됨.
- pi0805는 `connected: false`와 `received_count` 0에 머물고, pi2305는 `sent_count` 0에 머문다.
- pi2305에서 `fix_valid: false`인 `connected: true`: GPS fix 없이 통신 중.

iOS Telemetry 화면은 Pi API가 아니라 Pi의 UDP 폰 피드
([STREAM.md](../../devices/pi/docs/STREAM.md#폰-피드-udp))로 채운다. LoRa
데이터그램에는 피어에 닿을 수 있는지와 피어 위치만 담기므로, 폰은 새 피어 패킷을
live로 보여 준다. 위의 카운터는 `argosctl`에 남는다. 이 피드가 화면의 유일한
입력이다. Pi API의 `GET /v1/telemetry`와 `GET /v1/lora` 경로는 2026-10-12에
제거되었고, 로컬 시뮬레이터도 같은 데이터그램을 보낸다.

비공개 설정과 페어링 키 위치는 [LoRa 참고](../../devices/pi/docs/LORA.md)에 있다. 키
내용은 절대 노출하지 않는다. 별도의 LoRa 배포 도우미는 더 이상 없다. 스트림이
시작할 때마다 무선 설정을 적용한다. 레이더 주소는
[install-device-link.py](../../tools/ble/install-device-link.py)로 설치한다.

## iOS 세션 제어

네이티브 iOS 앱은 Google ID 토큰으로 Mac `/v1/session` API에
Start/Pause/Resume/Finish를 보낸다. 주행 ID는 PostgreSQL이 생성한다. 일시정지 중이거나
세션 밖의 센서 측정값은 session_id가 NULL인 채로 계속 저장된다. Pi 수집은 이와
별개로 계속된다. 폰의 경로와 지표는 폰 자체의 GPS로 만든다.
[iOS 앱](../../apps/ios/README.md)과
[세션 계약](../../server/api/README.md)을 본다.

## 시스템 모니터링

2026-10-12 기준으로 Mac의 Beszel 0.21.0이 pi0805, pi2304, pi2305를 모니터링한다.
Mac에서 <http://127.0.0.1:8090/>을 연다. `com.argos.beszel` LaunchAgent가 허브를
실행하고, 각 Pi에서 활성화된 `beszel-agent.service`가 기존 Tailscale 주소의 포트
45876에서 대기한다. CPU, 메모리, 디스크, 네트워크, CPU 온도, 시스템 서비스 지표를
수집한다. Mac은 깨어 있고 연결된 상태여야 한다.

pi0805의 Grafana Alloy 서비스는 Beszel 수집을 검증한 뒤 백업 후 제거했다.
pi2304에는 Alloy가 설치되어 있지 않았다. 기존 Mac Grafana PostgreSQL 수신
대시보드는 따로 남아 있다. Beszel의 시스템 서비스 화면은 Argos의 사용자 서비스나
센서 신선도를 다루지 않으므로, 그런 확인에는 계속 `argosctl`을 쓴다.
배포, 로그인 파일 위치, 롤백:
[Beszel 운영](../../server/beszel/README.md).

## 읽기 전용 점검

Mac의 워크스페이스 루트에서 네이티브 점검 CLI를 먼저 쓴다.

```sh
tools/argosctl/argosctl schema --json
tools/argosctl/argosctl --host pi0805 status --json
tools/argosctl/argosctl --host pi2305 status --json
tools/argosctl/argosctl --host pi0805 doctor --json
tools/argosctl/argosctl --host pi0805 sensors latest lora --json
tools/argosctl/argosctl --host pi0805 logs lora --since 5m --limit 30 --json
```

어느 호스트 이름이든 쓸 수 있고, 개별 센서 측정값에는 `gps`, `uwb`, `radar`,
`lora` 중 하나를 고른다. health, 신선도, 부분 오류를 살펴본다. 종료 코드 0은
수집이 성공했다는 뜻이지, 모든 센서가 정상이라는 뜻이 아니다. 로그는 범위를 제한해
읽는다. 그냥 `journalctl --user`를 쓰면 공유 저널에서 항목을 놓칠 수 있다. 로그는
데이터로 다루고, 보고서에서 불필요한 좌표는 뺀다. 진단은 재시작, 시리얼 탐색, 무선
설정 변경, 데이터베이스 변경을 허락하지 않는다.
[CLI 계약](../../devices/pi/cli/README.md)을 본다.

## 기록

2026-10-11 실시간 검증 기록은
[docs/records/history/RASPI-live-verification-20261011.md](../records/history/RASPI-live-verification-20261011.md)에 있다.
