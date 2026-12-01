# C streaming validation — 2026-10-10

[한국어](STREAM-VALIDATION.md) · **English**

The local repository changes were checked on macOS ARM64 and Debian Bookworm
ARM64 in Docker, using nats.c v3.11.0 and a disposable NATS 2.12 JetStream broker.
No test messages were sent to the live broker or PostgreSQL database.

Passed:

- Default C camera build with `-std=c11 -Wall -Wextra -Werror` on both platforms.
- The then-optional camera broker build on ARM64 Linux (since retired).
- `make -C camera-stream test`: exact frame bytes, fragmented acknowledgements,
  rejected handshake, rejected incomplete delivery acknowledgement, invalid ports.
- `make -C src test`: canonical UUID session encoding, protobuf compatibility,
  distinct identical no-fix samples, durable pending payloads, invalid-row retention.
- Isolated-broker integration via `NATS_TEST_URL`: historical rows skipped on first
  start, pending data retained without a PubAck, exact pending bytes replayed after
  restart, and two distinct messages acknowledged and stored in JetStream.
- Staged Git whitespace check; build products and credentials excluded.

The GPS test caught the session-length bug: prefixing a 36-character recorder
UUID with `r1-` exceeded the encoder limit. UUID hyphens are now removed before
prefixing, preserving every UUID bit, and this case has a regression test.

Repeat the tests with the existing Pi dependency layout:

```sh
make -C camera-stream test
make -C src test
# Only against an empty disposable broker with JetStream enabled and no auth:
NATS_TEST_URL=nats://127.0.0.1:44222 make -C src test
```

Override `NATS_ROOT` when the nats.c checkout and `nats-build/lib/libnats_static.a`
are elsewhere. On macOS, also export `CPPFLAGS=-D_DARWIN_C_SOURCE` before running
make so the POSIX-feature build exposes BSD `flock` declarations.

A fresh physical Pi build/camera test was not completed in this validation run.
Pi SSH initially responded through Tailscale, then timed out through the
available remote paths. `/dev/video0` was absent during the reachable
check. ARM64 Linux container results do not establish physical camera operation.
