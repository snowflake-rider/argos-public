# Argos Mac GPS ingestion

Pipeline: nanopb / `nats.c` source → NATS JetStream → Python protobuf decoder → PostgreSQL/PostGIS.
The source contract is in `proto/gps.proto`, copied with the same proto2 labels,
field numbers, types and package. Generated bindings are checked in.

## Start on this Mac

The existing PostgreSQL container must be running, with database `argos` and
network `argos-postgres_default`. From `mac-server`:

```sh
sh postgres/apply-schema.sh
docker compose -f nats/compose.yaml up -d --build
docker compose -f nats/compose.yaml logs -f ingest
```

`apply-schema.sh` initializes only an empty database from `postgres/sql/schema.sql`.
Do not run it against populated storage. Existing deployments use the explicit
numbered migration described in [the database guide](../postgres/README.md).
The same canonical schema initializes a fresh PostgreSQL volume.

PostgreSQL credentials come from the existing `postgres/postgres.env` file.
The receiver runs as an unprivileged container user and connects over the
existing Docker network. Both services restart automatically with Docker.

Connection contract, one stream per rider (`N` is 1 or 2):

| Setting | Value |
| --- | --- |
| NATS URL from this Mac | `nats://127.0.0.1:4222` |
| JetStream stream | `ARGOS_RIDER1_GPS` / `ARGOS_RIDER2_GPS` |
| Publish subject | `argos.riderN.gps.batch` |
| Durable pull consumer | `riderN-postgres` |
| Supported schema version | `1` |
| Body | One raw, non-length-prefixed `argos.GpsBatch` per NATS message |
| Limits | 1 MiB payload, 10,000 points, 512 UTF-8 bytes for session ID |

The local broker persists JetStream files in the `argos-nats_nats-data` Docker
volume. `nats/setup.py` creates the streams; the receiver also creates a missing
one. Each has a 1 GiB limit and rejects
new publishes when full, rather than evicting stored messages. There is no
automatic retention cleanup. Existing streams are used without changing their
configuration. A full stream requires deliberate retention/archival management.

`NATS_BIND_IP` controls the broker's host binding; default is `127.0.0.1`.
For a source on a trusted private LAN, set it to the Mac's private LAN address
and recreate the broker with Compose. The source then uses that address on port
4222. The supplied local broker has no authentication; configure NATS accounts
and TLS before exposure beyond that trusted network. Do not expose PostgreSQL.

The `ingest` service uses the names above and takes no subject, stream or durable
settings. Changing a durable name creates a new
consumer and replays retained messages; each replay appends new GPS rows.

## Source publishing

Use the `nats.c` JetStream binary publish API (`js_Publish`) with the nanopb
output buffer and `stream.bytes_written` as its length. Do not use a string
publish function or `strlen`: protobuf may contain zero bytes. Send the raw
message, without JSON/base64, a gRPC envelope, or nanopb delimited framing.
Wait for the JetStream publish acknowledgement and keep/retry bytes locally
on a timeout or publish error. A broker acknowledgement confirms stream
persistence, not a completed database insert.

The Mac deliberately accepts repeated deliveries without hash comparison or
skipping duplicates. It assigns a new point_id to every stored point. Keep the
same durable consumer when redeploying to avoid replaying its entire history.

User IDs must exist in `app.users`; ingestion does not invent usernames.
A source session ID belongs to exactly one user and must be globally unique.
The current implementation supports `schema_version = 1` as a provisional
application contract; confirm that value with the source.

## Storage and delivery behavior

- `app.sessions` contains user Start/Stop rides only. Ingestion never creates
  these rows. Process identity stays on GPS points as source_session_id;
  user_id owns every point. The unused source_first_received_at column was removed
  in migration 020. Each point keeps received_at for ingestion and freshness.
- `app.gps_points` stores each raw point with `is_raw=true`, a nullable user-ride session_id,
  point_time and received_at. The same table holds inferred coordinates with
  is_raw=false, written by the Mac map matcher ([MATCHED.md](MATCHED.md)).
- Optional absence remains NULL and explicit zero remains zero. No-fix records
  are retained. The original UTC components remain in details.utc, while
  point_time provides one UTC timestamp for ordinary queries.
- A whole incoming message is saved in one transaction before ack_sync().
  Database failures and unknown users receive delayed NAKs; malformed input and
  session ownership conflicts still terminate their invalid delivery.
- Every repeated delivery appends rows. Original wire envelopes from before the
  consolidation are preserved in the private recovery archive, not a live batch
  table. New wire messages follow the existing broker's retention policy.

```sql
SELECT point_id, session_id, received_at, point_time, lat, lon,
       satellites_used, fix_quality
FROM app.gps_points WHERE is_raw
ORDER BY received_at DESC, point_id DESC LIMIT 100;
```

## Development and tests

From `mac-server/ingest`:

```sh
uv venv .venv
uv pip install --python .venv/bin/python -r requirements.txt
.venv/bin/python -m unittest discover -s tests -v
```

Database tests are enabled by `ARGOS_TEST_DATABASE_URL`; use a disposable
database, since tests initialize the canonical schema and insert synthetic records. Set
`ARGOS_TEST_NATS_URL` to an isolated JetStream broker to enable the delivery
integration test. It creates and removes a unique stream. Tests cover optional
presence, fractional seconds, required nested fields, invalid floats, malformed
wire data, unknown fields, concurrent retries, transaction rollback, SQL
precision, delayed redelivery, invalid messages, and durable offline resume.

`python -m argos_ingest` runs one GPS consumer outside the container, for an
isolated test broker. It needs standard `PGHOST`, `PGPORT`, `PGUSER`, `PGPASSWORD`
settings and database `argos`, or `ARGOS_DATABASE_URL` as a connection string:

```sh
NATS_URL=nats://127.0.0.1:14223 .venv/bin/python -m argos_ingest \
  --subject sim.gps.test --stream TEST_GPS --durable test-postgres
```

`--subject`, `--stream` and `--durable` (or `NATS_SUBJECT`, `NATS_STREAM`,
`NATS_DURABLE`) are required; a missing stream is created, so do not point this
at the live broker. `NATS_TOKEN` is supported when the broker uses token authentication.
Use `tls://` URLs for a TLS broker with a system-trusted certificate.

Regenerate bindings with protoc 36.2:

```sh
protoc -I proto --python_out=argos_ingest proto/gps.proto
```

Stop the receiver and broker with `docker compose -f ../nats/compose.yaml down`.
Do not pass `-v` unless you intend to delete the broker's stored messages.

References: [Nanopb](https://github.com/nanopb/nanopb),
[NATS C client](https://github.com/nats-io/nats.c),
[NATS Python client](https://github.com/nats-io/nats.py).

## One container: `argos-ingest`

`argos_ingest.service` runs the rider 1 GPS, rider 2 GPS and telemetry consumers
plus the Mac map matcher in one process, as the `ingest` service in
`nats/compose.yaml`. Each consumer keeps its own stream, durable consumer name
and, for GPS, enforced user ID, so JetStream positions carried over from the
earlier separate containers. The map matcher logs in to PostgreSQL as the
restricted `argos_matched_ingest` role; see [MATCHED.md](MATCHED.md). If one
worker ends, the process exits and Docker restarts all of them; unprocessed
messages wait in JetStream.

## Non-GPS telemetry consumer

The telemetry consumer (`argos_ingest.events`) writes only `app.telemetry`. Video metadata and malformed-message
records share this table and its `kind` column. Since 2026-10-12 the Pis no
longer publish UWB, radar or LoRa (`argos.riderN.telemetry.*`), so those kinds
are earlier history, and the broker no longer accepts those subjects. An
unrecognised message is stored as `other` with its full payload but no device or ride. Original JSON and wire bytes are
retained; commits precede ACKs. GPS ingestion is independent. See the
[database guide](../postgres/README.md) for fields and migration/rollback.

`tests/test_events.py` covers retired sensor subjects, device/session association,
malformed JSON, complete video payloads, concurrent event retries, identity
conflicts, transaction rollback, read-only access, lost ACKs and offline resume.
Use a fresh database named `argos_telemetry_test_*` via
`ARGOS_EVENTS_TEST_DATABASE`, the existing POSTGRES_USER/POSTGRES_PASSWORD, and
an isolated `ARGOS_TEST_NATS_URL` whose host contains `test-nats`. The suite never
publishes its `sim.*` messages on the production broker.
