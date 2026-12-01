# Argos PostgreSQL

[한국어](README.md) · **English**

The Mac's one database: container `argos-postgres-postgres-1` (TimescaleDB/PostGIS
image), database `argos`, application schema `app`, on Mac loopback port 5432.
Browse it in Beekeeper Studio with the read-only login described in
[db-viewer](../db-viewer/README.en.md).

## Files

| File | Purpose |
|---|---|
| `sql/schema.sql` | The whole current schema. The only source for a new empty database; also mounted by the simulation stack and loaded by the ingest and API tests |
| `compose.yaml`, `environment.yaml` | The container. The running container was created from both files, so pass both |
| `postgres.env` | Administrator credentials (not in Git) |
| `apply-schema.sh` | Loads `sql/schema.sql` into an empty `argos` database; refuses when tables exist |
| `verify_sessions.sql`, `verify_telemetry.sql`, `verify_gps_points.sql` | Read-only checks of the live schema |
| `roles.py`, `sql/roles/` | One definition per database login (attributes, settings, grants) and the helper that applies it with a password |
| [SCHEMA_REVIEW.md](SCHEMA_REVIEW.en.md) | One-paragraph summary of what is stored |

Applied migrations, verification reports and the Ilsan demonstration data are
history, kept in [../../docs/records/postgres/](../../docs/records/postgres/).

## Run and check

From `server/postgres`:

```sh
docker compose -f compose.yaml -f environment.yaml up -d
docker compose -f compose.yaml -f environment.yaml ps
# Read-only checks, as the administrator inside the container:
docker compose exec -T postgres sh -c 'exec psql -X -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d argos' < verify_sessions.sql
```

The data is in the external Docker volume `argos-postgres-data`.
There is no test suite in this folder: the schema is exercised by the
[ingest](../ingest/README.en.md) and [API](../api/README.en.md) tests, which load
`sql/schema.sql` into a disposable database, and by the
[simulation stack](../../tools/sim-stack/README.en.md).

## Tables

| Table | Contents |
|---|---|
| users | Registered users, active status and assigned Raspberry Pi |
| sessions | One native iOS ride, controlled with Start/Pause/Resume/Finish |
| gps_points | Every received raw or inferred GPS point: Pi receivers (`pi0805`, `pi2305`, historical `pi2304`) and, during a recorded ride, the paired iPhone (`iphone08` for `pi0805`, `iphone23` for `pi2304`/`pi2305`, with `horizontal_accuracy_m` instead of satellites/fix/hdop) |
| telemetry | Detection counts and video clip references (UWB, radar and LoRa were removed on 2026-10-12; see Measurements) |
| environment | STM32 room temperature, humidity and relative light, one row per board poll; not tied to a rider or ride |

`rides` and `ride_paths` are the only views; they store no rows of their own.
`ride_paths` is the one use of PostGIS: one row per ride with `distance_m`,
`moving_s` and the route line `path`, calculated from the measured points of one
GPS source (the paired phone when it has data, otherwise the Pi). The Grafana
rider-stats dashboard reads its distances from it. The former `location` and
`matched_gps_points` compatibility views were dropped (migration 040): read
`gps_points` and filter on `is_raw`.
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
including delayed uploads. [API contract](../api/README.en.md).

## Measurements

GPS delivery is append-only, including repeats after an uncertain ACK. `point_id`
is generated for every stored row. `source_session_id` prevents ownership conflicts
and map matching across process restarts. The unused legacy
`source_first_received_at` column was removed (migration 020).
`is_raw` distinguishes measured points from
map-matched/inferred points. Unknown sensor values remain NULL, valid zero remains
zero. The unused generated `location` geometry column and its spatial index were
removed (migration 030). `received_at`
is the database arrival time; `point_time` remains the original measurement time.

| telemetry kind | Fields |
|---|---|
| detections | humans, bikes, cars |
| video | Original file path, checksum, size and times in payload |
| other | Unrecognised event data |

The `uwb`, `radar` and `lora` kinds and their columns (`distance_m`,
`target_count`, `connected`, `delivery_confirmed`) were removed on 2026-10-12,
after the Pis stopped sending them to the Mac. Their 80,891 rows are in
`../backups/postgres-rows-20261012/telemetry-uwb-radar-lora-20261012.csv.gz`.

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

## Rider 2 hardware replacement

The current Rider 2 assignment is `pi2305`; its phone label remains `iphone23`.
Earlier rides and GPS retain `pi2304`. Both Pi names remain valid in the device
checks, the phone pairing function, and the API's historical readers.

For an existing database, `sql/assign-rider2-pi2305.sql` performs the change in
one transaction. It refuses an unexpected rider assignment or an unfinished
Rider 2 ride. Back up the database, stop the old Pi publisher, and confirm that
the existing `rider2-postgres` consumer has no pending or unacknowledged packets
before applying it. Ingest assigns each Pi packet the rider's current `userpi`
when it consumes the packet, so a queued packet must drain before reassignment.

From this directory, in the same maintenance window as deploying the matching
API image:

```sh
docker exec -i argos-postgres-postgres-1 sh -c \
  'exec psql -X -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d argos' \
  < sql/assign-rider2-pi2305.sql
```

The script updates only the current user assignment and tailnet addresses;
existing session and GPS rows are untouched. Keep the Rider 2 stream, subject,
credential and durable consumer. A new durable consumer would replay retained
GPS and append duplicate rows. No ingest or matcher restart is required.

## New empty database

`sql/schema.sql` is the only installation source. A new Docker volume loads it
automatically (see `compose.yaml`); for an existing empty `argos` database run
`sh apply-schema.sh`. Never load it over a populated database, and do not rerun
the historical migrations in `../../docs/records/postgres/migrations/`: they are already
applied to the live database and are included in `schema.sql`.

**Required step after a fresh install: set each rider's Google email.**
`schema.sql` creates user 1 on `pi0805` and user 2 on `pi2305`, so Pi points get
their device and join rides at once. The API still refuses a rider's sign-in
until `userid` holds their Google email. As the administrator:

```sql
UPDATE app.users SET userid='<rider Google email>' WHERE user_id=1;  -- and user 2
```

The simulation stack copies the live `app.users` rows over these two
(`database()` in `../../tools/sim-stack/simctl`). The schema holds no logins or grants. Each of the five service logins is defined
once, in `sql/roles/<role>.sql` (attributes, settings and grants, no password),
and applied by `roles.py` from the service's own setup script, which keeps the
password file:

| Login | Setup script |
| --- | --- |
| `argos_matched_ingest` | `../ingest/setup-matched-role.py` |
| `argos_api_reader` | `../api/setup.py` |
| `argos_environment_writer` | `../reverse-geocoding/tools/install.py` |
| `grafana_reader` | `../grafana-cloud/setup-db-role.py` |
| `argos_viewer` | `../db-viewer/setup.py` |

The scripts are safe to repeat. After loading the schema into a new database,
run them again so the logins receive their grants on the new tables.

## Changing the live schema

Check what reads the object, take a full `pg_dump` first, pause only the
affected writers, apply the change, update `sql/schema.sql` to match, then run
the `verify_*.sql` checks and confirm ingestion. Never overwrite the live
database with an old whole-database dump, and do not recreate retired tables or
storage schemas. Earlier migrations with their rollback files and verification
reports are in [../../docs/records/postgres/](../../docs/records/postgres/); the original
deployment record for iOS sessions is
[ios-sessions-verification.md](../../docs/records/postgres/ios-sessions-verification.md).
