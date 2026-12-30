# Argos 웹앱

**한국어** · [English](README.en.md)

Google 로그인과 자전거 경로 계획 기능을 갖춘 반응형 Argos 쇼케이스. React, TypeScript, Vite,
Tailwind CSS, shadcn/ui, React Leaflet으로 만들었다.

이 프로토타입은 Google 로그인 전에 iOS 앱의 환영 화면을 그대로 보여 준다. Google Identity
Services가 계정 선택 창을 열고, 서버는 ID 토큰을 검증한 뒤 암호화된 HttpOnly 세션 쿠키를 만든다.
로그인한 사용자는 Routes 화면으로 들어간다.

Routes와 Record는 처음 열 때만 지도를 불러오고, 화면을 바꿔도 위치와 확대 수준을 유지한다.
보이는 지도에만 주행 궤적을 그린다. Routes에 입력하던 좌표도 유지된다. 브라우저 탭을 숨기면
모든 실시간 요청이 멈추고, 다시 열 때 필요한 데이터만 새로 받는다.

## 팀 프로필과 실시간 GPS

두 예시 계정은 KHS(`rider1@example.com`, `pi0805`)와 LJH(`rider2@example.com`, `pi2305`)다.
서버는 로그인 계정으로 라이더와 기기를 결정하고 표시 이름을 돌려준다. 브라우저 코드에는 계정 목록을 넣지 않는다. `GET /api/gps/live`는 본인 위치,
`GET /api/team`은 상대 위치를 1초마다 확인한다. Mac의 `/v1/gps/latest`에서 팀원 위치를 읽기 전에
요청자 등록을 확인한다. 측정과 수신 시점 모두 전송 시간을 포함해 5초 이내여야 마커를 표시한다.
거리 카드는 최신 UWB 측정값만 쓴다.

## 주행 기록과 결합 지도

두 라이더나 기록된 경로를 함께 볼 때는 지도 크기에 따라 여백을 줄인다. 낮은 창에서도 주행 버튼을 누를 수 있도록 하단 패널을 스크롤할 수 있다.

모든 화면에서 `GET /api/ride`로 iOS와 공유하는 최신 주행을 확인한다.
로그인 응답의 `X-Argos-Session-Version`을 이후 요청에 보낸다. 주행을 바꾸는 `POST /api/ride`에는
이 헤더와 허용된 출처, 유효한 세션 쿠키가 필요하다. 버전이 다르면 서버는 401을 반환하고,
브라우저는 이전 계정의 화면을 지운 후 세션을 다시 확인한다.

시작 요청은 고유 ID를, 종료 요청은 주행 ID와 리비전을 사용한다. 탭은 확인되지 않은 명령의
참조값만 `sessionStorage`에 저장한다. 새로고침 후 세션과 주행 상태가 그대로일 때만 사용자가
직접 재시도할 수 있다. 일시정지와 재개는 iPhone에서 한다. 일시정지한 주행은 웹에서도 종료할 수 있다.

지도에는 Pi 실측값과 OSRM 추정값을 구분해 표시한다. 일시정지와 누락 구간은 연결하지 않는다.
모든 페이지를 읽으면 **Fit recorded ride**를 사용할 수 있다. 전체 주행 목록은 iOS에서 확인한다.

## 센서 값

GPS 위성 수는 Mac에서 직접 읽는다. 다른 센서는 iPhone에서 **Share live sensors**를 켜고
할당된 Pi에 연결한 뒤 앱을 활성 상태로 유지해야 한다. 전송 시간을 포함한 유효 시간은
GPS 위성 수 5초, UWB 거리 8초, 후방 레이더 목표물 수 2초, LoRa 상태 15초다.

서버 시각이 뒤로 바뀌어도 만료된 센서 값은 새 측정이 도착하기 전까지 표시되지 않는다.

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

웹 백엔드는 Tailscale Funnel을 통해 Argos API에 연결한다. PostgreSQL은 비공개
Docker 네트워크 안에 남아 있다.

```text
Browser → Vercel Function → HTTPS Funnel → Argos API → PostgreSQL
```

다음 **서버 전용** Vercel 프로덕션 환경 변수를 설정한 뒤 다시 배포한다.

- `ARGOS_API_BASE_URL`: `https://argos-web-api.example-tailnet.ts.net`
- `ARGOS_API_TOKEN`: 기존 읽기 API 토큰. Sensitive 변수로 저장한다.

- `ARGOS_WEB_RIDE_TOKEN`은 주행 전용이다. 공백 없이 출력 가능한 ASCII 문자 32자 이상을 사용하고, 읽기 토큰 및 세션 시크릿과 다르게 설정한다.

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
방법은 형제 폴더의 `server/api/TAILSCALE.md` 에 있다.

## 자전거 경로 계획

Mac의 OSRM 자전거 그래프를 이용한다. 지도에서 두 지점을 선택하거나 좌표를 직접 입력한다.
안내 단계에 `pushing bike`가 있으면 자전거를 끌고 걸을 구간과 다시 탈 지점을 표시한다.
Reverse 버튼은 편집 중인 좌표를 그대로 맞바꾼다. 경로 계산 중에도 GPS 업데이트는 계속된다.
기본 지도는 OpenStreetMap을 사용하며, 공개 경로 탐색 서비스로 대체 요청을 보내지 않는다.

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
