# 기기

**한국어** · [English](README.en.md)

자전거와 실험대에서 도는 코드: Pi, 마이크로컨트롤러, Jetson.

| 폴더 | 내용 | 언어 | 빌드 / 테스트 |
| --- | --- | --- | --- |
| [pi/](pi/README.md) | 라이더별 Raspberry Pi의 센서 스트림, 점검 CLI, 워치독 | C | `make test-pi` |
| [pi-gps-api/](pi-gps-api/README.md) | 폰이 Pi에서 부르는 팀 위치 공유 API | Python | `make test-python` |
| [esp32-radar/](esp32-radar/README.md) | BLE로 Pi에 알리는 LD2451 후방 레이더 펌웨어 | C++ | PlatformIO (`tools/build.py`) |
| [stm32-display/](stm32-display/README.md) | Mac이 데이터를 보내는 실내 디스플레이 펌웨어 | C | `arm-none-eabi-gcc` (`make`) |
| [jetson-vision/](jetson-vision/README.md) | Jetson Nano YOLO 객체 인식 | Python | Jetson에서 |

각 폴더에는 한국어(`README.md`)와 영어(`README.en.md`) README가 있다.
