# STM32 운영

**한국어** · [English](STM32.en.md)

STM32 작업에는 이 안내를 쓴다. 현재 쓰는 펌웨어는
[devices/stm32-display/](../../devices/stm32-display/README.md)에 있고, 그 Mac 피드는
[reverse-geocoding 서비스](../../server/reverse-geocoding/README.md)다.

## 시작, 중지, 상태

다음 명령은 Mac 서버에서 실행한다.

```sh
stm32ctl start          # Resume the STM32 feed and enable startup at login
stm32ctl stop           # Pause the feed and disable startup at login
stm32ctl status         # Inspect the service and GPS API health
stm32ctl status --json  # The same status as JSON
```

실행 파일은 [devices/stm32-display/tools/stm32ctl](../../devices/stm32-display/tools/stm32ctl)이다.
Python 3 표준 라이브러리와 기존 macOS LaunchAgent
`com.argos.reverse-geocoding`을 쓰며, 새 서버나 펌웨어를 설치하지 않는다.
이 Mac에서는 `~/.local/bin/stm32ctl`이 이 실행 파일로 링크되어 있다.
Argos 워크스페이스에서는 전체 상대 경로 명령도 동작한다.

```sh
./devices/stm32-display/tools/stm32ctl status
```

`start`나 `stop`을 여러 번 호출해도 안전하다. `start`는 피드의 health
엔드포인트를 기다리며, 이미 실행 중인 서비스는 그대로 둔다. `stop`은 피드를
내리고, `start`를 다시 쓸 때까지 로그인/재부팅 뒤에도 비활성 상태로 유지한다.
이 명령은 Mac 피드를 제어하며, STM32 펌웨어의 폴링 스위치를 제어하지 않는다.
중지된 동안에도 보드는 연결을 계속 재시도할 수 있고, 캐시된 데이터를
`OFFLINE`으로 표시한다. 보드 자체의 온도/조도 표시는 계속되지만, 측정값은
피드가 실행 중일 때만 저장된다.
GPS 수집, PostgreSQL, 공용 GPS API는 계속 실행된다.

`status`는 위치 조회나 NAVER 호출 없이 health만 확인한다. 서비스가 실행 중이고
정상이어도 보드가 연결되었거나 어느 라이더든 유효한 GPS fix를 가졌다는 증거가
되지 않는다. 종료 코드 0은 명령이 성공했다는 뜻이고(중지 상태 포함), 1은 작업이
실패했거나 로드된 피드/업스트림이 비정상이라는 뜻이며, 잘못된 인수는 2를 쓴다.
JSON에는 `state`, `enabled`, `loaded`, `pid`, `endpoint`, `service_healthy`,
`gps_api_healthy`가 들어 있다.

## 실내 센서 측정값

보드는 5초마다 DHT11과 CDS 조도 센서를 읽고, 최신 값을 위치 폴링마다 붙인다
(`&t10=…&rh=…&light=…`. `t10`은 섭씨 0.1도 단위이고, `light`는 0(어두움)부터
100(밝음)까지이며 lux가 아니다). 30초보다 오래된 측정값은 보내지 않는다. Mac 피드는
삽입 전용 `argos_environment_writer` 로그인
(`~/.config/argos/reverse-geocoding/db.env`)으로 각 값을 PostgreSQL
`argos.app.environment`에 저장한다. 저장 실패는 로그에 남기며 GPS 응답을 막지
않는다. 로그인한 iOS 라이더는 Mac API의 `GET /v1/environment/latest`에서 최신
행을 읽는다("아르고스 오늘 날씨"). 이 값은 보드가 있는 실내의 측정값이며, 바깥
날씨가 아니다.

```text
DHT11 + CDS → STM32 → ESP-01 poll → reverse-geocoding API (8768)
    → app.environment → Mac API /v1/environment/latest → iOS
```

2026-10-12 검증: 플래시한 뒤 행이 약 5~10초마다 들어왔고(예: 31.4 °C, 41 %,
light 72), 배포된 API 컨테이너가 최신 행을 반환했다. iOS 음성 명령은 처음부터
끝까지 시험하지 않았다.

## GPS 업데이트가 화면에 닿는 시점

```text
Rider 1 / Rider 2 GPS → Mac PostgreSQL
    → GPS read API (127.0.0.1:8767)
    → reverse-geocoding API (172.30.1.55:8768) ↔ NAVER
    → ESP-01 Wi-Fi → STM32 nanopb decoder → TFT
```

피드는 Mac 브로커에도 `stm32-subscriber`로 구독한다(`argos.*.phone.gps`).
Mac API는 각 라이더의 최신 iPhone fix를 저장할 때 그곳에 알린다. 피드는 라이더마다
그 fix와 저장된 지점 중 더 새로운 쪽으로 응답한다. fix는 메모리에만 두므로, 재시작
뒤에는 다음 업로드까지 저장된 지점을 보여 준다. `/health`는 `phone_subscriber`를
`connected`, `disconnected`, `disabled`(자격 증명 파일
`~/.config/argos/jetstream/stm32-subscriber.json`이 없음) 중 하나로 보고한다.
보드는 여전히 폴링하며 펌웨어 변경이 필요 없다.

```text
iPhone → Mac API (POST /v1/session/points) → PostgreSQL
                    └→ broker argos.riderN.phone.gps → reverse-geocoding API (stm32-subscriber)
```

보드는 두 사용자를 하나의 Protobuf 응답으로 요청한다.
`GET /v1/locations/latest?format=protobuf`이며, 보통 **10초**마다 요청한다.
연결에 성공하면 곧바로 요청한다. 두 라이더가 모두 fix를 보낼 때까지 **기다리지
않으며**, GPS 도착으로 시작되는 푸시도 없다. 사용자마다 자기의 최신 저장 측정값과
신선도 상태를 받는다. 한 사용자의 fix가 없어도 다른 사용자의 위치는 표시된다.

지점이 PostgreSQL에 커밋되면 보드는 다음 폴링이 성공할 때 그것을 받는다. 보통 약
10초에 API/주소 조회 시간을 더한 시간 안이다. 네트워크 장애, 재시도, 업스트림
실패로 더 늦어질 수 있다. 실시간 NATS 피드에 도착한 것만으로는 부족하다. 이
펌웨어는 데이터베이스 기반의 최신 GPS 엔드포인트를 읽는다.

TFT는 5초마다 주소 화면과 GPS/속도 화면을 번갈아 보여 준다. 상태:

| 상태 | 의미 |
| --- | --- |
| `LIVE` | 10초 미만인 유효한 GPS fix |
| `STALE` | 10초 이상 지났거나, 시간을 알 수 없거나, 미래 시간인 유효한 fix |
| `NO DATA` | 그 사용자의 저장된 측정값이 없음 |
| `NO FIX` | 측정값은 있지만 쓸 수 있는 GPS fix가 없음 |
| `OFFLINE` | 연결이 끊겼거나 25초 동안 성공한 응답이 없음 |

NAVER 주소 실패는 GPS 가용성과 별개로 보고한다.

## 서비스와 하드웨어 참고

- Mac과 STM32는 서로 닿을 수 있는 같은 LAN에 있어야 한다. Mac을 깨어 있게 두고
  Docker/GPS API를 실행 상태로 유지한다. 현재 Mac 리스너는 `172.30.1.55:8768`이다.
  `stm32ctl`은 설치된 LaunchAgent 설정에서 주소를 읽는다.
  Mac의 주소는 라우터에 예약되어 있지 않다. 2026-10-12에 `172.30.1.50`에서
  `.55`로 바뀌어 피드가 16시간 동안 멈췄다. 이런 변경이 생기면 새 `--bind`로
  설치 프로그램을 다시 실행한 뒤, 펌웨어를 다시 빌드하고 플래시한다.
- 서비스 정의: `~/Library/LaunchAgents/com.argos.reverse-geocoding.plist`.
- 배포된 Python 코드: `~/.local/share/argos/reverse-geocoding-service/`.
  런타임 동작을 진단할 때는 이 배포본을 확인한다. 워크스페이스만 고쳐서는 API가
  배포되지 않는다.
- 운영 로그: `~/.config/argos/reverse-geocoding/server.log`.
- 보드: NUCLEO-F411RE, ST-Link `066DFF3134584B3043124726`.
  콘솔은 115200 baud의 `/dev/cu.usbmodem21302`이며, 그 `status` 명령이
  Wi-Fi/서버 상태를 보고한다. USB를 다시 연결하면 장치 경로가 바뀔 수 있다.
- ESP-01은 38400 baud로 USART6 PC6/PC7을 쓴다. 배선, 핀 배정, UART 연결을
  바꾸기 전에 [GPIO.md](GPIO.md)를 읽는다.
- 빌드/플래시 안내: [devices/stm32-display/ARGOS.md](../../devices/stm32-display/ARGOS.md).
  일상적인 시작/중지에는 재플래시나 리셋이 필요 없다.
- Wi-Fi/장치 헤더: `~/.config/argos/stm32/argos_private.h`와 같은 디렉터리의
  `argos_reverse_private.h`. NAVER/서버 키는 `~/.config/argos/reverse-geocoding/`
  아래에 둔다. 그 내용을 출력하거나 커밋하지 않는다.
- 포트 8769의 예전 TCP 브리지는 폐기되었다. `devices/stm32-display/bridge/`와
  `server/stm32-bridge/`는 휴면 상태의 브리지 LaunchAgent와 함께
  2026-10-11에 백업 후 제거되었다. 위의 HTTP/Protobuf 경로를 쓴다.
- 더 쓰지 않는 `stm32_iot/` 워크스페이스도 2026-10-11에 백업 후 제거되었다. 두
  정리 작업의 복구 기록은 아래에 있다.

서비스가 없으면
[서비스 설치 안내](../../server/reverse-geocoding/README.md#mac-서비스-설치--업데이트)를
따른다. 서비스 설치/배포와 장치 설정 프로비저닝은 위의 일상적인 CLI 명령과 별개다.

## 기록

검증 기록, 설치된 펌웨어 메모, 폐기된 TCP 브리지의 보관 위치:
[docs/records/history/STM32-records-20261011.md](../records/history/STM32-records-20261011.md).
