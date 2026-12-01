# Argos STM32

**한국어** · [English](README.en.md)

사용자 1과 2의 최신 GPS 위치와 NAVER 주소를 Wi-Fi로 요청하고, nanopb로 디코딩해
한글을 표시할 수 있는 TFT에 그리는 NUCLEO-F411RE 펌웨어다. DHT11과 조도 센서 표시도
계속 동작하며, 폴링할 때마다 최신 측정값을 `app.environment`용으로 Mac에 보고한다
([STM32.md](../../docs/hardware/STM32.md) 참고).

```text
PostgreSQL → Argos read API → Mac reverse-geocoding API ↔ NAVER Maps
                                      ↓ HTTP / Protobuf
                                ESP-01 → STM32 TFT
```

실제로 쓰는 서버는 별도의 형제 디렉터리
[reverse-geocoding](../../server/reverse-geocoding/README.md)이다. 보드는 두 사용자를
10초마다 폴링하고, 5초마다 주소 화면과 GPS/속도 화면을 번갈아 보여 준다. LIVE, STALE,
NO DATA, NO FIX, OFFLINE 상태는 명시적으로 구분해 표시한다. 주소 조회 실패는 GPS
가용성과 별개로 표시한다. 전국 주소 데이터 가져오기는 중단했다. NAVER 결과는 현재
응답과 표시에만 쓰고 PostgreSQL에 저장하지 않는다.

시작·중지 명령, 서비스 상태, GPS 타이밍은 워크스페이스의
[STM32 운영 안내](../../docs/hardware/STM32.md)를 읽는다. Mac에서는 `stm32ctl start`,
`stm32ctl stop`, `stm32ctl status`를 쓰며, 실행 파일은
[tools/stm32ctl](tools/stm32ctl)이다. 이 명령은 기존 Mac 피드를 제어할 뿐이라
펌웨어를 다시 굽지 않아도 된다.

## 구성

- `Core/`, `Drivers/`, 링커 스크립트와 CubeIDE 파일: 펌웨어.
- `Makefile`: 이식 가능한 ARM GCC 빌드.
- `tools/`: 한글 폰트 생성기와 폰트 라이선스.
- [ARGOS.md](ARGOS.md): 하드웨어, 빌드, 플래시 방법.
- [Reverse API README](../../server/reverse-geocoding/README.md): NAVER 등록, API, 서비스 설정.

## 빌드와 테스트

[config/argos_private.h.example](config/argos_private.h.example)을 바탕으로
`~/.config/argos/stm32/argos_private.h`를 만들고 자신의 Wi-Fi 자격 증명을 넣는다.
형제 API의 설치 스크립트를 실행하면 호스트와 장치 전용 읽기 토큰이 담긴
`~/.config/argos/stm32/argos_reverse_private.h`가 준비된다. NAVER와 데이터베이스 API
자격 증명은 Mac에만 둔다.

```sh
python3 ../../server/reverse-geocoding/tools/install.py --bind 172.30.1.50
make -j4 CROSS_COMPILE=arm-none-eabi- BUILD_DIR="$HOME/.config/argos/stm32/build-reverse"
cd ../../server/reverse-geocoding
uv run --with-requirements requirements.txt python -m unittest discover -s tests -v
```

펌웨어 산출물의 기본 위치는 `~/.config/argos/stm32/build/`다. 자격 증명이 들어 있으므로
비공개로 두어야 한다. 생성된 바이너리, 비공개 설정, IDE 캐시, 원본 파일 백업은 Git에서
제외한다.

기본값은 `REVERSE_API=1`이다. 이식 가능한 Makefile은 형제 프로젝트의 HTTP 파서, 생성된
메시지, nanopb 런타임을 포함한다. 새 연동에는 이 Makefile을 쓴다. CubeIDE가 생성한
빌드에는 이것들이 들어 있지 않다.

## 장치 API

- STM32: `GET http://172.30.1.50:8768/v1/locations/latest?format=protobuf`
- 사용자 1 JSON: `GET http://172.30.1.50:8768/v1/locations/latest?user_id=1`
- 사용자 2 JSON: `GET http://172.30.1.50:8768/v1/locations/latest?user_id=2`

이 요청에는 `Authorization: Bearer <ARGOS_REVERSE_TOKEN>`이 필요하며, 비공개 펌웨어
헤더에 이미 들어 있다. 범용 Argos GPS API는 여전히 localhost 8767과
`https://argos-web-api.example-tailnet.ts.net`에서 돌고, reverse 서비스는 루프백으로 이를
읽는다. 그 별도 API는 [해당 문서](../../server/api/README.md)를 본다.

ESP-01 연결은 신뢰하는 로컬 LAN에서 인증된 HTTP를 쓴다. Mac을 깨어 있게 하고
Docker/API를 실행해 두며, 포트 8768은 그 LAN 안에서만 열어 둔다.

## 검증

2026-10-11에 연결된 NUCLEO-F411RE에서 펌웨어를 빌드하고 기록하고 검증했다. UART로
포트 8768에 대한 요청과, 실제 NAVER 결과가 담긴 두 사용자 데이터의 nanopb 디코딩 성공을
확인했다. 호스트 테스트 19개가 API와 C 디코더를 다루며, 조각난 HTTP 429 응답도 포함한다.
서버가 바쁘다는 응답을 받으면 보드는 TCP 연결을 유지한 채 2초 뒤 다시 시도한다.
사용자 1은 현재 오래된 시연용 데이터와 성공한 지번 주소 결과를 갖고 있다(이 지점에
대해 NAVER가 도로명 주소를 돌려주지 않았다). 사용자 2는 저장된 GPS 데이터가 없다.
마지막 플래시 뒤 처음에는 ESP가 응답을 멈췄고, STM32를 한 번 더 리셋하자 디코딩이 다시
반복적으로 성공했다. 실외에서 실시간 GPS 측위를 시험하거나 TFT 픽셀을 눈으로 확인한
것은 아니다.

제조사 드라이버 라이선스는 `Drivers/` 아래에 그대로 두었고, 폰트 라이선스는
`tools/OFL.txt`에 있다.
