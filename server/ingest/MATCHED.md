# Mac에서 하는 맵매칭

**한국어** · [English](MATCHED.en.md)

2026-10-12부터 맵매칭은 Mac이 한다. `argos-ingest` 안에서 도는 `argos_ingest/matcher.py`는
주행 중에 새로 커밋된 각 라이더의 원시 fix를 `app.gps_points`에서 읽고, 연속한 두 점마다
로컬 OSRM 엔진(`ARGOS_OSRM_URL`, 기본값 `http://host.docker.internal:15000`)에 묻고,
추정한 점을 `is_raw=false` 행으로 덧붙인다. 예전 Pi 매처를 옮겨 온 것으로, 정책과 행
형식이 같다:

- 주행에 속한(`session_id`가 있는) fix만 매칭한다. 주행 밖의 fix는 건너뛴다. 매칭된 점을
  읽는 것은 주행 기록뿐이고, 주행 밖의 점은 1분 뒤 지워진다.
- 모든 GPS 소스를 각자의 체인으로 매칭한다. 라이더의 Pi(`pi0805`/`pi2305`)와 짝지어진
  폰(`iphone08`/`iphone23`)을 한 쌍에 섞지 않는다. 추정된 행은 매칭에 쓴 원래 `device`를
  유지한다.
- Pi fix는 위치, GPS 시각, 10 이하의 HDOP가 있으면 쓸 수 있다. 폰 fix는 위치, 시각,
  25 m 이하의 정확도 반경이 있으면 쓸 수 있다.
- 소스 세션이 바뀌거나, 주행이 바뀌거나 일시 정지되거나, 초가 늘지 않거나, 간격이 120초를 넘거나, 속도가
  15 m/s를 넘으면 그 쌍은 절대 잇지 않는다.
- OSRM의 답은 신뢰도 0.5 이상인 매칭 하나일 때, 모든 점이 50 m 안으로 붙고, 자전거 모드만
  쓰고, 구간 속도가 그럴듯할 때만 쓴다.
- `after_row`와 `before_row`는 이제 두 원시 fix의 Mac `point_id` 값이다.
- 재시작 뒤에는 가장 새로운 원시 점부터 시작하며 지난 데이터를 채우지 않는다.
  OSRM 응답 제한 시간은 10초이며 연결 장애 시 같은 쌍을 최대 30회 재시도한다. 원시 GPS 저장에는 영향이 없다.

주행 기록(`server/api/argos_api/history.py`)은 한 주행에서 두 소스를 함께 쓴다. 폰을
우선하고, 폰에 5초 안에 쓸 수 있는 fix가 없는 시간은 Pi fix로 채운다. 매칭된 점은 그것이
덮는 측정 fix 대신 돌려주고, 어떤 매칭도 덮지 않는 측정 fix는 그대로 두며, 각 점에
`matched`를 표시한다. 매칭된 점의
속도는 그 점이 뒤따르는 fix의 측정 속도다.

Pi 매처, 그 SQLite 데이터베이스, `argos.rider*.gps.matched` 채널, `ARGOS_GPS_MATCHED`
스트림은 2026-10-12에 제거했으며 다시 들여오지 않는다. 매칭을 위해 NATS로 오가는 것은
없다.

## 설정

PostgreSQL 컨테이너와 Mac 포트 15000의 OSRM 엔진이 필요하다. 매처는 공유
`argos-ingest` 컨테이너 안에서 돈다. 받아들인 쌍마다 `matcher.py`는 OSRM 경로의 모든
좌표에 시각을 매기고 행들을 한 트랜잭션(`store`)으로 삽입한다. 점이 20,000개를 넘는
경로는 쓰지 않는다.
`server`에서:

```sh
python3 ingest/setup-matched-role.py
docker compose -f nats/compose.yaml up -d --build ingest
docker compose -f nats/compose.yaml logs --tail=20 ingest
```

설정은 ingest 역할 `argos_matched_ingest`를 만들며, 컨테이너 전체가 이 역할로
로그인한다([README.md](README.md) 참고). 매처에게 따로 된 로그인은 없다.
자격 증명은 `~/.config/argos/matched-ingest/ingest.env`에 둔다.

## 테스트와 중지

Mac 단위 테스트는 요구 패키지를 설치한 뒤 `server/ingest`에서 실행한다:
`python -m unittest tests.test_matcher -v`.
데이터베이스 테스트를 돌리려면 `ARGOS_MATCH_TEST_POSTGRES=1`, `ARGOS_MATCH_SCHEMA`, 그리고
`PGHOST`, `PGPORT`, `PGUSER`, `PGPASSWORD`에 관리자 로그인을 설정한다. 테스트는 고유한
이름의 `argos_matched_test_*` 데이터베이스만 만들고 지우며, 그러기 위해 `postgres` 유지보수
데이터베이스에 접속한다. `ARGOS_MATCH_SCHEMA`는
`../postgres/sql/schema.sql`의 경로다.

매처만 따로 멈출 수는 없다. `argos-ingest`를 멈추면 원시 GPS와 텔레메트리 저장도 함께
멈춘다. 어느 경우든 원시 행은 남고, 컨테이너가 다시 시작하면 가장 새로운 원시 점부터
매칭을 이어 간다.

## 저장되는 행

매처는 실제 GPS 관측 두 개가 연속한 각 쌍 사이의 OSRM 좌표에 고르게 나눈 타임스탬프를
매긴다. `t0`에서 `t1`에 걸친 좌표 `N`개에서, 좌표 `i`는
`t0 + round(i*(t1-t0)/(N-1))` 밀리초를 받는다.
예를 들어 10:00:00과 10:00:20 사이의 좌표 다섯 개는 00, 05, 10, 15, 20초를 받는다.
좌표 사이 거리는 이 공식에 영향을 주지 않으며, 실제 속도나 정지를 추정하지도 않는다.
원래 GPS 타임스탬프는 그대로 남는다.

- 행은 `app.gps_points`에 `is_raw=false`로 들어간다. 시각과 위치가 있고, 고도, 속도, 진행
  방향, 수신기 열은 NULL이다.
- `details`에는 `event_id`
  (`r<rider>:<source session>:<first row>:<last row>:bike-v2`), `confidence`, 그리고 보간을
  감싸는 두 원시 fix인 `after_row`/`before_row`가 기록된다. 2026-10-12 이전에 저장된 행에는
  `point_index`, `ts_ms`, `source_session`, `synthetic`, `timestamp_method`도 있지만 그것을
  읽는 곳은 없다.
- `source_session_id`와 `device`는 원시 fix의 값이다.
- 시각은 고유하지 않다. 두 쌍이 함께 쓰는 fix는 한 경로의 끝과 다음 경로의 시작에 저장되고,
  반올림 때문에 같은 타임스탬프가 생길 수 있다.
  한 매칭의 점들은 `point_id` 순서다.
- 받아들인 매칭에만 점이 있다. 신뢰도가 낮은 쌍, 간격이 긴 쌍, 그 밖에 거부된 쌍은 경로를
  만들어 내지 않고 진단용으로 로그만 남긴다.
- PostgreSQL은 한 매칭의 모든 점을 한 트랜잭션으로 덧붙인다. 이벤트 ID/해시 기반 중복
  제거는 없다.
- `session_id`는 추정 시각으로 배정되는 사용자 주행 연결이다. 매칭은 세션을 만들지 않는다.

```sql
SELECT user_id, device, source_session_id, point_time, lat, lon,
       details->>'event_id' AS event_id,
       (details->>'after_row')::bigint AS after_row,
       (details->>'before_row')::bigint AS before_row,
       (details->>'confidence')::float8 AS confidence
FROM app.gps_points
WHERE NOT is_raw
ORDER BY point_time, point_id LIMIT 100;
```

## 이력

2026-10-12까지는 각 Pi가 자기 매처를 돌렸다(Pi GPS SQLite → OSRM →
`matches.sqlite3` → `argos.rider{1,2}.gps.matched` → Mac consumer). 그 매처에서 기록한
이벤트와 검증 자료는
[../records/ingest/matched-validation/](../../docs/records/ingest/matched-validation/)에 있다.
