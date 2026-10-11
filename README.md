# Argos on pi0805

This is the canonical project directory. The separate ~/gps-sensor tree was
merged here on 2026-10-08.

For the current single-Pi GPS/UWB/radar build, wiring, and service configuration,
start with [docs/PI0805-SENSORS.md](docs/PI0805-SENSORS.md).
LoRa's STM32 field-test service is intentionally disabled.

- src/: C GPS application, GPSD reader (the only acquisition backend), protobuf,
  simulator, optional file recorder, and vendored nanopb/libtailscale.
- refactor-bin/: retained legacy implementations, including the Python UWB tool.
- gps-logger/: existing Python field logger, its GPSD prototype, replay tools,
  service templates, and preserved data/ recordings.
- dashboard-lvgl-pi-1/ and dashboard-osrm-pi-1/: existing dashboards.

The current `gps-sensor-gpsd.service` runs the C GPS/UWB recorder and writes
`src/gps.db`. GPSD owns UART2; the recorder owns the registered USB UWB
adapter. The older `gps-sensor.service` and its Python file-import path remain
legacy components and should not run alongside this recorder.

See src/README.md and README-GPSD.md for C operation.
The `gps-sensor-c` executable remains an explicit protobuf dry run.
The project root is now `src/`; C files remain under `src/src/` for this
directory-only refactor. Executable names and sensor behavior are unchanged.
The separate [JetStream publisher](jetstream/README.md) forwards committed GPS
rows from SQLite; UWB remains local. libtailscale is retained for legacy work.

## Checks

    systemctl --user status argos-gpsd.service gps-sensor-gpsd.service argos-rear-radar.service
    cd ~/argos-pi/src
    xmake build gps-recorder find-modules test-find-module test-uwb-recorder test-gpsd test-gps-protobuf
    xmake run find-modules
    xmake run test-find-module
    xmake run test-uwb-recorder
    xmake run test-gpsd
    xmake run test-gps-protobuf

## Recovery

Pre-merge source, service units, and recordings are archived under:
~/.local/share/argos-backups/consolidation-20261008/

Do not restore the old folder while the new services are recording. Stop the
logger/API first and deliberately restore the paths if rollback is required.

## Rear radar

`rear-radar/` integrates the LD2451 → ESP32-C3 → BLE → Pi sensor path.
The `argos-rear-radar.service` user service automatically reconnects to
the registered `pi0805_radar` address in `config/device-links.json`.
Read the latest sensor state at `http://127.0.0.1:8768/latest`;
`/health` returns HTTP 503 when radar data is unavailable or stale.
See [rear-radar/README.md](rear-radar/README.md) for setup, firmware, protocol,
and the Argos JSON consumer contract.
