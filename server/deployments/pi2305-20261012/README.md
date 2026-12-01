# pi2305 설치 — 2026-10-12 KST

**한국어** · [English](README.en.md)

센서가 없는 새 Pi를 현재 pi0805 빌드 환경으로 준비했다. 배정되지 않은 장치이며, 기존 두 라이더
중 누구로도 발행하지 않는다.

## 장치와 접근

- Raspberry Pi 5 Model B Rev 1.0, 4 GB RAM, Debian 13.7 ARM64.
- 호스트 이름 `pi2305`; 이더넷 MAC `2c:cf:67:12:98:a5`.
- 부트스트랩 DHCP 주소 `192.168.2.6`; Mac과 1 Gbit/s 전이중 이더넷으로 연결.
- Tailscale `100.64.10.3`, `pi2305.example-tailnet.ts.net`.
- 이 Mac에서 사용자 `pi`로 `ssh pi2305`를 써서 연결한다.
- 전용 키 `~/.ssh/pi2305_ed25519`; 부트스트랩 호스트 키는 `~/.ssh/pi2305_known_hosts`에
  고정되어 있다. 원래의 Mac SSH 설정은
  `~/.config/argos/new-pi-setup/ssh-config.before-pi2305`에 보존했다.
- 사용자는 부트스트랩 계정이 pi0805의 기존 로그인을 쓴다고 확인했다. 이 보고서에는 비밀번호나
  Tailscale 인증 자료를 기록하지 않는다.

처음 접근은 직접 연결한 이더넷 링크로 했다. 사용자가 Tailscale 등록을 마친 뒤, SSH와 Mac
`argosctl` 런처를 Tailscale 위에서 검증했다. 앞으로의 접근은 Tailscale만 쓴다.

## 설치한 환경

- Tailscale **1.104.1**, pi0805와 같은 버전, 공식 Debian Trixie
  [stable 저장소](https://pkgs.tailscale.com/stable/#debian-trixie)에서 설치.
  `tailscaled.service`는 활성화되어 동작 중이며, 사용자 lingering이 켜져 있다.
- `~/argos-pi`: 깨끗한 얕은 Git 체크아웃, 브랜치 `main`, 커밋
  `487cb43388d68181b71592995fe8a0f517512371`. 설치 시점에 Mac 소스, 그리고 pi0805의 깨끗한
  추적 소스와 모두 일치했다. GitHub 자격 증명은 복사하지 않았다. 같은 2026-10-12 늦게 이
  체크아웃에 자체 읽기 권한을 주었다. 이 Pi에서 만든 키(`~/.ssh/id_ed25519_argos_pi_pi2305`)를
  저장소에 읽기 전용 배포 키 "pi2305 read-only checkout"으로 등록했고, origin은
  `git@github.com:snowflake-rider/argos-pi.git`이다. 그다음 `4982f2c`로 fast-forward했으며,
  아무것도 다시 빌드하지 않았다.
- xmake **3.1.1+20261006**, pi0805의 사용자 로컬 설치에서 복사.
- GPSD/libgps **3.25**, `~/.local/share/argos-gps/gpsd/runtime`에 있으며 pi0805에서 복사.
  시스템 GPSD 서비스는 추가하지 않았다.
- NATS C는 `~/.local/share/argos-stream-test/nats.c`에 있고, 리비전은
  `d3c6691edd6d8ca355e3bdc9f63059b2e3bb83fa`다. 정적 라이브러리는 문서에 적힌 루프백/SSH
  설정(TLS/공유 라이브러리, 예제, 레거시 스트리밍 비활성화)으로 pi2305에서 빌드했다.
- 설치했거나 확인한 것: build-essential, Git, CMake, pkg-config, GLib/GIO 개발 패키지,
  BlueZ, USB/Bluetooth/D-Bus 런타임 라이브러리, curl, CA 인증서, rsync, Ninja, GDB, htop,
  strace, ethtool, gpiod, ncdu, tree, zsh, Tailscale 아카이브 키링. 배포판 업그레이드는 하지
  않았다.
- `~/.local/bin/argosctl`과 `argos-sensor-stream`은 빌드된 바이너리를 가리킨다. 새로
  로그인하면 이 명령들과 xmake가 PATH에서 찾아진다.

복사한 런타임의 지문은 pi0805와 정확히 일치했다.

| 파일 | SHA-256 |
| --- | --- |
| `~/.local/bin/xmake` | `0b4ed35ab7a35de28da9b4899800a141b10ea3eec37d4607e795eae6f3d76140` |
| GPSD 런타임 `usr/sbin/gpsd` | `5cb7fb4f9b409a28d7809e826c9ecc5dc587db2a9ea532ba0b8ca66b0c0ff1b7` |
| GPSD 런타임 `usr/lib/aarch64-linux-gnu/libgps.so.30` | `a11311c7d3c58394a1cf6a0a06d5b9c5fe8a8fef5bc64d229ef364d3ed22c678` |

## 센서 상태

정식 `argos-gpsd.service`와 `argos-jetstream.service`는 사용자 유닛으로 설치되어 있지만
**비활성화되어 있고 동작하지 않는다**. watchdog 바이너리는 빌드했지만, 그 타이머는 설치하거나
활성화하지 않았다. 폰 API는 설정하지 않았다.

소유자의 후속 요청에 따라 2026-10-12에 Beszel **0.21.0** 모니터링을 설치하고 활성화했다.
에이전트는 pi0805와 같은 유닛과 고정 릴리스를 쓰고, `100.64.10.3:45876`에서만 수신하며, 자기
페어링 토큰을 가진다. 기존 Mac 허브가 시스템 지표를 수집한다.
[Beszel 운영](../../beszel/README.md)과
[검증](../../../docs/records/beszel/validation-pi2305-20261012.json)을 본다.

센서 장치는 연결되어 있지 않다. UART 오버레이, 하드웨어별 서비스 재정의, USB/BLE 바인딩, 라이더
신원, NATS 자격 증명, LoRa 페어링 키, 폰 UDP 대상, Mac ingest 터널은 설정되지 않은 채로 남아
있다. 수집을 시작하기 전에 이 장치에 맞게 설정한다. 실행 중인 pi0805나 pi2304의 신원을 복제하지
않는다. 이 기기의 앞으로의 역할을 정할 때는 공유 애플리케이션이 지원하는 라이더/장치 레이블도
지켜야 한다.

`argosctl status`는 `STREAM_UNAVAILABLE`, 비활성 서비스, `profile: unknown`과 함께 종료
코드 1을 돌려준다. 단계적으로 준비 중이고 등록되지 않은 하드웨어에서 기대하는 결과다. 이것은
센서나 실시간 발행 테스트가 성공했다는 뜻이 아니다.

## 검증

- `make test-sensors` 통과: 네이티브 탐색, UWB, GPSD, protobuf, OSRM 클라이언트 픽스처,
  스트림, LoRa, 레이더, CLI, watchdog 정책 테스트. 이 테스트들은 격리된 픽스처를 쓰며, 실운영
  브로커에는 합성 샘플을 보내지 않았다. 전체 출력: [build-tests.log](build-tests.log).
- 스트림의 공유 라이브러리는 사용자 로컬 libgps를 포함해 모두 풀린다.
- Git 작업 트리는 깨끗하다. 첫 Mac 아카이브가 끌어들인 AppleDouble 메타데이터는 제거했고, 보관된
  Mac 소스 아카이브는 `COPYFILE_DISABLE=1`로 다시 만들었다.
- Tailscale 등록, MagicDNS, 키 인증 `ssh pi2305`,
  `tools/argosctl/argosctl --host pi2305 status --json`을 검증했다. 센서 없는 상태에서
  기대하는 결과는 [status-no-sensors.json](status-no-sensors.json)이다.
- 실패한 시스템 서비스 없음. 점검한 온도는 45.5 °C, throttling은 `0x0`.
- 기존 Mac 수집은 최신 상태를 유지했다. pi0805와 pi2304 모두 직전 20초 동안 GPS 기록 20개를
  커밋했고, 가장 새로운 수신은 1초 미만이었다.

배포 조율에는 Mac 전용 [remote.py](remote.py)를 썼다. Pi 센서 파이프라인에는 Python을 추가하지
않았다. 소스/런타임 전송 아카이브는 pi2305의 `~/.cache/argos-bootstrap/20261012/`에 있다.
`~/.config/argos/new-pi-setup/`의 Mac 사본은 2026-10-12에 지웠다(pi2305는 GitHub에서
`argos-pi`를 pull한다). 재부팅은 필요하지 않았다.
