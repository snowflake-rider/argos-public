# Deployment records, 2026-10-11

[한국어](README.md) · **English**

Before/after status, logs, hashes and the scripts run during the 2026-10-11 Pi
deployments. **Do not rerun the scripts.** They target a system that no longer
exists: the Pi SQLite recorder, forwarder and matcher, the separate
`argos-lora.service` and `argos-rear-radar.service`, UWB/radar/LoRa ingestion on
the Mac, and `GET /v1/telemetry` / `GET /v1/lora` on `gps-api` were all removed
on 2026-10-12.

The recovery archives these folders mention were moved to
[../../backups/pi-recovery-20261011/](../../../server/backups/README.md), each prefixed
with its folder name:

| Named in the record | Now |
| --- | --- |
| `paired-release-20261011/pi0805-recovery.tar.gz` | `paired-release-20261011-pi0805-recovery.tar.gz` |
| `paired-release-20261011/pi2304-recovery.tar.gz` | `paired-release-20261011-pi2304-recovery.tar.gz` |
| `pi2304-direct-jetstream-20261011/pi-before-migration-backup.tar.gz` | `pi2304-direct-jetstream-20261011-pi-before-migration-backup.tar.gz` |
| `pi2304-uwb-local-only-20261011/pi-before-change-backup.tar.gz` | `pi2304-uwb-local-only-20261011-pi-before-change-backup.tar.gz` |

`SHA256SUMS` files and scripts in those folders still name the old locations.

To deploy a Pi today: pull `argos-pi` `main` on the Pi, run `make -C src`, and
restart `argos-jetstream.service`.
