# 단방향 LoRa GPS 링크(라이더 1에서 라이더 2로)

**한국어** · [English](LORA.en.md)

`src/lora_link.c`는 센서 스트림의 스레드 하나에서 Pi 간 REYAX 링크를 돌린다.
단방향이다. pi0805(라이더 1)가 스트림의 최신 GPS fix나 명시적인 no-fix 메시지를
5초마다 보내고, pi2305(라이더 2)는 듣기만 한다. 그래서 라이더 1에는 LoRa 상대가
나타나지 않는다. 무선 구간에서는 아무것도 확인 응답하지 않는다. LoRa는 선택
사항이며, 스트림을 멈추게 하지 않는다.

배선을 바꾸기 전에 작업 공간의 [GPIO.md](../../../docs/hardware/GPIO.md)(상위 작업 공간)를 읽는다. 두 LoRa
모듈 모두 GPIO14/15, 3.3 V, GND를 쓴다. UART 장치 이름은 Pi마다 다르다.

| 장치 | 라이더 | LoRa UART | 무선 주소 | 상대 주소 | GPSD 장치 |
| --- | --- | --- | --- | --- | --- |
| `pi0805` | 1 | `/dev/ttyAMA0` | 201 | 202 | `/dev/ttyAMA2` |
| `pi2305` | 2 | `/dev/ttyAMA0` | 202 | 201 | `/dev/ttyAMA2` |

둘 다 Pi 5 보드다. `/dev/serial0`은 별도의 디버그 UART이므로 LoRa에는
`/dev/ttyAMA0`을 쓴다. 라이더 2의 하드웨어는 2026-10-12에 pi2304에서 옮겨 왔다.
그 Pi 4는 LoRa에 `/dev/serial0` → `/dev/ttyS0`을, GPS에 `/dev/ttyAMA3`을 썼다.
무선 주소, 역할, 공유 페어링 키는 옮겨 단 하드웨어를 따라간다. 두 무선기 모두
UART 115200, network 6, band 920900000 Hz, 파라미터 `9,7,1,4`, mode 0을 쓴다.
무선 출력은 바꾸지 않았다. 서비스는 UART 배타 잠금을 잡는다. 그 포트에서 다른
리더나 AT 도구를 돌리지 않는다.

## 프로토콜과 측정 유효성

ASCII 페이로드는 `AG1`로 버전이 매겨지며 240바이트로 제한된다:

```text
AG1,G,<rider>,<session>,<sequence>,<sent_ms>,<fix_ms>,<latitude>,<longitude>
AG1,G,<rider>,<session>,<sequence>,<sent_ms>,0,-,-
```

각 프로세스는 0이 아닌 무작위 64비트 세션으로 시작하며, 소문자 16진수 16자리로
인코딩한다. 순번은 GPS 메시지마다 늘어난다. 좌표는 소수점 여섯 자리다. no-fix
메시지는 이전 상대 위치를 명시적으로 지운다. 빠진 좌표를 0이나 합성 위치로
채우지 않는다.

송신 측은 유효한 GPSD 위치와 3초 이내의 UTC fix 시각을 요구한다. 수신 측은
REYAX 송신 주소, 라이더 ID, 선언된 페이로드 길이, 정규 필드 인코딩, 좌표 범위,
타임스탬프를 확인한다. 패킷은 15초 뒤에 만료되며, 시계는 최대 2초까지만 앞설 수
있다. 받은 fix는 패킷보다 5초 이상 오래되지 않아야 한다. 중복되거나 순서가
뒤바뀐 GPS 패킷은 세션/순번과 엄격히 증가하는 송신 시각으로 거부한다. 두 Pi의
시계를 동기화해 둔다.

REYAX `+OK`는 로컬 명령이 끝났다는 증거일 뿐, 전달 증거가 아니다. 확인 응답은
없다. 잃어버린 갱신은 다음 5초 메시지가 대신하며, 전달은 pi2305의
`received_count`가 늘어나는 것으로 드러난다. 카운터는 무선기를 다시 열 때(스트림
재시작이나 모듈 리셋) 초기화된다.

애플리케이션 확인 응답(`AG1,A,…`)은 2026-10-12에 제거되었다. 이를 보여 준 것은
`argosctl`뿐이었고, 이 반이중 무선기에서는 다음 위치 메시지와 충돌했다. 그날 한
방향이 26분 동안 끊겼다. 제거 이전의 빌드는 여전히 확인 응답을 보내지만,
무시된다.

송신 타이밍: 라이더 1은 5초마다 보내고, 라이더 2는 절대 보내지 않는다.

링크는 2026-10-12까지 양방향이었다. 단방향으로 바꾼 이유는 이렇다. 방금 송신한
REYAX 모듈은 자기 송신이 시작된 뒤 약 2.5초 안에 시작되는 프레임을 놓친다. 두
라이더가 2.5초 간격으로 보내고 그 사이에 확인 응답이 없을 때, pi2304는 보고
40개 중 20개만 받았다(무선기와 전파 상태는 문제가 없었다. 같은 모듈의 수동
리스너는 모든 프레임을 받았다). 절대 보내지 않는 리스너에는 이런 공백이 없다.
다시 양방향으로 만들려면 두 라이더의 송신 사이를 최소 3초로 유지한다(6초
주기에서는 양방향 모두 40개 중 39개가 전달되었다).

## 상태와 읽기 전용 검증

무선기는 센서 스트림의 스레드 하나에서 돈다(`src/lora_link.c`). 스트림은 링크
상태를 `/run/user/<uid>/argos-stream/status.json`의 `lora` 섹션으로 쓰며, 메모리에서
매초 갱신하고 매초 파일에 쓴다. 소비자는 상대 최신성뿐 아니라 `observed_at_ms`도
확인해야 한다. 저장된 파일은 프로세스가 아직 돌고 있다는 증거가 아니다.

| 필드 | 의미 |
| --- | --- |
| `rider_id`, `peer_rider_id` | 로컬 신원과 기대하는 상대 신원 |
| `connected` | 유효한 상대 GPS/no-fix 패킷이 15초 이내 것이다 |
| `sent_count` | 모듈 `+OK`로 끝난 로컬 GPS 송신 수 |
| `transmitted_at_ms` | 송신 측(pi0805)만: 마지막 그런 송신의 벽시계 시각. 폰의 LoRa body에도 들어 있으며, 라이더 1의 폰은 이를 무선기가 동작 중이라는 표시로 보여 준다 |
| `received_count` | 새로 받아들인 상대 GPS/no-fix 패킷 수 |
| `received_at_ms`, `age_ms`, `sent_at_ms` | 상대 패킷 수신 시각, 단조 수신 경과 시간, 송신 시각 |
| `fix_valid` | 상대에게 최신의 유효한 좌표 fix가 있다 |
| `latitude`, `longitude`, `fix_at_ms` | 상대 fix가 유효할 때만 있다 |
| `rssi_dbm`, `snr_reported` | 마지막으로 받아들인 상대 패킷의 무선 측정값. SNR은 모듈이 보고한 정수를 그대로 둔다 |

Mac 작업 공간에서:

```bash
tools/argosctl/argosctl --host pi0805 status --json
tools/argosctl/argosctl --host pi2305 status --json
tools/argosctl/argosctl --host pi0805 logs lora --since 3m --limit 25 --json
ssh pi0805 'systemctl --user is-active argos-jetstream.service; cat /run/user/1000/argos-stream/status.json'
```

상태 스냅샷 두 개를 비교한다. pi0805에서는 `sent_count`가, pi2305에서는
`received_count`가 늘어난다(pi0805는 `connected=false`, `received_count` 0에,
pi2305는 `sent_count` 0에 머문다). `connected=true`와 `fix_valid=false`가 함께
나올 수 있다. 이는 no-fix GPS 상태를 주고받았다는 증거일 뿐, 유효한 좌표가
전달되었다는 증거가 아니다. 좌표 전달을 확인하려면 실제 위성 fix가 필요하다.

## 빌드와 배포

프로토콜(`src/lora_protocol.c`)과 무선기(`src/lora_link.c`)는 C로 되어 있고
`src/build/argos-sensor-stream`에 함께 빌드된다. 이 바이너리는 GPSD도 맡는다.
무선기는 자체 GPSD 클라이언트를 돌리지 않고 스트림의 최신 GPS 지점을 받는다.
프로토콜 테스트는 Mac이나 Pi에서 돈다:

```bash
make -C devices/pi/src test
```

프로세스 내 무선기(설정, 수신, 송신, 리셋 뒤 다시 열기)는 같은
`make -C src test`에서 가짜 REYAX 모듈을 상대로 테스트한다.

장치별 UART와 라이더는 `~/.config/argos-lora/device.env`(`LORA_PORT`,
`LORA_RIDER`)에 둔다. 스트림 유닛이 그 파일을 읽는다. `LORA_GPS_DEVICE`는 더 이상
쓰지 않는다. 페어링 키는 `~/.config/argos-lora/pair.key`에 그대로 둔다. pi2305
대체 기기에는 pi0805의 실행 중인 스트림이 고른 활성 키 파일에서 SSH로 복사해,
기존 짝을 유지했다. Mac의 비공개 `~/.config/argos/lora-pair.key`가 원래
프로비저닝 사본이다. 이 파일들은 비공개로 둔다. 키와 원시 GPS 패킷은 서비스
로그에 찍히지 않는다. REYAX가 리셋 때 키를 지우므로 시작할 때마다 키를 다시
적용한다.

예전 `argos-lora.service`, `lora/` 디렉터리, `argos-lora` 바이너리(`--probe`
포함)는 소스와 두 Pi에서 제거되었고, Mac 쪽 `server/lora/deploy.py`도
제거되었다. 별도의 LoRa 배포는 없다. `main`을 pull하고, `make -C src`를 실행하고,
`argos-jetstream.service`를 다시 시작한다.

LoRa는 선택 사항이다. 이 스레드는 모듈을 열고, 짝 설정과 키를 적용하며, 모듈이
답하지 않는 동안 1초마다 다시 시도한다(저널에 `LoRa
unavailable: …; retrying`). 그동안 GPS, UWB, 레이더는 계속 돈다. 무선기가
`+READY`/`+RESET`을 알리거나 송신 명령이 세 번 연속 실패하면, 스레드는 포트를
닫았다가 다시 열어 짝 설정과 암호화를 다시 적용한다. 스트림은 계속 돈다. 상대가
조용하다는 이유만으로 무선기를 다시 시작하거나 다시 설정하지 않는다. 상대 상태는
정상적으로 만료된다.
