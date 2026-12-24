# 움직이는 지도와 로컬 GPS 트랙

**한국어** · [English](TRACKING.en.md)

이 마일스톤은 합성 QML 캔버스를 MapLibre Native의 **Qt C++ 연동**으로 바꾸며, Qt Quick 프레임버퍼에 렌더링한다. 브라우저나 웹 뷰는 없다. 북쪽이 위인 2D 지도 컨트롤로 이동하고 확대·축소한다. 드래그하면 Recenter를 누를 때까지 따라가기가 멈춘다. 위치, 정확도, 속도, fix/연결 상태, 거리, 실제 기록 시간, 기록기 상태가 계속 보인다. Camera는 기존 GStreamer 컨트롤러와 전체 파이프라인 해제를 그대로 쓴다.

## Raspberry Pi OS / Debian 13 ARM64에서 빌드하고 실행하기

기존 사용자의 Wayland 세션을 쓴다. 데스크톱을 멈추거나 수집·중계 서비스를 바꾸지 않는다. 소스 빌드에는 MapLibre와 벤더링된 의존성을 위한 디스크 공간이 필요하고, Pi에서는 시간이 꽤 걸릴 수 있다. 기본 의존성 컴파일은 작업 두 개를 쓴다. Qt 6.8.2, GCC 14, CMake >=3.25, GStreamer 1.26이 검증된 기준선이다. 정확한 렌더러 리비전과 라이선스는 DEPENDENCIES.md를 본다.

```sh
./scripts/setup.sh --tests
./scripts/build-maplibre.sh
cmake -S . -B build -G Ninja -DCMAKE_BUILD_TYPE=Release \
  -DCMAKE_PREFIX_PATH="$PWD/.deps/maplibre"
cmake --build build --parallel 2
ctest --test-dir build --output-on-failure
./scripts/run.sh --demo --route "$PWD/assets/demo/planned.gpx"
```

`--demo`만 주면 제공자 설정을 무시하고, 고정된 결정론적 GPS 루프, 가상의 인라인 로컬 지오메트리, 합성 영상을 쓴다. 자격 증명, GPS, 글리프 서버, 타일, 스프라이트, 런타임에 내려받는 글꼴, 인터넷이 모두 필요 없다. `--map online`을 더하면 똑같이 명확히 표시된 GPS 재생과 합성 영상에 실제 OpenStreetMap 지리를 쓴다. 이 조합에는 인터넷이 필요하다. 시뮬레이션 루프는 도로에 맞춰지지 않았으며 경로 추천이 아니다. 오프라인 지도 자산은 실행 파일에 컴파일되어 들어간다. DejaVu Sans는 OS가 제공한다. `--stationary`는 데모 위치를 고정한다. Start ride는 기록을 시작한다. Pause는 멈춘 시간과 표본을 제외하고, Resume은 새 구간을 시작하며, Stop은 라이드를 마무리한다. 실제 기록 시간은 GPS 끊김을 포함하지만 일시정지는 제외한다. Camera/Back은 기록 상태를 바꾸지 않는다.

트랙은 기본적으로 `$XDG_DATA_HOME/argos-dashboard/recordings`(보통 `~/.local/share/argos-dashboard/recordings`)에 저장된다. 기록 서버의 저장소, 센서 기록기 디렉터리, 네트워크 파일시스템, fsync 동작이 검증되지 않은 이동식 미디어가 아니라 **전용 로컬 디렉터리**를 쓴다.

```sh
./scripts/run.sh --demo --record --recordings-dir "$HOME/argos-dashboard-tracks"
# In the UI, GPX imports a planned route or exports the current/last track.
# The track UUID is in tracks.sqlite3; list IDs read-only, if sqlite3 CLI is installed:
sqlite3 "$HOME/argos-dashboard-tracks/tracks.sqlite3" \
  'SELECT id,state,started_ms,distance_m FROM tracks ORDER BY rowid DESC;'
# Export without a GUI, concurrently with a running recorder if needed:
./build/argos-track --recordings-dir "$HOME/argos-dashboard-tracks" \
  --export TRACK_UUID --output "$HOME/ride.gpx"
# Import a route at startup (convenient on a screen without a keyboard):
./scripts/run.sh --route "$HOME/routes/planned.gpx"
```

GPX 대화 상자는 절대 로컬 경로도 받는다. 화면 파일 탐색기나 화면 키보드는 함께 들어 있지 않다. 내보내기는 심볼릭 링크를 해석한 뒤 대상 파일을 원자적으로 교체하므로, 교체해도 되는 대상을 고른다. 열려 있는 데이터베이스와 보조 파일, 기록기 잠금 파일, 해석할 수 없는 링크는 덮어쓰지 않는다. 내보내기에는 커밋된 모든 유효 표본, 원래 UTC 타임스탬프, 선택적 정확도/속도/방향 확장, 구간 경계가 들어간다. 점이 하나뿐인 구간은 GPX에 보존되지만 그릴 선이 없다. 기록 서비스나 원격 제공자로 업로드하지 않는다.

## 읽기 전용 GPS 인터페이스

저장소를 살펴본 결과 대시보드에는 실시간 GPS 수집 어댑터가 없었다. 인접한 Argos 저장소의 `proto/argos/v1/history.proto`는 과거 MQTT 계약(Pi가 배정한 세션, 원시·처리된 GPS 점과 트래픽의 배치)이며, 설정된 로컬 fix 상태 피드가 아니다. 그 점에는 정확도, 속도, 방향, 명시적 fix 유효성이 없다. 브로커, 자격 증명, 배포된 GPS 발행자도 쓸 수 없었다. 그래서 대시보드는 운영 MQTT를 구독하거나, 그 세션 ID를 할당하거나, 과거 메시지에 응답하거나, 시리얼 장치를 열거나, 수집 설정을 바꾸지 **않는다**. 대시보드의 UUID는 로컬 대시보드 트랙만 식별한다.

기존 수집 서비스나 따로 배포한 어댑터가 이 작은 인터페이스를 발행할 수 있다. 대시보드는 기존 Unix 도메인 스트림 소켓에 읽기 전용으로 연결하고, **아무 바이트도** 보내지 않으며, 2초마다 재시도한다. 소켓 생성, 소유권, 접근 제어는 발행자가 맡는다. 대시보드는 운영 소켓을 지우거나 만들지 않는다. 디렉터리와 소켓 권한은 대시보드 사용자가 읽을 수 있게 설정한다. 권장 경로는 `/run/argos/gps.ndjson.sock`이다.

```sh
ARGOS_GPS_SOCKET=/run/argos/gps.ndjson.sock ./scripts/run.sh
# Equivalent:
./scripts/run.sh --gps-socket /run/argos/gps.ndjson.sock
# Hardware-free deterministic file adapter; timestamps are preserved using a virtual clock:
./scripts/run.sh --replay /absolute/path/replay.ndjson --record
```

관측 하나마다 UTF-8 JSON 객체 하나와 줄바꿈을 보내며, 최대 **20 Hz**다.

```json
{"timestamp":"2026-10-08T01:00:00.000Z","latitude":37.5665,"longitude":126.978,"valid":true,"accuracy_m":4.0,"speed_mps":3.2,"heading_deg":90.0}
```

`timestamp`는 시간대를 명시한 ISO 8601이며 필수다. `valid`는 필수 JSON 불리언이다. 유효한 fix에서는 위도 [-90,90]과 경도 [-180,180]이 필수 유한수다. 선택 값은 유한하고 음수가 아니어야 하며, 정확도 <=100000 m, 속도 <=1000 m/s, 방향 <=360도다. 알 수 없는 키는 무시한다. 무효 fix 메시지는 좌표를 생략할 수 있다. 이것은 스키마 경계일 뿐, 극단적인 값이 그럴듯하다는 보장이 아니다.

레코드는 줄바꿈을 포함해 4096바이트, 소켓 버퍼는 64 KiB, 처리 배치는 양보하기 전까지 32레코드로 제한된다. 디스크가 수집보다 느리면 소켓이 배압을 건다. 표본을 담는 무제한 Qt 시그널 큐는 없다. 발행자는 느리거나 연결이 끊긴 구독자를 견뎌야 한다. 이 인터페이스에는 재생 응답이나 전달 보장이 없다. 잘못된 프레임은 공백을 만들고, 너무 큰 프레임은 연결을 끊고 재시도한다. 유효한 텔레메트리 타임스탬프는 한 프로세스 안에서 증가해야 한다. 실시간 피드에서는 5초 이상 오래되었거나 2초 넘게 미래인 fix를 거부한다. Pi와 발행자의 시계를 동기화한다. 전송 전에 이미 지난 시간도 5초 한도에 포함하며 남은 시간을 단조 시계로 계산한다. 거부된 재생 파일로는 기록을 시작할 수 없다. 재연결이 새 fix를 지어내지는 않는다. 마지막 위치는 회색으로 계속 보이고, 속도는 표시할 수 없게 된다. 저장소의 원본 타임스탬프는 바뀌지 않는다.

`--replay`는 타임스탬프가 단조 증가하는 <=10 MiB / 100000레코드를 받으며, 반복 없이 시간 차이에 맞춰 속도를 조절한다. EOF 이후 GPS는 stale/연결 끊김이 된다. `--demo`는 고정된 소스 기준 시각으로 1 Hz에서 `demoFix(index)`를 쓴다. 어느 어댑터도 실시간 GPS로 표시되지 않는다. 데모 경로 거리는 실제 GPS 품질을 증명하지 않는다.

## 소유, 영속성, 지오메트리

- **GUI 스레드:** QML 컨트롤과 크기가 제한된 최신 상태 스냅샷, 최대 2 Hz. 대기 중인 스냅샷 요청은 하나뿐이다. Camera 표시 여부는 GPS 수집이나 기록을 제어하지 않는다.
- **트래킹 작업 스레드:** 읽기 전용 소켓/재생, fix 검증, 거리 필터링, SQLite 쓰기, 복구, 크기가 제한된 트랙 표시 지오메트리. 유효한 전체 표본은 GUI 폴링과 무관하게 커밋된다. 쓰기에 실패하면 표본을 조용히 버리지 않고 이 기록기를 멈추고 오류를 표시한다.
- **백그라운드 파일 작업 스레드 하나:** GPX 파싱/내보내기. 가져오기/내보내기는 한 번에 하나만 돈다. 내보내기는 기록기 잠금을 잡지 않고 일관된 SQLite 스냅샷을 읽는다. 가져오기는 수집을 멈추지 않는다.
- **MapLibre:** 비동기 리소스 로딩/타일 처리와 OpenGL Qt Quick 렌더러. 소스는 GPS 수집과 무관하게 크기가 제한된 지오메트리로 갱신된다. 지도 항목에는 렌더 타이머가 없으며, 좌표가 바뀌지 않으면 지도를 갱신하지 않는다. 바뀐 장면이 안정될 때까지 Qt/MapLibre가 여러 프레임을 렌더링할 수 있다. 숨겨진 지도는 최신 위치/지오메트리 스냅샷만 유지하고 Back까지 네이티브 지도 갱신을 미루며, 그동안 기록은 계속된다. Camera가 열려 있는 동안에는 렌더링을 요청하지 않는다.
- **영상 작업 스레드:** 기존 소유, 큐, 정지 응답을 그대로 둔다. 프로세스/서비스 재시작, RTSP 재설정, 중계 제어, GPS 장치 소유가 없다.

SQLite는 WAL, synchronous FULL, 1초 busy timeout, 그리고 각 점과 갱신된 거리를 원자적으로 커밋하는 트랜잭션을 쓴다. 레코드 버퍼는 크기가 제한되고, 기록된 이력은 디스크에 있다. 잠금은 트랙 디렉터리마다 대시보드 기록기 하나만 허용하며, 다른 서비스와는 별개다. 충돌 후 실시간 상태는 `interrupted`로 복구되며, 알 수 없는 공백을 건너 자동으로 재개하지 않는다. 마지막으로 커밋된 행은 계속 내보낼 수 있다. 경과 시간은 1초마다 체크포인트되므로, 강제 종료 시 경과 시간을 최대 약 1초 잃을 수 있다. 전원이 끊기면 아직 앱에 전달되지 않은 데이터를 잃을 수 있고, fsync를 속이는 저장소에서는 영속성이 무너질 수 있다. 정상 종료는 현재 라이드를 멈춘다. 새 Start는 새 UUID를 만든다. 디렉터리는 비공개(0700)이며, WAL과 내보낸 파일에는 위치 데이터가 들어 있다. 남은 디스크 공간과 백업/보존은 운영자가 책임진다. 완료된 트랙을 자동으로 지우지 않는다.

받아들인, 타임스탬프 순서대로인 모든 유효 fix를 저장한다. 정지 상태의 잡음과 거리에서 제외된 표본도 포함된다. 무효/stale/순서가 어긋난 텔레메트리는 유효 레코드가 아니다. 거리는 잡음 게이트를 거친 기준점 사이의 haversine 측지선으로 계산한다. 거리를 더하려면 변위가 `max(3 m, mean of both accuracy radii)`에 이르러야 하고, 그러면 기준점이 앞으로 옮겨 간다. 정확도가 >100 m인 fix나, 연속 이동이 `55 m/s × elapsed seconds + min(50 m, sum of accuracy radii)`를 넘는 fix는 거리에 더하지 않는다. 제외된 이동은 자기 구간에 따로 격리되고, 다음 관측은 새 구간을 시작한다. 무효 fix, 연결 끊김, >=5 s 표본 공백, 일시정지와 재개도 경로를 끊는다. 어떤 거리도 구간 경계를 넘지 않는다. 이 보수적인 정책은 느리거나 좁게 도는 움직임을 적게 셀 수 있으며, 맵매칭이나 보정된 스포츠 알고리즘이 아니다.

표시되는 궤적은 최대 **2048점 / 64구간**만 유지하며, 각 구간을 끝점은 보존한 채 따로 솎아 낸다. 필요하면 오래된 구간부터 지운다. 지오메트리는 서로 다른 구간을 잇지 않는다. 이것은 고정된 미터 오차 보장이 없는 개략적 미리보기이며, GPX와 SQLite는 전체 표본을 유지한다. 재시작하면 가장 최근에 기록된 8192행을 같은 한도로 줄여 미리 보여 준다. 계획 경로도 비슷하게 단순화하지만, 구간이 >64개인 가져오기는 조용히 잇지 않고 거부한다. GPX 한도는 10 MiB, 100000점, 64구간, 깊이 32다. DTD/엔티티, 잘못된 XML, 유효하지 않은 좌표, 빈 파일, 잘못된 구간 중첩은 거부한다. GPX `<rte>`와 여러 `<trk>/<trkseg>`를 지원한다. 웨이포인트만으로는 경로가 아니다.

## 지도, 라이선스, 오프라인 배포

MapLibre가 렌더러다. 일반 시작은 이제 Liberty 거리 스타일, 라벨, 건물, 도로, 공원, 물을 갖춘 **OpenFreeMap이 호스팅하는 OpenStreetMap 데이터**를 쓴다. API 키나 계정이 필요 없다. 내장된 가상의 CC0 픽스처는 `--demo`만 주거나 명시적으로 `--map offline`을 줄 때만 쓰며, 내비게이션에 쓰면 안 된다. 북쪽이 위다. WGS84 경도/위도를 Web Mercator로 투영하며, 극단적인 극지방 위도는 뷰포트 범위로 고정한다. 확대 수준은 2–19로 제한된다. 위치 표시, 궤적 선, 경로 선은 화면에서 일정한 크기를 유지한다. 경로 계산, 회전 안내, 경로 재탐색, 고도 분석, Komoot 연동은 이 마일스톤 범위 밖이다.

```sh
./scripts/run.sh --demo --map online  # Real streets; simulated GPS/video, labelled REPLAY
./scripts/run.sh                     # Real streets; read-only live GPS adapter
./scripts/run.sh --demo              # Fully offline fictional fixture
```

`--map online|offline`은 내장 기본 지도를 명시적으로 고르며 `--map-config` / `ARGOS_MAP_CONFIG`보다 우선한다. `--map`이 없으면 데모가 아닌 실행은 사용자 지도 설정이 있으면 그것을, 없으면 OpenFreeMap을 쓴다. `--demo`만 주면 확실히 오프라인으로 남도록 사용자 설정을 무시한다. 기본 지도 선택은 GPS/영상 소스를 고르거나 다시 설정하지 않는다.

### 소스와 서비스 기록

| 항목 | 내장 온라인 기본 지도 |
| --- | --- |
| 스타일 엔드포인트 | `https://tiles.openfreemap.org/styles/liberty` |
| 데이터 / 렌더링 | OpenStreetMap → OpenMapTiles 벡터 스키마 → 네이티브 MapLibre Qt |
| 호스팅 / 소스 | [OpenFreeMap](https://github.com/hyperknot/openfreemap). 전 세계 커버리지이며, OSM의 완성도에 좌우된다 |
| 업데이트 | 제공자는 매주 전 지구 데이터를 생성한다고 밝힌다. 이 앱은 지도 데이터 날짜를 보장하지 않는다 |
| 좌표 | WGS84 경도/위도, Web Mercator 표시. GPS 거리는 미터로 유지된다 |
| 출처 표시 | 링크가 걸린 OpenFreeMap, © OpenMapTiles, © OpenStreetMap contributors를 표시한다. OSM 데이터는 ODbL을 따른다 |
| 요청 / 한도 | 뷰포트에 필요한 리소스만 요청한다. 제공자는 현재 API 키나 요청 한도가 없다고 밝힌다. 대량 다운로드 없음 |
| 캐시 / 장애 | 32 MiB 메모리 캐시. 영구 오프라인 영역 없음. 사용 불가 상태와 Retry를 표시하고, 기록은 계속된다 |
| GPS 오버레이 | 설정된 소켓의 실시간 fix, 또는 명시적으로 표시된 결정론적 재생. 맵매칭 없음 |

스타일, TileJSON, 벡터 타일, 글리프, 스프라이트를 위해 `tiles.openfreemap.org`로의 HTTPS를 허용한다. 제공자가 리소스 호스트를 바꾸면, 제한된 환경에서는 그 호스트들도 승인해야 한다. 배포 전에 제공자의 서비스/라이선스 변경을 확인한다. 지도 데이터는 불완전하거나 오래되었을 수 있으며, 지도는 turn-by-turn 내비게이션을 제공하지 않는다.

다른 제공자나 오프라인 영역을 쓰려면, 의도한 용도를 허락하는 제공자에게서 호환되는 **MapLibre style v8과 참조하는 모든 리소스**를 얻거나, 적절한 라이선스의 원본 데이터로 데이터셋을 만든다. `config/map.example.json`을 무시되는 `config/map.local.json`으로 복사하고, 필요한 출처 표시와 함께 전체 로컬 파일 또는 HTTPS 스타일 URL을 넣는다.

```sh
cp config/map.example.json config/map.local.json
# Edit style_url and attribution locally. Do not put keys in Git or shell arguments.
ARGOS_MAP_CONFIG="$PWD/config/map.local.json" ./scripts/run.sh
```

여기서 설정한 출처 표시와 MapLibre가 보고하는 출처 표시가 지도 바닥글에 표시된다. OpenFreeMap, OpenMapTiles, OpenStreetMap 이름은 각자의 공식 출처 표시 페이지로 링크된다. 다른 제공자의 텍스트는 이스케이프된다. 이 링크를 탭하면 시스템 브라우저가 열린다. 배포 전에 사용자 제공자의 요구 사항, 즉 저작권 문구, 보이는 링크/로고, 글꼴/스프라이트 라이선스, 타일 사용 한도, 계정 약관, 캐싱, 오프라인 재배포, 필수 업데이트를 확인한다. 다른 링크/로고를 요구하는 제공자는 UI 작업이 더 필요하다. 문서화되지 않은 Google 엔드포인트를 쓰거나 공개 OpenStreetMap 타일 서비스에서 대량 다운로드하지 않는다. 대량 다운로더는 들어 있지 않다.

재현 가능한 로컬 배포 방법은 `style.json`, 타일 피라미드(적절히 PBF/PNG), 글리프 범위, 스프라이트 JSON/PNG, 그리고 GeoJSON이 있다면 그것까지 담은 디렉터리를 준비하는 것이다. 스타일, TileJSON, 스프라이트, 글리프, 타일 URL을 **모두** 복사한 패키지를 가리키도록 고친다. 템플릿을 쓰는 소스는 디렉터리를 루프백에서만 서빙한다. 원격 절대 URL이 저절로 오프라인이 되지는 않는다.

```sh
# Obtain/build the licensed region package separately; this repository does not supply one.
python3 -m http.server 8765 --bind 127.0.0.1 --directory "$HOME/maps/region"
# Set style_url to http://127.0.0.1:8765/style.json in map.local.json,
# and resource URLs to that same loopback package. In another terminal:
ARGOS_MAP_CONFIG="$PWD/config/map.local.json" ./scripts/run.sh
```

간단한 루프백 서버는 명시적인 개발/로컬 패키지용 프로세스이며, 설치된 서비스가 아니다. 운영 엣지 서비스를 설정하지 않는다. 완전히 파일 기반인 소스에는 절대 `file:///...` 리소스 URL을 쓴다. 내장 데모가 전부 파일/리소스 기반인 지도가 동작함을 보여 준다. 지역 데이터 생성, 소스별 스타일 변환, 타일 서버 운영, MBTiles/PMTiles 변환, 지역 패키징 도구/데이터는 **포함되지 않았고 검증되지 않았다**. 스타일만 복사해서는 오프라인으로 쓸 수 없다.

렌더러는 **32 MiB 인메모리 타일 데이터베이스 캐시**를 쓰며, 영구 온라인 캐시나 대량 다운로드가 없다. 이것은 캐시 예산일 뿐, 프로세스/GPU 메모리 전체의 상한이 아니다. 뷰포트 타일/렌더 리소스와 가져온 지오메트리가 메모리를 더 쓴다. 지역 소스의 복잡도, 소스 개수, 큰 래스터 타일, GPU 할당은 여전히 Pi에서 측정해야 한다. 2D 주행에 필요한 레이어만 요청한다. 지도 데이터가 없거나 실패하면 Retry가 있는 오류를 표시하고, GPS와 기록은 계속된다. 제공자 URL과 자격 증명은 애플리케이션 지표에 들어가지 않는다. URL 키가 새지 않도록 네이티브 제공자 진단 문자열은 숨긴다. 로컬 설정, 기록, 내보낸 파일, 검토하지 않은 로그는 비공개로 다루며, Git에서 무시된다.

## 검증과 장치 확인

`ctest --test-dir build --output-on-failure`, 그래픽 세션에서 `python3 tests/integration.py`, 그리고 (Xvfb와 xdotool을 설치한 상태에서) `xvfb-run -a -s '-screen 0 1024x768x24' python3 tests/map_ui.py`를 실행한다. 테스트는 무시되는 `results/` 아래 격리된 디렉터리를 쓴다. `tests/map_ui.py`는 활성 합성 Camera/Back 세션을 거치며 실제 마우스 컨트롤과 기록을 확인하고, 제공자 장애와 안정된 정지 상태 렌더링도 확인한다. 실제 멀티터치는 시뮬레이션하지 않는다.

`python3 scripts/benchmark.py`는 이제 기준선, 정지, 움직이는 재생, 백만 점 표시 미리 불러오기, 기록, 기록 중 카메라 전환 10회, 영상을 다룬다. 기본값은 기준선 300 s, 연속 단계마다 600 s다. 전환 단계는 10주기를 모두 마치면 끝난다. 짧은 기능 측정은 `--baseline-seconds 2 --phase-seconds 30`이다. 단계마다 자기 트랙 디렉터리가 있으며 시작 시간이 포함된다. 프로세스 CPU 100%는 코어 하나, 시스템 CPU 100%는 모든 코어다. 출력에는 RSS, GUI 타이머 지연, CPU 렌더 시간, 표시 간격(의도한 유휴 포함), GStreamer 싱크 카운터(업스트림 손실 전부는 아님)가 들어간다. MapLibre는 지도 프레임 드롭 카운터를 노출하지 않는다. 선택 사항인 `ARGOS_POWER_MICROWATTS_PATH=/sys/.../power1_input`은 알려진 센서를 샘플링한다. 전력/온도 센서가 없으면 0이 아니라 null이 나온다. 보드 전력 센서가 없으면 외부 전력계가 필요하다. 클라우드 소프트웨어 렌더링 수치를 Pi 전력/성능과 비교하지 않는다.

마일스톤을 배포하기 전에 확인한다.

1. Pi에서 깨끗한 ARM64 빌드, Wayland/V3D 렌더러 선택, 800×480 패널 방향. 실제 터치에서 모든 컨트롤과 한/두 손가락 제스처, 특히 이동하면 따라가기가 멈추고 Recenter가 이를 되돌리는지.
2. 실제 발행자 소유, 타임스탬프/단위, 소켓 권한, stale/무효 fix, 연결 끊김/재연결, 정지 상태와 주행 중 예상되는 GPS 잡음. 시리얼 장치 경합이 없는지 확인한다.
3. 원본 피드와 대조한 전체 표본 수, 구간, GPX. 실제 저장소에서 충돌/재부팅과 디스크 부족 오류를 시험한다. 복구된 라이드는 interrupted여야 하고, 그다음 새 Start가 새 트랙을 만들어야 한다.
4. 선택한 Jetson 코덱으로 실제 Camera/Back과 50주기. 파이프라인/디코더 해제, GPS 표본 연속성, 현실적인 중계/기록 부하에서의 UI 지연. 기존 서비스 설정을 모두 보존한다.
5. 외부 네트워크를 끈 오프라인 영역. 모든 글리프/스프라이트/타일 사용 가능, 출처 표시 정확, 패키지 범위 밖에서 명확한 사용 불가 상태, GPS 기록 지속.
6. 대상 하드웨어에서 모든 벤치마크 단계와 실제 영상 실행을 반복한다. 작업 부하/버전 메타데이터, 온도, 가능하면 전력, RSS, 업스트림 중계 처리량을 함께 기록한다. 클라우드 테스트로부터 더 낮은 전력이나 검증된 Pi 성능을 주장할 수 없다.
