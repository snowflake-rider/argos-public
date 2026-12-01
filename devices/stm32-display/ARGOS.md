# Argos GPS 연결

**한국어** · [English](ARGOS.en.md)

연결된 NUCLEO-F411RE에서 돌고 있는 프로젝트다. ESP-01 Wi-Fi로
`172.30.1.50:8768`의 Mac API에 연결해 10초마다
`/v1/locations/latest?format=protobuf`를 요청한다. 형제 디렉터리의
[reverse-geocoding](../../server/reverse-geocoding/README.md) 서비스는 기존
GPS API를 읽고 NAVER Reverse Geocoding에 질의해, 두 사용자를 하나의 메시지로
돌려준다. 보드는 nanopb를 디코딩하고, 한글 주소 화면과 GPS 좌표/속도 화면을
`LIVE`, `STALE`, `NO DATA`, `NO FIX`, `OFFLINE` 상태와 함께 번갈아 보여 준다.
GPS 화면은 첫 줄에 소수점 셋째 자리까지 자른 `위도`와 `경도`를, 둘째 줄에 km/h
단위의 `속도`를 보여 준다.

온도/조도 측정값은 보드에 표시되고, `app.environment`에 저장하도록 폴링마다 함께
보낸다(`&t10=…&rh=…&light=…`). NAVER 결과는 데이터베이스에 저장하지 않는다. 예전
PostGIS 주소 가져오기는 중단했고, 포트 8769의 예전 푸시 브리지는 폐기 후 제거했다.

Wi-Fi, 서버, 장치 로그인 설정은
`~/.config/argos/stm32/argos_private.h`에 있다. 이 헤더는 일부러 이 소스 폴더
밖에 둔다. CubeIDE C include 경로와 이식 가능한 Makefile이 그 디렉터리를
참조한다. reverse 서비스 설치 프로그램은 API 호스트, 포트, 전용 장치 토큰을 담은
`~/.config/argos/stm32/argos_reverse_private.h`도 만든다. 이것이 예전 브리지
목적지를 덮어쓴다. 두 헤더 모두 비공개로 유지한다. NAVER 키는 Mac에만 둔다.

## 이 Mac에서 빌드

```sh
make -s -j4 \
  BUILD_DIR="$HOME/.config/argos/stm32/build-reverse" \
  CROSS_COMPILE="$HOME/.local/share/nostos-toolchains/arm-15.3-extracted/Payload/bin/arm-none-eabi-"
```

다른 설치 환경에서는 해당 툴체인 접두사를 지정하거나 `arm-none-eabi-gcc`를
PATH에 넣고 `make`를 실행한다. `CONFIG_DIR`와 `BUILD_DIR`는 덮어쓸 수 있다.
기본값은 자격 증명이 들어간 ELF/BIN 파일을 Dropbox 밖의
`~/.config/argos/stm32/build`에 둔다. 생성된 IDE 빌드 디렉터리는 Git에서 제외된다.
새 nanopb 통합에는 최상위 Makefile을 쓴다. 먼저
`python3 ../../server/reverse-geocoding/tools/install.py --bind 172.30.1.50`을
실행한다.

## 식별된 보드에 플래시

현재 보드의 ST-Link 시리얼은 `066DFF3134584B3043124726`이다. 설치된 OpenOCD로
관리자 권한 없이 프로그래밍할 수 있다.

```sh
"$HOME/.local/share/nostos-toolchains/espressif-tools/tools/openocd-esp32/v0.12.0-esp32-20260424/openocd-esp32/bin/openocd" \
  -f interface/stlink.cfg -c 'transport select swd' -f target/stm32f4x.cfg \
  -c "adapter serial 066DFF3134584B3043124726; program $HOME/.config/argos/stm32/build-reverse/argos-stm32.elf verify reset exit"
```

다른 보드를 바꾸기 전에는 그 보드의 시리얼을 확인하고 그 보드 자체의 플래시를
보존한다. 이 보드의 원래 전체 플래시와 수정한 소스 파일의 원본은
`~/.config/argos/stm32/backups`에 저장되어 있다. `0x08000000`에
`flash-before-argos.bin`을 복원하면 Argos 이전 펌웨어로 돌아간다. 이때 예전 서버
목적지와 자격 증명도 함께 복원된다.

## 콘솔과 연결

콘솔: `/dev/cu.usbmodem21302`, 115200 baud. `status`는 Wi-Fi IP와 서버 연결을
출력한다. ESP-01은 38400 baud로 USART6 PC6/PC7에 배선되어 있고, 현재
`172.30.1.100`을 받는다. 장치는 전용 Bearer 토큰을 Mac의 읽기 전용 엔드포인트로
보낸다. 현재 LaunchAgent는 `com.argos.reverse-geocoding`이고, 운영 로그는
`~/.config/argos/reverse-geocoding/server.log`에 있다. UART는 NAVER 주소 텍스트를
기록하지 않고 디코딩 상태와 바이트 수만 출력한다.

전송은 기존의 신뢰할 수 있는 LAN 위에서 인증된 HTTP다. 모듈의 AT 1.7.4 펌웨어는
공개 HTTPS 호스트 이름에 필요한 SNI 명령을 지원하지 않았다. 범용 데이터베이스 API
자격 증명은 Mac에 남아 있다.

연결이 끊기면 캐시된 위치는 재시도 전에 `OFFLINE`으로 표시된다. 위치 응답이
25초 동안 성공하지 않아도 `OFFLINE`이 된다. 요청은 15초 뒤 시간 초과되고 다시
연결한다. 10초보다 오래된 저장 측정값은 `STALE`이며, 현재 위치로 해석하면 안 된다.

## 예전 방식 복구

reverse 이전의 전체 플래시는
`~/.config/argos/stm32/backups/flash-before-reverse-20261011-162945.bin`에
저장되어 있다. 원래 TCP 빌드 결과물은 2026-10-12에 삭제되었으며, 이 플래시 이미지로
복원한다. 예전 TCP 브리지 소스 디렉터리 두 개, 그 설정 템플릿, 휴면 상태의
`com.argos.stm32-bridge` LaunchAgent는 2026-10-11에 백업 후 제거되었다. 보관본에는
그 소스와 원래 하드웨어 증거가 보존되어 있다. 위치는
[STM32 운영 안내](../../docs/hardware/STM32.md)를 본다. 과거 TCP 방식으로 복구하려면 짝이 맞는 보관
서비스와 펌웨어가 필요하다. 현재 펌웨어는 reverse-geocoding HTTP 서비스를 쓴다.
