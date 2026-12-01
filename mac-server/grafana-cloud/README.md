# Grafana Cloud 비공개 PostgreSQL 연결

**한국어** · [English](README.en.md)

대상 스택: https://argos.grafana.net (ID `1861261`).

2026-10-10에 배포하고 검증했다. 대시보드를 연다:

https://argos.grafana.net/d/argos-pi-data-flow

대시보드는 15초마다 새로 고쳐지며, 폰이나 컴퓨터에서 Grafana Cloud에 로그인하면 볼 수
있다. 보는 사람에게 Tailscale은 필요 없다.

Compose 서비스는 기존 PostgreSQL Docker 네트워크에서 Grafana 공식 PDC 에이전트를 돌린다.
`PermitRemoteOpen=postgres:5432`는 SSH 터널을 그 데이터베이스 엔드포인트로만 제한한다.
호스트 포트는 하나도 공개하지 않는다. 클라우드 쿼리가 동작하려면 Mac, Docker, 인터넷
연결이 계속 살아 있어야 한다.

PDC 서명 토큰은 요청대로 Dropbox 안의 `mac-server/grafana-cloud/.secrets/pdc.env`에
모드 0600(상위 디렉터리 0700)으로 저장한다:

```text
GCLOUD_PDC_SIGNING_TOKEN=<PDC signing token>
```

시작과 확인:

```sh
docker compose -f mac-server/grafana-cloud/compose.yaml config --quiet
docker compose -f mac-server/grafana-cloud/compose.yaml up -d
docker compose -f mac-server/grafana-cloud/compose.yaml logs --tail=50 pdc
```

Cloud PostgreSQL 데이터 소스 설정:

- 이름: `Argos PostgreSQL`, 클라우드 UID: `bg0sywtq5l340e`.
  가져오기(import) JSON이 이 데이터 소스를 묻는다.
- 호스트: `postgres:5432`, 데이터베이스: `argos`, 사용자 이름: `grafana_reader`.
- 기존 비밀번호: `~/.config/argos/grafana/grafana.env`의 `ARGOS_GRAFANA_DB_PASSWORD`.
  `python3 mac-server/grafana-cloud/setup-db-role.py`가 역할을 만들거나 고친다.
- PDC: 스택의 기본 private data source network.
- PostgreSQL 18(UI 버전 선택기: `15+`), TimescaleDB 활성화.
- 최대 열린 연결 수: 5, 최대 수명: 300초. Cloud가 저장한 값이다.
- PostgreSQL은 현재 TLS가 꺼져 있다. Cloud에서 에이전트까지 구간은 PDC SSH로 암호화되고,
  에이전트에서 PostgreSQL까지 구간은 로컬 Docker 네트워크 안에 머문다.

기존 역할은 기본으로 읽기 전용 트랜잭션을 쓰고, 문장 타임아웃 15초와 연결 10개 제한이
있다. 데이터베이스 소유자를 대시보드 연결로 쓰지 않는다.

Grafana 대시보드 JSON 가져오기 폼으로 `pi-data-flow.json`을 가져온 뒤
`Argos PostgreSQL`을 선택한다. 대시보드 UID `argos-pi-data-flow`가 유지된다.
클라우드 사본은 두 stat 카드에 문자열 필드를 명시적으로 포함하고, 클라우드 전용 폰 접속
안내를 담고 있다. 다섯 쿼리 패널을 모두 확인한다.
대시보드에는 수신 모니터링 쿼리가 들어 있으며, 가져오는 동안 저장된 행을 올리지는 않는다.
쿼리를 실행하면 그 결과가 Grafana Cloud로 보내진다.

터널은 `docker compose -f mac-server/grafana-cloud/compose.yaml down`으로 멈춘다.

참고: https://grafana.com/docs/grafana-cloud/observe-and-act/connect-externally-hosted/private-data-source-connect/configure-pdc/

## 주행 보기 대시보드

[Argos rides](https://argos.grafana.net/d/argos-rides/argos-rides)는 모든 데이터 쿼리와
두 쿼리 변수에 `app.rides`를 쓴다. 이식 가능한 가져오기 파일:
[`rides.json`](rides.json), UID `argos-rides`, 기존 읽기 전용 `Argos PostgreSQL` 데이터
소스를 쓴다. 2026-10-12에 추가했다.

- **Rider / Session:** 하나, 여럿 또는 All을 고른다. 시간 범위는 주행 시작 날짜를
  고르며, 지도는 선택한 각 주행을 통째로 보여 준다. 기본값: All, 최근 30일,
  Asia/Seoul, 1분마다 새로 고침.
- **Selected rides:** 서로 다른 세션 수와 라이더 수, 원시 행 수와 맵매칭된 행 수.
- **Rides:** 세션마다 요약 한 행. 시작/종료, 점 개수, 지도가 고른 GPS 소스와 경로 상태를
  담는다. Session 링크를 누르면 그 주행만 따로 연다.
- **Session maps:** 반복되는 Geomap으로, 한 줄에 두 개씩 선택한 세션마다 지도 하나를
  둔다. 각 지도에는 좌표로 계산한 속도 색, 파란 경로, START/FINISH 표시가 있다. 보기에
  들어오는 새 세션은 새로 고치면 나타난다.
- **Ride GPS points:** 선택한 세션의 최신 5,000행. 좌표 없는 행과 원시·맵매칭 점을
  모두 포함한다. Null 값은 0으로 바뀌지 않고 값 없음으로 남는다.

**GPS type**은 원시 좌표와 맵매칭 좌표 중 하나를 고른다. **GPS source**는 Auto,
Pi only, iPhone only 중 하나를 고른다. Auto는 짝지어진 폰에 선택한 종류의 시각 있는
좌표가 있으면 폰을, 없으면 Pi를 우선한다. 지도는 기기를 잇거나 원시 체인과 매칭 체인을
섞지 않는다. 이 선택기는 지도와 요약의 지도 상태 열에만 영향을 주며, 행 수와 GPS 표에는
저장된 모든 행이 그대로 들어간다.

좌표에는 측정 시각과 유효한 위도/경도가 있어야 한다. 이 뷰는 정확도나 fix 품질 필드를
노출하지 않으므로, 이 대시보드는 그것으로 거른다고 주장하지 않는다. 지도 소스 선택은 예전
rider-stats 거리 계산보다 의도적으로 단순하다. 연속한 구간 중 하나라도 0 이하이거나,
10초를 넘거나, 72 km/h보다 빠르면 경로선을 숨긴다. 점은 계속 보이고, 요약이 선이 없는
이유를 설명한다. `app.rides`에 행이 없는 세션은 목록에 나오지 않는다.

`grafana_reader`로 한 첫 검증: 세션 4개, 라이더 2명, 원시 행 4,504개, 매칭된 행 0개.
지도에는 시각 있는 좌표가 각각 7, 910, 1,776, 1,785개 들어 있고, 나머지 26행은 좌표가
없다. 모든 패널/변수 쿼리, 빈 선택, Pi/폰/매칭 필터가 통과했다. 읽기 전용 픽스처로 간격,
중복 타임스탬프, 점프가 선을 숨기는 것을 확인했다. 데이터베이스나 센서 서비스는 바꿀
필요가 없었다.

복구용 내보내기와 쿼리 검증:
`~/.local/state/argos/grafana-cloud/rides-view-20261012/`.

Grafana Cloud에서 확인한 것: 반복 지도 네 개 모두, 단일 세션 선택, KHS 라이더 필터, 빈
매칭 GPS 선택. rider-stats 대시보드에는 이제 **Rides · session maps** 링크가 있고, 그
쿼리는 그대로 유지했다. 게시한 뒤에도 두 Pi 모두 새 GPS 점을 계속 보냈다.
최종 클라우드 내보내기의 패널 SQL과 지도 설정은 `rides.json`과 일치한다.
스크린샷: `../records/grafana-cloud/rides-view-overview-20261012.png`,
`../records/grafana-cloud/rides-session-maps-20261012.png`.

참고: [Grafana Geomap](https://grafana.com/docs/grafana/latest/visualizations/panels-visualizations/visualizations/geomap/).

## 라이더 통계 대시보드

`rider-stats.json`은 같은 데이터 소스를 쓰는 두 번째 대시보드다. 라이더별 합계, 일별 거리,
주행별 평균 이동 속도, 주행 표, 그리고 선택한 세션의 GPS 지도, 속도 프로필, GPS 정보를
보여 준다.
같은 방법으로 가져온다(Dashboards → New → Import → 파일 업로드 → `Argos PostgreSQL`
선택). 대시보드 UID `argos-rider-stats`가 유지된다.

2026-10-12에 Grafana Cloud로 가져와 확인했다:
https://argos.grafana.net/d/argos-rider-stats/argos-rider-stats

네 패널 모두 기존 `Argos PostgreSQL` 데이터 소스로 데이터를 돌려주었다. 2026-10-11
19:00 KST 날짜의 두 주행은 측정한 주행이 아니라 명시적으로 합성한 데모 기록이다
(`details.synthetic=true`, `details.is_demo=true`). 둘 다 처음에는 4.88 km, 9.9 km/h로
나왔다. 주행 표에는 LJH의 21초짜리 앱 세션도 나왔다. 쓸 수 있는 폰 점이 하나뿐이라 거리를
계산할 수 없지만, 현재 쿼리는 이 경우 0 km와 `no GPS`를 표시한다.
현재 쿼리는 데모 기록을 합계에 포함한다. 저장된 기본값은 Asia/Seoul 기준 최근 30일,
5분마다 새로 고침이다. 첫 스크린샷:
`../records/grafana-cloud/rider-stats-20261012.jpg`.

2026-10-12 사용자의 요청으로, KHS의 기존 합성 점 1,776개를 거리와 이동 속도가 모두 10%
늘도록 조정했다. 합성 경로를 공간적으로 늘리고 속도와 진행 방향 값을 갱신했으며, 점 ID,
측정/수신 시각, 주행 소속, 합성 표시는 그대로 두었다.
Grafana는 이제 KHS를 **5.37 km / 10.9 km/h**로, LJH를 그대로 **4.88 km / 9.9 km/h**로
보여 준다. 네 쿼리 모두와 진행 중인 Pi 수신을 확인했다.
주행에 연결된 나머지 GPS 1,792행과 세 세션 모두는 바뀌지 않았다.
갱신된 대시보드 스크린샷: `../records/grafana-cloud/rider-stats-khs-plus10-20261012.jpg`.

아래 정리 뒤 세션 수는 pi0805: 1, pi2304: 1이며 둘 다 데모 주행이다.
2026-10-12 사용자의 요청으로 LJH의 21초짜리 앱 세션
`25cec46c-5e0c-4fed-abee-5252015ab4ff`를 백업한 뒤 삭제했다. 그 GPS 7행과 텔레메트리
13행은 `session_id=NULL`로 남겼고, 다른 모든 필드와 데모 GPS 3,561행은 바뀌지 않았다.
이제 Grafana와 Beekeeper 모두 세션 두 개를 보여 주며, 두 Pi의 새 GPS 수신도 확인했다.
복구 백업과 보호된 복원 SQL:
`~/.local/state/argos/database-maintenance/remove-ljh-short-session-20261011T190948Z/`.
스크린샷: `../records/grafana-cloud/sessions-demo-only-20261012.png`.

Beekeeper는 예전에 `Updated 3 hours ago` 상태로 오래된 세션 다섯 개를 보여 주었는데,
새로 고치자 짧은 세션을 지우기 전 당시의 세 개가 나왔다. KHS +10% 백업, 보호된
갱신/복원 SQL, 검증 자료는
`~/.local/state/argos/database-maintenance/khs-demo-plus10-20261011T190319Z/`에 비공개로
보관한다.

2026-10-12부터 합계, 일별 거리, 평균 속도, 주행 표는 패널마다 haversine 공식을 반복하지
않고 PostGIS 뷰 `app.ride_paths`를 읽는다. 수치는 바뀌지 않았다(KHS 6.63 km / 8.9 km/h,
LJH 4.88 km / 9.9 km/h). 거리는 한 주행에서 측정된 연속 GPS fix 사이 간격의 합이며,
10초를 넘는 간격과 72 km/h보다 빠른 점프는 무시한다. 평균 이동 속도는 1.8 km/h 이상으로
움직인 시간만 센다. 각 주행은 GPS 소스 하나만 쓴다. 짝지어진 폰에 데이터가 있으면 폰을,
없으면 Pi를 쓴다. 네 쿼리 모두 2026-10-12에 읽기 전용 `grafana_reader` 역할로 실행했다.

### 세션 GPS 지도와 속도 프로필

2026-10-12에 기존 클라우드 대시보드에 추가했다. **세션** 드롭다운은 시작 시각이 대시보드
시간 범위 안에 있는 끝난 주행을 라이더, KST 시작 시각, 짧은 세션 ID와 함께 보여 준다.
이것이 새 쿼리 패널 세 개를 제어하며, 원래 네 패널은 여전히 대시보드 시간 범위 안의 모든
주행을 비교한다. 설명 텍스트 패널이 이 차이를 드러낸다. 저장된 기본 선택은 KHS의 19:00
주행이다. 사용자의 요청으로 세션 드롭다운, 안내문, GPS 정보, 지도 툴팁에서 합성/데모
분류를 뺐다. 데이터베이스 안의 출처 표시는 그대로 남아 있다.

- **선택 세션 · GPS 경로**: 좌표로 계산한 구간 속도로 색을 입힌 원시 GPS 점, 경로선,
  START/FINISH 표시가 있는 OpenStreetMap.
  지도는 선택한 데이터에 맞춰 자동으로 맞춰진다. 한 번에 세션 하나와 GPS 소스 하나만
  보여 주며, 주행 합계와 같은 폰 우선 규칙을 쓴다.
- **선택 세션 · 경과 시간별 속도**: 주행 시작 뒤 경과 분에 대한 속도.
  XY 차트를 써서 대시보드가 30일을 다루는 동안에도 30분짜리 주행을 읽기 쉽게 한다. 정지
  구간도 포함하므로 평균 이동 속도 차트가 아니다. 잘못된 구간은 null이고, 차트는 간격을
  잇지 않고 점으로 그린다.
- **선택 세션 · GPS 정보**: 라이더, GPS 소스, 쓸 수 있는 점 개수, 첫/마지막 GPS
  타임스탬프, 간격/점프 개수, 경로선 상태.

좌표가 유효하고 fix/폰 정확도가 받아들일 만한 원시 점만 포함한다. 점은 측정 시각과 점 ID
순으로 정렬한다. 선택되는 소스는 쓸 수 있는 점이 11개 이상인 짝지어진 폰을 우선하고, 아니면
점이 가장 많은 소스다. 점은 대시보드 시간 범위로도 제한되며, START/FINISH는 그 범위 안에서
보이는 첫/마지막 점을 가리킨다.

기본 route 레이어는 점 순서 전체를 잇는다. 없는 연결을 지어내지 않도록, 연속한 구간 중
하나라도 0 이하이거나, 10초를 넘거나, 72 km/h보다 빠르면 선을 숨긴다. 개별 GPS 점은
계속 보이고, 정보 패널이 선이 숨겨진 이유를 설명한다. 처음 두 데모 세션에는 그런 구간이
하나도 없다. 지도는 좌표를 저장된 그대로 그리며, 표시되는 경로를 도로에 붙이지 않는다.

Grafana에서 드롭다운 선택 두 가지를 모두 확인했다. KHS는 점 1,776개에 속도 프로필이 약
8.8–13.0 km/h이고, LJH는 점 1,785개에 약 8.5–11.2 km/h이다. 기존 합계는 그대로
KHS 5.37 km / 10.9 km/h, LJH 4.88 km / 9.9 km/h이다. 새 SQL은 빈 세션 동작을 포함해
모두 `grafana_reader`로 실행했다. 읽기 전용 픽스처로 간격, 점프, 중복 타임스탬프가 경로선을
숨기는 것을 확인했다.
이 대시보드 추가를 위해 데이터베이스 행이나 ingest 서비스는 바꾸지 않았다.

저장된 Grafana 내보내기가 이식 가능한 가져오기 JSON의 원본이다. 패널의 `pluginVersion`
값을 지킨다. XY 차트 설정은 버전이 매겨져 있다. 지도 맞춤에는 `maxZoom=16`뿐 아니라
`view.zoom=16`도 쓴다. 이 Grafana 버전은 `zoom`을 빼면 1로 기본 설정하기 때문이다.
끝점 텍스트에는 `mode: field`가 필요하다.
변경 전후 내보내기와 쿼리 결과는
`~/.local/state/argos/grafana-cloud/maps-20261012/`에 비공개로 보관한다.

스크린샷: `../records/grafana-cloud/session-gps-khs-20261012.jpg`,
`../records/grafana-cloud/session-gps-ljh-20261012.jpg`,
`../records/grafana-cloud/session-speed-ljh-20261012.jpg`.
참고: [Grafana Geomap 문서](https://grafana.com/docs/grafana/latest/visualizations/panels-visualizations/visualizations/geomap/).

### KHS 마두역 → 호수로 550

2026-10-12 사용자는 요청한 목적지를 호수공원 보행교에서 사법연수원 **호수로 550**
([공식 주소](https://jrti.scourt.go.kr/jrti_e/intro/intro_07/index.html))으로 바꿨다.
기존 세션 두 개와 그 GPS 3,561행은 바꾸지 않고, 끝난 KHS 세션 하나를 덧붙였다:

- 세션 `a42831a7-3043-4577-952c-a9b76a5030e8`, 사용자 2 / `pi2304`.
- 2026-10-11 **20:00:00–20:15:09 KST**, 1 Hz 원시 점 910개.
- **1.26 km**, 평균 이동 속도 **5.0 km/h**, 간격/점프 구간 0개.
- GPS 정보의 중립적인 경로 이름: `마두역 → 사법연수원 (호수로 550)`.

이것은 측정한 주행이 아니라 명시적으로 합성한 픽스처다. 결정적인 `argos-sensor-sim` GPS
속도 프로필을 기존 로컬 OSRM 자전거 경로를 따라 다시 샘플링했다. 경로는 마두역 3번
출구에서 연수원 본관 옆 도로까지다. 공개된 끝점은 OpenStreetMap에서 가져왔다
(© OpenStreetMap contributors, ODbL 1.0). 도착점은 건물의 지도상 중심에서 약 44 m
떨어져 있다. 경로는 장백로, 노루목로, 호수로를 지난다. `details.synthetic`과
`details.is_demo`는 계속 true이다. 알 수 없는 고도와 HDOP는 NULL이며, HDOP가 NULL이라
생성된 점은 실행 중인 매처의 품질 관문에도 들어가지 않는다.
`received_at`은 실제 삽입 시각을, `point_time`은 과거 시각을 기록한다.
서비스는 재시작하지 않았고, 라이브 GPS는 바꾸지 않았으며, NATS 테스트 메시지도 게시하지
않았다.

현재 세션 수는 **KHS 2 / LJH 1**이다. KHS의 원래 +10% 주행은 그대로
5.37 km / 10.9 km/h이고, 더 느린 추가 주행을 포함하면 KHS 합계는 6.63 km / 8.9 km/h가
된다. LJH는 그대로 4.88 km / 9.9 km/h이다.

아홉 패널 쿼리 모두 읽기 전용 `grafana_reader` 역할로 통과했다.
전체 레코드 지문으로 원래 두 세션과 그 GPS 전부가 바뀌지 않았음을 확인했고, 두 Pi 모두
분당 원시 점 60개를 계속 보냈다.
합성 데이터를 측정값으로 다시 표시하는 대신, 안내 문장, 분류 행, 지도 툴팁의 분류 필드를
통째로 뺐다.
클라우드 대시보드와 이식 가능한 JSON을 모두 갱신했다.

비공개 복구 파일, 생성된 점, 경로, 보호된 덧붙이기 SQL, 쿼리 검증:
`~/.local/state/argos/database-maintenance/add-khs-hosu550-20261012/`.
대시보드 변경 전후 내보내기:
`~/.local/state/argos/grafana-cloud/hosu550-20261012/`.
스크린샷: `../records/grafana-cloud/session-hosu550-map-20261012.jpg`,
`../records/grafana-cloud/session-hosu550-info-20261012.jpg`.

## 검증

- PDC 에이전트 v0.0.66이 인증되었고, Grafana는 연결된 에이전트 하나를 보고했다.
- Cloud 데이터 소스의 Save & test가 `Database Connection OK`를 돌려주었다.
- 두 stat 카드 모두 FLOWING을 보고했고, 도착 표는 두 Pi를 돌려주었으며, 시계열 패널은 두
  시리즈를, 최근 배치 표는 행을 돌려주었다.
- 약 20:59 KST에 두 Pi 모두 최근 15분 동안 점 900개를 받았다.
- PostgreSQL에서 연결 역할이 GPS 점을 SELECT할 수 있고 INSERT, UPDATE, DELETE는 할 수
  없음을 확인했다.
- 스크린샷: `../records/grafana-cloud/dashboard.jpg`.

PDC 토큰은 사용자가 Grafana에서 만든 뒤 넘겨주었고, UI에는 `No expiry`로 나왔다.
토큰은 요청대로 이 Dropbox 프로젝트 안의 `.secrets/pdc.env`에만 저장한다(파일 모드 0600,
디렉터리 모드 0700, Git에서 무시됨).
Dropbox 밖에 있던 예전 사본은 옮겼으며, 남겨 두지 않았다.
