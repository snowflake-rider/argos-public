> 2026-10-11 작업 공간 이전: 아래의 과거 W와 D 위치는 `~/Dropbox/Argos`로 통합되었다. 이 검토에서는 과거 맥락으로 두 위치의 구분을 그대로 둔다.

# Argos 단순화 검토

**한국어** · [English](SIMPLIFICATION_REVIEW-20261011.en.md)

2026-10-11 약 19:22–19:30 Asia/Seoul에 검토했다.
이 검토는 문서만 만들었다. 코드나 데이터를 제거하거나, 서비스를 다시 시작하거나,
브로커 설정을 바꾸거나, 배포/설정/시드 스크립트를 실행하지 않았다.

## 권고

배포 진입점과 데이터베이스 설정을 먼저 통합한다. 그다음
사용되지 않는 주소 가져오기 도구, 중복된 API 사본, 예전 호스트 쪽 브리지와
OSRM 도구, 보관된 센서 구현을 폐기한다. LocalCloud 제거는
작은 코드 이전으로 다룬다: 주 시작 스크립트와 녹화기에는 아직
그 디렉터리와 라이브러리에 대한 의존성이 있다.

이름만 보고 작업 공간 전체, `pilot`이라는 이름이 붙은 것, Python
센서 디렉터리 전체를 삭제하지 않는다. 그런 경로 중 여러 곳이 아직 라이브 서비스,
저장된 녹화, 빌드 의존성, 커밋되지 않은 작업을 갖고 있다.

## 범위와 소스 위치

프로젝트 코드를 담은 서로 다른 디렉터리가 두 개 있다. 심볼릭 링크가 아니다:

- **W**, 이 작업 공간:
  `/Users/alexpereira/Library/CloudStorage/Dropbox/Iot-Project-Prototype/Argos`
- **D**, 여러 배포가 쓰는 다른 작업 공간:
  `/Users/alexpereira/Library/CloudStorage/Dropbox/Argos`

W의 주요 구성 요소 여섯 개 전부, D의 대응 소스, Docker Compose
라벨과 마운트, Argos LaunchAgent, `argosctl`을 통한 두 Pi, 선택한
읽기 전용 systemd 속성, PostgreSQL 도착 시각, JetStream 컨슈머
메타데이터를 살펴보았다. 소스 파일 해시를 비교해 동일한 사본과
갈라진 구현을 구분했다. 중복된 애플리케이션 코드에 대한 결론에서는 의존성,
빌드 산출물, 녹화를 제외했다.

실행 중인 중앙 API의 Python 모듈 여덟 개는 D/mac-server/api와 정확히 일치했다.
W/argos-pi는 처음에는 깨끗했지만 검토 중에 변경이 생겼다. 두 Pi
체크아웃, W/argos-stm32, D/iphone/Argos에는 커밋되지 않은 변경이 있다. 체크아웃을
맞추거나 보관하기 전에 그 변경을 보존한다. 이것은 스냅샷이며,
그 디렉터리들이 더는 바뀌지 않는다는 주장이 아니다.

## 보존할 라이브 경로

```mermaid
flowchart LR
  GPS[Pi GPSD] --> Recorder[C recorder and local SQLite]
  Recorder --> History[C forwarder and durable outbox]
  History --> NATS[NATS JetStream on Mac]
  NATS --> Ingest[GPS ingestion]
  Ingest --> DB[PostgreSQL argos]
  Recorder --> Matcher[Pi matcher and Mac OSRM]
  Matcher --> NATS
  NATS --> Matched[Matched ingestion]
  Matched --> DB
  GPS --> Live[Immediate live GPS publisher]
  Live --> NATS
  NATS --> API[Central API]
  DB --> API
  API --> iOS[Native iOS application]
  PiAPI[Pi GPS and team API] --> iOS[iOS application]
```

원시 기록, 즉시 라이브 값, 추론된 매칭 위치는 계약이
서로 다르다. 그냥 합치거나 삭제할 수 있는 중복 파이프라인이
아니다. 기존 outbox, 커밋 후 확인 응답 동작, 식별 키,
값 누락 의미, 명시적인 추론/합성 라벨을 유지한다.

## 발견 사항, 정리 순서대로

### 1. P1 — 배포 경로가 나뉘어 있고 일부는 더는 존재하지 않는다

실행 중인 컨테이너 10개의 Compose 라벨이 W 아래의 없는 파일을 가리킨다:
NATS 브로커와 수집 서비스 네 개, PostgreSQL, Adminer, Grafana,
Grafana Cloud PDC, 영상 녹화기. 이들의 설정은 이제 D에 있다.
Grafana에는 원본
W/mac-server/grafana/provisioning 소스가 없는 bind 마운트도 있다.
지금 프로세스가 돌고 있다고 해서, 기록된 경로로 이 컨테이너들을 다시 만들 수
있다는 뜻은 아니다.

설치된 LaunchAgent 세 개가 없는 경로를 참조한다: `com.argos.gps-sensor-sync`,
`com.argos.haproxy`, `com.argos.lora-from-stm32-sync`. GPS 동기화 작업은
종료 상태 2로 로드되어 있었고, HAProxy는 아직 실행 중이었다. HAProxy 설정에는
웹캠 수신도 들어 있으므로, LocalCloud 프런트엔드를 폐기한다고 해서
서비스 전체를 제거할 근거가 되지는 않는다.

**변경:** 구성 요소마다 관리할 소스 위치를 하나 정하고, 중복을 삭제하기 전에
Compose, LaunchAgent, 문서 경로를 맞춘다.
그 이동 동안 Docker 프로젝트 이름, 외부 볼륨 이름, 네트워크는 그대로 유지한다.
사용되지 않는 GPS/LoRa 동기화 작업은 남은 소비자를 확인한 뒤 따로
폐기한다. 정리를 이유로 스택 전체를 다시 시작하지 않는다.

증거: 런타임 Docker/LaunchAgent 검사; D/mac-server/haproxy/haproxy.cfg
13–41행; D/mac-server/api/compose.yaml; W/mac-server/matched-ingest/compose.yaml.

### 2. P1 — API 사본 세 개가 같은 이름으로 서로 다른 동작을 배포할 수 있다

라이브 API는 D/mac-server/api이며, 라이브 GPS, 센서, 경로 탐색, 팀, 주행
기능을 갖고 있다. W/mac-server/api와 W/argos-stm32/api는 예전 사본이다. 두 W
사본은 동일한 파일 12개를 공유하지만 애플리케이션/저장소 코드, 테스트, OpenAPI,
문서를 포함해 갈라진 파일이 8개 있다. 두 사본의 Compose 프로젝트
이름이 아직 `argos-api`이므로, 예전 사본을 배포하면 같은 서비스를 대상으로 한다.

W/argos-stm32/api/argos_api/store.py:39는 상태 점검에서 아직 `geo.road_addresses`를
조회하고, 55행은 `geo.lookup_road_address`를 호출한다. 그 사본은
완료된 `geo` 제거와 호환되지 않는다. 현재 실행 중인 API에는
두 의존성 모두 없다.

**변경:** 현재 배포된 API 구현을 유지하고, 쓸모 있는
테스트/문서를 그쪽에 합친 뒤, 대체된 API 배포본 두 개와
그 배포 명령을 제거한다. STM32 문서가 중앙 API에 의존하도록 고친다.
펌웨어에는 그 서버의 자체 사본이 필요 없다.

### 3. P1 — 데이터베이스 설정과 테스트가 하나의 현재 스키마를 설명하지 않는다

- W/mac-server/postgres와 W/argos-stm32/postgres에는 동일한 SQL
  파일 다섯 개가 있다: 원래의 설정 파일 세 개와 마이그레이션 001/002.
- D/mac-server/postgres/apply-schema.sh:4는 원래 설정 파일만 적용한다.
  `sql/setup.sql:14`와 `:39`는 폐기된 `public.sessions`와
  `public.gps_points` 테이블을 만든다. 일상적으로 다시 적용하면 그 빈
  테이블이 되살아날 수 있다. 새로 설정해도 W의 이후 마이그레이션에 있는 현재 app 뷰와
  매칭 기록이 모두 설치되지는 않는다.
- D/mac-server/db-viewer/setup.py:46은 아직 삭제된
  `argos_pubsub_pilot` 데이터베이스에 접근 권한을 준다. 새 로그인 기본값과 README도
  그 데이터베이스를 가리킨다. 다시 프로비저닝하면 라이브 `argos` 뷰어를 일관되게
  설정하지 못하고, 없는 데이터베이스에서 실패한다.
- W/mac-server/api/tests/test_api.py:76은 모든 `migrations/*.sql`을 사전순으로
  실행한다. 그러면 이제 `003_matched_points.down.sql`이 대응하는 정방향
  마이그레이션보다 먼저 선택된다. 일회성 `005` 정리도 선택되는데,
  이는 데이터베이스 이름 `argos`와 기존 `geo` 객체를 요구한다. 그런
  가정은 일회용 API 테스트 데이터베이스에 맞지 않는다.

**변경:** 권위 있는 SQL 트리 하나와 명시적인 정방향 마이그레이션
선택을 유지하고, 롤백/일회성 유지보수 스크립트를 새 설정과 분리하고,
뷰어 프로비저닝과 API 테스트 픽스처를 현재 모델에 맞게 고친다.
적용된 마이그레이션 기록과 복구 기록은 보존한다. 라이브 배포 경로를 바꾸기 전에
격리된 데이터베이스에서 새 설정을 검증한다. 위의 테스트
선택 문제는 입력을 읽고 나열해서 확인했다.
데이터베이스를 바꾸는 통합 테스트 묶음은 이 검토 중에 실행하지 않았다.

### 4. P1 — 파괴적인 시연 시더를 폐기한다

W/mac-server/postgres/demo/seed_ilsan_demo.py:21은 명시적인 교체
플래그를 요구하지만, 22행에서 대상 기본값이 라이브 `argos` 데이터베이스다. 63–65행은
합성 세션을 삽입하기 전에 모든 GPS 포인트, 배치, 세션을 삭제한다. 이것은 일회성
시연 도구였으며 일반적인 운영 작업으로 남아 있어서는 안 된다.

**변경:** 실행 가능한 교체 워크플로를 폐기한다. 그 데이터셋,
합성 출처, 검증 기록, 복구 백업은 보존한다. 반복 가능한
시연 데이터 불러오기가 아직 필요하다면 명시적으로 격리된 대상을 요구한다. 이는
라이브 DB에 이미 보관된 합성 행을 삭제하라는 권고가 아니다.

### 5. P2 — 멈춘 주소 가져오기 기능을 그 호출자와 함께 제거한다

W/argos-stm32/address-data에는 멈춘 도로명주소(Juso)/행정구역 경계
가져오기 도구와 스키마 설치 도구가 있다. `schema.sql:4`는 `geo`를 다시 만들고, 예전 STM32
API 테스트는 `api/tests/test_api.py:78`에서 이를 명시적으로 불러온다. 라이브 API는
더는 이를 쓰지 않으며, 제거할 때 테이블은 비어 있었다.

**변경:** 이 기능을, 폐기된 geo 의존 API 사본/테스트 및
README 설치 안내와 함께 제거한다. STM32 펌웨어와
별도의 NAVER 역지오코딩 프로젝트는 보존한다: 후자는 사용자 선택으로
멈춰 있을 뿐이며, STM32의 기본 Makefile은 아직 그 펌웨어/protobuf 파일을 컴파일한다
(`Makefile:6–7,27–41`). 멈춤은 폐기와 같지 않다.

### 6. P2 — 두 의존성을 분리하면 LocalCloud 코드를 제거할 수 있다

> 2026-10-12 완료: `mac-server/localcloud`, Pub/Sub 파일럿 컨슈머,
> 녹화기의 LocalCloud/Pub/Sub/레거시 NATS 어댑터, HAProxy LocalCloud
> 프런트엔드를 제거했다. `start.sh`는 이제 `ingest/.venv`를 쓴다. spool 볼륨,
> 저장 접두사, `argos-localcloud-data` 볼륨은 건드리지 않았다.

주 배포는 JetStream, TCP 영상 수신, 파일 시스템
녹화를 쓴다. Docker 목록에 LocalCloud 컨테이너는 없었다. 남은
파일럿 코드에는 D/mac-server/localcloud, ingest/argos_ingest/pubsub_pilot.py,
ingest/Dockerfile.pubsub, requirements-pubsub.txt가 있다. LocalCloud의 verify.py:20은
아직 폐기된 `argos_pubsub_test` 데이터베이스를 다시 만든다.

구체적인 걸림돌 두 개 때문에 이를 한 번에 모두 삭제할 수 없다:

1. D/mac-server/start.sh:4–6은 주 NATS 설정에 `localcloud/.venv/bin/python`을
   쓴다. 그 환경/진입점을 먼저 옮긴다.
2. D/mac-server/video-ingest/recorder.py:19,22–24는 활성 백엔드가 파일 시스템/JetStream일
   때도 레거시 수신 모듈과 Google SDK를 가져온다. 그 패키지를 빼기 전에 사용되지 않는
   어댑터와 그 import/테스트를 함께 제거한다.

공유 `argos_ingest` 디코더, 저장소, JetStream 컨슈머, 이벤트
컨슈머는 유지한다: 라이브다. 파일 시스템 저장/재시도 동작과 TCP 영상
전달 테스트도 유지한다.

**데이터 경계:** 실행 중인 녹화기는 외부 볼륨
`argos-pubsub-pilot_video-spool`을 마운트하고(video-ingest/compose.yaml:31–34), recorder.py:29는
아직 `argos-video-pilot`을 저장 키 접두사로 쓴다. 어느 이름도 버려도 되는
데이터라는 증거가 아니다. 별도로 검증된 데이터 이전/보존 결정이 있기 전까지
이 식별자, 녹화, 예전 LocalCloud 데이터 볼륨을 보존한다.

### 7. P2 — 예전 구현을 활성 빌드 경계 밖으로 보관한다

| 후보 | 증거와 제거 조건 |
|---|---|
| W/argos-pi/src/archived | README와 xmake 설정에서 시리얼/GGA 리더가 컴파일되지 않는다고 나온다. GPSD가 활성 리더다. 소스 기록을 보존한 뒤 오래된 참조와 함께 제거한다. |
| W/argos-pi/archived/dashboard-osrm-pi-1 | 센서 패키지에서 제외된 보관된 UI. 검색한 현재 소스에서 활성 빌드 의존성은 찾지 못했다. 삭제 전에 고유한 과거 검증 기록이 있으면 보존한다. |
| W/argos-pi/refactor-bin/uwb_sensor.py | 폐기된 구현이지만 tests/test_uwb_sensor.py가 이를 직접 가져온다. 같은 정리에서 그 테스트를 폐기하거나 옮긴다. |
| W/mac-server/stm32-bridge와 W/argos-stm32/bridge | 둘 다 사용되지 않음을 확인한 뒤 2026-10-11에 제거했다. 두 구현, 그 하드웨어 검증 기록, 휴면 LaunchAgent는 [STM32.md](STM32.md)에 문서화된 비공개 복구 아카이브에 보존되어 있다. |
| W/mac-server/osrm 배포/빌드 스크립트 (2026-10-12 폐기; 픽스처 도구는 argos-osrm으로, 채널 프로비저닝은 mac-server/nats로 옮겼다) | README가 활성 D/argos-osrm 프로젝트를 가리킨다. 픽스처 생성 의존성, 지도 출처, 배포 증거는 보존하고, 대체된 Pi 로컬 배포 명령은 폐기한다. |
| D/camera-stream, D/rear-radar, D/jetson-yolo/telemetry | 지금은 W/argos-pi나 W/argos-nano가 소유한 코드의 사본을 담고 있다. 예전 소스 배포본을 보관하기 전에 바뀐 파일과 설치 프로그램 참조를 맞춘다. 모델 바이너리/환경과 기기별 빌드 산출물은 따로 보관한다. |
| D/iphone/Argos | 예전 iOS 소스 사본. 비교한 Swift/Python/YAML 파일 중 17개가 W/argos-ios-navigation-optics와 일치했고 18개가 달랐다. 커밋되지 않은 작업이 있으므로 보관하기 전에 맞춘다. |

`gps-logger/`를 통째로 제거하지 않는다: 활성 GPSD 유닛이 아직
`gps-logger/run-gpsd`를 호출하고, 실행 중인 Pi iPhone API의 소스 데이터 경로가
예전 로거 위치 아래에 있다. 로컬 데이터와 그 API SQLite 데이터베이스에는
별도의 보존 계획이 필요하다. Python 로거 구현은 따로
폐기할 수 있다. 그 예전 `gps-sensor.service`는 pi0805에서는 비활성이었고
pi2304에는 없었다.

### 8. P2 — iOS 계약을 보존한 뒤에만 시뮬레이션을 통합한다

W/mac-server/argos-sensor-sim과 W/argos-ios-navigation-optics/tools/argos-sim은
모델, 명령, 포트가 서로 다른 겹치는 호스트 시뮬레이션을 구현한다. iOS 도구는
UI 테스트가 쓰는 `/sim/phone`, 팀 공유 임대, 경로 픽스처를 제공한다.
바이트 단위로 같은 중복이 아니다.

**변경:** 기존의 표준 호스트 시뮬레이터를 목표로 삼아,
남은 필수 계약/픽스처를 추가한 뒤, iOS 구현을
그 CLI를 얇게 호출하는 것으로 바꾼다. 격리된 `sim.*` 발행 경계와
합성 라벨을 유지한다. 센서 회귀 테스트를 “파일럿 코드”라는 이유로 제거하지 않는다.

## 유지하거나 신중하게 이전할 것

- **당분간 두 레이더 구현 모두:** pi0805는 Python 수신기를,
  pi2304는 C 수신기를 실행한다. Python을 제거하려면 실제 기기 이전과
  새 레이더 데이터 검증이 필요하다. 기기마다 BLE 소유자는 여전히 하나뿐이어야 한다.
- **두 Pi GPS API 모두:** 실행 중이며 iOS 클라이언트의 계약이다.
  중앙 API가 있다는 이유로 그 별도의 저장소/가져오기 도구를 삭제할 수는 없다.
- **Pi 비전 수신기와 Nano 소스:** 수신기는 pi0805에서 활성 상태다.
  공유 nanopb 스키마/코덱 사본은 빌드/프로토콜 의존성이지,
  서비스 중복의 증거가 아니다. 스키마 동등성과 아키텍처별 빌드를 유지한다.
- **세 번째, 과거의 GPS 컨슈머:** ARGOS_GPS에는 보관된 메시지 872개와
  대기/확인 대기 메시지 0개가 있었다. 가능한 모든 발행자를 확인하고
  보관된 메시지를 보존한 뒤에야 폐기 후보가 된다. 두
  라이더 컨슈머는 서로 다른 subject를 처리하므로 남아 있어야 한다.
- **백업, 로컬 녹화, outbox, 매처 상태:** 주변 도구나 폴더를 보관하더라도
  이것들은 유지한다. 이름만 보고 Docker 볼륨을 정리하지 않는다.
- **명시적으로 유지된 레거시 전송 대상:** 제거하기 전에 빌드 플래그와
  Pi 저장소의 보존 지침을 맞춘다.

## 제안하는 구현 묶음

1. 구성 요소마다 소스 위치 하나를 기록/정리하고 오래된 실행/설정
   참조를 고친다. 현재 데이터베이스 설치/테스트 경로를 하나로 정한다.
2. 폐기된 geo 가져오기 도구, 오래된 API 배포본, 라이브를 대상으로 하는
   시연 시더를 폐기한다. 쓸모 있는 테스트와 기록은 소유 프로젝트에 보존한다.
3. 보관된 리더/UI와 중복된 호스트 배포 스크립트를 제거하고,
   참조하는 테스트/문서를 같은 묶음에서 고친다.
4. 주 시작을 LocalCloud에서 분리하고, 녹화기 어댑터를 단순화한 다음,
   영구 저장소를 보존한 채 파일럿 런타임 코드를 폐기한다.
5. 추가 단순화가 여전히 변경할 가치가 있을 때에만 시뮬레이터를 통합하고
   남은 레거시 기기 구현을 이전한다.

런타임에 영향을 주는 묶음마다 그 뒤에 두 라이더의 데이터베이스 도착,
JetStream 대기/확인 상태, API 읽기와 상태, 센서 신선도, 그리고 영향을 받는
클라이언트 계약을 검증한다. 배포 밖의 코드만 제거하는 경우에는 운영 환경을
다시 시작하지 않고 영향을 받는 빌드/테스트를 실행한다. 모든 배포는
원본 데이터베이스/outbox, 기존 컨슈머 식별자, 복구 산출물을 유지해야 한다.

## 관측된 상태와 한계

- 19:24:59에 PostgreSQL에는 사용자 1의 포인트 18,483개와 사용자 2의 7,500개가 있었다.
  19:30:20에는 그 수가 18,804와 7,820으로 늘었고, 최신 도착은
  각각 약 0.37초와 0.61초 전이었다. `app.location`은 26,624행을 돌려주었다.
- 두 Pi의 녹화기, GPSD, 기록 발행기, 라이브 발행기, 매처가 모두
  활성 상태였다. `argosctl`은 두 기기 모두 새 GPS 샘플이 있지만 **fix는 없다고**,
  그리고 UWB/레이더 스냅샷은 새롭다고 보고했다. fix 없음은 전송 실패도 아니고
  유효한 좌표의 증거도 아니다. 로컬 발행기 체크포인트 공백은 0이었다.
- 19:28:26에 점검한 GPS JetStream 컨슈머 세 개 모두 대기 0개,
  확인 대기 0개를 보고했다. 이것은 관측일 뿐, 정확히 한 번 전달된다는 주장이 아니다.
- 중앙 API `/health`와 Adminer는 19:30:20에 HTTP 200을 돌려주었다. `geo`는 여전히
  없었다. 매칭 기록은 앞선 스냅샷에서 이벤트 482개 / 포인트 344개였고,
  마지막 수신은 19:09:15였으므로, 이 검토는 fix 없는 기간 동안의 새 매칭 위치를
  주장하지 않는다.
- 종단 간 카메라 캡처, Nano 추론, 멈춘 STM32 피드, 실제 iOS
  세션, 클라우드 대시보드, 외부 워커는 시험하지 않았다. 런타임 소유가 확인되지 않은
  그 구성 요소들은 조건부 정리 항목으로 남는다.
- 이것은 중복/폐기 검토이지, 완전한 정확성이나 보안
  감사가 아니다. 데이터를 바꾸는 통합 테스트나 배포 스크립트는 실행하지 않았다.
