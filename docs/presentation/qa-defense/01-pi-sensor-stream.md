# 01. Pi 센서 스트림 (argos-pi)

분석 기준: 별도 저장소 `argos-pi` 의 `main` 작업 트리(최신 커밋 `32f0bdf`), 2026-10-12.
이 문서의 모든 줄 번호는 그 시점의 파일을 직접 읽어 확인한 것이다. Pi 실기기에는 접속하지 않았다.

## 한 줄 요약

각 Raspberry Pi 에서 C 프로그램 `argos-sensor-stream` 하나가 센서마다 스레드 하나씩으로 GPS·UWB·LoRa·후방 레이더를 읽고, GPS 만 protobuf 로 Mac 의 NATS JetStream 에 ack 를 받을 때까지 발행하며, 모든 센서의 최신값은 라이더 휴대폰에 UDP JSON 으로 직접 보낸다. 디스크에는 아무것도 저장하지 않는다.

## 역할과 경계

**하는 일**

- GPSD 에서 약 1초마다 GPS 한 점을 읽어 `argos.GpsBatch` protobuf 로 인코딩하고 `argos.rider<N>.gps.batch` 에 동기 발행한다 ([sensor_stream.c:247](../../../devices/pi/src/sensor_stream.c#L247), [sensor_stream.c:574](../../../devices/pi/src/sensor_stream.c#L574)).
- ack 를 받지 못한 GPS 메시지를 RAM 큐에 보관하고 재시도한다 ([sensor_stream.c:116](../../../devices/pi/src/sensor_stream.c#L116)).
- USB UWB 모듈의 거리, REYAX LoRa 로 교환한 상대 라이더 위치, BLE 후방 레이더 프레임을 읽는다.
- 모든 센서의 최신값을 `ARGOS_PHONE_UDP` 로 지정한 휴대폰에 UDP 데이터그램으로 보낸다 ([sensor_stream.c:160](../../../devices/pi/src/sensor_stream.c#L160)).
- 1초마다 상태 스냅샷 JSON 을 tmpfs 에 덮어쓴다 ([sensor_stream.c:428](../../../devices/pi/src/sensor_stream.c#L428)).

**하지 않는 일**

- 저장, 맵 매칭, 경로 계산, HTTP 서버. 바이너리는 SQLite 를 링크하지 않는다 ([src/Makefile:30](../../../devices/pi/src/Makefile#L30)).
- UWB·레이더·LoRa 를 Mac 으로 보내지 않는다. 상태 스냅샷에 `phone_only` 로 명시한다 ([sensor_stream.c:446](../../../devices/pi/src/sensor_stream.c#L446)).
- GPS UART 를 직접 열지 않는다. GPSD(`127.0.0.1:2947`)의 클라이언트일 뿐이다 ([gpsd_reader.c:219](../../../devices/pi/src/gpsd_reader.c#L219)).
- UDP 소켓으로 아무것도 받지 않는다. 휴대폰으로 가는 단방향이다.

**앞뒤 컴포넌트**

| 방향 | 상대 | 연결 |
| --- | --- | --- |
| 입력 | `argos-gpsd.service` (gpsd) | libgps, TCP `127.0.0.1:2947`. 유닛이 `Requires=` 로 묶는다 ([argos-jetstream.service:3](../../../devices/pi/config/systemd/argos-jetstream.service#L3)) |
| 입력 | EBYTE UWB (USB 시리얼) | 921600 baud ([uwb_sensor.c:114](../../../devices/pi/src/uwb_sensor.c#L114)) |
| 입출력 | REYAX LoRa (UART) | 115200 baud AT 명령 ([lora_link.c:182](../../../devices/pi/src/lora_link.c#L182)) |
| 입력 | LD2451 → ESP32-C3 → BLE | BlueZ D-Bus, Nordic UART 알림 ([radar_receiver.c:19](../../../devices/pi/src/radar_receiver.c#L19)) |
| 출력 | Mac `argos-jetstream-broker` | `NATS_URL`, 예시 값 `nats://127.0.0.1:14222` (Mac 이 SSH 로 넘겨 주는 루프백 포트) ([jetstream.env.example:4](../../../devices/pi/config/jetstream.env.example#L4)) |
| 출력 | 라이더 휴대폰 (iOS 앱) | UDP, Tailscale IPv4 |
| 출력 | `argosctl`, `argos-watchdog` | `/run/user/<uid>/argos-stream/status.json` ([argos-jetstream.service:12](../../../devices/pi/config/systemd/argos-jetstream.service#L12)) |

## 파일 지도

| 파일 | 줄 수 | 책임 |
| --- | --- | --- |
| `src/sensor_stream.c` | 636 | `main()`, 스레드 5개, RAM 큐, 발행 루프, 휴대폰 데이터그램, 상태 스냅샷 |
| `src/gps_bus.c` / `.h` | 49 / 11 | `ARGOS_RIDER_ID` 해석, NATS 연결과 JetStream 컨텍스트 생성 |
| `src/gpsd_reader.c` / `.h` | 275 / 45 | libgps 클라이언트. TPV/SKY 를 1초간 모아 한 점으로 만들고 3초 지난 값은 버린다 |
| `src/gps_data.h` | 50 | `gps_data_point`: 값마다 `*_valid` 표시를 가진 유일한 측정 구조체 |
| `src/gps_protobuf.c` / `.h` | 141 / 51 | 범위 검증 후 nanopb 인코딩/디코딩 |
| `src/gps_session.c` / `.h` | 48 / 16 | `getrandom` 으로 UUID v4 생성 (실행마다 새 세션) |
| `src/proto/gps.proto`, `gps.options` | 36 / 2 | `GpsBatch` 스키마. `points` 최대 60, `session_id` 최대 36 |
| `src/uwb_sensor.c` / `.h` | 247 / 38 | UWB 시리얼 열기·잠금, 줄 읽기, 거리 줄 파싱, AT 명령 |
| `src/lora_link.c` / `.h` | 321 / 40 | REYAX 모듈 설정 강제, 키 적재, 슬롯 송신, ACK, 상태 JSON |
| `src/lora_protocol.c` / `.h` | 137 / 29 | LoRa 패킷 인코딩·디코딩, 재전송/신선도 규칙 (순수 함수) |
| `src/radar_receiver.c` / `.h` | 434 / 18 | BlueZ 상태 기계(GLib 메인 루프), 스레드 안전 스냅샷 |
| `src/radar_protocol.c` / `.h` | 105 / 31 | 레이더 줄 디코더와 경고 등급 (순수 함수) |
| `src/find_module.c`, `find_module_main.c` | 315 / 35 | `find-modules`: GPS/UWB/LoRa 포트 읽기 전용 조사. 스트림 바이너리에 포함되지 않는다 |
| `src/uwb_main.c` | 305 | `uwb-sensor`: 벤치용 UWB 조회/설정 도구. 스트림 바이너리에 포함되지 않는다 |
| `src/tests/*.c` | 1278 | 단위 테스트 8개 (아래 "예상 질문" 참조) |
| `src/generated/`, `src/third_party/` | — | nanopb 생성물, nanopb·cJSON 벤더 코드. 분석하지 않았다 |
| `config/systemd/` | 4개 유닛 | `argos-gpsd`, `argos-jetstream`, `argos-watchdog` 서비스와 타이머 |
| `cli/` (`argosctl`) | 1034 | 상태 스냅샷·systemctl·journalctl 을 JSON 으로 모으는 읽기 전용 도구 (역할만 확인) |
| `watchdog/` | 258 | 1분마다 `argosctl status` 를 읽어 서비스 재시작 또는 USB 전원 순환 (역할만 확인) |

## 핵심 흐름

GPS 한 점이 gpsd 에서 읽혀 ack 를 받을 때까지.

1. **시작 검사.** `main()` 이 환경 변수를 검사하고(누락 시 exit 2), UWB 포트를 열어 AT 모드 응답을 확인하고, LoRa 모듈을 설정한다. 실패하면 exit 1 ([sensor_stream.c:507](../../../devices/pi/src/sensor_stream.c#L507), [sensor_stream.c:536](../../../devices/pi/src/sensor_stream.c#L536)).
2. **세션 생성.** UUID v4 에서 하이픈을 뺀 32자를 세션으로, `r<N>-<session>` 을 protobuf 의 `session_id` 로 쓴다 ([sensor_stream.c:521](../../../devices/pi/src/sensor_stream.c#L521)).
3. **스레드 시작.** `read_gps`, `read_uwb`, `read_lora`, `push_phone_feed`, 그리고 `RADAR_ADDRESS` 가 있을 때만 `read_radar` ([sensor_stream.c:553](../../../devices/pi/src/sensor_stream.c#L553)).
4. **GPSD 읽기.** `read_gpsd()` 가 1초 마감 안에서 최대 100 ms 씩 기다리며 보고서를 읽는다. `MODE_SET` 보고서는 위치로, `SATELLITE_SET`/`DOP_SET` 은 따로 수신 시각과 함께 기억한다 ([gpsd_reader.c:214](../../../devices/pi/src/gpsd_reader.c#L214), [gpsd_reader.c:152](../../../devices/pi/src/gpsd_reader.c#L152)).
5. **신선도 검사.** 반환 직전 위치가 3초 이상 지났거나 연결이 없으면 모든 `*_valid` 가 false 인 점을 돌려준다. 실패가 아니라 "no-fix 점"이다 ([gpsd_reader.c:263](../../../devices/pi/src/gpsd_reader.c#L263)).
6. **시퀀스 부여.** `read_gps` 가 실행 내 순번 `seq` 를 1 올리고 메시지 ID `r<N>:<session>:gps:<seq>` 를 만든다 ([sensor_stream.c:262](../../../devices/pi/src/sensor_stream.c#L262), [sensor_stream.c:205](../../../devices/pi/src/sensor_stream.c#L205)).
7. **protobuf 인코딩.** 점 하나짜리 `GpsBatch` 를 검증·인코딩하고 필드 5(varint)에 `seq` 를 덧붙인다 ([sensor_stream.c:183](../../../devices/pi/src/sensor_stream.c#L183), [gps_protobuf.c:74](../../../devices/pi/src/gps_protobuf.c#L74)).
8. **큐에 넣기.** `enqueue()` 가 뮤텍스를 잡고 원형 큐 꼬리에 넣는다. 가득 차면 새 메시지를 버린다 ([sensor_stream.c:116](../../../devices/pi/src/sensor_stream.c#L116)).
9. **휴대폰 전송과 공유 상태.** 같은 점의 JSON 을 `push(s, "gps", j)` 로 보내고 `s->gps`, `s->gps_point`, `s->gps_mono` 를 갱신한다. LoRa 스레드가 이 점을 읽어 간다 ([sensor_stream.c:271](../../../devices/pi/src/sensor_stream.c#L271)).
10. **발행.** 메인 루프가 큐 머리를 복사해 `js_Publish()` 를 호출한다. 옵션은 `ExpectStream=ARGOS_RIDER<N>_GPS`, `MsgId`, `MaxWait=2000` ms ([sensor_stream.c:590](../../../devices/pi/src/sensor_stream.c#L590)).
11. **ack.** `NATS_OK` 면 머리를 큐에서 빼고 `acknowledged`, `last_ack_ms` 를 갱신한다. 아니면 그대로 두고 1초 쉰 뒤 같은 머리를 다시 보낸다 ([sensor_stream.c:601](../../../devices/pi/src/sensor_stream.c#L601)).
12. **상태 기록.** 1초마다 `write_status()` 가 `.tmp` 에 쓰고 `rename` 한다 ([sensor_stream.c:617](../../../devices/pi/src/sensor_stream.c#L617), [sensor_stream.c:462](../../../devices/pi/src/sensor_stream.c#L462)).

**스레드 구조 요약**

| 스레드 | 블로킹 방식 | 주기/타임아웃 | 근거 |
| --- | --- | --- | --- |
| 메인 | `js_Publish` 동기 호출, 유휴 시 20 ms sleep | 재접속 시도 2000 ms, 실패 후 1000 ms 대기 | [sensor_stream.c:576](../../../devices/pi/src/sensor_stream.c#L576) |
| `read_gps` | `gps_waiting` / `poll` | 호출당 1초, 재접속 2초 | [gpsd_reader.c:211](../../../devices/pi/src/gpsd_reader.c#L211) |
| `read_uwb` | `poll` 후 1바이트 `read` | 줄 읽기 200 ms | [sensor_stream.c:326](../../../devices/pi/src/sensor_stream.c#L326) |
| `read_lora` | `poll` 50 ms, AT 응답 대기 최대 3000 ms | 상태 JSON 갱신 250 ms | [sensor_stream.c:365](../../../devices/pi/src/sensor_stream.c#L365), [lora_link.c:107](../../../devices/pi/src/lora_link.c#L107) |
| `read_radar` | 전용 `GMainContext` 의 GLib 메인 루프 | `tick` 2초, 종료 확인 200 ms | [radar_receiver.c:336](../../../devices/pi/src/radar_receiver.c#L336) |
| `push_phone_feed` | sleep | 500 ms (레이더 매 틱, LoRa 짝수 틱) | [sensor_stream.c:415](../../../devices/pi/src/sensor_stream.c#L415) |

공유 상태는 `stream_state` 하나이고 `pthread_mutex_t mutex` 로 보호한다. 휴대폰 카운터는 `atomic_uint_fast64_t`, 종료 신호는 `atomic_bool stopping` 이다 ([sensor_stream.c:56](../../../devices/pi/src/sensor_stream.c#L56)). 레이더는 자체 `GMutex` 를 가진 별도 `shared` 구조체를 쓴다 ([radar_receiver.c:23](../../../devices/pi/src/radar_receiver.c#L23)).

## 핵심 코드

### 1. RAM 큐: 가득 차면 새것을 버린다

```c
static int enqueue(stream_state *s, const char *id, char *bytes, size_t length) {
    if (!bytes)
        return -1;
    pthread_mutex_lock(&s->mutex);
    if (s->count == QUEUE_CAP || length > QUEUE_BYTES - s->bytes) {
        s->dropped++;
        if (s->dropped == 1 || s->dropped % 60 == 0)
            fprintf(stderr, "RAM publish queue full; dropped=%llu\n",
                    (unsigned long long)s->dropped);
        pthread_mutex_unlock(&s->mutex);
        free(bytes);
        return -1;
    }
    message *m = &s->queue[(s->head + s->count) % QUEUE_CAP];
    *m = (message){.bytes = bytes, .length = length};
    snprintf(m->id, sizeof m->id, "%s", id);
    s->count++;
    s->bytes += length;
    pthread_mutex_unlock(&s->mutex);
    return 0;
}
```

[sensor_stream.c:116](../../../devices/pi/src/sensor_stream.c#L116). 한도는 2048건 또는 4 MiB ([sensor_stream.c:49](../../../devices/pi/src/sensor_stream.c#L49)). 넘치면 이미 대기 중인 메시지는 그대로 두고 **새로 온 것**을 버리며 `dropped` 를 올린다. 로그는 첫 번째와 60번째마다만 남긴다. 생산자는 꼬리에만 쓰므로 발행 중인 머리를 덮어쓰지 않는다.

### 2. 발행 루프: ack 뒤에만 큐에서 뺀다

```c
        if (connected && m.bytes) {
            jsPubOptions options;
            jsPubOptions_Init(&options);
            options.ExpectStream = stream;
            options.MsgId = m.id;
            options.MaxWait = 2000;
            jsPubAck *ack = NULL;
            jsErrCode error = 0;
            natsStatus result =
                js_Publish(&ack, bus.js, subject, m.bytes, (int)m.length, &options, &error);
            jsPubAck_Destroy(ack);
            if (result == NATS_OK) {
                pthread_mutex_lock(&s.mutex);
                s.head = (s.head + 1) % QUEUE_CAP;
                s.count--;
                s.bytes -= m.length;
                s.acknowledged++;
                s.last_ack_ms = milliseconds();
                pthread_mutex_unlock(&s.mutex);
                free(m.bytes);
            } else {
                fprintf(stderr, "JetStream retry status=%s code=%d; retained in RAM\n",
                        natsStatus_GetText(result), error);
                pause_ms(1000);
            }
```

[sensor_stream.c:590](../../../devices/pi/src/sensor_stream.c#L590). 한 번에 한 건만, 머리부터 보낸다. 실패한 메시지는 같은 바이트와 같은 `MsgId` 로 다시 간다. `ExpectStream` 은 subject 가 다른 스트림에 잡히는 설정 실수를 브로커가 거절하게 한다.

### 3. protobuf 에 순번 덧붙이기

```c
static char *raw_payload(const stream_state *s, const gps_data_point *p, uint64_t seq,
                         size_t *length) {
    uint8_t *bytes = malloc(GPS_PROTOBUF_MAX_SIZE + 16);
    if (!bytes)
        return NULL;
    if (encode_gps_protobuf(s->identity, s->rider, p, 1, bytes, GPS_PROTOBUF_MAX_SIZE, length)) {
        free(bytes);
        return NULL;
    }
    /* This optional legacy field now carries the session's source sequence. */
    pb_ostream_t extra = pb_ostream_from_buffer(bytes + *length, 16);
    if (!pb_encode_tag(&extra, PB_WT_VARINT, 5) || !pb_encode_varint(&extra, seq)) {
        free(bytes);
        return NULL;
    }
    *length += extra.bytes_written;
    return (char *)bytes;
}
```

[sensor_stream.c:183](../../../devices/pi/src/sensor_stream.c#L183). `user_id` 자리에 rider 번호를 넣고 점은 항상 1개다. Pi 쪽 `gps.proto` 에는 필드 5가 없어서 ([gps.proto:32](../../../devices/pi/src/proto/gps.proto#L32)) 인코딩된 바이트 뒤에 태그 5 varint 를 손으로 붙인다. no-fix 점도 순번이 달라 바이트가 서로 다르다는 것을 테스트가 확인한다 ([test_sensor_stream.c:119](../../../devices/pi/src/tests/test_sensor_stream.c#L119)).

### 4. 휴대폰 목적지는 Tailscale 대역만

```c
    if (sscanf(target, "%31[0-9.]:%5u%n", host, &port, &used) != 2 || target[used] || !port ||
        port > 65535 || inet_pton(AF_INET, host, &s->push_to.sin_addr) != 1)
        return -1;
    uint32_t address = ntohl(s->push_to.sin_addr.s_addr);
    if ((address >> 22) != (0x64400000u >> 22) && (address >> 24) != 127)
        return -1;
    s->push_to.sin_family = AF_INET;
    s->push_to.sin_port = htons((uint16_t)port);
    s->push_fd = socket(AF_INET, SOCK_DGRAM | SOCK_CLOEXEC, 0);
```

[sensor_stream.c:147](../../../devices/pi/src/sensor_stream.c#L147). `0x64400000` 은 `100.64.0.0` 이고 상위 10비트를 비교하므로 `100.64.0.0/10` 만 통과한다. 루프백은 테스트용이다. 숫자 IPv4 만 받으므로 호스트 이름은 거절된다. 이 검사가 실패하면 `main()` 이 exit 2 한다 ([sensor_stream.c:485](../../../devices/pi/src/sensor_stream.c#L485)).

### 5. 데이터그램 한 건

```c
    cJSON *j = cJSON_CreateObject();
    cJSON_AddNumberToObject(j, "v", 1);
    cJSON_AddStringToObject(j, "kind", kind);
    cJSON_AddStringToObject(j, "device", s->host);
    cJSON_AddNumberToObject(j, "rider_id", s->rider);
    cJSON_AddStringToObject(j, "session", s->session);
    cJSON_AddNumberToObject(j, "seq", (double)(atomic_fetch_add(&s->push_seq, 1) + 1));
    cJSON_AddNumberToObject(j, "sent_at_ms", (double)milliseconds());
    cJSON_AddItemToObject(j, "body", cJSON_Duplicate(body, 1));
    char *bytes = cJSON_PrintUnformatted(j);
    cJSON_Delete(j);
    size_t length = bytes ? strlen(bytes) : 0;
    if (length &&
        sendto(s->push_fd, bytes, length, MSG_DONTWAIT | MSG_NOSIGNAL,
               (const struct sockaddr *)&s->push_to, sizeof s->push_to) == (ssize_t)length)
        atomic_fetch_add(&s->push_sent, 1);
    else
        atomic_fetch_add(&s->push_failed, 1);
```

[sensor_stream.c:163](../../../devices/pi/src/sensor_stream.c#L163). 봉투는 `v, kind, device, rider_id, session, seq, sent_at_ms, body` 8개 필드다. `seq` 는 종류 구분 없이 한 세션 안에서 증가한다. `MSG_DONTWAIT` 라 센서 스레드를 막지 않고, 실패해도 재전송하지 않는다.

### 6. LoRa 송신 슬롯

```c
int64_t lora_slot_wait(unsigned rider, int64_t now) {
    int64_t wait = 5000 - ((now - (rider - 1) * 2500) % 5000);
    return wait < 2500 ? wait + 5000 : wait;
}
```

[lora_protocol.c:129](../../../devices/pi/src/lora_protocol.c#L129). 라이더 1은 벽시계 5초 경계마다, 라이더 2는 2.5초 뒤에 보낸다. 반이중 무선이 서로 겹치지 않게 하는 시분할이며 두 Pi 의 시계가 맞아 있다는 전제에 의존한다.

## 설계 결정과 근거

| 결정 | 버린 대안 | 이유 | 근거 코드 |
| --- | --- | --- | --- |
| 센서 4종을 한 프로세스, 스레드별로 | 센서마다 서비스 (`argos-lora.service`, `argos-rear-radar.service`) | 최신값을 메모리로 공유해 컴포넌트 사이 HTTP·상태 파일 폴링이 없고 GPSD 클라이언트가 하나만 돈다 ([STREAM.md:58](../../../devices/pi/docs/STREAM.en.md#L60)) | [sensor_stream.c:352](../../../devices/pi/src/sensor_stream.c#L352), 유닛의 `Conflicts=` [argos-jetstream.service:7](../../../devices/pi/config/systemd/argos-jetstream.service#L7) |
| 디스크 없이 RAM 큐만 | Pi 의 SQLite 기록기 + 전달기 | GPS 이력은 Mac PostgreSQL 이 보관한다. 문서는 "직접 스트림의 PostgreSQL 전달을 확인한 뒤 제거"라고만 적는다 ([STREAM.md:122](../../../devices/pi/docs/STREAM.en.md#L124)). 그 밖의 동기(SD 수명 등)는 코드와 문서에서 확인하지 못함 | [sensor_stream.c:49](../../../devices/pi/src/sensor_stream.c#L49) |
| 동기 발행, 머리 한 건씩 | 비동기 발행과 ack 콜백 | 순서 유지와 "ack 전에는 빼지 않는다"가 코드 몇 줄로 보장된다. 커밋 `32f0bdf` 가 쓰지 않던 비동기 설정을 제거했다 | [sensor_stream.c:598](../../../devices/pi/src/sensor_stream.c#L598) |
| 넘치면 새 메시지를 버림 | 오래된 것부터 덮어쓰기 | 발행자가 잡고 있는 머리를 생산자가 건드리지 않게 한다 (주석 [sensor_stream.c:114](../../../devices/pi/src/sensor_stream.c#L114)) | [sensor_stream.c:120](../../../devices/pi/src/sensor_stream.c#L120) |
| `MsgId` 로 브로커 중복 제거 | 수신 측 해시 중복 제거 | 재전송이 같은 ID 를 쓰면 브로커의 중복 창이 걸러 준다 | [sensor_stream.c:594](../../../devices/pi/src/sensor_stream.c#L594) |
| 실행마다 새 세션 UUID | 순번을 디스크에 저장 | 재시작 뒤 순번이 1부터 다시 시작해도 ID 가 겹치지 않는다 | [sensor_stream.c:522](../../../devices/pi/src/sensor_stream.c#L522) |
| GPS 는 protobuf(nanopb) | JSON | 힙 할당 없는 고정 크기 구조체, `optional` 로 "값 없음"을 0 과 구별 ([gps.proto:21](../../../devices/pi/src/proto/gps.proto#L21)) | [gps_protobuf.c:83](../../../devices/pi/src/gps_protobuf.c#L83) |
| 휴대폰에는 Pi 가 직접 UDP | Mac 을 거쳐 전달 | 상위 지침은 "후방 레이더 경고가 이 경로에 의존하므로 Pi 에 둔다"고 적는다 (워크트리 `AGENTS.md`). 유실은 다음 데이터그램이 대신한다 (주석 [sensor_stream.c:158](../../../devices/pi/src/sensor_stream.c#L158)). 지연 측정값은 없다 | [sensor_stream.c:176](../../../devices/pi/src/sensor_stream.c#L176) |
| UWB·LoRa 는 fail-fast, 레이더·GPS 는 계속 | 모든 오류를 프로세스 안에서 복구 | 재초기화가 필요한 모듈은 종료하고 systemd 가 5초 뒤 재시작한다 | [sensor_stream.c:84](../../../devices/pi/src/sensor_stream.c#L84), [argos-jetstream.service:22](../../../devices/pi/config/systemd/argos-jetstream.service#L22) |
| 레이더는 주소 고정 | 광고 이름으로 찾기 | 다른 장치가 같은 이름을 광고해도 붙지 않는다 | [radar_receiver.c:139](../../../devices/pi/src/radar_receiver.c#L139) |
| Pi 런타임은 C | Python | `argos-pi/AGENTS.md` 가 규칙으로 정한다: Pi 에 배포하는 새 런타임 코드는 C, 스트리밍 경로에 Python 의존성 금지. 선택 이유 자체는 문서에 없다(확인하지 못함) | [src/Makefile:15](../../../devices/pi/src/Makefile#L15) (`-std=c11 -Wall -Wextra -Werror`) |

## 실패 시 동작

| 상황 | 동작 | 근거 |
| --- | --- | --- |
| 브로커에 연결 못 함 (시작 시) | 프로세스는 계속 돈다. 2초마다 `gps_bus_connect` 재시도, 그동안 GPS 는 큐에 쌓인다 | [sensor_stream.c:578](../../../devices/pi/src/sensor_stream.c#L578) |
| 연결 뒤 네트워크 끊김 | nats.c 가 무제한 재접속(`MaxReconnect -1`). 재접속 버퍼는 0 이라 라이브러리 안에 쌓이지 않고, 상태가 `CONNECTED` 가 아니면 발행을 시도하지 않는다 | [gps_bus.c:35](../../../devices/pi/src/gps_bus.c#L35), [sensor_stream.c:583](../../../devices/pi/src/sensor_stream.c#L583) |
| 발행했지만 ack 가 안 옴 | 최대 2초 기다린 뒤 실패 처리, 1초 쉬고 같은 `MsgId` 로 재전송 | [sensor_stream.c:595](../../../devices/pi/src/sensor_stream.c#L595), [sensor_stream.c:613](../../../devices/pi/src/sensor_stream.c#L613) |
| 큐가 가득 참 | 새 GPS 를 버리고 `dropped_messages` 증가. 1건/초 기준 2048건은 약 34분 분량(계산값) | [sensor_stream.c:120](../../../devices/pi/src/sensor_stream.c#L120) |
| 프로세스 종료·재시작·정전 | 큐에 남은 것은 사라진다. 정상 종료 시 개수를 로그에 남긴다 | [sensor_stream.c:625](../../../devices/pi/src/sensor_stream.c#L625) |
| GPS fix 없음 / GPSD 죽음 | 실패 아님. `*_valid=false` 점이 계속 발행되고 GPSD 는 2초마다 재접속 | [gpsd_reader.c:217](../../../devices/pi/src/gpsd_reader.c#L217), [gpsd_reader.c:265](../../../devices/pi/src/gpsd_reader.c#L265) |
| GPS 값이 범위 밖 | 수집 단계에서 `isfinite`·범위 검사, 인코딩 단계에서 다시 검사. 실패하면 Mac 으로 보내지 않고 로그만 | [gpsd_reader.c:97](../../../devices/pi/src/gpsd_reader.c#L97), [gps_protobuf.c:112](../../../devices/pi/src/gps_protobuf.c#L112), [sensor_stream.c:267](../../../devices/pi/src/sensor_stream.c#L267) |
| UWB 읽기 오류 | 포트를 닫고 1초 간격으로 다시 연다. 30초 동안 못 열면 exit 1 | [sensor_stream.c:295](../../../devices/pi/src/sensor_stream.c#L295), [sensor_stream.c:307](../../../devices/pi/src/sensor_stream.c#L307) |
| UWB 줄이 깨짐 / 다른 주소 | 파싱 실패나 상대 주소 불일치는 조용히 건너뛴다 | [sensor_stream.c:339](../../../devices/pi/src/sensor_stream.c#L339) |
| LoRa 모듈 리셋(`+READY`/`+RESET`) 또는 명령 3회 연속 실패 | `lora_link_step` 이 -1, 프로세스 exit 1 | [lora_link.c:25](../../../devices/pi/src/lora_link.c#L25), [sensor_stream.c:360](../../../devices/pi/src/sensor_stream.c#L360) |
| LoRa 재전송·오래된 패킷 | 같은 세션에서 순번이 같거나 작으면, 또는 `sent_ms` 가 뒤로 가면 거절. 15초 지난 패킷 거절 | [lora_protocol.c:116](../../../devices/pi/src/lora_protocol.c#L116), [lora_protocol.c:74](../../../devices/pi/src/lora_protocol.c#L74) |
| 레이더 끊김 / BlueZ 없음 | 2초 틱이 Discovery → Connect → StartNotify 를 다시 밟는다. BlueZ 는 5초마다 재시도. 스트림은 멈추지 않는다 | [radar_receiver.c:195](../../../devices/pi/src/radar_receiver.c#L195), [radar_receiver.c:312](../../../devices/pi/src/radar_receiver.c#L312) |
| 레이더 프레임이 2초 넘게 없음 | 스냅샷 `status` 가 `stale`, 경고는 `UNKNOWN` | [radar_receiver.c:21](../../../devices/pi/src/radar_receiver.c#L21), [radar_receiver.c:423](../../../devices/pi/src/radar_receiver.c#L423) |
| 휴대폰 꺼짐 / UDP 유실 | 재전송 없음. `phone_push_failed` 는 `sendto` 가 실패한 경우만 센다 | [sensor_stream.c:180](../../../devices/pi/src/sensor_stream.c#L180) |
| SIGTERM / SIGINT | `stopping` 을 세우고 스레드를 join 한 뒤 마지막 상태를 쓰고 종료 | [sensor_stream.c:531](../../../devices/pi/src/sensor_stream.c#L531), [sensor_stream.c:622](../../../devices/pi/src/sensor_stream.c#L622) |

## 한계와 알려진 문제

- **RAM 큐는 유실을 막지 못한다.** 재시작, fail-fast 종료, 정전에서 미발행 GPS 가 사라진다. UWB·LoRa 고장으로 인한 fail-fast 도 GPS 큐를 함께 버린다 ([sensor_stream.c:626](../../../devices/pi/src/sensor_stream.c#L626)).
- **머리 막힘(head-of-line).** 머리 메시지가 계속 거절되면(예: 스트림 이름 불일치) 뒤의 메시지도 전부 대기하고, 포기하는 로직이 없다 ([sensor_stream.c:610](../../../devices/pi/src/sensor_stream.c#L610)).
- **4 MiB 한도는 페이로드 길이 기준이다.** 메시지마다 `GPS_PROTOBUF_MAX_SIZE + 16` = 8891 바이트를 `malloc` 하고 줄이지 않으므로 ([sensor_stream.c:185](../../../devices/pi/src/sensor_stream.c#L185), 생성 헤더의 `argos_GpsBatch_size` 8875) 큐가 2048건으로 가득 차면 실제 힙 사용은 약 17 MiB 이다(계산값, 실측 아님).
- **ack 는 브로커 저장까지만 뜻한다.** PostgreSQL 커밋은 확인하지 않으며 상태에 `downstream_commit: not_checked`, `delivery_verified: false` 로 적는다 ([sensor_stream.c:450](../../../devices/pi/src/sensor_stream.c#L450)).
- **메인 루프가 발행에 막히면 상태 파일도 늦는다.** `js_Publish` 2초 + 대기 1초 동안 `write_status` 가 돌지 않는다 ([sensor_stream.c:617](../../../devices/pi/src/sensor_stream.c#L617)).
- **재접속·상태 주기가 벽시계 기준이다.** `milliseconds()` 가 `CLOCK_REALTIME` 이라 시계가 뒤로 가면 그만큼 재접속과 상태 기록이 멈춘다 ([sensor_stream.c:577](../../../devices/pi/src/sensor_stream.c#L577)). `argos-pi/README.md` 는 pi0805 에 RTC 가 없다고 적는다.
- **LoRa 슬롯과 신선도 검사는 두 Pi 의 시계 동기에 의존한다.** 시계가 2초 이상 어긋나면 상대 패킷이 거절된다 ([lora_protocol.c:74](../../../devices/pi/src/lora_protocol.c#L74)).
- **`ARGOS_RIDER_ID` 가 없으면 라이더 1 로 동작한다.** 잘못된 값은 거절하지만 빈 값은 기본값이 된다 ([gps_bus.c:12](../../../devices/pi/src/gps_bus.c#L12)).
- **NATS 자격 증명이 없어도 종료하지 않는다.** `gps_bus_connect` 가 -1 을 돌려주고 2초마다 조용히 재시도한다. 로그도 남기지 않는다 ([gps_bus.c:20](../../../devices/pi/src/gps_bus.c#L20)).
- **휴대폰 피드는 인증이 없는 평문이다.** 보호는 전적으로 Tailscale 에 맡긴다 (주석 [sensor_stream.c:137](../../../devices/pi/src/sensor_stream.c#L137)). BLE 레이더 링크는 주소만 고정하고 본딩을 강제하지 않는다 ([device-links.json:13](../../../devices/pi/config/device-links.json#L13)).
- **연결돼 있지만 침묵하는 UWB 모듈은 스트림이 감지하지 못한다.** watchdog 의 USB 전원 순환에 맡기는데 pi2304(Pi 4)에는 설정돼 있지 않다 ([STREAM.md:54](../../../devices/pi/docs/STREAM.en.md#L56), `watchdog/README.md`).
- **레이더 경고 임계값은 프로토타입 값이다.** 10 m / TTC 2 s 는 DANGER, 30 m / TTC 4 s 는 WARNING. 주석이 도로 안전 등급이 아니라고 명시한다 ([radar_protocol.c:93](../../../devices/pi/src/radar_protocol.c#L93)).
- **미검증 항목.** 실제 fix 가 있는 좌표의 저장과 Mac 매칭은 실주행으로 확인되지 않았다(`argos-pi/README.md` "Open items"). pi2304 에는 `ARGOS_PHONE_UDP` 가 설정되지 않아 라이더 2 휴대폰 피드가 꺼져 있다(워크트리 `AGENTS.md`). 브로커 연동 테스트 `test-direct-pipeline` 은 `make test` 에 포함되지 않는다 ([src/Makefile:79](../../../devices/pi/src/Makefile#L79)). 이 문서를 쓰면서 테스트를 실행하지 않았다.
- **확인하지 못한 것.** pi2304 의 gpsd 장치 재정의 파일은 저장소에 없다(`config/pi0805/` 만 있음). Pi 에 실제 배포된 바이너리가 이 소스와 같은지는 확인하지 않았다.

## 문서와 다른 점

- `docs/STREAM.md` 는 순번이 `GpsBatch.source_row_id` 에 실린다고 쓰지만 ([STREAM.md:29](../../../devices/pi/docs/STREAM.en.md#L31)), Pi 의 `gps.proto` 에는 그 필드가 없다. 코드는 필드 번호 5 를 직접 덧붙인다 ([sensor_stream.c:194](../../../devices/pi/src/sensor_stream.c#L194)). 이름은 Mac 쪽 생성물 `gps_pb2.py` 에만 있다.
- `docs/STREAM.md` 는 휴대폰에 "GPSD 보고서마다" GPS 를 보낸다고 쓰지만 ([STREAM.md:91](../../../devices/pi/docs/STREAM.en.md#L93)), 코드는 `read_gpsd` 한 주기(약 1초)에 한 번 보낸다 ([sensor_stream.c:256](../../../devices/pi/src/sensor_stream.c#L256)).
- `docs/STREAM.md` 는 데이터그램 `body` 가 "스트림이 그 센서에 대해 발행하는 것과 같은 JSON"이라고 쓰지만 ([STREAM.md:102](../../../devices/pi/docs/STREAM.en.md#L104)), Mac 으로 가는 것은 protobuf 뿐이고 이 JSON 은 휴대폰과 상태 파일에만 쓰인다.
- GPS JSON 의 `type` 이 아직 `"gps.live"` 다 ([sensor_stream.c:208](../../../devices/pi/src/sensor_stream.c#L208)). `gps.live` 채널은 제거됐고 이 값은 라벨로만 남아 있다.
- 유닛 설명 "GPS, UWB, LoRa and rear radar directly to NATS JetStream" ([argos-jetstream.service:2](../../../devices/pi/config/systemd/argos-jetstream.service#L2))과 Makefile 주석 "Every sensor -> JetStream" ([src/Makefile:32](../../../devices/pi/src/Makefile#L32))은 옛 표현이다. JetStream 으로 가는 것은 GPS 뿐이다.
- `argos-gpsd.service` 의 설명은 "optional" 이지만 ([argos-gpsd.service:2](../../../devices/pi/config/systemd/argos-gpsd.service#L2)) 스트림 유닛이 `Requires=` 로 요구한다.
- `ARCHITECTURE.md` 의 스레드 표, 큐 크기, fail-fast 표는 코드와 일치한다.

## 예상 질문과 답변

**Q1. 네트워크가 끊기면 GPS 데이터는 어떻게 되는가? 얼마나 버티는가?**
`read_gps` 는 계속 1초에 한 건씩 RAM 큐에 넣고 메인 루프는 연결이 `CONNECTED` 가 아니면 발행을 시도하지 않는다 ([sensor_stream.c:583](../../../devices/pi/src/sensor_stream.c#L583)). 큐 한도는 2048건 또는 4 MiB 이고 ([sensor_stream.c:49](../../../devices/pi/src/sensor_stream.c#L49)) 1건/초로 계산하면 약 34분이다. 그 뒤로는 새 점을 버리고 `dropped_messages` 로 센다. 연결이 돌아오면 머리부터 순서대로 밀어 보낸다.

**Q2. 프로세스가 죽으면 큐에 있던 데이터는?**
사라진다. 디스크에 쓰는 것은 tmpfs 의 상태 스냅샷 하나뿐이다 ([sensor_stream.c:427](../../../devices/pi/src/sensor_stream.c#L427)). 정상 종료 때는 `Stopped; unpublished RAM messages=N` 을 로그에 남긴다 ([sensor_stream.c:625](../../../devices/pi/src/sensor_stream.c#L625)). 이 한계는 알고 선택한 것이고 문서도 "재시작이나 정전은 미발행 RAM 내용을 잃는다"고 적는다. 주행 중 휴대폰 자체 GPS 가 따로 Mac API 로 올라가므로 Pi GPS 가 유일한 위치 원천은 아니다.

**Q3. 같은 GPS 가 두 번 저장될 수 있는가?**
Pi 는 at-least-once 로 보낸다. ack 가 유실되면 같은 바이트를 같은 `MsgId`(`r<N>:<session>:gps:<seq>`)로 다시 보낸다 ([sensor_stream.c:205](../../../devices/pi/src/sensor_stream.c#L205), [sensor_stream.c:594](../../../devices/pi/src/sensor_stream.c#L594)). 중복 제거는 브로커 스트림의 중복 창이 맡는다(Mac 쪽 `mac-server/nats/setup.py` 68행의 `duplicate_window=1200`; 단위와 동작은 그 컴포넌트 문서에서 다룬다). 재시도 간격이 약 3초(대기 2초 + 휴식 1초)라 같은 메시지의 재전송은 창 안에 들어온다. 창 밖에서의 중복이나 수신 측 재처리는 Pi 코드가 막지 않는다.

**Q4. 순서는 보장되는가?**
한 세션 안에서는 보장된다. 생산자는 `read_gps` 하나, 발행자는 메인 스레드 하나이고 큐는 FIFO 이며 머리가 ack 될 때까지 다음 것을 보내지 않는다 ([sensor_stream.c:603](../../../devices/pi/src/sensor_stream.c#L603)). 대가로 머리가 막히면 전체가 막힌다. 재시작하면 새 세션이 되고 순번은 1부터 다시 시작한다 ([sensor_stream.c:249](../../../devices/pi/src/sensor_stream.c#L249)).

**Q5. 스레드 사이 경쟁 조건은 어떻게 막았는가?**
공유 구조체 `stream_state` 의 큐·카운터·최신 JSON 은 뮤텍스 하나로 보호한다 ([sensor_stream.c:57](../../../devices/pi/src/sensor_stream.c#L57)). 메인 루프는 잠금 안에서 머리를 값으로 복사한 뒤 잠금을 풀고 네트워크 호출을 하므로 발행 중에 센서 스레드를 막지 않는다 ([sensor_stream.c:582](../../../devices/pi/src/sensor_stream.c#L582)). 머리는 발행자만 옮기고 생산자는 꼬리에만 쓴다. `gpsd_reader` 의 정적 상태는 `read_gps` 스레드만, `lora_link` 는 `read_lora` 스레드만 만지며, 레이더는 자기 `GMutex` 로 스냅샷을 복사해 준다 ([radar_receiver.c:369](../../../devices/pi/src/radar_receiver.c#L369)).

**Q6. 왜 센서를 한 프로세스에 넣었는가? 하나가 죽으면 다 죽지 않는가?**
예전에는 LoRa 와 레이더가 별도 서비스였고 지금은 한 프로세스의 스레드다. 이유는 최신값 공유다: LoRa 스레드는 GPS 스레드가 읽은 점을 메모리에서 그대로 가져가므로 GPSD 클라이언트가 하나만 필요하다 ([sensor_stream.c:356](../../../devices/pi/src/sensor_stream.c#L356)). 단점은 맞다. UWB 포트가 30초 사라지거나 LoRa 모듈이 리셋되면 프로세스 전체가 exit 1 하고 ([sensor_stream.c:84](../../../devices/pi/src/sensor_stream.c#L84)) systemd 가 5초 뒤 다시 띄우며, 그때 GPS 큐도 버려진다.

**Q7. 휴대폰으로는 왜 Mac 을 거치지 않고 UDP 로 직접 보내는가?**
UWB·레이더·LoRa 는 "지금 값"만 의미가 있어서 유실되면 다음 데이터그램이 대신하면 된다는 것이 코드 주석의 근거다 ([sensor_stream.c:158](../../../devices/pi/src/sensor_stream.c#L158)). 상위 지침은 후방 레이더 경고가 이 경로에 의존하므로 Pi 에 두라고 적는다. 형식은 봉투 8필드의 JSON 한 건이고, GPS 는 약 1초마다, UWB 는 거리 한 건마다, 레이더는 500 ms 마다, LoRa 는 1초마다 간다 ([sensor_stream.c:415](../../../devices/pi/src/sensor_stream.c#L415)). 지연을 실측한 수치는 없다.

**Q8. UDP 평문인데 보안은?**
목적지를 `100.64.0.0/10`(Tailscale) 또는 루프백으로만 허용하고 그 밖이면 시작 단계에서 exit 2 한다 ([sensor_stream.c:151](../../../devices/pi/src/sensor_stream.c#L151)). 테스트가 사설 대역, 공인 주소, `100.128.0.1`, 호스트 이름이 거절되는 것을 확인한다 ([test_sensor_stream.c:181](../../../devices/pi/src/tests/test_sensor_stream.c#L181)). 암호화와 접근 제어는 Tailscale 에 의존하고 데이터그램 자체에는 인증이 없다. 레이더 데이터그램에서는 장치 주소와 오류 문자열 등 진단 필드를 빼고 보낸다 ([sensor_stream.c:388](../../../devices/pi/src/sensor_stream.c#L388)).

**Q9. BLE 레이더는 pthread 와 어떻게 같이 도는가?**
`read_radar` 스레드가 자기 전용 `GMainContext` 를 만들어 스레드 기본값으로 올리고 그 위에서 GLib 메인 루프를 돌린다 ([radar_receiver.c:327](../../../devices/pi/src/radar_receiver.c#L327)). 2초 타이머 `tick` 이 "장치 없음 → StartDiscovery, 미연결 → Connect, 연결 → StopDiscovery 후 StartNotify" 를 한 번에 한 단계씩 진행하고, BlueZ 호출은 한 번에 하나만 띄운다 ([radar_receiver.c:197](../../../devices/pi/src/radar_receiver.c#L197)). 알림 바이트는 줄 디코더로 들어가 완성된 프레임만 스냅샷에 반영된다 ([radar_receiver.c:258](../../../devices/pi/src/radar_receiver.c#L258)). 다른 스레드는 `radar_receiver_snapshot()` 으로 복사본만 받는다.

**Q10. GPS fix 가 없을 때 0,0 좌표가 저장되지 않는가?**
되지 않는다. `gps_data_point` 는 값마다 `*_valid` 를 따로 갖고 ([gps_data.h:42](../../../devices/pi/src/gps_data.h#L42)) 인코더는 유효할 때만 `has_position` 을 세운다 ([gps_protobuf.c:91](../../../devices/pi/src/gps_protobuf.c#L91)). proto 도 "없는 위치는 (0,0) 이 아니다"라고 적는다 ([gps.proto:21](../../../devices/pi/src/proto/gps.proto#L21)). 또 3초 넘게 갱신되지 않은 위치는 내보내지 않으므로 오래된 좌표가 현재 위치로 반복되지 않는다 ([gpsd_reader.c:265](../../../devices/pi/src/gpsd_reader.c#L265)). no-fix 점 자체는 계속 발행된다.

**Q11. 왜 C 인가? Python 이면 더 빨리 만들지 않았겠는가?**
저장소 규칙이다. `argos-pi/AGENTS.md` 는 Pi 에 배포하는 새 런타임 코드는 C 로 쓰고 스트리밍 경로에 Python 런타임 의존성을 넣지 말라고 한다. 결과적으로 바이너리는 libgps, nats.c 정적 라이브러리, GLib, pthread 만 링크하고 ([src/Makefile:30](../../../devices/pi/src/Makefile#L30)) `-Wall -Wextra -Werror` 로 빌드한다. 이 규칙을 정한 이유(성능, 메모리 등)는 문서에 적혀 있지 않으므로 수치로 주장할 근거는 없다.

**Q12. 왜 SQLite 저장을 없앴는가?**
문서에 있는 근거는 두 가지다. GPS 이력은 Mac PostgreSQL 이 보관하고 Pi 는 보내기만 한다는 것(`argos-pi/README.md`), 그리고 SQLite 전달기·매처는 직접 스트림의 PostgreSQL 전달을 확인한 뒤 2026-10-12 에 제거했다는 것이다 ([STREAM.md:122](../../../devices/pi/docs/STREAM.en.md#L124)). 대가는 Q2 의 유실 가능성이며 문서도 이를 숨기지 않는다. 그 밖의 이유는 코드에서 확인하지 못했다.

**Q13. 어떻게 테스트했는가?**
C 컴파일러만 있으면 도는 테스트 4개(LoRa 프로토콜, 레이더 프로토콜, UWB 파서, protobuf)와 Pi 라이브러리가 필요한 3개(스트림, 모듈 탐색, GPSD 변환)가 있다 ([src/Makefile:36](../../../devices/pi/src/Makefile#L36)). `test_sensor_stream.c` 는 `sensor_stream.c` 를 그대로 include 해서 큐 넘침 시 머리 보존 ([test_sensor_stream.c:163](../../../devices/pi/src/tests/test_sensor_stream.c#L163)), 데이터그램 크기 1252 바이트 이하, 가짜 REYAX·UWB 모듈(PTY)로 LoRa ACK 와 리셋 fail-fast, UWB 재오픈을 확인한다. `test_direct_pipeline.c` 는 가짜 GPSD 와 일회용 브로커로 "스트림이 없을 때 버퍼링했다가 나중에 전부 ack" 를 확인하지만 ([test_direct_pipeline.c:147](../../../devices/pi/src/tests/test_direct_pipeline.c#L147)) `make test` 에는 들어 있지 않다. 테스트 빌드는 운영 포트 14222/4222 를 거절한다 ([sensor_stream.c:477](../../../devices/pi/src/sensor_stream.c#L477)).

**Q14. 이 컴포넌트에서 가장 약한 부분은?**
내구성이다. 큐가 RAM 에만 있어 재시작 한 번에 미발행분이 사라지고, 필수 센서의 fail-fast 가 그 재시작을 일으킬 수 있다. 다음은 머리 막힘으로, 영구적으로 거절되는 메시지를 건너뛰는 로직이 없다 ([sensor_stream.c:610](../../../devices/pi/src/sensor_stream.c#L610)). 마지막으로 실주행 fix 로 전 구간을 확인한 기록이 아직 없다.

## 30초 답변

각 Pi 에서 C 프로그램 하나가 GPS, UWB, LoRa, BLE 후방 레이더를 센서당 스레드 하나로 읽습니다. GPS 만 protobuf 로 Mac 의 JetStream 에 동기 발행하고, ack 를 받을 때까지 최대 2048건을 RAM 큐에 두고 같은 메시지 ID 로 재시도합니다. 나머지 센서와 GPS 최신값은 Tailscale 주소로만 허용된 UDP JSON 으로 라이더 휴대폰에 직접 보내며, 유실은 다음 데이터그램이 대신합니다. 디스크에는 저장하지 않기 때문에 재시작하면 미발행분은 사라지고, 이것이 이 컴포넌트의 가장 큰 한계입니다. UWB 와 LoRa 가 고장 나면 프로세스를 끝내 systemd 가 다시 띄우고, GPS fix 없음과 레이더 끊김은 실패로 보지 않고 계속 돕니다.
