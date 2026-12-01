# USB로 연결한 EBYTE UWB 거리 측정

**한국어** · [English](UWB.en.md)

## 현재 상태

두 Pi 모두 `argos-sensor-stream`이 UWB 거리를 읽어 각각을
라이더의 폰으로 보내고([폰 피드](STREAM.md#폰-피드-udp)), 최신 값을
`argosctl`을 위한 로컬 RAM 스냅샷에 둔다. 2026-10-12부터 UWB는 Mac으로 보내지 않는다.
두 라이더가 폰에서 서로의 거리를 보게 할 뿐이다. Pi에는 UWB 기록이 남지 않는다. pi0805는
상대 `AA02`를, pi2305는 상대 `AA01`을 읽는다. 리더는 기존 무선
설정을 보존한다. 모듈에 명령을 보내지 않고 읽기만 한다. UWB는 선택 사항이다.
열리지 않는 포트나 읽기 오류는 1초마다 다시 시도하며 스트림을 멈추지
않는다([STREAM.md](STREAM.md) 참고).
맞는 상대의 유효한 거리만 보낸다. 거리가 없으면 이벤트가 없는 것이지,
거리가 0인 것이 아니다.

라이더 2의 USB 어댑터 `5CDB259220`은 2026-10-12에 pi2304에서 pi2305로 옮겨졌다.
모듈은 무선 설정을 그대로 유지한다. 아래 날짜가 적힌 pi23/pi2304 측정값은
이전 호스트에 있던 같은 하드웨어의 과거 기록이다.

단일 Pi의 전체 빌드, 배선, 서비스 설치, 현재 검증 한계는
[pi0805 프로필](PI0805-SENSORS.md)을 본다.

## 네이티브 C 검증 (2026-10-10)

두 Pi 모두 커밋 `1c62b87`에서 C 구현을 빌드하고 실행했다. C 도구가
짝을 설정하고, 모듈 리셋 전후로 모든 설정을 확인하고,
30초 동안 실제 거리 측정을 캡처했다. 두 명령 모두 성공적으로 끝났고,
각각 맞는 거리 패킷 59개와 인식되지 않은 시리얼 줄 0개를 얻었다.

| Pi | 상대 | 샘플 | 보고된 거리 | 평균 |
| --- | --- | --- | --- | --- |
| rider1 / pi0805 | AA02 | 59 | 5–27 cm | 17.31 cm |
| rider2 / pi23 | AA01 | 59 | 5–26 cm | 16.97 cm |

캡처는 각 Pi에
`~/.local/state/argos-uwb/verification-c-20261010.jsonl`로 저장되어 있다. 이는 보고된
거리이지 보정 결과가 아니다. Pi 재부팅이나 USB 전원 재투입은 시험하지 않았다.
파서와 시리얼 프레이밍 테스트는 두 Pi에서 통과했고, rider1은
xmake 릴리스 빌드와 테스트도 통과했다. AddressSanitizer와 UndefinedBehaviorSanitizer는
Mac과 rider1에서 통과했다. rider2는 UndefinedBehaviorSanitizer를 통과했으나,
AddressSanitizer는 그 Pi에서 주소 공간을 초기화하지 못했다.

## 이전 Python 검증 (2026-10-10, 15:44 KST)

두 USB 모듈이 리더 커밋 `2891141`로 서로를 감지하고 거리를 쟀다.
둘 다 펌웨어 `7530-0-11`, 채널 9, responder 하나,
500 ms 보고 간격을 보고한다. 각 30초 캡처는 성공적으로 끝났고,
맞는 거리 패킷 60개와 인식되지 않은 시리얼 줄 0개를 얻었다.

| Pi | 역할 / 주소 | 상대 | 샘플 | 보고된 거리 | 평균 |
| --- | --- | --- | --- | --- | --- |
| rider1 / pi0805 | Initiator AA01 | AA02 | 60 | 16–25 cm | 20.63 cm |
| rider2 / pi23 | Responder AA02 | AA01 | 60 | 16–24 cm | 20.12 cm |

실제 프레임 예: rider1 `P0,02AA,18cm,16dB`, rider2 `P,01AA,21cm`.
이는 무선 거리 측정 관찰값이지, 보정된 실측 거리가 아니다.
두 Pi 모두 파서/시리얼 명령 테스트 일곱 개를 모두 통과했다. 이 캡처 전에
설정을 다시 읽어 확인하고 각 모듈을 리셋했다. Pi 전체 재부팅이나 USB
전원 재투입 시험은 하지 않았다. 캡처는 각 Pi의
`~/.local/state/argos-uwb/verification-20261010.jsonl`에 저장되어 있다.

## 운용

`src/uwb_sensor.c`는 EWT550 USB 테스트 보드(921600 baud, 8N1) 위의
EWM550-7G9T10SP 일대다 펌웨어를 termios, poll, flock으로 읽는다. 스트림과
벤치용 리더 `uwb_main.c`(`uwb-sensor`)가 모두 이를 쓰며,
어느 쪽도 모듈에 명령을 보내지 않는다.

`~/argos-pi/src`에서 빌드한다:

```sh
make build/uwb-sensor build/test-uwb-sensor
./build/test-uwb-sensor
```

재사용 가능한 헤더는 `src/uwb_sensor.h`다. `uwb_parse()`는 패킷 하나를 정규화하고,
`uwb_open()`, `uwb_read_line()`, `uwb_close()`는 시리얼 연결을 관리한다.
리더는 쪼개진 입력을 이어 붙이고, 잘못되었거나 유한하지 않은 값을 거부하고,
너무 길거나 NUL이 든 프레임을 버리고, 연결 끊김을 감지한다. Ctrl+C는
포트를 닫고 원래 터미널 설정을 되돌린다.

항상 안정적인 USB 경로를 명시적으로 고른다. rider1의 웹캠도
시리얼 포트를 노출한다.

```sh
ls -l /dev/serial/by-id/
```

두 Pi에서 실제 거리 패킷을 읽는다. `--require-range`는 캡처 시간 동안
지정한 상대가 유효한 거리를 내지 않으면 2로 종료한다.
상태 줄이나 RSSI만으로는 거리 측정 성공으로 치지 않는다. 이는
Tailscale이나 LAN 연결과 상관없이 RF 통신을 검증한다.

```sh
# Rider 1
./build/uwb-sensor --port /dev/serial/by-id/usb-1a86_USB_Single_Serial_5CDB259119-if00 read --duration 20 --peer AA02 --require-range
# Rider 2
./build/uwb-sensor --port /dev/serial/by-id/usb-1a86_USB_Single_Serial_5CDB259220-if00 read --duration 20 --peer AA01 --require-range
```

출력은 JSON Lines이며, UTC 수신 타임스탬프(`timestamp_ms`, Unix 밀리초), 원시 패킷, 상대 주소,
센티미터/미터 단위 거리, 선택적인 dB 단위 SNR, 슬롯, sleep 플래그가 들어 있다.
시험한 7530-0-11 펌웨어는 주소를 하위 바이트부터 출력한다(설정한 상대
`AA02`가 `02AA`로 나온다). `peer_address`는 설정한 주소로 정규화되고,
`peer_address_raw`는 패킷의 표현을 그대로 담는다.
인식되지 않은 줄은 `serial` 이벤트로 보존된다. 계속 포그라운드로 읽으려면
`--duration`을 뺀다. 별도의 UWB 서비스는 필요 없다.
두 Pi 모두 `argos-jetstream.service`가 UWB 포트를 맡는다. 독립 도구를
쓰기 전에 이를 멈추고, 끝나면 다시 시작한다.

EBYTE가 밝힌 30 cm 정확도는 이 구성의 보정 결과가 아니다.
첫 시험에서는 안테나를 금속에서 떨어뜨리고 서로 마주 보게 둔다.

## 모듈 설정

설정은 모듈에 저장되므로, USB 어댑터를 다른 Pi로 옮겨도 모듈과 함께 간다.
두 모듈 모두 펌웨어 `7530-0-11`, 채널
9, responder 하나, 500 ms 간격으로 돈다:

| Pi | 역할 | 주소 | 상대 |
| --- | --- | --- | --- |
| rider1 / pi0805 | Initiator(`ROLE` 1) | `AA01` | `AA02` |
| rider2 / pi2305 | Responder(`ROLE` 0) | `AA02` | `AA01` |

새 모듈은 role 0, 채널 9, source `AA00`, peer `AA00`,
500 ms 간격으로 시작하며, 거리를 재려면 먼저 짝을 지어야 한다.

`uwb-sensor`에는 더 이상 `inspect`와 `configure`가 없다(2026-10-12에 제거, 이들이 있던
마지막 버전은 커밋 `f78a8d5`). 설정을 읽거나 바꾸려면
`argos-jetstream.service`를 멈추고, 시리얼 터미널에서 921600
baud, 8N1로 포트를 연 뒤, CR/LF 없이 명령을 입력한다. 펌웨어는
줄 끝 문자가 붙은 설정 명령을 `+ERROR 2`로 거부하고, 줄 끝 문자가 붙은 버전
조회는 무시한다. 응답과 거리 패킷은 CRLF로 구분된다.

| 보내는 것 | 응답 |
| --- | --- |
| `+++` | `AT_MODE`. 거리 측정이 멈춘다 |
| `AT+VERSION` | `VERSION:7530-0-11` |
| `AT+ROLE=?`, `AT+CH=?`, `AT+RESPONDER_NUM=?`, `AT+INTV=?` | `ROLE:1`, `CH:9`, `RESPONDER_NUM:1`, `INTV:500` |
| `AT+SRCADDR=?` | `SRC_ADDR:AA01` |
| `AT+DSTADDR=?` | `DST_ADDR:AA020000000000000000`, 또는 다섯 줄 `DST_ADDR1:AA02` … `DST_ADDR5:0000` |
| `AT+ROLE=1`, `AT+CH=9`, `AT+RESPONDER_NUM=1`, `AT+INTV=500` | `+OK` |
| `AT+SRCADDR=AA01` | `+OK` |
| `AT+DSTADDR=AA020000000000000000` | `+OK` |
| `AT+RESET` | `+OK`. 모듈이 다시 시작한다. `+++`를 다시 보내고 설정을 다시 읽는다 |
| `AT+EXIT` | 거리 측정이 다시 시작된다 |

변경은 영구적이다. 두 모듈은 같은 채널을 써야 한다.

프로토콜 출처: [EBYTE 영문 매뉴얼](https://www.cdebyte.com/pdf-down.aspx?id=4374),
5장, 6.2절, 8장. 예전의 일대일 펌웨어는 일대다 버전과
호환되지 않는다.
