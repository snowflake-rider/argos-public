# 00. Q&A defense 개요

Argos 발표 뒤 질의응답에서 코드를 근거로 답하기 위한 분석 문서 묶음이다. 컴포넌트마다 문서 하나가
있고, 이 문서는 읽는 순서, 전체 흐름, 여러 컴포넌트에 걸친 질문, 약점 목록을 모은다.

분석 기준은 이 저장소의 커밋 `d756fc2` 와 별도 저장소(`argos-pi`, `argos-ios`, `argos-stm32`,
`argos-osrm`)의 2026-10-12 작업 트리다. 소스를 읽기만 했다. 테스트 실행, Pi 접속, DB 접속,
컨테이너 확인은 하지 않았으므로 "실행 중인 시스템이 이 코드와 같다"는 것은 확인되지 않았다.

## 문서 목록

| 문서 | 범위 | 먼저 볼 절 |
| --- | --- | --- |
| [01. Pi 센서 스트림](01-pi-sensor-stream.md) | C 프로그램 `argos-sensor-stream`: GPS 발행, RAM 재시도 큐, 휴대폰 UDP | 핵심 흐름, 실패 시 동작 |
| [02. 브로커와 수집](02-broker-ingest.md) | NATS JetStream 스트림 3개, `argos-ingest` 수신·저장, SSH 터널 | 핵심 흐름, 예상 질문 |
| [03. 맵 매칭](03-map-matching.md) | `matcher.py`, OSRM `/match`, 수락 조건 | 핵심 코드, 한계 |
| [04. 데이터베이스](04-database.md) | 테이블, 세션 연결 트리거, 삭제 job, 역할 | 테이블 지도, 핵심 코드 |
| [05. 중앙 API](05-api.md) | Flask, 인증 두 가지, 주행 수명주기, 이력 | 엔드포인트 지도 |
| [06. iPhone 앱](06-ios-app.md) | SwiftUI, UDP 피드 수신, 세션 동기화, GPS 업로드 | 핵심 흐름, 실패 시 동작 |
| [07. 주변 서비스와 시험 도구](07-peripherals-and-tools.md) | `gps-api`, 표시등, STM32 피드, `sim-stack`, `argosctl` | 한 줄 요약, 문서와 다른 점 |

모든 문서는 같은 절을 쓴다: 역할과 경계, 파일 지도, 핵심 흐름, 핵심 코드, 설계 결정과 근거,
실패 시 동작, 한계와 알려진 문제, 문서와 다른 점, 예상 질문과 답변, 30초 답변.

준비 순서는 01 → 02 → 04 → 03 → 05 → 06 을 권한다. GPS 한 점이 지나가는 순서와 같고, 03 은
04 의 `is_raw` 와 세션 연결을 알고 읽는 편이 쉽다. 07 은 질문이 나올 때만 필요하다.

## 전체 흐름 한 장

```mermaid
flowchart LR
  subgraph Bike["자전거 (라이더마다 한 대)"]
    GPSD["gpsd<br/>1초마다 한 점"] --> Queue["argos-sensor-stream<br/>RAM 큐 2048건 / 4 MiB"]
    Other["UWB · 후방 레이더 · LoRa"] --> Feed["최신값 보관"]
    GPSD --> Feed
  end

  subgraph Phone["iPhone 앱"]
    Listener["NWListener<br/>UDP 8770"] --> Screen["주행 화면<br/>후방 레이더 경고"]
    Ride["주행 Start / Pause / Resume / Finish<br/>휴대폰 GPS 200점 배치"]
    History["History 화면"]
  end

  subgraph Mac
    Broker["NATS JetStream<br/>파일 저장 · 1 GiB · 1일<br/>중복 창 1200초"]
    Ingest["argos-ingest<br/>pull 1건 · 커밋 뒤 ack"]
    Matcher["matcher<br/>1초 폴링 · 연속한 두 점"]
    OSRM["OSRM<br/>/match/v1/bike"]
    DB[("PostgreSQL app.gps_points<br/>is_raw = true / false")]
    TS["Tailscale argos-web-api<br/>HTTPS 443 · Funnel 켜짐"]
    Caddy["Caddy :8767<br/>reverse proxy · round robin"]
    API["API 복제본 × 2<br/>Flask · 상태 없음"]
  end

  Queue -- "protobuf · MsgId · ack 대기 2초<br/>SSH 역방향 터널" --> Broker
  Feed -- "UDP JSON<br/>Tailscale 주소만" --> Listener
  Broker --> Ingest
  Ingest -- "INSERT is_raw=true<br/>트리거가 session_id 연결" --> DB
  DB -- "새 raw 점" --> Matcher
  Matcher <--> OSRM
  Matcher -- "INSERT is_raw=false" --> DB
  Ride -- "HTTPS · Google ID 토큰" --> TS
  TS -- "같은 네트워크 네임스페이스<br/>127.0.0.1:8767" --> Caddy
  Caddy -- "Docker DNS 로 복제본 조회(5초마다)<br/>번갈아 전달" --> API
  API <--> DB
  API -- "휴대폰 우선 · 빈 곳은 Pi<br/>매칭 점이 대체" --> History
```

경로는 셋이다. Pi 에서 Mac 으로는 GPS 만 가고, Pi 에서 휴대폰으로는 모든 센서의 최신값이 가며,
휴대폰과 Mac 사이에는 주행 명령·휴대폰 GPS·이력이 오간다.

| 구간 | 전달 방식 | 유실 가능 지점 | 중복 가능 지점 |
| --- | --- | --- | --- |
| Pi → 브로커 | 한 건씩 동기 발행, ack 까지 RAM 보관 | 큐 초과 시 새 메시지 폐기, 프로세스 재시작 시 미발행분 | 없음(브로커가 `MsgId` 로 1200초 창 안의 재전송을 버린다) |
| 브로커 → DB | durable pull, 커밋 뒤 ack | ingest 가 1일 넘게 멈추면 스트림 만료 | 커밋과 ack 사이 실패 시 같은 점이 새 행으로 저장 |
| Pi → 휴대폰 | UDP, 재전송 없음 | 모든 datagram(최신값만 의미가 있어 허용) | 앱이 `seq` 로 버린다 |
| 휴대폰 → API | HTTPS, 파일 큐 20,000점 | 큐 초과 | 응답만 유실되면 같은 배치가 두 번 저장 |
| DB 내부 | 주행 밖 점은 1분 뒤 삭제 | 일시정지 중의 점 포함 | — |

## 여러 컴포넌트에 걸친 질문

**1. GPS 한 점이 안테나에서 History 화면까지 가는 길을 설명하라.**
위 그림의 Pi → 브로커 → ingest → DB → matcher → API 순서다. Pi 가 gpsd 에서 1초마다 한 점을 읽어 protobuf 로 발행하고, `argos-ingest` 가
`app.gps_points` 에 넣으면 `BEFORE INSERT` 트리거가 측정 시각으로 주행을 찾아 `session_id` 를 채운다.
매처가 연속한 두 점을 OSRM 에 보내 `is_raw=false` 행을 덧붙이고, API 의 `history.py` 가 주행별로
읽어 준다. 근거: [01 핵심 흐름](01-pi-sensor-stream.md#핵심-흐름), [02](02-broker-ingest.md#핵심-흐름),
[04](04-database.md#핵심-흐름), [03](03-map-matching.md#핵심-흐름), [05](05-api.md#핵심-흐름).

**2. 데이터가 유실되거나 중복되는 경우는 언제인가.**
위 표가 답이다. 전달 보장은 구간마다 at-least-once 이고 exactly-once 인 구간은 없다. GPS 에는 DB
쪽 중복 제거 키가 없어서(`(point_id, received_at)` 만 기본 키) 재전달된 점은 그대로 한 번 더
남는다. 영상 클립 이벤트만 `(stream, sequence)` 로 거른다.

**3. 왜 Pi 는 GPS 만 Mac 으로 보내고 나머지는 휴대폰으로만 보내는가.**
후방 레이더 경고는 지연이 중요하고 Mac 을 거치면 터널·브로커·DB 가 경로에 들어온다. 그래서 Pi 가
휴대폰에 UDP 로 직접 보낸다. UWB·레이더·LoRa 를 Mac 에 저장하던 경로는 2026-10-12 에 제거됐다.
다만 지연을 실측한 자료는 저장소에 없다. 코드상 고정 지연은 레이더 전송 주기 500 ms 다.

**4. 보안 경계는 어디인가.**
- Pi → Mac: 브로커는 TLS 없이 Mac loopback 에만 열려 있고, Pi 는 SSH 역방향 터널로만 닿는다.
- Pi → 휴대폰: 평문 UDP 이지만 목적지가 `100.64.0.0/10`(Tailscale) 또는 루프백이 아니면 프로세스가 종료한다.
- 휴대폰 → API: 주행·업로드·이력은 Google ID 토큰, 나머지는 읽기 전용 공유 토큰.
- 약한 곳: `tailscale/serve.json` 의 `AllowFunnel: true` 로 API 가 공개 인터넷에서 닿고 요청 수 제한이 없다.

**5. 한 대가 죽으면 어떻게 되는가.**
- 브로커 또는 터널: Pi 가 RAM 큐에 쌓으며 1초 간격으로 재시도한다. 2048건(1초 주기면 약 34분)이 넘으면 새 점을 버린다.
- `argos-ingest`: worker 하나가 끝나면 프로세스가 종료 코드 1로 끝나고 Docker 가 다시 띄운다. 그동안 메시지는 스트림에 최대 1일 남는다.
- PostgreSQL: ingest 는 5초 뒤 재전달을 요청(`nak`)하고, API 는 503 `database_unavailable` 과 `Retry-After: 5` 를 준다.
- OSRM: 매처가 같은 쌍을 30번 미룬 뒤 건너뛴다. raw 점 저장에는 영향이 없다.
- API 인스턴스 하나: Caddy 가 실패를 본 뒤 10초 동안 그 인스턴스를 뺀다. 능동 헬스체크는 없다.
- Mac 전체: 단일 장애점이다. 저장과 조회가 모두 멈추고 휴대폰 UDP 경로만 남는다.

**6. 동시성은 어떻게 다루는가.**
Pi 는 센서마다 스레드 하나와 뮤텍스 하나다. ingest 는 asyncio 한 프로세스에서 동기 DB 호출을
`asyncio.to_thread` 로 넘긴다. ingest 와 API 는 같은 advisory lock `(8767, user_id)` 을 잡아 점 삽입과
주행 상태 변경을 라이더별로 직렬화한다. 앱은 `@MainActor` 클래스와 `async/await` 만 쓴다.

**7. 확장하면 어디가 먼저 막히는가.**
라이더가 코드 상수로 박혀 있다(`RIDERS = (1, 2)`, 스트림 이름, `iphone08`/`iphone23`). GPS 삽입은
advisory lock 하나로 직렬이고 consumer 는 한 건씩 처리한다. 부하 측정은 저장소에 없다.

**8. 무엇을 어떻게 테스트했는가.**
단위 테스트는 컴포넌트마다 있다(각 문서의 파일 지도). `sim-stack` 은 수정하지 않은 Pi 바이너리를
합성 센서 입력으로 돌려 Mac 파이프라인 전체를 격리 포트에서 시험한다. 검증되지 않은 것: 실제
주행 GPS 로의 맵 매칭과 이력(두 Pi 모두 실내라 fix 가 없었다), 실제 BLE 레이더, 지연·부하.

## 약점 목록 (먼저 말하는 편이 낫다)

| 약점 | 근거 문서 |
| --- | --- |
| 맵 매칭과 이력이 실제 주행으로 검증되지 않았다 | [03 한계](03-map-matching.md#한계와-알려진-문제) |
| API 가 Funnel 로 공개 인터넷에 열려 있고 요청 수 제한이 없다 | [05 한계](05-api.md#한계와-알려진-문제) |
| GPS 중복 제거가 없다(Pi 순번을 Mac 이 저장하지 않는다) | [02](02-broker-ingest.md#한계와-알려진-문제), [04](04-database.md#한계와-알려진-문제) |
| 일시정지 중의 GPS 점이 1분 뒤 삭제된다 | [04 한계](04-database.md#한계와-알려진-문제) |
| 재전달 한도가 없어 실패하는 메시지 하나가 라이더의 수집을 막을 수 있다 | [02 한계](02-broker-ingest.md#한계와-알려진-문제) |
| Pi 큐가 메모리뿐이라 재시작하면 미발행분을 잃는다 | [01 실패 시 동작](01-pi-sensor-stream.md#실패-시-동작) |
| 휴대폰 점이 매처 조회에서 빠질 수 있다(`received_at` 기준 차이, 재현하지 않음) | [03 한계](03-map-matching.md#한계와-알려진-문제) |
| 후방 레이더 경고가 화면 전용이고 패널 기본값이 꺼짐이다 | [06 한계](06-ios-app.md#한계와-알려진-문제) |
| 오프라인에서는 주행을 시작할 수 없다 | [06 실패 시 동작](06-ios-app.md#실패-시-동작) |
| `gps-api` 의 `/v1/rear-radar` 가 제거된 서비스를 호출한다 | [07 문서와 다른 점](07-peripherals-and-tools.md#문서와-다른-점) |
| rider 2 휴대폰 피드가 꺼져 있다 | `AGENTS.md` Open items |
| Mac 한 대가 단일 장애점이다 | 위 5번 |

## 저장소에 근거가 없는 질문

아래는 코드와 문서에서 이유를 찾지 못했다. 답을 직접 준비해야 한다.

- 왜 Pi 런타임이 C 인가 (`argos-pi/AGENTS.md` 에 규칙만 있고 이유가 없다).
- 왜 Kafka 나 MQTT 가 아니라 NATS JetStream 인가 (비교 기록이 없다).
- 왜 Pi 의 SQLite 저장을 없앴는가 ("Mac PostgreSQL 이 이력을 보관" 외의 동기).
- 매칭 임계값(15 m, 50 m, confidence 0.5, 15 m/s, 120초)을 어떻게 정했는가 ("이전 Pi 매처에서 이식" 뿐이다).
- API 인스턴스 2개, waitress 스레드 6개, DB 풀 4개를 고른 이유.
- 지연, 처리량, 배터리의 실측값 전부.

## 커밋되지 않은 변경과의 차이

메인 작업 폴더(`main`)에는 2026-10-12 현재 커밋되지 않은 변경이 28개 파일에 있다. 문서는 커밋된
코드를 따랐으므로 아래 세 가지가 다르다. 실행 중인 컨테이너가 어느 쪽인지는 확인하지 않았다.

| 항목 | 커밋된 코드(문서 기준) | 미커밋 변경 | 영향받는 문서 |
| --- | --- | --- | --- |
| `GET /v1/team` (Mac API) | 없음. 앱이 부르면 공유 토큰 검사에서 401 | 추가됨: 다른 라이더의 최신 위치 | 05, 06 |
| ingest 의 DB 로그인 | GPS·이벤트 consumer 는 DB 소유자, 매처만 `argos_matched_ingest` | 전부 `argos_matched_ingest` | 02, 04 |
| `argos_matched_ingest` 권한 | `gps_points` SELECT/INSERT 등 좁은 권한 | `app` 스키마 전체 `GRANT ALL` | 04 |
| `gps-api/argos_gps/uwb.py` | 있음(제거된 SQLite 테이블을 읽는다) | 삭제됨 | 07 |

## 고쳐야 할 기존 문서

분석 중에 코드와 다른 것으로 확인된 기존 문서다. 이 작업에서는 고치지 않았다.

- `argos-osrm/README.md`: 중앙 API 도 OSRM 을 쓴다고 하고, 제거된 Pi 터널 그림이 남아 있으며, "답할 때까지 재시도"라고 쓴다.
- `mac-server/postgres/README.md`, `SCHEMA_REVIEW.md`: 주행 밖·일시정지 점이 남는다고 쓴다.
- `mac-server/ingest/README.md`: "ack 된 메시지가 만료된다"(실제로는 ack 와 무관하게 1일).
- `mac-server/api/argos_api/__init__.py`, API README: "read API", "PostgreSQL 외 호출 없음".
- `argos-ios/README.md`: HTTP 폴링 설명, "not phone points".
- `argos-pi/docs/STREAM.md`: `source_row_id` 필드, 휴대폰 전송 주기, `body` 형식.
- `gps-api/README.md`: "Mutations return 405".
- `GPIO.md`: `AGENTS.md` 와 `STM32.md` 가 가리키는 STM32/ESP-01 배선이 없다.
- `mac-server/postgres/verify_sessions.sql`: `app.rides` 가 있으면 예외를 내는데 현재 스키마는 그 뷰를 만든다(실행해 보지 않았다).
