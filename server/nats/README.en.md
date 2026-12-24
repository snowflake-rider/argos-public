# Argos messaging: NATS JetStream

[한국어](README.md) · **English**

The Mac's message broker, container `argos-jetstream-broker`. Each Pi publishes
its GPS to it through an SSH tunnel.
`argos-ingest` ([../ingest/](../ingest/README.en.md)) reads it and writes PostgreSQL.

## Files

| File | Purpose |
|---|---|
| `compose.yaml` | The broker (`nats`) and the ingestion container (`ingest`, built from `../ingest`) |
| `setup.py` | Generates credentials and the broker configuration, starts the broker, creates missing streams, then builds and starts `ingest` |
| `verify.py` | Read-only permission check; writes its report to `validation.json` |
| `validation.json` | Latest `verify.py` report |

The 2026-10-10 SQLite-forwarder deployment notes and its recovery harness are
history, in [../../docs/records/nats/](../../docs/records/nats/).

```text
pi0805 / pi2304 GPSD → argos-sensor-stream (C, bounded RAM retry queue)
                              SSH tunnel over Tailscale
                                      ↓
                               NATS JetStream → PostgreSQL argos
```

## Running components

| Resource | Value |
|---|---|
| Master broker | Mac loopback `127.0.0.1:4222`, authenticated |
| Pi broker endpoint | Pi loopback `127.0.0.1:14222`, forwarded to the Mac |
| Pi service | User service `argos-jetstream` |
| Tunnels | LaunchAgents `com.argos.tailscale-ingest-tunnel` (pi0805) and `com.argos.pi2304-ingest-tunnel` (pi2304) |
| Live GPS streams | `ARGOS_RIDER1_GPS` / `ARGOS_RIDER2_GPS`, subjects `argos.rider1.gps.batch` / `argos.rider2.gps.batch` |
| Central database | `argos` |

The Mac opens SSH to the configured `pi0805` and `pi2304` Tailscale aliases
using existing identities and host-key verification. The forwarded port listens only on Pi loopback.
The Mac broker remains loopback-only; access uses the existing SSH tunnels.
The tunnel reconnects automatically while the Mac
user session is running. Keep this Mac awake with Docker and Tailscale connected.
This is a single-master pilot, not a highly available cluster.

## View the data

- GPS rows: the `app` schema of
  database `argos`, using the read-only viewer login described in
  [db-viewer](../db-viewer/README.en.md).
- The webcam recorder and its `ARGOS_EVENTS` stream were removed on 2026-10-12.
  Its MP4 clips and spool are archived in
  [../backups/webcam-recording-20261012/](../backups/README.md).

## Start and deploy

From the Argos workspace, with the existing PostgreSQL container running:

```sh
server/ingest/.venv/bin/python server/nats/setup.py   # broker, credentials, streams, ingest
```

`setup.py` requires the Python environment at `server/ingest/.venv`.
It is the only thing that creates streams. `argos-ingest` does not: started
against a broker without them it exits with `JetStream stream ... does not
exist` and Docker restarts it until `setup.py` has run. For that reason
`setup.py` starts the broker and creates the streams before it starts `ingest`.
It generates credentials outside the workspace at `~/.config/argos/jetstream`
(directory mode 700) and binds each service's individual credential file read-only.
Files are readable by container service UIDs; the host parent directory is private.
Pi credentials are in `~/.config/argos/jetstream.env` (mode 600).
The Pi side is built and installed from the `argos-pi` repository on each Pi
(`make -C src`, then restart `argos-jetstream.service`); the former
`install-pi.py` deployed the removed SQLite forwarder and was retired.

The Pi credential can publish only its own rider's GPS subject (the telemetry
subjects were closed on 2026-10-12, when the Pis stopped sending them) and subscribe only to
its own reply inbox prefix. It cannot read streams or other clients' inboxes.
Each rider GPS consumer enforces its numeric user ID (`1` or `2`); broker
subjects alone do not validate payload ownership.
Internal ingestion/admin roles remain trusted master roles. Each future rider
and worker server needs its own credentials and inbox prefix; do not share the
rider1 credential with rider2. Both pi0805 and pi2304 GPS pipelines are deployed. Physical LAN isolation
is outside this setup.

## Delivery and retention

- Both Pis run `argos-sensor-stream` in direct mode (checked on pi0805 and
  pi2304, 2026-10-12): each GPSD reading is published as it arrives. Nothing is
  written to disk on the Pi; the SQLite recorder, forwarder and outbox were
  removed on 2026-10-12.
- Unacknowledged messages wait in a bounded RAM queue (2,048 messages / 4 MiB)
  and are resent until PubAck. When the queue is full, new readings are dropped
  and counted; a restart or power loss loses whatever was still queued.
- Protobuf field 5, `source_row_id`, is a per-process sequence, and each process
  start creates a new source session. GPS storage is append-only.
- JetStream acknowledgment means broker storage; the GPS consumer separately
  acknowledges after PostgreSQL commit. Malformed/wrong-owner GPS messages are
  terminated but remain in the stream. No-fix rows are not proof of a GPS fix.
- GPS streams use file storage, up to 1 GiB each, rejecting new messages when
  full (`setup.py` also gives a stream it creates a one-day age limit; existing
  streams are left as they are). Monitor capacity and retention before long
  pilots. Both streams have one replica.

## Streams

The broker holds `ARGOS_RIDER1_GPS` and `ARGOS_RIDER2_GPS`, both on disk. Since
2026-10-12 the Pis publish only GPS; `ARGOS_EVENTS` (video clip events) was
deleted that day with the webcam recorder. The `ARGOS_GPS`, `ARGOS_GPS_MATCHED` and `ARGOS_GPS_LIVE` streams and
their provisioning scripts were removed on 2026-10-12: map matching runs on the
Mac without a channel, and current position is read from the database.

## Live iPhone messages

Besides the two streams, the broker carries plain messages (no stream, nothing
kept) on `argos.rider1.phone.gps` and `argos.rider2.phone.gps`: the newest
point of each newly stored iPhone upload, as JSON in the field names of
`GET /v1/gps/latest`. Retrying a confirmed upload with the same key does not
send it again.

When a rider enables **Share live sensors**, the API relays the phone's UWB
distance, radar target count and LoRa status to all API replicas over
`argos.riderN.phone.sensors`. These Core NATS messages have no stream or
replay. Each replica holds only the newest summary per rider in memory for up
to 15 seconds. They never enter the Pi GPS streams or PostgreSQL.

| Login | File | Rights |
|---|---|---|
| `api` | `api.json`, mounted into the API replicas | Publish `argos.*.phone.gps`, publish and subscribe to `argos.*.phone.sensors` |
| `stm32-subscriber` | `stm32-subscriber.json`, read by the STM32 feed | Subscribe to `argos.*.phone.gps` only |

`setup.py` creates both. On an existing installation, rerun it to update
broker permissions before deploying the API replicas. This also rebuilds
ingest, so schedule it between rides. A broker outage does not interrupt
phone GPS storage. The web dashboard expires missing sensor summaries.

## Check and test

```sh
server/ingest/.venv/bin/python server/nats/verify.py
```

This verifies anonymous rejection and that a rider credential cannot publish
another rider's GPS, a telemetry subject, or read another inbox. It stores
nothing in the streams and rewrites `validation.json` with the latest report.
This folder has no unit tests; the consumers are tested in
[../ingest/tests](../ingest/README.en.md). Pi runtime code and its tests are native
C under `devices/pi/`.

Inspect runtime status:

```sh
docker compose -f server/nats/compose.yaml ps
docker compose -f server/nats/compose.yaml logs --tail 20 ingest
```

## Direct sensor stream (both Pis)

Both Pis publish GPS from GPSD directly in C, with no SQLite recorder, outbox or
matcher database. Since 2026-10-12 GPS is the only thing they send to the Mac:
UWB, radar and LoRa readings go to the rider's phone over UDP and to the Pi's
local status snapshot (`argosctl`), and `argos.riderN.telemetry.*` is no longer
published. The rows of those kinds in `app.telemetry` end on that date.
The Pi retries from bounded RAM only; unpublished data is lost on restart/power
loss or when the queue fills. Broker persistence begins after JetStream PubAck.
