# Argos Pi Sensors

## Current data flow

Both Pis send raw GPS to Mac JetStream with the native C `argos-sensor-stream` service. UWB ranges, rear-radar frames and the LoRa link state go only to the rider's phone. Nothing is recorded on the Pi; the SQLite recorder, forwarder and matcher code has been removed. Mac PostgreSQL retains GPS history. The Pis only send; since 2026-10-12 the Mac matches the stored raw GPS to the bicycle network itself (`mac-server/ingest`), so no Pi talks to OSRM. See [direct streaming and its RAM retry limits](docs/STREAM.md).

New to the code? Read [ARCHITECTURE.md](ARCHITECTURE.md) first: the threads,
the data flow and a file-by-file map of `src/`.

The first deployment profile contains **GPS, UWB, rear radar, LoRa, and GPS
publishing**. LoRa is required, not an optional package component.
Start with [deployment](docs/SENSORS-DEPLOY.md) and
[pi0805 wiring and verification](docs/PI0805-SENSORS.md).
Remote connectivity uses [Tailscale only](docs/TAILSCALE.md). GPS publishing
reaches the Mac broker through a loopback SSH tunnel over the tailnet.
NATS JetStream is the only supported messaging backend. GPS batches and camera
recording events use JetStream; the separate camera adapter stores video files.
Bicycle map matching runs on the Mac from the raw GPS it stores; no Pi code
talks to OSRM.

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
or dashboards. It is not a Pi OS image;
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
| `src/` | All sensor C sources and one `Makefile`: the stream (`sensor_stream.c`, GPS, UWB, `lora_*`, `radar_*`), `find-modules`, `uwb-sensor` and the tests. See [src/README.md](src/README.md) |
| `src/tests/`, `src/fixtures/` | Native sensor tests and the one test fixture |
| `cli/` | `argosctl`, read-only inspection ([details](cli/README.md)) |
| `gps-logger/run-gpsd` | Launcher used by `argos-gpsd.service` |
| `watchdog/` | Temporary per-minute sensor auto-recovery ([details](watchdog/README.md)) |
| `config/systemd/` | Canonical sensor service templates |
| `config/pi0805/` | Hardware-specific overrides and boot settings |
| `docs/` | Deployment, wiring and verification; `docs/history/` holds dated notes that are no longer instructions |

Every C source and header sits directly in `src/`. The root Makefile drives
both build files. The earlier standalone protobuf dry-run program, its
simulator, the Pi-side OSRM client and the vendored Tailscale library were
removed on 2026-10-12; the last commit containing them is `2a47ddc`.

GPSD owns the GPS UART and the stream owns the USB UWB adapter, retaining only
its latest reading in RAM. Database files left by the removed recorder
(`src/gps.db`, `~/.local/share/argos-jetstream/`, `~/.local/share/argos-gps-matcher/`)
are old data; delete them only with the owner's go-ahead.

One process, `argos-sensor-stream` (`argos-jetstream.service`), runs every
sensor on its own thread: GPS from GPSD, UWB, the LoRa radio and the optional
BLE rear radar. They share their latest readings in memory, and the stream
writes one status snapshot, `/run/user/<uid>/argos-stream/status.json`. It is
fail-fast: UWB and LoRa must answer at start. Later, a LoRa module reset exits
the process so systemd restarts it; a UWB read error only reopens the port, and
the process exits if the UWB port stays gone for 30 seconds. The radar is optional (`RADAR_ADDRESS`) and
reconnects on its own. The phone's own GPS remains the primary position
source; the Pi's sensors add to it.

Camera, video and vision code is retained in the full checkout but is not
part of the sensor package. The old Python GPS logger, dashboard archives and
STM32 LoRa field-test tools have been removed; `gps-logger/` keeps only the
packaged GPSD launcher and local recordings. Host deployment/orchestration remains outside this repository.

## Refactor boundaries

This pass removes generated sensor recordings from Git tracking, consolidates
service templates, and defines a tested package boundary. It does not delete
local recordings or change database schemas. Both Pis run the native C radar
receiver ([details](docs/REAR-RADAR.md)). The paired [LoRa GPS exchange](docs/LORA.md) uses C on both
Pis, with measured peer reports and application acknowledgments.

Pre-merge backups remain under
`~/.local/share/argos-backups/consolidation-20261008/` on pi0805. The SQLite
recorder, forwarder and matcher sources were last present at commit `ae756f6`.

## Open items

Carried over from the 2026-10-12 handoff
([archived copy](docs/history/HANDOFF-2026-10-12.md)); none has been rechecked
on the devices since.

- Stored coordinates and Mac-side matching are unverified with a real fix:
  both Pis have only reported `no_fix` indoors.
- Old data on pi0805 (`src/gps.db`,
  `~/.local/share/argos-jetstream/outbox.sqlite3`,
  `~/.local/share/argos-gps-matcher/`) and the disabled `gps-sensor-gpsd`,
  `argos-gps-live` and `argos-gps-matcher` units with their old binaries are
  still there. Delete them only with the owner's go-ahead.
- Left on purpose: `gps-logger/data` (old recordings).
- `video-relay/` and `vision-telemetry/` were removed from this repository on
  2026-10-12 as unused; the source is in Git history. The same day
  `argos-vision-receiver` (pi0805) and `mediamtx` (both Pis) were stopped and
  uninstalled from the devices; the receiver's counts database was not kept.
- pi2304 has no USB power recovery (a Pi 4 needs `uhubctl`), so the watchdog
  there only restarts services.
- The token from the deleted `iphone-stream-ai/private.json` is still in Git
  history.
- pi2304's radar reported `disconnected` (probably powered off; not
  investigated).
- pi0805 has no RTC: timestamps right after boot are wrong until time sync.
