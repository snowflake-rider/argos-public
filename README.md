# Argos Pi Sensors

## Current data flow

Both Pis send raw GPS, live GPS, matched GPS, UWB ranges, rear-radar snapshots and LoRa link snapshots to Mac JetStream with the native C `argos-sensor-stream` service. Nothing is recorded on the Pi; the SQLite recorder, forwarder and matcher code has been removed. Mac PostgreSQL retains GPS history. The OSRM engine and country graph run on the Mac. A Pi worker sends HTTP requests through the Mac tunnel, validates responses and publishes matched events. See [direct streaming and its RAM retry limits](jetstream/README.md).


The first deployment profile contains **GPS, UWB, rear radar, LoRa, and GPS
publishing**. LoRa is required, not an optional package component.
Start with [deployment](docs/SENSORS-DEPLOY.md) and
[pi0805 wiring and verification](docs/PI0805-SENSORS.md).
Remote connectivity uses [Tailscale only](docs/TAILSCALE.md). GPS publishing
reaches the Mac broker through a loopback SSH tunnel over the tailnet.
NATS JetStream is the only supported messaging backend. GPS batches and camera
recording events use JetStream; the separate camera adapter stores video files.
Both Pis use [Mac-hosted South Korea bicycle routing and gap matching](docs/OSRM.md).
The matching client is a thread of the stream on each Pi; OSRM computation and the country graph run once on the Mac.
New GPSD readings publish immediately on a dedicated live JetStream subject.
Both clients consume current GPS readings in RAM and publish Mac OSRM-inferred
bicycle geometry without changing raw fixes.
The map is deployed separately from the source package.

## Build, test, package

On an ARM64 Pi with the documented dependencies:

```sh
export PATH="$HOME/.local/bin:$PATH"
make sensors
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
| `jetstream/` | C sensor stream to JetStream, with its OSRM matching client |
| `rear-radar-c/` | Native BLE rear-radar receiver used by both Pis |
| `lora/` | Native C paired GPS exchange |
| `watchdog/` | Temporary per-minute sensor auto-recovery ([details](watchdog/README.md)) |
| `config/systemd/` | Canonical sensor service templates |
| `config/pi0805/` | Hardware-specific overrides and boot settings |
| `docs/` | Deployment, wiring and verification |

The C project moved from `gps-sensor-c/` to `src/`; C files remain under
`src/src/` for this first, directory-only step. Native executable names and
sensor logic are unchanged. The root Makefile selects the production targets;
the full checkout still retains the separate `gps-sensor-c` protobuf dry-run
and its libtailscale build for legacy work.

GPSD owns the GPS UART and the stream owns the USB UWB adapter, retaining only
its latest reading in RAM. Database files left by the removed recorder
(`src/gps.db`, `~/.local/share/argos-jetstream/`, `~/.local/share/argos-gps-matcher/`)
are old data; delete them only with the owner's go-ahead. Radar state is available at
`http://127.0.0.1:8768/latest`; health is HTTP 503 when data is unavailable.

Camera, video and vision code is retained in the full checkout but is not
part of the sensor package. The old Python GPS logger, dashboard archives and
STM32 LoRa field-test tools have been removed; `gps-logger/` keeps only the
packaged GPSD launcher and local recordings. Host deployment/orchestration remains outside this repository.

## Refactor boundaries

This pass removes generated sensor recordings from Git tracking, consolidates
service templates, and defines a tested package boundary. It does not delete
local recordings or change database schemas. Both Pis run the native C radar
receiver in `rear-radar-c/`. The paired [LoRa GPS service](lora/README.md) now uses C on both
Pis, with measured peer reports and application acknowledgments.

Pre-merge backups remain under
`~/.local/share/argos-backups/consolidation-20261008/` on pi0805. The SQLite
recorder, forwarder and matcher sources were last present at commit `ae756f6`.
