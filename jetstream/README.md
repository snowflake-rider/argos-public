# Direct sensor streaming (pi2304)

Current flow on both Pis:

`GPSD -> argos-sensor-stream (C) -> Mac JetStream -> Mac PostgreSQL`

`UWB / rear radar / LoRa -> argos-sensor-stream (C) -> Mac JetStream (ARGOS_EVENTS)`

One `argos-gps-jetstream` user service publishes GPS protobuf on
`argos.rider2.gps.batch` and current GPS JSON on `argos.rider2.gps.live`. The Mac
raw GPS consumer stores history in `gps_ingest.points` (also browsable through
`app.location`). UWB ranges, radar snapshots (`RADAR_PORT`) and LoRa link
snapshots (`LORA_STATUS`) are published as JSON on
`argos.riderN.telemetry.uwb|radar|lora` in `ARGOS_EVENTS`. Radar and LoRa are
sent at most once a second and only when they change. Telemetry is best effort:
a refused event is dropped and that kind is skipped for a minute, so it never
delays GPS. Nothing is written to SQLite on the Pi.

The OSRM engine and country graph run on the Mac. A client thread in the same
Pi C process sends HTTP matching requests to Pi `127.0.0.1:15000`, which is an
SSH tunnel to Mac `127.0.0.1:15000`. The Pi does not run `osrm-routed`. The client
validates responses using the existing confidence, speed, gap and timestamp
rules and publishes schema-v2 results on `argos.rider2.gps.matched`. The Mac matched consumer still
commits accepted inferred points before acknowledging. GPS/UWB sampling continues
while OSRM is unavailable. Two valid observations are sufficient; no-fix GPS
still streams, with null coordinates and no invented position.

The direct binary does not link or open SQLite. Raw GPS and matched events share a bounded
RAM queue (2,048 messages / 4 MiB). Messages retain exact payload and message ID
until PubAck. When full, new readings are dropped and the counter is visible in
`argosctl doctor`; pending messages are not overwritten. The matcher has a
separate 512-fix RAM queue and reports overflows. A restart or power loss loses
unpublished RAM contents. Live GPS has no replay; it retains its original receipt
time so downstream readers can reject stale values.

`GpsBatch.source_row_id` now carries a per-session sequence for the direct path,
not a SQLite row ID. Each process creates a fresh random session, preventing
collisions after restart. Raw session names have the usual `r2-` prefix; matched
source sessions omit it. Existing raw and matched consumer contracts are retained.

`config/direct-jetstream` is a per-device deployment marker (not tracked in Git).
With this marker, `argosctl` reads a single overwritten status snapshot under
`/run/user/<uid>/argos-stream/status.json` on tmpfs and maps GPS/UWB diagnostics to
the stream service. A missing snapshot reports unavailable, never old SQLite data.
The Mac sensor status bridge therefore keeps using the same CLI contract.

Deploy the canonical `config/systemd/argos-gps-jetstream.service` together with
`~/.config/argos/direct-stream.env` (see the example). Stop the old recorder, let
its raw publisher and matcher drain, preserve the old databases, then disable the
recorder, live publisher and SQLite matcher before starting direct streaming.
Do not delete the old databases or reset their checkpoints. The service retains
the existing private rider NATS credential and GPSD device ownership. LoRa and
radar are separate components; this change does not enable or reconfigure LoRa.

Build with `make build/argos-sensor-stream` and run `make test-direct`. The direct
binary uses libgps API 14 and the existing native nats library. No Python runtime
or SQLite development library is required for the direct binary.

`build/test-direct-runtime` is a separate test-only build hardwired to
`sim.direct.*`, `SIM_DIRECT_*` streams and `synthetic=true`. It rejects the normal
broker ports. `build/test-direct-pipeline` uses this executable with fake GPSD,
a pseudo-terminal UWB source, simulator CLI fixtures, real Mac OSRM and an empty
disposable JetStream broker. It checks buffering without an available stream,
subsequent GPS PubAck delivery, local UWB status, and
matched-event provenance.
Never run native pipeline integration tests against production NATS.

## Retained SQLite deployment (pi0805 / rollback)

The following documents the older path retained for pi0805 and recovery of
existing deployments. It is not the active pi2304 path.


| Purpose | Input | Subject (rider 1) | Service |
| --- | --- | --- | --- |
| Live | Each new GPSD TPV report, immediately | `argos.rider1.gps.live` | `argos-gps-live` |
| History | Existing committed SQLite rows, protobuf | `argos.rider1.gps.batch` | `argos-gps-jetstream` |
| Matched history | Read-only SQLite follower to Mac OSRM through SSH, JSON | `argos.rider1.gps.matched` | `argos-gps-matcher` |

Rider 2 uses `rider2` in each subject. Live and matched payloads are separate
versioned JSON schemas; they do not enter the existing protobuf history consumer.
New runtime code is native C. See [matching and deployment](../docs/OSRM.md).

The matcher publishes schema-v2 JSON with `timed_points`: per-leg uniform
timestamp interpolation between the original GPS times. Both coordinates and
timestamps are labeled inferred. Its SQLite `matched_points` table retains
these rows after PubAck, while `matches` retains event/map provenance.
The separate Mac `mac-server/matched-ingest/` consumer stores the same rows in
PostgreSQL and deduplicates by `(event_id, point_index)`. Raw GPS consumers and
their pause state are independent of matched ingestion.

`argos-gps-live` watches the selected GPSD device (private env `GPSD_DEVICE`),
never the serial port. It submits each new TPV report asynchronously to
`ARGOS_GPS_LIVE` with no minute batching, SQLite reads or OSRM dependency.
The stream keeps only the latest reading per rider, expiring after 60 seconds.
Consumers must still check `received_at_ms` for staleness and `fix_valid` before
using coordinates. `ts_ms` is GPS time, not a synthesized wall-clock fix time.
No-fix reports have null coordinates. SKY reports and other devices are ignored.
An unavailable broker drops live delivery instead of accumulating stale updates;
the existing history recorder and durable publisher retain history independently.
At most eight asynchronous publishes are pending, with a two-second PubAck timeout.

The history publisher keeps its existing protobuf contract:

`src/gps_forwarder.c` follows committed rows in `../src/gps.db`, encodes
them with the existing nanopb GPS encoder, and publishes to JetStream. It stores
pending bytes and its checkpoint in a separate SQLite file; it does not modify
the recorder's source DB. Its installed user service is `argos-gps-jetstream`.
The current `config/systemd/argos-gps-jetstream.service` template starts the direct
stream, so preserve the existing SQLite publisher unit for pi0805 or rollback.

The recorder commits every approximately 1 Hz sample immediately. The history
publisher checks for a new committed row every 100 ms while idle and publishes
one protobuf point per message. The matcher also checks every 100 ms and sends
available windows with at least two valid observations through the Mac OSRM tunnel;
24 is a maximum window size, not a threshold it waits to fill. Both retain
one-second retry delays on deferred work. OSRM processing and network latency
are additional to these polling intervals. Raw `gps.live` and `gps.batch` do
not go through OSRM; corrected geometry is published only on `gps.matched`.

Run `make` on pi0805. Dependencies are its existing C compiler, SQLite development
library, nanopb in `src/third_party`, and the nats.c static library under
`~/.local/share/argos-stream-test` (override `NATS_ROOT` for another installation).

Credentials come from `~/.config/argos/jetstream.env`, not command-line arguments.
The Mac maintains Pi loopback port 14222 through SSH over Tailscale only. The
publisher is independent of the VPN implementation; its broker URL stays
`nats://127.0.0.1:14222`. See [Tailscale networking](../docs/TAILSCALE.md) for the
verified path, host-side tunnel setup, and delivery checks. Source code is here
under `src`; the deployed publisher is a native C executable.
Do not add Python runtime code or Python-dependent on-Pi tests to this pipeline.
Deployment and orchestration scripts run on the master only.

First start begins at the current source tail. Later restarts resume the saved
checkpoint. Keep source row IDs stable: stop/review the publisher before replacing,
truncating, deleting or VACUUMing the source DB. Keep the outbox file private and
do not delete it to troubleshoot a connection outage. The recorder now commits
each point; only its optional JSON snapshot still groups 60 samples. A broker ACK does not itself confirm a
database write; the master consumer ACKs only after its own PostgreSQL commit.

The optional wire field `GpsBatch.source_row_id = 5` is appended by this forwarder
so repeated identical no-fix readings remain separate samples. It is included
in the master protobuf schema; older readers ignore the optional field.

Canonical recorder UUIDs are compacted by removing their four hyphens before
adding `r1-`, retaining all UUID bits within the encoder's 36-character limit.
Other session names must be at most 33 characters to leave room for the prefix.

Run `make test` for the native C regression tests. To also exercise the executable
against real JetStream, set `NATS_TEST_URL` to a **disposable, empty broker** with
JetStream enabled and no authentication. The test creates and deletes
`ARGOS_RIDER1_GPS`; never point it at the live broker. It checks first-start tailing,
retention without a PubAck, restart replay, and distinct identical no-fix samples.

The Mac tunnel template lives in `mac-server/network/` in the parent workspace,
outside this Pi source package. The broker and its consumer must be provisioned
separately; the tunnel does not create them.

For the full native pipeline integration test, provision the fixture DBs as in
[`fixtures/README.md`](fixtures/README.md), then use a **disposable broker**:

```sh
NATS_TEST_URL=nats://127.0.0.1:14223 \
TEST_FIXTURE_PATH="$PWD/build/fixtures/gapped.sqlite3" make test-pipeline
```

This uses real OSRM through the configured loopback endpoint (the Mac tunnel in
production) and a fake localhost GPSD, never the serial device.
It checks unavailable-OSRM checkpoint retention, absent-stream durable buffering,
JetStream PubAcks, restart replay, lost-ACK deduplication, source immutability,
live latency, device filtering and invalid-fix handling. It creates/deletes
`ARGOS_GPS_MATCH_TEST` and `ARGOS_GPS_LIVE`; never use the production broker.
