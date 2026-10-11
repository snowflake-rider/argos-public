# Native C GPS publisher

`src/gps_forwarder.c` follows committed rows in `../src/gps.db`, encodes
them with the existing nanopb GPS encoder, and publishes to JetStream. It stores
pending bytes and its checkpoint in a separate SQLite file; it does not modify
the recorder's source DB. User service: `argos-gps-jetstream`; its canonical
template is `config/systemd/argos-gps-jetstream.service` at the repository root.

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
do not delete it to troubleshoot a connection outage. The existing recorder
commits approximately once per minute. A broker ACK does not itself confirm a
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
