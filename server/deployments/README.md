# 배포

**한국어** · [English](README.en.md)

여기에는 현재 기록만 둔다.

- [pi2305-20261012](pi2305-20261012/README.md): 센서도 라이더도 없는 Pi 5의 첫 준비.

2026-10-11 배포 기록은
[../../docs/records/deployments/](../../docs/records/deployments/README.md)로 옮겼다. 그것은 과거 기록이며
그 스크립트는 다시 실행하지 않는다. 그 복구용 보관본은 [../backups/](../backups/README.md)에
있다.

지금 Pi를 배포하려면 Pi에서 `argos-pi` `main`을 pull하고, `make -C src`를 실행하고,
`argos-jetstream.service`를 재시작한다. [AGENTS.md](../../AGENTS.md)와
[RASPI.md](../../docs/hardware/RASPI.md)를 본다.

같은 2026-10-12 늦게 있었던 라이더 2 교체와 활성화:
[pi2305 교체 기록](../../docs/records/deployments/pi2305-rider2-20261012/).
