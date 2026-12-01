# LD2451 후방 레이더 (C)

**한국어** · [English](REAR-RADAR.en.md)

주소를 고정해 연결하는 BlueZ D-Bus NUS 구독자다. 센서 스트림 안의 자기
스레드에서 돌며 선택 사항이다. `RADAR_ADDRESS`가 없으면 상태는 `disabled`이고,
링크가 끊겨도 GPS, UWB, LoRa는 멈추지 않는다.

## 빌드와 배포

Debian Raspberry Pi에서 `libglib2.0-dev`와 `pkg-config`를 설치한다. 수신기는
`make -C src`로 `src/build/argos-sensor-stream`에 함께 빌드되고,
`make -C src test`가 프로토콜 테스트를 돌린다.

스트림에 등록된 주소를 설정한다. `~/.config/argos/direct-stream.env`의
`RADAR_ADDRESS=`나 `config/pi0805/argos-jetstream.service.d/90-radar.conf` 같은
drop-in 중 하나를 쓴다. 주소는 `config/device-links.json`과 일치해야 한다. Mac 쪽
`mac-server/ble/install-device-link.py`가 레지스트리에서 그 drop-in을 쓴다
([BLE-DEVICE-LINKS.md](BLE-DEVICE-LINKS.md) 참고). 예전
`argos-rear-radar.service`, `127.0.0.1:8768`의 HTTP API,
`argos-radar` 바이너리는 소스와 두 Pi에서 모두 제거되었다. 수신기는 시스템 버스의 BlueZ를 쓰며
사용자의 기존 Bluetooth 권한이 필요하다. 이름으로 연결하거나 등록되지 않은
주소에 연결하는 일은 없다. 배정된 BLE 연결 하나는 수신기 하나만 맡아야 한다.

스트림은 프레임을 `/run/user/<uid>/argos-stream/status.json`의 `radar` 섹션으로
쓰며, 상태와 대상 필드는 예전 API와 같다. 데이터는 2초가 지나면 오래된
것으로 본다.

유효한 `N` 알림은 `radar_missing`을 뜻하고, 대상이 0개인 `T`는 실제로 비어 있는
감지 프레임이다. 없거나 오래되었거나 연결이 끊긴 데이터는 UNKNOWN과 쓸 수 있는
대상 없음으로 보고한다. 연결이 끊기면 프레임과 부분 줄 상태를 지운다. BlueZ
재시작과 BLE 연결 끊김은 같은 주소로의 탐색과 재연결을 일으킨다.

경고는 기존 프로토타입 임계값을 쓴다. 10 m 이하 또는 TTC 2초 이하로 다가오는
대상은 DANGER, 30 m 이하 또는 TTC 4초 이하는 WARNING, 그 밖에 다가오는 대상은
CAUTION이다. 다른 유효한 프레임은 SAFE다. 이것이 도로 안전을 보증하지는 않는다.

테스트(`src/tests/test_radar_protocol.c`)는 경고 단계, 실제 프로토콜 경계, 잘린 대상, 정수 오버플로,
쪼개지거나 합쳐진 알림, 너무 긴 줄에서의 복구, 중간에 들어간 NUL을 다룬다.
Pi에는 Python 런타임이나 테스트 의존성이 필요 없다.

## 코드 구성

| 파일 | 하는 일 | 테스트에 Bluetooth가 필요한가? |
| --- | --- | --- |
| `src/radar_protocol.c` | `N`/`T` 줄 파싱, BLE 조각 재조립, 대상별 경고 단계와 TTC | 아니오 |
| `src/radar_receiver.c` | BlueZ 연결 단계, 알림, 스냅샷 JSON | 예, disabled/disconnected 스냅샷은 제외 |

`radar_receiver.c`는 위에서 아래로 읽힌다. 공유 상태, BlueZ 도우미,
2초 `tick()` 상태 기계(탐색, 연결, 구독), BlueZ 시그널
핸들러, 그리고 스레드 진입점과 스냅샷 순이다.

구현은 BlueZ [device](https://bluez.readthedocs.io/en/latest/device-api/),
[GATT](https://bluez.readthedocs.io/en/latest/gatt-api/),
[adapter](https://bluez.readthedocs.io/en/latest/adapter-api/) D-Bus API를 따른다.
주소 선택은 인증된 페어링이 아니다. 펌웨어 본딩은 계속 꺼져 있다.
