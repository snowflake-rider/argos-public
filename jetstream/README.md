# Native C GPS channels

| Purpose | Input | Subject (rider 1) | Service |
| --- | --- | --- | --- |
| Live | Each new GPSD TPV report, immediately | `argos.rider1.gps.live` | `argos-gps-live` |
| History | Existing committed SQLite rows, protobuf | `argos.rider1.gps.batch` | `argos-gps-jetstream` |
| Matched history | Read-only SQLite follower to local OSRM, JSON | `argos.rider1.gps.matched` | `argos-gps-matcher` |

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
the recorder's source DB. User service: `argos-gps-jetstream`; its canonical
template is `config/systemd/argos-gps-jetstream.service` at the repository root.

The recorder commits every approximately 1 Hz sample immediately. The history
publisher checks for a new committed row every 100 ms while idle and publishes
one protobuf point per message. The matcher also checks every 100 ms and sends
available windows with at least two valid observations through local OSRM;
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

This uses real local OSRM and a fake localhost GPSD, never the serial device.
It checks unavailable-OSRM checkpoint retention, absent-stream durable buffering,
JetStream PubAcks, restart replay, lost-ACK deduplication, source immutability,
live latency, device filtering and invalid-fix handling. It creates/deletes
`ARGOS_GPS_MATCH_TEST` and `ARGOS_GPS_LIVE`; never use the production broker.
