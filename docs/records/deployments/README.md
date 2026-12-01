# 배포 기록, 2026-10-11

**한국어** · [English](README.en.md)

2026-10-11 Pi 배포 중의 전/후 상태, 로그, 해시, 실행한 스크립트다.
**스크립트를 다시 실행하지 않는다.** 이 스크립트들이 겨냥한 시스템은 더 이상 없다.
Pi SQLite 기록기, 포워더, 매처, 분리된 `argos-lora.service`와
`argos-rear-radar.service`, Mac의 UWB/레이더/LoRa ingestion, `gps-api`의
`GET /v1/telemetry` / `GET /v1/lora`는 모두 2026-10-12에 제거되었다.

이 폴더들이 언급하는 복구 아카이브는
[../../backups/pi-recovery-20261011/](../../../server/backups/README.md)로 옮겨졌고,
각각 폴더 이름이 접두어로 붙었다:

| 기록에 적힌 이름 | 현재 |
| --- | --- |
| `paired-release-20261011/pi0805-recovery.tar.gz` | `paired-release-20261011-pi0805-recovery.tar.gz` |
| `paired-release-20261011/pi2304-recovery.tar.gz` | `paired-release-20261011-pi2304-recovery.tar.gz` |
| `pi2304-direct-jetstream-20261011/pi-before-migration-backup.tar.gz` | `pi2304-direct-jetstream-20261011-pi-before-migration-backup.tar.gz` |
| `pi2304-uwb-local-only-20261011/pi-before-change-backup.tar.gz` | `pi2304-uwb-local-only-20261011-pi-before-change-backup.tar.gz` |

그 폴더들의 `SHA256SUMS` 파일과 스크립트는 여전히 예전 위치를 가리킨다.

오늘 Pi를 배포하려면: Pi에서 `argos-pi` `main`을 pull하고, `make -C src`를 실행한
뒤 `argos-jetstream.service`를 재시작한다.
