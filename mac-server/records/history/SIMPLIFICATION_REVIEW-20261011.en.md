> Workspace migration on 2026-10-11: the historical W and D locations below were consolidated into `~/Dropbox/Argos`. Their distinction is retained in this review as historical context.

# Argos simplification review

[한국어](SIMPLIFICATION_REVIEW-20261011.md) · **English**

Reviewed 2026-10-11, approximately 19:22–19:30 Asia/Seoul.
This review created documentation only. It did not remove code or data, restart
services, change broker configuration, or run deployment/setup/seed scripts.

## Recommendation

Consolidate the deployment entry points and database setup first. Then retire
the unused address importer, redundant API copies, old host-side bridge and
OSRM tooling, and archived sensor implementations. Treat LocalCloud removal as
a small code migration: the primary startup script and recorder still contain
dependencies on its directory and libraries.

Do not delete a whole workspace, anything named `pilot`, or an entire Python
sensor directory based on its name. Several such paths still own live services,
persisted recordings, build dependencies, or uncommitted work.

## Scope and source locations

Two distinct directories contain project code; they are not symlinks:

- **W**, this workspace:
  `/Users/alexpereira/Library/CloudStorage/Dropbox/Iot-Project-Prototype/Argos`
- **D**, the other workspace used by several deployments:
  `/Users/alexpereira/Library/CloudStorage/Dropbox/Argos`

Inspected all six main components in W, matching source in D, Docker Compose
labels and mounts, Argos LaunchAgents, both Pis through `argosctl`, selected
read-only systemd properties, PostgreSQL arrival times, and JetStream consumer
metadata. Compared source-file hashes to distinguish identical copies from
diverged implementations. Excluded dependencies, build outputs and recordings
from conclusions about duplicated application code.

The running central API's eight Python modules exactly matched D/mac-server/api.
W/argos-pi was initially clean and acquired changes during the review. Both Pi
checkouts, W/argos-stm32 and D/iphone/Argos contain uncommitted changes. Preserve
those changes before reconciling or archiving a checkout. This is a snapshot,
not a claim that those directories have stopped changing.

## Live paths to preserve

```mermaid
flowchart LR
  GPS[Pi GPSD] --> Recorder[C recorder and local SQLite]
  Recorder --> History[C forwarder and durable outbox]
  History --> NATS[NATS JetStream on Mac]
  NATS --> Ingest[GPS ingestion]
  Ingest --> DB[PostgreSQL argos]
  Recorder --> Matcher[Pi matcher and Mac OSRM]
  Matcher --> NATS
  NATS --> Matched[Matched ingestion]
  Matched --> DB
  GPS --> Live[Immediate live GPS publisher]
  Live --> NATS
  NATS --> API[Central API]
  DB --> API
  API --> iOS[Native iOS application]
  PiAPI[Pi GPS and team API] --> iOS[iOS application]
```

Raw history, immediate live readings, and inferred matched positions have
different contracts. They are not duplicate pipelines that can simply be merged
or deleted. Keep the existing outbox, commit-before-ack behavior, identity keys,
missing-value semantics, and explicit inferred/synthetic labels.

## Findings, in cleanup order

### 1. P1 — Deployment paths are split and some no longer exist

Ten running containers have Compose labels pointing to missing files beneath W:
the NATS broker and four ingestion services, PostgreSQL, Adminer, Grafana,
Grafana Cloud PDC, and the video recorder. Their configuration now exists in D.
Grafana also has a bind mount whose original
W/mac-server/grafana/provisioning source is missing.
Current process availability does not establish that recreating those containers
from their recorded paths will work.

Three installed LaunchAgents reference missing paths: `com.argos.gps-sensor-sync`,
`com.argos.haproxy`, and `com.argos.lora-from-stm32-sync`. The GPS sync job was
loaded with exit status 2; HAProxy was still running. HAProxy's configuration
also contains webcam ingress, so retiring its LocalCloud frontends does not
justify removing the whole service.

**Change:** choose one maintained source location per component; reconcile
Compose, LaunchAgent and documentation paths before deleting duplicates.
Keep Docker project names, external volume names and networks stable during
that move. Retire the unused GPS/LoRa sync jobs separately after checking their
remaining consumers. Do not perform a wholesale stack restart as cleanup.

Evidence: runtime Docker/LaunchAgent inspection; D/mac-server/haproxy/haproxy.cfg
lines 13–41; D/mac-server/api/compose.yaml; W/mac-server/matched-ingest/compose.yaml.

### 2. P1 — Three API copies can deploy different behavior under the same name

The live API is D/mac-server/api, with live GPS, sensors, routing, team and ride
features. W/mac-server/api and W/argos-stm32/api are older copies. The two W
copies share 12 identical files but have eight diverged files, including their
application/store code, tests, OpenAPI and documentation. Their Compose project
name is still `argos-api`, so deploying an older copy targets the same service.

W/argos-stm32/api/argos_api/store.py:39 still queries `geo.road_addresses` in
health checks, and line 55 calls `geo.lookup_road_address`. That copy is
incompatible with the completed `geo` removal. The current running API has
neither dependency.

**Change:** retain the current deployed API implementation, merge any useful
tests/documentation into it, and remove the two superseded API distributions and
their deployment commands. Update STM32 docs to depend on the central API;
firmware does not need its own copy of that server.

### 3. P1 — Database setup and tests do not describe one current schema

- W/mac-server/postgres and W/argos-stm32/postgres contain five identical SQL
  files: the original three setup files and migrations 001/002.
- D/mac-server/postgres/apply-schema.sh:4 applies only the original setup files.
  `sql/setup.sql:14` and `:39` create the retired `public.sessions` and
  `public.gps_points` tables. A routine reapplication can bring those empty
  tables back; a fresh setup does not install all of the current app views and
  matched history from W's later migrations.
- D/mac-server/db-viewer/setup.py:46 still grants access to the deleted
  `argos_pubsub_pilot` database. Its fresh-login default and README also point
  at that database. Reprovisioning will fail at the missing database rather than
  consistently setting up the live `argos` viewer.
- W/mac-server/api/tests/test_api.py:76 executes every `migrations/*.sql` in
  lexical order. That now selects `003_matched_points.down.sql` before the
  corresponding forward migration. It also selects the one-time `005` cleanup,
  which requires database name `argos` and pre-existing `geo` objects. Those
  assumptions do not fit the disposable API test database.

**Change:** keep one authoritative SQL tree and explicit forward-migration
selection, separate rollback/one-time maintenance scripts from fresh setup,
and update viewer provisioning and API test fixtures to the current model.
Preserve applied migration history and recovery records. Validate fresh setup
in an isolated database before changing any live deployment path. The test
selection problems above were verified by reading and enumerating inputs;
the database-mutating integration suite was not run during this review.

### 4. P1 — Retire the destructive demonstration seeder

W/mac-server/postgres/demo/seed_ilsan_demo.py:21 requires an explicit replacement
flag, but line 22 defaults its target to the live `argos` database. Lines 63–65
delete all GPS points, batches and sessions before inserting the synthetic
session. This was a one-time demonstration tool and should not remain a normal
production operation.

**Change:** retire the executable replacement workflow. Preserve its dataset,
synthetic provenance, verification records and recovery backups. If repeatable
demo loading is still needed, require an explicitly isolated target. This does
not recommend deleting the already-retained synthetic rows from the live DB.

### 5. P2 — Remove the stopped address-import feature with its callers

W/argos-stm32/address-data contains the stopped Juso/administrative-boundary
importers and schema installers. `schema.sql:4` recreates `geo`; the old STM32
API tests explicitly load it at `api/tests/test_api.py:78`. The live API no
longer uses it and its tables were empty when removed.

**Change:** remove this feature together with the obsolete geo-dependent API
copy/tests and README installation instructions. Preserve the STM32 firmware
and the separate NAVER reverse-geocoding project: the latter is paused by user
choice, and STM32's default Makefile still compiles its firmware/protobuf files
(`Makefile:6–7,27–41`). Paused is not the same as obsolete.

### 6. P2 — LocalCloud code is removable after two dependencies are separated

> Done 2026-10-12: `mac-server/localcloud`, the Pub/Sub pilot consumer, the
> recorder's LocalCloud/Pub/Sub/legacy-NATS adapters and the HAProxy LocalCloud
> frontends were removed. `start.sh` now uses `ingest/.venv`. The spool volume,
> storage prefix and `argos-localcloud-data` volume were left untouched.

The primary deployment uses JetStream, TCP video ingress and filesystem
recordings. No LocalCloud container appeared in the Docker inventory. Remaining
pilot code includes D/mac-server/localcloud, ingest/argos_ingest/pubsub_pilot.py,
ingest/Dockerfile.pubsub and requirements-pubsub.txt. LocalCloud's verify.py:20
still recreates the retired `argos_pubsub_test` database.

Two concrete blockers prevent deleting all of that in one step:

1. D/mac-server/start.sh:4–6 uses `localcloud/.venv/bin/python` for primary NATS
   setup. Move that environment/entry point first.
2. D/mac-server/video-ingest/recorder.py:19,22–24 imports legacy ingress and Google
   SDKs even when the active backend is filesystem/JetStream. Remove the unused
   adapters and their imports/tests together before dropping those packages.

Retain the shared `argos_ingest` decoder, store, JetStream consumer and events
consumer: they are live. Keep filesystem storage/retry behavior and TCP video
delivery tests.

**Data boundary:** the running recorder mounts the external volume
`argos-pubsub-pilot_video-spool` (video-ingest/compose.yaml:31–34), and recorder.py:29
still uses `argos-video-pilot` as a storage key prefix. Neither name is proof of
disposable data. Preserve these identities, recordings and any old LocalCloud
data volumes until a separately verified data migration/retention decision.

### 7. P2 — Archive old implementations outside active build boundaries

| Candidate | Evidence and removal condition |
|---|---|
| W/argos-pi/src/archived | README and xmake configuration identify the serial/GGA readers as uncompiled; GPSD is the active reader. Remove with stale references after retaining source history. |
| W/argos-pi/archived/dashboard-osrm-pi-1 | Archived UI, excluded from the sensor package. No active build dependency found in the searched current sources. Preserve any unique historical validation before deletion. |
| W/argos-pi/refactor-bin/uwb_sensor.py | Retired implementation, but tests/test_uwb_sensor.py imports it directly. Retire or port those tests in the same cleanup. |
| W/mac-server/stm32-bridge and W/argos-stm32/bridge | Removed on 2026-10-11 after confirming neither was in use. Both implementations, their hardware verification records, and the dormant LaunchAgent are preserved in the private recovery archive documented in [STM32.md](STM32.md). |
| W/mac-server/osrm deployment/build scripts (retired 2026-10-12; fixture tools moved to argos-osrm, channel provisioning to mac-server/nats) | README points to the active D/argos-osrm project. Preserve fixture-generation dependencies, map provenance and deployment evidence; retire the superseded Pi-local deployment commands. |
| D/camera-stream, D/rear-radar, D/jetson-yolo/telemetry | Contain copies of code now owned by W/argos-pi or W/argos-nano. Reconcile changed files and installer references before archiving the older source distributions. Keep model binaries/environments and per-device build outputs separately. |
| D/iphone/Argos | Older iOS source copy. Among compared Swift/Python/YAML files, 17 matched W/argos-ios-navigation-optics and 18 differed. It has uncommitted work: reconcile it before archiving. |

Do not remove `gps-logger/` wholesale: the active GPSD unit still invokes
`gps-logger/run-gpsd`, and the running Pi iPhone APIs have source-data paths under
the old logger locations. Local data and their API SQLite databases need their
own preservation plan. The Python logger implementation can be retired
separately; its old `gps-sensor.service` was inactive on pi0805 and absent on
pi2304.

### 8. P2 — Consolidate simulation only after preserving the iOS contract

W/mac-server/argos-sensor-sim and W/argos-ios-navigation-optics/tools/argos-sim
implement overlapping host simulations with different models, commands and
ports. The iOS tool supplies `/sim/phone`, team-sharing leases and route fixtures
used by UI tests. It is not a byte-for-byte duplicate.

**Change:** use the existing canonical host simulator as the target, add the
remaining required contract/fixtures, then replace the iOS implementation with
a thin invocation of that CLI. Keep the isolated `sim.*` publication boundary
and synthetic labels. Do not remove sensor regression testing as “pilot code.”

## Keep or migrate deliberately

- **Both radar implementations for now:** pi0805 runs the Python receiver;
  pi2304 runs the C receiver. Removing Python requires an actual device migration
  and fresh-radar verification. There must still be only one BLE owner per device.
- **Both Pi GPS APIs:** they are running and are the iOS client's contract;
  their separate store/importer cannot be deleted because a central API exists.
- **Pi vision receiver and Nano source:** the receiver is active on pi0805.
  Shared nanopb schema/codec copies are build/protocol dependencies, not proof
  of redundant services. Keep schema parity and architecture-specific builds.
- **The third, historical GPS consumer:** ARGOS_GPS had 872 retained messages and
  zero pending/ack-pending messages. It is a retirement candidate only after
  checking all possible producers and preserving its retained messages. The
  two rider consumers serve different subjects and must remain.
- **Backups, local recordings, outboxes and matcher state:** keep them even when
  surrounding tools or folders are archived. Do not prune Docker volumes by name.
- **Explicitly retained legacy transport targets:** reconcile their build flags
  and the Pi repository's retention instruction before removing them.

## Suggested implementation batches

1. Record/reconcile one source location per component and fix stale launch/setup
   references; establish one current database installation/test path.
2. Retire the obsolete geo importer, stale API distributions and live-targeted
   demo seeder; preserve useful tests and records in their owning projects.
3. Remove archived readers/UI and redundant host deployment scripts, updating
   referencing tests/docs in the same batch.
4. Decouple primary startup from LocalCloud, simplify recorder adapters, then
   retire the pilot runtime code while preserving persistent storage.
5. Consolidate simulators and migrate remaining legacy device implementations
   only if their additional simplification is still worth the change.

After each runtime-affecting batch, verify both riders' database arrivals,
JetStream pending/ack state, API reads and health, sensor freshness, and any
affected client contract. For code-only removals outside deployment, run their
affected builds/tests without restarting production. Any deployment must retain
source databases/outboxes, existing consumer identities and recovery artifacts.

## Observed health and limits

- At 19:24:59, PostgreSQL held 18,483 points for user 1 and 7,500 for user 2.
  At 19:30:20 those counts increased to 18,804 and 7,820; newest arrivals were
  approximately 0.37 and 0.61 seconds old. `app.location` returned 26,624 rows.
- Both Pi recorders, GPSD, history publishers, live publishers and matchers were
  active. `argosctl` reported fresh GPS samples but **no fix** on both devices,
  and fresh UWB/radar snapshots. No-fix is not a transport failure or proof of
  valid coordinates. Local publisher checkpoint gaps were zero.
- At 19:28:26, all three checked GPS JetStream consumers reported zero pending
  and zero ack-pending messages. This is an observation, not an exactly-once claim.
- Central API `/health` and Adminer returned HTTP 200 at 19:30:20. `geo` remained
  absent. Matched history contained 482 events / 344 points at the earlier
  snapshot; its last receipt was 19:09:15, so this review does not claim fresh
  matched positions during the no-fix period.
- No end-to-end camera capture, Nano inference, paused STM32 feed, physical iOS
  session, cloud dashboard or external worker was exercised. Those components
  remain conditional cleanup items where runtime ownership was not established.
- This is a duplicate/retirement review, not a full correctness or security
  audit. No mutating integration tests or deployment scripts were executed.
