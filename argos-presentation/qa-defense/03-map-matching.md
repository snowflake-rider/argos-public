# 03. 맵 매칭 (matcher · OSRM)

## 한 줄 요약

`argos-ingest` 안의 매처가 `app.gps_points` 에 새로 들어온 raw fix 를 라이더별로 1초마다 읽어,
같은 기기의 연속한 두 fix 를 OSRM `/match` 에 보내고, 검증을 통과한 경로의 좌표들을
`is_raw=false` 행으로 같은 테이블에 덧붙인다.

## 역할과 경계

**하는 일**

- 라이더 1, 2 각각에 대해 새 raw 행을 `point_id` 오름차순으로 읽는다 ([matcher.py:298-304](../../mac-server/ingest/argos_ingest/matcher.py#L298)).
- 품질이 낮은 fix 를 버리고(Pi 는 `hdop ≤ 10`, 휴대폰은 정확도 `≤ 25 m`), 기기별로 직전 fix 와 쌍을 만든다 ([matcher.py:279-286](../../mac-server/ingest/argos_ingest/matcher.py#L279), [matcher.py:309](../../mac-server/ingest/argos_ingest/matcher.py#L309)).
- 쌍마다 OSRM `/match/v1/bike` 를 한 번 호출하고 응답을 검증한다 ([matcher.py:204-233](../../mac-server/ingest/argos_ingest/matcher.py#L204), [matcher.py:89-142](../../mac-server/ingest/argos_ingest/matcher.py#L89)).
- 경로의 각 좌표에 두 fix 사이의 균등한 시각을 붙여 저장한다 ([matcher.py:166-201](../../mac-server/ingest/argos_ingest/matcher.py#L166), [match_store.py:142-159](../../mac-server/ingest/argos_ingest/match_store.py#L142)).

**하지 않는 일**

- raw 행을 고치거나 지우지 않는다. 매처 코드가 INSERT 만 하기 때문이고, 권한으로 막혀 있지는 않다. 매처는 ingest 전체와 같은 역할 `argos_matched_ingest` 로 로그인하며 이 역할은 `app` 스키마 전체에 ALL 권한을 가진다 ([schema.sql:265-272](../../mac-server/postgres/sql/schema.sql#L265)).
- 과거 데이터를 다시 매칭하지 않는다(백필 없음, [matcher.py:264-276](../../mac-server/ingest/argos_ingest/matcher.py#L264)).
- NATS 를 쓰지 않는다. 입력도 출력도 PostgreSQL 이다.
- 경로 안내(routing)를 하지 않는다. `/route`, `/nearest` 는 매처가 부르지 않는다. `/nearest` 는 OSRM 컨테이너의 healthcheck 와 검증 스크립트만 쓴다 ([compose.yaml:23](../../argos-osrm/compose.yaml#L23), [verify.mjs:36](../../argos-osrm/verify.mjs#L36)).
- 속도나 정차를 추정하지 않는다. 시각은 좌표 개수로 균등 분할한 값이다.

**앞뒤 컴포넌트**

- 앞: GPS 컨슈머 `store.py` 가 Pi fix 를, 중앙 API 의 `add_phone_points` 가 휴대폰 fix 를 `is_raw=true` 로 넣는다 ([store.py:44-68](../../mac-server/ingest/argos_ingest/store.py#L44), [sessions.py:166-188](../../mac-server/api/argos_api/sessions.py#L166)).
- 옆: OSRM 컨테이너 `argos-osrm-osrm-1`, Mac `127.0.0.1:15000` ([compose.yaml:15](../../argos-osrm/compose.yaml#L15)).
- 뒤: 중앙 API 의 `history.py` 가 주행 기록을 만들 때 매칭된 점을 읽는다 ([history.py:60-114](../../mac-server/api/argos_api/history.py#L60)).

## 파일 지도

| 파일 | 줄 수 | 책임 |
| --- | --- | --- |
| [mac-server/ingest/argos_ingest/matcher.py](../../mac-server/ingest/argos_ingest/matcher.py) | 351 | 정책(쌍 경계, 품질), OSRM 요청, 응답 검증, 시각 부여, 라이더별 루프 |
| [mac-server/ingest/argos_ingest/match_store.py](../../mac-server/ingest/argos_ingest/match_store.py) | 159 | 저장 전 마지막 검사(`check`), `details` 구성, 한 트랜잭션 INSERT |
| [mac-server/ingest/argos_ingest/config.py](../../mac-server/ingest/argos_ingest/config.py) | 17 | 공유 상수: `RIDERS`, `PHONE_DEVICES`, `MAX_GAP_MS`, `MIN_CONFIDENCE`, `MAX_MATCH_POINTS` |
| [mac-server/ingest/argos_ingest/db.py](../../mac-server/ingest/argos_ingest/db.py) | 63 | 접속(`connect_timeout=5`), advisory lock, 매처용 DSN |
| [mac-server/ingest/argos_ingest/service.py](../../mac-server/ingest/argos_ingest/service.py) | 86 | 컨테이너 진입점. 매처를 asyncio task 로 시작 |
| [mac-server/ingest/tests/test_matcher.py](../../mac-server/ingest/tests/test_matcher.py) | 171 | 정책·검증·시각·루프 단위 테스트(OSRM, DB 는 mock) |
| [mac-server/ingest/tests/test_match_store.py](../../mac-server/ingest/tests/test_match_store.py) | 271 | `check` 단위 테스트와, 환경변수로 켜는 PostgreSQL 테스트 |
| [mac-server/ingest/MATCHED.md](../../mac-server/ingest/MATCHED.md) | 115 | 매칭 정책과 저장 행 형식 설명 |
| [mac-server/api/argos_api/history.py](../../mac-server/api/argos_api/history.py) | 197 | 읽는 쪽: 휴대폰 우선, Pi 로 빈 곳 채움, 매칭 점으로 raw 대체 |
| [mac-server/postgres/sql/schema.sql](../../mac-server/postgres/sql/schema.sql) | 272 | `app.gps_points`, 주행 연결 트리거, 주행 밖 점 삭제 job, 역할 권한 |
| [argos-osrm/compose.yaml](../../argos-osrm/compose.yaml) | 32 | OSRM 컨테이너: 고정 이미지, MLD, 4 CPU, 4 GiB, loopback 포트 |
| [argos-osrm/bicycle.lua](../../argos-osrm/bicycle.lua) | 36 | 프로필: OSRM 기본 bicycle 에서 철도·페리·대중교통 제외 |
| [argos-osrm/build-korea.sh](../../argos-osrm/build-korea.sh) | 77 | 한국 PBF 내려받기, extract → partition → customize, 체크섬·manifest |
| [argos-osrm/verify.mjs](../../argos-osrm/verify.mjs) | 94 | 엔진 점검: 6개 지점 nearest, 5개 route, 합성 trace match |
| [argos-osrm/test-profile.sh](../../argos-osrm/test-profile.sh) | 41 | 작은 합성 지도로 프로필 접근 규칙 6개 확인 |

## 핵심 흐름

1. **시작.** `service.py` 가 GPS 컨슈머, 이벤트 컨슈머와 함께 `matcher.run(stop, dsn)` 을 task 로 만든다 ([service.py:56](../../mac-server/ingest/argos_ingest/service.py#L56)). `dsn` 은 `db.DSN`, 곧 빈 문자열이라 libpq 가 `PGHOST/PGUSER/PGPASSWORD` 환경변수를 쓴다. GPS·이벤트 컨슈머도 같은 로그인이다 ([db.py:4-8](../../mac-server/ingest/argos_ingest/db.py#L4), [nats/compose.yaml:30](../../mac-server/nats/compose.yaml#L30)).
2. **라이더별 루프.** `RIDERS = (1, 2)` 마다 `rider_loop` 코루틴이 돈다. 한 번의 `step` 은 `asyncio.to_thread` 로 스레드에서 실행된다(DB 와 HTTP 가 동기 호출이기 때문) ([matcher.py:335-351](../../mac-server/ingest/argos_ingest/matcher.py#L335)).
3. **시작 위치.** 첫 `step` 에서 `start_state` 가 최근 10분 raw 행 중 가장 큰 `point_id` 를 `cursor` 로, DB 의 `clock_timestamp()` 를 `since` 로 잡는다. 그 이전 행은 읽지 않는다 ([matcher.py:271-276](../../mac-server/ingest/argos_ingest/matcher.py#L271)).
4. **새 raw 행 읽기.** `user_id`, `is_raw`, `received_at >= since`, `point_id > cursor` 조건으로 `point_id` 순 최대 `BATCH_ROWS = 200` 행. `statement_timeout` 은 10초 ([matcher.py:295-304](../../mac-server/ingest/argos_ingest/matcher.py#L295), [matcher.py:37](../../mac-server/ingest/argos_ingest/matcher.py#L37)).
5. **품질 필터.** `usable` 이 위치·시각이 없는 행, Pi 의 `hdop > 10`, 휴대폰의 정확도 `> 25 m` 를 버린다. 버린 행도 `cursor` 는 넘어간다 ([matcher.py:306](../../mac-server/ingest/argos_ingest/matcher.py#L306), [matcher.py:324-325](../../mac-server/ingest/argos_ingest/matcher.py#L324)).
6. **기기별 쌍.** `state["previous"][device]` 가 있으면 그 fix 와 지금 fix 를 `match_pair` 에 넘긴다. 없으면 지금 fix 를 기억만 한다 ([matcher.py:309-322](../../mac-server/ingest/argos_ingest/matcher.py#L309)).
7. **경계 검사.** `boundary` 가 세션 변경, 초 단위로 증가하지 않는 시각, 120초 초과 간격, 직선 속도 15 m/s 초과를 걸러낸다. 걸리면 OSRM 을 부르지 않는다 ([matcher.py:51-66](../../mac-server/ingest/argos_ingest/matcher.py#L51), [matcher.py:241-243](../../mac-server/ingest/argos_ingest/matcher.py#L241)).
8. **OSRM 요청.** 두 점으로 `GET /match/v1/bike/...` , 타임아웃 10초, 응답 상한 512 KiB ([matcher.py:204-233](../../mac-server/ingest/argos_ingest/matcher.py#L204), [matcher.py:35](../../mac-server/ingest/argos_ingest/matcher.py#L35)).
9. **응답 검증.** `validate` 가 `matched` 를 돌려줄 때만 경로를 쓴다 ([matcher.py:89-142](../../mac-server/ingest/argos_ingest/matcher.py#L89)).
10. **시각 부여.** `timed_points` 가 leg 의 step 좌표를 이어 붙이고 좌표 `j` 에 `t0 + round(j·(t1−t0)/(n−1))` 을 준다 ([matcher.py:166-201](../../mac-server/ingest/argos_ingest/matcher.py#L166)).
11. **저장.** `match_store.store` 가 `check` 로 다시 검사하고, 두 advisory lock 을 잡은 뒤 모든 점을 한 트랜잭션으로 INSERT 한다. `is_raw` 는 SQL 에 `false` 로 고정되어 있다 ([match_store.py:24-28](../../mac-server/ingest/argos_ingest/match_store.py#L24), [match_store.py:142-159](../../mac-server/ingest/argos_ingest/match_store.py#L142)).
12. **주행 연결.** INSERT 트리거 `gps_session_link` 가 점의 `point_time` 이 속한 주행을 찾아 `session_id` 를 채운다. 주행 밖이면 NULL 이다 ([schema.sql:232-243](../../mac-server/postgres/sql/schema.sql#L232)).
13. **대기.** 읽은 행이 200개 미만이면 1초 기다리고 다시 4번으로 간다. 200개면 바로 다음 묶음을 읽는다 ([matcher.py:326](../../mac-server/ingest/argos_ingest/matcher.py#L326), [matcher.py:343-348](../../mac-server/ingest/argos_ingest/matcher.py#L343)).
14. **읽기.** `history.py` 의 `ROUTE_SQL` 이 주행 한 건의 raw 와 매칭 점을 합쳐 돌려준다 ([history.py:60-114](../../mac-server/api/argos_api/history.py#L60)).

## 핵심 코드

### 1. OSRM 요청

```python
    positions = ";".join(f"{f['longitude']:.8f},{f['latitude']:.8f}" for f in fixes)
    seconds = ";".join(str(f["ts_ms"] // 1000) for f in fixes)
    radiuses = ";".join(str(SNAP_RADIUS_M) for _ in fixes)
    url = (f"{base_url}/match/v1/bike/{positions}"
           "?overview=full&geometries=geojson&steps=true&tidy=false&gaps=ignore"
           f"&timestamps={seconds}&radiuses={radiuses}")
    # No proxy: OSRM is a local service.
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(url, timeout=timeout) as reply:
            body = reply.read(MAX_RESPONSE_BYTES + 1)
            ok = True
    except urllib.error.HTTPError as error:
        body = error.read(MAX_RESPONSE_BYTES + 1)
        ok = False
    except OSError:
        return False, None
```

[matcher.py:211-227](../../mac-server/ingest/argos_ingest/matcher.py#L211). 엔드포인트는 `match` 하나다. 좌표는 `경도,위도` 순서,
`timestamps` 는 초 단위(`ts_ms // 1000`), `radiuses` 는 점마다 `SNAP_RADIUS_M = 15` ([matcher.py:33](../../mac-server/ingest/argos_ingest/matcher.py#L33)).
`steps=true` 는 뒤에서 step 별 이동 수단과 형상을 검사하려고 켠다. `tidy=false` 와 `gaps=ignore` 는
OSRM 이 입력 점을 스스로 빼거나 trace 를 나누지 않게 한다(파라미터 의미는 OSRM 문서의 일반 지식이다.
간격 정책은 OSRM 대신 `boundary` 가 미리 적용한다). OSRM 은 `NoMatch` 를 HTTP 400 과 JSON 본문으로
답하므로 `HTTPError` 의 본문도 읽는다. 연결 실패(`OSError`)는 `(False, None)` 이다.

### 2. 쌍 하나의 판정: 최종 거절과 재시도의 구분

```python
    status = boundary(a, b)
    if status:
        return status
    fixes = [a, b]
    ok, response = request_match(base_url, fixes)
    status = validate(response, fixes)
    if (not ok and status != "no_match") or status == "invalid_response":
        return None
    if status != "matched":
        return status
    points = timed_points(response, fixes)
    if points is None:
        return "invalid_geometry"
    confidence = response["matchings"][0]["confidence"]
    try:
        event_id = match_store.store(dsn, rider, fixes, confidence, points)
    except match_store.InvalidMatch as exc:
        log.error("Rider %s pair %s-%s not stored: %s", rider, a["row"], b["row"], exc)
        return "rejected_by_store"
```

[matcher.py:241-259](../../mac-server/ingest/argos_ingest/matcher.py#L241). `fixes = [a, b]` 이므로 한 요청은 항상 두 점이다.
`None` 은 "나중에 같은 쌍을 다시 시도" 를 뜻한다: OSRM 에 닿지 못했거나 응답 형식이 이상할 때다.
문자열 상태(`no_match`, `low_confidence`, `snap_too_far` 등)는 최종 거절이며 그 쌍에는 점이 생기지 않는다.

### 3. 응답 검증의 앞부분

```python
    if response.get("code") in ("NoMatch", "NoSegment"):
        return "no_match"
    if response.get("code") != "Ok":
        return "invalid_response"
    routes = response.get("matchings")
    trace = response.get("tracepoints")
    # One matching means OSRM joined all fixes into a single path.
    if not isinstance(routes, list) or len(routes) != 1:
        return "split_match"
    route = routes[0] if isinstance(routes[0], dict) else {}
    legs = route.get("legs")
    if not number(route.get("confidence"), 0, 1):
        return "invalid_response"
    if route["confidence"] < MIN_CONFIDENCE:
        return "low_confidence"
```

[matcher.py:97-111](../../mac-server/ingest/argos_ingest/matcher.py#L97). `MIN_CONFIDENCE = 0.5` ([config.py:16](../../mac-server/ingest/argos_ingest/config.py#L16)).
이어지는 부분([matcher.py:117-141](../../mac-server/ingest/argos_ingest/matcher.py#L117))은 tracepoint 마다 스냅 거리가
`MAX_SNAP_DISTANCE_M = 50` 이하인지, leg 거리 ÷ 경과 시간이 15 m/s 이하인지, 모든 step 의 `mode` 가
`cycling` 또는 `pushing bike` 인지 본다. 하나라도 어긋나면 그 쌍은 저장되지 않는다.

### 4. 좌표에 시각 붙이기

```python
            result.append({
                "point_index": len(result),
                "after_row": before["row"],
                "before_row": after["row"],
                # Integer arithmetic for round(elapsed * j / (n - 1)).
                "ts_ms": before["ts_ms"] + (elapsed * j + (n - 1) // 2) // (n - 1),
                "latitude": lat,
                "longitude": lon,
            })
```

[matcher.py:192-200](../../mac-server/ingest/argos_ingest/matcher.py#L192). `after_row` 는 그 점이 "뒤따르는" raw fix(앞 fix)의 `point_id`,
`before_row` 는 "앞서는" raw fix(뒤 fix)의 `point_id` 다. 이름이 직관과 반대라 질문받기 쉽다.
시각은 좌표 순번에만 비례하고 좌표 사이 거리는 쓰지 않는다. 첫 점과 끝 점은 두 fix 의 시각과 정확히 같다.

### 5. 루프의 커서와 재시도

```python
            previous = state["previous"].get(device)
            if previous is not None:
                status = match_pair(rider, previous, fix, base_url, dsn)
                if status is None and state["deferrals"] < MAX_DEFERRALS:
                    # Leave the cursor before this row, so the pair is tried again.
                    state["deferrals"] += 1
                    return state, True
                if status is None:
                    log.error("Rider %s pair %s-%s skipped: OSRM gave no usable answer",
                              rider, previous["row"], point_id)
                elif status != "matched":
                    log.info("Rider %s %s pair %s-%s not matched: %s",
                             rider, device, previous["row"], point_id, status)
            state["previous"][device] = fix
            state["deferrals"] = 0
        state["cursor"] = point_id
        state["since"] = received_at
```

[matcher.py:309-325](../../mac-server/ingest/argos_ingest/matcher.py#L309). 워터마크는 메모리의 `cursor`(`point_id`)와 `since`(`received_at`) 두 값이다.
재시도할 때는 커서를 올리지 않고 돌아가므로 다음 `step` 이 같은 행부터 다시 읽는다.
`MAX_DEFERRALS = 30` 번 미룬 뒤에는 그 쌍을 건너뛴다 ([matcher.py:38](../../mac-server/ingest/argos_ingest/matcher.py#L38)).
`previous` 가 기기 이름으로 나뉘어 있어 Pi 체인과 휴대폰 체인이 섞이지 않는다.

### 6. 저장

```python
    check(fixes, confidence, points)
    with db.connect(dsn) as conn:
        conn.execute("SET LOCAL statement_timeout = '15s'")
        conn.execute("SET LOCAL lock_timeout = '5s'")
        db.lock_gps_inserts(conn)
        db.lock_user(conn, rider)
        user = conn.execute("SELECT userpi FROM app.users WHERE user_id=%s", (rider,)).fetchone()
        require(user is not None, "user is not registered")
        session = stored_session_id(conn, rider, fixes[0]["session"])
        received = conn.execute("SELECT clock_timestamp()").fetchone()[0]
        # Matched rows keep the GPS source they came from: the Pi or the paired phone.
        device = fixes[0].get("device") or user[0]
        with conn.cursor() as cur:
            cur.executemany(INSERT, point_rows(rider, device, session, received,
                                               fixes, confidence, points))
```

[match_store.py:144-158](../../mac-server/ingest/argos_ingest/match_store.py#L144). `with db.connect(...)` 블록 하나가 트랜잭션 하나다
([db.py:18-20](../../mac-server/ingest/argos_ingest/db.py#L18)). 한 쌍의 점은 전부 들어가거나 전부 안 들어간다.
`lock_user` 는 API 가 Start/Pause/Stop 과 휴대폰 업로드에 잡는 것과 같은 lock 이라, 점을 넣는 동안
주행이 시작되거나 끝나지 않는다 ([db.py:41-47](../../mac-server/ingest/argos_ingest/db.py#L41), [sessions.py:49](../../mac-server/api/argos_api/sessions.py#L49)).
원본과의 연결은 `details` 의 `after_row`, `before_row`, `event_id` 로 남는다 ([match_store.py:108-118](../../mac-server/ingest/argos_ingest/match_store.py#L108)).

### 7. 읽는 쪽: 매칭 점이 raw 를 대체하는 조건

```sql
        FROM app.gps_points m
        WHERE m.user_id = %(user)s AND m.session_id = %(session)s
          AND m.device IN (%(phone)s, %(pi)s) AND NOT m.is_raw
          AND m.point_time BETWEEN %(started)s AND COALESCE(%(stopped)s, %(snapshot)s)
          AND m.received_at <= %(snapshot)s
          AND m.lat IS NOT NULL AND m.lon IS NOT NULL
          AND EXISTS (SELECT FROM measured r WHERE r.point_id = (m.details->>'after_row')::bigint)
          AND EXISTS (SELECT FROM measured r WHERE r.point_id = (m.details->>'before_row')::bigint)
```

[history.py:90-97](../../mac-server/api/argos_api/history.py#L90). `measured` 는 휴대폰 fix 전부와, 앞뒤 `PHONE_COVER_SECONDS = 5` 초 안에
휴대폰 fix 가 없는 Pi fix 다 ([history.py:10](../../mac-server/api/argos_api/history.py#L10), [history.py:75-82](../../mac-server/api/argos_api/history.py#L75)).
매칭 점은 그 양쪽 raw fix 가 모두 `measured` 에 있을 때만 쓰인다. 어떤 매칭에도 쓰이지 않은 raw fix 는
측정값 그대로 나간다 ([history.py:106-109](../../mac-server/api/argos_api/history.py#L106)). 응답의 각 점에는 `matched` 불리언이 붙는다 ([history.py:124](../../mac-server/api/argos_api/history.py#L124)).

## 설계 결정과 근거

| 결정 | 버린 대안 | 이유 | 근거 코드 |
| --- | --- | --- | --- |
| Mac 에서 매칭 | Pi 에서 매칭(2026-10-12 까지의 방식) | OSRM 그래프와 엔진이 Mac 에만 있다(메모리 상한 4 GiB). 휴대폰 GPS 는 Mac API 로만 들어오므로 두 소스를 다 매칭할 수 있는 곳은 Mac 뿐이다. Pi SQLite, 매칭 전용 스트림, OSRM 터널이 사라진다 | [compose.yaml:12](../../argos-osrm/compose.yaml#L12), [sessions.py:166](../../mac-server/api/argos_api/sessions.py#L166), [MATCHED.md:110-115](../../mac-server/ingest/MATCHED.en.md#L112) |
| DB 폴링(1초) | NATS 로 매칭 요청 전달 | 커밋된 행만 보면 되고 별도 스트림이 필요 없다. 휴대폰 행은 NATS 를 거치지 않는다 | [matcher.py:298-304](../../mac-server/ingest/argos_ingest/matcher.py#L298), [matcher.py:346](../../mac-server/ingest/argos_ingest/matcher.py#L346) |
| 연속 두 점씩 요청 | 긴 윈도(여러 점)를 한 번에 요청 | 이전 Pi 매처의 정책을 그대로 옮겼다고 코드가 밝힌다. 쌍마다 독립이라 한 쌍의 실패가 다른 쌍에 번지지 않고, 저장 단위와 원본 연결이 단순하다(후자는 코드 구조에서 읽은 해석) | [matcher.py:12-13](../../mac-server/ingest/argos_ingest/matcher.py#L12), [matcher.py:244](../../mac-server/ingest/argos_ingest/matcher.py#L244) |
| 기기별 별도 체인 | Pi 와 휴대폰 fix 를 시간순으로 섞어 한 체인 | 두 수신기는 오차가 서로 달라 섞으면 지그재그가 된다(해석). 코드상으로도 `source_session_id` 가 달라 섞인 쌍은 `session_change` 로 거절된다 | [matcher.py:309](../../mac-server/ingest/argos_ingest/matcher.py#L309), [matcher.py:56](../../mac-server/ingest/argos_ingest/matcher.py#L56), [sessions.py:188](../../mac-server/api/argos_api/sessions.py#L188) |
| 매칭 점을 같은 테이블에 `is_raw=false` 로 | 별도 `matched_points` 테이블 | 테이블 하나에서 주행 연결 트리거와 읽기 쿼리를 공유한다. AGENTS.md 가 예전 `matched_events/matched_points` 재도입을 금한다 | [match_store.py:24-28](../../mac-server/ingest/argos_ingest/match_store.py#L24), [schema.sql:110](../../mac-server/postgres/sql/schema.sql#L110) |
| append-only, 중복 제거 없음 | `event_id` 유니크 제약 | GPS 저장 전체가 append-only 다. `details` 는 "deduplication key 가 아니다" 라고 스키마 주석에 있다 | [schema.sql:123](../../mac-server/postgres/sql/schema.sql#L123), [test_match_store.py:169-185](../../mac-server/ingest/tests/test_match_store.py#L169) |
| 재시작 시 최신 지점부터 | 커서를 DB 에 저장하고 이어서 | 상태 저장소가 필요 없고 같은 쌍을 두 번 매칭할 일이 없다. 대가는 중단 구간이 매칭되지 않는 것 | [matcher.py:264-276](../../mac-server/ingest/argos_ingest/matcher.py#L264) |
| 검증을 두 번(`validate`, `check`) | OSRM 응답을 그대로 신뢰 | 저장 직전의 `check` 는 OSRM 형식과 무관하게 "점들이 fix 를 순서대로, 시간 안에서 지난다" 만 본다 | [match_store.py:50-89](../../mac-server/ingest/argos_ingest/match_store.py#L50) |
| ingest 전체가 슈퍼유저 아닌 역할 하나로 로그인 | 매처만 좁은 권한의 별도 역할을 쓰고 컨슈머는 DB 소유자로 로그인(커밋 `83db76c` 이전 구조) | 로그인이 하나로 줄고 DB 소유자 계정을 쓰지 않는다. 대신 매처도 `app` 전체 권한을 갖는다 | [schema.sql:265-272](../../mac-server/postgres/sql/schema.sql#L265), [db.py:4-8](../../mac-server/ingest/argos_ingest/db.py#L4) |
| 철도·페리 제외 프로필 | OSRM 기본 bicycle 프로필 | GPS 공백을 열차나 배로 메우는 경로를 추론하지 않게 한다. 매처도 step `mode` 를 다시 확인한다 | [bicycle.lua:1-12](../../argos-osrm/bicycle.lua#L1), [matcher.py:138](../../mac-server/ingest/argos_ingest/matcher.py#L138) |

## 실패 시 동작

- **OSRM 다운·타임아웃.** `request_match` 가 `(False, None)` 을 주고 `match_pair` 는 `None` 을 돌려준다. 루프는 커서를 그대로 두고 1초 뒤 같은 쌍을 다시 시도한다. 30번 미룬 뒤에는 `log.error` 를 남기고 그 쌍을 건너뛴다 ([matcher.py:312-318](../../mac-server/ingest/argos_ingest/matcher.py#L312)). raw 저장은 다른 worker 라 영향이 없다.
- **OSRM 이 `NoMatch`/`NoSegment`.** HTTP 400 이지만 본문을 읽어 `no_match` 로 최종 처리한다. 재시도하지 않는다 ([matcher.py:97-98](../../mac-server/ingest/argos_ingest/matcher.py#L97), [matcher.py:247](../../mac-server/ingest/argos_ingest/matcher.py#L247)).
- **낮은 confidence.** 0.5 미만이면 `low_confidence`. 점을 만들지 않고 `log.info` 만 남긴다. 그 구간은 기록에서 raw fix 그대로 보인다 ([history.py:106-109](../../mac-server/api/argos_api/history.py#L106)).
- **형식이 이상한 응답, 512 KiB 초과, JSON 아님.** `invalid_response` → `None` → OSRM 다운과 같은 재시도 경로.
- **DB 오류(접속 실패, lock 5초 초과, statement timeout).** `psycopg.Error` 가 `step` 밖으로 나가 `rider_loop` 가 잡는다. 로그를 남기고 1초 뒤 다시 한다. 예외 전에 처리한 행까지는 커서가 이미 올라가 있고, 실패한 쌍은 미룸 횟수와 무관하게 다시 시도된다 ([matcher.py:339-342](../../mac-server/ingest/argos_ingest/matcher.py#L339)).
- **저장 검사 실패.** `InvalidMatch` → `rejected_by_store`, 최종 거절. 아무 행도 들어가지 않는다 ([matcher.py:257-259](../../mac-server/ingest/argos_ingest/matcher.py#L257)).
- **프로세스 재시작.** 커서는 메모리에만 있다. 재시작 후 `start_state` 가 최신 raw 행 뒤에서 시작하므로 이미 매칭한 쌍을 다시 매칭하지 않는다. 대신 멈춰 있던 동안 들어온 fix 는 매칭되지 않는다. `previous` 도 비어 있어 재시작 뒤 첫 fix 는 쌍의 시작점만 된다.
- **worker 하나가 죽음.** `service.run` 은 task 하나가 끝나면 프로세스를 끝내고(종료 코드 1) Docker `restart: unless-stopped` 가 전부 다시 띄운다 ([service.py:59-62](../../mac-server/ingest/argos_ingest/service.py#L59), [nats/compose.yaml:20](../../mac-server/nats/compose.yaml#L20)).
- **중복 raw 행.** JetStream 재전달은 raw 행을 다시 덧붙인다. 원본과 사본 사이의 쌍은 같은 초라서 `non_monotonic` 으로 거절되지만, 사본들끼리의 연속 쌍은 다시 매칭되어 다른 `event_id` 의 매칭 점이 한 벌 더 생긴다. 이것은 코드에서 따라간 결과이며 실제로 재현해 보지는 않았다.
- **순서가 뒤바뀐·튀는 fix.** 시각이 뒤로 가면 `non_monotonic`, 15 m/s 초과면 `implausible_speed` 로 그 쌍만 빠진다. 거절된 뒤에도 `previous` 는 새 fix 로 바뀌므로 튄 fix 다음 쌍도 거절될 수 있다 ([matcher.py:322](../../mac-server/ingest/argos_ingest/matcher.py#L322)).
- **주행 밖의 점.** 매칭은 주행 밖에서도 계속되지만, `session_id IS NULL` 인 행은 raw 든 매칭이든 삭제 job 이 1분 뒤 지운다 ([schema.sql:248-255](../../mac-server/postgres/sql/schema.sql#L248)).

## 한계와 알려진 문제

- **실제 주행으로 검증되지 않았다.** AGENTS.md 의 Open items: 두 Pi 모두 실내라 GPS fix 가 없었고, 야외 주행 뒤 `is_raw=false` 행이 생기는지와 History 에 보이는지가 확인되지 않았다. 지금 있는 근거는 mock 단위 테스트, OSRM 엔진의 합성 trace 점검, 이전 Pi 매처의 기록 이벤트를 `check` 에 통과시키는 선택적 테스트뿐이다.
- **두 점 매칭은 맥락이 약하다.** HMM 맵 매칭은 여러 관측을 함께 볼 때 평행 도로를 가려낸다. 두 점만 보내면 전후 맥락이 없어 쌍마다 다른 도로로 붙을 수 있다. 쌍 사이의 연속성을 강제하는 코드는 없다.
- **상수의 근거가 측정이 아니다.** 15 m 반경, 50 m 스냅 한계, 0.5 confidence, 15 m/s, 120초는 이전 Pi 매처에서 옮겨 온 값이고, 실제 주행 데이터로 조정한 기록은 코드에서 확인하지 못했다.
- **OSRM 장애 중에는 건너뛰는 쌍이 생긴다.** 쌍마다 최대 30번(각 1초 대기 + 요청 시간) 시도한 뒤 포기한다. 포기한 쌍과 재시작으로 지나친 구간을 나중에 다시 매칭하는 수단이 없다.
- **미룸 횟수는 라이더당 하나다.** `deferrals` 는 기기별이 아니라 `state` 에 하나라서, Pi 쌍과 휴대폰 쌍이 번갈아 미뤄지면 횟수를 나눠 쓴다 ([matcher.py:276](../../mac-server/ingest/argos_ingest/matcher.py#L276)).
- **휴대폰 행을 놓칠 수 있는 경쟁 조건(코드 분석, 미재현).** 매처는 `received_at >= since` 도 조건으로 건다. Pi 행의 `received_at` 은 lock 을 잡은 뒤의 `clock_timestamp()` 이지만 ([store.py:64](../../mac-server/ingest/argos_ingest/store.py#L64)) 휴대폰 행은 컬럼 기본값 `now()`, 즉 트랜잭션 시작 시각이다 ([schema.sql:89](../../mac-server/postgres/sql/schema.sql#L89), [sessions.py:185-188](../../mac-server/api/argos_api/sessions.py#L185)). 휴대폰 업로드가 사용자 lock 을 기다리는 사이 Pi 배치가 먼저 커밋되고 매처가 그것을 읽으면, 뒤늦게 커밋된 휴대폰 행은 `point_id` 는 크지만 `received_at` 이 `since` 보다 앞서 조회에서 빠진다.
- **시각은 균등 분할이다.** 신호 대기처럼 한 쌍 안에서 속도가 변해도 좌표는 같은 간격의 시각을 받는다. 매칭 점의 속도 값은 없고, 읽는 쪽이 `after_row` fix 의 측정 속도를 붙인다 ([history.py:101-103](../../mac-server/api/argos_api/history.py#L101)).
- **쌍의 끝점이 겹친다.** 쌍 k 의 마지막 점과 쌍 k+1 의 첫 점은 같은 fix 시각을 가진 서로 다른 행이다. `history.py` 는 이를 합치지 않고 `(point_time, point_id)` 순으로 둘 다 돌려준다.
- **읽는 쪽과 품질 기준이 다르다.** 매처는 Pi fix 에 `hdop ≤ 10` 을 요구하지만 `history.py` 는 `fix_quality > 0` 만 본다. hdop 이 나쁜 Pi fix 는 매칭되지 않고 raw 로 기록에 남는다 ([history.py:73](../../mac-server/api/argos_api/history.py#L73)).
- **매칭 지연.** fix 가 DB 에 커밋된 뒤 최대 1초 폴링 + OSRM 왕복만큼 늦는다. 실측값은 없다.
- **지도는 고정 시점이다.** Geofabrik `south-korea-261009` 추출본이다 ([build-korea.sh:6](../../argos-osrm/build-korea.sh#L6)). 그 뒤 생긴 길은 없다.

## 문서와 다른 점

- `argos-osrm/README.md` 는 장애 중 매처가 "OSRM 이 답할 때까지" 같은 쌍을 재시도한다고 쓰지만([README.md:32-33](../../argos-osrm/README.en.md#L34)), 코드는 30번 미룬 뒤 그 쌍을 건너뛴다 ([matcher.py:312-318](../../mac-server/ingest/argos_ingest/matcher.py#L312)). `MATCHED.md:21` 도 포기 조건을 적지 않는다.
- `argos-osrm/README.md` 는 중앙 API 도 OSRM 을 쓴다고 쓰지만([README.md:13-14](../../argos-osrm/README.en.md#L15), [README.md:38-39](../../argos-osrm/README.en.md#L40)), `mac-server/api/README.md:11` 과 `openapi.json` 은 API 가 OSRM 을 부르지 않는다고 하고 API 코드에도 OSRM 호출이 없다. AGENTS.md("used only by `argos-ingest`")가 코드와 맞다.
- `argos-osrm/README.md:21-25` 의 그림은 Pi → SSH 터널 → Mac 구조를 아직 그리고 있다. 같은 파일 본문과 `docs/OPERATIONS.md` 는 터널이 2026-10-12 에 제거되었다고 한다.
- `build-korea.sh:4` 주석("installed Pi runtime 과 같은 ARM64 build")과 README 의 "for pi0805 and pi2304" 는 Pi 가 OSRM 을 쓰던 때의 표현이다.
- `MATCHED.md`, AGENTS.md 의 매칭 정책 숫자(hdop 10, 25 m, 120초, 15 m/s, 0.5, 50 m)는 코드와 일치한다.

## 예상 질문과 답변

**Q1. 매처는 새 fix 를 어떻게 알아내는가? 이벤트인가 폴링인가?**
폴링이다. 라이더마다 `user_id`, `is_raw`, `received_at >= since`, `point_id > cursor` 로 최대 200행을 읽고, 200행 미만이면 1초 쉰다 ([matcher.py:298-304](../../mac-server/ingest/argos_ingest/matcher.py#L298), [matcher.py:346](../../mac-server/ingest/argos_ingest/matcher.py#L346)). `point_id` 순서가 커밋 순서와 같아야 하는데, ingest 의 GPS INSERT 는 `lock_gps_inserts` 로 한 번에 한 트랜잭션만 하도록 직렬화되어 있다 ([db.py:23-29](../../mac-server/ingest/argos_ingest/db.py#L23)). NATS 를 한 번 더 거치지 않아 구성 요소가 줄지만, 최대 1초의 지연이 생긴다.

**Q2. OSRM 의 어떤 API 를 어떤 파라미터로 부르는가?**
`GET /match/v1/bike/{lon,lat;lon,lat}` 하나다. `overview=full&geometries=geojson&steps=true&tidy=false&gaps=ignore` 에 `timestamps`(초)와 `radiuses=15;15` 를 붙인다 ([matcher.py:214-216](../../mac-server/ingest/argos_ingest/matcher.py#L214)). 타임아웃 10초, 응답 512 KiB 상한이다. `route` 와 `nearest` 는 매처가 쓰지 않는다.

**Q3. 한 번에 몇 점을 보내는가? 왜 두 점뿐인가?**
항상 두 점이다 ([matcher.py:244](../../mac-server/ingest/argos_ingest/matcher.py#L244)). 연속한 쌍이 한 점씩 겹치는 체인이다. 이전 Pi 매처의 정책을 그대로 옮긴 것이고 ([matcher.py:12-13](../../mac-server/ingest/argos_ingest/matcher.py#L12)), 쌍 단위라 실패 격리와 저장·원본 연결이 단순하다. 약점은 인정한다: 두 점으로는 HMM 이 쓸 맥락이 거의 없어 평행 도로 구분이 약하다. `validate` 와 `timed_points` 는 여러 점도 처리하도록 쓰여 있어(테스트가 세 점 경로를 확인한다, [test_matcher.py:66-70](../../mac-server/ingest/tests/test_matcher.py#L66)) 윈도를 늘릴 여지는 있다.

**Q4. HMM 맵 매칭은 어떻게 동작하는가?**
(OSRM 내부 동작에 대한 일반 지식이며 이 저장소 코드로 확인한 것이 아니다.) 각 GPS 점 주변 반경 안의 도로 위 후보를 은닉 상태로 둔다. 방출 확률은 GPS 점과 후보 사이 거리의 가우시안이고(`radiuses` 가 그 표준편차 역할), 전이 확률은 두 점의 직선 거리와 후보 사이 도로망 거리의 차이가 작을수록 높다. Viterbi 로 가장 그럴듯한 후보 열을 고른다(Newson & Krumm 2009 방식). 이 프로젝트의 코드는 그 결과의 `confidence`, 스냅 거리, leg 거리, 이동 수단을 다시 검사할 뿐이다.

**Q5. 품질 필터는 어디에 있고 왜 Pi 와 휴대폰 기준이 다른가?**
`usable` 한 곳이다 ([matcher.py:279-286](../../mac-server/ingest/argos_ingest/matcher.py#L279)). Pi 수신기는 HDOP 을, 휴대폰은 Core Location 의 정확도 반경(m)을 보고하고, 스키마 주석대로 둘은 서로 바꿔 쓸 수 없는 값이다 ([schema.sql:122](../../mac-server/postgres/sql/schema.sql#L122)). 그래서 `hdop ≤ 10` 과 `≤ 25 m` 를 따로 둔다. 필터에서 빠진 행도 커서는 넘어가며, raw 행 자체는 그대로 남는다.

**Q6. 왜 Pi 와 휴대폰을 따로 매칭하는가? 합치면 더 촘촘하지 않은가?**
`previous` 를 기기별로 두어 체인을 나눈다 ([matcher.py:309](../../mac-server/ingest/argos_ingest/matcher.py#L309), 테스트 [test_matcher.py:153-162](../../mac-server/ingest/tests/test_matcher.py#L153)). 두 수신기는 오차의 방향과 크기가 달라 번갈아 이으면 실제로 없던 좌우 이동이 생긴다. 또 같은 초의 fix 가 겹치면 `non_monotonic` 이 된다. 소스를 고르는 일은 읽는 쪽이 한다: 휴대폰 우선, 5초 안에 휴대폰 fix 가 없는 시간만 Pi ([history.py:75-82](../../mac-server/api/argos_api/history.py#L75)).

**Q7. 매칭 결과는 어떻게 저장되고 원본과 어떻게 연결되는가?**
`app.gps_points` 에 `is_raw=false` 행으로 들어간다. 시각과 위치만 있고 고도·속도·수신기 컬럼은 NULL 이다 ([match_store.py:24-28](../../mac-server/ingest/argos_ingest/match_store.py#L24)). `details` 에 `event_id`(`r<rider>:<session>:<첫 row>:<끝 row>:bike-v2`), `point_index`, `after_row`, `before_row`, `confidence`, `timestamp_method=uniform_index_v1` 가 들어간다 ([match_store.py:92-118](../../mac-server/ingest/argos_ingest/match_store.py#L92)). `after_row`/`before_row` 가 두 raw fix 의 `point_id` 다. 외래 키는 아니고 JSON 값이다. `device` 와 `source_session_id` 는 원본 fix 의 것을 따른다.

**Q8. OSRM 이 죽으면 GPS 가 유실되는가?**
raw GPS 는 유실되지 않는다. 컨슈머와 매처는 같은 프로세스의 별도 task 이고 매처는 raw 행을 읽기만 한다. 매칭은 같은 쌍을 1초 간격으로 최대 30번 미루고, 그 뒤에는 그 쌍을 건너뛴다 ([matcher.py:312-318](../../mac-server/ingest/argos_ingest/matcher.py#L312)). 건너뛴 구간은 기록에서 측정 fix 그대로 그려진다. 오래 끊기면 매칭되지 않은 구간이 남고, 이를 나중에 채우는 백필은 없다.

**Q9. 재시작하면 같은 구간을 두 번 매칭하지 않는가? 중복 방지 키가 있는가?**
중복 제거 키는 없다. 같은 match 를 두 번 저장하면 행이 두 벌 생긴다는 것을 테스트가 명시한다 ([test_match_store.py:169-185](../../mac-server/ingest/tests/test_match_store.py#L169)). 중복을 막는 것은 시작 위치다: 재시작하면 최근 10분 raw 행의 최대 `point_id` 뒤에서 시작하므로 이전 쌍을 다시 읽지 않는다 ([matcher.py:271-276](../../mac-server/ingest/argos_ingest/matcher.py#L271)). 대가는 중단 구간이 매칭되지 않는 것이다. 예외는 JetStream 재전달로 raw 행 자체가 중복될 때로, 사본끼리의 쌍은 다시 매칭된다.

**Q10. confidence 0.5 는 어떻게 정했는가? 낮으면 어떻게 되는가?**
`MIN_CONFIDENCE = 0.5` 이고 ([config.py:16](../../mac-server/ingest/argos_ingest/config.py#L16)) 이전 Pi 매처에서 옮겨 온 값이다. 실제 주행 데이터로 조정한 근거는 코드에서 확인하지 못했다. 미만이면 `low_confidence` 로 점을 만들지 않고 로그만 남긴다. confidence 외에도 스냅 거리 50 m, leg 속도 15 m/s, 자전거 모드, 단일 matching 을 함께 요구하므로 confidence 하나에만 기대지는 않는다 ([matcher.py:104-141](../../mac-server/ingest/argos_ingest/matcher.py#L104)).

**Q11. 매칭된 점의 시각은 믿을 수 있는가?**
양 끝 점의 시각은 raw fix 의 시각 그대로이고 `check` 가 이를 강제한다 ([match_store.py:88-89](../../mac-server/ingest/argos_ingest/match_store.py#L88)). 그 사이 점은 좌표 순번으로 균등 분할한 추정값이다 ([matcher.py:197](../../mac-server/ingest/argos_ingest/matcher.py#L197)). 좌표 간 거리를 반영하지 않으므로 한 쌍 안의 가감속은 표현되지 않는다. 쌍의 최대 간격이 120초로 묶여 있어 오차도 그 안에 머문다. 방법 이름을 `timestamp_method` 로 행마다 남겨 나중에 다른 방식과 구분할 수 있다.

**Q12. 동시성 문제는 없는가? ingest, API, 매처가 같은 테이블에 쓴다.**
세 곳 모두 INSERT 전에 같은 사용자별 advisory lock `(8767, user_id)` 을 잡는다 ([db.py:41-47](../../mac-server/ingest/argos_ingest/db.py#L41), [sessions.py:49](../../mac-server/api/argos_api/sessions.py#L49)). ingest 쪽 두 writer 는 `(8767, 71)` 도 잡아 `point_id` 순서와 커밋 순서를 맞춘다. 매처 저장은 `lock_timeout 5s` 라 오래 막히면 실패하고 다음 step 에 다시 시도한다 ([match_store.py:147](../../mac-server/ingest/argos_ingest/match_store.py#L147)). 남은 약점은 "한계" 에 적은 휴대폰 행의 `received_at` 경쟁 조건이다.

**Q13. 어떻게 테스트했는가?**
`test_matcher.py` 가 경계 조건, 검증 상태값, 시각 부여, 재시도와 커서, 기기별 체인을 OSRM·DB mock 으로 확인한다. `test_match_store.py` 는 `check` 를 단위로, 저장·원자성·세션 ID 처리는 `ARGOS_MATCH_TEST_POSTGRES=1` 일 때만 일회용 DB 에서 확인한다 ([test_match_store.py:127-128](../../mac-server/ingest/tests/test_match_store.py#L127)). OSRM 엔진은 `verify.mjs` 가 합성 trace 로 점검하지만 그 요청은 `radiuses=20`, `timestamps` 없음이라 매처의 요청과 같지 않다 ([verify.mjs:70-73](../../argos-osrm/verify.mjs#L70)). 실제 주행 GPS 로 끝까지 돌린 검증은 아직 없다.

**Q14. 이 컴포넌트에서 가장 약한 부분은?**
세 가지다. 첫째, 실제 주행으로 검증되지 않았다. 둘째, 두 점 매칭이라 맥락이 약하고 임계값이 실측 근거가 아니다. 셋째, 커서가 메모리에만 있고 백필이 없어 OSRM 장애나 재시작 구간은 매칭되지 않은 채 남는다. 다만 매칭은 raw 위에 덧붙이는 부가 정보라, 실패해도 원본 fix 와 주행 기록은 그대로다.

## 30초 답변

맵 매칭은 Mac 의 `argos-ingest` 컨테이너 안에서 돈다. 매처가 1초마다 DB 에서 라이더별 새 raw fix 를 읽어,
품질이 충분한 fix 를 기기별로 직전 fix 와 짝지어 OSRM 의 `/match` 에 보낸다.
confidence 0.5 이상, 스냅 50 m 이내, 자전거 모드, 15 m/s 이하인 답만 받아 경로 좌표에 균등한 시각을 붙이고,
원본 두 fix 의 `point_id` 와 함께 `is_raw=false` 행으로 같은 테이블에 덧붙인다.
OSRM 이 죽어도 raw GPS 는 그대로 쌓이고, 주행 기록은 매칭된 구간만 도로 위 점으로 바꿔 보여준다.
아직 실제 야외 주행으로는 검증하지 못했다.
