# 센서 자동 복구

**한국어** · [English](README.en.md)

`argos-watchdog`은 임시로 쓰는 프로젝트 보조 도구다. `argos-watchdog.timer`가 1분에
한 번 점검을 돌린다. `argosctl status --json`을 읽고 찾은 것에 따라 조치한다.
`argosctl` 자체는 읽기 전용으로 남는다.

| 발견 | 조치 |
| --- | --- |
| 필수 또는 활성화된 서비스가 `failed`나 `inactive` | 그 서비스를 재시작한다 |
| GPS 상태 갱신이 중단됨 | 미전송 데이터가 없을 때만 스트림, 이어서 GPSD를 재시작한다 |
| 상태는 갱신되지만 수신기 응답이 계속 없음 | GPSD만 다시 불러온다. 미전송 데이터는 유지한다 |

수신기가 계속 위성 정보를 보내지만 위치를 결정하지 못하는 경우와 수신기 응답이 끊긴 경우를 구분한다.
수신기가 지속적으로 응답하지 않으면 스트림의 미전송 GPS 큐를 보존하도록 GPSD만 다시 불러온다.

LoRa와 레이더는 센서 스트림 안에서 돈다. LoRa는 선택 사항이다.
모듈이 리셋되면 스트림이 무선기를 스스로 다시 설정한다. UWB는 선택 사항이다.
스트림은 없는 포트를 1초마다 다시 시도하고, watchdog은 오래된 UWB 거리에
대해 절대 조치하지 않는다(자동 USB 전원 재투입은 2026-10-12에 제거되었다.
스트림까지 재시작해 GPS를 끊었기 때문이다). 선택 사항인 레이더는
스스로 다시 연결하며, LoRa 상대가 오래된 것만으로는 이 Pi의 결함이 아니다.

어떤 발견이든 두 번 연속 점검에 나타나야 첫 조치를 한다.
같은 발견에 대한 이후 시도는 5분, 15분, 그 다음 60분을 기다린다.
발견이 사라지면 기록이 지워진다. 모든 조치는 로그로 남는다:

```sh
journalctl _SYSTEMD_USER_UNIT=argos-watchdog.service --since today
```

## 멈춘 UWB 모듈

멈춘 EBYTE UWB 모듈은 AT 명령과 USB 재열거를 무시한다. USB 전원을
끊어야만 복구된다. 이를 자동으로 하는 것은 없다. Pi 5에서는
`watchdog/argos-usb-power-cycle`이 직접 쓰는 도우미다. USB
포트 네 개를 모두 4초 동안 끄므로, USB Wi-Fi나 웹캠도 잠깐 끊긴다. 다른 라이더가
가까이 있는데 폰에 UWB 거리가 나오지 않을 때 직접 실행한다:

```sh
sudo install -o root -g root -m 755 watchdog/argos-usb-power-cycle /usr/local/sbin/   # once
sudo /usr/local/sbin/argos-usb-power-cycle
```

그 뒤 스트림이 스스로 포트를 다시 연다(저널에 `UWB opened`).
Pi 4(pi2304)에는 그런 스위치가 없다. 어댑터를 뽑았다가 다시 꽂는다.

## 설치

```sh
make -C watchdog all test
cp config/systemd/argos-watchdog.service config/systemd/argos-watchdog.timer ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user enable --now argos-watchdog.timer
```

## 유지보수와 제거

센서를 직접 다루기 전에 타이머를 멈춘다. 그렇지 않으면 watchdog이
멈춘 것을 다시 시작한다: `systemctl --user stop argos-watchdog.timer`.

제거하려면 타이머를 비활성화하고 유닛 파일 두 개와
`~/.local/state/argos-watchdog`을 지운다.
