# Tailscale ingest 터널

**한국어** · [English](README.en.md)

Pi마다 SSH 터널 하나가 그 Pi의 데이터를 Mac 브로커로 나른다. 이 폴더에는 pi0805와
pi2305(Rider 2)용 Mac launchd 템플릿이 있다. 두 기기 모두 Tailscale이 연결되어 있어야
한다. SSH는 사용자/키에 기존 `pi0805` 별칭을 쓰지만, 목적지는 Pi의 검증된 Tailscale
MagicDNS 이름으로 고정하고 SSH 프록시는 끈다. Tailscale이 끊겼을 때 다른 네트워크로
넘어가면 안 된다. 다른 tailnet에서 쓰기 전에 호스트 이름과 별칭을 검토한다.

Pi 게시자는 여전히 `nats://127.0.0.1:14222`에 접속한다. SSH가 이를 Mac loopback 4222로
포워딩한다.
브로커는 loopback에 묶어 둔다. NATS 자격 증명은 비공개로 둔다.

Mac에서 이 디렉터리에 있는 상태로, 먼저 SSH 키와 호스트 키를 확인한다:

```sh
ssh -o HostName=pi0805.example-tailnet.ts.net -o StrictHostKeyChecking=yes \
  -o ProxyCommand=none -o ProxyJump=none -o BatchMode=yes pi0805 true
```

설치하기 전에 같은 Pi 포트를 차지하고 있는 기존 launchd 터널이 있는지 찾아 멈춘다. 롤백을
위해 그 plist는 `~/Library/LaunchAgents` 밖에 보존한다. 같은 포트를 차지하는 것을 둘 돌리지
않는다. 이전 터널을 멈춘 뒤:

```sh
agent="$HOME/Library/LaunchAgents/com.argos.tailscale-ingest-tunnel.plist"
mkdir -p "$HOME/Library/LaunchAgents" "$HOME/.config/argos/jetstream"
install -m 644 com.argos.tailscale-ingest-tunnel.plist "$agent"
plutil -insert StandardErrorPath -string "$HOME/.config/argos/jetstream/rider1-tunnel.log" "$agent"
plutil -insert StandardOutPath -string "$HOME/.config/argos/jetstream/rider1-tunnel.log" "$agent"
plutil -lint "$agent"
launchctl enable "gui/$(id -u)/com.argos.tailscale-ingest-tunnel"
launchctl bootstrap "gui/$(id -u)" "$agent"
```

같은 에이전트를 교체할 때는 설치하기 전에 `launchctl bootout
"gui/$(id -u)/com.argos.tailscale-ingest-tunnel"`을 실행한다. 새 에이전트는
`launchctl print`로 확인하고, 그 SSH 소켓은 `lsof -nP -a
-p PID -iTCP`로 살펴본다. Pi의 Tailscale 주소로 연결되어 있어야 한다. 그다음 데이터가
도착하는지 확인한다. `mac-server/argosctl/argosctl --host pi0805 status --json`이 Pi의 게시
상태를 보여 주고, 그 라이더의 새 `app.gps_points` 행에 최근 `received_at`이 있어야 한다.
`../../argos-pi/docs/TAILSCALE.md`를 참고한다.

## pi2305 (Rider 2)

Rider 2에는 `com.argos.pi2305-ingest-tunnel.plist`를 쓴다. 이 파일은 기존 `pi2305` SSH
별칭을 `pi2305.example-tailnet.ts.net`에 엄격한 호스트 검사와 프록시 없이 고정한다. 위와
같은 단계로 설치하되, 자기 레이블과 `rider2-tunnel.log`를 쓴다.

예전 `com.argos.pi2304-ingest-tunnel`은 2026-10-12에 내리고 그 plist를 LaunchAgents 밖에
백업했다. 데이터베이스 매핑을 바꾸기 전에 Rider 2의 브로커 비밀번호를 교체했고, 예전 자격
증명이 거부되는 것을 확인했다.
계획된 롤백 없이 Rider 2 터널 두 개를 함께 돌리거나 예전 게시자를 되살리지 않는다. 기존
Rider 2 스트림과 consumer는 비운 뒤 보존했다.

| | pi0805 | pi2305 |
| --- | --- | --- |
| 레이블 | `com.argos.tailscale-ingest-tunnel` | `com.argos.pi2305-ingest-tunnel` |
| SSH 별칭 | `pi0805` | `pi2305` |
| 고정 호스트 | `pi0805.example-tailnet.ts.net` | `pi2305.example-tailnet.ts.net` |
| 포워딩 | `14222` → Mac `4222` | 같음 |
| 로그 | `~/.config/argos/jetstream/rider1-tunnel.log` | `~/.config/argos/jetstream/rider2-tunnel.log` |

각 Pi의 `argos-sensor-stream`은 자기 `127.0.0.1:14222`에 접속한다.

이 파일들은 네트워크 터널만 관리한다. 브로커와 ingest는
[../nats/](../nats/README.md)에 있고, Mac에서 도는 모든 것의 시작 순서는
[../README.md](../README.md)에 있다.
