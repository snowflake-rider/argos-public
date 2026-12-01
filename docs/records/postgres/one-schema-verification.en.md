# One-schema migration verification — 2026-10-11

[한국어](one-schema-verification.md) · **English**

Production `argos`, approximately 23:18 KST. Live migration committed in one
transaction; full consumer/API cutover took 11.2 seconds.

| Retained table in app | Rows at cutover |
|---|---:|
| users | 2 |
| sessions | 40 |
| gps_batches | 52,363 |
| gps_points | 52,363 |
| telemetry | 0 |
| matched_events | 2,114 |
| matched_points | 1,022 |
| events | 1,560 |
| rides | 5 |

Each retained its original OID, count, and both row-content digests under lock.
Both Timescale hypertables remain, with four GPS chunks. All four extensions
remain installed. No source values were rewritten.

- A full backup restore, forward/down/forward rehearsal, and fresh schema
  initialization passed before production changes.
- 84 ingestion/API/matched tests passed; four external broker/Pi tests skipped.
- Read permissions, GPS coverage/relationships, and 12 timestamp/missing-value
  fixtures passed on the live consolidated database.
- Both Pi GPS consumers caught up: pending=0, ack_pending=0. Fresh PostgreSQL
  receipt ages were 0.40 seconds (pi0805) and 0.23 seconds (pi2304).
- Existing event duplicate replay retained its byte-identical stored row.
- API health/users/sessions/latest endpoints and remote Tailscale Funnel health
  returned HTTP 200. New container source matches the edited host source.
- Five local Grafana SQL panels returned HTTP 200 with data frames. Grafana
  Cloud visibly showed both Pis FLOWING after saving the updated queries.
- TablePlus refreshed to nine tables and two derived views in app.
- No error lines appeared in bounded post-deployment consumer/API logs.
- Only the three databases created for this rehearsal/testing were removed.
  The live database list is argos, postgres, template0, template1.

These receipt checks do not assert a current valid satellite fix. GPS no-fix
readings continue to be retained without substituting coordinates or times.
Private detailed logs, two full backups, rollback image tags, and dashboard
backups are in the recovery folder documented in [README.md](../../../server/postgres/README.en.md).
