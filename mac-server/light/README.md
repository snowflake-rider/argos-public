# 주행 표시등

**한국어** · [English](README.en.md)

라이더 중 누구라도 주행하는 동안 Tapo L535E 전구를 켜는 작은 Mac 백그라운드 서비스다.
컨테이너도, Home Assistant도, Tapo 계정도 없다.

```text
central API (127.0.0.1:8767) → argos_light.py → matter.js shell → Matter over Wi-Fi → bulb
```

## 시작, 중지, 상태

```sh
lightctl status   # Is it running, is the bulb reachable, who is riding
lightctl stop     # Stop it and keep it off across login/reboot
lightctl start    # Start it and enable it at login
```

`~/.local/bin/lightctl`은 [lightctl](lightctl)에 연결되어 있다. 서비스는 LaunchAgent
`com.argos.light`이고, 로그는 `~/Library/Logs/Argos/light.log`, 최신 상태는
`~/.local/state/argos/light/status.json`이다. 멈춰 있을 때는 아무것도 전구를 제어하지
않으므로, 평소처럼 전구 스위치나 앱을 쓴다.

## 규칙

- **켜기:** 어떤 라이더든 15초 이내의 유효한 GPS fix로 5 km/h 이상을 10초 동안 계속
  유지한다.
- **끄기:** 3분 동안 아무도 그 조건을 만족하지 않았고, 이 서비스가 직접 켠 불일 때만 끈다.
  손으로 켠 불은 그대로 둔다.
- 데이터가 없거나, fix가 없거나, API에 닿지 못하면 "주행 중 아님"으로 센다. 측정된 속도
  0으로 보지 않는다.
- 명령은 상태가 바뀔 때만 보내며, 전구가 확인할 때까지 30초마다 다시 보낸다. 서비스를
  멈춰도 전구는 그 상태 그대로 둔다.

임계값은 [argos_light.py](argos_light.py) 맨 위의 상수다.

## 요구 사항

- Mac과 전구가 같은 Wi-Fi에 있고, 중앙 API가 돌고 있어야 한다.
- 2026-10-10에 `~/.local/share/argos-matter-test/`의 matter.js shell로 맺은 전구의 Matter
  페어링. 그 fabric은 `~/.matter/shell-535`에 있다(node 1, endpoint 1). 둘 중 하나라도
  지우면 전구를 다시 페어링해야 한다.
- Homebrew의 Node.js와 Python 3.

## 점검

```sh
python3 -m unittest discover -s mac-server/light/tests -v
python3 mac-server/light/argos_light.py --send probe   # read-only reachability
python3 mac-server/light/argos_light.py --send on      # or off
```

2026-10-12에 확인한 것: 로직 테스트 8개, 전구가 확인한 probe/off/on, 전구에 닿을 수
있다고 보고하는 LaunchAgent. 주행 규칙은 실제 주행으로 시험해 보지 않았다. 합성 GPS는
라이브 데이터에 주입하지 않는다.
