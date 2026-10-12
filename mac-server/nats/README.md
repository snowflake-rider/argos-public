# Argos primary messaging: NATS JetStream

JetStream is the primary message broker. Recordings use the persistent Docker
volume `argos-recordings`.

```text
pi0805 / pi2304 GPSD → argos-sensor-stream (C, bounded RAM retry queue)
                              SSH tunnel over Tailscale
                                      ↓
                               NATS JetStream → PostgreSQL argos

Pi webcam → C TCP publisher → same Tailscale/SSH tunnel → Mac MP4 recorder
                                                        ├→ local recording volume
                                                        └→ JetStream clip event → PostgreSQL

```

## Running components

| Resource | Value |
|---|---|
| Master broker | Mac loopback `127.0.0.1:4222`, authenticated |
| Pi broker endpoint | Pi loopback `127.0.0.1:14222`, forwarded to the Mac |
| Pi recorder endpoint | Pi loopback `127.0.0.1:18091`, forwarded to Mac `8091` |
| Pi service | User service `argos-jetstream` |
| Master tunnel | LaunchAgent `com.argos.mesh-ingest-tunnel` |
| Live GPS streams | `ARGOS_RIDER1_GPS` / `ARGOS_RIDER2_GPS`, subjects `argos.rider1.gps.batch` / `argos.rider2.gps.batch` |
| Telemetry/clip stream | `ARGOS_EVENTS` |
| Central database | `argos` |

The Mac opens SSH to the configured `pi0805` and `pi2304` Tailscale aliases
using existing identities and host-key verification. Both forwarded ports listen only on Pi loopback.
The Mac broker remains loopback-only; access uses the existing SSH tunnels.
The tunnel reconnects automatically while the Mac
user session is running. Keep this Mac awake with Docker and Tailscale connected.
This is a single-master pilot, not a highly available cluster.

## View the data

- GPS rows, telemetry and recording events: the `app` schema of
  database `argos`, using the read-only viewer login described in
  [db-viewer](../db-viewer/README.md).
- MP4 objects: Docker volume `argos-recordings`, container path
  `/recordings/argos-video-pilot/pi0805/<session>/<segment>.mp4`.
  Export a copy with `docker cp argos-recording-video-recorder-1:/recordings/argos-video-pilot ./recordings-export`.
  Fifteen recordings from the retired LocalCloud pilot were copied here and
  checksum verified; `/recordings/localcloud-import.json` records the import.

Messages in `app.telemetry` retain
their stream sequence, subject, event identity and JSON. Invalid events and
conflicting event identities remain visible with an `error` field.

## Start and deploy

From the Argos workspace, with the existing PostgreSQL container running:

```sh
sh mac-server/start.sh
python3 camera-stream/run-jetstream.py --check
# Starts a bounded capture, not an always-on webcam service:
python3 camera-stream/run-jetstream.py --seconds 600 --size 640x480 --fps 30
```

`setup.py` requires the Python environment at `mac-server/ingest/.venv`.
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
subjects alone do not validate payload ownership. The recorder has a separate publish-only credential.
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
  full. The event stream caps at 256 MiB and seven days;
  monitor capacity and retention before long pilots. All streams have one replica.
- Video files stay in the Mac spool until durable local file storage **and** JetStream event
  acknowledgment. Active frames/unfinished clips still have the existing loss
  limits; JetStream events do not turn webcam capture into lossless recording.
## Streams

The broker holds `ARGOS_RIDER1_GPS`, `ARGOS_RIDER2_GPS` and `ARGOS_EVENTS`, all
on disk. Since 2026-10-12 the Pis publish only GPS: `ARGOS_EVENTS` holds only
`argos.video.segment.available`, and earlier telemetry messages age out after seven days. The `ARGOS_GPS`, `ARGOS_GPS_MATCHED` and `ARGOS_GPS_LIVE` streams and
their provisioning scripts were removed on 2026-10-12: map matching runs on the
Mac without a channel, and current position is read from the database.

## Validation

```sh
mac-server/ingest/.venv/bin/python mac-server/nats/verify.py
```

This verifies anonymous rejection and that a rider credential cannot publish
another rider's GPS, a telemetry subject, or read another inbox. It stores nothing.
`validation.json` holds the latest report. Pi runtime code is native C under
`argos-pi/src`; the installer no longer deploys the Python recovery
harness. That historical test is archived on the master under
`tests/archive/pi_recovery_harness.py`. New Pi-side tests must also use C;
Python deployment/orchestration belongs on the master only.

Verified on 2026-10-10: 14 ingestion tests, 17 recorder/storage tests, C outbox
restart after a simulated connection outage, and sensor-event persistence. A physical webcam run saved 114 frames in two clips before the
storage change. After the switch to filesystem storage, a labelled synthetic 30-frame recording
was stored, decoded, checksum verified and found in PostgreSQL through JetStream.
The final physical-camera probe found `/dev/video0` absent, so a new live webcam
capture after the storage switch still needs the camera reconnected.

Inspect runtime status:

```sh
docker compose -f mac-server/nats/compose.yaml ps
docker compose -f mac-server/nats/compose.yaml logs --tail 20 ingest
docker compose -f mac-server/video-ingest/compose.yaml exec -T video-recorder cat /spool/status.json
```

## Shared two-Pi deployment (2026-10-10)

Both devices use the same `argos-pi` repository and the same native C publisher
binary. `ARGOS_RIDER_ID=1|2` selects a fixed user ID, session prefix, subject,
stream, and inbox; arbitrary subjects/users are not accepted as profile options.
Each durable outbox is bound to its rider and refuses a mismatched profile.
Existing rider1 outboxes retain their checkpoint and pending payload.

| Setting | pi0805 | pi2304 |
| --- | --- | --- |
| User | 1 | 2 |
| Session prefix | r1- | r2- |
| Source SQLite | `~/argos-pi/gps-sensor-c/gps.db` | `~/.local/state/argos-gps/gps.db` |
| Subject | `argos.rider1.gps.batch` | `argos.rider2.gps.batch` |
| Mac tunnel LaunchAgent | `com.argos.mesh-ingest-tunnel` | `com.argos.pi2304-ingest-tunnel` |

This table describes the 2026-10-10 SQLite-forwarder deployment. Both Pis now
run `argos-sensor-stream` from `argos-pi` `main` with no SQLite or outbox; see
[RASPI.md](../../RASPI.md) for the current services.

The native C tests passed for both user/profile encodings and durable pending
bytes. At 20:24 KST, pi2304's first 60 new GPS samples reached PostgreSQL as
user 2; pi0805 resumed ingestion as user 1 and began draining its backlog.
Both recorder binaries and both publisher binaries have matching SHA-256 hashes.
First deployment tails new committed rows; pi2304's older local history was not
backfilled. GPS data arriving without a fix proves transport, not valid location.

## Direct sensor stream (both Pis)

Both Pis publish GPS from GPSD directly in C, with no SQLite recorder, outbox or
matcher database. Since 2026-10-12 GPS is the only thing they send to the Mac:
UWB, radar and LoRa readings go to the rider's phone over UDP and to the Pi's
local status snapshot (`argosctl`), and `argos.riderN.telemetry.*` is no longer
published. The rows of those kinds in `app.telemetry` end on that date.
The Pi retries from bounded RAM only; unpublished data is lost on restart/power
loss or when the queue fills. Broker persistence begins after JetStream PubAck.
