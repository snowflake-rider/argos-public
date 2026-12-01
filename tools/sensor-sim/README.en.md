# argos-sensor-sim

[한국어](README.md) · **English**

Host-side CLI for synthetic Argos Pi readings. One deterministic sensor model
feeds JSON stdout, authenticated HTTP endpoints that match the iOS
interfaces, and the Pi's UDP phone feed. This is the CLI layer for a future simulator app.

It is the only simulator in the workspace. The iOS app's simulation mode, its
unit tests and its UI tests run against `argos-sensor-sim serve`; see
`apps/ios/docs/SIMULATION.md`.

## Start here

From this directory, run `make install` to link `argos-sensor-sim` into
`~/.local/bin` (which must be on PATH). The installer refuses to replace an
existing unrelated command. Python 3.10+ is required; the CLI uses only the
standard library.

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
exit 2 for invalid arguments and 3 for transport failure. Normal exit,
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

The two riders follow a recorded bicycle route through Ilsan Lake Park at a
constant 18 km/h. `argos_sensor_sim/ilsan.geojson` holds the 76 points an OSRM
bike router returned for the 1.19 km path from 37.650984, 126.770795 to
37.657503, 126.766874 (the request, source and retrieval date are in the file);
`route.py` interpolates along them and nothing is routed at run time. At the end
the riders turn round and ride the same path back, about 3 minutes 58 seconds
each way; the two ends are never joined by a straight line. `--once` stops them
at the last point instead. Rider 2 is 32 m ahead along the road; UWB is derived
from their actual separation with 15 cm of noise, rounded to centimeters.
`--speed-kmh 0` keeps both riders stopped. `--rider-id 2` swaps the local and
peer roles. The route data is © [OpenStreetMap contributors](https://www.openstreetmap.org/copyright),
under ODbL; routing by [OSRM / FOSSGIS](https://map.project-osrm.org/about.html).

`healthy` provides valid readings. `approach` moves a rear vehicle toward the
cyclists, through CAUTION/WARNING/DANGER, past them, out of range, and then away.
The warning and TTC calculation uses the Pi receiver's thresholds. `radar-danger`
holds one vehicle 8 m behind and closing, a steady DANGER. `radar-empty`
has fresh SAFE frames with zero targets. `radar-stale`, `gps-loss`,
`peer-gps-loss`, `uwb-loss`, `lora-loss`, `vision-loss`, and `offline` exercise
unavailable readings. `offscreen` puts the peer 1.4 km north of the local rider,
beyond UWB range, for the phone's off-map marker. `phone-gps-loss` takes the fix
away from the simulated iPhone only. `cycle` runs each scenario for 15 seconds
before recovering to healthy. Missing values are null, never invented zero
measurements. `argos-sensor-sim scenarios` lists them all.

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
argos-sensor-sim restart                          # riders back to the start of the route
```

The default is `http://127.0.0.1:28766`, distinct from the Pi API on 8766. `serve --port 0` allocates a free port;
its first stdout line is `server.ready` with the actual host, port and run ID.
The server remains in the foreground. A native app should spawn this executable,
read that line, run `status` / `scenario NAME --url URL`, and stop the child with
SIGTERM. For charts, it can consume `run` NDJSON or GET `/sim/sensors`. No daemon
or PID file is involved. `scenario` preserves elapsed time and rider motion.
`restart` puts the riders back at the start of the route while timestamps carry
on, so readings stay fresh; finish any ride being recorded first, or the jump
enters it.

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
| `GET /sim/phone` | iOS `SimulatedPhoneLocation`: a fake iPhone GPS fix at the local rider's position |
| `GET /sim/sensors` | All sensor payloads for the future simulator app |
| `GET /sim/uwb`, `/sim/lora`, `/sim/vision` | Individual additional payloads |
| `GET /sim/status` | Run ID, elapsed time, scenario, route length, speed, `loop` and request counts |
| `POST /sim/control` | Body `{"scenario": NAME}`; the `scenario` command |
| `POST /sim/restart` | Riders back to the start of the route; the `restart` command |

The iOS team client renews its sharing lease; before a lease, `/v1/team` returns
no members. Sequence numbers prevent delayed requests from undoing a disable.
During `offline`, the Pi endpoints (`/v1/...`) return 503 while simulator
controls and `/sim/phone` remain reachable: the outage is the Pi's, not the
phone's.

`/sim/phone` returns `synthetic`, `timestamp` (Unix seconds), `fix_valid`, `lat`,
`lon`, `speed_mps`, `horizontal_accuracy` (3 m) and `course_deg`, once a second.
In simulation mode the iOS app records its ride from this instead of
CoreLocation, so the phone and the Pi report the same road. Only the
`phone-gps-loss` scenario clears its `fix_valid`.

### Phone feed (UDP)

The iOS Telemetry screen has one input: the datagrams a Pi pushes to the phone
on port 8770 (`devices/pi/docs/STREAM.md`). `serve --phone-udp` sends the same
datagrams; it is off unless set, like `ARGOS_PHONE_UDP` on a Pi.

```sh
argos-sensor-sim serve --phone-udp 127.0.0.1:8770          # iOS Simulator
argos-sensor-sim serve --phone-udp IPHONE_TAILSCALE_IPV4:8770
```

The target must be loopback or a Tailscale address. Radar goes twice a second;
GPS, UWB and LoRa once a second. The envelope names `pi0805` for rider 1 and
`pi2305` for rider 2, with the run ID as the session. Bodies carry the fields
the Pi sends: the GPS reading with `receiver_reporting` (the same field set as
`gps_payload()` in `devices/pi/src/sensor_stream.c`; a reading without a fix has
null coordinates and no speed, course, altitude or HDOP), a four-field UWB
range, the radar frame without receiver diagnostics, and a LoRa body with
`connected`, `received_at_ms` and the peer's fix. A lost UWB range sends no
datagram and `offline` sends none at all. The app's simulation mode reads
`pi0805`, so use the default rider 1 for it. The HTTP adapter is for live telemetry; it does not implement stored
ride pagination. This CLI does not touch CoreLocation or bypass sign-in: the
app's Debug simulation mode chooses to read `/sim/phone`.

## Subject labels

Each reading carries a `subject` label, `sim.argos.rider1.<suffix>` by default
(`gps.live`, `uwb.range`, `rear-radar.latest`, `lora.received`,
`vision.counts`). `--namespace` changes the prefix and must start with `sim.`;
`--rider-id 2` uses `rider2`. The label is only a name: the `publish` command
and its NATS client were removed on 2026-10-12 because nothing subscribed to
them. To test the Mac pipeline end to end use
[sim-stack](../sim-stack/README.en.md), which runs the real `argos-sensor-stream`.

This tool does not access serial ports/BLE, inject into GPSD, change live Pi
databases, or use production credentials. GPS historical protobuf batching and
OSRM output are derived pipeline products, outside this first version. Vision
counts are a JSON projection tagged `source_kind=validation`, not video or
protobuf POSTs to the real Nano receiver. LoRa data describes received packets;
it makes no claim of radio transmission or peer acknowledgment.

## Validation

```sh
make test
```

Tests cover deterministic replay, independent cadences, physically consistent
GPS/UWB, the real Pi radar parser/thresholds, LoRa packet fields, count invariants,
dropouts/recovery, JSON errors, real-time pacing, process termination, HTTP
auth/control/leases/restart, the recorded route and both ways of ending it, the
simulated iPhone fix, the phone feed's bodies, envelope and UDP delivery.
The first-version checks (which included the removed NATS publisher) are in
[../../docs/records/argos-sensor-sim/](../../docs/records/argos-sensor-sim/validation-20261012.en.md).
