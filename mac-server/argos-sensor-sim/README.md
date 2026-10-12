# argos-sensor-sim

Host-side CLI for synthetic Argos Pi readings. One deterministic sensor model
feeds JSON stdout, NATS, authenticated HTTP endpoints that match the iOS
interfaces, and the Pi's UDP phone feed. This is the CLI layer for a future simulator app.

## Start here

From this directory, run `make install` to link `argos-sensor-sim` into
`~/.local/bin` (which must be on PATH). The installer refuses to replace an
existing unrelated command. Python 3.10+ is required; sample, run, serve and
control commands use only the standard library.

```sh
argos-sensor-sim                                # all sensors for 10 seconds
argos-sensor-sim sensors
argos-sensor-sim scenarios
argos-sensor-sim sample
argos-sensor-sim run --duration 30
argos-sensor-sim run --scenario approach --sensors gps,uwb,radar --duration 40
argos-sensor-sim run --duration 0                 # until Ctrl+C
```

Every `run` line is a complete JSON reading with `schema_version`, `synthetic`,
`run_id`, `sensor`, `rider_id`, `sequence`, `elapsed_ms`, `sampled_at_ms`,
`scenario`, `subject`, and `data`. There are no banners or closing summary on
stdout. JSON is the default; `--json` is also accepted. Errors are JSON on stderr:
exit 2 for invalid arguments and 3 for transport/dependency failure. Normal exit,
Ctrl+C, SIGTERM, or a closed output pipe returns 0. `--help` is human-readable.

Use `argos-sensor-sim schema` for the machine-readable interface, event JSON
Schema, units, transport semantics and endpoint list.

## Readings and scenarios

| Sensor | Default cadence | Simulated values |
| --- | --- | --- |
| GPS | 1 Hz | Latitude, longitude, altitude, speed, course, UTC time, fix state, satellites, HDOP |
| UWB | 2 Hz | Range to the other rider, AA01/AA02 addresses, SNR, freshness |
| Rear radar | 5 Hz | LD2451 angle, distance, direction, relative speed, SNR, TTC, warning and receiver health |
| LoRa | Every 5 seconds | STM32 temperature, humidity and brightness packet, sender, RSSI and reported SNR |
| Vision | 2 Hz | Nano humans, cars, bicycles, motorcycles, combined bikes and inference metadata |

The two riders move around a synthetic circle near Ilsan Lake Park at a
baseline 18 km/h, varying smoothly within 10 percent. Rider 2 is about 32 m ahead;
UWB is derived from their actual separation with 15 cm of noise, rounded to centimeters. This
circle is a test trajectory, not a road-routed cycling course. `--speed-kmh 0`
keeps both riders stopped. `--rider-id 2` swaps the local and peer roles.

`healthy` provides valid readings. `approach` moves a rear vehicle toward the
cyclists, through CAUTION/WARNING/DANGER, past them, out of range, and then away.
The warning and TTC calculation uses the Pi receiver's thresholds. `radar-empty`
has fresh SAFE frames with zero targets. `radar-stale`, `gps-loss`,
`peer-gps-loss`, `uwb-loss`, `lora-loss`, `vision-loss`, and `offline` exercise
unavailable readings. `cycle` runs each scenario for 15 seconds before recovering
to healthy. Missing values are null, never invented zero measurements.

Snapshots use a fixed default epoch; streams and servers default to current
UTC time. Repeat a stream exactly by fixing the seed, epoch and run ID:

```sh
argos-sensor-sim sample --at 22 --scenario approach
argos-sensor-sim sample --at 22 --scenario approach --api
argos-sensor-sim run --fast --duration 60 --seed 42 \
  --epoch-ms 1800000000000 --run-id replay-42 > /tmp/argos-readings.ndjson
```

`--fast` advances simulation time without sleeping; it is for files and isolated
pipeline tests. Use real-time mode and the current epoch for freshness checks.
Duration excludes its endpoint: 10 seconds generates 10 GPS, 20 UWB, 50 radar,
2 LoRa and 20 vision readings. `data` holds the source payload; the outer
`sampled_at_ms` denotes the scheduled tick even when that sensor is unavailable.

## HTTP for the simulator app and iOS

```sh
argos-sensor-sim serve --scenario healthy
# Another terminal:
argos-sensor-sim status
argos-sensor-sim scenario radar-stale
argos-sensor-sim scenario healthy
```

The default is `http://127.0.0.1:28766`, distinct from the existing iOS tools
prototype on 18766 and the Pi API on 8766. `serve --port 0` allocates a free port;
its first stdout line is `server.ready` with the actual host, port and run ID.
The server remains in the foreground. A native app should spawn this executable,
read that line, run `status` / `scenario NAME --url URL`, and stop the child with
SIGTERM. For charts, it can consume `run` NDJSON or GET `/sim/sensors`. No daemon
or PID file is involved. `scenario` preserves elapsed time and rider motion.

Requests require `Authorization: Bearer <token>`. The local default token is
`argos-simulation-only`. `ARGOS_SIM_TOKEN` overrides it for both server and
control commands; it is never printed. A custom token is required when binding
outside loopback, for example `--host 0.0.0.0` for a physical iPhone. Use that
Mac address, port and simulator token in a development iOS configuration.

| Endpoint | Consumer |
| --- | --- |
| `GET /v1/state` | iOS `PiState`, including GPS freshness and no-fix behavior |
| `GET /v1/rear-radar` | iOS `RearRadarSnapshot` |
| `GET /v1/team` | iOS `TeamSnapshot`, with peer GPS and scalar UWB range |
| `POST /v1/team` | Sharing lease `{session, sequence, enabled}`; 15-second lifetime |
| `GET /sim/sensors` | All sensor payloads for the future simulator app |
| `GET /sim/uwb`, `/sim/lora`, `/sim/vision` | Individual additional payloads |
| `GET /sim/status`, `POST /sim/control` | CLI status and scenario controls |

The iOS team client renews its sharing lease; before a lease, `/v1/team` returns
no members. Sequence numbers prevent delayed requests from undoing a disable.
During `offline`, Pi endpoints return 503 while simulator controls remain
reachable.

### Phone feed (UDP)

The iOS Telemetry screen has one input: the datagrams a Pi pushes to the phone
on port 8770 (`argos-pi/docs/STREAM.md`). `serve --phone-udp` sends the same
datagrams; it is off unless set, like `ARGOS_PHONE_UDP` on a Pi.

```sh
argos-sensor-sim serve --phone-udp 127.0.0.1:8770          # iOS Simulator
argos-sensor-sim serve --phone-udp IPHONE_TAILSCALE_IPV4:8770
```

The target must be loopback or a Tailscale address. Radar goes twice a second;
GPS, UWB and LoRa once a second. The envelope names `pi0805` for rider 1 and
`pi2304` for rider 2, with the run ID as the session. Bodies carry the fields
the Pi sends: the GPS reading with `receiver_reporting`, a four-field UWB
range, the radar frame without receiver diagnostics, and a LoRa body with
`connected`, `received_at_ms` and the peer's fix. A lost UWB range sends no
datagram and `offline` sends none at all. The app's simulation mode reads
`pi0805`, so use the default rider 1 for it. The HTTP adapter is for live telemetry; it does not implement stored
ride pagination. iPhone CoreLocation and ride metrics remain separate from the
Pi sensor feed; this CLI does not move the phone's location or bypass sign-in.

## NATS publishing

Install the optional, pinned official client with `make publish-deps`. The
launcher automatically uses this directory's `.venv` when present. The
implementation follows [the NATS Python client](https://github.com/nats-io/nats.py/tree/v2.16.0).

For a disposable local broker, run this in a separate terminal and stop it with
Ctrl+C when finished (it has no persistent volume):

```sh
docker run --rm -p 127.0.0.1:14223:4222 nats:2.12-alpine -js
```

```sh
argos-sensor-sim publish --nats-url nats://127.0.0.1:14223 --duration 30
argos-sensor-sim publish --nats-url nats://127.0.0.1:14223 \
  --jetstream --namespace sim.ios-test --scenario approach --duration 40
```

Select a dedicated test broker explicitly. Subjects are:

```text
sim.argos.rider1.gps.live
sim.argos.rider1.uwb.range
sim.argos.rider1.rear-radar.latest
sim.argos.rider1.lora.received
sim.argos.rider1.vision.counts
```

`--namespace` must start with `sim.`. `--rider-id 2` uses `rider2`. NATS receives
the **data payload**, not the `run` envelope, with `Argos-Synthetic: true` and
an idempotency header based on run/rider/sensor/sequence. Keep the same run ID
only for intentional replay of identical input. GPS follows the Pi live JSON
contract. The other four subjects are explicitly simulator JSON interfaces;
the current Pi does not publish all five on NATS.

Default output contains one `publish.ack` JSON line after each broker flush.
This proves a broker roundtrip, not persistence or downstream ingestion.
`--jetstream` waits for a PubAck and returns stream name/sequence/duplicate;
a stream covering these simulator subjects must already exist. The CLI never
creates, reconfigures or deletes streams. `ARGOS_SIM_NATS_TOKEN` supplies a
test-broker token, if needed. Embedded credentials in URLs are rejected.
The disposable broker command above enables JetStream but does not create a
stream; the first publishing example works immediately using core NATS.

This tool does not access serial ports/BLE, inject into GPSD, change live Pi
databases, or use production credentials. GPS historical protobuf batching and
OSRM output are derived pipeline products, outside this first version. Vision
counts are a JSON projection tagged `source_kind=validation`, not video or
protobuf POSTs to the real Nano receiver. LoRa data describes received packets;
it makes no claim of radio transmission or peer acknowledgment.

## Validation

```sh
make test
# With optional dependency and a disposable JetStream-enabled broker:
ARGOS_SIM_TEST_NATS_URL=nats://127.0.0.1:14223 make test PYTHON=.venv/bin/python
```

Tests cover deterministic replay, independent cadences, physically consistent
GPS/UWB, the real Pi radar parser/thresholds, LoRa packet fields, count invariants,
dropouts/recovery, JSON errors, real-time pacing, process termination, HTTP
auth/control/leases, the phone feed's bodies, envelope and UDP delivery, and (when opted in) real NATS delivery, PubAck, deduplication
and missing-stream failure. The opt-in tests create uniquely named short-lived
`SIM_...` streams on the selected test broker and remove only those streams.
See `VALIDATION.md` for the completed first-version checks.
