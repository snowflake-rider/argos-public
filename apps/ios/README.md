# Argos iOS

**한국어** · [English](README.en.md)

iOS 17 이상용 네이티브 SwiftUI + MapKit 앱으로, 실제 Google 로그인을 쓴다.
로그인 후 탭은 **Navigation**, **History**, **Metrics**, **Telemetry**,
**Settings** 순서로 있다.

- Tailscale을 통한 Pi GPS 공유는 자동으로 시작되고, Settings에 그 상태가 나온다.
- Navigation은 주황색 팀원 마커와 화면 가장자리 빛(edge glow)을 쓰고, GPS 방향과
  새로 측정한 UWB 무선기 간 거리로 대략적인 위치를 잡는다.
  화살표는 iPhone의 GPS와 나침반 방향을 따른다.
- 기록된 경로는 눈에 띄는 청록색 궤적과 시작/끝 깃발로 표시된다. **Route**는
  주행 전체를 지도에 맞춰 보여 주고, 마지막 주행은 앱을 다시 실행해도 남는다.
- Navigation은 후방 레이더를 정사각형 PiP(picture-in-picture) 패널로 보여 줄 수 있다.
- History는 완료된 서버 세션을 나열하고, 저장된 경로를 시간에 따라 다시 재생한다.
- Telemetry는 GPS, UWB, LoRa, Rear Radar의 장치 상태와 최신 데이터를 나눠 보여 준다.
- Metrics는 현재 주행과 기록된 전체 주행의 총 거리, 최고 속도, 평균 속도를
  보여 준다. Navigation의 주행 조작은 iPhone의 GPS를 쓴다.
- Settings는 Pi의 MagicDNS, IPv4, IPv6 주소를 받고 인증된 접속을 확인한다.

이 저장소에는 Argos 작업 공간의 `iphone/Argos` 폴더에 있던 앱이 들어 있다.
저장소 루트의 `Argos.xcodeproj`를 연다. Pi 서비스와 하드웨어 펌웨어는 별도
의존 요소이며 여기에 포함되지 않는다.

## Xcode에서 실행

1. **Argos.xcodeproj**를 열고 **Argos**를 선택한다. Swift 패키지가 해석되도록 둔다.
   GoogleSignIn 10.0.0으로 고정되어 있고, Firebase와 CocoaPods는 필요 없다.
2. `Configuration/Local.example.xcconfig`를 `Configuration/Local.xcconfig`로 복사한다.
   Apple 팀, 번들 식별자, Google iOS 클라이언트 ID와 역순(reversed) 클라이언트 ID를
   채운다. OAuth iOS 클라이언트의 번들 식별자는 앱과 정확히 같아야 한다.
3. iPhone을 선택하고 개발자 모드를 켠 뒤 **⌘R**을 누른다.
4. **Continue with Google**을 누르고 실제 로그인을 마친다. 취소나 오류가 나면
   Welcome 화면에 머문다. 이전 Google 세션은 SDK/Keychain을 통해 복원된다.
5. Argos가 Pi에 연결할 때 **로컬 네트워크** 접근을 허용한다.
6. **Settings**를 열어 Pi 주소/토큰을 입력하고 **Connect Pi**를 누르거나, 주행을
   마친 뒤 Settings 탭에서 로그아웃한다.
7. Navigation의 화살표를 눌러 iPhone GPS와 나침반을 쓴다. 위치 접근을 묻는 창이
   뜨면 허용한다. 주행을 **Start**하려면 새로운 **iPhone** 위치 측정값(fix)이 필요하다.
   PostgreSQL 주행 세션에는 **Pause → Resume** 또는 **Finish**를 쓴다.

센서 하드웨어 없이 시험하려면 작업 공간의 `argos-sensor-sim`
(`../../tools/sensor-sim`)을 실행하고 [시뮬레이션 안내](docs/SIMULATION.md)를 본다.

## Raspberry Pi 연결

앱은 각 Pi의 UDP 센서 피드를 읽는다. 팀 위치 공유에는 추가로 그 Pi의 작은
인증된 `devices/pi-gps-api/` 서비스를 쓴다.

**Settings → Raspberry Pi**에서 Tailscale **MagicDNS 이름, IPv4 또는 IPv6
주소**를 입력하고 **Connect Pi**를 누른다. `pi2305` 같은 짧은 이름은
`pi2305.example-tailnet.ts.net`으로 확장된다. 다른 공유 tailnet의 전체 MagicDNS
이름도 받는다. IP 주소는 포트 없이 입력하며, IPv6 대괄호는 있어도 없어도 된다.
Argos는 API 포트 8766을 자동으로 쓴다.

토큰이 비어 있거나 인증에 실패하면 기존 토큰과 Pi 설정을 유지한다. 같은 주소에서 토큰을
변경해도 팀 위치 조회에는 즉시 새 토큰을 사용한다. 저장하기 전에 `GET /v1/team`으로
토큰을 확인하고 선택한 Pi의 센서 피드를 확인한다.

연결 표시등은 연결이 끊겼을 때 회색, 확인 중일 때 호박색이고, 선택한 Pi에서
새 GPS 데이터그램이 도착하면 녹색이 된다. GPS fix는 필요하지 않다. API 토큰은
팀 공유 요청을 인증하며, UDP 피드의 일부가 아니다. 연결에 성공하면 로그인한
Google 계정에 대해 Pi 선택이 저장된다. 응답이 계속 없으면 연결 상태가 해제된다.

등록된 두 라이더의 초기 기본값:

| Google 계정 | 기본 MagicDNS |
| --- | --- |
| `rider1@example.com` | `pi0805.example-tailnet.ts.net` |
| `rider2@example.com` | `pi2305.example-tailnet.ts.net` |

이 값은 수정할 수 있는 연결 기본값이지 서버 인가 규칙이 아니다. 다른 Google
계정은 Pi를 직접 선택해야 하며, 이전 계정의 선택을 물려받지 않는다. 접근은
Tailscale 공유/권한 부여와 Pi별 API 자격 증명이 통제한다. 폰과 Pi 모두 Tailscale
연결을 유지한다. 다른 tailnet에서 공유된 Pi의 경우 앱이 Pi 포트 8771로 UDP
연결을 열고 1바이트 패킷으로 이를 유지한다. Pi는 설정된 폰 IP에서 온 경우에만
새 반환 포트를 받아들이고, 기존 센서 데이터그램으로 응답한다. 앱과 Pi 모두 이
전송 방식 업데이트가 필요하다. 폰 포트 8770의 기존 push 리스너는 같은 tailnet의
예전 Pi를 위해 남아 있다.

Pi API 토큰은 해당 Pi의 `~/.config/argos-gps/api-token`과 iPhone Keychain에
저장된다. 관련 없는 Pi 주소로 바꾸면 토큰은 따라가지 않는다. 이미 알고 있는 두
Tailscale IPv4 주소의 기존 자격 증명은 그에 맞는 MagicDNS/IPv6 이름에서 다시 쓸 수
있다. 폰을 바꾸면 여전히 자격 증명을 다시 넣어야 하며, 로그인한다고 비밀값을
내려받지는 않는다.

HTTP 예외는 Tailscale `ts.net` 호스트 이름, Tailscale의 IPv4/IPv6 대역, 사설 LAN
대역으로 제한된다. 전역 임의 로드 예외는 켜져 있지 않다. 공인 숫자 IP는 이 비공개
프로토타입에서 의도한 연결 경로가 아니다. 새 센서 데이터를 받으려면 Pi에서
`argos-sensor-stream`과 GPSD가 돌아야 한다. 앱은 피드가 없거나 오래된 경우를 계속
명시적으로 보고한다.

Argos는 Pi의 위치를 대략 1초에 한 번 읽는다. UDP 피드에서 읽거나, 로컬
시뮬레이터의 `/v1/state`에서 읽는다. 쓸 수 있는 실시간 마커가 되려면 유효한 좌표,
유효한 fix, 그리고 3초 이내의 샘플(도착 후 경과 시간 포함)이 필요하다. 오래되었거나
오프라인인 상태는 절대 가짜 Pi 위치가 되지 않는다. 화살표를 누르면 지도에 iPhone
GPS를 쓰도록 명시적으로 선택하는 것이며, Pi 주행 측정값을 대신하지 않는다.
첫 fix 전에는 카메라가 기준 지역인 서울 일대를 보여 주고, 대기/연결 메시지를
명시적으로 띄운다. 이때 카메라 중심을 사용자 위치로 표시하지 않는다.

설치된 개발용 앱은 1회성 USB 프로비저닝도 지원한다. `PiConnection.json`
(`address`와 `token`)을 `devicectl device copy to`로 앱의 Documents 컨테이너에
넣는다. 주행 화면을 열면 앱이 토큰을 Keychain에 저장하고, 로그인한 계정의 Pi 주소를
저장한 뒤 프로비저닝 파일을 지운다. pi2305는 자체 토큰으로 프로비저닝하며, pi2304
자격 증명은 교체된 장치에 다시 쓰지 않는다. 이 파일은 절대 번들에 넣거나 커밋하지
않는다. 연결된 iPhone은 이 방식으로 프로비저닝되어 앱에 API 토큰이 들어 있지 않다.

## Telemetry

Telemetry는 GPS, UWB, LoRa, Rear Radar 각각에 대해 **Device**(장치)와
**Latest data**(최신 데이터)를 나눠 보여 준다. 연결된 장치라도 아직 측정값을
기다리는 중일 수 있다.

| 센서 | 장치 | 최신 데이터 |
| --- | --- | --- |
| GPS | fix 여부와 관계없이 Pi에 보고하는 수신기 | fix 획득 / 위성 대기 중, 가능하면 위성 수 포함 |
| UWB | 최근 15초 안에 거리값을 전달한 USB 어댑터 | 거리와 실제 마지막 수신 시각 |
| LoRa | 단방향 링크. 라이더 2의 Pi는 수신한다: 상대방의 새 패킷으로 확인한다. 라이더 1의 Pi는 송신한다: 무선기가 마지막으로 받아들인 송신으로 확인한다 | 라이더 2: 상대방 연결과 마지막 수신 패킷 시각. 라이더 1: 위치 송신 중과 마지막 송신 시각 |
| Rear Radar | BLE 연결과 레이더 존재 여부 | 0을 포함한 목표물 수와 마지막 프레임 시각 |

녹색은 확인된 연결/응답 또는 실시간 데이터, 호박색은 대기 중이거나 오래된 상태,
빨간색은 연결 끊김이 감지된 상태, 회색은 상태를 알 수 없음을 뜻한다.
각 GPS 보고나 센서 수신에는 상대적인 경과 시간과 폰의 현지 시간대 기준 절대
날짜/시각이 함께 붙는다. 더 새로운 데이터그램이 이전 수신 시각을 바꾸지는 않는다.
장애 중에도 이전 값은 오래됨/사용 불가 상태를 명시한 채 계속 보인다. 선택한 Pi나
자격 증명이 바뀌면 캐시된 값을 지운다.

Telemetry의 입력은 하나뿐이다. 선택한 Pi의 포트 8770 UDP 피드, 즉
`argos-sensor-stream`이 GPS, UWB, 레이더, LoRa에 대해 보내는 데이터그램이다. 이
화면을 위해 앱은 아무것도 보내지 않고 Pi API 경로도 호출하지 않는다. 형식이 잘못되었거나
빠진 센서가 있어도 다른 센서를 가리지 않는다. 화면은 보이고 활성 상태일 때 피드를
읽으며, 팀 공유나 Navigation 레이더 패널과는 독립적이다. 최신성 한도는 GPS 데이터
3초, UWB 8초, LoRa 15초, 레이더 2초이며, 전송 시간과 표시 시간을 포함한다.
데이터그램이 6초 동안 하나도 없으면 Pi를 사용 불가로 표시한다. no-fix 보고만으로는
GPS 수신기가 있다는 것을 증명하지 못한다. 로컬 시뮬레이터도 같은 데이터그램을 보낸다.
[계약과 검증](docs/TELEMETRY.md)을 본다.
VoiceOver는 센서마다 장치 상태와 최신 데이터 상태를 따로 읽어 준다.

### 웹 대시보드 센서 공유

**Share live sensors**는 계정마다 별도로 설정하며 기본값은 꺼짐이다. 활성화하면 앱을 사용하는 동안
등록된 Pi에서 수신한 UWB 거리, 후방 레이더 목표물 수, LoRa 상태를 약 1초마다 공유한다.
앱을 떠나거나 로그아웃하면 전송이 멈춘다. 시뮬레이션 데이터는 공유하지 않는다.

## Navigation: 후방 레이더 PiP

지도의 재중심 화살표 옆에 있는 레이더 버튼을 눌러 작은 정사각형 후방 패널을 보이거나
숨긴다. 기본값은 숨김이고, 이 폰에서 상태를 기억한다. 패널은 지도 위에 떠 있으며
작은 화면에서는 줄어든다. 패널을 누르면 너비와 높이가 4분의 1(면적은 16분의 1)로
최소화되고, 아이콘을 누르면 원래대로 돌아온다. 어느 크기에서든 끌어서 지도 안의
위치를 옮길 수 있으며, 상태 표시와 하단 조작부는 피한다. 탭을 바꾸거나 패널을
숨겼다 보여도 크기와 위치는 그대로다. 새로 실행하면 오른쪽 위에 펼친 상태로 시작한다.
전체 화면 레이더 보기는 제거되었다. Navigation에 예전 Optics 보기가 합쳐졌으므로
별도의 Optics 탭은 없다. 주행 조작, 지도 상호작용, 팀원 표시는 그대로 쓸 수 있다.

카메라 스트리밍은 제거되었다. 앱에는 카메라 플레이어나 WebRTC 의존성이 없다.
레이더와 Telemetry는 같은 피드에서 가장 최근에 받은 센서 패킷을 기준으로 측정 시각을 계산한다.
2초 이상 지난 빈 프레임이 늦게 도착해도 기존 경고를 지우지 않는다.
레이더 레인은 데이터가 끊기는 동안 마지막 유효 프레임을 유지한다. 작은 연결 점은
새 측정값이 돌아올 때까지 회색이 된다. 상태 텍스트 태그는 없다.

### 후방 레이더

**후방 레이더**는 LD2451 → ESP32 BLE → Pi 수신기에서 오는 실시간 플롯을 보여 준다.
플롯에서 라이더는 세로 후방 레인의 맨 위에 있다. 가까운 목표물은 위쪽에, 먼 목표물은
아래쪽에 나타나며, 음수 각도는 라이더의 왼쪽에 남는다.
차량 모양 마커는 센서 목표물을 도식으로 나타낸 것이지 차량 분류가 아니다.
도로는 감지된 차선을 나타내지 않는다. 가로 위치는 방위를 따르며, ±90°를 넘는 각도는
해당 가장자리에 머문다.
번호가 붙은 마커는 현재 프레임 안의 목표물을 구분할 뿐, 지속적인 목표물 식별자가
아니다. 거리 눈금은 모든 목표물이 들어가도록 50 m 단위로 늘어난다.
접근하는 목표물에는 노랑/주황/빨강 경고 후광과 배지가 붙고, 레인 가장자리는 가장
심각한 접근 경고를 반영한다. 목표물이 없는 새 측정값은 빈 레인으로 보인다. 측정값이
없거나 오래되면 다음 유효 프레임이 올 때까지 마지막 유효 목표물, 경고 색, 거리 눈금이
고정된다. 패널에는 “No targets”나 “Unavailable” 텍스트 태그가 없다. 첫 유효
측정값 전에는 레인과 라이더만 보인다.

하드웨어에서는 Navigation과 Telemetry 모두 **Settings → Raspberry Pi**에서 선택한
Pi의 레이더 UDP 피드를 읽는다. Pi가 ESP32의 BLE 수신자이므로 iPhone은 Bluetooth
페어링이 필요 없다. 예전 HTTP 레이더 수신기와 포트 8768은 폐기되었다. 시뮬레이션
모드에서만 Navigation이 시뮬레이터의 `/v1/rear-radar` 엔드포인트를 폴링한다.

검증되고 연결된, 2초 미만의 측정값만 표시 중인 프레임을 대체할 수 있다. 이 한도에는
서버 샘플 경과 시간, 네트워크 전송 시간, 요청 이후 경과 시간이 포함된다. 데이터가
끊겨도 유지 중인 프레임의 경과 시간은 갱신되지 않는다.
작은 점은 새 데이터면 녹색, 오래되었거나 없으면 회색이다. VoiceOver는 유지 중인
측정값을 오래된 값으로 알려 준다. 최소화해도 피드 구독은 계속되며, 같은 레이더
아이콘과 마지막 경고 색을 유지한다.
패널을 숨기거나, Navigation을 떠나거나, 백그라운드로 가면 수신을 멈추고 유지 중인
프레임을 지운다. Pi를 바꿀 때도 새 선택을 수신하기 전에 프레임을 지운다.
목표물이 0개인 새 프레임은 이전 목표물을 정상적으로 지운다. 접근 경고 단계는 수신기에
문서화된 프로토타입 임계값을 그대로 쓰며, 검증된 충돌 예측이 아니다.

Debug 빌드는 USB 검증을 위해 수신 시각, 상태, 최신성, 시퀀스, 목표물 수를 담은
`RearRadarDiagnostics.json`을 쓴다. 이 파일에는 자격 증명, 영상, 위치 데이터가 없다.

## History

History는 로그인한 라이더의 세션 중 시작 시각과 종료 시각이 모두 있는 것만 최신순으로
나열한다. 주행을 마친 뒤 History를 연다. 아래로 당겨 새로 고치거나, 맨 아래에서 이전
주행을 더 불러온다. 세션을 선택하면 경로, 시작/끝 깃발, 거리, 기록된 시간 범위가
보인다. 가로 타임라인을 끌면 청록색 점이 그 시각으로 이동하고 기록된 속도가 보인다.
START나 END를 누르면 정확한 경계로 이동하며, 툴바 버튼은 경로 전체를 화면에 맞춘다.

앱은 기존의 Google 인증 Mac API를 통해 PostgreSQL을 읽는다.
서버는 iPhone GPS를 우선하고 빈 구간을 Pi GPS로 채운다. History는 연결된 구간의 거리만 합산한다. 일시정지, 10초를 넘는 GPS 공백, 비현실적인
도약에서 경로가 끊긴다. 위치를 정할 수 없을 때 타임라인은 "Paused" 또는
"No GPS at this time"을 표시한다.
History는 세션을 시작, 중지, 수정하지 않는다. 시뮬레이션 주행은 목록과 지도에서 별도로 표시한다.

`HistoryTests`는 완료된 세션 검증, 경로 연속성, 시간 보간, 인증된 페이지 나눔을
확인한다. `HistoryUITests`는 탭, 지도, 스크러버를 시험하며, 오프라인 fixture는
Debug Simulator 빌드에만 컴파일된다. 실제 iPhone 시험은 실제 Google 세션과 저장된
GPS 주행을 쓴다.

## iPhone GPS 업로드

웹에서 주행을 종료하면 iPhone은 다음 위치 업데이트에서 해당 세션 상태를 주기적으로 확인한다.
종료가 확인되면 백그라운드 기록을 멈추고 종료 시각 이후에 더한 주행 지표를 보정한다.
종료 전에 측정한 위치는 늦게 도착해도 전송한다.

서버가 확인한 주행 중에는 iPhone GPS 점을 최대 200개씩 `POST /v1/session/points`에 보낸다.
최신 20,000개를 `Application Support/Argos/PendingPhoneGPS`에 보관한다. 전송 전에 묶음과 UUID를
저장하고 앱을 다시 열어도 동일한 `Idempotency-Key`로 재시도한다. 일시적 실패 시 대기 시간은
1초부터 최대 1분까지 두 배씩 늘어난다. 로그아웃하면 중단하고 같은 계정으로 로그인하면 재개한다.
기록 중이 아닐 때는 팀 지도에 최신 위치를 3초에 한 번 이하로 전송하며 대기열에 저장하지 않는다.

## 라이더 음성 (선택)

**Settings → Rider voice → Announce the other rider**를 켜면, 기록 중인 주행이
30초마다 Mac API(`POST /v1/commentary`)에 다른 라이더가 어디 있는지 묻고, 돌려받은
한국어 문장(방향, 거리, 두 사람의 속도)을 읽어 준다. 폰은 자기 Pi의 새 UWB 거리가
있으면 이를 덧붙인다. **Voice**는 iPhone의 한국어 음성을 변조한다(Normal, Chipmunk,
Giant, Robot). 두 라이더 모두 최근 15초 안의 GPS fix가 있어야 말하며, 앱이
백그라운드에 있을 때는 말하지 않는다.

## 음성 명령 (선택)

음성 모델을 번들에 넣은 빌드에서는 Navigation에 마이크 버튼이 나온다. 버튼이 켜져
있고 Navigation이 보이는 동안 **"아르고스"** 다음에 명령을 말한다:

| 말 | 동작 |
| --- | --- |
| 아르고스 출발 | Start, 일시정지 중이면 Resume |
| 아르고스 정지 | Pause |
| 아르고스 끝 | 기존 **Finish this ride?** 확인 창을 연다 |
| 아르고스 오늘 날씨 | Mac API에서 받은 STM32 보드의 최신 실내 온도, 습도, 조도를 보여 준다 |
| 아르고스 도라에몽 | 16초짜리 참조 음성으로 복제한 Mac의 Qwen3-TTS 음성으로 현재 주행 스냅샷을 읽어 준다 |

호출어 없는 말은 무시한다. Apple 음성 인식(`ko-KR`)이 텍스트를 만든다. 한국어 기기 내
인식이 설치되어 있으면 iPhone에서, 아니면 Apple 서버를 통해 처리한다. 그다음
MediaPipe Decision Maker(EmbeddingGemma 2, CPU)가 `Sources/VoiceCommands.json`의
레이블 설명 중에서 고르며, 신뢰도가 0.42 이상일 때만 동작한다. "~지 마" 같은 부정문은
절대 동작하지 않는다. Navigation이 가려지거나 앱이 포그라운드를 떠나면 듣기를 멈춘다.
음성 명령은 버튼과 같은 코드를 호출하므로, Start에는 여전히 새 iPhone GPS fix가 필요하다.

“도라에몽”은 현재 서버 세션 ID와 iPhone의 현재 주행 거리, 이동 시간, 최고 속도,
새로운 현재 속도를 기존 Mac API 주소와 Google ID 토큰으로
`POST /v1/session/narration`에 보낸다. 일시정지 중이거나 알 수 없는 속도는 null로
보낸다. 기록 중이거나 일시정지된 주행을 받으며, `{session_id,line,audio_wav_base64}`를
최대 120초까지 기다린다.
Mac에서 내레이션 서비스가 켜져 있어야 한다. 서비스를 쓸 수 없으면 한국어 안내를
보여 주며, iPhone 시스템 음성으로 대신하지 않는다.

내레이션은 한 번에 하나만 실행된다. 앱은 되울림과 말 겹침을 피하려고 준비/재생 중에는
음성 인식과 주기적인 라이더 안내를 멈춘다. 세션을 바꾸거나 끝내거나, Navigation을
떠나거나, 백그라운드로 가거나, 마이크를 끄면 내레이션이 취소되고 늦게 온 오디오는 버린다.
인식은 마이크가 여전히 켜져 있고 Navigation이 보이는 포그라운드 상태일 때만 다시
시작한다. 내레이션은 요청한 순간의 스냅샷이며, 진행 중인 주행 측정은 정상적으로 계속된다.

388 MB 모델 `embeddinggemma-2-text-vision-440m.litertlm`(Hugging Face
`litert-community`)은 이 저장소에 없다. `Configuration/Local.xcconfig`가 이 모델을
지정한다(`Local.example.xcconfig` 참조). 이 항목이 없으면 앱은 정상적으로 빌드되고
마이크 버튼이 숨겨진다. 텍스트 전용 270M 모델은 MediaPipe Tasks 1.1.0에서 실행되지
않는다("Input tensor 10 lacks data"). 설명문과 0.42 임계값은 `VoiceCommandModelTests`의
입력 문구 33개로 정했으며, 이 테스트는 Simulator와 iPhone 15 Pro Max(문구당 약
85 ms)에서 통과한다. 실제 주행 녹음으로 보정한 것은 아니며, 음성 명령과 도라에몽
재생은 아직 iPhone에서 확인해야 한다.

## 주행 측정과 백그라운드 동작

- **iPhone GPS가 기본 주행 소스다.** Start와 Resume에는 위치 권한과 새롭고 정확한
  iPhone fix가 필요하다. Pi 연결은 선택 사항이다.
  Navigation은 앱 사용 중(When In Use) 접근을 요청한다. fix가 아직 대기 중이면 준비
  상태가 될 때까지 기다렸다가 Start를 누른다. 접근이 거부되면 설정으로 가는 링크를 준다.
- 속도, 이동 시간, 거리, 청록색 경로는 iPhone 측정값만 쓴다.
  선택적인 Pi GPS는 별도의 보라색 마커로 보인다. Pi가 없거나 오래되었거나 재시작되어도
  주행이 일시정지되거나 합계가 바뀌지 않는다.
- 10초보다 오래되었거나 수평 정확도가 25 m보다 나쁜 fix는 버린다. 45 m/s를 넘는
  불가능한 이동과 신호 공백에서 경로가 끊긴다. 거리와 시간은 0.8 m/s 이상으로
  움직이는 동안만 센다. Core Location 속도를 우선 쓰며, 알 수 없는 속도는 정확도
  불확실성을 넘는 경우에만 추정한다.
- Start/Resume은 버튼을 누르기 전의 fix를 제외한다. Pause는 합계를 보존하고 경로
  연속성을 끊으므로, 일시정지 중의 이동은 제외된다. Finish는 속도, 거리, 이동 시간
  줄을 0으로 되돌리며, 경로는 지도에 남는다.
- Navigation은 화면 대부분을 지도에 주고, 속도, 거리, 이동 시간을 작은 한 줄에 담는다.
  어두운 테두리를 두른 청록색 궤적이 이미 달린 길을 표시한다. 녹색/체크무늬 깃발이
  시작/끝을 표시하고, **Route**는 기록된 모든 구간을 화면에 담는다. 지도를 움직여
  살펴보거나 화살표로 다시 폰을 따라가게 한다.
  주행을 마치면 완료된 경로에 자동으로 맞춘다. 이것은 기록된 GPS 궤적이며, 계획된
  턴바이턴 안내나 도로에 맞춘(road-snapped) 경로가 아니다.
- Metrics는 **Current ride**와 **All rides**를 보여 주며, 거리는 km, 최고/평균 속도는
  km/h 단위다. 최고 속도는 받아들인 GPS 측정값을 쓰고, 평균 속도는 총 이동 거리를 총
  이동 시간으로 나눈 값이다. 알 수 없는 속도는 쓸 만한 측정값이 생길 때까지 대시로
  표시한다.
- 전체 주행 합계는 현재 기록을 포함하며, 받아들인 측정값이 도착할 때마다 저장된다.
  주행 종료, 새 주행 시작, 로그아웃, 재실행 후에도 남고, 한 주행을 두 번 세지 않는다.
  합계는 Google 사용자 ID별로 로컬에 저장되며, 계정을 바꿔도 다른 라이더의 합계를 다시
  쓰지 않는다. 이 업데이트 이후 기록된 주행부터 시작한다. 이전 세션은 저장되지 않았고,
  합계는 기기 간에 동기화되지 않는다.
- **진행 중인 주행은 잠금 상태에서도 iPhone 백그라운드 위치를 계속 쓴다.**
  기록 중일 때만 백그라운드 업데이트가 켜지며, 시스템 위치 표시기가 함께 나타난다.
  백그라운드에서는 Pi 폴링이 멈춘다. Pause, Finish, 로그아웃은 백그라운드 추적을
  끝낸다. 돌아왔을 때 Pi 기록을 iPhone 지표에 합치지 않는다.
- 마지막 주행의 경로와 측정값은 Google 계정별로 5초마다, 그리고 Pause, Finish,
  백그라운드 진입 때 로컬에 저장된다. 강제 종료하면 경로의 마지막 몇 초가 사라질 수
  있다. 다시 열면 로컬 경로를 복원하고, 기록 중/일시정지/종료 상태는 세션 API에서
  가져온다. 새 측정값은 별도 구간으로 시작한다.
  종료된 주행은 새로 Start할 때까지 지도에 남는다. 경로를 복원해도 그 측정값을
  All rides에 다시 더하지 않는다. 그 전에 저장되지 않은 경로는 복구할 수 없으며, 아직
  여러 주행의 경로 보관함이나 기기 동기화는 없다.
  Pi가 따로 기록한 내용은 Pi에 남는다.
- Pi 연결 변경과 로그아웃은 주행을 마친 뒤에 할 수 있다.

Apple MapKit은 네이티브 API 키가 필요 없다. 캐시되지 않은 지도 타일에는 연결이 필요하다.
네이티브 사용자 위치 마커는 iPhone을 나타낸다. 별도의 **Pi GPS** 주석과 팀원 마커는
각자의 데이터 출처를 유지한다.

## Google OAuth

[Google Cloud Console](https://console.cloud.google.com/)에서 OAuth 브랜딩/대상을
설정하고, 필요하면 내 계정을 테스트 사용자로 추가한 뒤, 정확한 번들 ID로 **iOS**
클라이언트를 만든다. `Configuration/Local.xcconfig`에 다음을 설정한다:

```xcconfig
ARGOS_BUNDLE_ID = com.argos.ride
DEVELOPMENT_TEAM = YOUR_APPLE_TEAM_ID
GOOGLE_CLIENT_ID = YOUR_IOS_CLIENT_ID.apps.googleusercontent.com
GOOGLE_REVERSED_CLIENT_ID = com.googleusercontent.apps.YOUR_IOS_CLIENT_ID
```

빌드가 ID와 콜백 스킴을 Info.plist에 넣는다. 설정되지 않은 빌드는 오류를 보고하며
인증을 흉내 내지 않는다. 클라이언트 시크릿이나 추가 서버 클라이언트 ID는 필요 없다.
API가 네이티브 클라이언트 ID를 검증한다.
ARGOS_SESSION_API_URL을 PostgreSQL 세션용 HTTPS 엔드포인트로 설정한다.
[Google 설정](https://developers.google.com/identity/sign-in/ios/start-integrating),
[로그인 생명주기](https://developers.google.com/identity/sign-in/ios/sign-in).

## 디자인, 빌드, 테스트

[Figma](https://www.figma.com/design/DLqzn8esWqHv9CNmAIIxmV/Argos-App?node-id=0-1):
welcome `3:733`, riding `10:402`. 원래의 welcome 배경, SF Pro, OFL 라이선스와 함께
번들한 JetBrains Mono, 56포인트 하단 버튼, 네이티브 safe area, 실시간으로 흐리게 한
MapKit 지도를 쓴다. Pi 상태와 연결 조작은 참조 디자인에 덧붙인 것이다.

`project.yml`을 바꾼 뒤에는 `xcodegen generate`를 실행한다. 체크인된 프로젝트는
바로 열린다. 테스트는 Xcode에서 돌리거나 다음처럼 돌린다:

```sh
xcodebuild -project Argos.xcodeproj -scheme Argos \
  -destination 'platform=iOS Simulator,name=Argos iPhone 15 Pro Max' \
  -only-testing:ArgosTests/PiSourceTests -only-testing:ArgosTests/RideMetricsTests test
```

`docs/VALIDATION.md`를 본다. 실제 현장 점검에는 연결된 수신기와 새 위성 fix가
필요하다. 실제 주행에서 재중심, 속도, 일시정지/재개, 네트워크 재연결, 백그라운드
후 따라잡기를 확인한다.

### 팀 GPS 공유

GPS 공유는 로그인한 포그라운드 세션 동안 선택한 Pi에 대해 자동으로 시작된다.
**Settings → GPS sharing**에 상태와 팀원이 나오며, 켜고 끄는 토글은 없다. 예전에
저장한 꺼짐 설정은 무시되며, 아무것도 그 값을 읽지 않는다. 팀원의 Pi는 항상 자기
fix를 공유하므로, 팀원의 폰이 열려 있지 않아도 Navigation에 팀원 마커가 보인다.
팀원 위치는 주행 지표나 지도 중심 맞추기에 영향을 주지 않는다.
GPS 좌표는 짝지어진 Pi 사이에서 Tailscale로 오간다. UWB는 계속 두 장치 간 거리를
기록하며, GPS 좌표를 실어 나르지 않는다.

앱은 포그라운드에 있는 동안 공유를 갱신한다. Pi를 바꾸거나, 로그아웃하거나,
백그라운드로 가면 팀원을 즉시 숨기고 이 폰의 열람 임대(lease)를 놓는다. 폰이 자기
Pi에 연결할 수 없으면 임대는 15초 안에 만료된다. 포그라운드로 돌아오거나, 재실행하거나,
다른 Pi를 선택하면 공유가 자동으로 다시 시작된다. 3초보다 오래된 상대방 위치는 뺀다.
팀원 Pi의 GPS 수신기에 현재 fix가 있어야 한다.
Pi에 위치가 없으면 앱은 Mac API(`GET /v1/team`, 3초마다)를 쓴다. 팀원의 Pi나
iPhone에서 온 가장 새로운 fix를 최대 15초 동안 보여 준다. iPhone은 주행을 기록하지 않을 때도 위치 권한이 있고 앱이 활성 상태라면
팀 지도를 위해 최신 위치를 최대 3초에 한 번 공유한다. 웹 센서 공유 설정과는 별개다.

마지막은 LoRa다. 라이더 2의 Pi는 단방향 LoRa 링크로 라이더 1의 위치를 듣고 이를
UDP 피드에 실어 넘긴다. 앱은 Pi와 Mac API에 위치가 없을 때만 이를 쓰고, 둘 다
응답하지 않을 때는 이것만 쓴다. 그래서 라이더 2는 인터넷 없이도 라이더 1을 볼 수 있다.
fix 이후 최대 15초 동안 보여 준다.
라이더 2의 Pi는 송신하지 않으므로 라이더 1은 LoRa 위치를 받지 못한다.

두 프로토타입 라이더의 짝 정보는 비공개 Pi 설정에 있다. 별도 Argos 작업 공간의
`devices/pi-gps-api/README.md`를 본다. 선택한 Pi에 짝 정보가 없으면 Settings에 사용 불가로
표시된다. Settings에서 Pi를 바꿔도 그 Pi가 팀에 등록되지는 않는다.

### iPhone GPS 나침반 버튼

Navigation 오른쪽 아래의 화살표를 누르면 iPhone 자신의 GPS를 중심으로 하고 방향을
따라 지도를 회전시킨다. 묻는 창이 뜨면 Argos 사용 중 위치 접근을 허용한다. 파란
사용자 위치 마커가 iPhone이며, 따로 이름이 붙은 Pi와 Team 마커는 기존 출처를 그대로
쓴다. 지도를 움직이면 따라가기가 멈추고, 화살표를 누르면 다시 따라간다. 네이티브
나침반은 지도를 북쪽으로 되돌린다. 위치 접근이 거부되면 iOS 설정으로 가는 링크를 준다.

이 조작은 MapKit `userLocation(followsHeading: true, fallback:)`을 쓴다. 폰 위치를
쓸 수 없으면 현재 보기를 대체값(fallback)으로 유지한다.
Navigation이 가려지거나 백그라운드로 가면 폰 지도 따라가기가 멈춘다. 진행 중인 iPhone
주행은 독립적으로 계속 기록되며, 팀 GPS 공유는 앱이 포그라운드에 있는 동안 기존 Pi
데이터 경로를 쓴다.

### Navigation의 팀원 위치

GPS 공유가 활성화된 동안 Navigation은 라이더 2를 부드러운 후광과 이름이 붙은 작은
주황색 점으로 보여 준다. 큰 GPS/UWB 카드는 제거되었고, 자세한 상태와 측정 거리는
**Settings → Team members**에 남아 있다.

상대방의 새 GPS fix가 위치를 정한다. 두 Pi 모두 새 GPS fix가 있고 UWB에 새 거리값이
있으면, 앱은 그 거리를 로컬 Pi에서 라이더 2를 향한 GPS 방위로 투영한다. 이것은 대략적인
위치다. UWB는 거리를 줄 뿐 방향을 주지 않는다. iPhone은 UWB 무선기의 원점으로 쓰지
않는다. 로컬 Pi의 fix나 거리값이 없으면 마커는 상대방의 GPS fix를 그대로 쓴다. 5미터
미만으로 떨어진 GPS fix로는 안정적인 방위를 얻을 수 없으므로 앱은 상대방 GPS 위치를
유지한다. 유효하게 측정된 0 거리는 마커를 로컬 Pi 위치에 놓을 수 있다.
이는 팀원 마커에만 영향을 주며, 주행 지표나 지도 중심 맞추기에는 영향을 주지 않는다.

화면 밖에 있는 라이더는 해당하는 지도 가장자리에 주황색 빛을 만든다.
이 빛은 지도 이동과 회전을 따른다. 라이더 2를 향한 가장자리만 빛난다. GPS가 없거나
오래되면 방향을 알 수 있을 때까지 마커와 빛을 숨긴다. 스칼라 UWB 거리값으로는 방향을
추정하지 않으므로, GPS가 없는 팀원은 그리지 않는다. Apple Maps 표시 바로 위의 작은
숫자가 팀원까지의 거리를 알려 준다. UWB 거리값이 새것이면 그 값이고, 아니면 이
라이더(Pi fix, 없으면 iPhone)에서 팀원 fix까지의 GPS 거리다. 공유 세션이 끝나면
마커와 빛이 모두 사라진다. 빛은 지도나 레이더 제스처를 가로채지 않는다.

GPS는 3초, UWB는 8초가 지나면 만료되며, 네트워크 전송 시간과 화면에 보인 시간을
포함한다. 없거나 오래된 거리값은 절대 0이 되지 않으며, 실제로 측정된 0은 유지한다.
기록기는 거리값을 5초 단위 묶음으로 저장한다.

## PostgreSQL 세션

웹과 iPhone이 주행 상태를 공유한다. Start/Pause/Resume/Finish는 갱신된 Google ID
토큰과 함께 Mac HTTPS `/v1/session` 엔드포인트로 바로 간다.
세션 ID는 PostgreSQL이 만든다. iPhone에 저장되는 Start 요청 UUID는 멱등성 키일
뿐이다. 표시되는 상태는 서버 확인이 결정한다. 네트워크 오류가 나면 오류를 보여 주고
마지막으로 확인된 상태를 그대로 둔다.
앱을 재시작한 뒤 Start를 다시 시도해도 안전하다. Pause/Resume은 같은 ID를 유지하고,
Finish는 stopped_at을 기록한다. 앱을 다시 열면 서버 세션 상태를 복원한다.

Pi GPS와 텔레메트리는 일시정지 중과 Finish 뒤에도 계속 도착한다. 그 샘플은
session_id가 NULL인 채로 PostgreSQL에 남는다. 완료된 일시정지 구간은 보존되므로 늦게
도착한 샘플도 올바르게 배정된다. 폰 GPS 경로와 로컬 지표는 독립적으로 유지된다. 오프라인 재시작 후에는 저장된 주행이 여전히 일시정지 상태인지 확인한 뒤에만 재개한다.

`ARGOS_SESSION_API_URL`은 xcconfig와 Info.plist를 통해 HTTPS 서비스 URL을 공급한다.
서버의 `ARGOS_IOS_GOOGLE_CLIENT_ID`는 GOOGLE_CLIENT_ID와 같아야 한다.
앱에는 공유 API 토큰을 저장하지 않는다. Debug 센서 시뮬레이션과 단위 테스트용
추적기는 로컬에 머물며 운영 세션을 만들지 않는다.

[API 계약](../../server/api/README.md)과
[배포 검증](../../docs/records/postgres/ios-sessions-verification.md)을 본다.
