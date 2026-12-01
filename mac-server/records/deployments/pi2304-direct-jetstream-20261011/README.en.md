# pi2304 direct JetStream deployment

[한국어](README.md) · **English**

Activated 2026-10-11 at approximately 19:33 KST, as requested. Source commit: `14d4607` on argos-pi main. Scope: pi2304, rider 2. pi0805 retains its existing deployment.

## Result

GPSD and UWB -> one native C `argos-sensor-stream` process -> Mac NATS JetStream -> existing Mac PostgreSQL consumers. New sensor data is no longer written to Pi SQLite.

The `argos-gps-jetstream` user service now runs the direct binary. The recorder (`gps-sensor-gpsd`), standalone live publisher and SQLite matcher are disabled. GPSD still owns the GPS UART. The new stream owns the existing UWB device without changing radio configuration. The Mac API remains healthy; `/v1/gps/live` returned HTTP 200 with rider 2, `no_fix`, null point and approximately 1-second age.

## Actual production verification

New source session: `ae912369d0bc43ec85c6e3dae7387ef2`; raw session: `r2-ae912369d0bc43ec85c6e3dae7387ef2`.

At 2026-10-11T19:34:11+09:00, read-only queries confirmed:

- **70 GPS rows committed** in Mac `gps_ingest.points`, increasing from 28; decoded protobuf source sequences 1–70, contiguous, rider 2.
- **140 UWB events committed** in Mac `messaging.events`, increasing from 57; payload sequences 1–140, contiguous, `synthetic=false`, no ingestion errors.
- GPS currently has no position fix. These are real no-fix observations, not invented coordinates. No new accepted production OSRM path is claimed for this session until real coordinates arrive.
- Runtime queue depth and dropped-message counts were zero; GPS and UWB PubAck counters continued increasing.
- Pi recorder, raw outbox and matcher SQLite file SHA-256 hashes were unchanged while Mac DB counts grew. The stopped recorder retained 17,265 GPS rows and 16,107 UWB rows.
- The running direct process's open file descriptors contain GPSD/NATS sockets and the UWB serial device, no SQLite files. Its dynamic dependencies do not include SQLite.

Raw GPS retains the existing protobuf subject `argos.rider2.gps.batch`. UWB uses `argos.rider2.telemetry.uwb`; `ARGOS_EVENTS` was extended with rider 2 telemetry without changing retention or deleting messages. The existing `events-postgres` consumer commits it before ACK. Live GPS and OSRM matched subjects retain their existing contracts.

The independent matcher thread reuses the existing native validation, provenance and inferred timestamp code and calls Mac OSRM through the existing port-15000 tunnel. It publishes into the unchanged matched stream/consumer. OSRM delays do not block the GPS and UWB readers.

## Tests

- Native direct stream tests on pi2304: raw protobuf contract, rider/session identity, distinct repeated no-fix readings, UTC milliseconds, zero UWB range, bounded RAM overflow preserving older pending messages.
- Native OSRM validation and legacy matcher regression tests: accepted timed points, confidence rejection, gap/session boundaries, idempotence and pending-data retention. Shared event construction was extracted without changing the matched payload contract.
- Isolated native integration: simulator CLI fixture -> fake GPSD and pseudo-terminal UWB -> direct test executable -> disposable Mac JetStream. **8 GPS, 10 UWB, 6 matched/rejected events** received. Raw stream was initially absent, then created; buffered readings were delivered, with no queue drops. The worker contacted real Mac OSRM and kept rejected/non-monotonic cases labeled instead of treating them as accepted paths.
- Test executable hardcodes `sim.direct.*`, separate `SIM_DIRECT_*` streams and synthetic labels; it cannot use production broker ports. Test broker and SSH tunnel were removed afterwards. No synthetic records entered production.
- Native CLI snapshots and regressions passed on Mac and Pi. Direct mode maps current sensor diagnostics to the memory snapshot and does not fall back to stale SQLite records. All 12 Mac launcher tests passed after rebuilding its embedded schema.
- Source package membership/exclusion test passed; Git whitespace check passed.

## Memory semantics

No persistent Pi outbox remains. The publish queue is bounded to 2,048 messages / 4 MiB of queued payload; matcher input is bounded to 512 valid fixes. Failed publishes retain exact bytes and message IDs in RAM for retry. New readings are dropped if a queue fills, with diagnostic counters. Restart or power loss discards unpublished RAM contents. JetStream provides persistence after PubAck; Mac consumers still verify their own database commit before acknowledging.

The sole local status snapshot is overwritten under `/run/user/1000/argos-stream/status.json` on tmpfs. `argosctl` reads it when the deployment marker exists. The original databases were preserved and backed up; they are not used by the new pipeline. LoRa activation and packet exchange are outside this change.

## Recovery and evidence

- `pi-before-migration-backup.tar.gz`: consistent pre-switch GPS/outbox/matcher databases, former service, CLI binary, source files and service states. No rider credentials included.
- `activate.sh`, `rollback.sh`: exact switch and recovery steps. Recovery intentionally re-enables the prior SQLite path and should only be used when needed.
- `activation.log`, `after-doctor.json`, `sqlite-unchanged-and-runtime.txt`: deployment/runtime proof.
- `verify-mac-db.py`, `mac-db-first.json`, `mac-db-final.json`: read-only decoded raw and UWB commit verification.
- `events-stream-change.json`: existing subjects/retention preserved with the new rider 2 subject.
- `direct-pipeline-tests.log`, `matcher-cli-tests.log`, `final-cli-tests.log`: native test results.
- `synthetic-readings.ndjson`: deterministic simulator CLI fixture, retained with synthetic labels.
- `test-cleanup.txt`: isolated test broker/tunnel cleanup.

All source, dependency archives, backups and reports for this change remain in Dropbox. Production auth files were reused in place.
