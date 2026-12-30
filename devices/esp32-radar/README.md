# Argos ESP32 후방 레이더

**한국어** · [English](README.en.md)

LD2451 레이더 수집, Raspberry Pi로 보내는 BLE 알림, 용량이 제한된 기기 내 LittleFS 로그를
담당하는 ESP32-C3 SuperMini 펌웨어. 두 보드 모두 `src/main.cpp` 의 같은 소스를 쓰고, 빌드마다
광고하는 기기 이름만 다르다.

| Pi 할당 | BLE 이름 | 보드 base MAC / USB 시리얼 |
| --- | --- | --- |
| pi0805 | `pi0805_radar` | `7C:E8:B1:D3:8B:4C` |
| pi2304 | `pi2304_radar` | `7C:E8:B1:D3:A6:A8` |

교체한 두 보드는 USB로 확인한 결과 ESP32-C3 revision 0.4, 내장 flash 4MB였다. ESP32-S3 보드는
더 이상 쓰지 않는다. base MAC은 Bluetooth 주소가 아니다. 수신 측을 설정하기 전에 부팅 메시지의
`BLE address:` 를 읽거나 BLE 광고를 직접 확인한다.
시리얼 포트 이름은 바뀔 수 있으므로 보드는 USB 시리얼로 식별한다.
`devices.json` 에는 관측한 base 주소와 BLE 주소, Pi 할당이 기록되어 있다.
이 파일은 배포 시점의 Argos 작업 공간 레지스트리를 그대로 옮긴 것이므로, 보드를 교체할 때는
두 기록을 함께 고친다. BLE 주소는 base MAC에서 추론만 한 것이 아니라 광고에서 실제로 관측한 값이다.

## 빌드

Arduino CLI 빌드는 ESP32 Arduino core **3.3.2**, NimBLE-Arduino **2.3.0**, 부팅 시 활성화되는
하드웨어 USB CDC/JTAG, DIO 모드의 4MB flash, `default` 4MB 파티션 구성(애플리케이션 슬롯
1.25MB, 파일시스템 1.375MB)을 쓴다. 빌드 결과물은 `.build/esp32c3/` 아래에 따로 두어 S3
바이너리를 C3 이미지와 헷갈리지 않게 한다. 소스 컴파일은 C3가 아닌 타깃을 거부한다.

```sh
arduino-cli core update-index --additional-urls https://espressif.github.io/arduino-esp32/package_esp32_index.json
arduino-cli core install esp32:esp32@3.3.2 --additional-urls https://espressif.github.io/arduino-esp32/package_esp32_index.json
arduino-cli lib install NimBLE-Arduino@2.3.0
python3 tools/build.py pi0805_radar
python3 tools/build.py pi2304_radar
```

`--arduino-cli /path/to/arduino-cli` 로 다른 CLI 바이너리를 지정할 수 있다. 결과물은
`.build/esp32c3/<device>/output/` 아래에 생기고 Git은 이를 무시한다. 스크립트는 소스의 기본
이름을 바꾸지 않고 기준 소스인 `src/main.cpp` 를 빌드한다. `esp32_dht.ino` 는 남겨 둔 Arduino IDE
스케치이므로, 동작을 바꿀 때는 `src/main.cpp` 와 함께 맞춘다.

`platformio.ini` 에도 이름이 붙은 프로필 두 개가 있고, platform/toolchain 버전은 따로 고정되어
있다. 배포용 빌드는 Arduino CLI이며, PlatformIO 결과물로 대체하려면 먼저 따로 검증해야 한다.

## 플래싱과 식별

먼저 esptool로 칩 정보와 flash 크기를 읽고, 보드의 base MAC을 표와 대조한 뒤, 전체 flash 백업을
Git 밖에 저장한다. 백업에는 로그와 기기 상태가 들어 있을 수 있다. 이전 세션과 같은 USB 포트에
꽂혀 있다는 이유만으로 보드를 고르지 않는다.

새 보드에는 이름이 붙은 빌드의 bootloader, 파티션 테이블, 애플리케이션을 쓴다. 이미 설치된
보드라면 쓰기 전에 현재 파티션 배치와 활성 애플리케이션 슬롯을 확인하고, NVS, OTA 메타데이터,
LittleFS 로그를 덮어쓰지 않도록 한다. `tools/build.py` 는 일부러 업로드나 flash 지우기를 하지
않는다.

Pi 기기 할당은 상위 Argos 작업 공간의 `devices/pi/config/device-links.json` 에 있다. 그 호스트 측
설치 스크립트는 이름으로 대신 찾는 방식 없이 Bluetooth 주소로 기존 수신기를 고정한다. 이
펌웨어는 현재 BLE 알림을 누구에게나 열어 둔다. 주소로 고르는 것은 인증된 페어링이나 본딩이
아니다. 본딩된 Pi 한 대만 받도록 강제하려면 펌웨어 등록 절차와 보안 작업이 필요하다.

## 하드웨어와 프로토콜

LD2451 TX → ESP32 GPIO4 (RX), LD2451 RX → GPIO5 (TX), 전원은 5V와 공통 GND.
레이더 UART는 115200 baud다. 시작할 때 최대 거리 100m, 최소 속도 2km/h로 설정하고, 레이더
방향과 부재 지연 설정은 그대로 둔다.

Nordic UART BLE 서비스: `6e400001-b5a3-f393-e0a9-e50e24dcca9e`.
Notify characteristic: `6e400003-b5a3-f393-e0a9-e50e24dcca9e`.
`...0002...` write characteristic은 예약되어 있고 현재 쓰지 않는다.

길이가 0인 빈 프레임은 허용한다. 그 외에는 헤더 2바이트와 표적당 5바이트가 정확히 일치해야 한다.
잘못된 프레임은 마지막 측정값이나 수신 시각을 바꾸지 않는다. 호스트에서 `sh tests/test_radar_frames.sh`로
두 펌웨어 소스의 파서를 함께 검사한다.

알림은 줄바꿈으로 구분하며, 초당 최대 10개의 레이더 프레임을 보낸다.

```text
T,sequence,target_count,alarm[,angle_deg,distance_m,direction,speed_kmh,snr]...
N,sequence
```

direction 1은 접근, 0은 멀어짐을 뜻한다. `N` 은 5초 동안 UART 레이더 프레임이 없었다는 뜻이지,
도로가 비어 있다는 뜻이 아니다. `RADAR_SIM` 은 0으로 두며, 시뮬레이션 타깃은 보내지 않는다.
경고 계산은 Pi가 맡는다. USB 시리얼은 115200으로 동작하고, `info`, `dump`, `clear` 명령으로 기기
내 레이더 로그를 확인하고, 내보내고, 지운다. `tools/radar_log.py` 는 선택적으로 쓰는 호스트 측
로그 리더다.

`radar-restart` 는 UART로 LD2451 소프트웨어 재시작(명령 `0x00A3`)을 요청한다. 센서 설정과 ESP32
로그는 유지된다. 응답(acknowledgement)은 명령이 받아들여졌다는 것만 확인해 준다. 실제 센서
보고가 다시 시작됐는지는 연속된 `info` 의 프레임 카운터와 프레임 경과 시간을 비교해 확인한다.
설정 모드 진입에 실패했다는 것은 유효한 응답을 받지 못했다는 뜻일 뿐, 그것만으로 배선이나 전원
고장을 가리키지는 않는다. 빠진 프레임을 감추려고 자동 재시작이나 시뮬레이션 데이터를 쓰지 않는다.

## 저장소 내용

여기에는 펌웨어 소스, 공개 가능한 기기 식별자, 빌드 설정, 호스트 도구만 둔다. 빌드 결과물,
전체 flash 백업, 센서 녹화, 자격 증명, BLE 본딩 키는 제외한다.
