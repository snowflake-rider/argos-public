# Argos Pi Sensors

## Current pi2304 data flow

pi2304 sends raw GPS, live GPS and matched GPS events to Mac JetStream with the native C `argos-sensor-stream` service. It does not record new sensor data in Pi SQLite. Mac PostgreSQL retains GPS history. UWB readings only update the latest local RAM status; they are not published to JetStream or stored as history. The OSRM engine and country graph run on the Mac. A Pi worker sends HTTP requests through the Mac tunnel, validates responses and publishes matched events. pi0805 retains the older pipeline. See [direct streaming and its RAM retry limits](jetstream/README.md).


The first deployment profile contains **GPS, UWB, rear radar, LoRa, and GPS
publishing**. LoRa is required, not an optional package component.
Start with [deployment](docs/SENSORS-DEPLOY.md) and
[pi0805 wiring and verification](docs/PI0805-SENSORS.md).
Remote connectivity uses [Tailscale only](docs/TAILSCALE.md). GPS publishing
reaches the Mac broker through a loopback SSH tunnel over the tailnet.
NATS JetStream is the only supported messaging backend. GPS batches and camera
recording events use JetStream; the separate camera adapter stores video files.
Both Pis use [Mac-hosted South Korea bicycle routing and gap matching](docs/OSRM.md).
The native matcher client stays on each Pi; OSRM computation and the country graph run once on the Mac.
New GPSD readings publish immediately on a dedicated live JetStream subject.
The pi2304 client consumes current GPS readings in RAM; the pi0805 client follows
committed GPS rows. Both publish Mac OSRM-inferred bicycle geometry without changing raw fixes.
The map is deployed separately from the source package.

## Build, test, package

On an ARM64 Pi with the documented dependencies:

```sh
export PATH="$HOME/.local/bin:$PATH"
make sensors
make sensor-deps
make test-sensors
make test-package
```

`make package-sensors` also works on the Mac. It creates the source bundle
`dist/argos-pi-sensors.tar.gz` using
[`config/sensors-package.files`](config/sensors-package.files).
It contains no recordings, credentials, build caches, camera/video apps,
dashboards, or vendored legacy Tailscale transport. It is not a Pi OS image;
system dependencies and per-device configuration are separate.

## Read-only CLI

Build `argosctl` with `make cli` and test with `make test-cli`. On the Pi,
`./cli/build/argosctl status --json` collects services, sensor freshness, storage
and publishing state; `doctor` adds diagnostic evidence. Discover all commands
with `schema --json`. The Mac launcher in the parent workspace supports
`argosctl --host pi0805 status --json` over Tailscale SSH. See
[the CLI contract and installation guide](cli/README.md).

## Layout

| Path | Responsibility |
| --- | --- |
| `src/` | C GPS/UWB project, native tests, protobuf and dependencies |
| `jetstream/` | C GPS history publisher, immediate live publisher, OSRM matcher |
| `rear-radar/` | Existing BLE receiver and locked Python environment |
| `rear-radar-c/` | Native BLE receiver used by Rider 2 |
| `lora/` | Native C paired GPS exchange; legacy STM32 test stays disabled |
| `watchdog/` | Temporary per-minute sensor auto-recovery ([details](watchdog/README.md)) |
| `config/systemd/` | Canonical sensor service templates |
| `config/pi0805/` | Hardware-specific overrides and boot settings |
| `docs/` | Deployment, wiring and verification |
| `refactor-bin/`, `archived/` | Retained legacy code, excluded from deployment |

The C project moved from `gps-sensor-c/` to `src/`; C files remain under
`src/src/` for this first, directory-only step. Native executable names and
sensor logic are unchanged. The root Makefile selects the production targets;
the full checkout still retains the separate `gps-sensor-c` protobuf dry-run
and its libtailscale build for legacy work.

On pi0805, GPSD owns UART2 and the recorder owns the USB UWB adapter. Its GPS and
UWB recordings remain local in `src/gps.db`, ignored by Git, with a separate GPS
outbox under `~/.local/share/argos-jetstream/`. On pi2304, the direct stream owns
the UWB adapter and retains only its latest reading in RAM. Preserve existing
databases during code deployment. Radar state is available at
`http://127.0.0.1:8768/latest`; health is HTTP 503 when data is unavailable.

The old Python GPS logger, camera/video/vision code, dashboard archives, and
other legacy implementations are retained in the full checkout but are
not part of the sensor package. Only the GPSD launcher from `gps-logger/`
is packaged. Host deployment/orchestration remains outside this repository.

## Refactor boundaries

This pass removes generated sensor recordings from Git tracking, consolidates
service templates, and defines a tested package boundary. It does not delete
local recordings, change database schemas, or migrate pi0805’s retained Python
radar receiver. The paired [LoRa GPS service](lora/README.md) now uses C on both
Pis, with measured peer reports and application acknowledgments.
The legacy STM32 test is not automatically re-enabled.

Pre-merge backups remain under
`~/.local/share/argos-backups/consolidation-20261008/` on pi0805. Stop the
recorder and publisher before any path rollback; preserve their database and
outbox together.
