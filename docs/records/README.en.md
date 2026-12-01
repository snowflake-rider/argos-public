# Records (read-only history)

[한국어](README.md) · **English**

Evidence of what was done and checked: deployment logs, validation results,
screenshots, schema snapshots and the scripts that were run at the time.

- **Nothing here is run.** The scripts target systems that have since changed
  (Pi SQLite recorder, separate LoRa/radar services, old schemas). Read them,
  do not execute them.
- Nothing in the running system reads from this folder.
- Name new entries `<topic>-YYYYMMDD`. Do not edit old entries.
- Recovery archives are not kept here; they are in [../backups/](../../server/backups/README.md).

| Folder | Contents |
| --- | --- |
| `deployments/` | Pi deployment records from 2026-10-11 (see its README). The current pi2305 record stays in [../deployments/](../../server/deployments/README.en.md) |
| `history/` | Workspace-level notes from 2026-10-11: checks, the simplification review, Pi live verification and STM32 records |
| `validation/` | Pipeline and field validation runs from 2026-10-11 |
| `lora/` | LoRa checks from 2026-10-11, taken with the former separate `argos-lora.service` |
| `beszel/` | Beszel enrollment checks and the one-time Alloy retirement script |
| `grafana-cloud/` | Dashboard screenshots from 2026-10-12 |
| `argosctl/`, `argos-sensor-sim/` | First-version validation notes |
| `postgres-schema-20261011/` | Schema export before the 2026-10-12 simplification |
| `postgres/`, `ingest/`, `nats/`, `api/` | Filled by those components: retired migrations, verification reports, replay tools |
