# Argos Pi를 위한 Beszel

**한국어** · [English](README.en.md)

Beszel **0.21.0**이 Mac에서 `pi0805`, `pi2304`, `pi2305`를 모니터링한다. 2026-10-11(KST)에
공식 Darwin ARM64 허브와 Linux ARM64 에이전트로 설치했고, pi2305는 2026-10-12에 추가했다.
릴리스 SHA-256 체크섬은 `setup.py`에 고정되어 있으며 설치 전에 검사한다.

이 Mac에서 **http://127.0.0.1:8090/**을 열고 `admin@argos.local`로 로그인한다. 대시보드
비밀번호는 Dropbox 밖의 `~/.config/argos/beszel/admin-password`(0600)에 저장되어 있다. 출력하지
말고 복사한다.

```sh
pbcopy < ~/.config/argos/beszel/admin-password
```

별도의 PocketBase 유지보수 자격 증명은 같은 비공개 디렉터리의 `superuser-password`에 있다.
에이전트 페어링 토큰도 그곳과, Pi의 root 소유 `/etc/beszel-agent/agent.env` 파일에 있다.
이것들은 공개하지 않는다.

## 배포

| 구성요소 | 위치 / 연결 |
| --- | --- |
| Mac 대시보드 | `127.0.0.1:8090`, 현재 사용자의 `com.argos.beszel` LaunchAgent |
| Mac 바이너리 | `~/.local/share/argos/beszel/bin/beszel` |
| Mac 데이터베이스와 SSH 신원 | `~/.local/share/argos/beszel/data/` |
| Mac 로그 | `~/.local/share/argos/beszel/logs/` |
| pi0805 에이전트 | `100.64.10.1:45876`, Tailscale 전용 |
| pi2304 에이전트 | `100.64.10.2:45876`, Tailscale 전용 |
| pi2305 에이전트 | `100.64.10.3:45876`, Tailscale 전용; 연결된 센서 없음 |
| Pi 서비스 | `beszel-agent.service`, 부팅 시 활성화, 사용자 `beszel` |
| Pi 바이너리 | `/usr/local/bin/beszel-agent`를 거쳐 `/opt/beszel-agent/0.21.0/beszel-agent` |
| Pi 로컬 상태 | `/var/lib/beszel-agent/` |

Mac은 기존 Tailscale 네트워크를 거쳐 Beszel의 인증된 SSH 전송으로 각 에이전트에 연결한다.
에이전트는 자기 Tailscale 주소에만 바인딩한다. 대시보드는 Mac의 루프백 인터페이스에서 열린다.
새 Tailscale Serve 엔드포인트, 공개 엔드포인트, VPN 클라이언트는 설치하지 않았다.

허브는 이 Mac 사용자가 로그인할 때 시작되고 launchd가 살려 둔다. 끊김 없이 수집하려면 Mac을
깨어 있게 하고 Tailscale에 연결해 둔다. 세 에이전트 모두 부팅 시 시작되며 실패하면 재시작한다.
재부팅은 필요하지 않았고 시험하지도 않았다.

## 모니터링 대상

CPU, RAM, 디스크 공간과 I/O, 네트워크 트래픽, 온도, 가동 시간, Wi-Fi 신호, 시스템 서비스.
개요 화면의 온도는 pi0805의 RP1 센서를 CPU 온도로 착각하지 않도록 명시적으로 `cpu_thermal`을
쓴다. 기록은 1분 간격으로 남고, 상세 화면은 실시간 갱신도 지원한다.

네이티브 에이전트는 최근 시스템 서비스 저널 항목을 읽을 수 있다. Beszel 0.21.0은 시스템 서비스
관리자를 쓰므로, Argos의 **사용자** 서비스와 센서 최신성은 여전히 `argosctl`이 필요하다. Beszel
노드가 온라인이라고 해서 GPS fix, 최신 UWB나 레이더 측정, PostgreSQL 커밋이 증명되지는 않는다.
Beszel은 기존 PostgreSQL 수신 대시보드를 대신하지 않으며, 모든 로그의 중앙 보관소를 두지도
않는다. 외부 알림 전달은 설정하지 않았다.

## 운영

Argos 작업 공간에서:

```sh
python3 server/beszel/setup.py status
launchctl print gui/$(id -u)/com.argos.beszel
ssh pi0805 systemctl status beszel-agent.service --no-pager
ssh pi2304 systemctl status beszel-agent.service --no-pager
ssh pi2305 systemctl status beszel-agent.service --no-pager
```

Pi 하나를 등록하거나 다시 준비하려면 그 Pi를 명시적으로 고른다. 등록은 실행 중인 허브를 쓰고,
에이전트 설치는 고른 Pi의 Beszel 서비스만 재시작한다.

```sh
python3 server/beszel/setup.py register --host pi2305
python3 server/beszel/setup.py agents --host pi2305
```

`--host`가 없으면 `register`와 `agents`는 설정된 모든 Pi를 고른다. 허브를 전체 설치하면 Mac
허브가 재시작되고, 이어지는 에이전트 명령은 모든 Pi의 모니터링을 재시작한다.

```sh
python3 server/beszel/setup.py hub
python3 server/beszel/setup.py agents
```

Mac 도우미는 작업 공간 지침에 있는 기존 SSH 별칭과 보관된 sudo 자격 증명을 쓴다. 소유자는
pi2305가 pi0805의 보관된 로그인을 쓴다고 확인했다. 자격 증명은 명령 인수가 아니라 stdin으로
넘긴다. 배포 조율은 Mac에서 돌며, 이 설정은 Pi에 Python 런타임을 설치하거나 실행하지 않는다.

허브 복구용 백업을 하려면 LaunchAgent를 멈추고, 비공개 `data/` 디렉터리 전체를 비공개 자격 증명
디렉터리와 함께 복사한 다음, LaunchAgent를 다시 bootstrap한다. 기존 에이전트 등록이 유효하게
남으려면 데이터베이스와 그 SSH 신원을 함께 보존해야 한다.

## Grafana Alloy (퇴역)

2026-10-11에 Beszel이 pi0805의 Grafana Alloy를 대신했다(pi2304에는 Alloy가 없었다). 그 뒤 Alloy
패키지를 제거했고, 남은 설정(`/etc/alloy`, `/var/lib/alloy`, `alloy.service.d` drop-in, Grafana
apt 소스)은 2026-10-12에 지웠다. root 전용 설정 사본은 아직 pi0805의
`/var/backups/argos-alloy/beszel-migration-20261011-224430-v9Xm8B/config.tar.gz`에 있다. 예전
수집을 되살리려면 Alloy를 다시 설치하고 그 사본을 복원해야 한다. 이 작업을 한 일회성 스크립트는
[../../docs/records/beszel/](../../docs/records/beszel/retire-alloy-20261011.sh)에 남아 있다. 다시 실행하지
않는다. Mac의 Grafana Cloud PDC 서비스는 별개이며 아직 쓰고 있다.

## 검증

처음 두 노드는 `up`, 에이전트 버전 `0.21.0`, 그리고 CPU, 메모리, 디스크, 네트워크, 온도 측정값을
담은 연속된 저장 샘플을 보고했다. 대시보드 로그인과 두 노드 카드는 브라우저에서 확인했다.
에이전트는 활성화되어 동작 중이었고, 서비스 자동 재시작은 보고되지 않았다. 두 Pi 모두 최근 시스템
서비스 저널 항목을 Beszel로 읽는 데 성공했다. 기존 GPS 기록/발행과 LoRa 활동은 계속되었다.
마지막 점검과 기존 센서 상태의 한계는
[validation-20261011.json](../../docs/records/beszel/validation-20261011.json)을 본다.

2026-10-12에 같은 고정 에이전트와 systemd 유닛으로 pi2305를 추가했다. 등록에는 별도의 페어링
토큰과 그 Pi의 Tailscale 주소를 쓴다. 세 노드 모두 1분 간격의 연속 샘플과 함께 `up`을 보고했다.
pi2305의 에이전트는 자동 재시작 0회로 활성화되어 동작 중이었고, 샘플에는 CPU, 메모리, 디스크,
네트워크, CPU 온도(46.3 °C)가 들어 있었다. Mac 허브와 기존 에이전트는 계속 돌게 두었다. 새 Pi의
Argos GPSD와 스트림 사용자 서비스는 센서도 라이더 신원도 설정되지 않았으므로 비활성 상태로 남아
있다. 등록과 지표 점검은
[validation-pi2305-20261012.json](../../docs/records/beszel/validation-pi2305-20261012.json)을 본다.

출처: [Beszel 안내](https://beszel.dev/guide/what-is-beszel),
[시스템 서비스](https://beszel.dev/guide/systemd),
[고정한 릴리스](https://github.com/henrygd/beszel/releases/tag/v0.21.0).
