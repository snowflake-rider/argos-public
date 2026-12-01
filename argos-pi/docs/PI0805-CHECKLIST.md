# pi0805 체크리스트: 단일 프로세스 센서 스트림

**한국어** · [English](PI0805-CHECKLIST.en.md)

pi0805/pi2304 쌍을 위한 과거 이전 체크리스트다.
라이더 2는 2026-10-12에 pi2305로 옮겨졌다. 현재 배포 안내는
[SENSORS-DEPLOY.md](SENSORS-DEPLOY.md)와 상위 작업 공간의 `RASPI.md`를 본다.

GPS, UWB, LoRa, 후방 레이더를 프로세스 하나(`argos-jetstream.service`)에서 돌리는
브랜치 `refactor/sensor-stream-consolidation`을 장치에서 처음 실행할 때 쓴 문서다.
**Mac 서버를 끈** 세션을 기준으로 썼다. 아래 어느 것도 브로커가 필요 없고,
발행 상태가 "disconnected"인 것은 예상된 결과다.

**완료.** 브랜치는 `main`에 병합되었고 두 Pi 모두 이를 돌린다. 2026-10-12에
예전 `argos-lora.service`와 `argos-rear-radar.service` 유닛 파일, 남아 있던
`lora/`, `rear-radar-c/`, `jetstream/` 빌드 폴더를 두 Pi에서 제거했다. LoRa와
레이더는 `argos-jetstream.service` 안에서 돈다. 따로 활성화하거나, 비활성화하거나,
되돌릴 유닛은 없다. 새로 배포할 때는 [SENSORS-DEPLOY.md](SENSORS-DEPLOY.md)를
쓴다.

pi0805의 SSH와 sudo 세부 정보는 `AGENTS.md`에 있다. 다른 곳에 복사하지 않는다.
pi0805에서는 모든 것을 사용자 `pi`로 실행한다.

| pi0805 | 값 |
| --- | --- |
| 라이더 | 1(상대는 pi2304, 라이더 2) |
| GPSD 장치 | `/dev/ttyAMA2` |
| LoRa UART | `/dev/ttyAMA0` |
| UWB | `/dev/serial/by-id/…5CDB259119…` |
| 레이더 주소 | `7C:E8:B1:D3:8B:4E` |

pi2304는 예전 서비스에 그대로 두어도 된다. LoRa 무선 프로토콜이 바뀌지 않았으므로
두 Pi는 여전히 서로 통신한다.

## 1. 자동 복구를 멈추고 현재 상태를 기록한다

- [ ] 변경 도중에 서비스를 다시 시작하지 않도록 watchdog을 멈춘다:
  ```sh
  systemctl --user stop argos-watchdog.timer
  ```
- [ ] 비교할 수 있도록 현재 상태와 서비스 목록을 저장한다:
  ```sh
  mkdir -p ~/argos-backup-$(date +%Y%m%d)
  cd ~/argos-backup-$(date +%Y%m%d)
  ~/argos-pi/cli/build/argosctl status --json > status-before.json
  systemctl --user list-units 'argos-*' --all > units-before.txt
  ```
- [ ] 설치된 유닛과 비공개 설정을 백업한다(Pi에만 남는다):
  ```sh
  cp -a ~/.config/systemd/user/argos-* .
  cp -a ~/.config/argos ~/.config/argos-lora .
  chmod -R go-rwx .
  ```

## 2. 브랜치를 가져온다

- [ ] 먼저 로컬 수정 사항을 확인한다. 예상하지 못한 것이 있으면 멈춘다:
  ```sh
  cd ~/argos-pi && git status --short
  ```
- [ ] 브랜치로 전환한다:
  ```sh
  git fetch origin refactor/sensor-stream-consolidation
  git checkout refactor/sensor-stream-consolidation
  ```
  `jetstream/`, `lora/`, `rear-radar-c/`는 추적 디렉터리에서 사라진다. 추적되지
  않는 예전 `build/` 폴더는 남을 수 있으며 더 이상 쓰이지 않는다.
  `lora/received/` 같은 무시된 녹화 데이터는 남는다.

## 3. Pi에서 빌드하고 테스트한다

- [ ] 빌드하고 네이티브 테스트를 실행한다:
  ```sh
  export PATH="$HOME/.local/bin:$PATH"
  make sensors && make test-sensors
  ```
- [ ] 다른 출력과 함께 다음이 나와야 한다:
  - `PASS direct stream: … UWB AT start check, UWB reopen after read error, restart when the port stays gone`
  - `LoRa protocol: … passed`
  - `protocol and warning-level checks passed`
  - `argosctl: … passed`, `argos-watchdog: … passed`
- [ ] 새 바이너리가 있다: `ls -l ~/argos-pi/src/build/argos-sensor-stream`

## 4. 설정을 확인한다(값만 보고, 키는 절대 출력하지 않는다)

- [ ] `grep -E '^(GPSD_DEVICE|UWB_DEVICE|ARGOS_PHONE_UDP|RADAR_ADDRESS)=' ~/.config/argos/direct-stream.env`
  가 `GPSD_DEVICE=/dev/ttyAMA2`와 pi0805 UWB 경로를 보여 준다.
  `RADAR_ADDRESS`는 아래의 pi0805 drop-in에서 오므로 여기서는 빼 둔다.
- [ ] `grep -E '^(LORA_PORT|LORA_RIDER)=' ~/.config/argos-lora/device.env`
  가 `LORA_PORT=/dev/ttyAMA0`과, 있다면 `LORA_RIDER=1`을 보여 준다.
- [ ] LoRa 키는 32자다: `wc -c < ~/.config/argos-lora/pair.key`가 `32`를 출력한다
  (끝에 줄바꿈이 있으면 `33`).
- [ ] `grep ARGOS_RIDER_ID ~/.config/argos/jetstream.env`가 `1`을 보여 준다.

## 5. 서비스를 전환한다

- [ ] 은퇴한 LoRa와 레이더 유닛이 설치되어 있지 않은지 확인한다(설치되어 있으면
  스트림에 필요한 LoRa UART와 BLE 연결을 잡고 있게 된다). 현재 Pi에서는 아무것도
  출력하지 않는다:
  ```sh
  systemctl --user list-unit-files 'argos-lora*' 'argos-rear-radar*' --no-legend
  ```
- [ ] 새 스트림 유닛과 pi0805 drop-in을 설치한다:
  ```sh
  cd ~/argos-pi
  cp config/systemd/argos-jetstream.service ~/.config/systemd/user/
  cp -R config/pi0805/argos-gpsd.service.d config/pi0805/argos-jetstream.service.d ~/.config/systemd/user/
  systemctl --user daemon-reload
  systemctl --user cat argos-jetstream.service
  ```
  `ExecStart=…/src/build/argos-sensor-stream`, `argos-lora/device.env` 줄,
  `RADAR_ADDRESS=7C:E8:B1:D3:8B:4E`를 확인한다.
- [ ] 시작한다:
  ```sh
  systemctl --user restart argos-gpsd.service argos-jetstream.service
  ```

## 6. 검증한다(Mac 꺼짐)

- [ ] 시작 줄에 라이더 1과 레이더가 나오고 `failed … exiting for restart`가 없으며,
  그 뒤에 `UWB opened`가 이어진다(`UWB unavailable: …; retrying`은 어댑터가
  없다는 뜻이다. 스트림은 그래도 돈다):
  ```sh
  journalctl --user-unit argos-jetstream.service -n 30 --no-pager
  ```
  기대값: `Direct JetStream started rider=1 … radar 7C:E8:B1:D3:8B:4E …`
  와 `Address-pinned radar 7C:E8:B1:D3:8B:4E`.
- [ ] 스트림이 재시작을 반복하고 있지 않다. 1분 간격으로 두 번 실행한다. 숫자가 늘면 안 된다:
  ```sh
  systemctl --user show argos-jetstream.service -p NRestarts -p ActiveState
  ```
- [ ] 상태를 살펴본다(`doctor`는 이유를 더한다):
  ```sh
  ~/argos-pi/cli/build/argosctl doctor --json
  ```

  | 필드 | Mac이 꺼져 있을 때 기대값 |
  | --- | --- |
  | `services.gpsd`, `services.gps` | `active` |
  | `sensors.gps.state` | 실외에서는 `fix`, 실내에서는 `no_fix`. 어느 쪽이든 `freshness`는 `fresh` |
  | `sensors.uwb` | pi2304의 UWB가 켜져 있을 때만 `fresh`. 아니면 `no_data` 또는 `stale` |
  | `sensors.lora.state` | pi2304가 켜져 있고 범위 안에 있으면 `available`. 아니면 `waiting` |
  | `sensors.radar.state` | ESP32에 전원이 들어와 있으면 `ok`. 없으면 `disconnected` 또는 `waiting` |
  | `publishing.state` | `disconnected`이며 `STREAM_DISCONNECTED` 경고가 붙는다. 예상된 결과다. |
  | `publishing.queued_messages` | Mac이 꺼져 있는 동안 늘어난다(RAM에만, 최대 2048) |

- [ ] LoRa와 레이더에는 자기 유닛이 없다: `systemctl --user is-active argos-lora.service argos-rear-radar.service`
  가 `inactive`를 두 번 출력한다.
- [ ] `ARGOS_PHONE_UDP`가 설정되어 있으면, `argosctl status`를 두 번 실행하는 사이에
  `publishing.phone_push_sent`가 늘어난다. 폰 피드는 Mac 없이도 동작한다.

## 7. 선택 사항: 장애 점검

자전거 옆에 누군가 있을 때만 한다. `journalctl --user-unit argos-jetstream.service -f`를 지켜본다.

- [ ] 레이더 끄기(ESP32 전원 차단): 레이더가 `disconnected`가 된다. 스트림은 계속
  돌고 `NRestarts`는 바뀌지 않는다. 다시 전원을 넣으면 몇 초 안에 다시 `ok`가
  된다.
- [ ] UWB 뽑기(시간 길이와 상관없이): 저널에 `UWB read error: …;
  reopening`과 `UWB unavailable: …; retrying`이 나오고, 다시 꽂으면 `UWB opened`가
  나온다. GPS와 레이더는 계속 돌고 `NRestarts`는 바뀌지 않는다.

## 8. 마무리

- [ ] 복구를 다시 켠다: `systemctl --user start argos-watchdog.timer`
- [ ] 새 상태를 예전 상태 옆에 저장한다:
  `~/argos-pi/cli/build/argosctl status --json > ~/argos-backup-$(date +%Y%m%d)/status-after.json`
- [ ] Mac이 돌아오면: `publishing.state`가 `available`이 되고, `queued_messages`가
  줄어드는 동안 `gps_acked`가 오른다.

## 되돌리기

별도의 LoRa와 레이더 서비스는 더 이상 없으므로, 되돌리기는 단일 스트림의 이전
커밋을 다시 빌드하고 저장해 둔 유닛 파일과 설정을 복원하는 것이다:

```sh
systemctl --user stop argos-jetstream.service
cd ~/argos-pi && git checkout <previous commit>
export PATH="$HOME/.local/bin:$PATH" && make sensors
B=~/argos-backup-YYYYMMDD   # the folder from step 1
cp -a "$B"/argos-jetstream.service* "$B"/argos-gpsd.service* ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user restart argos-gpsd.service argos-jetstream.service
systemctl --user start argos-watchdog.timer
```
