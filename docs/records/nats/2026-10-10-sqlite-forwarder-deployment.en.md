# NATS: the 2026-10-10 SQLite-forwarder deployment (history)

[한국어](2026-10-10-sqlite-forwarder-deployment.md) · **English**

Moved out of `mac-server/nats/README.md` on 2026-10-12. This describes the
first two-Pi deployment, when each Pi recorded GPS to SQLite and a C forwarder
with a durable outbox published it. That recorder, forwarder and outbox were
removed on 2026-10-12: both Pis now run `argos-sensor-stream` with no SQLite;
see `RASPI.md` at the workspace root and the current
[NATS guide](../../../server/nats/README.en.md). Nothing here is a current procedure.

`pi_recovery_harness.py` in this folder is the Python recovery test for that
outbox (formerly `mac-server/nats/tests/archive/`). It is not run by anything.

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

(`com.argos.mesh-ingest-tunnel` was later replaced by
`com.argos.tailscale-ingest-tunnel`.)

The native C tests passed for both user/profile encodings and durable pending
bytes. At 20:24 KST, pi2304's first 60 new GPS samples reached PostgreSQL as
user 2; pi0805 resumed ingestion as user 1 and began draining its backlog.
Both recorder binaries and both publisher binaries have matching SHA-256 hashes.
First deployment tails new committed rows; pi2304's older local history was not
backfilled. GPS data arriving without a fix proves transport, not valid location.

## Validation on 2026-10-10

Verified on 2026-10-10: 14 ingestion tests, 17 recorder/storage tests, C outbox
restart after a simulated connection outage, and sensor-event persistence. A physical webcam run saved 114 frames in two clips before the
storage change. After the switch to filesystem storage, a labelled synthetic 30-frame recording
was stored, decoded, checksum verified and found in PostgreSQL through JetStream.
The final physical-camera probe found `/dev/video0` absent, so a new live webcam
capture after the storage switch still needs the camera reconnected.
