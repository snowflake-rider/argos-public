# 단일 Pi 센서 설정: pi0805

**한국어** · [English](PI0805-SENSORS.en.md)

이 프로필은 `pi0805`(또는 `rider1-pi`)라는 Raspberry Pi 5에서 GPS와 UWB를
기록하고, BLE로 후방 레이더 프레임을 받는다. LoRa는
[센서 패키지](SENSORS-DEPLOY.md)의 필수 구성요소이며, 센서 스트림 안에서 짝을 이룬
[LoRa GPS 교환](LORA.md)을 돌린다.

pi0805를 단계별로 단일 프로세스 스트림으로 옮기려면
[PI0805-CHECKLIST.md](PI0805-CHECKLIST.md)를 따른다.

## 배선

GPIO 번호는 BCM 번호다. 마지막 열은 물리적 40핀 헤더 번호다.
사용자가 보고한 배선이며, UART 수신은 Pi에서 확인했다.
전원 핀은 전기적으로 측정하지 않았다. 다른 모듈에 이 배선을 쓰기 전에 해당 GPS
브레이크아웃의 정확한 전원 정격을 확인한다. 배선을 바꾸기 전에 전원을 끈다.
UART 신호는 3.3 V여야 하며, 5 V나 RS-232 레벨이면 절대 안 된다.

| 모듈 신호 | Pi 연결 | 물리 핀 |
| --- | --- | --- |
| GPS VCC | 3.3 V | 1 |
| GPS GND | GND | 6 |
| GPS TX | GPIO5 / UART2 RX | 29 |
| GPS RX(선택) | GPIO4 / UART2 TX | 7 |
| REYAX VDD | 3.3 V | 17 |
| REYAX RX | GPIO14 / UART0 TX | 8 |
| REYAX TX | GPIO15 / UART0 RX | 10 |
| REYAX GND | GND | 9 |

UWB는 USB 어댑터 `1a86:55d4`, 시리얼 `5CDB259119`를 921600 baud로 쓴다.
고정 경로는
`/dev/serial/by-id/usb-1a86_USB_Single_Serial_5CDB259119-if00`다.
기존 무선 설정은 initiator `AA01`, 상대 `AA02`, 채널 9, 500 ms 간격이다.
[UWB.md](UWB.md)를 본다. 스트림은 AT 명령을 절대 보내지 않는다.

후방 레이더는 [`config/device-links.json`](../config/device-links.json)에 지정된
대로 등록된 ESP32-C3 `pi0805_radar`, BLE 주소 `7C:E8:B1:D3:8B:4E`를 쓴다.
LD2451은 Pi의 UART 핀이 아니라 그 ESP32에 연결된다.

## 부팅과 의존성

[`config/pi0805/boot-config.txt`](../config/pi0805/boot-config.txt)를
`/boot/firmware/config.txt`에 병합한다. 부팅 설정 전체를 바꾸지 않는다.
이 설정은 GPIO4/5에서 UART2를 켜고 LoRa용 UART0을 보존한다. 부팅 설정을 바꾸면
재부팅해야 한다. 이 설정은 pi0805에 이미 적용되어 있다. 소스 업데이트를
배포하려고 재부팅하거나 배선을 바꾸지 않는다. 이 overlay는 Pi 5 전용이다.

새로 설정한 뒤 확인한다:

```sh
pinctrl get 4-5
pinctrl get 14-15
ls -l /dev/ttyAMA2 /dev/ttyAMA0
```

GPIO4/5에 TXD2/RXD2, GPIO14/15에 TXD0/RXD0이 나와야 한다. `/dev/serial0`으로
대신하지 않는다. 이 Pi에서는 별도의 디버그 UART인 `ttyAMA10`을 가리킨다.
`/dev/ttyAMA2`는 GPSD만 열어야 한다. UWB 포트는 센서 스트림만 열어야 한다.

빌드 전제 조건은 C 컴파일러, make, pthreads, GPSD/libgps다. 테스트한 Pi는
Debian 13 ARM64와 `~/.local/share/argos-gps/gpsd/runtime` 아래의 사용자 로컬
GPSD/libgps 3.25를 쓴다. 같은 OS를 새로 설치했다면 `gpsd`, `libgps30t64`,
`libgps-dev` Debian 패키지를 그 prefix에 풀어 둔다(실행 파일에는 보통의 Debian
공유 라이브러리 의존성도 필요하다). 아니면 배포판의 GPSD와 libgps 개발 패키지를
설치하고, `make`에 `GPSD_FLAGS=`를 넘기며, GPSD 재정의의 실행 파일을
`/usr/sbin/gpsd`로 바꾼다. 시스템 GPSD와 사용자 GPSD를 동시에 돌리지 않는다.
사용자에게는 시리얼 장치 접근 권한이 필요하며, 보통 `dialout` 그룹으로 얻는다.

레이더 수신기(`src/radar_receiver.c`)는 센서 스트림의 일부이며,
`make sensors`로 빌드된다.

## 깨끗한 빌드와 테스트

Pi에서 이 저장소를 깨끗하게 체크아웃한 상태에서:

```sh
cd ~/argos-pi/src
rm -rf build
make        # the stream, find-modules, uwb-sensor
make test   # every unit test
```

네이티브 테스트는 격리된 TCP/파일 시스템/PTY fixture를 쓴다. fix 없는 GPS 탐색,
모호하거나 비활성인 장치, 등록된 USB 신원, 조각난 거리 프레임, 상대 필터링,
단위 변환을 다룬다.
실제 센서 포트는 열지 않는다. 프로젝트 루트에서 `make test-sensors`를 실행하면
스트림, CLI, LoRa, 레이더, watchdog 테스트도 돈다.

## 사용자 서비스

빌드에 성공한 뒤, 이 템플릿은 pi0805에만 설치한다. 바꾸기 전에 기존 유닛 파일과
바이너리를 백업한다. `90-sensors.conf` 파일은 이전 `20-uart2.conf` 설정을
재정의한다.
관련 없는 재정의는 그대로 두고, `systemctl cat`으로 실제 적용되는 유닛을 확인한다.

```sh
cd ~/argos-pi
mkdir -p "$HOME/.config/systemd/user"
cp config/systemd/argos-gpsd.service "$HOME/.config/systemd/user/"
cp config/systemd/argos-jetstream.service "$HOME/.config/systemd/user/"
cp -R config/pi0805/argos-gpsd.service.d "$HOME/.config/systemd/user/"
cp -R config/pi0805/argos-jetstream.service.d "$HOME/.config/systemd/user/"
systemctl --user daemon-reload
systemctl --user enable argos-jetstream.service
systemctl --user restart argos-gpsd.service argos-jetstream.service
```

스트림에는 `~/.config/argos/jetstream.env`와
`~/.config/argos/direct-stream.env`도 필요하다. [SENSORS-DEPLOY.md](SENSORS-DEPLOY.md)를 본다.
GPSD는 스트림의 `Requires=` 의존성으로 시작된다. 대화형 로그인 없이 부팅
때부터 사용자 서비스가 돌아야 한다면 `sudo loginctl enable-linger
pi`로 사용자 lingering을 켠다.

스트림은 GPS, UWB, LoRa, 레이더(주소는 pi0805 drop-in에 있다)를 프로세스 하나에서
돌리고, JetStream에 발행하며, 디스크에는 아무것도 쓰지 않는다. UWB 상대가 없으면
거리 이벤트가 생기지 않으며 GPS는 멈추지 않는다. UWB와 LoRa는 선택 사항이다.
장치가 없거나 읽기 오류가 나면 1초마다 다시 시도하며 스트림을 멈추지 않는다. LoRa
모듈이 리셋되면 무선기를 다시 설정한다.

## 검증과 한계

```sh
cd ~/argos-pi/src
./build/find-modules
systemctl --user is-active argos-gpsd.service argos-jetstream.service
~/argos-pi/cli/build/argosctl sensors latest radar --json
~/argos-pi/cli/build/argosctl sensors latest gps --json
~/argos-pi/cli/build/argosctl sensors latest uwb --json
```

`find-modules`는 읽기 전용이다. GPS `found`는 GPSD가 수신기를 식별했다는 뜻이고,
UWB `found`는 등록된 USB 어댑터가 있다는 뜻이며, LoRa `configured`는 UART가
매핑되어 있다는 뜻이다. 이 중 어느 것도 그것만으로 GPS fix나 무선 링크를
증명하지 않는다. 측정값이 있는지만 보지 말고 최신성을 확인한다. 스트림이 포트를
잡고 있는 동안에는 실제 포트에 대고 `uwb-sensor`를 돌리지 않는다.

2026-10-11 실내 점검에서 GPS NMEA는 UART2로 들어오고 있었지만 위성/fix는 없었다.
UWB 모듈은 설정 질의에 답했다. 다른 모듈이 꺼져 있어서 새 거리 측정은 시험할 수
없었다. 후방 레이더 BLE 프레임은 최신이었고 잘못된 프레임은 0개였다. LoRa는
앞서 로컬 모듈 질의에 답했지만, 사용자의 요청으로 계속 꺼 두었다. 실외 GPS, 두
모듈 사이의 UWB 거리 측정, 앞으로의 Pi 간 LoRa는 별도의 인수 시험으로 남아 있다.
같은 점검 후반에 레이더를 쓸 수 없게 되었다. 사용자가 그 ESP32의 전원이 꺼졌거나
연결이 끊겼다고 확인했다. 이것은 새로운 실시간 레이더 시험 성공이 아니며, 주소
바인딩과 수신기 구현은 바뀌지 않았다.
