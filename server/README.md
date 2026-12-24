# Mac 서버

**한국어** · [English](README.en.md)

센서를 뺀 모든 것이 이 Mac에서 돈다. Pi는 보내기만 한다.

```text
Pi argos-sensor-stream → SSH tunnel → argos-jetstream-broker → argos-ingest → PostgreSQL
                                                                    ↕ OSRM (map matching)
iPhone → argos-web-api (Tailscale) → Caddy → 2 × API → PostgreSQL
                                             └→ Qwen3-TTS (Mac MLX) → voice to iPhone
```

한 번에 모두 켜는 시작 스크립트는 없다. 모든 컨테이너는 `restart: unless-stopped`를,
LaunchAgent는 `KeepAlive`를 쓰므로, 재부팅 뒤 Docker Desktop이 실행되고 로그인하면 다시
올라온다. 빠진 것만 아래 순서대로 직접 시작한다. 명령은 워크스페이스 루트에서 실행한다.

## 시작 순서

### 핵심

| # | 서비스 | 컨테이너 | 시작 | 중지 | 상태 | 문서 |
| --- | --- | --- | --- | --- | --- | --- |
| 1 | PostgreSQL, 데이터베이스 `argos` | `argos-postgres-postgres-1` | `docker compose -f server/postgres/compose.yaml -f server/postgres/environment.yaml up -d` | 같은 명령에 `stop` | 같은 명령에 `ps` | [postgres](postgres/README.md) |
| 2 | 브로커와 ingest (GPS, 맵매칭) | `argos-jetstream-broker`, `argos-ingest` | `docker compose -f server/nats/compose.yaml up -d` | 같은 명령에 `stop` | 같은 명령에 `ps` | [nats](nats/README.md), [ingest](ingest/README.md) |
| 3 | OSRM 자전거 경로 탐색, Mac 포트 15000 | `argos-osrm-osrm-1` | `make -C argos-osrm up` | `make -C argos-osrm stop` | `make -C argos-osrm status` | [argos-osrm](osrm/README.md) |
| 4 | Caddy 뒤의 API, Tailscale로 공개 | `argos-api-caddy-1`, `argos-api-api-1`, `argos-api-api-2`, `argos-api-tailscale-1` | `docker compose -f server/api/compose.yaml -f server/api/compose.tailscale.yaml --profile tailscale up -d` | 같은 명령에 `stop` | 같은 명령에 `ps` | [api](api/README.md), [TAILSCALE](api/README.md) |

참고:

- PostgreSQL과 API에는 항상 두 파일을 함께 넘긴다. 실행 중인 컨테이너가 그렇게
  만들어졌다. `--profile tailscale` 없이는 폰 엔드포인트가 관리되지 않는다.
- 2단계에는 PostgreSQL 네트워크(`argos-postgres_default`)와
  `~/.config/argos/jetstream/` 아래의 자격 증명이 필요하다. 새 기기에서, 또는 ingest를
  다시 빌드하고 스트림을 다시 준비하려면 대신
  `server/ingest/.venv/bin/python server/nats/setup.py`를 쓴다. 이 스크립트는
  자격 증명을 쓰고, `up -d --build`를 실행하며(**`argos-ingest`를 다시 만든다**), 브로커를
  다시 불러온다. 먼저 소스가 배포된 것과 같은지 확인한다.
- 맵매칭은 ingest 안에서 OSRM을 호출해 돌기 때문에, 3단계가 올라오기 전에는
  `is_raw=false` 행이 생기지 않는다.
- 처음 API 자격 증명을 만들 때: `python3 server/api/setup.py`.

### 선택

| 서비스 | 실행되는 것 | 시작 | 중지 | 상태 | 문서 |
| --- | --- | --- | --- | --- | --- |
| Grafana Cloud 비공개 터널 | 컨테이너 `argos-grafana-cloud-pdc-1` (PostgreSQL 필요) | `docker compose -f server/grafana-cloud/compose.yaml up -d` | 같은 명령에 `down` | 같은 명령에 `ps` | [grafana-cloud](grafana-cloud/README.md) |
| 시뮬레이션 스택 (포트 24222, 25432, 28767) | 컨테이너 `argos-sim-*` | `tools/sim-stack/simctl start` | `tools/sim-stack/simctl stop` | `tools/sim-stack/simctl status` | [sim-stack](../tools/sim-stack/README.md) |
| 주행 표시등 (Matter 전구) | LaunchAgent `com.argos.light` | `server/light/lightctl start` | `server/light/lightctl stop` | `server/light/lightctl status` | [light](light/README.md) |
| Qwen3-TTS 주행 음성 요약, `127.0.0.1:18769` | LaunchAgent `com.argos.qwen-tts` | `server/qwen-tts/qwenttsctl start` | `server/qwen-tts/qwenttsctl stop` | `server/qwen-tts/qwenttsctl status` | [qwen-tts](qwen-tts/README.md) |
| STM32 디스플레이 피드 | LaunchAgent `com.argos.reverse-geocoding` | `devices/stm32-display/tools/stm32ctl start` | `devices/stm32-display/tools/stm32ctl stop` | `devices/stm32-display/tools/stm32ctl status` | [STM32.md](../docs/hardware/STM32.md) |
| Ingest 터널, pi0805 | LaunchAgent `com.argos.tailscale-ingest-tunnel` | `launchctl kickstart gui/$(id -u)/com.argos.tailscale-ingest-tunnel` | `launchctl bootout gui/$(id -u)/com.argos.tailscale-ingest-tunnel` | `launchctl print gui/$(id -u)/com.argos.tailscale-ingest-tunnel` | [network](network/README.md) |
| Ingest 터널, pi2305 | LaunchAgent `com.argos.pi2305-ingest-tunnel` | 위와 같되 `com.argos.pi2305-ingest-tunnel` | 위와 같음 | 위와 같음 | [network](network/README.md) |
| Beszel 모니터링 허브, `127.0.0.1:8090` | LaunchAgent `com.argos.beszel` | `launchctl kickstart gui/$(id -u)/com.argos.beszel` | `launchctl bootout gui/$(id -u)/com.argos.beszel` | `python3 server/beszel/setup.py status` | [beszel](beszel/README.md) |

참고:

- Pi 데이터를 들여오는 것은 터널이다. 터널이 없으면 핵심 서비스는 돌지만 아무것도
  받지 못한다. `bootout` 뒤에는
  `launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/<label>.plist`로 에이전트를 다시
  불러온다.
- `simctl start`는 작업 트리에서 시뮬레이션용 ingest, API, Pi 이미지를 다시 빌드한다.
  실제 운영 중인 OSRM 엔진만 공유한다.

## 백엔드 테스트

저장소 루트에서 `server/test-backend`를 실행하면 임시 PostgreSQL과 JetStream을 띄워
API와 수집기 테스트를 함께 실행한다. TimescaleDB 확장과 `nats-server`가 필요하다.
[실행 환경 설정](README.en.md#full-backend-tests)을 참고한다.

## 전체 점검 (읽기 전용)

```sh
docker ps --filter name=argos- --format 'table {{.Names}}\t{{.Status}}'
launchctl list | grep com.argos
tools/sim-stack/simctl status
server/light/lightctl status
devices/stm32-display/tools/stm32ctl status
tools/argosctl/argosctl --host pi0805 status --json
tools/argosctl/argosctl --host pi2305 status --json
```

기대 결과: 실행 중인 컨테이너 9개(`argos-postgres-postgres-1`,
`argos-jetstream-broker`, `argos-ingest`, `argos-osrm-osrm-1`,
`argos-api-caddy-1`, `argos-api-api-1`, `argos-api-api-2`,
`argos-api-tailscale-1`, `argos-grafana-cloud-pdc-1`)와 시뮬레이션이 켜져 있을 때의
`argos-sim-*` 5개, 그리고 주행 음성 요약을 켠 경우 LaunchAgent 6개:
`com.argos.tailscale-ingest-tunnel`, `com.argos.pi2305-ingest-tunnel`, `com.argos.light`,
`com.argos.reverse-geocoding`, `com.argos.beszel`, `com.argos.qwen-tts`. `launchctl list`의
첫 열은 PID(`-`는 실행 중이 아님), 둘째 열은 마지막 종료 코드다. 터널은 다시 연결된
뒤에는 여기에 255가 찍히는데, PID가 있는 동안은 정상이다.

`argosctl`의 종료 코드 0은 상태를 수집했다는 뜻이지, 센서 데이터가 유효하다는 뜻이
아니다. `health`와 최신성 필드를 읽는다.

## 다른 폴더

| 폴더 | 용도 |
| --- | --- |
| [argosctl](../tools/argosctl/README.md) | Tailscale SSH로 하는 읽기 전용 Pi 진단 |
| [argos-sensor-sim](../tools/sensor-sim/README.md) | 합성 센서 값: CLI와 iOS HTTP 계약 |
| [db-viewer](db-viewer/README.md) | Beekeeper Studio용 읽기 전용 데이터베이스 로그인 |
| [reverse-geocoding](reverse-geocoding/README.md) | STM32 디스플레이 피드 서비스(`com.argos.reverse-geocoding`)의 소스와 펌웨어의 protobuf 디코더 |
| `ble/` | Pi의 후방 레이더 수신기 주소를 고정하는 호스트 쪽 설치 스크립트와 그 테스트 |
| [deployments](deployments/README.md) | 현재 pi2305 준비 기록 |
| [records](../docs/records/README.md) | 읽기 전용 기록. 여기 있는 것은 실행하지 않는다 |
| [backups](backups/README.md) | 복구용 보관본. 바이트 단위로 그대로 보존한다 |
