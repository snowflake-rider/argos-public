# 센서 소스 패키지

**한국어** · [English](SENSORS-DEPLOY.en.md)

범위: GPS와 USB UWB 읽기, 후방 레이더 BLE 수신, LoRa UART 교환,
JetStream 직접 발행. 맵매칭은 Mac에서 한다.
모든 센서가 들어 있다. 이 첫 프로필은 기존
**pi0805, Pi 5, Debian 13 ARM64** 구성을 대상으로 한다. 소스 패키지이며,
미리 빌드된 이미지나 무인 장비 준비 도구가 아니다.

## 사전 준비

- C 컴파일러, make, curl, GPSD, libgps.
  검증된 libgps는 3.25, API 14다.
- NATS C 헤더와 정적 라이브러리. 기존 설치는
  `~/.local/share/argos-stream-test/nats.c/src`와
  `~/.local/share/argos-stream-test/nats-build/lib/libnats_static.a`를 쓴다.
- 네이티브 레이더 수신기(`src/radar_receiver.c`)를 위한 BlueZ, Bluetooth 접근,
  `libglib2.0-dev`, `pkg-config`.
- 시리얼 장치 권한(보통 `dialout` 그룹)과
  [PI0805-SENSORS.md](PI0805-SENSORS.md)의 UART 배선과 부팅 설정.
- Pi와 master에 연결된 Tailscale, 준비된 NATS 자격 증명과
  스트림/consumer 설정, 브로커를 Pi 루프백 14222에 노출하는 Tailscale 위의 SSH.
  [TAILSCALE.md](TAILSCALE.md)가 이 필수 경로를 설명한다.
  이 패키지는 호스트 쪽 터널을 만들거나 관리하지 않는다.
- Pi에는 OSRM 터널이나 지도 매니페스트가 필요 없다. Mac이 저장된 원시 GPS를
  직접 매칭한다. 준비할 실시간 GPS 스트림은 없다.

루트 Makefile은 기존의 사용자 로컬 GPSD 접두 경로를 감지한다. 시스템
libgps 설치를 쓰려면 `make sensors GPSD_ROOT=`를 쓴다. 다른 NATS 의존성
위치는 `NATS_ROOT=/path/to/argos-stream-test`로 고른다.

맞는 NATS 의존성을 새로 받을 때 테스트된 소스 리비전은
`d3c6691edd6d8ca355e3bdc9f63059b2e3bb83fa`다. Git과 CMake로 따로 빌드한다:

```sh
deps="$HOME/.local/share/argos-stream-test"
mkdir -p "$deps"
git clone https://github.com/nats-io/nats.c.git "$deps/nats.c"
git -C "$deps/nats.c" checkout d3c6691edd6d8ca355e3bdc9f63059b2e3bb83fa
cmake -S "$deps/nats.c" -B "$deps/nats-build" \
  -DCMAKE_BUILD_TYPE=Release -DNATS_BUILD_LIB_SHARED=OFF \
  -DNATS_BUILD_LIB_STATIC=ON -DNATS_BUILD_EXAMPLES=OFF \
  -DNATS_BUILD_STREAMING=OFF -DNATS_BUILD_WITH_TLS=OFF
cmake --build "$deps/nats-build" --target nats_static
```

이는 기존의 루프백/Tailscale 위 SSH 배포를 재현한다. 암호화되지 않은 원격 브로커
연결로 자격 증명을 보내는 데는 맞지 않는다. 기존 의존성 체크아웃이 있으면
그 위에 다시 clone하지 말고 그대로 쓴다.

## 빌드와 테스트

Pi에서, 프로젝트 루트에서:

```sh
export PATH="$HOME/.local/bin:$PATH"
make sensors
make test-sensors
```

빌드는 `src/build/argos-sensor-stream`, `src/build/find-modules`,
`src/build/uwb-sensor`를 만든다. 모든
센서 소스는 `src/`에 있다. 스트림 안에 LoRa 무선기
(`lora_link.c`)와 BLE 레이더 수신기(`radar_receiver.c`)가 들어 있다. 별도의
LoRa나 레이더 바이너리는 없다.
네이티브 테스트는 실제 센서 포트를 열거나 브로커에 연결하지 않는다. 브로커를
쓰는 별도 테스트는 [STREAM.md](STREAM.md)에 설명되어 있다.

**루트** Makefile을 쓴다. `src/Makefile`(스트림, 두 도구,
그 테스트)을 돌린 다음 `cli/`와 `watchdog/`를 돌린다.

## 패키지 경계

Mac이나 Pi 어디서든:

```sh
make test-package
```

이 명령은 `dist/argos-pi-sensors.tar.gz`를 만들고 검사한다. 명시적 허용 목록은
`config/sensors-package.files`다. 목록에 있는 파일만 아카이브에 들어간다. 공유
C 소스, 생성된 protobuf 코드, 의존성 라이선스, 네이티브 테스트, 현재
서비스 템플릿, pi0805 프로필이 들어간다.

제외되는 것: 실시간 GPS 데이터베이스/JSON, LoRa 캡처, 자격 증명, 가상
환경, 컴파일된 바이너리, 캐시, `.git`, 예전 리더, STM32 프로브
서비스, 카메라·영상·비전 앱, GUI 대시보드.

녹화 데이터는 한때 `src/gps.db`와 `lora/received/`에서 추적되었다. 둘 다 이제
쓰이지 않으며, `lora/` 폴더는 2026-10-12에 두 Pi에서 제거되었다.
저장소 기록은 다시 쓰지 않으므로 예전 녹화 데이터는 이전 커밋에 남아 있고,
clone 기록 크기도 줄지 않는다.

## 새 장치 설치

의존성을 준비하고 이 장치가 pi0805 하드웨어 프로필과 맞는지 확인한 뒤,
`~/argos-pi`에 압축을 풀고 위의 빌드와 테스트를 실행한다.
실행 중인 설치 위에 릴리스를 풀지 않는다. 먼저 별도 디렉터리에서 빌드하고,
코드를 바꾸기 전에 영향받는 서비스를 멈추고 상태를 보존한다. 호스트 쪽
SSH/배포 자동화는 여기가 아니라 `mac-server/`에 속한다.

모든 센서 템플릿은 이제 `config/systemd/`에 있다. 설치된 유닛을 바꾸기 전에
백업하고 `systemctl --user cat`으로 기존 재정의를 살핀다.

```sh
mkdir -p "$HOME/.config/systemd/user" "$HOME/.config/argos"
for unit in argos-gpsd argos-jetstream; do
  cp "config/systemd/$unit.service" "$HOME/.config/systemd/user/"
done
cp -R config/pi0805/argos-gpsd.service.d "$HOME/.config/systemd/user/"
cp -R config/pi0805/argos-jetstream.service.d "$HOME/.config/systemd/user/"
cp -n config/jetstream.env.example "$HOME/.config/argos/jetstream.env"
cp -n config/direct-stream.env.example "$HOME/.config/argos/direct-stream.env"
chmod 600 "$HOME/.config/argos/jetstream.env"
```

발행기를 시작하기 전에 그 비공개 환경 파일에 실제 브로커 자격 증명을 넣는다.
시스템에 설치된 GPSD를 쓰면, 설치된 GPSD 재정의의 실행 파일을 UART2 인자는
그대로 둔 채 `/usr/sbin/gpsd`로 바꾼다. 시스템 GPSD와 사용자 GPSD를 함께 돌리지
않는다. 이 프로필은 등록된 pi0805 레이더 주소에 묶인다. 다른 Pi에는 자체
하드웨어 바인딩과 라이더 ID가 필요하다.

라이더 2를 대신하는 pi2305도 Pi 5이므로 같은 GPIO/UART
부팅 설정과 GPSD 재정의를 쓰지만, pi0805의 레이더 drop-in이나
라이더 자격 증명은 쓰지 **않는다**. UWB 어댑터 `5CDB259220`, `ARGOS_RIDER_ID=2`,
LoRa `/dev/ttyAMA0`과 `LORA_RIDER=2`를 쓴다. 옮겨 온 레이더 바인딩은
`config/device-links.json`에서 Mac 설치기에 `--pi pi2305`를 주어 설치한다.
direct-stream 예제는 이제 이 라이더 2 하드웨어를 설명한다. 수집을 시작하기 전에
각 장치의 실제 값을 넣는다. 끝난 하드웨어 이전과 활성화 상태는 상위 `RASPI.md`를
본다.

유효한 유닛과 설정을 검토한 뒤, 전체 센서 프로필을 시작한다:

```sh
systemctl --user daemon-reload
systemctl --user enable --now argos-jetstream.service
```

스트림은 `~/.config/argos-lora/device.env`(`LORA_PORT`)와
`~/.config/argos-lora/pair.key`도 읽으며, 이것들이 없으면 시작하지 않는다. GPSD는
스트림의 의존성으로 함께 시작된다. 무인 부팅에는 사용자 서비스에 lingering이
필요하다. 빌드나 패키징만으로는 어떤 서비스도 설치, 활성화,
재시작하지 않는다.

## LoRa와 상태

센서 스트림은 [LoRa 운용](LORA.md)에 설명된 단방향 링크를 돌린다.
pi0805는 5초마다 새 GPS fix나 명시적인 no-fix 보고를 보내고,
pi2305는 듣기만 한다. 애플리케이션 확인 응답은 없다. 장치별
UART 경로와 기존 공유 무선 키는 Pi마다 비공개 설정이다.
LoRa UART는 이 프로세스만 맡는다.

예전 pi0805/pi2304 짝은 no-fix 통신을 보여 주었다.
2026-10-12 라이더 2 이전 뒤에, pi2305는 pi0805로부터 새 no-fix LoRa 보고를
받았고 `received_count`가 늘었으며 `sent_count=0`이었다.
유효한 좌표 전달은 아직 실제로 측정한 GPS fix가 필요하다. 현재 배선, 런타임
소유권, 검증은 상위 작업 공간의 `RASPI.md`를 본다.

스트림은 디스크에 상태를 두지 않는다. 기존 설치의 `src/gps.db`,
`~/.local/share/argos-jetstream/outbox.sqlite3`,
`~/.local/share/argos-gps-matcher/matches.sqlite3`는
제거된 SQLite 기록기, 포워더, 매처가 남긴 예전 데이터다. 아무것도 이를 읽지 않는다.
릴리스 산출물에 넣지 말고, 소유자의 허락이 있을 때만 지운다.

no-fix 보고, 없는 상대, 연결이 끊긴 레이더는 유효한 위치, 거리, 대상
측정을 뜻하지 않는다. 모든 장치에 전원을 넣은 뒤
[PI0805-SENSORS.md](PI0805-SENSORS.md)의 타임스탬프와 상태 점검을 쓴다.
