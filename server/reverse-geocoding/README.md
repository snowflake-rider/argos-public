# Argos 역지오코딩 API

**한국어** · [English](README.en.md)

사용자 **1과 2**의 최신 GPS 위치를 NAVER Maps Reverse Geocoding으로 보강해,
연결된 STM32가 화면에 그리게 하는 Mac HTTP 서비스다.

Mac에서 현재 상태는 `stm32ctl status`로 확인하고, 업데이트를 다시 시작하려면
`stm32ctl start`, 로그인 시 자동 시작까지 포함해 멈추려면 `stm32ctl stop`을 쓴다.
작업 공간의 [STM32 운영 가이드](../../docs/hardware/STM32.md)를 참고한다.

```text
PostgreSQL → existing GPS API (127.0.0.1:8767)
                     ↓
        argos-reverse-geocoding (172.30.1.55:8768)
                     ↔ NAVER Reverse Geocoding over HTTPS
                     ↓ HTTP + binary Protobuf, every 10 seconds
        ESP-01 Wi-Fi → STM32 nanopb decoder → Korean TFT
```

이 서비스는 Mac 브로커(`127.0.0.1:4222`)에도 `stm32-subscriber`로 구독해,
`argos.riderN.phone.gps`에서 받은 각 라이더의 최신 iPhone fix를 메모리에 둔다
([argos_reverse/phone.py](argos_reverse/phone.py)).
그 fix가 GPS API가 돌려준 포인트보다 나중에 측정되었으면 그 fix로 위치를 만든다.
GPS API는 여전히 폴링 때마다 조회한다. 구독은
`~/.config/argos/jetstream/stm32-subscriber.json`이 있을 때만 시작하며
(`server/nats/setup.py`가 만든다) 스스로 다시 연결한다. `/health`에
`phone_subscriber`가 표시된다.

Nanopb는 JSON이 아니라 **바이너리 Protobuf**를 디코딩한다. 이 API는
[같은 스키마](proto/location.proto)의 두 인코딩을 모두 제공하며, STM32는 Protobuf를 요청한다.
전국 도로명주소(Juso)/행정구역 경계 가져오기는 이 서비스에서 쓰지 않는다.

## 동작하는 LAN 주소

| 요청 | URL |
| --- | --- |
| 두 사용자, STM32 바이너리 | `http://172.30.1.55:8768/v1/locations/latest?format=protobuf` |
| 사용자 1, JSON | `http://172.30.1.55:8768/v1/locations/latest?user_id=1` |
| 사용자 2, JSON | `http://172.30.1.55:8768/v1/locations/latest?user_id=2` |
| 두 사용자, JSON | `http://172.30.1.55:8768/v1/locations/latest` |
| 상태 | `http://172.30.1.55:8768/health` |

모든 위치 요청에는 `Authorization: Bearer <ARGOS_REVERSE_TOKEN>`이 필요하다.
설치 프로그램이 이 전용 토큰을 비공개 STM32 헤더에 넣어 준다.
상태 엔드포인트는 토큰이 필요 없으며 NAVER 자격 증명이 설정되었는지 보고한다.
그 표시만으로 NAVER가 자격 증명을 받아들인다는 것이 검증되지는 않는다.

Mac과 ESP-01은 이 LAN을 공유해야 한다. 라우터에서 Mac의 주소를 예약하거나,
주소가 바뀐 뒤에는 설치 프로그램을 다시 실행하고 펌웨어를 다시 빌드한다.
이 서비스는 Tailscale Funnel이나 공개 호스트 이름으로 노출되지 않는다.

## NAVER Application 등록

2026-10-11에 완료했다: 애플리케이션 `Argos`에 Reverse Geocoding이 활성화되었고,
콘솔에서 대표 계정임을 확인했으며, 비공개 자격 증명을 쓴 실제 요청이 성공했다.
아래 단계는 다른 설치에서 설정할 때를 위한 것이다.

1. [NAVER Cloud 콘솔](https://console.ncloud.com/)에 로그인한다.
2. **VPC → Application Services → Maps**를 선택한다. 필요하면 **이용 신청**을 완료한다.
3. **Application 등록**을 선택하고, 이름을 `Argos`로 정하고, **Reverse Geocoding**을 활성화한다.
   GPS에서 주소를 찾는 데에는 정방향 **Geocoding** API가 필요 없다.
4. 등록을 마치고 애플리케이션의 **인증 정보**를 연다.
5. Client ID와 Client Secret을 아래 비공개 파일에 넣는다. 커밋하거나
   채팅에 복사하지 않는다:

   ```dotenv
   NAVER_MAPS_CLIENT_ID=<Client ID>
   NAVER_MAPS_CLIENT_SECRET=<Client Secret>
   ```

   파일: `~/.config/argos/reverse-geocoding/naver.env` (모드 `0600`).

자격 증명은 요청마다 다시 읽으므로 그 파일을 저장하기만 하면 된다. 서비스를
다시 시작하거나 펌웨어를 다시 플래시할 필요가 없다. 등록과 약관 동의는
계정 소유자가 완료한다. 현재 [Application 가이드](https://guide.ncloud-docs.com/docs/application-maps-app-vpc)를 참고한다.

요청은 현재 엔드포인트
`https://maps.apigw.ntruss.com/map-reversegeocode/v2/gc`로 가며, Client ID/Secret
헤더와 `coords=longitude,latitude`, `EPSG:4326`,
`orders=roadaddr,addr,admcode,legalcode`, `output=json`을 쓴다.
[공식 API 레퍼런스](https://api.ncloud-docs.com/docs/application-maps-reversegeocoding).

## Mac 서비스 설치 / 업데이트

사전 요구 사항: `uv`, Python 3.13, localhost:8767의 기존 Argos GPS API,
그리고 `~/.config/argos/api/api.env`에 있는 그 API의 `ARGOS_API_TOKEN`.

```sh
python3 tools/install.py --bind 172.30.1.55
```

설치 프로그램은 기존 키를 보존하고, 비공개 Python 환경을 설치하고,
Python 패키지를 Dropbox 밖에 배포하고, 사용자별 LaunchAgent
`com.argos.reverse-geocoding`을 시작한다. 서버 코드를 고친 뒤에는 다시 실행한다.

| 비공개 경로 | 용도 |
| --- | --- |
| `~/.config/argos/reverse-geocoding/naver.env` | NAVER 자격 증명, Mac에만 있음 |
| `~/.config/argos/reverse-geocoding/server.env` | 기기 전용 읽기 토큰 |
| `~/.config/argos/reverse-geocoding/db.env` | 삽입 전용 `argos_environment_writer` 비밀번호 |
| `~/.config/argos/stm32/argos_reverse_private.h` | 생성된 기기 호스트/포트/토큰 |
| `~/.local/share/argos/reverse-geocoding-venv/` | Python 의존성 |
| `~/.local/share/argos/reverse-geocoding-service/` | 배포된 애플리케이션 코드 |
| `~/.config/argos/reverse-geocoding/server.log` | 운영 오류/시작 기록만 |

로그인 시 자동 시작까지 포함해 서비스를 멈추려면:

```sh
stm32ctl stop
```

다시 시작하려면:

```sh
stm32ctl start
stm32ctl status
```

PATH 단축 경로가 없으면 이 디렉터리에서 `../../devices/stm32-display/tools/stm32ctl`을 쓴다.
이 명령들은 설치된 LaunchAgent를 재사용하며, 소스 변경을 배포하거나
펌웨어를 다시 빌드하지 않는다.

활성화되어 있으면 로그인할 때 다시 시작된다. 사용하는 동안 Mac을 깨어 있게 하고
Docker/GPS API를 실행 상태로 둔다. 포트 8768은 신뢰하는 LAN에서 인증된 HTTP를 쓴다.
기존 ESP-01 펌웨어는 NAVER HTTPS에 직접 연결하는 데 필요한 SNI를 쓸 수 없다.
NAVER와 데이터베이스 API 자격 증명은 Mac에만 남는다.

## 기기 센서 값

STM32는 위치 요청에 `t10`(섭씨 0.1도 단위, -400~800), `rh`
(0~100), 그리고 선택적으로 `light`(0~100)를 덧붙일 수 있다. 유효한
값은 `argos.app.environment`에 삽입되고, 그 밖의 값은 400을 돌려준다.
`db.env`가 없으면 값은 받아들인 뒤 버리고, 데이터베이스 실패는
위치 응답에 영향을 주지 않고 로그에 남는다. 설치 프로그램은
로그인을 만들며, `server/postgres/sql/schema.sql`에 포함된
`app.environment` 테이블이 필요하다.
`stm32ctl stop`으로 피드가 멈춰 있는 동안에는 설치 프로그램이 코드를 배포하지만
비활성화된 LaunchAgent를 시작하지는 못한다. `stm32ctl start`를 실행한다.

## 응답 계약

`schema_version=1`, UTC `generated_at`, `poll_after_ms=10000`, 그리고 `locations`.
각 위치에는 다음이 들어 있다:

- `user_id`, `state`, `has_fix`, `stale`, 선택적 `age_seconds`.
- 선택적 `point`: 원래 GPS 좌표, 시각, 세션/배치 식별자,
  속도, 방향, 고도, 위성 수, fix 품질, HDOP(있을 때).
- `address`: 제공자, 상태, 선택된 주소 종류, 도로명/지번 주소,
  행정/법정 구역, 건물 이름, 우편번호, 도로 이름/번호,
  시도, 시군구, 읍면동, 그리고 사용 가능한 코드.
- `display_text`: UTF-8 주소, 조회할 수 없으면 좌표.

사용할 수 없는 선택 필드는 생략한다. `batch_id`를 포함한 Protobuf JSON `uint64`는
JavaScript의 안전 범위를 넘는 정수를 보존하기 위해 **문자열**이다.
열거형은 JSON에서는 이름, 바이너리에서는 정숫값이다. 이 서비스는 GPS 좌표를
행정구역의 중심 좌표로 바꾸지 않는다.

주소 우선순위는 도로명 → 지번 → 행정구역 → 법정구역이다. NAVER가
모든 좌표에 대해 도로명/건물 주소를 돌려주지는 않는다. 구역 결과는
좌표를 포함하는 구역을 나타낼 뿐, 사용자의 건물을 나타내지는 않는다.

| GPS 상태 | 의미 |
| --- | --- |
| `LIVE` | 기록 시각이 10초 이내인 유효한 fix |
| `STALE` | 10초 이상 지난 유효한 fix, 시각을 모르거나 미래 시각인 fix |
| `NO_DATA` | 이 사용자에 대해 저장된 포인트가 없음 |
| `NO_FIX` | 기록은 있지만 쓸 수 있는 fix가 없음 |

NAVER 상태는 별도로 `OK`, `NO_RESULTS`, `NOT_CONFIGURED`,
`AUTH_ERROR`, `RATE_LIMITED`, `UPSTREAM_ERROR`, `NOT_REQUESTED`(fix 없음) 중 하나다.
NAVER가 실패해도 GPS 응답은 HTTP 200으로 유지된다. GPS 소스가 실패하면
HTTP 503을 돌려주며, 잘못된 `NO_DATA`를 돌려주지 않는다. 잘못된 요청은 400,
인증 누락/오류는 401, 겹치는 요청이나 1초 미만 간격의 요청은 429를 돌려준다.
STM32는 429 응답을 끝까지 읽어 비우고 같은 TCP 연결에서 2초 뒤 다시 시도한다.
성공 응답이 오면 10초 폴링으로 돌아간다. 알 수 없거나 반복된 쿼리 매개변수는 거부한다.
`HEAD` 요청은 NAVER를 조회하지 않는다. 쓰기 엔드포인트나 임의 좌표 조회
엔드포인트는 없다.

제공자 텍스트에는 명시적인 UTF-8 바이트 한도가 있다. `address.truncated`는
텍스트가 잘렸음을 나타낸다. 두 사용자에 대한 최대 바이너리 패킷 크기는 6,450바이트다.
nanopb는 정적 배열을 쓰며, Content-Length가 있는 조각난 HTTP 응답을 받아들이고,
chunked 전송이나 압축은 쓰지 않는다.

## STM32 빌드

`devices/stm32-display` Makefile은 이 폴더를 `../../server/reverse-geocoding`
(`REVERSE_API_DIR`)으로 읽는다. 설치 프로그램을 실행한 뒤:

```sh
cd ../../devices/stm32-display
make -j4 REVERSE_API=1 BUILD_DIR="$HOME/.config/argos/stm32/build-reverse" \
  CROSS_COMPILE="$HOME/.local/share/nostos-toolchains/arm-15.3-extracted/Payload/bin/arm-none-eabi-"
```

Wi-Fi 자격 증명은 `~/.config/argos/stm32/argos_private.h`에 남는다.
이 통합에서 지원하는 빌드는 이식 가능한 Makefile이다. CubeIDE가
생성한 빌드는 옆의 nanopb 소스를 자동으로 포함하지 않는다.
[하드웨어/플래시 안내](../../devices/stm32-display/ARGOS.md)를 참고한다.

두 패널이 5초마다 주소와 GPS 좌표/속도를 번갈아 보여 준다.
GPS 화면은 한국어 라벨을 쓴다: 첫 줄에 소수점 셋째 자리까지 자른 `위도`와 `경도`,
둘째 줄에 `속도`와 km/h.
주소 실패는 읽기 쉬운 한국어 메시지로 표시한다. GPS 신선도는 계속 보이며,
서버 업데이트가 없으면 보드가 `OFFLINE`으로 표시한다. 로컬 DHT11/조도 센서
값은 계속 동작한다. 현재의 오래된 시연 데이터를 실외의 실제 GPS fix로
착각하지 않는다. 사용자 2는 현재 저장된 데이터가 없다.

## 데이터 처리

서비스는 유효한 GPS fix마다 새로 NAVER를 호출하고, 그 결과는
현재 응답/화면에만 쓴다. NAVER 주소를 PostgreSQL, 디스크 캐시,
응답 로그에 넣지 않는다. 응답은 `Cache-Control:
no-store`를 쓴다. 이는 [Maps 약관](https://www.ncloud.com/policy/terms/maps)의
재사용/저장 제한을 따른 것이다. 원래 GPS 저장은
그대로다. fix 두 개와 10초 폴링으로 안정 운영하면 이 기기에서 하루
17,280건의 NAVER 요청이 발생한다. fix가 없으면 호출을 건너뛴다.
수동 요청과 재연결로 호출이 늘어날 수 있다.

## 2026-10-11 검증

- 주소/미정의 동작 sanitizer와 조각난 HTTP 429 처리를 포함해
  Python/C 호스트 테스트 19개가 통과했다.
- 인증된 LAN JSON 경로가 사용자마다 HTTP 200을 돌려주었고, 통합
  Protobuf 경로는 실제 NAVER 결과가 담긴 487바이트 메시지를 돌려주었다.
  인증 없는 위치 접근은 401을 돌려주었다.
- ST-Link `066DFF3134584B3043124726`에서 펌웨어를 프로그래밍하고 검증했다.
  최종 한국어 GPS 화면 이미지 크기는 230,128바이트, 정적 data/BSS는 RAM 128 KiB 중
  약 31 KiB.
- 실제 STM32 UART에서 `172.30.1.100`이 포트 8768로 연결하는 것을 확인했고,
  사용자 1 `STALE` / `OK` / `LOT`(화면 텍스트 UTF-8 47바이트)와
  사용자 2 `NO_DATA` / `NOT_REQUESTED`를 nanopb로 반복해서 디코딩했다.
- NAVER는 현재 사용자 1 좌표에 대해 도로명 주소 없이 지번 주소와
  행정/법정 구역 정보를 돌려주었다. 서비스는 올바르게
  지번 주소를 선택했다. 기반 포인트는 여전히 오래된 시연 데이터다.
- Mac API를 다시 시작하자 `OFFLINE`, 자동 재연결, 그리고
  다시 성공적인 디코딩이 이어졌다. 포트 8769의 이전 브리지는 나중에
  보관 후 제거되었다. 그 복구 기록은 [STM32 운영](../../docs/hardware/STM32.md)을 참고한다.
- 마지막 플래시 뒤 ESP가 처음에는 응답하지 않았다. STM32를 한 번 더
  리셋하자 Wi-Fi가 복구되고 주소 디코딩이 반복해서 성공했다.
- 48초 하드웨어 테스트에서 일부러 수동 사용자 2 요청을 보드 폴링과
  겹치게 했다: 429 응답 두 번이 2초 재시도 두 번을 일으켰고, 그 뒤
  연결 끊김이나 파서 오류 없이 디코딩에 성공했다. 테스트 동안 두 사용자 모두
  네 번씩 성공적으로 디코딩되었다.
- TFT 렌더링 코드는 보드에서 돌지만, 픽셀을 눈으로 확인하지는 않았다.
- SWD로 최종 보드의 화면 버퍼를 읽었다: `위도37.655 경도126.769`, 그다음
  `속도 8.3 km/h`. 이 줄들은 300픽셀 콘텐츠 너비 중 264픽셀과 156픽셀을
  차지한다. 사용자 2는 `GPS 데이터 없음`을 표시한다. 줄바꿈 처리기는 이제 명시적 줄바꿈을 따른다.
- 다른 Argos 디렉터리에서 한 재배포가 `/v1/gps/latest`를 제거했었다.
  활성 소스 `/Users/alexpereira/Library/CloudStorage/Dropbox/Argos/mac-server/api`에서
  `/v1/route`를 보존한 채 이를 복원했다. reverse-geocoding 서비스를 멈추기 전에
  두 사용자와 공개 상태 확인이 모두 200을 돌려주었다.

## 테스트 / 재생성

```sh
uv run --with-requirements requirements.txt python -m unittest discover -s tests -v
uv run --with nanopb==0.4.9.1 --with grpcio-tools==1.84.0 python tools/generate.py
```

테스트는 실제 DB에 쓰거나 NAVER를 호출하지 않고 합성 픽스처를 쓴다.
API 인증, 대체 동작, 신선도, 좌표 순서, UTF-8
한도, Python과 C 사이의 Protobuf 호환성을 다룬다. C 테스트는 실제
펌웨어 파서를 Clang AddressSanitizer/UndefinedBehaviorSanitizer로 컴파일해
조각난, 불완전한, 너무 큰, 형식이 잘못된 응답을 시험한다.
벤더링된 nanopb의 라이선스는 `firmware/nanopb/LICENSE.txt`에 보존되어 있다.
