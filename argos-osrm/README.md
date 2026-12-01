# Argos OSRM

**한국어** · [English](README.en.md)

대한민국 자전거 경로 탐색과 맵매칭을 Mac에서 pi0805와 pi2304에 제공한다.
`~/Dropbox/Argos/argos-osrm`에 있는 독립 OSRM 프로젝트다.

```sh
cd ~/Dropbox/Argos/argos-osrm
make up
make status
make verify
```

Mac 엔드포인트는 **http://127.0.0.1:15000**이다. 이 Mac의 프로그램만 이를 쓴다.
`argos-ingest` 맵매처와 중앙 API다. Pi 두 대의 SSH 터널은 2026-10-12에 제거했다.
OSRM 엔진과 전국 그래프는 Mac에서만 돈다. 2026-10-12부터는 맵매칭도 Mac에서 돈다.
`argos-ingest` 컨테이너가 저장된 원본 GPS를 읽어 이 엔진에 직접 묻는다
(`mac-server/ingest/MATCHED.md`). Pi 센서 스트림과 Pi iPhone API는 더 이상 OSRM에
접속하지 않는다.

```text
Pi C client -> Pi localhost:15000 -> SSH/Tailscale -> Mac localhost:15000
                                                          |
                                                   OSRM container
```

컨테이너는 검증된 ARM64 OSRM v26.10.0 이미지를 대한민국 MLD 그래프와
`bicycle-no-transit` 프로필로 쓴다. 메모리 한도는 4 GiB, CPU 코어는 4개다. Mac
루프백에만 공개한다. Docker 엔진이 시작되면 Docker가 컨테이너를 다시 띄운다. 경로
탐색을 쓰려면 Mac이 깨어 있고 Docker가 실행 중이어야 한다. 장애 중에도 Pi는 원본
GPS를 계속 보내고, Mac 맵매처는 OSRM이 응답할 때까지 같은 측위 쌍을 다시 시도한다.
전달된 GPS 기록은 Mac PostgreSQL이 저장한다.

## 로컬 설정

`make`는 이 프로젝트의 `.env`를 읽으며, 이 Mac에는 이미 설정되어 있다. Git만으로
복원한다면 `.env.example`을 `.env`로 복사한다. 맵매처와 중앙 API는 Mac 포트 15000을
기대한다.

OSRM 프로젝트의 모든 자산은 이 Dropbox 폴더에 있고, 다음 동기화를 기다린다.

| 경로 | 내용 |
| --- | --- |
| `data/releases/south-korea-09dde8629b9d5fd2/` | 사용 중인 지도, 약 2.2 GiB |
| `data/build/south-korea-261009-bicycle/` | 원본 PBF, 빌드 중간 산출물과 보고서, 약 6.2 GiB |
| `artifacts/images/` | 압축한 고정 Docker 이미지, 체크섬과 메타데이터 |
| `.env` | 프로젝트 기준 상대 지도 경로를 쓰는 Compose 설정 |
| `runtime/` | 로그 스냅샷, 테스트, 배포 백업 |
| `validation/` | 생성된 API·배포 검증 자료 |

이렇게 생성된 산출물과 로컬 설정은 Git에서 제외하지만 Dropbox는 계속 동기화한다.
[지도 매니페스트](docs/map-manifest.json)가 출처를 기록하고, 서빙 디렉터리의
`SHA256SUMS`가 그래프 전체를 검증한다. 예전 Mac의 data/cache/config 경로는 호환을
위해 이 프로젝트로 심볼릭 링크되어 있다.

이 Mac에는 고정된 로컬 이미지 `argos-osrm-raspios:local`이 이미 있고, `compose.yaml`이
변하지 않는 이미지 ID로 이를 고른다. 공개 레지스트리 의존성이 아니라 로컬 이미지다.
Docker가 설치된 다른 Mac에 Dropbox가 이 폴더를 동기화한 뒤에는 `make restore-image`로
보관된 이미지를 복원하고 `make up`을 쓴다. Git만으로는 이미지나 지도가 들어 있지 않다.
Docker 엔진은 자체 작업 저장소를 따로 두고, 옮길 수 있는 이미지 보관본은 Dropbox에 있다.
경로를 제공하는 동안에는 이 프로젝트를 오프라인으로도 쓸 수 있게 둔다.

## 명령과 유지보수

- `make logs`는 범위를 제한한 컨테이너 로그를 보여 주고, `make stop`은 경로 탐색을 멈춘다.
- `make snapshot-logs`는 컨테이너 로그를 `runtime/logs/` 아래에 저장한다.
- `make verify`는 도시 6곳, 자전거 경로 5개, 합성 매칭 하나를 점검한다.
- `make test-profile`은 아주 작은 합성 지도를 빌드해 자전거 통행 가능 여부를 점검한다.
- `make build-map`은 고정된 전국 그래프를 `data/build/` 아래에 빌드한다. RAM이 최대
  6 GiB 필요하고 Docker, curl, jq, Node.js가 있어야 한다. 새 지도를 활성화하지는 않는다.
- `make backup-image`는 고정 이미지를 `artifacts/images/`에 저장하고 체크섬을 만든다.
- `make restore-image`는 그 보관본을 검증해 Docker로 가져온다.

서비스 담당, 지도 변경, 이전 기록은 [운영과 롤백](docs/OPERATIONS.md)을 본다. 이
엔진을 쓰는 맵매처는 Mac의 `argos-ingest` 안에서 돌며, 그 정책은
[mac-server/ingest/MATCHED.md](../mac-server/ingest/MATCHED.md)에 정리되어 있다.

## GPS 픽스처와 비교

네이티브 Pi 맵매처 테스트용 합성 일산 100점 픽스처를 여기서 생성한다. 버전 관리되는
원본은 JSON이다. `argos-pi/jetstream/build/fixtures/` 아래의 SQLite 파일은 생성된
테스트 입력이고, 생성기는 이미 있는 파일을 덮어쓰지 않는다.

```sh
node make-gps-fixture.mjs pi0805 --from-json
node make-comparison.mjs
node --test tests/fixture.test.mjs
```

`--from-json` 없이 실행하면 이 Mac의 자전거 그래프로 픽스처를 다시 생성한다.
`make-comparison.mjs`는 [픽스처 README](../argos-pi/src/fixtures/README.md)에 설명된
재생 결과로 `validation/ilsan-gps-comparison.html`을 만든다. `tests/preview.cjs`의
브라우저 점검에는 Mac에 Playwright가 있어야 한다. 픽스처는 합성 데이터임을 표시해
두었고, 실제로 기록한 GPS 데이터는 들어 있지 않다.

지도 저작자 표시: OpenStreetMap contributors, ODbL 1.0. 추출은 Geofabrik.
프로필은 자전거가 다닐 수 있는 도로, 길, 자전거를 끌고 가는 구간을 허용하고 철도·페리
이동은 제외한다. OSRM 기하 정보는 추론한 것이며, 복원한 GPS가 아니다.
