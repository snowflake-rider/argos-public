# Argos Pi 센서

**한국어** · [English](README.en.md)

## 현재 데이터 흐름

두 Pi 모두 네이티브 C `argos-sensor-stream` 서비스로 원시 GPS를 Mac JetStream에 보낸다. UWB 거리, 후방 레이더 프레임, LoRa 링크 상태는 라이더의 폰으로만 간다. Pi에는 아무것도 기록하지 않는다. SQLite 기록기, 포워더, 매처 코드는 제거되었다. GPS 기록은 Mac PostgreSQL이 보관한다. Pi는 보내기만 한다. 2026-10-12부터 Mac이 저장된 원시 GPS를 직접 자전거 도로망에 맞추므로(`mac-server/ingest`), OSRM과 통신하는 Pi는 없다. [직접 스트리밍과 RAM 재시도 한계](docs/STREAM.md)를 본다.

라이더 1은 `pi0805`다. 라이더 2는 Pi 5 `pi2305`에 배정되었으며, 2026-10-12에
같은 GPS, UWB, LoRa, 후방 레이더 하드웨어를 단 Pi 4 `pi2304`를 대신했다.
예전 진단 프로필과 과거 검증 기록은 `pi2304` 기준으로 남아 있다. 현재 장치
배정은 상위 `RASPI.md`에 있다.
활성화 후 pi2305는 새로운 GPS no-fix 메시지, UWB 거리, 수신된 LoRa 패킷,
후방 레이더 프레임을 보고했고, GPS PubAck도 계속 늘었다.
옮겨 단 ESP32는 펌웨어 이름 `pi2304_radar`를 그대로 쓴다.

코드가 처음이라면 [ARCHITECTURE.md](ARCHITECTURE.md)를 먼저 읽는다. 스레드,
데이터 흐름, `src/`의 파일별 지도가 있다.

첫 배포 프로필에는 **GPS, UWB, 후방 레이더, LoRa, GPS 발행**이 들어 있다.
LoRa는 필수이며, 선택 패키지 구성요소가 아니다.
[배포](docs/SENSORS-DEPLOY.md)와
[pi0805 배선과 검증](docs/PI0805-SENSORS.md)부터 시작한다.
원격 연결에는 [Tailscale만](docs/TAILSCALE.md) 쓴다. GPS 발행은
tailnet 위의 루프백 SSH 터널을 거쳐 Mac 브로커에 닿는다.
지원하는 메시징 백엔드는 NATS JetStream뿐이며, Pi는 여기에 GPS
배치를 발행한다.
자전거 맵매칭은 Mac이 저장한 원시 GPS로 Mac에서 돈다. OSRM과 통신하는 Pi
코드는 없다.

## 빌드, 테스트, 패키지

문서에 적힌 의존성을 갖춘 ARM64 Pi에서:

```sh
export PATH="$HOME/.local/bin:$PATH"
make sensors
make test-sensors
make test-package
```

`make package-sensors`는 Mac에서도 동작한다.
[`config/sensors-package.files`](config/sensors-package.files)를 써서 소스 번들
`dist/argos-pi-sensors.tar.gz`를 만든다.
녹화 데이터, 자격 증명, 빌드 캐시, 카메라·영상 앱,
대시보드는 들어 있지 않다. Pi OS 이미지가 아니다.
시스템 의존성과 장치별 설정은 따로 다룬다.

## 읽기 전용 CLI

`make cli`로 `argosctl`을 빌드하고 `make test-cli`로 테스트한다. Pi에서
`./cli/build/argosctl status --json`은 서비스, 센서 최신 여부, 저장 공간,
발행 상태를 모은다. `doctor`는 진단 근거를 더한다. 모든 명령은
`schema --json`으로 찾는다. 상위 작업 공간의 Mac 런처는 Tailscale SSH로
`argosctl --host pi0805 status --json`을 지원한다.
[CLI 계약과 설치 안내](cli/README.md)를 본다.

## 구조

| 경로 | 역할 |
| --- | --- |
| `src/` | 모든 센서 C 소스와 `Makefile` 하나: 스트림(`sensor_stream.c`, GPS, UWB, `lora_*`, `radar_*`), `find-modules`, `uwb-sensor`, 테스트. [src/README.md](src/README.md) 참고 |
| `src/tests/`, `src/fixtures/` | 네이티브 센서 테스트와 테스트 fixture 하나 |
| `cli/` | `argosctl`, 읽기 전용 점검 ([자세히](cli/README.md)) |
| `gps-logger/run-gpsd` | `argos-gpsd.service`가 쓰는 런처 |
| `watchdog/` | 임시로 쓰는 1분 간격 센서 자동 복구 ([자세히](watchdog/README.md)) |
| `config/systemd/` | 기준이 되는 센서 서비스 템플릿 |
| `config/pi0805/` | 하드웨어별 재정의와 부팅 설정 |
| `docs/` | 배포, 배선, 검증. `docs/history/`에는 더 이상 지침이 아닌 날짜별 기록이 있다 |

모든 C 소스와 헤더는 `src/` 바로 아래에 있다. 루트 Makefile이
두 빌드 파일을 모두 돌린다. 예전의 독립 protobuf 시험 실행 프로그램, 그
시뮬레이터, Pi 쪽 OSRM 클라이언트, vendored Tailscale 라이브러리는
2026-10-12에 제거되었다. 이들을 포함한 마지막 커밋은 `2a47ddc`다.

GPSD가 GPS UART를 맡고, 스트림이 USB UWB 어댑터를 맡으며 최신 측정값만
RAM에 둔다. 제거된 기록기가 남긴 데이터베이스 파일
(`src/gps.db`, `~/.local/share/argos-jetstream/`, `~/.local/share/argos-gps-matcher/`)은
예전 데이터다. 소유자의 허락이 있을 때만 지운다.

프로세스 하나, `argos-sensor-stream`(`argos-jetstream.service`)이 모든
센서를 각자의 스레드에서 돌린다. GPSD의 GPS, UWB, LoRa 무선기, 선택 사항인
BLE 후방 레이더다. 이들은 최신 측정값을 메모리에서 공유하고, 스트림은
상태 스냅샷 하나 `/run/user/<uid>/argos-stream/status.json`을 쓴다.
GPS만 필수다. UWB와 LoRa는 선택 사항이다. 각 스레드는 자기 장치를 열고,
장치가 없거나 응답을 멈추면 스트림을 멈추지 않고 1초마다 다시 시도한다.
LoRa 모듈이 리셋되면 무선기를 다시 설정한다. 레이더는 선택 사항이며(`RADAR_ADDRESS`)
스스로 다시 연결한다. 기본 위치 소스는 여전히 폰 자체의 GPS이고, Pi의 센서는
이를 보완한다.

카메라, 영상, 비전 코드, 예전 Python GPS 로거, 대시보드
보관본, STM32 LoRa 현장 시험 도구는 제거되었다. `gps-logger/`에는
패키지에 들어가는 GPSD 런처와 로컬 녹화 데이터만 남았다. 호스트 배포·오케스트레이션은 이 저장소 밖에 있다.

## 리팩터링 범위

이번 작업은 생성된 센서 녹화 데이터를 Git 추적에서 빼고, 서비스 템플릿을
통합하고, 테스트된 패키지 경계를 정한다. 로컬 녹화 데이터를 지우거나
데이터베이스 스키마를 바꾸지는 않는다. 두 Pi 모두 네이티브 C 레이더
수신기를 돌린다([자세히](docs/REAR-RADAR.md)). 짝을 이룬 [LoRa GPS 교환](docs/LORA.md)은 두
Pi 모두 C로 돈다. 2026-10-12부터 단방향이며, 라이더 1이 보내고 라이더 2가 받고, 확인 응답은 없다.

병합 전 백업은 pi0805의
`~/.local/share/argos-backups/consolidation-20261008/` 아래에 남아 있다. SQLite
기록기, 포워더, 매처 소스가 마지막으로 있던 커밋은 `ae756f6`이다.

## 남은 일

2026-10-12 인수인계에서 넘어온 항목이다
([보관본](docs/history/HANDOFF-2026-10-12.md)). 그 뒤로 장치에서 다시 확인한
항목은 없다.

- 저장된 좌표와 Mac 쪽 매칭은 실제 fix로 검증되지 않았다.
  두 Pi 모두 실내에서 `no_fix`만 보고했다.
- pi0805의 예전 데이터(`src/gps.db`,
  `~/.local/share/argos-jetstream/outbox.sqlite3`,
  `~/.local/share/argos-gps-matcher/`)와 비활성화된 `gps-sensor-gpsd`,
  `argos-gps-live`, `argos-gps-matcher` 유닛은 두 Pi에서 모두 사라졌다
  (2026-10-12 확인).
- 일부러 남겨 둔 것: `gps-logger/data`(예전 녹화 데이터).
- `video-relay/`와 `vision-telemetry/`는 쓰이지 않아 2026-10-12에 이 저장소에서
  제거되었다. 소스는 Git 기록에 있다. 같은 날
  `argos-vision-receiver`(pi0805)와 `mediamtx`(두 Pi 모두)를 장치에서 멈추고
  제거했다. 수신부의 개수 데이터베이스는 보관하지 않았다.
- 삭제된 `iphone-stream-ai/private.json`의 토큰이 아직 Git
  기록에 남아 있다.
- pi0805에는 RTC가 없다. 부팅 직후의 타임스탬프는 시간 동기화 전까지 틀리다.
