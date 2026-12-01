# Unified GPS storage — 2026-10-12

[한국어](gps-points-verification.md) · **English**

Production cutover began at 2026-10-11T14:54:52.625506+00:00 (UTC). Updated consumers/API
were healthy in 9.707 seconds. Pis and JetStream stayed running.

- Preserved **56782 raw GPS rows** and **1022 inferred coordinates**.
- Every projected source row matched the replacement through EXCEPT ALL in both
  directions before switching. Original envelope and event records remain in
  checksum-verified binary recovery archives and the full paused-cutover dump.
- Existing users, sessions, and rides matched the pre-cutover snapshots.
- Both Pi raw streams resumed with receipt ages below one second; all four GPS
  durable consumers had zero pending/unacknowledged messages after catch-up.
- All **90 tests passed**, including concurrent repeated raw delivery, repeated
  matched delivery, whole-message rollback, lost ACK, broker retry, and offline
  resume against an isolated test broker. No tests were skipped.
- Actual rebuilt containers also passed restricted writer/API-role checks on a
  restored database. The current no-fix Pi readings do not generate fresh matched
  coordinates; matched writes were verified using Pi fixtures in isolated storage.
- Full backup restore, expansion reverse/forward, switch reverse/forward, and
  post-contraction binary restore were rehearsed. Rollback retained a point added
  after cutover in the unified staging table, rather than overwriting newer data.
- Authenticated health/users/sessions/latest API requests returned 200, as did
  remote Tailscale API health. Five local Grafana SQL panels returned data; the
  updated Cloud dashboard visibly showed both Pis FLOWING.
- gps_batches, matched_events, matched_points, and migration staging storage were
  removed with RESTRICT, only after reader/writer validation.
- Beekeeper refreshed to six actual app tables; gps_points was opened and sorted
  by received_at descending. The two compatibility views store no duplicate data.

Run [verify_gps_points.sql](../../../server/postgres/verify_gps_points.sql) for read-only schema, provenance,
view coverage, role, and receipt checks. Recovery instructions are in [README.md](../../../server/postgres/README.en.md).

Private evidence and recovery location:

`/Users/alexpereira/.local/state/argos/database-maintenance/20261011T234343-gps-points-unified/`
