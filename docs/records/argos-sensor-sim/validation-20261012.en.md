# First-version validation

[한국어](validation-20261012.md) · **English**

Validated on 2026-10-12 on the Mac with Python 3.14.8 and the pinned
`nats-py==2.16.0` client. **28 tests passed**, including all four optional real
NATS integration tests.

```sh
ARGOS_SIM_TEST_NATS_URL=nats://127.0.0.1:32773 \
  make test PYTHON=.venv/bin/python
```

The broker was a newly created `nats:2.12-alpine` Docker container, bound to an
ephemeral loopback port with JetStream storage only inside that container.
Tests used unique `sim.test_...` subjects and `SIM_...` stream names. Test streams
were deleted and the disposable container stopped and removed after validation.
The address above is evidence of that completed run, not a running service.

- All five sensor types arrived on a real NATS subscription with their JSON
  payloads and synthetic headers intact. Core publishing reported flushes,
  without claiming persistence.
- JetStream returned stream acknowledgments for five sensor readings, stored
  the expected payloads, and deduplicated a replay to the same five messages.
  Missing streams produced exit 3 with a JSON error and no successful ack.
- GPS motion and UWB range agreed over a five-minute trajectory. Replay is
  deterministic for fixed seed, epoch, run ID and options, independent of reads.
  Each sensor maintained its own cadence and monotonically increasing sequence.
- Simulated rear radar frames passed the real Pi protocol parser. Their
  SAFE/CAUTION/WARNING/DANGER assessments and TTC matched the Pi implementation.
  Empty/stale readings, GPS/UWB/LoRa/vision loss and cycle recovery were checked.
  The test builds the Pi's C parser (`argos-pi/src/radar_protocol.c`) with `cc`
  into a temporary library and calls `radar_parse` and `radar_target_level`
  directly; it skips when no C compiler is available.
- HTTP tests exercised the iOS telemetry payload fields and freshness,
  authentication, invalid requests, scenario control, offline 503s, and sharing
  leases including expiry and out-of-order disable requests.
- CLI subprocess tests covered default all-sensor emission, filtered NDJSON,
  structured errors, credential redaction, real-time pacing, SIGTERM, a closed
  output pipe, foreground server control, and release of its listening port.
- Installed `~/.local/bin/argos-sensor-sim` was checked using `--version`,
  `sensors`, a radar DANGER snapshot, and a fixed-time GPS/UWB stream. Re-running
  the installer preserved the existing matching symlink.

The simulator app and iOS UI have not been built or exercised as part of this
CLI stage. Historical GPS protobuf batching, OSRM, radio delivery, video and
iPhone CoreLocation injection are outside this version's validation scope.
