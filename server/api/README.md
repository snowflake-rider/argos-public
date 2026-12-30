# Argos 중앙 API

**한국어** · [English](README.en.md)

iPhone과 웹 대시보드는 두 Flask 복제본을 통해 PostgreSQL의 주행 세션을 공유한다.
API는 자전거 경로 탐색에 Mac의 OSRM을, 음성 안내에 Qwen3-TTS를 사용한다.
기록된 GPS의 맵매칭은 별도 서비스인 `argos-ingest`가 맡는다.
요청과 응답 형식은 [openapi.json](openapi.json)에 있다.

## 소스

| 파일 | 내용 |
|---|---|
| `argos_api/app.py` | HTTP 계층: 접근 테이블, 요청 검증, 라우트와 오류 응답 |
| `argos_api/store.py` | 연결 풀과 단순 읽기(헬스 체크, 라이더 조회, 최신 위치, 실내 측정값, 최근 fix) |
| `argos_api/sessions.py` | 주행: Start, Pause, Resume, Finish, 만료, 폰 GPS 업로드(유일한 쓰기) |
| `argos_api/history.py` | 끝난 주행과 그 경로. 경로 쿼리에는 단계마다 주석이 달려 있다 |
| `argos_api/commentary.py` | 다른 라이더에 관해 읽어 줄 문장(순수 함수) |
| `argos_api/narration.py` | 현재 주행 지표 검증, 한국어 요약, 내부 Qwen3-TTS 클라이언트 |
| `argos_api/devices.py` | 라이더 → Pi, Pi → 폰 레이블 짝짓기. 한 곳에서만 정의한다 |
| `argos_api/google_auth.py` | Google ID 토큰 검증 |
| `argos_api/__main__.py` | waitress를 시작한다 |

## 인증

두 계열 모두 `Authorization: Bearer …`를 보낸다. 어느 쪽이 적용되는지는 경로가
정한다(`argos_api/app.py`의 `RIDER_PATHS` 테이블과 `authenticate()`). 이 검사는 라우팅보다
먼저 돌기 때문에, 호출자가 인증되기 전까지는 없는 경로도 있는 경로와 똑같이 응답한다.

| 계열 | 자격 증명 | 사용처 | 메서드 |
|---|---|---|---|
| 라이더 | 네이티브 iOS 클라이언트의 Google ID 토큰 | iOS 앱 | GET, POST |
| 내부 | 공유 `ARGOS_API_TOKEN` | Mac 서비스 | GET/HEAD만 |

- **라이더:** 서버는 Google의 서명, 발급자, 만료, iOS 클라이언트 audience
  (`ARGOS_IOS_GOOGLE_CLIENT_ID`), 확인된 이메일을 검사한다. 그다음 `userid`가 그 이메일이고
  Pi가 그 라이더에게 배정된 Pi인 활성 `app.users` 행을 요구한다(1 → `pi0805`, 2 → `pi2305`;
  `argos_api/devices.py`). 모든 읽기와 쓰기는 그 라이더로 한정되며, 호출자가 보낸 `user_id`는
  받지 않는다. 실패: 401(토큰), 403(활성 라이더가 아님), 503(로그인이 설정되지 않았거나
  Google에 닿지 않음).
- **내부:** `user_id`는 필터이지 권한 부여가 아니다. 이 토큰으로는 라이더 엔드포인트에 닿을
  수 없고, Google 토큰으로는 내부 엔드포인트에 닿을 수 없다.
- `/health`에는 자격 증명이 필요 없다.

두 비밀 값과 데이터베이스 비밀번호는 `~/.config/argos/api/api.env`(모드 0600, `setup.py`가
만든다)에 있으며, 저장소에는 절대 두지 않는다.

## 엔드포인트

| 경로 | 메서드 | 인증 | 호출자 |
|---|---|---|---|
| `/health` | GET | 없음 | Caddy와 컨테이너 헬스 체크 |
| `/v1/session` | GET, POST | 라이더 | iOS `Sources/RideSession.swift` |
| `/v1/session/points` | POST | 라이더 | iOS `Sources/PhoneGPSUpload.swift` |
| `/v1/session/narration` | POST | 라이더 | iOS 도라에몽 음성 명령 |
| `/v1/history` | GET | 라이더 | iOS `Sources/RideHistory.swift` |
| `/v1/history/{session_id}/points` | GET | 라이더 | iOS `Sources/RideHistory.swift` |
| `/v1/commentary` | POST | 라이더 | iOS `Sources/RideCommentary.swift` |
| `/v1/team` | GET | 라이더 | iOS `Sources/TeamView.swift` |
| `/v1/environment/latest` | GET | 라이더 | iOS `Sources/RoomEnvironment.swift` |
| `/v1/session/sensors` | POST | 라이더 | iPhone 센서 공유 |
| `/v1/history/points` | GET | 라이더 | 이전 세션 ID로 기록 조회 |
| `/v1/route` | GET | 내부 | 자전거 경로 탐색 |
| `/v1/sensors` | GET | 내부 | 로그인한 라이더의 센서 패널 |
| `/v1/ride` | GET, POST | 웹 전용 | 웹 주행 기록 |
| `/v1/gps/latest?user_id=N&source=pi` | GET, HEAD | 내부 | 웹 지도와 팀 위치 |
| `/v1/gps/latest?user_id=N` | GET, HEAD | 내부 | `server/light/argos_light.py`; STM32 피드 `server/reverse-geocoding/argos_reverse/clients.py` |

호출자가 없던 `/v1/users`, `/v1/gps/sessions`, `/v1/gps/points`는 2026-10-12에
제거되었다. 오류는 언제나 `{"error": {"code", "message"}}`이다. 알 수 없거나 반복된 쿼리
매개변수는 400을 돌려주고, 데이터베이스 장애는 `Retry-After: 5`와 함께 503을 돌려준다.
모든 응답에는 `Cache-Control: no-store`가 붙는다.

### 주행 세션: `/v1/session`

`GET /v1/session?session_id=<uuid>`로 특정 주행을 조회할 수 있다. 앱은 다른 기기에서 주행을 종료한 뒤
새 주행을 시작했더라도 이전 주행의 종료 시각을 확인할 수 있다. 본인 소유가 아니거나 없는 주행은
`{"session": null}`을 반환한다. UUID는 소문자 표준 형식으로 한 번만 지정한다.

기본 GET은 `{"session": null}` 또는 라이더의 최신 세션을 돌려준다. 필드는 `id`, `device`,
`revision`, `status`(`recording`, `paused`, `finished`), `started_at_ms`, 그리고 null일 수
있는 `paused_at_ms`와 `stopped_at_ms`(UTC Unix 밀리초)다. POST는 명령 하나를 받는다.

```json
{"action":"start","request_id":"a-client-generated-retry-uuid"}
{"action":"pause","session_id":"the-server-returned-uuid","revision":0}
{"action":"resume","session_id":"the-server-returned-uuid","revision":1}
{"action":"finish","session_id":"the-server-returned-uuid","revision":2}
```

세션 ID는 PostgreSQL이 만든다(`app.sessions`). `request_id`는 응답을 잃어버린 뒤 Start를
안전하게 반복할 수 있게 해 줄 뿐이다. 라이더 한 명에게 끝나지 않은 세션은 하나뿐이며, 두 번째
Start는 409를 돌려준다. 변경이 있을 때마다 `revision`이 늘어난다. 옛 revision을 담은 명령은
409, 다른 라이더의 세션은 404를 돌려주며, 방금 적용된 명령을 반복하면 그 결과를 돌려준다.
끝나지 않은 세션은 시작 12시간 뒤 자동으로 닫힌다. Pi 수집은 절대 멈추지 않는다. 변경이 있을
때마다 API는 라이더의 GPS 점과 텔레메트리를 그 시각을 포함하는 주행에 다시 연결하므로,
일시정지 중이거나 주행 밖에서 나온 샘플에는 `session_id`가 없다.

### iPhone GPS: `POST /v1/session/points`

```json
{"session_id":"the-server-returned-uuid","points":[
  {"t_ms":1791737691205,"lat":37.5,"lon":126.9,"accuracy_m":5,
   "altitude_m":20,"speed_mps":5,"course_deg":90}]}
```

점은 1개에서 200개까지다. `altitude_m`, `speed_mps`, `course_deg`는 선택이다. 시각은 최대
7일 전부터 최대 2분 뒤까지 허용한다. 응답은 `{"stored": n}`이며, 알 수 없거나 다른 라이더의
세션이면 404를 돌려준다. 행은 `app.gps_points`에 `is_raw=true`, `horizontal_accuracy_m`,
`source_session_id='iphone-<session id>'`, 그리고 주행에 짝지어진 폰 레이블(`pi0805` 주행이면
`iphone08`, `pi2305` 또는 과거 `pi2304` 주행이면 `iphone23`)과 함께 들어간다. 레이블은
호출자가 아니라 주행에서 가져온다. 저장은 추가 전용이다. 같은 업로드를 반복하면 두 번 저장된다.

`session_id`가 없으면 그 점들은 주행 밖에서의 라이더 위치다. iOS 앱은 열려 있는 동안 3초마다
이것을 보내, 다른 라이더가 계속 이 라이더를 볼 수 있게 한다(`GET /v1/team`). 이 점들은
라이더의 현재 Pi에 해당하는 폰 레이블, `source_session_id='iphone'`과 함께, `session_id`
없이 저장된다.

### 자전거 경로 안내

`GET /v1/route` 응답의 각 안내 단계에는 `mode`가 있다. `cycling`은 자전거를 타는 구간이고
`pushing bike`는 내려서 끌고 걷는 구간이다.

### 현재 주행 음성: `POST /v1/session/narration`

iPhone의 EmbeddingGemma 2 분류기가 “아르고스 도라에몽”을 알아듣고, 주행 제어와 같은 Google
신원으로 현재 폰 지표 스냅샷을 보낸다.

```json
{"session_id":"8ec63d7b-dbcf-46b0-b973-6eec51d73e99","distance_m":5200,
 "moving_seconds":1200,"current_speed_kmh":18,"max_speed_kmh":28}
```

다섯 필드 모두 필수다. 거리는 0–10,000,000미터, 이동 시간은 0–604,800초, 속도는 0–162 km/h다.
현재 속도를 모르면 null을 보낸다. API는 이것이 호출자의 끝나지 않은 세션(12시간 미만)인지
확인하고, 그 누적값으로 사실만 담은 한국어 요약을 만든 뒤, 16초짜리 참조 음성으로 Mac 네이티브
[Qwen3-TTS 서비스](../qwen-tts/README.md)를 호출한다. JSON 응답에는 `session_id`, `line`,
`audio_wav_base64`(PCM16 모노 24 kHz WAV)가 들어 있다. 오디오도 지표 스냅샷도 저장하지
않는다. 주행 사실과 TTS 사이에 생성형 언어 모델은 없다.

합성 뒤에 세션을 다시 확인한다. 끝났거나 바뀐 세션이면 409를 돌려준다. 이 확인은 읽기 전용
연결을 쓰며 주행을 만료시키거나 다시 연결하지 않는다. 잘못된 지표는 400, 사용할 수 없거나
바쁜 TTS는 503, 상류의 잘못된 오디오는 502, 합성 시간 초과는 504를 돌려준다. 클라이언트는
120초, 내부 합성 호출은 90초를 허용한다. 이 요청과 재생 동안에는 마이크 인식과 주기적 해설이
멈추므로, 앱이 자기 응답을 들을 수 없다. Navigation을 떠나거나, 백그라운드로 가거나, 마이크를
끄거나, 주행을 바꾸면 대기 중인 오디오는 버려진다.

비공개 `~/.config/argos/api/api.env`에 `ARGOS_TTS_URL=http://host.docker.internal:18769`과
`ARGOS_TTS_TOKEN`을 설정한다. 토큰은 네이티브 서비스의 비공개 설정과 일치해야 한다. 공유 읽기
토큰과는 별개이며 iPhone에는 절대 보내지 않는다. 환경을 바꾼 뒤에는 API 복제본만 다시 만든다.
네이티브 서비스는 `server/qwen-tts/qwenttsctl start`로 시작한다.

### 기록: `/v1/history`, `/v1/history/{session_id}/points`

읽기 전용이며, 로그인한 라이더의 끝난 세션만 다룬다.

| 엔드포인트 | 쿼리 | 응답 |
|---|---|---|
| `GET /v1/history` | `limit`(기본 30, 최대 100), `cursor` | `sessions`, `next_cursor`, `more` |
| `GET /v1/history/{session_id}/points` | `limit`(기본값이자 최대 2000), `cursor` | `session`, `source`, `pauses`, `snapshot_at_ms`, `points`, `next_cursor`, `more` |

세션은 세션 필드에 `synthetic`을 더한 것이며, 최신순이다. 점은 `id`(10진수 문자열),
`time_ms`, `lat`, `lon`, null일 수 있는 `speed_kmh`, `synthetic`, `matched`이며, 측정
시각순이다. 경로는 두 GPS 출처를 모두 쓴다. 짝지어진 폰을 우선하고, 5초 안에 폰의 쓸 만한
fix가 없는 시각은 Pi가 채운다. 도로에 매칭된 점(`matched=true`)은 그것을 추론해 낸 측정
fix를 대신한다. 어떤 매칭도 덮지 않는 fix는 측정값 그대로 돌려준다. `source`는 주행에 쓸 만한
폰 fix가 있으면 `iphone`, 없으면 Pi 이름이다. 커서는 수신 기준 시각을 기억하므로, 나중에 도착한
점은 페이지를 넘기는 중인 경로에 들어가지 않는다. `more`가 true인 동안 `next_cursor`를
따라간다. `pauses`는 `[start_ms, end_ms)` 구간이다. 끝나지 않았거나, 없거나, 다른 라이더의
주행이면 404를 돌려준다.

### 다른 라이더: `POST /v1/commentary`

본문은 `{}` 또는 `{"uwb_m": 12.4}`이다(UWB 거리가 GPS 간격을 대신한다). 폰이 읽어 줄 한국어
문장 하나와 그 근거가 된 사실을 돌려준다.

```json
{"line":"KHS, 앞쪽 40미터, 시속 14킬로미터. 나는 시속 22킬로미터.",
 "facts":{"gap_m":40,"where":"ahead","my_speed_kmh":22,"other_speed_kmh":14}}
```

두 라이더 모두 최근 15초 안에 쓸 만한 원시 fix(Pi든 폰이든, 주행 중이든 아니든)가 있어야 하며,
그렇지 않으면 둘 다 null이다. `where`는 최근 20초 동안 호출자의 진행 방향을 기준으로 `ahead`,
`behind`, `beside` 중 하나이고, 호출자가 움직이지 않을 때는 나침반 방위다. 언어 모델도, 저장된
상태도 없다. 두 라이더는 언제나 서로를 본다. 이는 Pi 팀 공유와 무관하다.

### 다른 라이더의 위치: `GET /v1/team`

`{"members":[{"id":"rider2","name":"KHS","position":{"lat":37.5,"lon":127.0},"sample_age_s":2.4}]}`:
다른 모든 활성 라이더와, 최근 15초 안의 가장 새로운 쓸 만한 원시 fix다. fix는 Pi 또는 짝지어진
폰에서 오며, 주행 중이든 아니든 상관없다. fix가 없으면 `position`과 `sample_age_s`는 null이다.
iOS 지도는 Pi 간 위치가 없을 때 이것을 쓴다. 라이더는 언제나 서로를 보며, Pi 팀 공유와
무관하다.

### 실내 측정값: `GET /v1/environment/latest`

`{"environment": null}` 또는 최근 하루 안의 `app.environment`에서 가장 새로운 STM32 행이다.
필드는 `device`, `temperature_c`, `humidity_pct`, null일 수 있는 `light_pct`(lux가 아닌 상대값),
`received_at_ms`, `age_seconds`다. 모든 라이더가 공유한다.

### 최신 위치: `GET /v1/gps/latest?user_id=N`

```json
{"user_id":1,"point":{"session_id":null,"batch_id":"84851","point_index":0,
 "recorded_at":"…Z","received_at":"…Z","latitude_deg":37.5,"longitude_deg":126.9,
 "speed_kmh":14.2,"…":"…"},"has_fix":true,"age_seconds":1.2,"stale":false}
```

측정 시각 기준으로 라이더의 가장 새로운 원시 점이며, **주행 밖의 점도 포함하고** Pi와 폰
어느 쪽에서 왔든 상관없다. `app.gps_points`(`is_raw`)에서 바로 읽는다. 필드 이름은 두
호출자를 위해 그대로 두었다. `batch_id`는 점의 `point_id`이고 `point_index`는 언제나 0이다.
`has_fix`가 true이고 `stale`이 false일 때만 그 위치를 현재 위치로 쓴다. 10초 이상 지난 점,
또는 측정 시각이 없거나 미래인 점은 stale이다. 점이 없는 알려진 라이더는 `point: null`과 함께
200을, 알 수 없는 `user_id`는 404를 돌려준다. `batch_id`는 10진수 문자열이다. 두 호출자 모두
Mac 루프백(`http://127.0.0.1:8767`)에서 읽는다. STM32 보드 자체는 이 API를 호출하지 않는다.
보드는 작업 공간의 [STM32 안내](../../docs/hardware/STM32.md)에 설명된 Mac 피드를 폴링한다.

## 배포

먼저 브로커 권한을 업데이트한 뒤 API를 배포한다. 웹 기록 기능은 웹 서버와 API에
동일한 `ARGOS_WEB_RIDE_TOKEN`을 설정해야 켜진다. 브라우저나 앱에 토큰을 전달하지 않는다.
[전체 배포 순서](README.en.md#deployment)를 확인한다.

`compose.yaml`은 Caddy 로드 밸런서 하나([Caddyfile](Caddyfile), 라운드 로빈) 뒤에 `api`
복제본 두 개(읽기 전용 컨테이너, 사용자 `nobody`)를 띄우고, `127.0.0.1:8767`에 공개한다.
복제본은 `argos-postgres_default` 네트워크에서 `postgres:5432`로, 로그인
`argos_api_reader`를 써서 데이터베이스에 닿는다.

복제본은 `argos-nats_default`에도 들어가, 브로커 로그인 `api`로서 저장된
`POST /v1/session/points` 배치마다 가장 새로운 점을 STM32 피드를 위해
`argos.riderN.phone.gps`에 알린다([argos_api/phone_feed.py](argos_api/phone_feed.py)).
이것은 최선 노력 방식이며 업로드를 지연시키거나 실패시키지 않는다. 먼저
`server/nats/setup.py`를 실행한다. 이 스크립트가 `~/.config/argos/jetstream/api.json`을
만든다.

`compose.tailscale.yaml`은 Caddy의 네트워크 네임스페이스에 Tailscale 사이드카를 더한다
(프로필 `tailscale`, 노드 `argos-web-api`). `tailscale/serve.json`은
`https://argos-web-api.example-tailnet.ts.net`을 서비스하고 포트 8767로 프록시한다. 이것이
iOS 앱의 `ARGOS_SESSION_API_URL`에 들어 있는 주소다. 여기서는 Funnel이 켜져 있으므로 이
주소는 tailnet 밖에서도 닿는다. 이를 막으려면 `AllowFunnel`을 false로 둔다. 노드 신원은
`tailscale-state` 볼륨에 있다. 이 볼륨은 지우지 않는다.

```sh
cd server/api
python3 setup.py     # first install only: creates api.env and the database role
docker compose -f compose.yaml -f compose.tailscale.yaml build api
docker compose -f compose.yaml -f compose.tailscale.yaml up -d --no-deps api
docker compose -f compose.yaml -f compose.tailscale.yaml --profile tailscale exec tailscale tailscale funnel status
curl --fail https://argos-web-api.example-tailnet.ts.net/health
```

다시 빌드하기 전에 실행 중인 컨테이너가 소스와 같은지 확인한다. 다른 작업이 여기에 배포되지
않은 수정을 남겼을 수 있다. Caddy를 다시 만들면 사이드카도 다시 만든다
(`--profile tailscale up -d --no-deps --force-recreate tailscale`).

### 데이터베이스 역할

로그인 `argos_api_reader`는
[`../postgres/sql/roles/argos_api_reader.sql`](../postgres/sql/roles/argos_api_reader.sql)에
정의되어 있다. 사용자, GPS 점, 텔레메트리, 환경 측정값을 읽고, 주행 세션을 쓰고, 폰 GPS 점을
넣고, 행을 주행에 다시 연결할 수 있으며, 그 밖에는 아무것도 할 수 없다. 이름은 역사적인 것이다.
`setup.py`(실운영)와 `sim-stack/simctl`(시뮬레이션)이 그 파일을 적용하고 비밀번호를 한
트랜잭션 안에서 설정한다. 새 데이터베이스의 스키마 자체는
[`../postgres/sql/schema.sql`](../postgres/sql/schema.sql)에서 온다. 실운영 데이터베이스를
그 상태로 만든 번호 붙은 마이그레이션은 `docs/records/postgres/migrations/`에 기록으로
남아 있으며 다시 실행하지 않는다. [데이터베이스 노트](../postgres/README.md)를 본다.

## 테스트

```sh
make test-python          # 저장소 루트에서: build/venv/api를 만들고 이 테스트를 돌린다
```

직접 돌리려면:

```sh
cd server/api
python3 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt
env -u ARGOS_TEST_ADMIN_DSN PYTHONPATH=.:../ingest .venv/bin/python -m unittest discover -s tests
```

이것은 데이터베이스가 필요 없는 테스트를 돌린다(스텁 저장소를 쓰고, 나머지는 건너뛴다). 일부 테스트
모듈이 ingest 코드를 import하므로 `PYTHONPATH`에 `../ingest`가 들어 있어야 하고, 같은 이유로
`requirements-dev.txt`가 ingest 의존성을 더한다.

- `ARGOS_TEST_ADMIN_DSN`을 설정하면 데이터베이스 테스트가 켜진다. 이 테스트는 `schema.sql`로
  새 데이터베이스를 만들어 쓰고 지우므로, DSN에는 데이터베이스를 만들 수 있는 로그인이 필요하다.
  **실운영 서버(포트 5432)는 절대 주지 않는다.** `127.0.0.1:25432`의 시뮬레이션 PostgreSQL을
  쓴다(`../../tools/sim-stack/simctl start`; 자격 증명은 `~/.config/argos/sim/postgres.env`).
- HTTP API를 직접 시험해 보려면 포트 8767이 아니라 `http://127.0.0.1:28767`의 시뮬레이션
  API를 쓴다(토큰은 `~/.config/argos/sim/api.env`). [sim-stack](../../tools/sim-stack/README.md)을 본다.

이전 검증 보고서는 [`../../docs/records/api/VALIDATION.md`](../../docs/records/api/VALIDATION.md)에 있다.
