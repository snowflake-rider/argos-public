# 도구

**한국어** · [English](README.en.md)

하드웨어 없이 점검하고 시험하는 도구. 운영 중에 도는 것은 없다.

| 폴더 | 내용 | 언어 | 빌드 / 테스트 |
| --- | --- | --- | --- |
| [argosctl/](argosctl/README.md) | Mac에서 하는 Pi 읽기 전용 점검 | Python | `make test-python` |
| [sensor-sim/](sensor-sim/README.md) | 폰을 위한 Pi 측정값 시뮬레이터(`argos-sensor-sim`) | Python | `make test-python` |
| [sim-stack/](sim-stack/README.md) | 시뮬레이션 Pi가 공급하는 Mac 파이프라인 격리 실행 | Docker | `./simctl start` |
| [ble/](../devices/pi/docs/BLE-DEVICE-LINKS.md) | Pi 후방 레이더 수신부를 등록된 기기에 고정 | Python | `make test-python` |

각 폴더에는 한국어(`README.md`)와 영어(`README.en.md`) README가 있다.
