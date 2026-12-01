# C로 작성한 GPSD 리더

**한국어** · [English](README-GPSD.en.md)

구현: `gpsd_reader.c`와 `gpsd_reader.h`. 공식
**C libgps API**를 쓴다. 런타임은 Python을 쓰지 않는다. 운영 환경에서 이를 쓰는 것은
센서 스트림(`sensor_stream.c`)뿐이며, 측정 타입은
`gps_data.h`에 있다. 예전의 직접 시리얼/NMEA 리더는 제거되었고 Git 기록에
남아 있다(마지막으로 있던 커밋은 `2a47ddc`). 구현은
[GPSD Client HOWTO](https://gpsd.io/client-howto.html)와
[libgps reference](https://gpsd.io/libgps.html)를 따른다. 열고, JSON 스트리밍을 켜고,
기다리고 읽고, 유효성 마스크를 살피고, 스트리밍을 끄고, 닫는다.

이 리더를 함께 쓰던 SQLite/JSON 파일 기록기(`gps-recorder`, `gps-sensor-gpsd.service`)는
제거되었다. 마지막으로 있던 커밋은 `ae756f6`이다.

pi0805에서 이 프로젝트는 `/home/pi/argos-pi/src`다.
현재 UART 배선, 클린 빌드 점검, 버전 관리되는 서비스 재정의는
[단일 Pi 설정](../docs/PI0805-SENSORS.md)에 문서화되어 있다.

## pi0805에서 빌드

GPSD/libgps 3.25(Debian 3.25-5+deb13u2)와 libgps-dev는
`/home/pi/.local/share/argos-gps/gpsd/runtime` 아래에 풀려 있다. sudo나 시스템 패키지 변경은
필요 없었다. 컴파일된 실행 파일에는 그 libgps 디렉터리로의 rpath가 들어 있다.
GPSD가 수신기를 맡아야 한다(`argos-gpsd.service`). 스트림은
localhost 포트 2947로 GPSD에 연결하고 `GPSD_DEVICE`로 지정한 장치를 고른다.

데몬 런처 `gps-logger/run-gpsd`는 원래의 u-blox USB 경로를 쓴다.
pi0805에는 버전 관리되는
`config/pi0805/argos-gpsd.service.d/90-sensors.conf` 재정의가 필요하다:
`/dev/ttyAMA2`, 9600 baud, localhost 포트 2947의 읽기 전용 GPSD.
대체 Pi 5인 pi2305도 같은 GPSD UART 재정의를 쓴다. 그 라이더 2
신원, UWB 어댑터, 레이더 바인딩은 pi0805와 따로다.

직접 시리얼 폴백도, 컴파일 시점 백엔드 전환도 없다.
GPSD/libgps는 필수 빌드 의존성이다. libgps가 시스템 전역에 설치되어 있지 않으면
`GPSD_ROOT`(`make`용)가 사용자 로컬 libgps 설치를 고른다.

## 동작

`find-modules`는 시리얼 포트를 열거나 무선 명령을 보내지 않고
목록을 출력한다. UWB USB 신원은 `find_module.c`에
pi0805(시리얼 `5CDB259119`, 상대 `AA02`)와 pi2305(시리얼 `5CDB259220`,
상대 `AA01`)로 등록되어 있다. 남겨 둔 pi2304 프로필은 같은 USB 어댑터를 쓰던
이전 라이더 2 Pi 4를 설명한다. UWB 장치가 없거나 모호해도 GPS는 멈추지 않는다. LoRa 탐색은
설정된 UART만 보고하며, LoRa 서비스를 켜지 않는다.

- 어댑터는 보고를 계속 비우면서 1초에 샘플 하나를 돌려준다.
  데몬 연결은 2초마다 다시 시도하고, 끊긴 동안에는 유효하지 않은
  샘플을 돌려준다. 데이터 없이 잠깐 기다리는 것은 연결 실패가 아니다.
- no-fix 보고는 위치를 즉시 지운다. 3초 동안 새 TPV가 없으면
  모든 측정 플래그를 지운다. SKY나 관련 없는 장치로는 fix가 새로 고쳐지지 않는다.
- `gps_open`/`gps_stream(WATCH_ENABLE | WATCH_JSON | WATCH_DEVICE)`이
  선택된 장치를 구독한다. `gps_waiting`/`gps_read`가 버퍼링과 JSON 디코딩을 맡는다.
  소켓은 논블로킹이라, 멈춘 부분 패킷이 샘플링을 막지 못한다.
  공개 업데이트 마스크와 측정 필드는 매번 읽기 전에 지운다.
  libgps는 자기 비공개 수신 버퍼의 소유권을 유지한다. 관련 업데이트 마스크가 있고
  장치가 맞는 완전한 패킷만 측정 캐시를 갱신한다.
- 위도/경도는 도 단위이고, 속도는 m/s를 km/h로 바꾸며, 고도는
  `altMSL`만 쓴다. 선택 측정값은 업데이트 마스크와 유효하고
  유한한 값이 모두 있어야 한다. 기존 계약은 fix가 없으면 날짜/시각을 유효하지 않은 것으로 다룬다.
- `fix_quality`는 TPV status에서 매핑한 NMEA 호환 코드를
  유지한다. 알 수 없거나 대응하지 않는 상태는 0으로 남는다. 위성 수와
  HDOP는 SKY에서만 오며, 각 캐시는 3초 뒤 따로 만료된다.
  위성 수가 없으면 0으로, HDOP가 없으면 unknown으로 남는다.
  원시 GGA는 더 이상 어떤 필드도 덮어쓰지 않는다. 그래서 GSA가 없는 예전 녹화 데이터는
  원래의 직접 파서와 다른 위성 수를 낼 수 있다.
- 정상 종료 시 watch를 끄고 세션을 닫는다. 연결이 끊기면
  다시 연결하기 전에 모든 측정값을 지운다. 디코딩된 장치 비활성화 보고도
  캐시를 지운다. libgps 3.25는 예전 숫자 형식
  `activated: 0`을 디코딩하지 않는다. 그런 알림은 대신 3초 최신성
  시간 제한에 기댄다.
## 검증

하드웨어 없이 하는 점검을 빌드하고 실행한다:

```sh
make build/test-find-module build/test-gpsd build/test-uwb-sensor build/test-gps-protobuf
./build/test-find-module && ./build/test-gpsd
./build/test-uwb-sensor && ./build/test-gps-protobuf
```

네이티브 모듈/UWB 테스트는 실제 센서에 접근하지 않고 탐색, 소스 모호성,
USB 신원, 시리얼 조각화를 다룬다. 단위 점검은
libgps 변환과 유효성 마스크를 다룬다. 하드웨어 수신과 USB 뽑기/다시 꽂기는
다루지 않는다.
