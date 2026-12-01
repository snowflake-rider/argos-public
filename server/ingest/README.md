# Argos Mac 수신(ingest)

**한국어** · [English](README.en.md)

`argos-ingest` 컨테이너다. 각 Pi의 GPS 메시지를 NATS JetStream에서 받아 PostgreSQL에
저장하고, 저장된 GPS를 OSRM으로 맵매칭한다.

파이프라인: Pi의 nanopb / `nats.c` 소스 → NATS JetStream → Python protobuf
디코더 → PostgreSQL `app.gps_points`.

## 파일

| 경로 | 용도 |
|---|---|
| `argos_ingest/service.py` | 유일한 진입점(`python -m argos_ingest.service`): 라이더 1과 2의 GPS consumer와 맵 매처를 한 프로세스에서 돌린다. 여기서부터 읽는다 |
| `argos_ingest/consumer.py`, `decoder.py`, `store.py` | GPS consumer 하나: 받기, `GpsBatch` 디코딩, 삽입 |
| `argos_ingest/matcher.py` | 주행 GPS 맵매칭: 정책, OSRM, 작업 루프, 결과 삽입. [MATCHED.md](MATCHED.md) 참고 |
| `argos_ingest/config.py` | 모듈들이 함께 쓰는 이름과 한도: 라이더, 기기 이름, 세션 ID 길이 |
| `argos_ingest/db.py` | 하나뿐인 데이터베이스 로그인과 advisory lock, 그리고 각 lock이 무엇을 직렬화하는지 |
| `proto/gps.proto`, `argos_ingest/gps_pb2.py` | 와이어 계약(Pi와 같은 proto2 레이블, 필드 번호, 타입, 패키지)과 저장소에 들어 있는 바인딩 |
| `setup-matched-role.py` | ingest 역할(`argos_matched_ingest`), 즉 컨테이너의 데이터베이스 로그인과 그 비밀번호 파일을 만든다 |
| `Dockerfile`, `requirements.txt` | 이미지. `requirements.txt`와 `argos_ingest/`만 담는다 |
| `tests/` | 단위 테스트와 선택적으로 켜는 통합 테스트 |

컨테이너 자체는 [../nats/compose.yaml](../nats/compose.yaml)에 서비스 `ingest`로
정의되어 있다. 예전 검증 실행 보고서와 제거된 Pi SQLite 기록기용 재생 도구는
[../../docs/records/ingest/](../../docs/records/ingest/)에 있다.

## 이 Mac에서 시작하기

PostgreSQL 컨테이너가 데이터베이스 `argos`, 네트워크 `argos-postgres_default`와 함께
돌고 있어야 한다([데이터베이스 안내](../postgres/README.md)). `server`에서:

```sh
docker compose -f nats/compose.yaml up -d --build
docker compose -f nats/compose.yaml ps
docker compose -f nats/compose.yaml logs --tail 20 ingest
```

다시 빌드하기 전에 실행 중인 컨테이너가 이 소스와 같은지 확인한다. 다른 작업이 여기에
배포되지 않은 수정을 남겼을 수 있다.

컨테이너 전체가 하나의 역할, 즉 ingest 역할 `argos_matched_ingest`로 PostgreSQL에
로그인한다(이 이름은 맵 매처만 이 역할을 쓰던 때에 붙었다).
superuser가 아니다. 스키마 `app`에 대한 모든 권한이 있고 그 밖에는 아무 권한도 없다.
`python3 ingest/setup-matched-role.py`가 이 역할을 만들고 비밀번호를
`~/.config/argos/matched-ingest/ingest.env`에 쓴다. 처음 시작하기 전에 한 번 실행한다
(다시 실행해도 해가 없다). 로그인 정보는 표준 `PGHOST`, `PGPORT`, `PGDATABASE`, `PGUSER`,
`PGPASSWORD` 변수에서 오며, 이 변수는 `nats/compose.yaml`과 그 파일에서 설정된다
(`argos_ingest/db.py`). 수신기는 권한 없는 컨테이너 사용자로 돌고 기존 Docker 네트워크로
접속한다. 두 서비스 모두 Docker와 함께 자동으로 다시 시작한다.

연결 계약, 라이더마다 스트림 하나(`N`은 1 또는 2):

| 설정 | 값 |
| --- | --- |
| 이 Mac에서 쓰는 NATS URL | `nats://127.0.0.1:4222` |
| JetStream 스트림 | `ARGOS_RIDER1_GPS` / `ARGOS_RIDER2_GPS` |
| 게시 subject | `argos.riderN.gps.batch` |
| Durable pull consumer | `riderN-postgres` |
| 지원하는 스키마 버전 | `1` |
| 본문 | NATS 메시지마다 길이 접두사 없는 원시 `argos.GpsBatch` 하나 |
| 한도 | 페이로드 1 MiB, 점 10,000개, 세션 ID는 UTF-8 512바이트 |

로컬 브로커는 JetStream 파일을 Docker 볼륨 `argos-nats_nats-data`에 보존한다. 스트림을
만드는 것은 `nats/setup.py`뿐이다. 수신기는 만들지 않으며, 스트림이 생길 때까지
`JetStream stream ... does not exist`로 종료한다(Docker가 다시 시작한다). 다만 이미 있는
스트림 위에 자기 durable consumer는 만든다.
각 GPS 스트림은 한도가 1 GiB이고, 가득 차면 저장된 메시지를 밀어내지 않고 새 게시를
거부하며, 최대 보관 기간이 하루라서 확인 응답된 메시지는 저절로 사라진다. 이미 있는
스트림은 설정을 바꾸지 않고 그대로 쓴다.

`NATS_BIND_IP`는 브로커의 호스트 바인딩을 정한다. 기본값은 `127.0.0.1`이다.
신뢰할 수 있는 사설 LAN의 소스를 쓰려면 Mac의 사설 LAN 주소로 설정하고 Compose로 브로커를
다시 만든다. 그러면 소스는 그 주소의 포트 4222를 쓴다. 브로커는
`nats/setup.py`가 만든 역할별 자격 증명을 요구한다([브로커 안내](../nats/README.md)).
PostgreSQL은 노출하지 않는다.

`ingest` 서비스는 위의 이름을 쓰며 subject, 스트림, durable 설정을 받지 않는다. durable
이름을 바꾸면 새 consumer가 생기고 보존된 메시지를 다시 재생한다. 재생할 때마다 GPS 행이
새로 덧붙는다.

## 소스 쪽 게시

`nats.c` JetStream 바이너리 게시 API(`js_Publish`)에 nanopb 출력 버퍼와 길이로
`stream.bytes_written`을 넘긴다. 문자열 게시 함수나 `strlen`은 쓰지 않는다. protobuf에는
0 바이트가 들어 있을 수 있다. JSON/base64, gRPC 봉투, nanopb delimited 프레이밍 없이 원시
메시지를 보낸다.
JetStream 게시 확인 응답을 기다리고, 타임아웃이나 게시 오류가 나면 바이트를 로컬에 보관하고
다시 시도한다. 브로커 확인 응답은 스트림 보존을 확인할 뿐, 데이터베이스 삽입이 끝났다는
뜻은 아니다.

Mac은 반복 전달을 해시 비교나 중복 건너뛰기 없이 일부러 받아들인다. 저장하는 모든 점에 새
point_id를 매긴다. 다시 배포할 때는 같은 durable consumer를 유지해야 전체 이력을 다시
재생하지 않는다.

사용자 ID는 `app.users`에 있어야 한다. 수신 과정은 사용자 이름을 지어내지 않는다.
소스 세션 ID는 정확히 한 사용자에 속하며 전역에서 고유해야 한다.
현재 구현은 임시 애플리케이션 계약으로 `schema_version = 1`을 지원한다. 이 값은 소스 쪽과
확인한다.

## 저장과 전달 동작

- `app.sessions`에는 사용자의 Start/Stop 주행만 들어 있다. 수신 과정은 이 행을 절대 만들지
  않는다. 프로세스 식별은 GPS 점의 source_session_id에 남고, 모든 점은 user_id가 소유한다.
  각 점은 수신과 최신성 확인을 위해 received_at을 유지한다.
- `app.gps_points`는 각 원시 점을 `is_raw=true`, null 가능한 사용자 주행 session_id,
  point_time, received_at과 함께 저장한다. 같은 테이블에 Mac 맵 매처가 쓴 추정 좌표가
  is_raw=false로 들어 있다([MATCHED.md](MATCHED.md)).
- 선택 필드가 없으면 NULL로 남고, 명시적인 0은 0으로 남는다. fix 없는 기록도 보존한다.
  원래 UTC 구성 요소는 details.utc에 남고, point_time은 일반 쿼리용 UTC 타임스탬프 하나를
  제공한다.
- 들어온 메시지 하나는 ack_sync() 전에 한 트랜잭션으로 통째로 저장된다.
  데이터베이스 실패와 알 수 없는 사용자는 지연 NAK를 받는다. 잘못된 입력과 세션 소유권
  충돌은 여전히 그 잘못된 전달을 종료(terminate)한다.
- 반복 전달마다 행이 덧붙는다. 통합 이전의 원래 와이어 봉투는 라이브 배치 테이블이 아니라
  비공개 복구 보관소에 보존되어 있다. 새 와이어 메시지는 기존 브로커의 보존 정책을 따른다.

```sql
SELECT point_id, session_id, received_at, point_time, lat, lon,
       satellites_used, fix_quality
FROM app.gps_points WHERE is_raw
ORDER BY received_at DESC, point_id DESC LIMIT 100;
```

## 개발과 테스트

`server/ingest`에서:

```sh
uv venv .venv
uv pip install --python .venv/bin/python -r requirements.txt
.venv/bin/python -m unittest discover -s tests -v
```

테스트 변수를 하나도 설정하지 않으면 단위 테스트만 돌며(2026-10-12 기준 69개, 그중 26개
건너뜀) 데이터베이스나 브로커는 건드리지 않는다. 아래 변수를 라이브 데이터베이스나
브로커로 향하게 하지 않는다.

데이터베이스 테스트는 `ARGOS_TEST_DATABASE_URL`로 켠다. 테스트가 표준 스키마를 초기화하고
합성 기록을 삽입하므로 버려도 되는 데이터베이스를 쓴다. 전달 통합 테스트를 켜려면
`ARGOS_TEST_NATS_URL`을 격리된 JetStream 브로커로 설정한다. 이 테스트는 고유한 스트림을
만들고 지운다. 테스트가 다루는 것: 선택 필드 유무, 소수 초, 필수 중첩 필드, 잘못된 float,
잘못된 와이어 데이터, 알 수 없는 필드, 동시 재시도, 트랜잭션 롤백, SQL 정밀도, 지연 재전달,
잘못된 메시지, 없는 스트림, durable 오프라인 재개.

consumer 하나만 따로 돌리는 방법은 없다. 독립 실행 진입점
`python -m argos_ingest`는 2026-10-12에 제거했다. 하드웨어 없이 파이프라인 전체를 돌리려면
[시뮬레이션 스택](../../tools/sim-stack/README.md)을 쓴다.

바인딩은 protoc 36.2로 다시 생성한다:

```sh
protoc -I proto --python_out=argos_ingest proto/gps.proto
```

수신기와 브로커는 `docker compose -f ../nats/compose.yaml down`으로 멈춘다.
브로커에 저장된 메시지를 지울 생각이 아니면 `-v`를 넘기지 않는다.

참고: [Nanopb](https://github.com/nanopb/nanopb),
[NATS C client](https://github.com/nats-io/nats.c),
[NATS Python client](https://github.com/nats-io/nats.py).

## 컨테이너 하나: `argos-ingest`

`argos_ingest.service`는 라이더 1과 라이더 2의 GPS consumer와 Mac 맵 매처를 한
프로세스에서, `nats/compose.yaml`의 `ingest` 서비스로 돌린다. 각 consumer는 자기 스트림,
durable consumer 이름, 강제하는 사용자 ID를 유지하므로, 예전에 따로 있던 컨테이너들의
JetStream 위치가 그대로 이어졌다. 모두 위에서 설명한 데이터베이스 로그인 하나를 함께 쓴다.
맵매칭은 [MATCHED.md](MATCHED.md)에 설명되어 있다. 작업자 하나가 끝나면 프로세스가
종료되고 Docker가 전부 다시 시작한다. 처리되지 않은 메시지는 JetStream에서 기다린다.

## `app.telemetry`

이제 `app.telemetry`에 쓰는 것은 없다. 그 `ARGOS_EVENTS` consumer
(`argos_ingest/events.py`)는 2026-10-12에 이 스트림의 유일한 게시자였던 웹캠 기록기와
함께 제거했다. 테이블은 예전 행 때문에 남겨 둔다.
[데이터베이스 안내](../postgres/README.md)를 참고한다.
