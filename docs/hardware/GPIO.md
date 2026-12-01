# GPIO 구성

**한국어** · [English](GPIO.en.md)

Raspberry Pi와 ESP32-C3 SuperMini의 프로젝트 배선 참고 문서다.
배선이나 핀 배정이 바뀌면 이 문서를 최신 상태로 유지한다.

## 핀 번호와 시리얼 신호

- Raspberry Pi GPIO 번호는 **BCM 번호**를 쓴다. 물리 핀 번호는 Raspberry Pi
  헤더에서의 위치를 가리킨다.
- ESP32-C3 GPIO 번호와 보드에 인쇄된 라벨은 따로 적는다.
- **TX**와 **RX**는 모듈 기준이다. TX는 컨트롤러로 데이터를 보내고,
  RX는 컨트롤러에서 데이터를 받는다.
- 전원과 접지 연결은 GPIO 연결과 함께 적는다.

## Raspberry Pi

### GPS — u-blox NEO

| GPS 모듈 핀 | Raspberry Pi 연결 | 물리 핀 |
| --- | --- | --- |
| VCC | 3.3 V | 1 |
| GND | GND | 6 |
| TX | GPIO 5 | 29 |
| RX (선택) | GPIO 4 | 7 |

### LoRa — REYAX RXYLR896

| LoRa 모듈 핀 | Raspberry Pi 연결 | 물리 핀 |
| --- | --- | --- |
| VCC (VDD) | 3.3 V | 17 |
| RX | GPIO 14 | 8 |
| TX | GPIO 15 | 10 |
| GND | GND | 9 |

현재 쓰는 두 자전거 모두 Pi 5 보드(`pi0805`, `pi2305`)를 쓴다. GPS GPIO4/5는
`dtoverlay=uart2-pi5`로 `/dev/ttyAMA2`이고, LoRa GPIO14/15는 `dtparam=uart0=on`으로
`/dev/ttyAMA0`이다. pi2305는 2026-10-12에 같은 물리 핀을 그대로 써서 Pi 4 pi2304를
대신했다. pi2304의 UART3/mini-UART 장치 경로를 다시 쓰지 않는다.

### UWB

UWB 모듈은 **USB**로 Raspberry Pi에 연결한다.

## ESP32-C3 SuperMini

### LD2451

| LD2451 모듈 핀 | ESP32-C3 연결 | 보드 라벨 | 신호 방향 |
| --- | --- | --- | --- |
| VCC | 5 V | `5V` | 전원 |
| GND | GND | `GND` | 접지 |
| TX | GPIO 4 | `4` | LD2451 → ESP32-C3 (ESP32가 수신) |
| RX | GPIO 5 | `5` | ESP32-C3 → LD2451 (ESP32가 송신) |
