# 라이더 폰을 위한 Argos Pi API

**한국어** · [English](README.en.md)

네이티브 iPhone 앱을 위해 각 Pi에서 도는 작은 Python 3.10+ 서비스로, 팀 위치
공유를 맡는다. Python 표준 라이브러리만 쓴다. 아무것도 저장하지 않는다. 2026-10-12부터 데이터베이스, 파일 가져오기,
주행 기록, 경로 계산, 매칭이 없다. GPS 기록은 Mac PostgreSQL에 있고,
iPhone은 주행 기록을 중앙 API에서 읽는다.

## 로컬 개발

`gps-api`에서:

```sh
python3 -m argos_gps
```

기본 리스너는 루프백, 포트 8766이다.

## Raspberry Pi 설치

이 폴더(`devices/pi-gps-api`)를 Pi의 `~/gps-api`로 복사한다. Argos 센서 서비스를 실행하는 사용자로 실행한다.

```sh
sh ~/gps-api/deploy/install.sh
systemctl --user status argos-gps-api
journalctl --user -u argos-gps-api -f
```

설치 스크립트는 센서 서비스를 건드리지 않고 별도 서비스와 무작위 API 토큰을
만든다. API는 포트 8766에서 시작한다. 로그인 없이 시작하려면 user lingering이
필요하다(기존 Pi 로거 문서에 이미 설명되어 있다).
설치 스크립트는 `argos-gps-api.service`만 갱신하고 재시작한다. 파일을
복사할 뿐, 소스에서 제거된 모듈은 지우지 않는다.
그런 모듈은 `~/.local/share/argos-gps/app/gps-api/argos_gps`에서 직접 지운다.

바인드 주소는 `~/.config/argos-gps/service.env`에서 설정한다.
와일드카드 바인드는 DHCP 주소 변경에 대응한다. 라우터 포트 포워딩이 없는 사설
네트워크에서만 쓴다. 모든 API 읽기에는 생성된 bearer 토큰이 필요하다.
토큰은 iPhone의 Keychain에 저장된다. 프로토타입은 비밀번호로 보호된 핫스팟에서
HTTP를 쓴다. 다른 네트워크에서는 신뢰할 수 있는 인증서로 HTTPS를 쓴다.

시작 등록을 멈추고 없애려면 `systemctl --user disable --now argos-gps-api`를 쓴다. 이
명령은 GPS 기록을 멈추지 않으며, 데이터베이스나 JSON 파일도 지우지 않는다.

## Mac에서 두 Pi에 배포하기

```sh
python3 devices/pi-gps-api/deploy/deploy.py
```

`deploy/deploy.py`는 현재 `argos_gps`를 pi0805와 pi2305에 설치한다. 모듈을
복사하고, 소스에 더 이상 없는 모듈을 지우고, 두 Pi가 서로 쓰는 자격 증명을
교체한 뒤 `argos-gps-api`를 재시작한다. 각 폰의 API 토큰은 바뀌지 않는다.
교체된 파일은 Pi의 `~/.local/state/argos-team/<time>/` 아래에 보관된다.

## Tailscale을 통한 팀 GPS

pi0805(라이더 1)와 pi2305(라이더 2)는 짝지어져 있어, 각 폰이 상대 라이더를
보여 줄 수 있다. 코드는 `argos_gps/team.py`다.

2026-10-12부터 pi2305가 라이더 2와 iPhone23용으로 pi2304를 대신한다. 그 폰
API는 `100.64.10.3:8766`에서만 수신하며, 자체 소유자 토큰은
`~/.config/argos-gps/api-token`에 있다. 활성 Pi 두 대는 새로 생성한 피어
자격 증명을 쓴다. 소유자 토큰은 따로 유지되며 피어 배포로 바뀌지 않는다.

각 Pi의 비공개 설정은 `~/.config/argos-gps/team.json`(모드 0600)이다.
`peer_id`, `peer_name`, 고정된 Tailscale `peer_url`, `peer_token`. 이 파일은
절대 커밋하지 않는다. 프로토타입은 정확히 이 두 라이더만 짝짓는다. 다른 라이더를
찾거나 등록하지 않는다.

- 소유자 토큰: GET `/v1/team`; POST `/v1/team`에는 JSON `enabled` boolean,
  `session` 문자열, 증가하는 `sequence` 정수를 보낸다.
- 전용 피어 토큰: GET `/v1/team/position`만 가능하며, 소유자 API에는 접근할 수 없다.
- 폰의 보기 lease는 API 재시작 후 기본으로 꺼져 있고, 갱신 없이 15초가 지나면
  만료된다. sequence 검사로 늦게 도착한 요청이 더 최근의 끄기 요청을 되돌리지 못하게 한다.
  Pi는 메모리에 최대 128개 세션을 보관한다. 공간이 다 차면 마지막 요청을 처리한 지
  30초 이상 지난 세션 중 가장 오래된 항목을 재사용한다. 128개 세션이 모두 최근에
  사용됐다면 새 세션의 요청을 일시적으로 거부한다.
- 2026-10-12부터 각 Pi는 폰이 열려 있지 않아도 항상 짝 Pi에 자기 위치를 준다.
  lease는 Pi가 자기 폰에 돌려주는 내용만 제한한다. 오래되었거나,
  없거나, 잘못된 GPS는 공개하지 않는다. 이 기능은 좌표를 로그로 남기거나 저장하지
  않는다. 응답에는 `Cache-Control: no-store`를 쓴다.

위치는 Pi의 로컬 GPSD(`?POLL`,
https://gpsd.io/gpsd_json.html#_poll)에서 가져오며, `argos-sensor-stream`이
읽는 것과 같은 피드다. mode 2/3이고, 좌표가 유효하며, GPS 타임스탬프가 3초
이내인 수신기가 정확히 하나일 때만 받아들인다.
수신 Pi는 전송 시점의 측정값 경과 시간과 요청 소요 시간을 더한 경과 시간이
모두 3초 이내인지 확인한다. 유효하지 않거나 오래된 위치는 돌려주지 않는다.
Pi 시계는 UTC와 맞아야 한다. 저장된 GPS로 대신하는 경로는 없다. Pi는 GPS
데이터베이스를 두지 않는다.

iPhone은 백그라운드로 가면 공유를 끈다. 지도 마커에는 GPS 고정(lock)이 필요하다.
실외에서 실제 팀원 좌표가 오가는지는 아직 확인해야 한다. 2026-10-10에
두 Pi는 공유 상태를 주고받았지만 `waiting_for_gps`를 돌려주었다.

## UWB 거리

Pi API는 UWB를 돌려주지 않는다. iPhone은 짝 무선기까지의 거리를
`argos-sensor-stream`이 보내는 UDP 폰 피드에서 받는다
(`devices/pi/docs/STREAM.md`). GPS로 계산한 대체값에 UWB라는 이름을 붙이지 않는다.

## 제거된 기능

경로 계산, 주행 매칭, 파일 가져오기, SQLite 주행 저장소는 2026-10-12에
제거되었다. `/v1/route`, `/v1/state`, `/v1/rides`는 404를 돌려준다. 맵매칭은
Mac에서 돈다(`server/ingest/MATCHED.md`).

`/v1/telemetry`와 `/v1/lora`도 같은 날 제거되어 404를 돌려준다.
iOS Telemetry 화면은 `argos-sensor-stream`이 보내는 UDP 폰 피드로만
채워진다(`devices/pi/docs/STREAM.md`). 사람이 센서 상태를 볼 때는 Pi에서
`argosctl status`를 쓴다. 예전
`~/.local/share/argos-gps/gps.sqlite3` 파일은 더 이상 Pi에 없다.

## HTTP 계약

LAN 설치에서는 `Authorization: Bearer YOUR_TOKEN`을 보낸다. 모든 GET 응답은
`Cache-Control: no-store`가 붙은 JSON이다. CORS는 켜져 있지 않다.
상태를 변경하는 요청은 보기 lease를 설정하는 `POST /v1/team`뿐이다.

| 엔드포인트 | 응답 |
|---|---|
| `GET /v1/team` | 팀 공유 상태, 그리고 이 폰이 lease를 가진 동안 상대의 위치 (UWB 없음: 폰이 UDP 피드에서 읽는다) |
| `POST /v1/team` | 이 폰의 보기 lease `{session, sequence, enabled}` |
| `GET /v1/team/position` | 짝 Pi에 주는 이 라이더의 위치, 항상 공유됨 (폰 불필요), 팀 자격 증명 필요 |

## 테스트

```sh
python3 -m unittest discover -s tests -v
```

팀 공유 규칙과 인증이 포함된 실제 HTTP 요청을 다룬다.

후방 레이더, UWB, LoRa 값은 이 API를 거치지 않는다. 센서
스트림이 UDP로 폰에 바로 보낸다(`devices/pi/ARCHITECTURE.md` 참고).
