# GPS device names and unused metadata — 2026-10-12

[한국어](gps-device-cleanup-verification.md) · **English**

Applied migration `20261012_020_gps_device_names.sql` to the live `argos` database
at **02:43:05 KST**. Updated API replicas and ingestion were running by 02:43:11.

## Result

- `app.gps_points.device` accepts `pi0805`, `pi2304`, `iphone08`, and `iphone23`.
  Phone uploads derive the label from the authenticated user's owned ride:
  pi0805 → iphone08; pi2304 → iphone23. These are paired rider labels, not
  hardware identifiers. Clients cannot supply the label.
- Phone history selects the corresponding stored device while retaining the
  existing `source='iphone'` API category and cursor format.
- Removed `source_first_received_at` from the live table, canonical schema,
  raw and matched writers, and current verification queries. GPS now has 19 columns.
- Kept `source_session_id`: ingestion checks source ownership and map matching
  uses it to reject connections across collection-process restarts.
- Kept `received_at`: Timescale partitions by it; ingestion cursors, route snapshot
  pagination, latest-receipt checks, and no-GPS-time observations use it.

## Verification

- All 34 API tests passed, including both phone labels, cross-user rejection,
  caller-supplied device rejection, repeated appends, pause intervals and phone
  route pagination. Existing GPS reader and Google identity tests passed.
- All 39 selected ingestion/matching tests passed, including real PostgreSQL raw
  and inferred writes, ownership checks, rollback, repeated delivery and stored
  native Pi matcher fixtures. Broker-outage scenarios were not rerun in this change.
- Restored the full pre-change backup into a disposable database. Its 7,748 original
  GPS rows and all other original application rows matched their pre-migration
  hashes. Legacy phone fixtures mapped correctly inside and outside rides, including
  a historical ride whose Pi differed from the user's current assignment.
- Recovered the removed receipt metadata exactly from a saved copy in the rehearsal.
- Took another full backup while API/ingestion writers were paused. All **8,535**
  existing GPS rows retained the same hash over the retained columns after migration
  and after ingestion resumed. No production phone rows required renaming.
- At 02:44:44 KST, pi0805 and pi2304 had appended 101 and 100 further GPS rows;
  latest database receipt ages were 0.12 s and 0.25 s. No synthetic GPS was inserted
  into production. Both API replicas were healthy; HTTP `/health` returned 200.
- Live `verify_gps_points.sql` and `verify_sessions.sql` passed. All three existing
  JetStream durables had zero queued messages; one GPS message was in flight at the
  inspection instant. Broker and Pi publishers were left running during cutover.
- Running API and ingestion source hashes match the verified release.

## Recovery

Private source snapshots, previous image IDs, full `before.dump` and `cutover.dump`
backups, checksums, exact `source-receipts.csv`, test logs and verification evidence:

`/Users/alexpereira/.local/state/argos/database-maintenance/20261012T023242-gps-device-cleanup/`

For a rollback, preserve a new backup first. Restore the cutover backup into a
separate database and extract the original `source_first_received_at` values by
`(point_id, received_at)`; do not overwrite live data with the old whole database.
Restore writer/schema compatibility together. For post-cutover rows no original
collection-first timestamp exists; leave it unknown or explicitly derive it rather
than representing a reconstructed value as an original observation. The retained
source snapshot and images are for recovery, not instructions to revert unrelated
changes made concurrently to the API.

Restore rehearsal followed the [Timescale logical-backup procedure](https://www.tigerdata.com/docs/deploy/self-hosted/backup-and-restore/logical-backup).
