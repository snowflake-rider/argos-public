# 운영

**한국어** · [English](OPERATIONS.en.md)

## 서비스 소유

- 기준 프로젝트: `~/Dropbox/Argos/argos-osrm`.
- Compose 프로젝트/컨테이너: `argos-osrm` / `argos-osrm-osrm-1`.
- 환경: 이 프로젝트의 `.env`.
- 지도 릴리스: 이 프로젝트의 `data/releases/south-korea-09dde8629b9d5fd2/`.
- Mac HTTP: `127.0.0.1:15000`, 컨테이너 HTTP: 포트 5000.
- SSH 터널 없음: 2026-10-12에 맵매칭이 Mac으로 옮겨 가고 Pi iPhone API가
  경로 계산을 멈추면서 OSRM LaunchAgent 두 개를 제거했다.
- 이미지 보관본과 SHA-256 체크섬: 이 프로젝트의 `artifacts/images/`.
- 빌드 소스/중간 산출물: 이 프로젝트의 `data/build/`.
- 매처: Mac `argos-ingest` 컨테이너의 `argos_ingest/matcher.py`.

아래에서 Pi 매처 서비스나 터널을 언급하는 절은 이전 배포를 기록한 것이다.

## 지도 업데이트

1. `bash build-korea.sh "$PWD/data/build/NEW-RELEASE"`로 새 디렉터리에 빌드한다.
   빌드 소스, 이미지, 프로필은 고정되어 있다. 소스나 OSRM 버전을 의도적으로
   바꿀 때는 이들을 함께 갱신한다.
2. `runtime/SHA256SUMS`와 매니페스트를 확인하고, 런타임을 `data/releases/` 아래
   새 릴리스 디렉터리에 복사한다. 이전 릴리스는 계속 쓸 수 있게 둔다.
3. 쓰지 않는 루프백 포트에서 별도의 후보 컨테이너를 띄우고
   `node verify.mjs local PORT`로 확인한다. 고정한 이미지의 호환성을 확인한다.
4. Compose `.env`가 새 릴리스를 가리키게 하고 `make up`을 실행한다. `argos-ingest`의
   매처는 엔진이 재시작하는 동안 재시도한다.
5. `make verify`를 실행한 다음, `argos-ingest` 로그에서 새 매칭을 확인한다.

일회성 `activate-remote-matcher.sh` 마이그레이션 도우미는 2026-10-12에
제거했다. 이 도우미는 이제 존재하지 않는 Pi 매처를 설치했다. 맵매칭은
이제 Mac의 `argos-ingest`에서 돈다.

## 마이그레이션과 롤백 기록, 2026-10-11

Pi에서 Mac으로의 마이그레이션은 태그 `shared-mac-20261011T173126`로
완료되었다. 두 Pi 모두 Mac을 대상으로 한 라우팅과 네이티브 C 매처 재생을
통과했다. 각 재생은 `--offline`과 함께 격리되고 표시된 100행짜리 합성 픽스처를
썼다. 결과는 매칭 창 3개, 저신뢰 거부 1개, 추론된 점 250개였다. 합성 데이터는
운영 NATS에 발행하지 않았다.

각 Pi는 이전 서비스 파일과 매칭 상태 스냅샷을
`~/.local/share/argos-backups/osrm-to-mac/shared-mac-20261011T173126/`에 보관한다.
예전 Mac-to-Pi 포워드를 포함한 원래 마이그레이션 근거 전체는
이 프로젝트의 `validation/shared-mac-20261011T173126/`에
남아 있다.
그 디렉터리는 과거 근거이며, 현재 Mac 배포 파일은 여기에 있다.
마이그레이션 중 소스/발행자 데이터베이스 식별자는 보존되었다. 두 Pi 모두 GPS가
fix를 잡지 못한 상태였고, pi2304 UWB는 OSRM 전환 전부터 이미 stale이었다.

Pi 로컬 OSRM으로 되돌리려면 먼저 Mac OSRM LaunchAgent 두 개를 언로드해
Pi 포트를 비운다. pi0805에서는 저장해 둔 매처 유닛을 복원하고, systemd를
다시 읽고, 보관해 둔 로컬 OSRM과 매처 서비스를 활성화·시작한다. pi2304에서는
추가했던 매처를 비활성화하고 나중에 다시 시도할 수 있게 상태를 보존한다. 예전
`com.argos.osrm-tunnel` 에이전트도 Mac 포트 15000에 바인딩하므로, 이를 복원하기
전에 Mac 컨테이너를 멈춘다. 서비스 롤백에는 데이터베이스 복원이 필요 없다.

폴더 이전만 되돌리려면, 이전 Compose 파일이 `runtime/backups/` 아래 로컬 이전
백업에 보관되어 있다. 같은 프로젝트, 이미지, 지도, 엔드포인트를 쓴다.
Pi 유닛과 터널은 Mac 프로젝트 디렉터리와 무관하다.

## Dropbox 이전

활성 지도, 원래 빌드 디렉터리, 로컬 설정과 상태를 2026-10-11에 이 프로젝트로
옮겼다. 예전 Mac 경로에는 이제 심볼릭 링크가 있으므로, 별도의 외부 사본을
갖고 있지 않다. Compose 바인드 마운트는 여기 있는 지도를 직접 가리킨다.
LaunchAgent 파일도 여기 있으며, macOS는 필요한 시스템 디렉터리의 심볼릭 링크를
통해 이를 읽는다. macOS는 CloudStorage로의 백그라운드 로그 파일 쓰기를 막으므로
SSH는 시스템 로깅을 쓴다. `make snapshot-logs`는 macOS 개인정보 보호 권한을
바꾸지 않고 진단 정보를 프로젝트에 저장한다.

`make backup-image`는 고정한 이미지를 정확히 그대로 내보내고 보관본을 확인한다.
`make restore-image`는 이미지를 불러오기 전에 SHA-256을 확인한다. 복원에는
Docker가 필요하다. Pi 연결에는 대상 Mac에 기존 SSH 신원, known hosts,
Tailscale 접근도 있어야 한다. 이 계정 자격 증명은 이 프로젝트로 복사하지 않는다.
`~/Dropbox/Argos/` 아래 다른 곳에 있는 과거 마이그레이션 근거는 이미 Dropbox에
있다.

Dropbox 동기화는 서비스 상태와 무관하다. 마이그레이션 확인은 로컬 파일과 실제
라우팅을 점검할 뿐, 클라우드 동기화가 끝났다고 주장하지 않는다.
