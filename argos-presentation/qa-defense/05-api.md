# 05. 중앙 API (Flask · Caddy · Tailscale)

> 커밋 `83db76c` 기준이다. 메인 작업 폴더의 미커밋 변경과 다른 점은 [00-overview.md](00-overview.md#커밋되지-않은-변경과의-차이)에 있다.

## 한 줄 요약

Mac 에서 도는 상태 없는 Flask 서비스 2개가 Caddy 라운드로빈 뒤에서 PostgreSQL `app` 스키마만 읽고 쓰며, iOS 앱에는 Google ID 토큰으로 주행 제어·휴대폰 GPS 업로드·이력 조회를, Mac 내부 서비스에는 공유 토큰으로 최신 위치 읽기만을 제공한다.

## 역할과 경계

**하는 일**

- 주행(ride) 수명주기: `app.sessions` 한 행을 Start/Pause/Resume/Finish 로 바꾼다 ([sessions.py:90](../../mac-server/api/argos_api/sessions.py#L90)).
- 휴대폰 GPS 배치를 `app.gps_points` 에 추가한다 ([sessions.py:166](../../mac-server/api/argos_api/sessions.py#L166)).
- 끝난 주행 목록과 경로를 페이지 단위로 돌려준다 ([history.py:127](../../mac-server/api/argos_api/history.py#L127)).
- rider 의 최신 위치, STM32 실내 측정값, 상대 rider 에 대한 한 문장(commentary)을 돌려준다.

**하지 않는 일**

- OSRM 을 부르지 않는다. 맵 매칭은 `argos-ingest` 가 하고 API 는 `is_raw=false` 행을 읽기만 한다 ([history.py:83-97](../../mac-server/api/argos_api/history.py#L83)).
- NATS 를 쓰지 않는다. `requirements.txt` 에 NATS 클라이언트가 없다 ([requirements.txt:1-6](../../mac-server/api/requirements.txt#L1)).
- LLM 이나 외부 AI API 를 부르지 않는다. `commentary.py` 는 `math` 와 `datetime` 만 import 한다 ([commentary.py:2-3](../../mac-server/api/argos_api/commentary.py#L2)).
- 계정을 만들지 않는다. `app.users` 에 이미 있는 활성 rider 만 통과한다 ([store.py:49-50](../../mac-server/api/argos_api/store.py#L49)).
- Pi 가 보내는 데이터를 받지 않는다. Pi 용 경로가 없다.

**앞뒤 연결**

| 방향 | 상대 | 방식 |
| --- | --- | --- |
| 들어옴 | iOS 앱 | Tailscale HTTPS → Caddy → API, `Authorization: Bearer <Google ID 토큰>` |
| 들어옴 | `argos_light.py` | `http://127.0.0.1:8767/v1/gps/latest`, 3초마다 rider 1·2 ([argos_light.py:16](../../mac-server/light/argos_light.py#L16), [:28](../../mac-server/light/argos_light.py#L28), [:106](../../mac-server/light/argos_light.py#L106)) |
| 들어옴 | STM32 피드(`argos-reverse-geocoding`) | 같은 경로 ([clients.py:46](../../mac-server/reverse-geocoding/argos_reverse/clients.py#L46)) |
| 나감 | PostgreSQL `argos` | psycopg 풀, 로그인 `argos_api_reader` ([compose.yaml:41-44](../../mac-server/api/compose.yaml#L41)) |
| 나감 | Google 인증서 엔드포인트 | ID 토큰 서명 검증용 공개키 조회, 타임아웃 5초 ([google_auth.py:31-35](../../mac-server/api/argos_api/google_auth.py#L31)) |

`gps-api/deploy/deploy.py`(이전 위치 `mac-server/team/`)는 이 API 를 부르지 않는다. 그 스크립트는 Pi 의 `gps-api`(포트 8766)를 다룬다 ([deploy.py:23](../../gps-api/deploy/deploy.py#L23)).

## 파일 지도

| 파일 | 줄 수 | 책임 |
| --- | --- | --- |
| [argos_api/app.py](../../mac-server/api/argos_api/app.py) | 445 | 접근 표, 인증, 요청 검증, 커서, 라우트 9개, 오류 응답 |
| [argos_api/sessions.py](../../mac-server/api/argos_api/sessions.py) | 189 | 주행 상태 전이, 12시간 만료, 샘플 재연결, 휴대폰 GPS 삽입 (유일한 쓰기) |
| [argos_api/history.py](../../mac-server/api/argos_api/history.py) | 197 | 끝난 주행 목록과 경로 SQL (휴대폰 우선, Pi 로 채움, 매칭 점 치환) |
| [argos_api/store.py](../../mac-server/api/argos_api/store.py) | 112 | 연결 풀, 트랜잭션 모드, 단순 읽기 5개 |
| [argos_api/commentary.py](../../mac-server/api/argos_api/commentary.py) | 69 | 두 rider 의 fix 로 방향·거리·속도를 계산하고 한국어 문장을 만드는 순수 함수 |
| [argos_api/google_auth.py](../../mac-server/api/argos_api/google_auth.py) | 47 | Google ID 토큰 검증 |
| [argos_api/devices.py](../../mac-server/api/argos_api/devices.py) | 12 | rider → Pi, Pi → 휴대폰 라벨 표 |
| [argos_api/\_\_main\_\_.py](../../mac-server/api/argos_api/__main__.py) | 43 | waitress 시작과 종료 처리 |
| [Caddyfile](../../mac-server/api/Caddyfile) | 24 | 로드밸런서 설정 |
| [compose.yaml](../../mac-server/api/compose.yaml) | 67 | `caddy` 1개와 `api` 2개 |
| [compose.tailscale.yaml](../../mac-server/api/compose.tailscale.yaml) | 28 | Tailscale 사이드카 (profile `tailscale`) |
| [tailscale/serve.json](../../mac-server/api/tailscale/serve.json) | 19 | HTTPS 443 → `127.0.0.1:8767`, Funnel 허용 |
| [Dockerfile](../../mac-server/api/Dockerfile) | 8 | `python:3.13-slim`, 사용자 `nobody` |
| [postgres/sql/roles/argos_api_reader.sql](../../mac-server/postgres/sql/roles/argos_api_reader.sql) | 28 | DB 로그인 `argos_api_reader` 와 권한 (`api/setup.py` 가 적용) |
| [setup.py](../../mac-server/api/setup.py) | 39 | 최초 설치: 비밀 파일 생성(0600)과 역할 적용 |
| [openapi.json](../../mac-server/api/openapi.json) | 1368 | 계약 문서. 경로 8개가 코드와 같다. 세부 스키마는 대조하지 않았다 |
| [tests/](../../mac-server/api/tests) | 966 | 테스트 모듈 6개 |

## 엔드포인트 지도

Flask 에 등록된 라우트는 아래 9개(경로 8개)가 전부다. `test_routes_are_exactly_the_documented_ones` 가 이 집합을 고정한다 ([test_api.py:66-79](../../mac-server/api/tests/test_api.py#L66)).

| 메서드 경로 | 인증 | 하는 일 | 처리 함수 |
| --- | --- | --- | --- |
| `GET /health` | 없음 | 네 테이블에 `LIMIT 0` 조회 후 `{"status":"ok"}` | [app.py:299](../../mac-server/api/argos_api/app.py#L299) |
| `GET /v1/session` | rider | 만료 처리 후 rider 의 가장 최근 주행 | [app.py:307](../../mac-server/api/argos_api/app.py#L307) |
| `POST /v1/session` | rider | `start` / `pause` / `resume` / `finish` 명령 하나 | [app.py:307](../../mac-server/api/argos_api/app.py#L307) |
| `POST /v1/session/points` | rider | 휴대폰 GPS 1~200개 저장, `{"stored": n}` | [app.py:319](../../mac-server/api/argos_api/app.py#L319) |
| `GET /v1/environment/latest` | rider | 최근 하루 안의 STM32 최신 측정값 | [app.py:331](../../mac-server/api/argos_api/app.py#L331) |
| `POST /v1/commentary` | rider | 상대 rider 에 대한 문장과 그 근거 값 | [app.py:337](../../mac-server/api/argos_api/app.py#L337) |
| `GET /v1/history` | rider | 끝난 주행 목록, 최신순, `limit` 1~100 (기본 30) | [app.py:365](../../mac-server/api/argos_api/app.py#L365) |
| `GET /v1/history/<session_id>/points` | rider | 끝난 주행 하나의 경로, `limit` 1~2000 (기본 2000) | [app.py:390](../../mac-server/api/argos_api/app.py#L390) |
| `GET /v1/gps/latest?user_id=N` | 공유 토큰 | rider 의 최신 raw 점과 `has_fix`, `age_seconds`, `stale` | [app.py:421](../../mac-server/api/argos_api/app.py#L421) |

`HEAD` 는 Flask 가 `GET` 라우트에 자동으로 붙인다. 등록되지 않은 경로는 공유 토큰 검사를 먼저 받고(401), 통과하면 404 를 받는다 ([app.py:223](../../mac-server/api/argos_api/app.py#L223), [:283-285](../../mac-server/api/argos_api/app.py#L283)).

## 핵심 흐름

주행 하나가 시작되어 이력으로 읽힐 때까지를 따라간다.

1. iOS 앱이 `https://argos-web-api.<tailnet>` 으로 요청한다. Tailscale 사이드카가 TLS 를 끝내고 `http://127.0.0.1:8767` 로 넘긴다 ([serve.json:9-13](../../mac-server/api/tailscale/serve.json#L9)). 사이드카는 Caddy 의 네트워크 네임스페이스를 공유한다 ([compose.tailscale.yaml:8](../../mac-server/api/compose.tailscale.yaml#L8)).
2. Caddy 가 Docker DNS 의 `api` A 레코드를 5초마다 다시 읽고 라운드로빈으로 한 인스턴스를 고른다 ([Caddyfile:10-13](../../mac-server/api/Caddyfile#L10)).
3. waitress 가 요청을 스레드 6개 중 하나에 넘긴다 ([\_\_main\_\_.py:22](../../mac-server/api/argos_api/__main__.py#L22)).
4. `authenticate` 가 경로로 인증 종류를 정한다. rider 경로면 Google ID 토큰을 검증하고 이메일로 `app.users` 를 찾아 `g.rider` 에 넣는다 ([app.py:215-244](../../mac-server/api/argos_api/app.py#L215)).
5. `POST /v1/session {"action":"start","request_id":...}`: 본문을 검증하고 ([app.py:143-157](../../mac-server/api/argos_api/app.py#L143)) 쓰기 트랜잭션에서 rider 별 advisory lock 을 잡은 뒤 행을 넣는다 ([sessions.py:97-101](../../mac-server/api/argos_api/sessions.py#L97), [:135-138](../../mac-server/api/argos_api/sessions.py#L135)). `session_id` 는 PostgreSQL 이 만든다 ([schema.sql:28](../../mac-server/postgres/sql/schema.sql#L28)).
6. 변경 뒤 `_relink` 가 주행 시작 이후 rider 의 `gps_points`, `telemetry` 행을 `app.session_at()` 결과에 맞춰 다시 연결한다 ([sessions.py:51-61](../../mac-server/api/argos_api/sessions.py#L51), [:119](../../mac-server/api/argos_api/sessions.py#L119)).
7. 주행 중 앱이 `POST /v1/session/points` 로 GPS 배치를 올린다. 검증 뒤 ([app.py:105-140](../../mac-server/api/argos_api/app.py#L105)) 주행 소유를 확인하고 주행의 Pi 로부터 `device` 라벨을 정해 삽입한다 ([sessions.py:176-189](../../mac-server/api/argos_api/sessions.py#L176)).
8. 삽입 트리거 `gps_session_link` 가 각 점의 측정 시각이 속한 주행을 `session_id` 에 넣는다. 일시정지 구간의 점은 `NULL` 이 된다 ([schema.sql:209-219](../../mac-server/postgres/sql/schema.sql#L209), [:242-243](../../mac-server/postgres/sql/schema.sql#L242)).
9. `pause` / `resume` / `finish` 는 `revision` 을 확인한 뒤 DB 시각 `clock_timestamp()` 로 행을 고친다 ([sessions.py:112-118](../../mac-server/api/argos_api/sessions.py#L112), [:143](../../mac-server/api/argos_api/sessions.py#L143)).
10. `GET /v1/history/<id>/points`: 끝난 주행인지 확인하고, 첫 페이지에서 수신 시각 기준선(`snapshot`)과 `source` 를 정한 뒤 `ROUTE_SQL` 한 번으로 페이지를 만든다 ([history.py:154-175](../../mac-server/api/argos_api/history.py#L154)).
11. 응답에 `Cache-Control: no-store` 와 `X-Content-Type-Options: nosniff` 가 붙고 ([app.py:259-263](../../mac-server/api/argos_api/app.py#L259)), Caddy 가 응답한 인스턴스를 `X-Argos-Api-Replica` 헤더에 적는다 ([Caddyfile:22](../../mac-server/api/Caddyfile#L22)).

## 핵심 코드

### 1. 경로가 인증 종류를 정한다

```python
    @app.before_request
    def authenticate():
        """Refuse the request unless its credential fits the path (see RIDER_PATHS)."""
        if request.path == '/health':
            return None
        path = '/v1/history' if request.path.startswith('/v1/history/') else request.path
        if path in RIDER_PATHS:
            return check_rider(post_allowed=RIDER_PATHS[path])
        return check_token()
```

[app.py:215-223](../../mac-server/api/argos_api/app.py#L215). 표 `RIDER_PATHS` ([app.py:38-44](../../mac-server/api/argos_api/app.py#L38))에 있는 경로는 Google 토큰만, 그 밖의 모든 경로(없는 경로 포함)는 공유 토큰만 받는다. 두 자격은 서로 대신 쓸 수 없다. 공유 토큰 쪽은 `hmac.compare_digest` 로 비교하고 `GET`/`HEAD` 만 허용한다 ([app.py:246-255](../../mac-server/api/argos_api/app.py#L246)).

### 2. Google ID 토큰 검증

```python
        try:
            claims = id_token.verify_oauth2_token(token, fetch, audience=self.client_id)
        except exceptions.TransportError as exc:
            raise IdentityUnavailable() from exc
        except (ValueError, exceptions.GoogleAuthError) as exc:
            raise InvalidIdentity('Invalid or expired Google sign-in') from exc
        email = claims.get('email', '').strip().lower()
        if not claims.get('sub') or claims.get('email_verified') is not True or not email:
            raise InvalidIdentity('Verified Google account required')
        # Existing registered accounts are Gmail. For external domains Google
        # must be authoritative (Workspace), not just a past email verifier.
        if not email.endswith('@gmail.com') and not claims.get('hd'):
            raise InvalidIdentity('Google-hosted account required')
        return email
```

[google_auth.py:34-47](../../mac-server/api/argos_api/google_auth.py#L34). 서명·발급자·만료·audience 는 `google-auth` 라이브러리가 확인하고, 코드는 그 위에 `sub`, `email_verified`, Gmail 또는 `hd` 클레임을 요구한다. 네트워크 오류는 503, 그 밖의 실패는 401 로 갈린다 ([app.py:233-236](../../mac-server/api/argos_api/app.py#L233)). 이어서 이메일로 활성 rider 를 찾고 그 rider 의 `userpi` 가 `PI_BY_RIDER` 와 같아야 한다. 아니면 403 이다 ([app.py:237-239](../../mac-server/api/argos_api/app.py#L237), [devices.py:8](../../mac-server/api/argos_api/devices.py#L8)).

### 3. 상태 전이와 재시도 판정

```python
                status = session_json(row)['status']
                target = TARGET_STATUS[action]
                # A lost reply can repeat exactly one transition. Older commands
                # cannot pause/resume a later revision or another phone's action.
                if row['revision'] == revision + 1 and status == target:
                    return session_json(row)
                if row['revision'] != revision or status == 'finished':
                    raise SessionConflict('Session changed. Refresh before trying again.')
                if status == target:
                    return session_json(row)
                row = self._transition(conn, action, session_id)
            self._relink(conn, user, row['started_at'])
            return session_json(row)
```

[sessions.py:108-120](../../mac-server/api/argos_api/sessions.py#L108). 클라이언트는 자기가 본 `revision` 을 보낸다. 서버 값이 정확히 하나 앞서 있고 이미 목표 상태면 응답을 잃은 재전송으로 보고 현재 행을 돌려준다. 그 밖에 `revision` 이 다르거나 이미 끝난 주행이면 409 다. 상태는 컬럼에서 유도한다: `stopped_at` 이 있으면 `finished`, `paused_at` 이 있으면 `paused`, 아니면 `recording` ([sessions.py:29-34](../../mac-server/api/argos_api/sessions.py#L29)).

### 4. Start 의 멱등성

```python
        row = conn.execute(
            'SELECT * FROM app.sessions WHERE user_id=%s AND start_request_id=%s',
            (user, request_id)).fetchone()
        if row is not None:
            return row
        unfinished = conn.execute(
            'SELECT 1 FROM app.sessions WHERE user_id=%s AND stopped_at IS NULL',
            (user,)).fetchone()
        if unfinished is not None:
            raise SessionConflict('An unfinished session already exists. Refresh to continue it.')
        return conn.execute(
            '''INSERT INTO app.sessions(user_id,device,start_request_id)
               VALUES (%s,%s,%s) RETURNING *''',
            (user, device, request_id)).fetchone()
```

[sessions.py:125-138](../../mac-server/api/argos_api/sessions.py#L125). 같은 `request_id` 가 다시 오면 그때 만든 주행을 돌려준다(이미 끝난 주행이어도 같다). 이 검사-후-삽입은 `pg_advisory_xact_lock(8767, user_id)` 아래에서 돌아 같은 rider 의 요청끼리 직렬화된다 ([sessions.py:49](../../mac-server/api/argos_api/sessions.py#L49)). DB 에도 `UNIQUE(user_id,start_request_id)` 와 부분 유일 인덱스 `one_active_session` 이 있다 ([schema.sql:38](../../mac-server/postgres/sql/schema.sql#L38), [:68](../../mac-server/postgres/sql/schema.sql#L68)).

### 5. 휴대폰 GPS 의 device 라벨

```python
            ride = conn.execute(
                'SELECT device FROM app.sessions WHERE user_id=%s AND session_id=%s',
                (user, session_id)).fetchone()
            if ride is None:
                return None
            # Use the owned ride's assignment, never a caller-supplied device name.
            device = PHONE_DEVICE_BY_PI[ride['device']]
            with conn.cursor() as cursor:
                cursor.executemany(
                    """INSERT INTO app.gps_points (source_session_id,user_id,device,is_raw,point_time,lat,lon,
                           altitude_m,ground_speed_kmh,course_deg,horizontal_accuracy_m,details)
                       VALUES (%s,%s,%s,true,%s,%s,%s,%s,%s,%s,%s,'{"source":"iphone"}')""",
                    [('iphone-' + session_id, user, device, *row) for row in rows])
            return len(rows)
```

[sessions.py:176-189](../../mac-server/api/argos_api/sessions.py#L176). 요청 본문에는 `device` 필드가 없고 있으면 400 이다 ([app.py:134](../../mac-server/api/argos_api/app.py#L134)). 라벨은 인증된 rider 가 소유한 주행의 Pi 에서만 나온다: `pi0805` → `iphone08`, `pi2304` → `iphone23` ([devices.py:12](../../mac-server/api/argos_api/devices.py#L12)). `user_id` 도 토큰에서 온 값이다. 중복 제거가 없어 같은 배치를 두 번 올리면 두 번 저장된다.

### 6. 휴대폰 우선, Pi 로 빈 곳 채움

```sql
    ), measured AS (
        -- Every phone fix, plus each Pi fix with no phone fix close to it in time.
        SELECT * FROM usable u
        WHERE u.device = %(phone)s OR NOT EXISTS (
            SELECT FROM usable p
            WHERE p.device = %(phone)s
              AND p.point_time BETWEEN u.point_time - %(cover)s * interval '1 second'
                                   AND u.point_time + %(cover)s * interval '1 second')
```

[history.py:75-82](../../mac-server/api/argos_api/history.py#L75). `usable` 은 좌표가 있고 Pi 는 `fix_quality > 0`, 휴대폰은 정확도 반경 25 m 이하인 raw 점이다 ([history.py:72-74](../../mac-server/api/argos_api/history.py#L72)). 휴대폰 점은 모두 쓰고, Pi 점은 앞뒤 5초(`PHONE_COVER_SECONDS`, [history.py:10](../../mac-server/api/argos_api/history.py#L10)) 안에 쓸 만한 휴대폰 점이 없을 때만 쓴다. 그 뒤 `matched` CTE 가 양쪽 이웃 측정점(`after_row`, `before_row`)이 모두 `measured` 에 있는 매칭 점만 고르고, 매칭 점이 덮은 측정점은 결과에서 빠진다 ([history.py:83-110](../../mac-server/api/argos_api/history.py#L83)).

### 7. 연결 풀과 트랜잭션 모드

```python
        self.pool = ConnectionPool(
            conninfo, min_size=1, max_size=4, timeout=5, max_waiting=8,
            kwargs={"connect_timeout": 5, "row_factory": dict_row,
                    "options": "-c default_transaction_read_only=on -c statement_timeout=5000"},
            check=ConnectionPool.check_connection, open=True,
        )
    ...
    @contextmanager
    def connection(self, *, write=False):
        """One transaction: a read-only snapshot, or read-write when `write` is true."""
        mode = "READ COMMITTED, READ WRITE" if write else "REPEATABLE READ, READ ONLY"
        with self.pool.connection() as conn:
            conn.execute("SET TRANSACTION ISOLATION LEVEL " + mode)
            yield conn
```

[store.py:15-31](../../mac-server/api/argos_api/store.py#L15). 인스턴스마다 연결 1~4개, 대기 5초, 대기열 8개다. 기본은 읽기 전용이고 `sessions.py` 의 세 메서드만 `write=True` 를 쓴다. `with` 블록 하나가 트랜잭션 하나이며, 블록이 예외로 끝나면 롤백된다(psycopg_pool 의 `connection()` 동작). `mode` 는 코드 안의 두 상수 중 하나라 입력이 섞이지 않는다.

## 설계 결정과 근거

| 결정 | 버린 대안 | 이유 | 근거 코드 |
| --- | --- | --- | --- |
| 경로별 자격을 표 하나로, 라우팅 전에 검사 | 라우트마다 데코레이터 | 없는 경로와 있는 경로가 미인증 호출자에게 같은 답을 준다 | [app.py:27-44](../../mac-server/api/argos_api/app.py#L27), [test_api.py:44-47](../../mac-server/api/tests/test_api.py#L44) |
| 자체 비밀번호 없이 Google ID 토큰 | 자체 계정/세션 쿠키 | 서버가 비밀번호나 세션을 저장하지 않는다. 요청마다 토큰을 검증하므로 인스턴스에 로그인 상태가 없다 | [google_auth.py:26-47](../../mac-server/api/argos_api/google_auth.py#L26) |
| `user_id`, `device` 를 호출자에게서 받지 않음 | 본문 필드로 받기 | 다른 rider 의 주행에 쓰거나 다른 휴대폰 라벨을 고르지 못한다 | [app.py:148](../../mac-server/api/argos_api/app.py#L148), [sessions.py:182](../../mac-server/api/argos_api/sessions.py#L182) |
| `revision` 낙관적 검사 + rider 별 advisory lock | 행 잠금만, 또는 마지막 쓰기 승리 | 오래된 명령이 새 상태를 뒤집지 못하고, 잃은 응답의 재전송은 같은 결과를 받는다 | [sessions.py:49](../../mac-server/api/argos_api/sessions.py#L49), [:112-117](../../mac-server/api/argos_api/sessions.py#L112) |
| 전이 시각을 DB `clock_timestamp()` 로 | 휴대폰 시각, API 프로세스 시각 | 두 인스턴스와 DB 트리거가 같은 시계를 쓴다 | [sessions.py:143](../../mac-server/api/argos_api/sessions.py#L143) |
| 샘플과 주행의 연결을 측정 시각으로 계산 | Pi 가 주행 ID 를 붙여 보냄 | Pi 수집은 주행 상태와 무관하게 계속된다. 늦게 온 점도 제 주행에 들어간다 | [sessions.py:1-6](../../mac-server/api/argos_api/sessions.py#L1), [schema.sql:209-219](../../mac-server/postgres/sql/schema.sql#L209) |
| GPS 는 추가만, 중복 제거 없음 | 해시/이벤트 ID 로 중복 제거 | Pi GPS 와 같은 규칙. 재전송은 다시 저장된다 | [sessions.py:170](../../mac-server/api/argos_api/sessions.py#L170) |
| 이력 페이지에 수신 시각 기준선을 커서에 넣음 | OFFSET 페이지 | 페이지를 넘기는 동안 도착한 점이 경로에 끼어들지 않는다 | [history.py:165-171](../../mac-server/api/argos_api/history.py#L165), [:182-183](../../mac-server/api/argos_api/history.py#L182) |
| 인스턴스 2개 + Caddy 라운드로빈 | 단일 프로세스 | 한 인스턴스가 죽거나 교체되는 동안 다른 쪽이 받는다. 왜 2개인지에 대한 수치 근거는 코드에 없다 | [compose.yaml:35-36](../../mac-server/api/compose.yaml#L35), [Caddyfile:13-17](../../mac-server/api/Caddyfile#L13) |
| waitress 스레드 6개 | gunicorn, async 서버 | 선택 이유는 코드에 적혀 있지 않다. 순수 Python WSGI 서버라 이미지에 추가 빌드가 없다는 점만 확인된다 | [\_\_main\_\_.py:19-26](../../mac-server/api/argos_api/__main__.py#L19) |
| Tailscale 사이드카가 TLS 를 끝냄 | Caddy 자동 HTTPS, 포트 포워딩 | Caddy 는 `auto_https off` 로 평문 8767 만 듣고, 호스트 포트는 기본 `127.0.0.1` 에만 묶인다 | [Caddyfile:4](../../mac-server/api/Caddyfile#L4), [compose.yaml:10](../../mac-server/api/compose.yaml#L10) |
| commentary 는 규칙 기반 문장 | LLM 호출 | 저장 상태도 외부 호출도 없이 같은 입력에 같은 문장이 나온다 | [commentary.py:38-69](../../mac-server/api/argos_api/commentary.py#L38) |

## 실패 시 동작

- **토큰 없음·틀림 (rider 경로)**: 401 `unauthorized`. 메서드 검사보다 먼저다 ([app.py:233-234](../../mac-server/api/argos_api/app.py#L233)).
- **Google 에 닿지 못함**: 503 `unavailable` ([app.py:235-236](../../mac-server/api/argos_api/app.py#L235)). 인증서는 스레드별 `CacheControl` 세션에 캐시된다 ([google_auth.py:29-30](../../mac-server/api/argos_api/google_auth.py#L29)). 캐시가 살아 있는 동안의 동작은 라이브러리에 달려 있고 코드에서 확인하지 못했다.
- **`ARGOS_IOS_GOOGLE_CLIENT_ID` 미설정**: `GoogleIdentity` 생성자가 `ValueError` 를 던져 프로세스가 뜨지 않는다 ([google_auth.py:21-22](../../mac-server/api/argos_api/google_auth.py#L21), [\_\_main\_\_.py:16](../../mac-server/api/argos_api/__main__.py#L16)). 503 "not configured" 분기는 `google_auth=None` 으로 만든 앱(테스트)에서만 탄다 ([app.py:227-228](../../mac-server/api/argos_api/app.py#L227)).
- **등록되지 않았거나 비활성인 rider, Pi 배정 불일치, 같은 이메일 2행**: 403 ([app.py:238-239](../../mac-server/api/argos_api/app.py#L238), [store.py:49-50](../../mac-server/api/argos_api/store.py#L49)).
- **DB 끊김, 문장 5초 초과, 풀 대기 5초 초과, 대기열 8개 초과**: 503 `database_unavailable`, `Retry-After: 5`. 로그에는 예외 클래스 이름만 남는다 ([app.py:273-281](../../mac-server/api/argos_api/app.py#L273)).
- **쓰기 도중 예외**: 트랜잭션이 롤백되어 주행 행과 재연결이 함께 취소된다. advisory lock 도 트랜잭션과 함께 풀린다.
- **응답을 잃은 뒤 재전송**: Start 는 `request_id` 로, 나머지는 `revision` 으로 같은 결과를 받는다. GPS 배치는 다시 저장된다.
- **오래된 명령**: 409 `session_conflict`. 남의 주행 ID 는 404 ([sessions.py:106-107](../../mac-server/api/argos_api/sessions.py#L106)).
- **잘못된 입력**: 400 `invalid_request`. 모르는 쿼리 파라미터나 같은 파라미터 반복도 400 ([app.py:292-295](../../mac-server/api/argos_api/app.py#L292)). 본문이 JSON 이 아니면 `get_json(silent=True)` 가 `None` 을 주고 검증에서 400 이 된다.
- **본문이 너무 큼**: 기본 4096 바이트, 점 업로드만 65536 바이트 ([app.py:47-48](../../mac-server/api/argos_api/app.py#L47), [:324](../../mac-server/api/argos_api/app.py#L324)). waitress 도 65536 에서 자른다 ([\_\_main\_\_.py:25](../../mac-server/api/argos_api/__main__.py#L25)).
- **끝내지 않은 주행**: 시작 12시간 뒤, 그 rider 의 다음 `/v1/session` 요청 때 `stopped_at = started_at + 12시간` 으로 닫힌다 ([sessions.py:63-77](../../mac-server/api/argos_api/sessions.py#L63)). 요청이 없으면 행은 그대로지만 `session_at()` 이 같은 12시간 상한을 쓴다 ([schema.sql:215](../../mac-server/postgres/sql/schema.sql#L215)).
- **인스턴스 하나 중단**: Caddy 가 연결 실패(다이얼 1초)를 10초 동안 기억하고 최대 5초 동안 250 ms 간격으로 다른 쪽을 시도한다 ([Caddyfile:15-20](../../mac-server/api/Caddyfile#L15)). 능동 헬스체크(`health_uri`)는 Caddyfile 에 없다.
- **SIGTERM**: 서버를 닫고 작업 스레드를 최대 10초 기다린 뒤 풀을 닫는다. 컨테이너 유예 시간은 20초다 ([\_\_main\_\_.py:28-39](../../mac-server/api/argos_api/__main__.py#L28), [compose.yaml:37](../../mac-server/api/compose.yaml#L37)).
- **예상 못 한 예외**: 500 `internal_error`, 로그에는 클래스 이름만 ([app.py:287-290](../../mac-server/api/argos_api/app.py#L287)).

## 한계와 알려진 문제

- **Funnel 이 켜져 있다.** `serve.json` 의 `AllowFunnel` 이 `true` 라 주소가 tailnet 밖 인터넷에서도 열린다 ([serve.json:16-18](../../mac-server/api/tailscale/serve.json#L16)). 접근 제어는 토큰 검증뿐이고, 요청 수 제한(rate limit)은 코드에 없다. `/health` 는 인증 없이 DB 조회 4개를 실행한다 ([store.py:33-39](../../mac-server/api/argos_api/store.py#L33)).
- **이중화는 프로세스 수준뿐이다.** 두 인스턴스, Caddy, PostgreSQL 이 모두 같은 Mac 에 있다. Caddy 와 DB 는 하나씩이다.
- **휴대폰 GPS 재전송이 중복 행이 된다.** 이력 SQL 에 중복 제거가 없어 같은 시각의 점이 두 번 나올 수 있다 ([sessions.py:170](../../mac-server/api/argos_api/sessions.py#L170)).
- **`_relink` 비용.** 모든 상태 변경마다 주행 시작 이후 rider 의 `gps_points` 와 `telemetry` 를 훑는다. 문장 제한은 5초다. 긴 주행에서의 소요 시간은 측정하지 않았다.
- **`GET /v1/session` 이 쓴다.** 만료 처리 때문에 쓰기 트랜잭션과 advisory lock 을 잡는다 ([sessions.py:82-84](../../mac-server/api/argos_api/sessions.py#L82)).
- **DB 권한은 API 가 쓰는 것으로 한정된다.** 분석 당시 `api/sql/reader.sql` 은 `app` 스키마에 `GRANT ALL` 을 줬지만, 2026-10-12 에 좁은 정의 하나로 통일됐다 ([argos_api_reader.sql:23-28](../../mac-server/postgres/sql/roles/argos_api_reader.sql#L23)). 허용된 테이블 안에서의 읽기 전용은 여전히 역할 기본값과 풀 옵션으로만 지켜지며 `write=True` 가 이를 푼다.
- **커서에 서명이 없다.** base64 JSON 이라 클라이언트가 내용을 바꿀 수 있다. 다만 rider 와 주행에 묶인 scope 를 확인하고 값의 형식을 다시 검증하며, 조회는 여전히 본인 주행으로 한정된다 ([app.py:169-181](../../mac-server/api/argos_api/app.py#L169), [:396](../../mac-server/api/argos_api/app.py#L396)).
- **rider 와 Pi 의 짝이 코드에 고정이다.** `devices.py` 의 두 표와 `session_at()` 의 조건, `device` CHECK 제약 세 곳을 함께 고쳐야 rider 를 늘릴 수 있다 ([devices.py:8-12](../../mac-server/api/argos_api/devices.py#L8), [schema.sql:213-214](../../mac-server/postgres/sql/schema.sql#L213)).
- **commentary 는 rider 가 정확히 둘일 때만 답한다** ([app.py:358](../../mac-server/api/argos_api/app.py#L358)). 거리는 평면 근사다 ([commentary.py:14-18](../../mac-server/api/argos_api/commentary.py#L14)).
- **요청마다 DB 조회가 하나 더 있다.** rider 조회 결과를 캐시하지 않는다 ([app.py:237](../../mac-server/api/argos_api/app.py#L237)).
- **미검증.** 이 분석에서 테스트를 실행하지 않았다. DB 가 필요한 테스트(19개)는 `ARGOS_TEST_ADMIN_DSN` 이 없으면 건너뛴다. 부하 테스트와 Caddy 장애 전환 테스트는 저장소에 없다. 실제 야외 주행으로 이력의 양쪽 소스 병합을 확인한 기록은 AGENTS.md 가 "미검증"이라고 적고 있다.

## 문서와 다른 점

- `argos_api/__init__.py` 의 설명은 "Argos central read API" 지만 주행과 휴대폰 GPS 를 쓴다 ([\_\_init\_\_.py:1](../../mac-server/api/argos_api/__init__.py#L1)).
- README 는 "PostgreSQL 만 읽고 쓰고 그 밖에는 아무것도 하지 않는다"고 하지만, 토큰 검증을 위해 Google 로 나가는 HTTPS 호출이 있다 ([google_auth.py:30-35](../../mac-server/api/argos_api/google_auth.py#L30)).
- AGENTS.md 는 API 가 "Tailscale 로 공개된다"고만 적는다. 코드는 Funnel 을 허용해 tailnet 밖에서도 닿는다. API README 는 이를 적고 있다.
- 분석 당시 `argos_api_reader` 의 권한 정의가 둘이었다: `schema.sql` 은 좁게(`sessions` 에 SELECT/INSERT/UPDATE, `gps_points` 에 INSERT 와 `session_id` UPDATE), `reader.sql` 은 `GRANT ALL`. 2026-10-12 에 좁은 쪽으로 통일됐고, 운영 DB 에 적용돼 있던 것도 좁은 쪽이었다 ([argos_api_reader.sql](../../mac-server/postgres/sql/roles/argos_api_reader.sql)).
- `store.py` 머리말은 "모든 쿼리가 파라미터화되어 있다"고 한다. 값은 모두 바인딩되지만 `_relink` 는 테이블·컬럼 이름을 f-string 으로 넣는다. 그 이름은 코드 안의 고정 목록에서만 온다 ([sessions.py:54-56](../../mac-server/api/argos_api/sessions.py#L54)).
- 과제 지시는 `mac-server/team/`(현재 `gps-api/deploy/`)을 API 호출자로 봤지만 코드상 호출하지 않는다. 분석 당시 `team/README.md` 는 `deploy.py` 가 낡아 실행하지 말라고 적었으나, 이후 스크립트가 고쳐졌고 그 설명은 `gps-api/README.md` 로 합쳐졌다.

## 예상 질문과 답변

**Q1. 인증은 어떻게 하고, 토큰이 없거나 틀리면 어떻게 되는가?**
경로가 자격을 정한다. iOS 용 경로는 `Authorization: Bearer` 의 Google ID 토큰을 `verify_oauth2_token` 으로 검증하고 audience 를 iOS 클라이언트 ID 로 고정한다 ([google_auth.py:35](../../mac-server/api/argos_api/google_auth.py#L35)). 토큰이 없거나 8192자를 넘거나 검증에 실패하면 401, Google 에 닿지 못하면 503, 토큰은 맞지만 활성 rider 가 아니면 403 이다 ([app.py:231-239](../../mac-server/api/argos_api/app.py#L231)). 나머지 경로는 32자 이상의 공유 토큰을 상수 시간 비교하고 읽기 메서드만 허용한다 ([app.py:202](../../mac-server/api/argos_api/app.py#L202), [:248-254](../../mac-server/api/argos_api/app.py#L248)). 서버는 세션을 저장하지 않고 요청마다 다시 검증한다.

**Q2. 사용자와 Pi 는 어떻게 연결되는가?**
검증된 이메일을 소문자로 바꿔 `app.users.userid` 와 비교하고 `user_active` 인 행을 찾는다. 결과가 정확히 한 행일 때만 통과한다 ([store.py:43-50](../../mac-server/api/argos_api/store.py#L43)). 그 행의 `userpi` 가 `PI_BY_RIDER` (1 → `pi0805`, 2 → `pi2304`)와 같아야 한다 ([app.py:238](../../mac-server/api/argos_api/app.py#L238)). 주행을 만들 때 이 `userpi` 가 `sessions.device` 로 들어간다 ([sessions.py:101](../../mac-server/api/argos_api/sessions.py#L101)). 호출자가 `user_id` 를 보내면 400 이다.

**Q3. 사용자가 Start 를 두 번 누르거나 응답이 유실되면?**
앱이 만든 `request_id` 가 같으면 이미 만든 주행을 그대로 돌려준다 ([sessions.py:125-129](../../mac-server/api/argos_api/sessions.py#L125)). `request_id` 가 다르고 끝나지 않은 주행이 있으면 409 다. 두 요청이 동시에 와도 rider 별 advisory lock 이 순서를 만들고, DB 의 `one_active_session` 유일 인덱스가 마지막 방어선이다 ([schema.sql:68](../../mac-server/postgres/sql/schema.sql#L68)). `test_concurrent_start_finish_ingest_and_expiry` 가 스레드 3개로 같은 Start 를 보내 주행이 하나만 생기는지 본다 ([test_journey_sessions.py:193-198](../../mac-server/api/tests/test_journey_sessions.py#L193)).

**Q4. 두 인스턴스가 같은 주행에 Pause 와 Finish 를 동시에 받으면?**
둘 다 `pg_advisory_xact_lock(8767, user_id)` 를 먼저 잡으므로 DB 에서 하나씩 실행된다 ([sessions.py:98](../../mac-server/api/argos_api/sessions.py#L98)). 먼저 실행된 쪽이 `revision` 을 올리고, 뒤쪽은 자기가 보낸 `revision` 이 맞지 않아 409 를 받는다 ([sessions.py:114-115](../../mac-server/api/argos_api/sessions.py#L114)). 잠금이 DB 에 있어서 인스턴스 수와 무관하다. 앱은 409 를 받으면 `GET /v1/session` 으로 새 상태를 읽어야 한다.

**Q5. 휴대폰 GPS 업로드는 무엇을 검증하는가?**
본문 키는 정확히 `session_id` 와 `points` 여야 하고, 점은 1~200개다 ([app.py:134-139](../../mac-server/api/argos_api/app.py#L134)). 각 점은 허용된 키만 가져야 하며 `t_ms` 는 정수, 위도·경도·정확도는 유한한 수로 범위 안이어야 한다 ([app.py:55-62](../../mac-server/api/argos_api/app.py#L55), [:107-117](../../mac-server/api/argos_api/app.py#L107)). 시각은 서버 시각 기준 7일 전부터 120초 뒤까지만 받는다 ([app.py:123](../../mac-server/api/argos_api/app.py#L123)). 속도는 m/s 를 km/h 로 바꿔 저장한다. 그 뒤 DB 의 CHECK 제약이 휴대폰 raw 행에 시각·위치·정확도를 다시 요구한다 ([schema.sql:106-109](../../mac-server/postgres/sql/schema.sql#L106)).

**Q6. 일시정지 중에 찍힌 점은 어떻게 되는가?**
저장은 되지만 `session_id` 가 `NULL` 이다. 삽입 트리거가 `session_at()` 을 부르고, 이 함수는 `paused_at` 이후와 `pauses` 범위 안의 시각을 제외한다 ([schema.sql:216-217](../../mac-server/postgres/sql/schema.sql#L216)). 판단 기준은 도착 시각이 아니라 측정 시각이라, 늦게 올라온 점도 제자리를 찾는다 ([schema.sql:234](../../mac-server/postgres/sql/schema.sql#L234)). `test_phone_pause_and_resume_use_measurement_time` 이 5초·15초·25초 점 중 가운데만 `NULL` 이 되는지 본다 ([test_journey_sessions.py:161-175](../../mac-server/api/tests/test_journey_sessions.py#L161)). 주행 밖 점의 삭제 주기는 DB 작업의 몫이다 ([schema.sql:249-255](../../mac-server/postgres/sql/schema.sql#L249)).

**Q7. 이력에서 휴대폰과 Pi 를 어떻게 합치는가? 왜 5초인가?**
휴대폰 점은 모두 쓰고, Pi 점은 앞뒤 5초 안에 쓸 만한 휴대폰 점이 없을 때만 쓴다 ([history.py:77-82](../../mac-server/api/argos_api/history.py#L77)). 두 소스를 섞어 그리면 같은 시각에 서로 다른 위치가 번갈아 나와 선이 지그재그가 되므로 한 시각에는 한 소스만 남긴다. 5라는 값은 상수 `PHONE_COVER_SECONDS` 로 정해져 있고, 이 값을 고른 실험 근거는 코드에 없다. `test_pi_fills_times_the_phone_does_not_cover` 가 휴대폰 0·1·2·40초, Pi 1·6·20·21·36·41초에서 Pi 는 20·21초만 남는지 본다 ([test_history.py:127-137](../../mac-server/api/tests/test_history.py#L127)).

**Q8. 최신 위치는 어떻게 고르고, 얼마나 오래되면 낡았다고 하는가?**
rider 의 raw 점 중 `COALESCE(point_time, received_at)` 이 가장 큰 행 하나다. 주행 밖 점과 휴대폰 점도 포함한다 ([store.py:73-76](../../mac-server/api/argos_api/store.py#L73)). 측정 시각으로 정렬하므로 옛 점이 늦게 올라와도 최신이 되지 않는다. 측정 시각이 없거나, 미래이거나, 10초 이상 지났으면 `stale=true` 다 ([app.py:51](../../mac-server/api/argos_api/app.py#L51), [:441](../../mac-server/api/argos_api/app.py#L441)). 호출자인 `argos_light.py` 는 `stale` 대신 `age_seconds` 를 자기 기준 15초와 비교한다 ([argos_light.py:25](../../mac-server/light/argos_light.py#L25), [:41-42](../../mac-server/light/argos_light.py#L41)).

**Q9. SQL 인젝션은 어떻게 막는가?**
모든 값은 psycopg 의 `%s` 또는 `%(name)s` 바인딩으로 전달한다. 문자열 연결로 SQL 을 만드는 곳은 두 군데인데 둘 다 코드 상수다: 트랜잭션 모드 ([store.py:28-30](../../mac-server/api/argos_api/store.py#L28))와 `_relink` 의 테이블·컬럼 이름 ([sessions.py:54](../../mac-server/api/argos_api/sessions.py#L54)). 그 앞에서 입력 형식도 좁힌다: 정수는 `[0-9]{1,19}` 정규식, 세션 ID 는 정규형 UUID 만 받는다 ([app.py:72-90](../../mac-server/api/argos_api/app.py#L72)). `test_latest.py` 가 `user_id=1 OR true` 가 400 이고 저장소 호출이 없는지 확인한다 ([test_latest.py:40-45](../../mac-server/api/tests/test_latest.py#L40)).

**Q10. 왜 인스턴스 2개와 Caddy 인가? 정말 상태가 없는가?**
프로세스가 요청 사이에 들고 있는 것은 DB 풀과 스레드별 Google 인증서 캐시뿐이다. 주행 상태, 잠금, 커서의 기준선은 모두 DB 나 클라이언트 쪽에 있어 어느 인스턴스가 받아도 결과가 같다. Caddy 는 Docker DNS 로 인스턴스를 찾아 라운드로빈하고, 연결에 실패한 쪽을 10초 동안 피한다 ([Caddyfile:10-17](../../mac-server/api/Caddyfile#L10)). 얻는 것은 한 프로세스가 죽거나 교체될 때의 연속성이다. 같은 Mac 과 같은 DB 를 쓰므로 호스트 장애에는 도움이 되지 않고, 처리량 향상을 측정한 수치는 없다.

**Q11. 동시성 모델은? 몇 개의 요청을 동시에 처리하는가?**
인스턴스마다 waitress 프로세스 하나에 작업 스레드 6개, 연결 상한 100개, 채널 타임아웃 30초다 ([\_\_main\_\_.py:22-26](../../mac-server/api/argos_api/__main__.py#L22)). DB 연결은 인스턴스당 최대 4개라 DB 작업은 동시에 4개까지, 두 인스턴스 합쳐 8개까지다 ([store.py:16](../../mac-server/api/argos_api/store.py#L16)). 연결을 5초 안에 얻지 못하거나 대기가 8개를 넘으면 503 과 `Retry-After: 5` 를 준다. rider 요청은 rider 조회와 본 처리에서 연결을 차례로 한 번씩 쓰며 겹쳐 잡지 않는다. 이 수치들로 부하를 걸어 본 결과는 없다.

**Q12. 왜 Tailscale 인가? 공개 범위는 어디까지인가?**
Mac 에 공인 IP 나 포트 포워딩 없이 HTTPS 주소와 인증서를 얻기 위해서다. 사이드카가 443 을 받고 Caddy 의 8767 로 넘기며, 호스트 포트는 기본 `127.0.0.1` 에만 열린다 ([compose.yaml:10](../../mac-server/api/compose.yaml#L10)). 다만 `AllowFunnel` 이 `true` 라 현재 설정은 tailnet 밖 인터넷에서도 접근된다 ([serve.json:16-18](../../mac-server/api/tailscale/serve.json#L16)). 그래서 네트워크 경계가 아니라 토큰 검증이 실제 방어선이다. tailnet 안으로만 좁히려면 이 값을 `false` 로 바꾸면 되고, 그 경우 휴대폰이 tailnet 에 있어야 한다.

**Q13. commentary 는 무엇을 하는가? 외부 AI 를 쓰는가?**
쓰지 않는다. 최근 45초(`20 + 15 + 10`)의 fix 를 rider 별로 읽고 ([app.py:351](../../mac-server/api/argos_api/app.py#L351)), 두 rider 모두 15초 안의 fix 가 있을 때만 답한다 ([commentary.py:41](../../mac-server/api/argos_api/commentary.py#L41)). 호출자가 20초 전 위치에서 5 m 이상 움직였으면 진행 방향에 투영해 앞·뒤·옆을, 아니면 8방위를 고른다 ([commentary.py:48-54](../../mac-server/api/argos_api/commentary.py#L48)). 문장은 f-string 으로 조립한다. 본문의 `uwb_m` 이 있으면 GPS 거리 대신 그 값을 쓴다 ([commentary.py:55](../../mac-server/api/argos_api/commentary.py#L55)).

**Q14. 테스트는 무엇을 보장하고 무엇을 보장하지 않는가?**
모듈 6개에 테스트 46개가 있다. DB 없이 도는 27개는 인증 경계, 라우트 집합, 입력 검증, 최신 위치의 신선도 판정, commentary 계산, Google 검증을 본다. Google 검증은 테스트용 RSA 키로 서명한 토큰으로 audience·만료·발급자·서명 변조를 실제 라이브러리에 통과시킨다 ([test_google_auth.py:36-62](../../mac-server/api/tests/test_google_auth.py#L36)). 나머지 19개는 `schema.sql` 로 임시 DB 를 만들고 `argos_api_reader` 역할로 주행·이력을 돌리며, DSN 이 없으면 건너뛴다 ([test_journey_sessions.py:28-35](../../mac-server/api/tests/test_journey_sessions.py#L28)). Caddy 분산, Tailscale 경로, 두 인스턴스 동시 실행, 부하는 테스트하지 않는다. 이 분석에서는 테스트를 실행하지 않았다.

## 30초 답변

중앙 API 는 Mac 에서 도는 Flask 서비스로, iOS 앱이 주행을 시작·일시정지·재개·종료하고 휴대폰 GPS 를 올리고 이력을 읽는 유일한 창구다. iOS 요청은 Google ID 토큰을 요청마다 검증해 등록된 rider 와 그 rider 의 Pi 로 연결하고, Mac 내부 서비스는 공유 토큰으로 최신 위치만 읽는다. 상태는 전부 PostgreSQL 에 있어서 waitress 인스턴스 2개를 Caddy 라운드로빈 뒤에 두었고, 동시 요청은 rider 별 advisory lock 과 `revision` 검사로, 재전송은 `request_id` 로 처리한다. 이력은 휴대폰 GPS 를 우선하고 앞뒤 5초 안에 휴대폰 점이 없는 곳만 Pi 로 채우며, 맵 매칭된 점이 있으면 그것으로 바꿔 보여 준다. 가장 약한 부분은 Tailscale Funnel 로 인터넷에 열려 있으면서 요청 수 제한이 없다는 점과, 모든 구성요소가 Mac 한 대에 있다는 점이다.
