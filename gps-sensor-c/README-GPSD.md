# GPSD support after consolidation

Both `gps-sensor-c` (protobuf dry run) and the optional `gps-recorder` (SQLite/JSON)
share `gpsd_reader.c` and the direct NMEA parser. Build with the flags below.
For streaming: `xmake run gps-sensor-c --dry-run 7 --backend gpsd`.
The recorder retains its `fix` schema in `recorder_db.c`; the newer Argos
`sessions`/`gps_points` module remains unchanged in `db_writer.c`.
Do not run a direct NMEA reader while the Python logger or GPSD owns the USB port.

# Primary GPSD reader in C

Implementation: `src/gpsd_reader.c` and `src/gpsd_reader.h`, integrated into
`src/recorder.c`. Uses the official **C libgps API**. The runtime does not use Python.
The streaming application defaults to GPSD. `src/gps_reader.c` remains available
with `--backend nmea`; its GGA decoder is shared for exact quality, satellite count
and HDOP diagnostics. Original copies of `gps_reader.c` and `gps_reader.h` are
preserved in `backup/`. The optional recorder also defaults to GPSD.

On pi0805 this project is `/home/pi/argos-pi/gps-sensor-c`.

## Build and run on pi0805

GPSD/libgps 3.25 (Debian 3.25-5+deb13u2) and libgps-dev are unpacked under
`/home/pi/.local/share/argos-gps/gpsd/runtime`. No sudo or system package changes
were required. The compiled executable carries an rpath to that libgps directory.

```sh
cd ~/argos-pi/gps-sensor-c
xmake f -m release --gpsd_root=/home/pi/.local/share/argos-gps/gpsd/runtime
xmake build gps-recorder

# GPSD must own the receiver; stop other direct serial readers first.
systemctl --user start argos-gpsd.service
./build/linux/arm64/release/gps-recorder --backend gpsd
```

The daemon unit uses the original stable u-blox USB path, localhost port 2947,
and read-only mode (`gpsd -b`). It waits for the USB path if it is absent.

For the installed optional recorder service, use:

```sh
systemctl --user start gps-sensor-gpsd.service
```

This starts the **C executable**, not the earlier Python prototype. Its working
directory is this C project, so its outputs are `gps.db` and `gps.json` here.
It conflicts with `gps-sensor.service` to prevent two USB readers. Do not also
start a manual direct-reader process. It restarts after each default 1200-sample
session, following the existing restart policy. It remains disabled/stopped after
testing; enabling it for boot is a separate `systemctl --user enable` command.
The C SQLite format is unchanged; this does not feed the Python API's JSON-file
import directory.

Select the legacy direct NMEA reader explicitly with `--backend nmea`. First stop the GPSD
recorder and daemon so the device is free:

```sh
systemctl --user stop gps-sensor-gpsd.service argos-gpsd.service
./build/linux/arm64/release/gps-recorder --backend nmea
```

GPSD/libgps is a required build dependency; there is no compile-time backend
switch or disabled-reader stub. The explicit `--backend nmea` option remains
for legacy replay and simulation. The `gpsd_root` option selects a user-local
libgps installation when it is not installed system-wide.

## Options and behavior

```text
gps-recorder [--backend nmea|gpsd] [--gpsd-port PORT] [--gpsd-device PATH]
             [--count N] [--db PATH] [--json PATH]
```

Default: GPSD, 1200 samples, `gps.db`, `gps.json`. GPSD connections are
localhost-only. The source filter defaults to the existing u-blox USB path.
The alternate source and port options allow isolated replay testing.

- GPSD emits one sample per second. It retries daemon connections every two
  seconds, recording invalid samples during outages instead of ending the session.
- No-fix reports clear the position immediately; no fresh TPV for three seconds
  clears all measurement flags. SKY messages cannot refresh a stale position.
- The adapter uses `gps_open`/`gps_stream`, then frames socket lines and calls
  `gps_unpack` separately for each complete JSON report. This avoids inheriting
  omitted fields from libgps's accumulated state. Split lines and multiple lines
  per read are supported; overlong lines are discarded with cached data cleared.
- Latitude/longitude are degrees, speed converts m/s to km/h, and altitude uses
  `altMSL` only. All numeric inputs are checked for finite values and valid ranges.
- GPSD status is explicitly mapped to the NMEA quality enum. Fresh matching GGA
  diagnostics take precedence, preserving receiver quality/satellites/HDOP.
  Unknown or non-equivalent quality statuses remain zero.
- Existing `gps_data_point`, SQLite schema and JSON schema are unchanged. Raw
  NMEA is used for diagnostics, not added to the C storage contract.
- SQLite keeps 60-sample batching. JSON now writes on full batches as well as
  partial final batches (the old code omitted the exact-multiple-of-60 snapshot).
  SIGINT/SIGTERM flush the pending batch; write errors return failure.

## Validation, 2026-10-08

Replay-only, as requested. No hardware reception or USB unplug/replug test.

- Built on ARM64 pi0805 with xmake and libgps.
- C unit tests exercise actual libgps decoding, units, MSL altitude, fractional
  UTC seconds, eight quality mappings, 2D/3D/no-fix, zero/nonfinite/missing fields,
  GGA diagnostics and checksum validation.
- Strict `-Wall -Wextra -Werror` checks. The current build requires libgps.
- Real GPSD consumed archived NMEA and the compiled C application wrote **60
  SQLite rows and 60 JSON rows**. SQLite integrity check returned `ok`.
- **40 valid fixes** compared against the original **C** direct parser: saved
  latitude, longitude and altitude match exactly; maximum speed difference
  **0.002 km/h** from GPSD precision. Satellite counts and quality match.
- No-fix, silence/staleness, daemon shutdown and recovery all passed.
- Existing data and running API services were left untouched.

Artifacts: `validation/replay-20261008-1/` contains the input archive, original
C parser output, phase timing, daemon/application logs, `gps.db`, `gps.json`,
and `summary.json`. `tests/replay_gpsd.py` is test orchestration only; all GPS
parsing/adaptation and recording under test run in C.

Source files before this change are backed up at
`/home/pi/argos-pi/gps-logger/backups/c-pre-gpsd-20261008/`.
