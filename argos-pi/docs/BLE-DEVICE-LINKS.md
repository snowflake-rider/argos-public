# 일대일 후방 레이더 장치 연결

**한국어** · [English](BLE-DEVICE-LINKS.en.md)

공개 레지스트리는 `config/device-links.json`이다. 각 Pi, 논리 장치 ID,
ESP32 Bluetooth 주소는 한 번씩만 나올 수 있다. 두 ESP32-C3 SuperMini 보드는
2026-10-10에 USB로 식별하고, 백업하고, 같은 펌웨어 소스로 빌드한 뒤 다음 BLE
신원을 배정했다:

| Pi | 광고 이름 | BLE 주소 | 기본 MAC / USB 시리얼 |
| --- | --- | --- | --- |
| pi0805 | pi0805_radar | 7C:E8:B1:D3:8B:4E | 7C:E8:B1:D3:8B:4C |
| pi2305 | pi2304_radar | 7C:E8:B1:D3:A6:AA | 7C:E8:B1:D3:A6:A8 |

라이더 2의 수신기 배정은 2026-10-12에 pi2304에서 pi2305로 옮겨졌다.
실제 ESP32를 옮겨 달았고, pi2305에서 그 `pi2304_radar` 광고와 주소를 관측했다.
펌웨어, `device_id`, 광고 이름, 원하는 이름은 바뀌지 않았다. 연결을 소유하는
Pi만 바뀌었다. 스트림을 활성화한 뒤 2026-10-12에 pi2305가 연결되어
`radar_present=true`, 대상 0개인 새 레이더 프레임을 받았다.

S3 보드는 은퇴했다. 두 C3 보드 모두 LD2451 TX → GPIO4, RX → GPIO5, 5V,
공통 GND, 115200 baud를 쓴다. iPhone은 이 BLE 연결에 들어가지 않는다. 두 Pi 모두
센서 스트림 안에서 C 수신기([REAR-RADAR.md](REAR-RADAR.md))를 돌리며,
`RADAR_ADDRESS`로 자기에게 등록된 BLE 주소에 고정한다.

데이터 경로: LD2451 → ESP32 BLE peripheral → 배정된 Pi BLE central → 센서 스트림.

Mac의 상위 Argos 작업 공간에서:

```sh
python3 mac-server/ble/install-device-link.py --pi pi0805
python3 mac-server/ble/install-device-link.py --pi pi0805 --apply
# Rider 2 (the transferred ESP32 keeps the name pi2304_radar):
python3 mac-server/ble/install-device-link.py --pi pi2305 --apply
```

첫 명령은 레지스트리 전체를 검증하고 systemd drop-in을 미리 보여 준다.
두 번째 명령은 이를 Pi에
`~/.config/systemd/user/argos-jetstream.service.d/90-radar.conf`
(`Environment=RADAR_ADDRESS=<address>`)로 쓰고, 이전 파일을
`90-radar.conf.previous`로 남기며, 레지스트리를
`~/.config/argos/device-links.json`에 복사하고 systemd를 다시 불러온다. 스트림을
다시 시작하지는 않는다. 주소는 다음에 `argos-jetstream.service`를 다시 시작할 때
적용된다. 지금 다시 시작하려면 `--restart`를 더한다. 그동안 GPS, UWB, LoRa가 몇
초 멈춘다. `receiver_runtime`은 `c`여야 한다. Python 수신기와 별도의 레이더
서비스는 은퇴했다. 주소가 null이면 빈 `RADAR_ADDRESS`를 쓰고, 등록할 때까지
레이더가 꺼진다. 그래서 기다리는 동안 Pi가 다른 라이더의 레이더에 연결될 수
없다. 설치 스크립트는 아무것도 빌드하지 않는다. 레지스트리는 배포 입력이지,
실행 중에 동적으로 다시 읽는 파일이 아니다. 바꾼 뒤에는 설치 스크립트를 다시
실행한다. 목록에 없는 Pi는 거부된다.

`device_id`는 레지스트리 라벨이다. `advertised_name`은 마지막으로 관측한 BLE
이름이다. `desired_advertised_name`은 펌웨어를 플래싱한 뒤에만 적용된다.
두 원하는 이름 모두 USB 펌웨어 플래싱으로 적용했고 BLE 스캔으로 확인했다.

기존 수신기는 정확히 이 주소를 스캔해 연결하고, NUS 서비스와 notify
특성(characteristic)을 확인한 뒤 레이더 알림을 구독한다.
쓸 수 없으면 그 주소로 다시 시도한다. 광고 이름이 같은 다른 장치로 절대 넘어가지
않는다. GPS, UWB, LoRa는 영향을 받지 않는다. 수신기는 센서 스트림의 선택
스레드이며, `RADAR_ADDRESS`로 설정한다. BLE 연결은 이 수신기만 소유해야 한다.
다른 Argos 소비자는 스트림 상태 스냅샷의 `radar` 섹션을 읽는다.

Pi에서 확인한다:

```sh
systemctl --user show argos-jetstream.service -p Environment
~/argos-pi/cli/build/argosctl sensors latest radar --json
```

새 데이터라면 `status: ok`, 등록된 주소, 늘어나는 `frames_received` 카운터가
필요하다. `active`는 수신기 프로세스가 돌고 있다는 뜻일 뿐이다.

## 주소 선택과 페어링

이것은 애플리케이션 수준의 주소 허용 목록이다. 암호학적 인증이나 어댑터 전체에
걸친 제한이 아니다. 이름이나 MAC은 복제할 수 있다. 기존 ESP32 펌웨어는
암호화되지 않은 알림을 허용하고, 본딩이나 배타적인 Pi 신원을 강제하지 않는다.
`bluetoothctl trust`만 호출해서는 이 문제가 해결되지 않는다.
그래서 `bonding_enforced`는 false로 남는다.

서로 배타적이고 인증된 연결을 원하면 ESP32 펌웨어를 고쳐 플래싱해야 한다.
통제된 물리적 설정 과정에서 의도한 Pi를 등록하고, 데이터를 보내기 전에 암호화된
본딩 연결을 요구하며, 등록된 상대의 신원과 키만 남기고, 다른 모든 상대를
거부한다. 등록 과정은 의도한 상대를 검증해야 한다(예를 들어 인증된 대역 외
프로비저닝으로). Just Works 페어링만으로는 능동적 중간자에 대해 인증되지 않는다.
활성 연결을 하나로 설정하고, Pi를 바꾸려면 명시적인 물리적 재등록을 요구한다.
Pi도 센서 데이터를 받기 전에 등록된 본드를 요구해야 한다. 본드 키는 보호된 장치
저장소에 두고, 이 레지스트리나 Git에는 절대 두지 않는다. 프라이버시 주소에는
본드 신원 해석이 필요하다. 등록된 주소를 같은 이름의 광고로 자동으로 바꾸지
않는다.

현재 배포는 주소 선택만 구현한다. 펌웨어 이름은 바꾸었지만, 페어링/본딩은
요구하거나 강제하지 않는다.
연결, 페어링, 저장된 본딩 키의 차이는
[Espressif BLE 보안 문서](https://docs.espressif.com/projects/esp-techpedia/en/latest/esp-friends/advanced-development/ble-application-note/connection.html#ble-security)를
본다.

## 펌웨어 저장소

펌웨어는 이 저장소의 [`argos-esp32/`](../../argos-esp32/)에 있다.
검증된 빌드는 Arduino core 3.3.2, NimBLE-Arduino 2.3.0과 그 폴더의
`tools/build.py pi0805_radar` 또는 `tools/build.py pi2304_radar`를 쓴다.
두 빌드 모두 같은 `src/main.cpp`를 쓰며, 이름은 빌드할 때 넣는다.
부팅 시 USB CDC/JTAG를 켜므로 두 보드 모두 USB 시리얼 포트를 유지한다.
