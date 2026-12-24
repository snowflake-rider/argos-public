<div align="center">

# 🚴 Argos

**두 라이더가 서로의 위치와 뒤에서 오는 차를 함께 보는 자전거 IoT 시스템**

**한국어** · [English](README.en.md)


![C](https://img.shields.io/badge/C-A8B9CC?style=flat-square&logo=c&logoColor=white)
![Python](https://img.shields.io/badge/Python-3776AB?style=flat-square&logo=python&logoColor=white)
![Swift](https://img.shields.io/badge/Swift-F05138?style=flat-square&logo=swift&logoColor=white)
![Flask](https://img.shields.io/badge/Flask-000000?style=flat-square&logo=flask&logoColor=white)
![Protobuf](https://img.shields.io/badge/Protobuf-4285F4?style=flat-square&logo=google&logoColor=white)

![Raspberry Pi](https://img.shields.io/badge/Raspberry%20Pi-A22846?style=flat-square&logo=raspberrypi&logoColor=white)
![STM32](https://img.shields.io/badge/STM32-03234B?style=flat-square&logo=stmicroelectronics&logoColor=white)
![iOS](https://img.shields.io/badge/iOS-000000?style=flat-square&logo=apple&logoColor=white)
![LoRa](https://img.shields.io/badge/LoRa%20·%20UWB%20·%20Radar-00A3E0?style=flat-square)

![NATS JetStream](https://img.shields.io/badge/NATS%20JetStream-27AAE1?style=flat-square&logo=natsdotio&logoColor=white)
![PostgreSQL](https://img.shields.io/badge/PostgreSQL-4169E1?style=flat-square&logo=postgresql&logoColor=white)
![TimescaleDB](https://img.shields.io/badge/TimescaleDB-FDB515?style=flat-square&logo=timescale&logoColor=black)
![OSRM](https://img.shields.io/badge/OSRM-7EBC6F?style=flat-square&logo=openstreetmap&logoColor=white)
![Docker](https://img.shields.io/badge/Docker-2496ED?style=flat-square&logo=docker&logoColor=white)
![Caddy](https://img.shields.io/badge/Caddy-1F88C0?style=flat-square&logo=caddy&logoColor=white)
![Tailscale](https://img.shields.io/badge/Tailscale-242424?style=flat-square&logo=tailscale&logoColor=white)
![Grafana](https://img.shields.io/badge/Grafana-F46800?style=flat-square&logo=grafana&logoColor=white)

</div>

자전거마다 Raspberry Pi 한 대, 핸들에는 iPhone 한 대. Pi는 GPS, 상대 라이더와의
거리(UWB), 후방 레이더, LoRa를 읽고, Mac은 주행을 저장해 다시 폰으로 돌려줍니다.

| 라이더 | Pi | 폰 |
| --- | --- | --- |
| 1 · **KHS** | `pi0805` | `iphone08` |
| 2 · **LJH** | `pi2305` | `iphone23` |

## 데이터 흐름

```mermaid
flowchart LR
  subgraph Bike["자전거 (라이더마다 1대)"]
    Sensors["GPS · UWB · 후방 레이더 · LoRa"] --> Stream["argos-sensor-stream<br/>(Pi, C 프로세스 1개)"]
    Stream -- "UDP, 모든 센서값" --> Phone["iPhone 앱"]
  end
  subgraph Mac
    Broker["NATS JetStream"] --> Ingest["argos-ingest"]
    Ingest --> DB[("PostgreSQL<br/>argos")]
    API -- "자전거 길찾기" --> OSRM
    Ingest <--> OSRM["OSRM<br/>자전거 도로 맵매칭"]
    DB <--> API["API × 2<br/>Caddy 뒤"]
    API --> TTS["Qwen3-TTS<br/>주행 음성 요약"]
  end
  Stream -- "GPS만, SSH 터널" --> Broker
  Phone -- "주행 · 폰 GPS · 기록<br/>(Tailscale)" --> API
  Phone -. "실시간 센서 요약 (선택)" .-> API
  Web["로그인한 웹 대시보드"] --> API
  Light["주행 표시등"] --> API
  STM32["STM32 디스플레이"] --> API
```

1. **Pi → Mac — GPS만.** JetStream으로 보내고, OSRM이 자전거 도로에 맞춰 보정합니다.
2. **Pi → 폰 — 모든 센서.** UDP로 바로 보냅니다. 후방 레이더 경고는 이 경로에 달려 있습니다.
3. **폰 → Mac — 주행.** 시작·일시정지·종료와 폰 GPS를 올리고, 기록을 다시 읽습니다.

[웹 대시보드](apps/web/README.md)에서도 iOS와 같은 주행 기록을 시작하거나 종료할 수 있습니다. Pi의 이동 경로와 GPS 위성 수를 보고 자전거 길찾기를 이용할 수 있습니다. 연결된 iPhone에서 **Share live sensors**를 켜고 Argos 앱을 열어 두면 UWB 거리, 후방 레이더 감지 수, LoRa 상태도 표시됩니다. 이 센서 요약은 메모리에 잠시만 남고 주행 기록에는 저장되지 않습니다.

> **공개용 사본입니다.** 실제 주행 GPS 데이터, 데이터베이스 백업·덤프, 웹캠 녹화, Pi 시스템 백업,
> 로그와 검증 기록은 커밋 기록에서 제외했고, 개인 이메일과 tailnet 이름은 예시 값으로 바꿨습니다.
> 그래서 일부 문서가 가리키는 기록 파일은 이 저장소에 없습니다.

## 구성

모든 구성요소가 이 저장소 하나에 있으며, 실행되는 곳에 따라 나뉩니다. 예전의 개별 `argos-*`
저장소는 커밋 기록과 함께 옮겨졌고, 원래 저장소는 정리했습니다.

```text
devices/        하드웨어에서 도는 코드
  pi/             센서 스트림, 점검 CLI, 워치독 (C)
  pi-gps-api/     Pi의 팀 위치 공유 API (Python)
  esp32-radar/    후방 레이더(LD2451) 펌웨어 (C++)
  stm32-display/  실내 디스플레이 펌웨어 (C)
  jetson-vision/  Jetson Nano YOLO 객체 인식 (Python)
apps/           라이더가 보는 화면
  ios/            iPhone 앱 (Swift)
  web/            주행 기록, 길찾기, 팀 GPS 및 센서 표시 (TypeScript)
  pi-dashboard/   Pi Qt 대시보드 프로토타입 (C++)
server/         Mac에서 도는 서비스
  nats/ ingest/   브로커, GPS 수신, 맵매칭 (Python)
  postgres/       데이터베이스와 스키마 (SQL)
  api/            폰이 쓰는 중앙 API (Python)
  osrm/           한국 자전거 경로 엔진 (Lua)
  qwen-tts/       “아르고스 도라에몽” 주행 음성 요약 (Python, MLX)
  reverse-geocoding/ light/   STM32 피드, 주행 중 전구 (Python)
  grafana-cloud/ beszel/ network/ db-viewer/   모니터링과 접속
tools/          하드웨어 없이 점검·시험하기
  argosctl/       Pi 읽기 전용 점검
  sensor-sim/     폰용 Pi 시뮬레이터
  sim-stack/      Mac 파이프라인 격리 실행
  ble/            Pi 후방 레이더 수신부를 기기에 고정
docs/           hardware/ (GPIO, RASPI, STM32), records/, presentation/
experiments/    실행 중인 시스템에 속하지 않는 작업
```

| 묶음 | README |
| --- | --- |
| 기기 | [devices/](devices/README.md) |
| 앱 | [apps/](apps/README.md) |
| Mac 서비스 | [server/](server/README.md) |
| 도구 | [tools/](tools/README.md) |

## 빌드와 테스트

[`server/test-backend`](server/test-backend)를 실행하면 임시 데이터베이스와 브로커로 API와 GPS 수신을 함께 테스트할 수 있습니다.

`make test`는 하드웨어가 필요 없는 테스트를 모두 돌립니다: Pi C 테스트, Python 서비스와 도구,
웹 앱. `make help`는 `make ios`(시뮬레이터 빌드), `make check-links`를 포함한 대상을 보여 줍니다.
GitHub Actions가 푸시와 풀 리퀘스트마다 같은 대상을 돌립니다. 폴더 규칙은
[CONTRIBUTING](CONTRIBUTING.md)에 있습니다.

## 라이선스

[Apache License 2.0](LICENSE).

## 문서

| 문서 | 내용 |
| --- | --- |
| [server/README.md](server/README.md) | Mac 서비스별 시작·중지·상태 명령 |
| [RASPI.md](docs/hardware/RASPI.md) · [GPIO.md](docs/hardware/GPIO.md) | Pi 센서와 서비스, 배선 |
| [STM32.md](docs/hardware/STM32.md) | STM32 펌웨어와 디스플레이 피드 |
| [CONTRIBUTING](CONTRIBUTING.md) | 폴더 규칙, 테스트, 커밋 |
| [AGENTS.md](AGENTS.md) | 작업 규칙과 데이터베이스 설명 |
