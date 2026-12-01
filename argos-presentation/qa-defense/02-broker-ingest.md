# 02. 브로커와 수집 (NATS JetStream · argos-ingest)

> 커밋 `83db76c` 기준이다. 메인 작업 폴더의 미커밋 변경과 다른 점은 [00-overview.md](00-overview.md#커밋되지-않은-변경과의-차이)에 있다.

## 한 줄 요약

Pi 가 보낸 GPS protobuf 메시지를 Mac 의 NATS JetStream 브로커가 디스크에 보관하고, `argos-ingest`
한 프로세스가 rider 별 durable pull consumer 로 한 건씩 꺼내 PostgreSQL 에 커밋한 뒤에만 ack 하는
at-least-once 수집 경로이다.

## 역할과 경계

하는 일

- 브로커(`argos-jetstream-broker`): 스트림 3개(`ARGOS_RIDER1_GPS`, `ARGOS_RIDER2_GPS`, `ARGOS_EVENTS`)를
  파일 저장소에 보관하고, 역할별 계정으로 publish/subscribe subject 를 제한한다
  ([setup.py:22-41](../../mac-server/nats/setup.py#L22), [setup.py:55-68](../../mac-server/nats/setup.py#L55)).
- `argos-ingest`: rider 1·2 GPS consumer, `ARGOS_EVENTS` consumer, 맵 매처를 한 asyncio 프로세스에서 돌린다
  ([service.py:44-56](../../mac-server/ingest/argos_ingest/service.py#L44)).
- GPS 메시지를 검증해 `app.gps_points` 에 `is_raw=true` 로 추가하고, 영상 클립 이벤트를 `app.telemetry` 에 추가한다.

하지 않는 일

- `argos-ingest` 는 스트림을 만들지 않는다. 스트림이 없으면 예외로 종료한다
  ([consumer.py:89-93](../../mac-server/ingest/argos_ingest/consumer.py#L89)).
- GPS 중복 제거를 하지 않는다. 재전달된 메시지는 새 `point_id` 로 다시 들어간다
  ([store.py:1-4](../../mac-server/ingest/argos_ingest/store.py#L1)).
- 라이드(`app.sessions`)를 만들지 않는다. `session_id` 는 DB 트리거가 채운다
  ([schema.sql:221-243](../../mac-server/postgres/sql/schema.sql#L221)).
- 스키마를 바꾸지 않는다. 시작할 때 필요한 컬럼이 있는지만 확인한다
  ([service.py:37-40](../../mac-server/ingest/argos_ingest/service.py#L37)).
- 맵 매칭 로직(`matcher.py`, `match_store.py`)은 이 문서 범위 밖이다. 호출 지점은
  [service.py:56](../../mac-server/ingest/argos_ingest/service.py#L56) 한 줄이다.

앞뒤 컴포넌트

- 앞: Pi 의 `argos-sensor-stream`(C, `nats.c`)이 Pi loopback `127.0.0.1:14222` 로 publish 하고, Mac 이 연
  SSH 역방향 터널이 이를 Mac `127.0.0.1:4222` 로 넘긴다
  ([plist:21](../../mac-server/network/com.argos.tailscale-ingest-tunnel.plist#L21)).
  웹캠 레코더 컨테이너는 Docker 네트워크에서 `nats:4222` 로 클립 이벤트를 publish 한다
  ([recorder.py:70-73](../../mac-server/video-ingest/recorder.py#L70)).
- 뒤: PostgreSQL `argos` 의 `app.gps_points`, `app.telemetry`. 같은 프로세스의 맵 매처가 raw 행을 읽는다.

## 파일 지도

| 파일 | 줄 수 | 책임 |
| --- | --- | --- |
| [nats/compose.yaml](../../mac-server/nats/compose.yaml) | 54 | 브로커와 ingest 컨테이너 정의, 포트 바인딩, 볼륨, 컨테이너 권한 제한 |
| [nats/setup.py](../../mac-server/nats/setup.py) | 97 | 계정·`server.conf` 생성, 브로커 시작, 스트림 3개와 `events-postgres` consumer 생성, ingest 빌드·시작 |
| [nats/verify.py](../../mac-server/nats/verify.py) | 56 | 권한 격리 점검(다른 rider subject publish, 익명 접속), 결과를 `validation.json` 에 기록 |
| [nats/validation.json](../../mac-server/nats/validation.json) | 13 | `verify.py` 의 마지막 실행 결과 |
| [ingest/argos_ingest/service.py](../../mac-server/ingest/argos_ingest/service.py) | 86 | 유일한 진입점. worker 4개 시작, 하나라도 끝나면 프로세스 종료 |
| [ingest/argos_ingest/consumer.py](../../mac-server/ingest/argos_ingest/consumer.py) | 120 | rider 한 명의 GPS consumer: 접속, durable 생성, fetch 루프, ack/nak/term 결정 |
| [ingest/argos_ingest/decoder.py](../../mac-server/ingest/argos_ingest/decoder.py) | 86 | `GpsBatch` 파싱과 검증, 점 하나를 14개 값으로 변환 |
| [ingest/argos_ingest/store.py](../../mac-server/ingest/argos_ingest/store.py) | 68 | 배치 하나를 한 트랜잭션으로 `app.gps_points` 에 INSERT |
| [ingest/argos_ingest/events.py](../../mac-server/ingest/argos_ingest/events.py) | 168 | `ARGOS_EVENTS` consumer: JSON 검사, 재전달 판별, `app.telemetry` INSERT |
| [ingest/argos_ingest/db.py](../../mac-server/ingest/argos_ingest/db.py) | 47 | DB 로그인 하나와 advisory lock 3종 |
| [ingest/argos_ingest/config.py](../../mac-server/ingest/argos_ingest/config.py) | 17 | `RIDERS`, 장치 이름, 세션 ID 길이 한도 |
| [ingest/proto/gps.proto](../../mac-server/ingest/proto/gps.proto) | 39 | Pi 와 공유하는 proto2 wire 계약 |
| `ingest/argos_ingest/gps_pb2.py` | 42 | 생성된 바인딩(분석하지 않음) |
| [ingest/Dockerfile](../../mac-server/ingest/Dockerfile) | 8 | `python:3.13-slim`, `USER nobody` |
| [ingest/tests/test_ingest.py](../../mac-server/ingest/tests/test_ingest.py) | 259 | decoder 단위 테스트, DB·JetStream 통합 테스트(환경변수로 켬) |
| [ingest/tests/test_events.py](../../mac-server/ingest/tests/test_events.py) | 198 | 이벤트 projection 단위 테스트, 재전달·ack 유실 통합 테스트 |
| [ingest/tests/test_service.py](../../mac-server/ingest/tests/test_service.py) | 70 | rider 별 인자와 종료 동작(mock) |
| [network/com.argos.tailscale-ingest-tunnel.plist](../../mac-server/network/com.argos.tailscale-ingest-tunnel.plist) | 29 | pi0805 용 SSH 역방향 터널 LaunchAgent 템플릿 |

## 핵심 흐름

GPS 한 건의 경로이다.

1. Pi 가 GPS 점 1개를 `GpsBatch` 로 인코딩해 `argos.riderN.gps.batch` 에 `js_Publish` 한다. `MsgId` 와
   `ExpectStream` 을 붙이고 PubAck 를 2000 ms 기다리며, 실패하면 RAM 큐(2048건, 4 MiB)에 남겨 1초 뒤 다시 보낸다
   ([sensor_stream.c:49-50](../../argos-pi/src/sensor_stream.c#L49), [sensor_stream.c:188](../../argos-pi/src/sensor_stream.c#L188),
   [sensor_stream.c:593-613](../../argos-pi/src/sensor_stream.c#L593)).
2. 패킷은 Pi `127.0.0.1:14222` → SSH 터널 → Mac `127.0.0.1:4222` 로 간다
   ([plist:21](../../mac-server/network/com.argos.tailscale-ingest-tunnel.plist#L21), [compose.yaml:10](../../mac-server/nats/compose.yaml#L10)).
3. 브로커는 rider 계정이 자기 GPS subject 에만 publish 하는지 확인하고
   ([setup.py:34-35](../../mac-server/nats/setup.py#L34)), 스트림 파일에 쓴 뒤 PubAck 를 돌려준다.
4. `argos-ingest` 의 rider consumer 가 `sub.fetch(1, timeout=1)` 로 한 건을 가져온다
   ([consumer.py:109-116](../../mac-server/ingest/argos_ingest/consumer.py#L109)).
5. `decode()` 가 크기, protobuf 형식, 필수 필드, `schema_version == 1`, `session_id`, `user_id`, 점 개수, 좌표·시간을 검사한다
   ([decoder.py:21-47](../../mac-server/ingest/argos_ingest/decoder.py#L21)).
6. 스트림에 지정된 rider 와 `batch.user_id` 가 다르면 거부한다
   ([consumer.py:45-46](../../mac-server/ingest/argos_ingest/consumer.py#L45)).
7. `ingest()` 를 별도 스레드에서 실행한다([consumer.py:47](../../mac-server/ingest/argos_ingest/consumer.py#L47)).
   한 트랜잭션 안에서 advisory lock 2개를 잡고, 사용자 존재와 세션 소유자를 확인하고, 모든 점을 INSERT 한다
   ([store.py:49-67](../../mac-server/ingest/argos_ingest/store.py#L49)).
8. INSERT 때 `gps_session_link` 트리거가 `point_time`(없으면 `received_at`)이 속한 라이드를 찾아 `session_id` 를 채운다
   ([schema.sql:233-243](../../mac-server/postgres/sql/schema.sql#L233)).
9. 커밋이 끝난 뒤 `msg.ack_sync()` 로 ack 한다([consumer.py:57-58](../../mac-server/ingest/argos_ingest/consumer.py#L57)).
10. 맵 매처가 나중에 새 raw 행을 `point_id` 순으로 읽는다(다른 문서 담당).

클립 이벤트는 4~9 단계가 [events.py:145-166](../../mac-server/ingest/argos_ingest/events.py#L145) 으로 바뀐다:
`store()` 가 커밋한 뒤 `ack_sync()`.

## 핵심 코드

### 1. 스트림 3개의 설정

```python
        specifications = [
            ('ARGOS_RIDER1_GPS', ['argos.rider1.gps.batch'], 1024**3, 86400, RetentionPolicy.LIMITS),
            ('ARGOS_RIDER2_GPS', ['argos.rider2.gps.batch'], 1024**3, 86400, RetentionPolicy.LIMITS),
            ('ARGOS_EVENTS', ['argos.video.segment.available'], 256*1024**2, 7*86400, RetentionPolicy.LIMITS),
        ]
        for name, subjects, size, age, retention in specifications:
            try:
                existing = await js.stream_info(name)
                if existing.config.subjects != subjects or existing.config.retention != retention:
                    raise RuntimeError(f'{name} has a different configuration; inspect it before changing')
            except NotFoundError:
                await js.add_stream(name=name, subjects=subjects, storage=StorageType.FILE,
                    max_bytes=size, max_age=age, retention=retention, discard=DiscardPolicy.NEW,
                    max_msg_size=1048576, duplicate_window=1200, num_replicas=1)
```

[setup.py:55-68](../../mac-server/nats/setup.py#L55). GPS 스트림은 각각 subject 하나, 1 GiB, 1일이고 이벤트 스트림은 256 MiB, 7일이다.
세 스트림 모두 `LIMITS` 보존, 파일 저장, 가득 차면 새 메시지를 거절하는 `DiscardPolicy.NEW`, 메시지 최대 1 MiB,
중복 창 1200초, 복제본 1개이다. `nats-py` 2.16.0 은 `max_age`, `duplicate_window`, `ack_wait` 를 초 단위로 받는다.
이미 있는 스트림은 subject 와 보존 정책만 비교하고 나머지는 바꾸지 않으므로, 실제 운영 스트림의 용량·기간 값은 코드로 확정할 수 없다.

### 2. GPS consumer 생성

```python
        # One message at a time, redelivered if not acknowledged within two minutes.
        sub = await js.pull_subscribe(
            subject, durable=durable, stream=stream,
            config=ConsumerConfig(ack_policy=AckPolicy.EXPLICIT, ack_wait=120,
                                  max_ack_pending=1),
        )
        # Existing durable consumers must also uphold the acknowledgement contract.
        info = await sub.consumer_info()
        if info.config.ack_policy != AckPolicy.EXPLICIT:
            raise ValueError("durable consumer must use explicit acknowledgements")
```

[consumer.py:94-103](../../mac-server/ingest/argos_ingest/consumer.py#L94). durable pull consumer 이고 이름은 `rider1-postgres`, `rider2-postgres` 이다
([service.py:49](../../mac-server/ingest/argos_ingest/service.py#L49)). 명시적 ack, ack wait 120초, 미확인 메시지 최대 1건이다.
`max_deliver` 는 지정하지 않았다(서버 기본값을 따른다). durable 이 이미 있으면 라이브러리는 설정을 고치지 않고 그대로 쓰므로,
코드는 ack 정책만 다시 확인한다.

### 3. 저장 후 ack, 그리고 실패 분류

```python
    try:
        batch = decode(msg.data)
        if expected_user_id is not None and batch.user_id != expected_user_id:
            raise InvalidBatch("publisher is not allowed to write for this user")
        result = await asyncio.to_thread(ingest, dsn, batch)
    except (InvalidBatch, SessionConflict) as exc:
        # The message can never be stored. TERM stops redelivery; the original
        # stays in the stream.
        log.error("Rejected stream sequence %s: %s", sequence, str(exc))
        await msg.term()
    except (psycopg.Error, UnknownUser) as exc:
        # The database is unavailable or the user is not registered yet: try again.
        log.error("Write deferred for sequence %s: %s", sequence, type(exc).__name__)
        await msg.nak(delay=5)
    else:
        await msg.ack_sync()
```

[consumer.py:43-58](../../mac-server/ingest/argos_ingest/consumer.py#L43). 결과는 세 가지이다. 저장할 수 없는 메시지는 `term()` 으로 재전달을 끝낸다.
DB 오류와 미등록 사용자는 5초 뒤 재전달을 요청한다. 성공하면 `ack_sync()` 로 브로커의 확인까지 기다린다.
`else` 절의 `ack_sync()` 가 실패하면 잡는 곳이 없어 consumer 태스크가 끝나고 프로세스가 종료된다.

### 4. 한 트랜잭션으로 추가

```python
    with db.connect(dsn) as conn:
        conn.execute("SET LOCAL statement_timeout = '10s'")
        db.lock_gps_inserts(conn)
        db.lock_user(conn, batch.user_id)
        user = conn.execute("SELECT userpi FROM app.users WHERE user_id=%s",
                            (batch.user_id,)).fetchone()
        if user is None:
            raise UnknownUser("user_id is not registered")
        owner = conn.execute(
            """SELECT user_id FROM app.gps_points
               WHERE source_session_id=%s ORDER BY point_id LIMIT 1""",
            (batch.session_id,)).fetchone()
        if owner and owner[0] != batch.user_id:
            raise SessionConflict("source_session_id already belongs to another user")
        # One arrival time for the whole batch. The device is the rider's assigned Pi.
        received = conn.execute("SELECT clock_timestamp()").fetchone()[0]
        rows = [point_row(batch, user[0], received, point) for point in batch.points]
        with conn.cursor() as cur:
            cur.executemany(INSERT, rows)
```

[store.py:49-67](../../mac-server/ingest/argos_ingest/store.py#L49). 메시지마다 새 연결을 열고(`connect_timeout=5`,
[db.py:20](../../mac-server/ingest/argos_ingest/db.py#L20)) `with` 블록이 곧 트랜잭션이다. 예외가 나면 전부 롤백된다.
`device` 는 메시지가 아니라 `app.users.userpi` 에서 가져온다. 이전 저장 여부를 확인하는 코드는 없다.

### 5. 한 프로세스, worker 4개

```python
        for rider in RIDERS:
            workers.append(await subscribe(
                dsn, servers, credentials,
                subject=f"argos.rider{rider}.gps.batch",
                stream=f"ARGOS_RIDER{rider}_GPS",
                durable=f"rider{rider}-postgres",
                expected_user_id=rider))
        nc = await nats.connect(servers, **credentials,
                                name="argos-mac-ingest", max_reconnect_attempts=-1)
        tasks.append(asyncio.create_task(events.consume(
            nc.jetstream(), EVENTS_STREAM, EVENTS_DURABLE, stop, dsn)))
        log.info("Ready: stream=%s durable=%s", EVENTS_STREAM, EVENTS_DURABLE)
        tasks.append(asyncio.create_task(matcher.run(stop, dsn)))
        waiter = asyncio.create_task(stop.wait())
        tasks.append(waiter)
        done, _ = await asyncio.wait([*tasks, *(worker.task for worker in workers)],
                                     return_when=asyncio.FIRST_COMPLETED)
        # One worker ending takes the process down so Docker restarts all of them.
        return waiter in done
```

[service.py:44-62](../../mac-server/ingest/argos_ingest/service.py#L44). `RIDERS = (1, 2)`
([config.py:4](../../mac-server/ingest/argos_ingest/config.py#L4))마다 `subscribe()` 가 브로커 연결과 태스크를 따로 만든다.
이벤트 consumer 는 세 번째 연결을 쓴다. `FIRST_COMPLETED` 로 기다리다가 worker 하나가 끝나면 `False` 를 돌려주고
`main()` 이 종료 코드 1 로 끝난다([service.py:80](../../mac-server/ingest/argos_ingest/service.py#L80)).
SIGINT/SIGTERM 은 `stop` 이벤트를 세워 종료 코드 0 으로 끝난다([service.py:32-33](../../mac-server/ingest/argos_ingest/service.py#L32)).

### 6. 클립 이벤트의 재전달 판별

```python
        # A redelivery of a stored message: same stream and sequence.
        if conn.execute('SELECT 1 FROM app.telemetry WHERE stream=%s AND sequence=%s',
                        (stream, sequence)).fetchone():
            return False
        # The publisher sent the same event twice: same subject and event_id.
        if identity:
            old = conn.execute(
                'SELECT raw_payload FROM app.telemetry WHERE subject=%s AND event_id=%s',
                (subject, identity)).fetchone()
            if old:
                if bytes(old[0]) == raw:
                    return False
                # Same identity, different content: keep both and mark the later one.
                error, identity = 'conflicting event identity', None
```

[events.py:118-131](../../mac-server/ingest/argos_ingest/events.py#L118). GPS 와 달리 이벤트는 같은 `(stream, sequence)` 나
같은 `(subject, event_id)`·같은 바이트이면 다시 넣지 않는다. 같은 `event_id` 에 내용이 다르면 둘 다 남기고 뒤의 것에 `error` 를 적는다.
이 확인과 INSERT 는 `lock_telemetry_inserts` 로 직렬화된다([events.py:117](../../mac-server/ingest/argos_ingest/events.py#L117)).

### 7. SSH 역방향 터널

```xml
        <string>-o</string><string>ExitOnForwardFailure=yes</string>
        <string>-o</string><string>ServerAliveInterval=10</string>
        <string>-o</string><string>ServerAliveCountMax=3</string>
        <string>-R</string><string>127.0.0.1:14222:127.0.0.1:4222</string>
        <string>-R</string><string>127.0.0.1:18091:127.0.0.1:8091</string>
        <string>pi0805</string>
    </array>
    <key>KeepAlive</key><true/>
    <key>RunAtLoad</key><true/>
    <key>ThrottleInterval</key><integer>10</integer>
```

[plist:18-27](../../mac-server/network/com.argos.tailscale-ingest-tunnel.plist#L18). Mac 이 Pi 로 SSH 를 열고 `-R` 로 Pi loopback 14222 를
Mac loopback 4222 에 잇는다. keepalive 10초 × 3회 무응답이면 ssh 가 끝나고, launchd 가 `KeepAlive` 로 10초 간격을 두고 다시 띄운다.
포워딩을 못 잡으면 바로 종료한다. pi2304 용 plist 는 저장소에 없고 차이만 문서에 있다
([network/README.md:45-56](../../mac-server/network/README.en.md#L47)).

## 설계 결정과 근거

| 결정 | 버린 대안 | 이유 | 근거 코드 |
| --- | --- | --- | --- |
| 커밋 뒤 ack (at-least-once) | 받자마자 ack | DB 나 프로세스가 중간에 죽어도 메시지가 브로커에 남는다 | [consumer.py:3-4](../../mac-server/ingest/argos_ingest/consumer.py#L3), [consumer.py:57-58](../../mac-server/ingest/argos_ingest/consumer.py#L57) |
| GPS 는 append-only, 중복 제거 없음 | 해시·이벤트 ID 로 건너뛰기 | 문서가 의도적 선택이라고 적는다. 재전달은 새 `point_id` 로 남는다 | [store.py:3](../../mac-server/ingest/argos_ingest/store.py#L3), [ingest/README.md:97-99](../../mac-server/ingest/README.en.md#L99), [schema.sql:118](../../mac-server/postgres/sql/schema.sql#L118) |
| rider 별 스트림·durable·계정 | 스트림 하나에 subject 와일드카드 | rider 계정이 자기 subject 에만 publish 하고, consumer 가 `user_id` 를 강제한다 | [setup.py:34-35](../../mac-server/nats/setup.py#L34), [service.py:47-50](../../mac-server/ingest/argos_ingest/service.py#L47), [consumer.py:45](../../mac-server/ingest/argos_ingest/consumer.py#L45) |
| pull consumer, `max_ack_pending=1`, `fetch(1)` | push consumer, 배치 fetch | rider 안에서 순서대로 한 건씩 처리된다 | [consumer.py:95-98](../../mac-server/ingest/argos_ingest/consumer.py#L95), [consumer.py:112](../../mac-server/ingest/argos_ingest/consumer.py#L112) |
| GPS INSERT 전체를 advisory lock 하나로 직렬화 | rider 별 병렬 INSERT | raw 와 matched 행이 `point_id` 순서대로 커밋되고 매처가 그 순서에 의존한다 | [db.py:23-29](../../mac-server/ingest/argos_ingest/db.py#L23) |
| 저장 불가 메시지는 `term()` | 무한 재전달, 별도 dead-letter 스트림 | 다시 받아도 저장할 수 없다. 원본은 스트림에 보존 기간만큼 남는다 | [consumer.py:48-52](../../mac-server/ingest/argos_ingest/consumer.py#L48) |
| 스트림은 `setup.py` 만 생성 | consumer 가 시작할 때 생성 | 스트림 누락을 설정 오류로 드러낸다 | [consumer.py:89-93](../../mac-server/ingest/argos_ingest/consumer.py#L89), [setup.py:47-51](../../mac-server/nats/setup.py#L47) |
| 가득 차면 새 메시지 거절(`DiscardPolicy.NEW`) | 오래된 메시지 삭제(`OLD`) | 아직 소비하지 않은 메시지를 밀어내지 않는다 | [setup.py:67](../../mac-server/nats/setup.py#L67), [ingest/README.md:72-73](../../mac-server/ingest/README.en.md#L74) |
| worker 하나가 끝나면 프로세스 종료 | worker 별 재시작 로직 | 복구를 Docker `restart: unless-stopped` 에 맡긴다 | [service.py:61-62](../../mac-server/ingest/argos_ingest/service.py#L61), [compose.yaml:20](../../mac-server/nats/compose.yaml#L20) |
| 브로커는 loopback 에만 바인딩, Pi 는 SSH 터널로 접근 | 브로커를 LAN/Tailscale 에 직접 노출 | 브로커와 영상 어댑터를 loopback 에 두라고 문서가 요구한다 | [compose.yaml:10](../../mac-server/nats/compose.yaml#L10), [network/README.md:13](../../mac-server/network/README.en.md#L15), [nats/README.md:46](../../mac-server/nats/README.en.md#L48) |
| 유효하지 않은 클립 이벤트도 행으로 저장 | 버리기 | 원본 바이트와 이유를 `raw_payload`, `error` 에 남긴다 | [events.py:4-6](../../mac-server/ingest/argos_ingest/events.py#L4), [events.py:59-60](../../mac-server/ingest/argos_ingest/events.py#L59) |

NATS JetStream 을 Kafka·MQTT·HTTP 직접 전송과 비교한 기록은 저장소에 없다(코드와 문서에서 확인하지 못함).
코드로 말할 수 있는 것은 다음뿐이다. 브로커가 설정 파일 하나를 받는 단일 컨테이너이다([compose.yaml:6-14](../../mac-server/nats/compose.yaml#L6)).
Pi 쪽 C 클라이언트가 PubAck 를 받아 재전송한다([sensor_stream.c:599-613](../../argos-pi/src/sensor_stream.c#L599)).
subject 단위 권한과 durable consumer 를 그대로 쓴다. 이전에 있던 LocalCloud/Pub/Sub 파일럿은 제거되었다
([SIMPLIFICATION_REVIEW:169-170](../../mac-server/records/history/SIMPLIFICATION_REVIEW-20261011.en.md#L171)).

## 실패 시 동작

- **PostgreSQL 이 죽었을 때 (실행 중).** `ingest()` 가 `psycopg.Error` 를 내고 메시지는 `nak(delay=5)` 된다
  ([consumer.py:53-56](../../mac-server/ingest/argos_ingest/consumer.py#L53)). `max_ack_pending=1` 이라 그 rider 의 다음 메시지는 나가지 않고
  스트림에 쌓인다. 이벤트 consumer 도 같은 방식이다([events.py:151-153](../../mac-server/ingest/argos_ingest/events.py#L151)).
- **PostgreSQL 이 죽었을 때 (시작 시).** 컬럼 확인용 연결이 실패해 프로세스가 예외로 끝나고 Docker 가 다시 띄운다
  ([service.py:39-40](../../mac-server/ingest/argos_ingest/service.py#L39)).
- **스트림이 오래 쌓일 때.** 1 GiB 에 닿으면 브로커가 새 publish 를 거절하고, Pi 는 RAM 큐에 보관하다가 큐가 차면 새 측정값을 버린다
  ([nats/README.md:106-108](../../mac-server/nats/README.en.md#L108)). `max_age` 가 적용된 스트림이면 1일이 지난 메시지는 소비 여부와 상관없이 만료된다.
- **브로커가 죽었을 때.** GPS 연결은 2초 간격으로 무한 재접속한다([consumer.py:83](../../mac-server/ingest/argos_ingest/consumer.py#L83)).
  `fetch` 의 `TimeoutError` 는 무시하고 계속 돈다([consumer.py:113-114](../../mac-server/ingest/argos_ingest/consumer.py#L113)).
  그 밖의 예외는 잡지 않으므로 태스크가 끝나고 프로세스가 재시작된다. 스트림 데이터와 consumer 위치는 `nats-data` 볼륨에 있다
  ([compose.yaml:13](../../mac-server/nats/compose.yaml#L13)). 브로커가 없는 동안 Pi 는 RAM 큐에서 재시도한다.
- **터널이 끊겼을 때.** Pi 의 publish 가 실패해 RAM 큐에 남는다. Mac 쪽 ssh 는 30초 안에 끊김을 감지하고 launchd 가 다시 띄운다
  ([plist:19-27](../../mac-server/network/com.argos.tailscale-ingest-tunnel.plist#L19)). Pi 가 재시작되거나 전원이 나가면 큐에 있던 것은 사라진다.
- **ingest 프로세스가 커밋과 ack 사이에 죽었을 때.** 메시지가 ack 되지 않았으므로 120초 뒤 재전달되고, 같은 점이 새 `point_id` 로 한 번 더 들어간다.
  `ack_sync()` 자체가 실패한 경우도 같다(예외 → 프로세스 종료 → 재전달).
- **잘못된 protobuf.** 빈 payload, 1 MiB 초과, 파싱 실패, 필수 필드 누락, `schema_version != 1`, 빈/NUL 포함/512바이트 초과 `session_id`,
  `user_id <= 0`, 10000점 초과, 범위 밖 좌표, 유한하지 않은 수, 잘못된 날짜·시간은 모두 `InvalidBatch` → `term()` 이다
  ([decoder.py:23-46](../../mac-server/ingest/argos_ingest/decoder.py#L23), [decoder.py:52-65](../../mac-server/ingest/argos_ingest/decoder.py#L52)).
  배치의 마지막 점 하나만 틀려도 아무것도 저장되지 않는다. 거부 기록은 로그뿐이고 DB 에는 남지 않는다.
- **다른 rider 의 `user_id`.** 브로커 권한을 통과한 메시지라도 payload 의 `user_id` 가 스트림의 rider 와 다르면 `term()` 된다
  ([consumer.py:45-46](../../mac-server/ingest/argos_ingest/consumer.py#L45)).
- **등록되지 않은 `user_id`.** `UnknownUser` → 5초마다 재전달. `max_deliver` 한도가 코드에 없어 사용자가 등록될 때까지 반복되고,
  그동안 그 rider 의 뒤 메시지가 막힌다.
- **Pi 의 publish 재시도로 인한 중복.** Pi 가 `MsgId` 를 붙이므로([sensor_stream.c:594](../../argos-pi/src/sensor_stream.c#L594))
  `duplicate_window`(setup.py 로 만든 스트림은 1200초) 안의 같은 ID 는 브로커가 한 번만 저장한다. 이것은 브로커 단계이고 DB 단계의 중복 제거는 아니다.
- **잘못된 클립 이벤트 JSON.** 버리지 않고 `kind='other'` 또는 `'video'`, `error` 에 이유를 넣어 저장한 뒤 ack 한다
  ([events.py:114](../../mac-server/ingest/argos_ingest/events.py#L114), [events.py:140-141](../../mac-server/ingest/argos_ingest/events.py#L140)).
- **컨테이너 종료.** `stop_grace_period: 45s`([compose.yaml:21](../../mac-server/nats/compose.yaml#L21)) 안에 각 worker 가 처리 중인 메시지를 끝내고
  unsubscribe, drain 한다([consumer.py:29-37](../../mac-server/ingest/argos_ingest/consumer.py#L29)).

## 한계와 알려진 문제

- **GPS 중복은 DB 에 그대로 남는다.** 커밋과 ack 사이의 장애, durable 이름 변경에 따른 전체 재생
  ([ingest/README.md:84-85](../../mac-server/ingest/README.en.md#L86))이 모두 중복 행을 만든다. `source_row_id`(field 5)는 decode 되지만
  `store.py` 의 INSERT 컬럼에 없어 저장되지 않으므로, DB 에서 "같은 원본 메시지"를 확정할 키가 없다.
- **GPS 의 ack 유실 경로는 테스트가 없다.** 이벤트 쪽은 `test_broker_retry_lost_ack_and_offline_resume` 가 있지만
  ([test_events.py:150](../../mac-server/ingest/tests/test_events.py#L150)) GPS 통합 테스트는 DB 일시 오류, 독 메시지, 오프라인 재개만 다룬다
  ([test_ingest.py:182-222](../../mac-server/ingest/tests/test_ingest.py#L182)).
- **Head-of-line blocking.** 한 건씩 순서대로 처리하므로 계속 실패하는 메시지(미등록 사용자, DB 제약 위반으로 인한 `psycopg.Error`) 하나가
  그 rider 의 스트림 전체를 막는다. `test_sql_failure_rolls_back_batch_and_session` 이 보여 주듯 `CheckViolation` 도 `psycopg.Error` 라서
  `term()` 이 아니라 무한 `nak` 대상이다([test_ingest.py:173-177](../../mac-server/ingest/tests/test_ingest.py#L173)).
- **세션 소유자 확인이 약하다.** `SessionConflict` 는 `app.gps_points` 에 남아 있는 행만 본다([store.py:57-62](../../mac-server/ingest/argos_ingest/store.py#L57)).
  라이드 밖 점은 1분 뒤 삭제되므로([schema.sql:249-255](../../mac-server/postgres/sql/schema.sql#L249)) 삭제된 뒤에는 충돌을 알 수 없다.
- **단일 브로커, 복제본 1개.** 문서도 "single-master pilot" 이라고 적는다([nats/README.md:49](../../mac-server/nats/README.en.md#L51)).
  Mac 이 잠들거나 사용자 세션이 끝나면 터널과 수집이 멈춘다([nats/README.md:47-48](../../mac-server/nats/README.en.md#L49)).
- **TLS 없음.** 브로커는 사용자·비밀번호 인증만 쓰고([setup.py:39-41](../../mac-server/nats/setup.py#L39)) 암호화는 SSH 터널에 의존한다.
  `server.conf` 와 계정 파일은 0700 디렉터리 안의 0644 파일이다([setup.py:20-21](../../mac-server/nats/setup.py#L20), [setup.py:30](../../mac-server/nats/setup.py#L30)).
- **넓은 권한.** `ingest` 브로커 계정은 모든 subject 에 publish/subscribe 할 수 있고([setup.py:32-33](../../mac-server/nats/setup.py#L32)),
  ingest 프로세스 전체(GPS·이벤트 consumer 와 매처)가 `argos_matched_ingest` 한 역할로 로그인한다([db.py:4-8](../../mac-server/ingest/argos_ingest/db.py#L4)).
  이 역할은 슈퍼유저가 아니고 `app` 밖 권한은 없지만, `app` 스키마의 모든 테이블에 ALL 권한을 가진다([schema.sql:265-272](../../mac-server/postgres/sql/schema.sql#L265)).
- **rider 수가 코드에 박혀 있다.** `RIDERS`, `PI_DEVICES`, `setup.py` 의 스트림·계정 목록, 스키마의 `device` CHECK 를 모두 고쳐야 rider 를 늘릴 수 있다
  ([config.py:4-8](../../mac-server/ingest/argos_ingest/config.py#L4), [setup.py:22](../../mac-server/nats/setup.py#L22), [schema.sql:87](../../mac-server/postgres/sql/schema.sql#L87)).
- **운영 스트림의 실제 설정은 확인하지 못했다.** `setup.py` 는 기존 스트림을 바꾸지 않으며, 이 분석은 브로커에 접속하지 않았다.
- **실주행 미검증.** AGENTS.md 의 Open items 대로 두 Pi 모두 실내에서 GPS fix 가 없었다.

## 문서와 다른 점

- [gps.proto:37](../../mac-server/ingest/proto/gps.proto#L37) 주석은 `source_row_id` 를 "Stable source SQLite row identity" 라고 하지만,
  Pi 의 SQLite recorder 는 제거되었고 지금은 프로세스별 순번이다([nats/README.md:109](../../mac-server/nats/README.en.md#L111),
  [sensor_stream.c:192](../../argos-pi/src/sensor_stream.c#L192)). Mac 은 이 값을 저장하지도 않는다.
- [ingest/README.md:73-74](../../mac-server/ingest/README.en.md#L75) 은 1일 기간 때문에 "acknowledged messages age out" 이라고 쓰지만,
  코드의 보존 정책은 `LIMITS` 이므로([setup.py:56](../../mac-server/nats/setup.py#L56)) ack 여부와 관계없이 만료된다.
  [consumer.py:3-4](../../mac-server/ingest/argos_ingest/consumer.py#L3) 의 "nothing is lost" 는 수집 단계 안에서만 맞는 말이다.
- [test_ingest.py:108](../../mac-server/ingest/tests/test_ingest.py#L108) 주석은 "original payload 저장"을 말하지만 GPS 원본 바이트를 저장하는 컬럼은 없다
  ([store.py:12-17](../../mac-server/ingest/argos_ingest/store.py#L12)).
- AGENTS.md 의 "append-only, 중복 제거 없음"은 GPS 에만 해당한다. 클립 이벤트는 `(stream, sequence)` 와 `(subject, event_id)` 로
  재전달을 걸러낸다([events.py:118-131](../../mac-server/ingest/argos_ingest/events.py#L118)).
- AGENTS.md 의 "브로커가 `argos.riderN.telemetry.*` 를 받지 않는다"의 코드상 의미: rider 계정에 publish 권한이 없고
  ([setup.py:35](../../mac-server/nats/setup.py#L35)) 그 subject 를 잡는 스트림이 없다([setup.py:58](../../mac-server/nats/setup.py#L58)).
  `admin`, `ingest` 계정은 여전히 모든 subject 에 publish 할 수 있다.

## 예상 질문과 답변

**Q1. 전달 보장은 정확히 무엇인가? exactly-once 인가?**
아니다. at-least-once 이다. Pi 는 PubAck 를 받을 때까지 RAM 큐에서 재전송하고([sensor_stream.c:599-613](../../argos-pi/src/sensor_stream.c#L599)),
ingest 는 PostgreSQL 커밋 뒤에만 ack 한다([consumer.py:57-58](../../mac-server/ingest/argos_ingest/consumer.py#L57)).
커밋과 ack 사이에 장애가 나면 120초 뒤 재전달되어 같은 점이 한 번 더 저장된다. 반대로 유실 구간도 있다: PubAck 전의 Pi RAM 큐는 재시작·전원 차단·큐 초과 때 사라진다.

**Q2. 중복이 생기면 DB 에 어떻게 남고, 왜 제거하지 않았나?**
같은 좌표·시간의 행이 다른 `point_id` 와 `received_at` 으로 하나 더 생긴다([store.py:3](../../mac-server/ingest/argos_ingest/store.py#L3)).
문서는 이를 의도적 선택이라고 적고 예전의 해시·배치 테이블 방식을 다시 넣지 말라고 한다([ingest/README.md:97-99](../../mac-server/ingest/README.en.md#L99)).
제거하려면 `source_session_id` 와 `source_row_id` 조합이 키가 될 수 있지만 지금은 `source_row_id` 를 저장하지 않는다.
중복이 맵 매칭과 라이드 통계에 주는 영향은 실측하지 않았다.

**Q3. 스트림과 consumer 설정을 말해 보라.**
스트림은 셋 다 파일 저장, `LIMITS` 보존, `DiscardPolicy.NEW`, 메시지 최대 1 MiB, 중복 창 1200초, 복제본 1개이다. GPS 스트림은 1 GiB·1일,
이벤트 스트림은 256 MiB·7일이다([setup.py:55-68](../../mac-server/nats/setup.py#L55)). GPS consumer 는 durable pull, 명시적 ack, ack wait 120초,
`max_ack_pending=1` 이고 `max_deliver` 는 지정하지 않았다([consumer.py:95-98](../../mac-server/ingest/argos_ingest/consumer.py#L95)).
이벤트 consumer `events-postgres` 는 `setup.py` 가 만들며 ack wait 120초, `max_ack_pending=32`, `max_deliver=-1` 이다
([setup.py:73-75](../../mac-server/nats/setup.py#L73)). 서버 전체 JetStream 파일 한도는 4 GiB 이다([setup.py:40](../../mac-server/nats/setup.py#L40)).

**Q4. 왜 push 가 아니라 pull consumer 인가?**
코드는 `fetch(1, timeout=1)` 로 한 건을 가져와 끝낸 뒤 다음을 가져온다([consumer.py:112-116](../../mac-server/ingest/argos_ingest/consumer.py#L112)).
이렇게 하면 DB 쓰기 속도가 곧 소비 속도가 되고, DB 가 느리면 메시지는 브로커 디스크에 남는다. `max_ack_pending=1` 과 합쳐져 rider 안의 순서가 유지된다.
push 를 버린 이유를 적은 문서는 없다. 위는 코드 구조에서 읽은 것이다.

**Q5. rider 1 과 2 를 한 프로세스에서 어떻게 동시에 처리하나? 블로킹 DB 호출은?**
`subscribe()` 가 rider 마다 브로커 연결과 asyncio 태스크를 하나씩 만든다([service.py:44-50](../../mac-server/ingest/argos_ingest/service.py#L44),
[consumer.py:118](../../mac-server/ingest/argos_ingest/consumer.py#L118)). psycopg 호출은 동기식이라 `asyncio.to_thread` 로 스레드에 넘겨 이벤트 루프를 막지 않는다
([consumer.py:47](../../mac-server/ingest/argos_ingest/consumer.py#L47)). 다만 두 rider 의 INSERT 는 `LOCK_GPS_INSERTS` advisory lock 으로 직렬화되므로
DB 쓰기 자체는 한 번에 하나만 진행된다([db.py:23-29](../../mac-server/ingest/argos_ingest/db.py#L23)).

**Q6. 순서는 보장되는가?**
rider 안에서는 보장된다. Pi 가 큐의 머리를 ack 받을 때까지 다음을 보내지 않고([sensor_stream.c:587-609](../../argos-pi/src/sensor_stream.c#L587)),
consumer 가 한 건씩 처리한다. rider 사이의 순서는 스트림이 달라 보장하지 않지만, advisory lock 덕분에 `point_id` 순서는 커밋 순서와 같다.
`point_time` 순서는 따로 보장하지 않는다. 재전달된 메시지는 원래보다 뒤의 `point_id` 를 받는다.

**Q7. DB 가 한 시간 죽으면 데이터는 어디에 있나?**
브로커 스트림 파일(`nats-data` 볼륨)에 있다. ingest 는 5초마다 `nak` 하며 같은 메시지를 다시 시도하고([consumer.py:56](../../mac-server/ingest/argos_ingest/consumer.py#L56)),
Pi 는 계속 publish 한다. DB 가 돌아오면 쌓인 순서대로 들어가며 `received_at` 은 실제 도착 시각이 아니라 INSERT 시각(`clock_timestamp()`)이 된다
([store.py:64](../../mac-server/ingest/argos_ingest/store.py#L64)). 측정 시각은 `point_time` 에 따로 있다. 스트림 용량이나 기간 한도를 넘기면 그때부터 유실이 생긴다.

**Q8. 브로커가 죽으면?**
브로커 컨테이너는 `restart: unless-stopped` 이다([compose.yaml:7](../../mac-server/nats/compose.yaml#L7)). ingest 의 GPS 연결은 2초 간격으로 계속 재접속한다
([consumer.py:83](../../mac-server/ingest/argos_ingest/consumer.py#L83)). 이미 저장된 메시지와 consumer 위치는 디스크에 있으므로 이어서 소비한다.
브로커가 없는 동안의 새 측정값은 Pi RAM 큐(2048건, 4 MiB)가 버티는 만큼만 보존된다. 브로커는 한 대이고 복제본이 없어 Mac 디스크가 망가지면 스트림도 잃는다.

**Q9. 잘못되었거나 악의적인 메시지는 어떻게 막나?**
세 겹이다. 브로커가 계정별로 publish subject 를 제한하고 익명 접속을 거부한다([setup.py:34-38](../../mac-server/nats/setup.py#L34),
[verify.py:26-44](../../mac-server/nats/verify.py#L26)). consumer 가 payload 의 `user_id` 를 스트림의 rider 와 대조한다
([consumer.py:45](../../mac-server/ingest/argos_ingest/consumer.py#L45)). decoder 가 크기·형식·범위를 검사하고, DB 의 CHECK 제약이 마지막으로 좌표 범위를 본다
([schema.sql:102-104](../../mac-server/postgres/sql/schema.sql#L102)). 거부된 GPS 메시지는 `term()` 되고 로그에만 남는다.
한 rider 의 계정이 탈취되면 그 rider 이름으로 범위 안의 가짜 좌표를 넣는 것은 막지 못한다.

**Q10. 왜 Kafka, MQTT, HTTP POST 가 아니라 NATS JetStream 인가?**
저장소에 비교 문서는 없으므로 코드로 답할 수 있는 만큼만 말한다. 필요한 것은 디스크 보관, publish 확인, 소비 위치 기억, subject 별 권한이고
JetStream 은 이를 Alpine 이미지 한 개와 설정 파일 하나로 제공한다([compose.yaml:6-14](../../mac-server/nats/compose.yaml#L6)).
Pi 는 C 로 작성해야 하는데 `nats.c` 의 `js_Publish` 가 PubAck 를 돌려준다. HTTP 직접 전송이면 Mac 이 꺼졌을 때의 보관과 재시도를 직접 만들어야 한다.
Kafka 나 MQTT 를 실제로 시험해 비교한 적은 없다고 답하는 것이 정확하다.

**Q11. 왜 SSH 터널인가? Tailscale 이 이미 있는데?**
브로커는 TLS 없이 비밀번호 인증만 쓰고 Mac loopback 에만 바인딩되어 있다([compose.yaml:10](../../mac-server/nats/compose.yaml#L10)).
문서는 브로커를 loopback 에 두고 기존 SSH 터널로만 접근하게 하라고 적는다([nats/README.md:44-46](../../mac-server/nats/README.en.md#L46)).
터널은 Mac 이 Pi 로 여는 역방향 포워딩이라 Pi 에는 Mac 으로 들어오는 자격이 필요 없고, Pi 의 포워딩 포트도 loopback 이다
([plist:21](../../mac-server/network/com.argos.tailscale-ingest-tunnel.plist#L21)). pi0805 템플릿은 호스트 이름을 Tailscale MagicDNS 로 고정하고
호스트 키를 엄격히 확인해 다른 네트워크로 넘어가지 않게 한다([plist:10-13](../../mac-server/network/com.argos.tailscale-ingest-tunnel.plist#L10)).
단점은 Mac 사용자 세션과 launchd 에 의존하는 점이다.

**Q12. `ARGOS_EVENTS` 는 지금 무엇을 나르나?**
`argos.video.segment.available` 하나뿐이다([setup.py:58](../../mac-server/nats/setup.py#L58)). Mac 의 웹캠 레코더가 클립 파일을 저장한 뒤
파일 참조(JSON)를 `Nats-Msg-Id` 와 함께 publish 한다([recorder.py:70-73](../../mac-server/video-ingest/recorder.py#L70)).
이벤트 consumer 는 이를 `kind='video'` 로 저장하고, `source` 가 `pi0805-` 같은 접두어로 시작하면 장치와 사용자를 채운다
([events.py:86-98](../../mac-server/ingest/argos_ingest/events.py#L86)). UWB·radar·LoRa 는 2026-10-12 부터 오지 않으며, 그런 subject 가 오더라도 `other` 로만 남는다.

**Q13. 어떻게 테스트했나?**
decoder 와 이벤트 projection 은 외부 의존 없이 도는 단위 테스트가 있다([test_ingest.py:41-109](../../mac-server/ingest/tests/test_ingest.py#L41),
[test_events.py:20-53](../../mac-server/ingest/tests/test_events.py#L20)). DB 와 JetStream 통합 테스트는 격리된 DB·브로커를 환경변수로 줄 때만 돌고,
DB 일시 오류 뒤 재시도, 독 메시지, consumer 가 꺼진 동안 쌓인 메시지의 재개를 확인한다([test_ingest.py:185-222](../../mac-server/ingest/tests/test_ingest.py#L185)).
`test_service.py` 는 mock 으로 rider 별 인자와 종료 동작을 본다. 브로커 권한은 `verify.py` 가 실제 브로커에서 점검한다.
하드웨어 없는 전체 경로는 `sim-stack` 으로 돌린다(다른 문서 담당).

**Q14. 이 컴포넌트에서 가장 약한 부분은?**
세 가지이다. 첫째, GPS 중복이 DB 에 남는데 이를 식별할 키를 저장하지 않는다. 둘째, 한 건씩 순서 처리와 무제한 재전달이 합쳐져
계속 실패하는 메시지 하나가 rider 의 수집을 막을 수 있다([consumer.py:53-56](../../mac-server/ingest/argos_ingest/consumer.py#L53)).
셋째, 브로커·Mac·터널이 모두 단일 장애점이고 Pi 쪽 버퍼는 RAM 뿐이다. 실제 주행 데이터로 검증하지 못했다는 점도 숨기지 않는다.

## 30초 답변

Pi 는 GPS 점 하나를 protobuf 로 만들어 SSH 터널을 통해 Mac 의 NATS JetStream 에 publish 하고, 브로커가 디스크에 쓴 뒤 확인을 돌려줄 때까지 메모리에서 재전송한다.
Mac 의 `argos-ingest` 는 rider 마다 따로 있는 스트림을 durable pull consumer 로 한 건씩 읽어, 검증하고, 한 트랜잭션으로 `app.gps_points` 에 넣은 뒤에만 ack 한다.
그래서 DB 나 프로세스가 죽어도 메시지는 브로커에 남아 다시 전달되며, 그 대가로 같은 점이 두 번 저장될 수 있는 at-least-once 이다.
잘못된 메시지는 재전달을 끊고, DB 오류는 5초 뒤 다시 시도한다.
브로커와 Mac 이 한 대뿐이고 Pi 의 버퍼가 RAM 이라는 점이 한계이다.
