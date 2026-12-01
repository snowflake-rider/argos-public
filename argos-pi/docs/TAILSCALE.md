# Tailscale 전용 네트워킹

**한국어** · [English](TAILSCALE.en.md)

Tailscale은 Argos 장치가 쓰는 유일한 지원 사설 네트워크다. SSH는 그 네트워크
위에서 인증과 루프백 포트 포워딩을 더할 뿐, 두 번째 VPN이 아니다. NATS 브로커나
녹화 어댑터를 LAN이나 공용 인터넷에 열지 말고, 대체 VPN 폴백도 설정하지 않는다.

## GPS 발행 경로

```text
GPSD -> argos-sensor-stream (C, bounded RAM queue)
  -> Pi 127.0.0.1:14222 -> SSH over Tailscale -> Mac 127.0.0.1:4222
  -> NATS JetStream -> master consumer -> PostgreSQL commit
```

Pi의 비공개 `~/.config/argos/jetstream.env`는
`NATS_URL=nats://127.0.0.1:14222`와 준비된 자격 증명을 담는다. C 발행기는
VPN이나 SSH 연결을 관리하지 않는다. Mac 사용자 LaunchAgent
`com.argos.tailscale-ingest-tunnel`이 리버스 터널을 맡고 실패 뒤 다시
연결한다. 그 소스 템플릿과 설치 안내는 상위 작업 공간의
`mac-server/network/` 아래, Pi 패키지 밖에 있다.

기존 pi0805 프로필은 SSH를 `pi0805.example-tailnet.ts.net`에 고정하고, 사용자와
키 선택에는 기존 `pi0805` SSH 별칭을 그대로 쓴다. 알려진 호스트 키를 요구하며
SSH 프록시 명령과 점프를 끈다. 장치 주소는 `tailscale status`나
`tailscale ip`에서 확인한다. 실패했을 때 LAN 주소로 바꿔 쓰지 않는다.
다른 Pi나 tailnet에는 설치 전에 템플릿을 고친다.

두 끝점 모두 실행 중이고 인증된 Tailscale 클라이언트가 필요하다. tailnet 정책은
Mac이 Pi의 TCP 22에 닿도록 허용해야 하고, 기존 SSH 권한도 루프백 리모트
포워딩을 허용해야 한다. 이 구성에서 브로커는 Mac 루프백에 머문다.

## 전달 확인

Mac에서 `launchctl print
"gui/$(id -u)/com.argos.tailscale-ingest-tunnel"`을 살핀다. 그 에이전트의 PID로 `lsof -nP -a -p PID
-iTCP`를 실행해, 수립된 SSH 소켓이 LAN 끝점이 아니라
두 Tailscale 주소를 잇는지 확인한다. Pi에서는:

```sh
tailscale status
ss -ltn | grep '127.0.0.1:14222'
systemctl --user is-active argos-jetstream.service
~/argos-pi/cli/build/argosctl status --json
```

`data.publishing`에서 `gps_acked`가 대략 1초에 한 번씩 오르고
`queued_messages`가 0에 가까워야 한다. 마지막으로 master consumer와
데이터베이스에 새 커밋이 생기는지 확인한다. 브로커 ACK만으로는 데이터베이스 커밋이 아니다.
문제를 해결하는 동안 자격 증명을 출력하지 않는다.

터널이 끊기면 스트림은 RAM에 메시지를 최대 2,048개(4 MiB)까지 두고, 그 이상의
새 측정값은 버린다. 재시작하면 큐를 잃는다. Tailscale, SSH, 브로커를 다시
쓸 수 있게 만들고 다시 이어지게 둔다.

## GPS API 읽기

기존의 인증된 GPS API는 TCP 8766에 그대로 있다. tailnet 클라이언트는
`http://pi0805.example-tailnet.ts.net:8766`과 기존 bearer 토큰을 쓴다. iPhone은
Tailscale에 연결되어 있어야 하고, Pi 엔드포인트가 그 이름이나 Pi의 현재
Tailscale IP로 설정되어 있어야 한다. 이 포트에는 의도한 읽기 주체에게만 접근을
허락하고, API 인증은 유지한다. 현재의 레거시 API는 모든 인터페이스에 바인딩하므로
호스트 방화벽이 여전히 중요하다. 그 리스너를 바꾸는 일은 발행기 터널과
별개이며, 로컬 호출자를 깨뜨리지 않아야 한다.

## 2026-10-11 정리

기존 실시간 GPS 터널은 이미 Tailscale을 쓰고 있었다. 예전 문서와
에이전트 이름이 낡았을 뿐이다. 이름을 바꾼 에이전트는 이제 SSH 별칭의 목적지에
기대지 않고 tailnet 호스트 이름을 고정한다. 발행기 코드, 데이터베이스,
자격 증명, 센서 설정은 바꾸지 않았다. pi0805의 은퇴한 VPN 방화벽 유닛은
이미 비활성/disabled 상태였고, 대체 VPN 인터페이스도 없었다.
root 소유로 설치된 그 파일들을 지우려면 관리자 권한이 필요하다. 이 파일들은
이 소스 패키지에 속하지 않는다.
