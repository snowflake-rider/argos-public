# 07. 주변 서비스와 시험 도구

> 커밋 `83db76c` 기준이다. 메인 작업 폴더의 미커밋 변경과 다른 점은 [00-overview.md](00-overview.md#커밋되지-않은-변경과의-차이)에 있다.

## 한 줄 요약

핵심 경로(Pi → NATS → ingest → PostgreSQL → API → iPhone) 바깥에서 그 데이터를 읽어 쓰는 세 서비스(Pi 의 `gps-api`, Mac 의 주행 표시등, STM32 디스플레이와 그 Mac 피드)와, 하드웨어 없이 같은 경로를 시험·점검하는 세 도구(`sim-stack`, `argos-sensor-sim`, `argosctl`)를 다룬다.

## 역할과 경계

| 부분 | 하는 일 | 하지 않는 일 | 앞 / 뒤 |
| --- | --- | --- | --- |
| `gps-api` (Pi, 포트 8766) | 팀 위치 공유(15초 lease, Pi 끼리 위치 교환), `/v1/rear-radar` 전달 라우트 | 저장, 경로 계산, 맵 매칭, 텔레메트리 제공. DB 가 없다 | 앞: Pi 의 GPSD(2947), 상대 Pi 의 `gps-api`. 뒤: iPhone 앱 |
| `mac-server/light` (Mac LaunchAgent) | 두 라이더의 최신 GPS 를 3초마다 읽어 주행 중이면 Matter 전구를 켠다 | 전구 페어링, 밝기·색 제어, 손으로 켠 전구 끄기 | 앞: 중앙 API `/v1/gps/latest`. 뒤: matter.js shell → 전구 |
| `argos-reverse-geocoding` (Mac, 포트 8768) | 두 라이더의 최신 GPS 에 NAVER 역지오코딩 주소를 붙여 protobuf/JSON 으로 응답, STM32 가 보낸 온습도·조도를 `app.environment` 에 INSERT | 주소 저장·캐시, 임의 좌표 조회, 쓰기 엔드포인트 | 앞: 중앙 API `/v1/gps/latest`, NAVER. 뒤: STM32 |
| `argos-stm32` 펌웨어 | ESP-01 로 Mac 피드를 10초마다 폴링, nanopb 로 디코드, TFT 에 주소/좌표 표시, DHT11·CDS 를 5초마다 읽음 | NATS 구독, DB 접속, HTTPS | 앞: Mac 피드. 뒤: TFT 화면 |
| `sim-stack` | 격리된 broker·DB·ingest·API 를 띄우고, 수정하지 않은 `argos-sensor-stream` 을 합성 센서 입력으로 구동 | 라이더 2 의 Pi, `gps-api`, 카메라, STM32 피드 모사 | 실제 OSRM 엔진만 공유 |
| `argos-sensor-sim` | 결정적 합성 판독값을 NDJSON/HTTP/UDP 로 제공 | NATS 발행, 시리얼·BLE 접근, 실제 DB 쓰기 | 뒤: iOS 앱(개발용) |
| `argosctl` (Mac 런처) | SSH(Tailscale)로 Pi 의 네이티브 `argosctl` 을 한 번 실행하고 JSON 을 검증해 돌려준다 | 파일 업로드, 빌드, 서비스 제어, 재시도 | 뒤: `argos-pi/cli` 의 C 헬퍼 |

## 파일 지도

| 파일 | 줄 수 | 책임 |
| --- | --- | --- |
| `gps-api/argos_gps/server.py` | 74 | HTTP 라우팅과 두 종류의 bearer 인증 |
| `gps-api/argos_gps/team.py` | 154 | 공유 lease, 상대 Pi 조회, GPSD `?POLL` 읽기 |
| `gps-api/argos_gps/radar.py` | 22 | `127.0.0.1:8768/v1/rear-radar` 전달 |
| `gps-api/argos_gps/uwb.py` | 35 | SQLite `uwb_range` 의 최신 거리 읽기(읽기 전용) |
| `gps-api/argos_gps/__main__.py` | 39 | 인자, 토큰 파일 검증, 서버 기동 |
| `gps-api/deploy/install.sh` | 39 | systemd user unit 과 토큰 생성 |
| `mac-server/light/argos_light.py` | 172 | 주행 판정, 상태 기계, Matter 명령 |
| `mac-server/light/lightctl` | 147 | LaunchAgent 설치/시작/중지/상태 |
| `mac-server/reverse-geocoding/argos_reverse/app.py` | 125 | Flask 라우트, 인증, 속도 제한, 응답 조립 |
| `mac-server/reverse-geocoding/argos_reverse/model.py` | 191 | GPS → protobuf 변환, NAVER 응답 해석, 신선도 |
| `mac-server/reverse-geocoding/argos_reverse/clients.py` | 111 | GPS API·NAVER 클라이언트, `EnvironmentStore` |
| `mac-server/reverse-geocoding/proto/location.proto`, `location.options` | 87, 23 | 응답 스키마와 nanopb 고정 길이 |
| `mac-server/reverse-geocoding/firmware/reverse_http.c` | 158 | 보드에서 쓰는 HTTP 파서와 요청 생성, 패킷 검증 |
| `mac-server/reverse-geocoding/tools/install.py` | 118 | 토큰·DB role·LaunchAgent 프로비저닝 |
| `mac-server/reverse-geocoding/firmware/nanopb/`, `firmware/generated/`, `location_pb2.py` | — | 벤더/생성물(분석하지 않음) |
| `argos-stm32/Core/Src/main.c` | 966 | 메인 루프, 폴링, 화면 구성, UART 콜백 |
| `argos-stm32/Core/Src/esp.c` | 323 | ESP-01 AT 명령, 수신 링 버퍼, `+IPD` 해석 |
| `argos-stm32/Core/Src/tft.c` | 336 | SPI TFT 드라이버와 UTF-8 한글 출력 |
| `argos-stm32/Core/Src/dht.c` | 156 | DHT11 비트뱅 읽기(DWT 사이클 카운터) |
| `mac-server/sim-stack/compose.yaml` | 128 | 격리 스택 5개 서비스 정의 |
| `mac-server/sim-stack/pi/feeder.py` | 324 | 가짜 GPSD·UWB·LoRa·BlueZ |
| `mac-server/sim-stack/simctl` | 151 | 자격 증명 생성, 기동, 상태, 시나리오 전환 |
| `mac-server/argos-sensor-sim/argos_sensor_sim/model.py` | 288 | 결정적 센서 모델 |
| `mac-server/argos-sensor-sim/argos_sensor_sim/server.py`, `cli.py` | 164, 195 | HTTP/UDP 어댑터, CLI |
| `mac-server/argosctl/argosctl` | 279 | 읽기 전용 SSH 런처 |

## 핵심 흐름

### gps-api: 팀 위치 한 번 조회

1. 앱이 `POST /v1/team {session, sequence, enabled}` 을 보낸다. 소유자 토큰을 `hmac.compare_digest` 로 확인하고, 본문은 1~1024바이트만 받는다 ([server.py:53-63](../../../devices/pi-gps-api/argos_gps/server.py#L53)).
2. `Team.update` 가 sequence 가 더 클 때만 반영하고 만료 시각을 `clock() + 15` 로 둔다 ([team.py:20](../../../devices/pi-gps-api/argos_gps/team.py#L20), [team.py:49-55](../../../devices/pi-gps-api/argos_gps/team.py#L49)).
3. 앱이 `GET /v1/team` 을 부르면 `snapshot` 이 상대 Pi 의 `peer_url + /v1/team/position` 을 peer 토큰, 1초 타임아웃, 4096바이트 한도로 조회한다 ([team.py:88-93](../../../devices/pi-gps-api/argos_gps/team.py#L88)).
4. 상대 Pi 는 자신도 공유 중일 때만 GPSD 에 `?POLL` 을 보내 최신 fix 를 읽고, 3초 이내의 유효 좌표만 내준다 ([team.py:58-70](../../../devices/pi-gps-api/argos_gps/team.py#L58), [team.py:76](../../../devices/pi-gps-api/argos_gps/team.py#L76), [team.py:141-151](../../../devices/pi-gps-api/argos_gps/team.py#L141)).
5. 요청에 걸린 시간을 나이에 더해 다시 3초 규칙을 적용하고 `live`/`waiting_for_gps`/`not_sharing`/`unavailable` 로 답한다 ([team.py:95-102](../../../devices/pi-gps-api/argos_gps/team.py#L95)).

### 주행 표시등: 한 주기

1. `read_riders` 가 라이더 1, 2 에 대해 `GET http://127.0.0.1:8767/v1/gps/latest?user_id=N` 을 5초 타임아웃으로 부른다. 실패는 `None` 이다 ([argos_light.py:101-112](../../../server/light/argos_light.py#L101)).
2. `moving` 이 `has_fix is True`, `0 <= age_seconds <= 15`, `speed_kmh >= 5.0` 을 모두 만족할 때만 참을 돌려준다 ([argos_light.py:24-25](../../../server/light/argos_light.py#L24), [argos_light.py:37-45](../../../server/light/argos_light.py#L37)).
3. `Decider.step` 이 10초 연속 주행이면 `"on"`, 자신이 켠 뒤 180초 동안 아무도 주행하지 않으면 `"off"` 를 낸다 ([argos_light.py:55-66](../../../server/light/argos_light.py#L55)).
4. `matter` 가 `node app.js 535 --netInterface en0` 을 띄워 한 줄 명령을 넣고, 출력에 확인 문구가 나올 때까지 최대 30초 기다린다 ([argos_light.py:30-34](../../../server/light/argos_light.py#L30), [argos_light.py:69-98](../../../server/light/argos_light.py#L69)).
5. 확인되면 `decider.on` 을 바꾸고, 아니면 30초 뒤 재시도한다. 상태를 `status.json` 에 원자적으로 쓰고 3초 잔다 ([argos_light.py:141-155](../../../server/light/argos_light.py#L141)).

### STM32 와 Mac 피드: 폴링 한 번

1. 보드: `reverse_Task` 가 `now - lastRequest >= pollAfter`(초기 10000 ms)이면 요청을 만든다. 30초 이내의 온습도·조도가 있으면 쿼리에 `&t10=&rh=&light=` 를 붙인다 ([main.c:97](../../../devices/stm32-display/Core/Src/main.c#L97), [main.c:697-708](../../../devices/stm32-display/Core/Src/main.c#L697), [reverse_http.c:141-157](../../../server/reverse-geocoding/firmware/reverse_http.c#L141)).
2. 보드: `ESP_Send` 가 `AT+CIPSEND=<길이>` 를 보내고 `>` 프롬프트(1초), `SEND OK`(3초)를 기다린다 ([esp.c:288-323](../../../devices/stm32-display/Core/Src/esp.c#L288)).
3. Mac: `authorize` 가 bearer 토큰을 확인하고 GET/HEAD 만 허용한다 ([app.py:45-52](../../../server/reverse-geocoding/argos_reverse/app.py#L45)). 쿼리 인자를 검증하고, 겹치거나 1초 안에 다시 온 요청은 429 로 거절한다 ([app.py:75-93](../../../server/reverse-geocoding/argos_reverse/app.py#L75)).
4. Mac: 센서 값이 있으면 `EnvironmentStore.record` 가 `argos_environment_writer` 로 접속해 한 행을 INSERT 한다. 실패해도 경고만 남기고 진행한다 ([app.py:95-100](../../../server/reverse-geocoding/argos_reverse/app.py#L95), [clients.py:102-111](../../../server/reverse-geocoding/argos_reverse/clients.py#L102)).
5. Mac: 스레드 2개로 라이더별 `gps.latest` → `location_from_gps` → `enrich`(NAVER 호출)를 돌린다 ([app.py:103-105](../../../server/reverse-geocoding/argos_reverse/app.py#L103), [clients.py:44-52](../../../server/reverse-geocoding/argos_reverse/clients.py#L44), [clients.py:73-93](../../../server/reverse-geocoding/argos_reverse/clients.py#L73)).
6. Mac: NAVER 에 쓴 시간을 반영해 나이를 다시 계산하고 `LocationResponse` 를 직렬화한다 ([app.py:114-120](../../../server/reverse-geocoding/argos_reverse/app.py#L114), [model.py:54-60](../../../server/reverse-geocoding/argos_reverse/model.py#L54)).
7. 보드: USART6 수신 인터럽트가 바이트를 링 버퍼에 넣고 ([main.c:921-925](../../../devices/stm32-display/Core/Src/main.c#L921), [esp.c:35-44](../../../devices/stm32-display/Core/Src/esp.c#L35)), 메인 루프의 `esp_poll` 이 `+IPD,길이:` 뒤 데이터를 최대 512바이트 조각으로 `ESP_OnData` 에 넘긴다 ([esp.c:92-125](../../../devices/stm32-display/Core/Src/esp.c#L92)).
8. 보드: `rg_http_feed` 가 헤더와 `Content-Length` 를 확인하고 본문이 다 차면 `pb_decode` 와 `rg_packet_valid` 를 통과시킨다 ([reverse_http.c:105-139](../../../server/reverse-geocoding/firmware/reverse_http.c#L105)).
9. 보드: `reverse_Received` 가 제목(`User N (LIVE)` 등), 주소 또는 오류 문구, 좌표/속도 문자열을 만들고 `addrNew` 비트를 세운다. 메인 루프가 해당 칸을 다시 그린다 ([main.c:631-670](../../../devices/stm32-display/Core/Src/main.c#L631), [main.c:214-221](../../../devices/stm32-display/Core/Src/main.c#L214)).

### sim-stack: 합성 GPS 한 점

1. `simctl start` 가 `~/.config/argos/sim/` 에 전용 자격 증명을 만들고, broker·DB 를 올리고, 실제 DB 에서 `app.users` 만 복사하고, `mac-server/nats/setup.py` 의 `provision` 을 `nats://127.0.0.1:24222` 에 실행한 뒤 나머지를 빌드해 올린다 ([simctl:44-58](../../../tools/sim-stack/simctl#L44), [simctl:61-79](../../../tools/sim-stack/simctl#L61), [simctl:87-100](../../../tools/sim-stack/simctl#L87)).
2. `pi0805` 컨테이너의 진입점은 `feeder.py` 이다. 사설 `dbus-daemon`, 가짜 GPSD·UWB·LoRa·BlueZ 스레드를 띄운 뒤 `argos-sensor-stream` 을 자식 프로세스로 실행한다 ([Dockerfile:29](../../../tools/sim-stack/pi/Dockerfile#L29), [feeder.py:303-320](../../../tools/sim-stack/pi/feeder.py#L303)).
3. 가짜 GPSD 가 `?WATCH` 를 받은 뒤 1 Hz 로 `TPV`/`SKY` 를 `route.json` 경로 위 좌표로 보낸다 ([feeder.py:100-141](../../../tools/sim-stack/pi/feeder.py#L100)).
4. 바이너리는 `NATS_URL=nats://nats:4222`(시뮬레이션 broker)로 발행하고, 시뮬레이션 `ingest` 가 시뮬레이션 PostgreSQL 에 쓰며 맵 매칭만 실제 OSRM(`host.docker.internal:15000`)에 묻는다 ([compose.yaml:102](../../../tools/sim-stack/compose.yaml#L102), [compose.yaml:46-47](../../../tools/sim-stack/compose.yaml#L46)).
5. `simctl status` 가 `app.gps_points` 행 수와 컨테이너 안 `status.json` 의 UWB·LoRa·레이더·phone feed 상태를 보여준다 ([simctl:103-125](../../../tools/sim-stack/simctl#L103)).

### argosctl: 명령 한 번

1. `validate_command` 가 `argos-pi/cli/schema.json` 의 명령 목록과 enum 인자에 맞는지 네트워크 접근 전에 확인한다 ([argosctl:192-211](../../../tools/argosctl/argosctl#L192)).
2. `tailnet_destination` 이 호스트를 고정 표(`pi0805`, `pi2304`) 또는 `tailscale status --json` 의 Tailscale 대역 주소 하나로 해석한다 ([argosctl:95-138](../../../tools/argosctl/argosctl#L95)).
3. `ssh_argv` 가 고정 옵션과 `exec <helper> <shlex.join 인자>` 하나로 명령을 만든다 ([argosctl:141-154](../../../tools/argosctl/argosctl#L141)).
4. `run_bounded` 가 시간(`timeout_ms/1000 + 10` 초)과 stdout 2 MiB 한도 안에서 실행한다 ([argosctl:22](../../../tools/argosctl/argosctl#L22), [argosctl:48-83](../../../tools/argosctl/argosctl#L48), [argosctl:245](../../../tools/argosctl/argosctl#L245)).
5. `validate_response` 가 응답 봉투의 키·타입과 종료 코드의 일치를 확인하고 그대로 출력한다 ([argosctl:214-228](../../../tools/argosctl/argosctl#L214)).

## 핵심 코드

### gps-api: 인증이 두 갈래다

```python
        def do_GET(self):
            if urlsplit(self.path).path == '/v1/team/position':
                if not team.authorized_peer(self.headers.get('Authorization', '')):
                    return self.reply(401, dict(error='Team credential required'))
                return self.reply(200, team.position())
            if token and not hmac.compare_digest(self.headers.get('Authorization', '').encode(), ('Bearer '+token).encode()):
                return self.reply(401, dict(error='API token required'))
            try:
                path = [unquote(p) for p in urlsplit(self.path).path.strip('/').split('/')]
                if path == ['v1','team']:
                    result = team.snapshot()
                elif path == ['v1','rear-radar']:
                    result = rear_radar_snapshot()
                else:
                    return self.reply(404, dict(error='endpoint not found'))
```

[server.py:30-44](../../../devices/pi-gps-api/argos_gps/server.py#L30). `/v1/team/position` 은 상대 Pi 전용이라 peer 토큰만 받고, 나머지 GET 은 소유자 토큰만 받는다. 테스트가 두 토큰을 서로 바꿔 넣으면 401 임을 확인한다 ([test_team.py:72-76](../../../devices/pi-gps-api/tests/test_team.py#L72)). 라우트는 `/v1/team`, `/v1/rear-radar` 둘뿐이고 그 밖은 404 다.

### gps-api: 늦게 온 "켜기"가 "끄기"를 되돌리지 못한다

```python
        with self.lock:
            session, sequence = body['session'], body['sequence']
            if sequence > self.sequences.get(session, -1):
                if session not in self.sequences and len(self.sequences) >= 128:
                    raise ValueError('too many sharing sessions; restart API')
                self.sequences[session] = sequence
                self.until = self.clock() + self.lease_seconds if body['enabled'] else 0
        return dict(enabled=self.enabled(), lease_seconds=self.lease_seconds)
```

[team.py:49-56](../../../devices/pi-gps-api/argos_gps/team.py#L49). 세션별 최대 sequence 를 기억해 순서가 뒤바뀐 요청을 무시한다. lease 는 15초라 앱이 갱신을 멈추면 공유가 저절로 꺼진다. 세션 표는 128개로 제한되고 프로세스 메모리에만 있다.

### 표시등: 주행 판정과 상태 기계

```python
def moving(reading):
    """True only for a fresh, valid fix at riding speed. Missing data is not riding."""
    try:
        speed, age = reading["point"]["speed_kmh"], reading["age_seconds"]
        return (reading["has_fix"] is True and type(age) in (int, float)
                and 0 <= age <= FRESH_SECONDS
                and type(speed) in (int, float) and speed >= MOVING_KMH)
    except (KeyError, TypeError):
        return False
```

[argos_light.py:37-45](../../../server/light/argos_light.py#L37). 데이터 없음, fix 없음, API 실패(`None`)는 모두 예외 경로로 `False` 가 된다. "속도 0"으로 해석하지 않는다. `type(...) in (int, float)` 은 `True` 같은 bool 도 걸러낸다([test_light.py:17-22](../../../server/light/tests/test_light.py#L17)).

```python
    def step(self, any_moving, now):
        if any_moving:
            if self.moving_since is None:
                self.moving_since = now
            self.last_moving = now
            if not self.on and now - self.moving_since >= ON_AFTER_SECONDS:
                return "on"
        else:
            self.moving_since = None
            if self.on and now - self.last_moving >= OFF_AFTER_SECONDS:
                return "off"
        return None
```

[argos_light.py:55-66](../../../server/light/argos_light.py#L55). `self.on` 은 전구가 명령을 확인했을 때만 바뀌므로([argos_light.py:146-147](../../../server/light/argos_light.py#L146)) 확인되지 않은 "on" 은 다음 주기에 다시 나오고, `off` 는 `self.on` 이 참일 때만 나온다. 손으로 켠 전구는 건드리지 않는다는 규칙이 이 조건 하나로 구현된다.

### Mac 피드: 한 번에 한 요청, 환경값은 표시를 막지 않는다

```python
        if not lock.acquire(blocking=False):
            return error("busy", "Retry later", 429)
        try:
            now_monotonic = time.monotonic()
            if now_monotonic - last_request[0] < minimum_interval:
                return error("rate_limited", "Retry later", 429)
            last_request[0] = now_monotonic
            if sample and environment:
                try:
                    environment.record(*sample)
                except UpstreamError:
                    # A storage failure must not blank the GPS display.
                    app.logger.warning("Environment reading not stored")
```

[app.py:88-100](../../../server/reverse-geocoding/argos_reverse/app.py#L88). 요청마다 NAVER 를 새로 부르므로 겹침과 1초 이내 반복을 429 로 막아 호출 수를 제한한다. 429 로 끝난 요청은 환경값도 저장하지 않는다. 저장은 위치 조회보다 먼저 하지만 실패가 응답을 막지 않는다.

### 보드: 조각난 HTTP 응답을 고정 버퍼로 받는다

```c
        } else {
            if (parser->body_len >= parser->content_length) goto invalid;
            parser->body[parser->body_len++] = data[i];
            if (parser->body_len == parser->content_length) {
                if (i+1 != length) goto invalid;
                /* Drain a bounded 429 body so the next request can reuse TCP. */
                if (parser->retry) {
                    parser->finished = 1;
                    return RG_RETRY;
                }
                pb_istream_t stream = pb_istream_from_buffer(parser->body, parser->body_len);
                if (!pb_decode(&stream, argos_reverse_LocationResponse_fields, response) ||
                    !rg_packet_valid(response)) goto invalid;
                parser->finished = 1;
                return RG_READY;
            }
        }
```

[reverse_http.c:117-133](../../../server/reverse-geocoding/firmware/reverse_http.c#L117). 본문 버퍼는 `argos_reverse_LocationResponse_size`(생성 헤더에서 6450바이트)로 고정이고 헤더는 1024바이트다([reverse_http.h:9-10](../../../server/reverse-geocoding/firmware/reverse_http.h#L9)). `Content-Length` 가 버퍼보다 크거나, `Transfer-Encoding`/`Content-Encoding` 이 있거나, 본문 뒤에 여분 바이트가 오면 거절한다. 429 는 본문을 끝까지 읽어 TCP 연결을 재사용한다.

### 보드: 메인 루프

```c
  while (1)
  {
      if(serverDataSeen && HAL_GetTick() - lastServerData >=
#ifdef ARGOS_REVERSE_API
          25000
...
      )
      {
          gps_MarkOffline();
      }
	  while(rx2Tail != rx2Head)
	  {
			debug_Command(rx2Data[rx2Tail]);
			rx2Tail = (rx2Tail + 1) % RX2_LINES;
	  }
	  ESP_Task();			// WiFi/서버가 끊겨 있으면 다시 접속 (접속 중에는 몇 초 멈출 수 있음)
#ifdef ARGOS_REVERSE_API
      reverse_Task();
#endif
```

[main.c:187-207](../../../devices/stm32-display/Core/Src/main.c#L187). RTOS 없이 하나의 슈퍼루프다. 순서는 오프라인 판정 → PC 시리얼 명령 → ESP 상태/재접속 → 폴링 → 상태 표시 → 화면 갱신 → 센서(5초, HTTP 응답 대기 중에는 건너뜀, [main.c:222-230](../../../devices/stm32-display/Core/Src/main.c#L222))이다. 인터럽트는 USART2·USART6 수신(1바이트 `HAL_UART_Receive_IT`)과 HAL 의 SysTick 뿐이며, 인터럽트 안에서는 버퍼에 넣기만 한다([main.c:899-926](../../../devices/stm32-display/Core/Src/main.c#L899)).

### sim-stack: 레이더는 가짜 BlueZ 로 넣는다

```python
    def notify():
        nonlocal sequence
        sequence += 1
        frame = radar_frame(sequence)
        if frame:
            bus.emit_signal(None, tx, "org.freedesktop.DBus.Properties", "PropertiesChanged", GLib.Variant(
                "(sa{sv}as)", ("org.bluez.GattCharacteristic1", {"Value": GLib.Variant("ay", frame)}, [])))
        return True

    bus.register_object("/", node.interfaces[0], called, None, None)
    bus.register_object(tx, node.interfaces[1], called, None, None)
    bus.call_sync("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus", "RequestName",
                  GLib.Variant("(su)", ("org.bluez", 0)), None, Gio.DBusCallFlags.NONE, -1, None)
    GLib.timeout_add(200, notify)
```

[feeder.py:274-287](../../../tools/sim-stack/pi/feeder.py#L274). 컨테이너 안 사설 버스(`unix:path=/run/sim/bus`, [bus.conf:5](../../../tools/sim-stack/pi/bus.conf#L5))에서 `org.bluez` 이름을 차지하고, Nordic UART notify 특성의 `PropertiesChanged` 를 200 ms 마다 내보낸다. 바이너리는 `DBUS_SYSTEM_BUS_ADDRESS` 로 이 버스를 시스템 버스로 본다([compose.yaml:109-110](../../../tools/sim-stack/compose.yaml#L109)). 실제 Bluetooth 는 쓰지 않는다.

### argosctl: SSH 가 할 수 있는 일을 옵션으로 좁힌다

```python
    executable = shlex.quote(remote_bin) if remote_bin else '"$HOME/argos-pi/cli/build/argosctl"'
    remote_command = "exec " + executable + " " + shlex.join(forwarded)
    options = [
        "BatchMode=yes", "StrictHostKeyChecking=yes", "UpdateHostKeys=no",
        "ConnectTimeout=8", "ConnectionAttempts=1", "ProxyCommand=none", "ProxyJump=none",
        "ControlMaster=no", "ControlPath=none", "ClearAllForwardings=yes",
        "PermitLocalCommand=no", "RemoteCommand=none", "LogLevel=ERROR",
        "ServerAliveInterval=3", "ServerAliveCountMax=2", "HostName=" + destination,
    ]
```

[argosctl:142-150](../../../tools/argosctl/argosctl#L142). 원격에서 실행되는 것은 헬퍼 하나이고 인자는 `shlex.join` 으로 인용된다. 비밀번호 프롬프트, 새 호스트 키 수락, 포워딩, 프록시, 연결 재사용이 모두 꺼져 있다.

## 설계 결정과 근거

| 결정 | 버린 대안 | 이유 | 근거 코드 |
| --- | --- | --- | --- |
| `gps-api` 는 저장하지 않고 요청 시 GPSD 를 직접 읽는다 | Pi SQLite 에 기록 후 조회 | GPS 이력은 Mac PostgreSQL 한 곳에만 둔다. GPSD 는 다중 클라이언트를 지원해 시리얼 소유권을 건드리지 않는다 | [team.py:134-151](../../../devices/pi-gps-api/argos_gps/team.py#L134) |
| 팀 공유를 15초 lease 로 | 켜짐/꺼짐 영구 플래그 | 앱이 죽거나 연결이 끊기면 위치 노출이 자동으로 끝난다 | [team.py:20](../../../devices/pi-gps-api/argos_gps/team.py#L20), [team.py:55](../../../devices/pi-gps-api/argos_gps/team.py#L55) |
| 표시등은 API 를 3초마다 폴링 | NATS 구독, DB 직접 조회 | 표시등 전용 broker 계정이나 DB role 이 필요 없고, API 가 이미 Pi/폰 중 최신 점과 나이를 계산해 준다 | [argos_light.py:28](../../../server/light/argos_light.py#L28), [argos_light.py:106](../../../server/light/argos_light.py#L106) |
| 켤 때 10초, 끌 때 180초의 비대칭 지연 | 속도 임계값만으로 즉시 전환 | GPS 속도 잡음으로 켜지는 것과 신호 대기 때 꺼지는 것을 막는다 | [argos_light.py:26-27](../../../server/light/argos_light.py#L26) |
| Matter 제어를 matter.js shell 하위 프로세스로 | Home Assistant, Tapo 클라우드 계정 | 컨테이너·계정 없이 이미 페어링된 fabric 을 재사용한다(README 진술) | [argos_light.py:19-22](../../../server/light/argos_light.py#L19), [argos_light.py:75-77](../../../server/light/argos_light.py#L75) |
| 보드는 Mac 피드를 HTTP 로 폴링 | 보드가 NAVER 를 직접 호출, 서버 푸시 | README 에 따르면 ESP-01 펌웨어가 NAVER HTTPS 에 필요한 SNI 를 쓸 수 없다. NAVER 키와 DB 자격 증명이 Mac 에만 남는다 | [README.md:115-117](../../../server/reverse-geocoding/README.en.md#L117), [clients.py:80-83](../../../server/reverse-geocoding/argos_reverse/clients.py#L80) |
| 보드 응답을 protobuf(nanopb) 로 | JSON 파싱 | `location.options` 의 `max_size`/`max_count` 로 모든 필드가 정적 배열이 되어 힙 없이 최대 크기가 정해진다 | [location.options:1-23](../../../server/reverse-geocoding/proto/location.options#L1), [reverse_http.h:10](../../../server/reverse-geocoding/firmware/reverse_http.h#L10) |
| 환경값을 위치 요청의 쿼리에 실어 보낸다 | 별도 POST 엔드포인트 | 보드의 TCP 연결·요청 경로가 하나로 유지되고 API 는 GET/HEAD 만 받는다 | [main.c:565-571](../../../devices/stm32-display/Core/Src/main.c#L565), [app.py:51-52](../../../server/reverse-geocoding/argos_reverse/app.py#L51) |
| 환경값 INSERT 전용 role | 기존 ingest/API role 재사용 | LAN 에 노출된 서비스가 가진 DB 권한이 `app.environment` INSERT 뿐이다 | [install.py:45-51](../../../server/reverse-geocoding/tools/install.py#L45), [schema.sql:202-204](../../../server/postgres/sql/schema.sql#L202) |
| 주소를 저장·캐시하지 않는다 | 좌표별 캐시 | README 가 NAVER Maps 약관의 재사용·저장 제한을 이유로 든다. 대신 요청 수를 429 로 제한한다 | [README.md:202-207](../../../server/reverse-geocoding/README.en.md#L204), [app.py:56](../../../server/reverse-geocoding/argos_reverse/app.py#L56) |
| sim-stack 은 Pi 바이너리를 고치지 않고 입력만 바꾼다 | 바이너리에 테스트 모드 추가, 합성 메시지를 broker 에 직접 발행 | 시작 점검, 큐, 재전송, protobuf 인코딩까지 실제 코드가 돈다 | [Dockerfile:14-18](../../../tools/sim-stack/pi/Dockerfile#L14), [feeder.py:1-8](../../../tools/sim-stack/pi/feeder.py#L1) |
| 격리는 "별도 broker·DB·포트·자격 증명" 으로 | 판독값에 synthetic 표시 | 수정하지 않은 바이너리는 표시를 붙이지 않으므로 표시가 아니라 분리로 보장한다 | [compose.yaml:10](../../../tools/sim-stack/compose.yaml#L10), [compose.yaml:21](../../../tools/sim-stack/compose.yaml#L21), [compose.yaml:78](../../../tools/sim-stack/compose.yaml#L78) |
| `argosctl` 은 얇은 런처, 점검은 Pi 의 C 헬퍼 | Mac 에서 여러 SSH 명령으로 수집 | 요청당 SSH 한 번, Pi 에 Python 배포 없음 | [argosctl:2](../../../tools/argosctl/argosctl#L2), [argosctl:248](../../../tools/argosctl/argosctl#L248) |

## 실패 시 동작

**gps-api**
- 상대 Pi 무응답/잘못된 JSON/4096바이트 초과: 예외를 삼키고 멤버 상태 `unavailable` 로 200 응답한다 ([team.py:103-104](../../../devices/pi-gps-api/argos_gps/team.py#L103)).
- GPSD 무응답(0.5초 타임아웃)·fix 없음·3초 초과: 좌표 없이 `sharing: true, position: null` ([team.py:141-154](../../../devices/pi-gps-api/argos_gps/team.py#L141)).
- 조회 도중 공유가 꺼짐: 이미 읽은 좌표를 버리고 `sharing: false` 를 돌려준다 ([team.py:67-69](../../../devices/pi-gps-api/argos_gps/team.py#L67)).
- 레이더 수신기 무응답: 503 과 `warning: UNKNOWN, targets: []`. "안전"으로 표시하지 않는다 ([server.py:46-48](../../../devices/pi-gps-api/argos_gps/server.py#L46)).
- 프로세스 재시작: lease 와 sequence 표가 사라져 공유가 꺼진 상태로 시작한다. systemd 가 5초 뒤 재시작한다 ([install.sh:28-29](../../../devices/pi-gps-api/deploy/install.sh#L28)).

**표시등**
- API 불통: 두 라이더 모두 `None` → 주행 아님. 켜져 있었다면 180초 뒤 끈다.
- 전구 무응답: `decider.on` 이 바뀌지 않고 30초마다 재시도, `last_error` 를 기록한다 ([argos_light.py:148-149](../../../server/light/argos_light.py#L148)).
- 프로세스 재시작: `KeepAlive` 로 10초 간격 재기동([lightctl:60-62](../../../server/light/lightctl#L60)). `decider.on` 은 `False` 로 시작하므로 재시작 전에 켠 전구는 이 서비스가 끄지 않는다.
- SIGTERM/SIGINT: 루프를 빠져나가며 전구는 그대로 둔다 ([argos_light.py:156](../../../server/light/argos_light.py#L156)).

**Mac 피드**
- GPS API 불통(4초 타임아웃)이나 형식 오류: 503 `gps_unavailable`. 거짓 `NO_DATA` 를 만들지 않는다 ([app.py:110-113](../../../server/reverse-geocoding/argos_reverse/app.py#L110)).
- NAVER 실패: GPS 는 200 으로 유지하고 주소 상태만 `AUTH_ERROR`/`RATE_LIMITED`/`UPSTREAM_ERROR`/`NOT_CONFIGURED` 로 둔다 ([clients.py:86-93](../../../server/reverse-geocoding/argos_reverse/clients.py#L86)).
- 범위 밖 `t10`/`rh`/`light`, 모르는 인자, 중복 인자: 400 ([app.py:23-30](../../../server/reverse-geocoding/argos_reverse/app.py#L23), [app.py:75-77](../../../server/reverse-geocoding/argos_reverse/app.py#L75)).
- DB 불통: 경고 로그 후 위치 응답은 정상. `db.env` 가 없으면 저장소 없이 기동해 값을 버린다 ([\_\_main\_\_.py:26](../../../server/reverse-geocoding/argos_reverse/__main__.py#L26)).
- 내부 예외: 원문을 로그에 남기지 않고 500 `internal_error` ([app.py:64-67](../../../server/reverse-geocoding/argos_reverse/app.py#L64)).

**STM32**
- 서버 응답 없음: 요청 후 15초면 `ESP_Close` 로 TCP 를 닫고 5초 뒤 재접속한다. 성공 응답이 25초 없으면 두 칸을 `OFFLINE` 으로 표시한다 ([main.c:690-696](../../../devices/stm32-display/Core/Src/main.c#L690), [esp.c:12](../../../devices/stm32-display/Core/Src/esp.c#L12), [main.c:189-198](../../../devices/stm32-display/Core/Src/main.c#L189)).
- 429: 2초 뒤 같은 연결로 재시도, 성공하면 서버가 준 `poll_after_ms` 로 돌아간다 ([main.c:592-598](../../../devices/stm32-display/Core/Src/main.c#L592), [main.c:638](../../../devices/stm32-display/Core/Src/main.c#L638)).
- 잘못된 HTTP/protobuf: `RG_ERROR` → 연결을 닫고 다시 시작한다 ([main.c:599-604](../../../devices/stm32-display/Core/Src/main.c#L599)).
- 응답 사이에 fix 가 오래됨: 보드가 받은 나이에 경과 시간을 더해 10초를 넘으면 스스로 `STALE` 로 바꾼다 ([main.c:681-687](../../../devices/stm32-display/Core/Src/main.c#L681)).
- 링 버퍼(8192바이트) 가득 참: 새 바이트를 버린다 ([esp.c:11](../../../devices/stm32-display/Core/Src/esp.c#L11), [esp.c:38-43](../../../devices/stm32-display/Core/Src/esp.c#L38)). UART 오버런: 오류 콜백이 수신을 다시 건다 ([main.c:928-934](../../../devices/stm32-display/Core/Src/main.c#L928)).
- DHT11 미연결: 단계마다 100 µs 타임아웃으로 빠져나와 `DHT11 오류` 를 표시하고 값을 보내지 않는다. 30초 넘은 값은 요청에서 빠진다 ([dht.c:100-109](../../../devices/stm32-display/Core/Src/dht.c#L100), [main.c:533-538](../../../devices/stm32-display/Core/Src/main.c#L533), [main.c:702](../../../devices/stm32-display/Core/Src/main.c#L702)).

**sim-stack / argosctl**
- UWB·LoRa 가 시작 점검에 응답하지 않으면 바이너리가 종료하고 `feeder.py` 가 같은 코드로 끝나 컨테이너가 재시작된다 ([feeder.py:317-320](../../../tools/sim-stack/pi/feeder.py#L317), [compose.yaml:97](../../../tools/sim-stack/compose.yaml#L97)).
- 실제 DB 에 닿지 못하면 `app.users` 를 복사하지 못하고 경고만 낸다. iOS 로그인이 거절된다 ([simctl:74-75](../../../tools/sim-stack/simctl#L74)).
- `argosctl`: 시간 초과 `TIMEOUT`, 출력 초과 `OUTPUT_LIMIT`, SSH 실패(255) `SSH_FAILED`, 헬퍼 없음(126/127) `HELPER_UNAVAILABLE`. 모두 종료 코드 3 이고 재시도하지 않는다 ([argosctl:249-252](../../../tools/argosctl/argosctl#L249)). 프로세스 그룹 전체를 `SIGKILL` 로 정리한다 ([argosctl:75-81](../../../tools/argosctl/argosctl#L75)).

## 한계와 알려진 문제

- **`/v1/rear-radar` 는 현재 Pi 에서 503 만 낼 것으로 보인다.** 이 라우트는 `127.0.0.1:8768` 의 레이더 수신기 HTTP API 를 전달하는데([radar.py:13](../../../devices/pi-gps-api/argos_gps/radar.py#L13)), RASPI.md 와 `argos-pi/docs/REAR-RADAR.md` 는 그 서비스와 포트 8768 API 가 제거되었다고 적는다. 레이더 경고의 실제 경로는 Pi → 폰 UDP 이다. 실기기에서 응답을 확인하지는 않았다.
- **팀 스냅샷의 UWB 거리 출처가 현재 시스템에 없다.** `uwb.py` 는 `team.json` 의 `uwb_db` 가 가리키는 SQLite `uwb_range` 테이블을 읽는데([uwb.py:19-21](../../../devices/pi-gps-api/argos_gps/uwb.py#L19)), 그 테이블을 쓰던 Pi SQLite recorder 는 제거 대상으로 문서화되어 있다. 설정이 없거나 파일이 없으면 `unavailable` 을 돌려준다. Pi 의 실제 `team.json` 내용은 코드에서 확인하지 못함.
- `gps-api` 는 평문 HTTP 이다. 토큰이 없으면 loopback 에서만 뜨도록 막지만([\_\_main\_\_.py:19-20](../../../devices/pi-gps-api/argos_gps/__main__.py#L19)) 전송 암호화는 Tailscale/핫스팟에 의존한다.
- 표시등의 주행 규칙은 실제 주행으로 시험되지 않았다(README 진술). 테스트 8개는 `moving`/`Decider` 논리만 본다. `matter()` 와 `run()` 루프에는 자동 테스트가 없다.
- 표시등은 명령마다 Node 프로세스를 새로 띄우고 출력 문자열로 성공을 판정한다. matter.js shell 의 출력 형식이 바뀌면 확인에 실패한다. 한 주기는 3초 고정이 아니라 3초 + API 조회(최대 5초 × 2) + Matter 명령(최대 30초)이다.
- Mac 피드는 포트 8768 에서 평문 HTTP 이며 bearer 토큰이 LAN 에 평문으로 흐른다. Mac 의 LAN 주소가 펌웨어 헤더에 고정되어 주소가 바뀌면 재설치·재빌드가 필요하다.
- 환경값은 보드가 폴링할 때만 저장된다. 같은 판독값이 다음 폴링에 다시 실리면(센서 실패가 30초 이내로 이어질 때) 같은 값이 새 `received_at` 으로 또 들어간다. 저장 시각은 Mac 수신 시각이다([schema.sql:172](../../../server/postgres/sql/schema.sql#L172)).
- 펌웨어는 블로킹 호출이 많다. Wi-Fi 접속 명령은 최대 20초, TCP 접속 5초를 메인 루프에서 기다린다([esp.c:206](../../../devices/stm32-display/Core/Src/esp.c#L206), [esp.c:222](../../../devices/stm32-display/Core/Src/esp.c#L222)). TFT 는 폴링 방식 `HAL_SPI_Transmit` 이고 DMA 를 쓰지 않는다. DHT11 읽기는 인터럽트를 막지 않고 마이크로초 단위로 타이밍을 잰다.
- `esp.c` 의 링 버퍼 인덱스는 인터럽트와 메인 루프가 임계 구역 없이 공유한다(생산자 하나, 소비자 하나 구조). `+IPD` 길이는 `atoi` 결과를 검증 없이 쓴다([esp.c:122](../../../devices/stm32-display/Core/Src/esp.c#L122)).
- 펌웨어 README 는 TFT 픽셀을 눈으로 확인하지 않았다고 적는다. 펌웨어 자체의 단위 테스트는 호스트에서 `reverse_http.c` 만 대상으로 한다.
- sim-stack 은 `app.users` 를 복사하려고 실제 PostgreSQL 컨테이너를 읽고, 실제 OSRM 엔진을 공유한다. 완전한 무접촉 격리는 아니다. 판독값에 합성 표시가 없다.
- sim-stack 이 검증하지 않는 것: 실제 GPS 수신 품질, 실제 UWB/LoRa 무선, BLE 연결·재연결, SSH 터널, Tailscale, Caddy 와 API 2개 복제(시뮬레이션은 API 1개를 직접 노출), 라이더 2 의 Pi, `gps-api`, STM32 피드. 워크트리에는 `argos-pi` 가 없어 여기서는 빌드할 수 없다([compose.yaml:92](../../../tools/sim-stack/compose.yaml#L92)).
- `argos-sensor-sim` 은 반지름 260 m 원 궤적이라([model.py:109-110](../../../tools/sensor-sim/argos_sensor_sim/model.py#L109)) 맵 매칭 시험에 쓸 수 없고 broker 에 발행하지 않는다. 그 HTTP 어댑터는 `/v1/state` 를 제공하지만 실제 `gps-api` 는 그 라우트를 제거했다.
- `argosctl` 의 읽기 전용성은 런처가 아니라 Pi 의 C 헬퍼가 최종적으로 보장한다. 런처의 명령 허용 목록은 `schema.json` 에서 오고, `--remote-bin` 은 Pi 의 임의 절대 경로 실행 파일을 지정할 수 있다([argosctl:180](../../../tools/argosctl/argosctl#L180)).

## 문서와 다른 점

- `gps-api/README.md` 는 `/v1/rear-radar` 가 기존 로컬 레이더 수신기 스냅샷을 전달한다고 설명하지만, RASPI.md 는 그 수신기 서비스와 포트 8768 API 가 제거되었다고 적는다. 코드([radar.py:13](../../../devices/pi-gps-api/argos_gps/radar.py#L13))는 여전히 그 주소를 부른다.
- `gps-api/README.md` 는 "Mutations return 405" 라고 쓰지만 `POST /v1/team` 은 처리된다(같은 README 의 표에는 있다). 토큰 없이 띄우면 `POST` 는 항상 401 이다([server.py:54](../../../devices/pi-gps-api/argos_gps/server.py#L54)).
- `gps-api/README.md` 는 "It stores nothing" 이라고 하지만 `uwb.py` 는 SQLite 파일을 읽는다(쓰지는 않는다). `install.sh` 의 unit 설명은 "team sharing and sensor status" 로 남아 있다([install.sh:20](../../../devices/pi-gps-api/deploy/install.sh#L20)).
- AGENTS.md 와 STM32.md 는 STM32/ESP-01 배선을 GPIO.md 에서 보라고 하지만 GPIO.md 에는 Raspberry Pi 와 ESP32-C3(LD2451) 표만 있다. STM32 배선은 소스 주석에만 있다: ESP-01 USART6 PC6/PC7 38400([main.c:424](../../../devices/stm32-display/Core/Src/main.c#L424)), DHT11 PA15·CDS PA0([main.c:51](../../../devices/stm32-display/Core/Src/main.c#L51)), TFT SPI2 PB13/PB15/PB14·CS PB12·DC PB1·RESET PB2(`tft.h:4`).
- STM32.md 는 환경 행이 "약 5~10초마다" 도착했다고 적는다. 코드상 저장은 폴링마다 한 번이고 폴링 주기는 10000 ms(429 뒤 2000 ms)다.
- `mac-server/reverse-geocoding/README.md` 의 "19 Python/C host tests" 는 2026-10-11 기록이다. 현재 테스트 파일에는 `test_api.py` 16개, `test_firmware.py` 5개가 있다.
- `argos-sensor-sim/README.md` 는 HTTP 엔드포인트가 iOS 인터페이스와 맞는다고 하지만 `/v1/state` 는 실제 Pi API 에서 404 다.

## 예상 질문과 답변

**Q1. `gps-api` 는 지금 무엇을 하고 무엇을 하지 않는가?**
라우트는 `GET/POST /v1/team`, `GET /v1/team/position`, `GET /v1/rear-radar` 넷뿐이다([server.py:31-44](../../../devices/pi-gps-api/argos_gps/server.py#L31), [server.py:56](../../../devices/pi-gps-api/argos_gps/server.py#L56)). 저장, 경로 계산, 맵 매칭, 텔레메트리는 없고 그 경로들은 404 를 낸다([test_radar.py:53-57](../../../devices/pi-gps-api/tests/test_radar.py#L53)). 실제로 동작하는 기능은 두 Pi 사이의 단기 위치 공유다. 레이더 라우트는 전달 대상 서비스가 제거된 것으로 문서화되어 있어 503 을 낼 것으로 본다.

**Q2. 팀 공유에서 위치가 원치 않게 새는 것을 어떻게 막는가?**
세 겹이다. 공유는 15초 lease 라 갱신이 멈추면 꺼진다([team.py:20](../../../devices/pi-gps-api/argos_gps/team.py#L20)). 상대에게 주는 `/v1/team/position` 은 내가 공유 중일 때만 GPSD 를 읽고([team.py:60-61](../../../devices/pi-gps-api/argos_gps/team.py#L60)), 읽는 도중 꺼지면 좌표를 버린다([team.py:67-69](../../../devices/pi-gps-api/argos_gps/team.py#L67)). 이 라우트는 소유자 토큰이 아니라 별도 peer 토큰만 받고, 접근 로그를 남기지 않는다([server.py:14-15](../../../devices/pi-gps-api/argos_gps/server.py#L14)).

**Q3. 요청 순서가 뒤바뀌면 어떻게 되는가?**
세션별 최대 sequence 보다 큰 요청만 반영한다([team.py:51](../../../devices/pi-gps-api/argos_gps/team.py#L51)). 테스트가 sequence 2 의 "끄기" 뒤에 도착한 sequence 1 의 "켜기"가 무시됨을 확인한다([test_team.py:34-39](../../../devices/pi-gps-api/tests/test_team.py#L34)). 다만 표는 메모리에만 있어 프로세스가 재시작하면 초기화된다. 재시작 뒤에는 공유가 꺼진 상태이므로 안전한 쪽으로 실패한다.

**Q4. 표시등은 "주행 중"을 무엇으로 판단하는가?**
중앙 API 의 `/v1/gps/latest` 응답에서 `has_fix` 가 참이고, 나이가 0~15초이고, 속도가 5 km/h 이상일 때다([argos_light.py:24-25](../../../server/light/argos_light.py#L24), [argos_light.py:41-43](../../../server/light/argos_light.py#L41)). "둘 중 누구든 주행 중"인 상태가 10초 끊기지 않고 이어지면 켠다(라이더별이 아니라 합쳐서 판정한다, [argos_light.py:140](../../../server/light/argos_light.py#L140)). iOS 의 ride 세션 상태는 보지 않는다. 최신 점은 Pi 일 수도 폰일 수도 있다.

**Q5. 폴링 주기와 Matter 제어 방법은?**
`POLL_SECONDS = 3` 이고 주기 끝에 `time.sleep(3)` 을 한다([argos_light.py:28](../../../server/light/argos_light.py#L28), [argos_light.py:155](../../../server/light/argos_light.py#L155)). 제어는 matter.js 의 nodejs-shell 을 하위 프로세스로 띄워 `commands onoff on 1 1`(노드 1, 엔드포인트 1) 한 줄을 stdin 에 쓰고, stdout 에 `Command On 1/1/6/1 invoked` 가 나오면 성공으로 본다([argos_light.py:30-34](../../../server/light/argos_light.py#L30)). 명령은 상태가 바뀔 때만 보내고 실패하면 30초 간격으로 다시 보낸다.

**Q6. 사람이 손으로 켠 전구를 서비스가 끄지 않는다는 것은 어떻게 보장되는가?**
`off` 는 `self.on` 이 참일 때만 나오고, `self.on` 은 이 프로그램의 `on` 명령을 전구가 확인했을 때만 참이 된다([argos_light.py:64](../../../server/light/argos_light.py#L64), [argos_light.py:146-147](../../../server/light/argos_light.py#L146)). 전구의 실제 상태는 읽지 않는다. 그래서 반대 방향의 약점이 있다. 서비스가 켠 뒤 재시작되면 `self.on` 이 거짓으로 돌아가 그 전구를 끄지 않는다.

**Q7. STM32 는 데이터를 어떤 경로와 프로토콜로 받는가?**
STM32 → USART6(38400 baud) → ESP-01 AT 펌웨어 → Wi-Fi TCP → Mac 의 `argos-reverse-geocoding`(8768) 이다([main.c:424](../../../devices/stm32-display/Core/Src/main.c#L424), [esp.c:221](../../../devices/stm32-display/Core/Src/esp.c#L221)). 애플리케이션 프로토콜은 HTTP/1.1 keep-alive 의 `GET /v1/locations/latest?format=protobuf` 이고 본문은 proto2 `LocationResponse` 바이너리다([reverse_http.c:153-156](../../../server/reverse-geocoding/firmware/reverse_http.c#L153), [location.proto:82-87](../../../server/reverse-geocoding/proto/location.proto#L82)). 보드는 nanopb 로 디코드한다. NATS 나 DB 에는 접속하지 않는다.

**Q8. 왜 JSON 이 아니라 protobuf 인가? 같은 서비스가 JSON 도 주는데.**
보드 쪽 이유다. `location.options` 가 모든 문자열과 반복 필드에 상한을 주어 nanopb 구조체가 정적 배열이 되고 최대 인코딩 크기가 컴파일 시점에 정해진다([reverse_http.h:10](../../../server/reverse-geocoding/firmware/reverse_http.h#L10)). 파서는 `Content-Length` 가 그 크기를 넘으면 받기 전에 거절한다([reverse_http.c:41](../../../server/reverse-geocoding/firmware/reverse_http.c#L41)). JSON 은 사람이 curl 로 확인하는 용도로 같은 메시지를 `MessageToDict` 한 것이다([app.py:119-121](../../../server/reverse-geocoding/argos_reverse/app.py#L119)).

**Q9. 메인 루프 구조와 인터럽트 사용은?**
RTOS 없는 슈퍼루프다([main.c:187-235](../../../devices/stm32-display/Core/Src/main.c#L187)). 사용자 인터럽트는 USART2(PC 콘솔)와 USART6(ESP) 수신 둘이며 1바이트 단위 `HAL_UART_Receive_IT` 를 콜백에서 다시 건다([main.c:172-173](../../../devices/stm32-display/Core/Src/main.c#L172), [main.c:899-926](../../../devices/stm32-display/Core/Src/main.c#L899)). 인터럽트는 버퍼에 넣기만 하고 AT 응답 해석, HTTP 파싱, 화면 그리기는 전부 메인 루프에서 한다. 시간 관리는 SysTick 기반 `HAL_GetTick` 차이 비교다. 블로킹 구간(Wi-Fi 접속 등)이 있어 그동안 화면 갱신과 센서 읽기가 멈춘다.

**Q10. 온습도·조도는 어떻게 `app.environment` 에 들어가는가? NATS 를 거치는가?**
거치지 않는다. 보드가 5초마다 읽은 최신 값을 다음 위치 요청의 쿼리(`t10`, `rh`, `light`)에 붙이고([main.c:57](../../../devices/stm32-display/Core/Src/main.c#L57), [reverse_http.c:146-148](../../../server/reverse-geocoding/firmware/reverse_http.c#L146)), Mac 피드가 범위를 검증한 뒤([app.py:23](../../../server/reverse-geocoding/argos_reverse/app.py#L23)) `psycopg` 로 직접 INSERT 한다([clients.py:105-109](../../../server/reverse-geocoding/argos_reverse/clients.py#L105)). `device` 는 `'stm32'` 고정이고 시각은 DB 의 `clock_timestamp()` 기본값이다. `app.telemetry` 와 무관하다.

**Q11. INSERT 전용 role 은 무엇이 보장하는가?**
`install.py` 가 `argos_environment_writer` 를 `NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS` 로 만들고 `CONNECT`, 스키마 `USAGE`, `app.environment` 의 `INSERT` 만 부여한다([install.py:45-51](../../../server/reverse-geocoding/tools/install.py#L45)). `schema.sql` 도 같은 두 권한만 준다([schema.sql:202-204](../../../server/postgres/sql/schema.sql#L202)). 따라서 이 서비스가 탈취되어도 그 자격 증명으로는 GPS 나 사용자 테이블을 읽거나 환경 행을 고치고 지울 수 없다. 테이블의 CHECK 제약이 값 범위를 한 번 더 막는다([schema.sql:174-176](../../../server/postgres/sql/schema.sql#L174)). 실제 DB 에 부여된 권한을 조회해 확인하지는 않았다.

**Q12. 역지오코딩은 로컬인가 외부 API 인가?**
외부 API 다. NAVER Cloud Maps 의 `https://maps.apigw.ntruss.com/map-reversegeocode/v2/gc` 를 유효 fix 마다 호출한다([clients.py:56](../../../server/reverse-geocoding/argos_reverse/clients.py#L56), [clients.py:77-83](../../../server/reverse-geocoding/argos_reverse/clients.py#L77)). 결과는 응답에만 쓰고 DB·디스크·로그에 남기지 않으며 응답은 `no-store` 다. 주소 우선순위는 도로명 → 지번 → 행정구역 → 법정구역이다([model.py:165-171](../../../server/reverse-geocoding/argos_reverse/model.py#L165)). NAVER 가 실패해도 GPS 는 그대로 표시된다.

**Q13. sim-stack 은 실제 Pi 바이너리를 어떻게 합성 입력으로 돌리는가?**
`argos-pi/src` 를 컨테이너에서 그대로 빌드하고([Dockerfile:14-18](../../../tools/sim-stack/pi/Dockerfile#L14)), 바이너리가 여는 네 입력을 환경 변수로 가짜에 연결한다. GPSD 는 컨테이너 loopback 의 TCP 2947, UWB 와 LoRa 는 pseudo-terminal 에 건 심볼릭 링크([feeder.py:292-300](../../../tools/sim-stack/pi/feeder.py#L292)), 레이더는 사설 D-Bus 의 가짜 `org.bluez` 다([compose.yaml:103-110](../../../tools/sim-stack/compose.yaml#L103)). 가짜 UWB/LoRa 는 시작 점검용 AT 명령에도 응답한다([feeder.py:167-172](../../../tools/sim-stack/pi/feeder.py#L167), [feeder.py:208-211](../../../tools/sim-stack/pi/feeder.py#L208)). 바이너리 코드는 한 줄도 바뀌지 않는다.

**Q14. 시뮬레이션 데이터가 실제 DB 로 들어가지 않는다는 근거는?**
시뮬레이션 Pi 의 `NATS_URL` 은 compose 내부의 `nats` 서비스이고 자격 증명은 `~/.config/argos/sim/` 에 새로 만든 것이다([compose.yaml:98-102](../../../tools/sim-stack/compose.yaml#L98), [simctl:54-57](../../../tools/sim-stack/simctl#L54)). ingest 와 API 의 `PGHOST` 는 compose 내부의 `postgres` 이고 볼륨도 별도다([compose.yaml:41](../../../tools/sim-stack/compose.yaml#L41), [compose.yaml:125-127](../../../tools/sim-stack/compose.yaml#L125)). 호스트에 여는 포트는 24222, 25432, 28767 로 실제(4222, 5432, 8767)와 겹치지 않고 기본은 127.0.0.1 바인드다. 실제 쪽과 닿는 지점은 `app.users` 읽기와 OSRM 조회 두 가지다.

**Q15. 이 도구들로 검증되는 것과 되지 않는 것은?**
sim-stack 으로는 Pi 바이너리의 수집·큐·발행, broker 스트림 설정, ingest 저장, 맵 매칭, API 가 한 흐름으로 도는지와 `gps-loss` 등 여섯 시나리오에서의 동작을 볼 수 있다([feeder.py:38](../../../tools/sim-stack/pi/feeder.py#L38)). `argos-sensor-sim` 으로는 iOS 가 phone feed 와 Pi HTTP 계약을 올바르게 해석하는지 본다. 검증되지 않는 것은 실제 무선·GPS 품질, BLE 재연결, SSH 터널과 Tailscale, Caddy 부하 분산, 라이더 2, `gps-api`, STM32 피드, 표시등이다. 이 문서 작성 중 시뮬레이션을 실행하지는 않았다.

**Q16. 도구가 둘인 이유는? `argos-sensor-sim` 과 sim-stack 은 겹치지 않는가?**
대상이 다르다. sim-stack 은 Mac 파이프라인 전체를 실제 바이너리로 구동하고 도로 위 경로(OSRM 으로 만든 6.8 km 폐곡선, [route.json](../../../tools/sim-stack/pi/route.json))를 쓴다. `argos-sensor-sim` 은 Docker 없이 표준 라이브러리만으로 돌고, SHA-256 기반 잡음으로 시드·epoch 가 같으면 같은 출력을 내며([model.py:92-94](../../../tools/sensor-sim/argos_sensor_sim/model.py#L92)), 모든 판독값에 `synthetic: true` 를 붙인다. broker 발행 기능은 제거되어 파이프라인 시험에는 쓰지 않는다.

**Q17. `argosctl` 이 읽기 전용이라는 것을 코드로 어떻게 보장하는가?**
런처 수준에서는 네 가지다. 첫째, 명령은 `schema.json` 에 있는 것(`status`, `doctor`, `sensors list`, `sensors latest`, `logs`, `schema`)과 enum 인자만 통과한다([argosctl:192-211](../../../tools/argosctl/argosctl#L192)). 둘째, 원격 실행은 헬퍼 한 번이며 인자는 인용되고 호스트 이름은 정규식으로 제한된다([argosctl:96](../../../tools/argosctl/argosctl#L96), [argosctl:143](../../../tools/argosctl/argosctl#L143)). 셋째, SSH 는 stdin 이 `/dev/null` 이고 포워딩·프록시·로컬 명령이 꺼져 있다. 넷째, 업로드·빌드·서비스 제어 코드가 없고 재시도도 없다. 다만 실제로 Pi 에서 무엇을 하는지는 C 헬퍼(`argos-pi/cli`)의 몫이며, `--remote-bin` 으로 다른 실행 파일을 지정할 수 있다는 점은 한계다.

**Q18. 이 네 부분 중 가장 약한 곳은 어디인가?**
세 가지를 꼽는다. `gps-api` 의 레이더 라우트와 UWB 읽기는 제거된 서비스에 의존하는 잔재로 보인다. 표시등과 STM32 표시는 실제 주행 데이터로 끝까지 시험되지 않았다. STM32 펌웨어는 블로킹 슈퍼루프라 Wi-Fi 가 불안정하면 화면과 센서 갱신이 수 초에서 20초까지 멈춘다([esp.c:206](../../../devices/stm32-display/Core/Src/esp.c#L206)). 세 부분 모두 핵심 경로(GPS 저장과 레이더 경고)에는 영향을 주지 않도록 읽기만 하는 소비자로 떨어져 있다.

## 30초 답변

핵심 파이프라인 옆에 읽기만 하는 소비자 셋과 시험 도구 셋이 있다. Pi 의 `gps-api` 는 저장 없이 15초 lease 기반 팀 위치 공유만 하고, Mac 의 표시등 서비스는 API 를 3초마다 읽어 5 km/h 이상이 10초 이어지면 Matter 전구를 켠다. STM32 는 ESP-01 로 Mac 피드를 10초마다 HTTP 폴링해 nanopb 로 디코드하고, 그 요청에 온습도·조도를 실어 보내면 Mac 이 INSERT 전용 role 로 `app.environment` 에 넣는다. 주소는 NAVER 외부 API 에서 매번 받아 저장하지 않는다. 하드웨어가 없을 때는 `sim-stack` 이 수정하지 않은 Pi 바이너리를 가짜 GPSD·시리얼·BlueZ 로 구동해 별도 broker·DB·포트에서 전체 흐름을 돌리고, `argosctl` 은 SSH 한 번으로 Pi 상태를 읽기만 한다.
