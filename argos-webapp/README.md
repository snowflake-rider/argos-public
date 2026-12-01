# Argos 웹앱

**한국어** · [English](README.en.md)

Google 로그인과 자전거 경로 계획 기능을 갖춘 반응형 Argos 쇼케이스. React, TypeScript, Vite,
Tailwind CSS, shadcn/ui, React Leaflet으로 만들었다.

이 프로토타입은 Google 로그인 전에 iOS 앱의 환영 화면을 그대로 보여 준다. Google Identity
Services가 계정 선택 창을 열고, 서버는 ID 토큰을 검증한 뒤 암호화된 HttpOnly 세션 쿠키를 만든다.
로그인한 사용자는 Routes 화면으로 들어간다.

떠 있는 내비게이션에는 Home, Routes, Record, Profile, Settings 다섯 화면이 있다. Routes는 탭을
바꿔도 지도, 좌표, 경로 계획 상태를 유지한다. URL 해시가 선택한 탭을 기억하므로 새로고침해도
유지되고 브라우저의 뒤로 가기도 동작한다. Home과 Record는 지도와 같은 실시간 GPS 구독을 함께
쓴다. Profile은 로그인한 계정과 할당된 기기를 보여 주고, Settings에는 데이터 연결, 최신 센서
표시, UWB 거리, 로그아웃이 있다. Record는 Start recording과 Stop & save 버튼이 있는 지도이며,
경로 계획 컨트롤은 없다.

## 팀 프로필과 실시간 GPS

Profile은 `rider1@example.com` 을 **KHS**, `rider2@example.com` 을 **LJH** 로 표시한다. 두
사람 모두 Argos Team에 속한다. 각자 상대 라이더의 프로필, 할당된 Pi, GPS 상태, 현재 좌표를 본다.
Routes와 Record는 팀원의 이름이 붙은 마커를 보여 주고, 사람 버튼을 누르면 그 위치로 이동한다.
팀원의 위치 점은 로그인한 라이더의 기록에 들어가지 않는다.

`GET /api/team` 은 화면이 보이는 동안 1초마다 폴링하며 Mac의 `/v1/team` 을 프록시한다. 서버는
검증된 이 두 Google 계정만 받아들이고, 요청마다 두 사람의 활성 데이터베이스/기기 할당을 모두
확인하며, 정해진 상대방의 현재 GPS만 돌려준다. 호출하는 쪽이 라이더를 고르는 파라미터는 없다.
상대방이 없거나 비활성 상태면 GPS도 없다. 오래되었거나(stale) 위성 고정이 없거나(no-fix)
오프라인인 값, 그리고 실패한 요청은 마커를 숨긴다. 고정된 위치는 요청 왕복 시간을 포함해 5초
후 만료된다. 두 Pi 모두 기존 실시간 NATS 피드에서 데이터를 받으므로 Pi 쪽 발행기를 따로 둘
필요가 없다.

Record는 두 라이더의 GPS 마커에 이름을 붙여 표시한다. 팀원 카드에는 상대방의 이름이 나오고,
최신 UWB 거리가 있을 때만 실시간 거리를 덧붙인다. GPS에 위성 고정이 없을 때도 마찬가지다. UWB를
쓸 수 없으면 상대방 이름만 보여 준다. GPS 위치로 거리를 추정하지 않으며, 만료된 거리 값은 절대
남겨 두지 않는다. 두 사람 모두 위치가 있으면 사람 버튼이 두 라이더가 함께 보이도록 지도를
맞춘다.

## 주행 기록과 결합 지도

Routes와 Record는 파란색으로 표시한 실측 GPS 점과 초록색으로 표시한 OSRM 추정 도로 경로를
함께 보여 준다. Routes의 계획된 경로 안내는 별도의 보라색 점선이다. 추정값은 추론된 위치/시간
라벨을 그대로 유지하고, 원시 측정값을 대체하지 않는다. 위성 고정이 없는 샘플과 거부된 매칭으로는
경로를 만들어 내지 않는다.

`GET /api/ride` 는 등록된 라이더의 최근 주행을 복원하고, 그 주행의 원시 점과 매칭된 점을
점진적으로 불러온다. 첫 주행 전에는 최근 5분을 미리 보여 준다. `POST /api/ride` 는 same-origin과
Google 세션 확인을 거쳐 `{action: "start"|"stop", id: UUID}` 를 받는다. Start/Stop 요청을 반복해도
결과는 같고(idempotent), 동시에 들어온 시작 요청은 하나의 활성 주행을 공유한다. Mac은 주행의
시작·종료 경계를 `web_recording.rides` 에 저장하고, 기존 `app.gps_points` 와
`app.matched_gps_points` 를 읽는다. Pi 기록기를 바꾸거나 가짜 GPS를 발행하지 않는다.
기존 Pi 매처는 Mac의 OSRM 엔진을 쓰고, 타임스탬프가 붙은 추정값을 JetStream을 거쳐
PostgreSQL에 발행한다. 원시 값과 추정값의 도착 시각은 다를 수 있다.

폰은 화면이 보이는 동안 폴링한다. 탭을 바꾸거나, 새로고침하거나, 폰을 잠그거나, Google 세션이
만료되어도 Pi의 수집이 멈추거나 저장된 주행 경계가 사라지지 않는다. 주행을 멈추려면 Record를
다시 연다(필요하면 다시 로그인한다). Mac, Pi, 그리고 둘 사이의 네트워크 연결이 살아 있어야
하며, 주행은 최대 12시간이다. 최근 주행 복원은 구현되어 있지만, 지난 주행을 둘러보는 목록은
아직 없다.

## 센서 값

`GET /api/sensors` 는 검증된 사용자에게 할당된 Pi만 보여 준다. Mac의 launch agent가 Tailscale
위의 SSH로 네이티브 읽기 전용 명령 `argosctl status` 를 실행하고, 정리된 결과를 같은 인증 API로
내보낸다. 브라우저는 셸 명령을 실행하거나 SPI/UART 포트를 열지 않는다. 초록색은 최근 값,
빨간색은 오래되었거나 쓸 수 없는 상태를 뜻한다. 실내에서는 GPS가 위성 고정 없는 최신 값을
보고할 수 있다. UWB는 짝이 된 라이더까지의 물리적 거리이며 GPS와 무관하다. UWB의 만료 시간
8초는 iPhone 기능과 같고, 기록기의 5초 커밋 주기를 허용한다. 후방 레이더는 2초 후 만료된다.
LoRa는 보고하지 않는 동안 빨간색으로 남는다. 브리지와 배포 절차는
`../mac-server/api/README.md` 에 정리되어 있다.

## 로컬에서 실행

```sh
npm install
cp .env.example .env.local
npm run dev
```

`.env.local` 의 `GOOGLE_CLIENT_ID` 를 Google OAuth **웹 애플리케이션** 클라이언트 ID로 설정한 뒤
서버를 다시 시작한다. 기존 Argos iOS 클라이언트는 여기서 쓸 수 없다. Google 클라이언트 시크릿은
필요 없다.

[Google Auth Platform → Clients](https://console.cloud.google.com/auth/clients)에서 다음
승인된 JavaScript 원본을 추가한다.

- `http://localhost`
- `http://localhost:5173`
- `http://127.0.0.1:5173`
- 배포한 HTTPS 원본이 생기면 그 정확한 주소(끝의 슬래시나 경로 없이).

Argos iOS와 같은 Google Cloud 프로젝트를 쓴다. 지원되는 Chrome 버전은 브라우저가 관리하는
Google의 FedCM 버튼 흐름을 쓰고, 다른 브라우저는 팝업 흐름을 쓴다. 어느 쪽도 리디렉션 URI가
필요 없다. 클라이언트 ID가 없으면 로그인을 쓸 수 없고, 로컬/데모용 신원도 만들지 않는다.

## Vercel

Vite 프론트엔드는 `dist/` 로 빌드되고, `api/auth/[action].js` 가 인증 엔드포인트를 Vercel
Function으로 제공한다. 다음 Vercel 환경 변수를 설정한다.

- `GOOGLE_CLIENT_ID`: 웹 애플리케이션 클라이언트 ID.
- `SESSION_SECRET`: 32자 이상의 무작위 시크릿. Secret으로 저장한다.
- `APP_ORIGIN`: Google에 등록한 고정 HTTPS URL. 생략하면 `VERCEL_PROJECT_PRODUCTION_URL` 을 통해
  Vercel 프로덕션 도메인을 쓴다.

Preview와 Production에는 서로 다른 세션 시크릿을 쓴다. 로그인은 Google에 등록한 원본에서만
동작하며, 새 preview URL은 자동으로 허용되지 않는다. 세션 시크릿을 `VITE_` 변수에 넣거나
`.env.local` 을 커밋하지 않는다.

세션은 여러 Vercel 인스턴스에서 동작하고 새로고침해도 유지되며, 1시간이 지나거나 검증된 Google
토큰이 만료되면, 둘 중 먼저 오는 시점에 만료된다. 로그아웃은 이 브라우저의 쿠키를 지운다. 이
상태 비저장(stateless) 프로토타입은 원격 세션 취소를 지원하지 않는다. 그 동작이 필요하면 먼저
공유 세션 저장소를 추가한다. Google ID 토큰은 브라우저 저장소에 두거나 세션에 저장하지 않는다.

## 데이터베이스 연결

웹 백엔드는 Tailscale Funnel을 통해 기존의 읽기 전용 Argos API에 연결한다. PostgreSQL은 비공개
Docker 네트워크 안에 남아 있다.

```text
Browser → Vercel Function → HTTPS Funnel → Argos API → PostgreSQL
```

다음 **서버 전용** Vercel 프로덕션 환경 변수를 설정한 뒤 다시 배포한다.

- `ARGOS_API_BASE_URL`: `https://argos-web-api.example-tailnet.ts.net`
- `ARGOS_API_TOKEN`: 기존 읽기 API 토큰. Sensitive 변수로 저장한다.

토큰을 `VITE_` 변수, 프론트엔드 소스, Git, URL에 넣지 않는다. 로컬 API 시크릿은 Dropbox 밖의
`~/.config/argos/webapp/api.env` (권한 `0600`)에 둔다. 그 연결로 개발하려면 다음을 실행한다.

```sh
node --env-file-if-exists=.env.local --env-file="$HOME/.config/argos/webapp/api.env" server/index.mjs --dev
```

`GET /api/data/status` 는 유효한 Google 세션이 필요하다. 범위가 제한된 인증 데이터베이스 읽기를
한 번 수행하고 `{ "connected": true }` 만 돌려준다. 로그인하지 않은 요청은 `401`, API나
데이터베이스를 쓸 수 없으면 `503` 을 받는다. API 오류, 자격 증명, 라이더 기록은 이 응답에 절대
나타나지 않는다. 요청은 8초 후 시간 초과되며 리디렉션을 따라가지 않는다.

Vercel은 이를 고정 경로 `api/data/status.js` 로 제공한다. 이 경로는 정적으로 유지한다. 동적 경로
파라미터는 Vercel의 query 객체에 포함되므로 엔드포인트의 query 검증에서 거부된다.

이제 실시간 GPS는 검증된 Google 이메일로 `public.users` 에서 활성 등록 라이더와 할당된 Pi를
찾는다. 브라우저는 라이더 ID를 넘길 수 없다. 과거 GPS 엔드포인트는 서버 전용으로 남아 있다.

Mac, Docker, API/Tailscale/PostgreSQL 컨테이너가 계속 실행 중이어야 한다. Funnel 설정과 재시작
방법은 형제 폴더의 `mac-server/api/TAILSCALE.md` 에 있다.

## 자전거 경로 계획

처음 표시되는 경로는 일산호수공원 근처의 OSRM 예시를 따른다:
`37.650984, 126.770795` → `37.657503, 126.766874`. 라이더는 A/B를 끌어 옮기거나, 지도에서
고르거나, 위도/경도를 입력하거나, 경로를 뒤집거나, 회전 지점을 골라 확대할 수 있다. 거리, 시간,
경로 형상, 안내는 **Mac OSRM Docker 컨테이너** 의 기존 자전거 그래프에서 나온다. 공개 경로
서비스로 대체하는 경로는 없다.

```text
Browser → /api/route on Vercel → authenticated HTTPS Funnel → Mac Argos API
  → Mac OSRM on 127.0.0.1:15000 (Docker port 5000)
```

`GET /api/route` 는 유효한 Google 세션과 정확히 네 개의 query 파라미터
`origin_lat`, `origin_lon`, `destination_lat`, `destination_lon` 을 요구한다. Vercel은 검증된 좌표만
기존 서버 전용 토큰과 함께 고정 엔드포인트 `/v1/route` 로 전달한다. 응답 크기는 4 MB로 제한하고,
업스트림 리디렉션은 거부한다. Mac API는 동시 계산 두 개, 엔진 시간 제한 12초, 출발/도착점 스내핑
최대 100 m를 허용한다. 경로를 찾을 수 없는 지점은 422를 돌려주고, Mac 엔진을 쓸 수 없으면 다시
시도할 수 있는 오류가 화면에 표시된다. 위치가 바뀌면 이전 경로와 진행 중인 경로 요청은 지우거나
버린다.

API 컨테이너는 `ARGOS_OSRM_URL=http://host.docker.internal:15000` (OrbStack)을 쓴다. 경로를
계산하려면 Mac과 Docker가 켜져 있어야 한다. OSRM URL의 프로필 문자열을 바꾼다고 자전거
그래프가 자동차나 도보 그래프로 바뀌지 않으므로, 이 버전은 일부러 자전거 경로만 제공한다.

경로 계획은 위성 고정 없이도 동작한다. 실시간 위치는 OSRM과 별개로 Pi의 실측 GPS를 쓰므로,
위치 점이 움직여도 경로를 다시 계산하지 않는다. 지도 타일은 OpenStreetMap에서 가져오며, 저작권
표시를 보이게 두고, 일반적인 브라우저 캐싱/리퍼러를 쓰며, 오프라인용 타일 미리 받기는 하지 않는다.
공개 지오코더는 쓰지 않는다.

폰 레이아웃은 iPhone 15 Pro Max (430 × 932 CSS 픽셀)와 iPhone 14 Pro (393 × 852)를 대상으로
하며, 화면 전체 높이의 지도, 떠 있는 컨트롤, 경로 요약, 항상 보이는 5탭 독을 갖춘다. 모바일
전용 앱이라 폭은 480 CSS 픽셀로 제한되고, Plan은 항상 스크롤되는 하단 패널을 연다. 좌표 입력,
경로 안내, GPS 상태는 그 패널에서 계속 쓸 수 있다. 터치 영역, 16 px 입력란, safe-area 여백 덕분에
Safari의 브라우저 UI와 iPhone 홈 인디케이터 주변에서도 컨트롤을 쓸 수 있다.

## Pi 실시간 위치

Routes 지도는 브라우저가 보이는 동안 `GET /api/gps/live` 를 1초마다 새로 읽는다. 요청은 겹치지
않고, 5초 후 시간 초과되며, 세션이 만료되거나 권한이 없으면 멈춘다. 요청이 진행 중일 때도 최신
여부는 로컬에서 만료된다. 유효한 고정 위치는 별도의 실시간 마커로 표시되고, **Follow my Pi** 는
지도를 그 위치에 맞춘다. 지도를 끌거나 경로를 계획/맞춤하면 따라가기를 멈춘다. 위성 고정 없음,
대기, 오프라인, 오래된 상태에는 위치 마커가 없다.

```text
Pi GPSD → gps.live over hotspot/Tailscale → Mac NATS → Mac API latest cache
  → authenticated HTTPS Funnel → Vercel session proxy → map (1-second polling)
```

Mac API는 `public.users.userid` 를 검증된 Google 이메일과 대조하고 `user_active = true` 를
요구한다. 라이더 1 / `pi0805` 와 라이더 2 / `pi2304` 는 각자 할당된 피드만 받는다. API는 구독
전용 브로커 역할로 기존 `.gps.live` subject 두 개를 구독하며, 과거 메시지를 소비하거나 바꾸지
않는다. `mac-server/api` 에서 `python3 setup-live-gps.py` 를 한 번 실행하고, (기존 Tailscale
오버레이를 포함해) Compose 스택을 다시 빌드한다. 자격 증명은 `~/.config/argos/api/gps.env` 에만
기록된다.

보고와 고정 타임스탬프는 최신(5초 미만)이어야 한다. 합성된 값, 추론된 값, 잘못된 값, 라이더가
맞지 않는 값, 순서가 뒤바뀐 보고는 거부한다. 위치 점을 표시하려면 Pi에 위성 고정이 있어야 한다.
실내에서는 위성 고정 없는 최신 보고도 마지막 보고 시각을 갱신한다. 네트워크는 폰 핫스팟이
제공한다. 이 기능은 폰의 GPS를 쓰지 않으며 iOS 백그라운드 추적을 약속하지 않는다.

## 검사와 빌드

```sh
npm run lint
npm test
npm run build
npm start
```

`npm start` 는 빌드된 프론트엔드를 같은 인증 엔드포인트와 함께 미리 보여 준다. 테스트는 세션
검증, nonce와 origin 확인, 만료, 변조된 쿠키, 인스턴스 간 복원, 로그아웃, 경로 권한, 좌표 검증,
응답 크기 제한, 엔진을 쓸 수 없는 경우를 다룬다. 실제 Google 계정 흐름은 여전히 설정된 웹
클라이언트와 대화형 계정 선택이 필요하다.

지구본 그림은 Argos iOS 앱의 `WelcomeBackground` 에셋에서 복사했다.

### 디자인 시스템 lint 설정

`@shadcn/lint` 는 `eslint.config.js` 의 TypeScript/TSX 블록에 등록되어 있다. 기존 `npm run lint`
명령으로 실행한다. 아직 켜 둔 shadcn 규칙은 없으며, 기존 ESLint 규칙과 파서는 그대로 유지된다.
디자인 시스템 정책을 정할 때 고른 `shadcn/*` 규칙을 그 블록의 `rules` 객체에 추가한다.
컴포넌트와 Tailwind v4 테마는 `components.json` 을 통해 찾는다.

[사용 가능한 규칙](https://github.com/shadcn-ui/lint/blob/main/README.md#rules)과
[설정 예시](https://github.com/shadcn-ui/lint/blob/main/README.md#settings)를 참고한다.
