# Direct sensor streaming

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

`argosctl` reads a single overwritten status snapshot under
`/run/user/<uid>/argos-stream/status.json` on tmpfs and maps GPS/UWB diagnostics to
the stream service. A missing snapshot reports unavailable, never an older reading.
The untracked `config/direct-jetstream` marker of earlier deployments is no longer read.

Deploy the canonical `config/systemd/argos-gps-jetstream.service` together with
`~/.config/argos/direct-stream.env` (see the example). The service retains
the existing private rider NATS credential and GPSD device ownership. LoRa and
radar are separate components; this change does not enable or reconfigure LoRa.

Build with `make` and run `make test`. The binary uses libgps API 14 and the
nats.c static library under `~/.local/share/argos-stream-test` (override
`NATS_ROOT`). No Python runtime or SQLite library is required. Credentials come
from `~/.config/argos/jetstream.env`; the broker URL stays `nats://127.0.0.1:14222`,
a loopback SSH tunnel kept by the Mac ([Tailscale networking](../docs/TAILSCALE.md)).

`build/test-direct-runtime` is a separate test-only build hardwired to
`sim.direct.*`, `SIM_DIRECT_*` streams and `synthetic=true`. It rejects the normal
broker ports. `build/test-direct-pipeline` uses this executable with fake GPSD,
a pseudo-terminal UWB source, simulator CLI fixtures, real Mac OSRM and an empty
disposable JetStream broker. It checks buffering without an available stream,
subsequent GPS PubAck delivery, local UWB status, and
matched-event provenance.
Never run native pipeline integration tests against production NATS.

## Standalone live publisher

`argos-gps-live` (`src/gps_live.c`, unit `argos-gps-live.service`) publishes each
GPSD TPV report on `argos.riderN.gps.live` without the rest of the stream. It is
not enabled on either Pi; `argos-gps-jetstream.service` conflicts with it because
the stream already publishes the live subject.

The SQLite forwarder and matcher (`gps_forwarder.c`, `gps_matcher.c`) and their
tests were removed after Mac PostgreSQL delivery of the direct stream was
confirmed on 2026-10-12. They were last present at commit `ae756f6`.
