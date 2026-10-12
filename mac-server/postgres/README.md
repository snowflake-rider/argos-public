# Argos PostgreSQL

The live database is `argos`. Browse the `app` schema in Beekeeper Studio.
The read-only viewer configuration is documented in [db-viewer](../db-viewer/README.md).

| Table | Contents |
|---|---|
| users | Registered users, active status and assigned Raspberry Pi |
| sessions | One native iOS ride, controlled with Start/Pause/Resume/Finish |
| gps_points | Every received raw or inferred GPS point: Pi receivers (`pi0805`, `pi2304`) and, during a recorded ride, the paired iPhone (`iphone08` for `pi0805`, `iphone23` for `pi2304`, with `horizontal_accuracy_m` instead of satellites/fix/hdop; migration `20261012_020_gps_device_names.sql`) |
| telemetry | UWB, radar, LoRa, detection counts and video references |
| environment | STM32 room temperature, humidity and relative light, one row per board poll; not tied to a rider or ride. Added by migration `20261012_018_environment.sql` |

`location`, `matched_gps_points` and `rides` are read views. They store no extra rows.
GPS points outside a ride are kept for one minute, then removed by the every-minute
job `app.delete_points_outside_rides` (see `timescaledb_information.jobs`); points
that belong to a ride are kept.
`rides` lists only the GPS points recorded during a ride, with the rider's name
and the ride's start and stop; filter by `session_id` to see one ride.
PostgreSQL, PostGIS and TimescaleDB internal objects remain system-managed.

## iOS sessions

The iOS app sends its Google ID token to the Mac `/v1/session` API. The API verifies
the native client audience and active registered account, then selects the user's
assigned Pi. There is no caller-supplied email header or user ID for this operation.

PostgreSQL generates `session_id` with `gen_random_uuid()::text`. The iPhone creates
only `start_request_id`, a retry key. `started_at` and `stopped_at` are server times.
`paused_at` identifies the current pause; `pauses` retains completed pause ranges.
`revision` protects against stale commands from retries or a second phone.

- Start creates one recording session. One user may have one unfinished session.
- Pause keeps the session open and excludes later samples from the ride.
- Resume closes the pause interval and keeps the same session ID.
- Finish sets stopped_at, including when currently paused. A new Start gets a new ID.
- Unfinished sessions expire after 12 hours, retaining the previous limit.

GPS and telemetry keep their own `user_id` and `device`. Insert triggers attach a
sample to the matching recording interval using measurement time; if unknown,
only the membership calculation uses receipt time. Delayed deliveries respect
all pause intervals. Paused/out-of-session data has NULL session_id and remains
available to latest-location readers. Pi process identities stay in
`source_session_id`; a process restart never creates a ride.

Start/Pause/Resume/Finish do not control Pi collection. The phone also uploads
recorded GPS to the Mac API. Its device label follows the owned ride's Pi assignment,
including delayed uploads. [API contract](../api/README.md).

## Measurements

GPS delivery is append-only, including repeats after an uncertain ACK. `point_id`
is generated for every stored row. `source_session_id` prevents ownership conflicts
and map matching across process restarts. The unused legacy
`source_first_received_at` column was removed in migration 020.
`is_raw` distinguishes measured points from
map-matched/inferred points. Unknown sensor values remain NULL, valid zero remains
zero. The unused generated `location` geometry column and its spatial index were
removed in migration 030; the `app.location` read view remains. `received_at`
is the database arrival time; `point_time` remains the original measurement time.

| telemetry kind | Fields |
|---|---|
| detections | humans, bikes, cars |
| video | Original file path, checksum, size and times in payload |
| other | Unrecognised event data |

The `uwb`, `radar` and `lora` kinds and their columns (`distance_m`,
`target_count`, `connected`, `delivery_confirmed`) were removed on 2026-10-12,
after the Pis stopped sending them to the Mac. Their 80,891 rows are in
`backups/telemetry-uwb-radar-lora-20261012.csv.gz`.

`payload` preserves original JSON; `raw_payload` preserves original bytes.
Non-GPS events retain their existing delivery/event-identity retry checks.
Database commit precedes JetStream acknowledgment. Video files remain in the
recordings volume; the database holds their references.

```sql
SELECT session_id,user_id,device,started_at,paused_at,stopped_at,pauses,revision
FROM app.sessions ORDER BY started_at DESC;
SELECT received_at,kind,device,session_id,payload
FROM app.telemetry ORDER BY received_at DESC LIMIT 100;
```

## Installation, upgrade and recovery

Migration 020 names the paired phones and removes unused collection receipt
metadata. Build the API and ingestion release first, take a full backup, pause
only those writers, apply the migration, and start both updated services. Leave
the broker and Pi publishers running and retain the same consumer durables.
Never run the old writers against the schema after migration 020.

Fresh empty databases use `sql/schema.sql`. Never bootstrap over a populated DB.
The current upgrade uses migration 016 for iOS session metadata and migration 017
for retired task-result removal. Install the new session API and sensor consumer
before the latter. Preserve a full pg_dump and runtime/source snapshot first.

Historical schemas and their migration tools are retained in the private recovery
archive, outside the active project. Do not recreate retired tables or storage
schemas. The five-table baseline is the supported installation source.

Rollback is rehearsed against a restored full backup. Before any rollback, save
newer live data. Migration 017 down re-enables its prior constraint; recover the
removed rows from the private archive. Migration 016 down restores the previous
session membership function and columns; preserve newer pause metadata first.
Restore the corresponding saved API image. Never overwrite a live database with
an old whole-database dump.

Read-only checks: `verify_sessions.sql`, `verify_telemetry.sql`,
`verify_gps_points.sql`. [Deployment and verification](ios-sessions-verification.md).
