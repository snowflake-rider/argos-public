# GPSD support after consolidation

Both `gps-sensor-c` (protobuf dry run) and the optional `gps-recorder` (SQLite/JSON)
share `src/gpsd_reader.c` and the measurement type in `src/gps_data.h`. Build with the flags below.
For streaming: `xmake run gps-sensor-c --dry-run 7`.
The recorder retains its `fix` schema in `recorder_db.c`; the newer Argos
`sessions`/`gps_points` module remains unchanged in `db_writer.c`.
Do not run the Python logger while GPSD owns the USB port.

# Primary GPSD reader in C

Implementation: `src/gpsd_reader.c` and `src/gpsd_reader.h`, integrated into
`src/recorder.c`. Uses the official **C libgps API**. The runtime does not use Python.
GPSD is the only hardware acquisition backend for both executables. All legacy
serial/NMEA readers are retained under [`archived/`](archived/README.md) and
excluded from the build. The implementation follows the
[GPSD Client HOWTO](https://gpsd.io/client-howto.html) and
[libgps reference](https://gpsd.io/libgps.html): open, enable JSON streaming,
wait/read, inspect validity masks, disable streaming, and close.

On pi0805 this project is `/home/pi/argos-pi/src`.
The current UART wiring, clean-build checks, and versioned service overrides
are documented in [the single-Pi setup](../docs/PI0805-SENSORS.md).

## Build and run on pi0805

GPSD/libgps 3.25 (Debian 3.25-5+deb13u2) and libgps-dev are unpacked under
`/home/pi/.local/share/argos-gps/gpsd/runtime`. No sudo or system package changes
were required. The compiled executable carries an rpath to that libgps directory.

```sh
cd ~/argos-pi/src
xmake f -m release --gpsd_root=/home/pi/.local/share/argos-gps/gpsd/runtime
xmake build gps-recorder

# GPSD must own the receiver; stop other direct serial readers first.
systemctl --user start argos-gpsd.service
./build/linux/arm64/release/gps-recorder
```

The legacy daemon template uses the original u-blox USB path. pi0805 requires
the versioned `config/pi0805/argos-gpsd.service.d/90-sensors.conf` override:
read-only GPSD on `/dev/ttyAMA2`, 9600 baud, localhost port 2947.

For the installed optional recorder service, use:

```sh
systemctl --user start gps-sensor-gpsd.service
```

This starts the **C executable**, not the earlier Python prototype. Its working
directory is this C project, so its outputs are `gps.db` and `gps.json` here.
It conflicts with `gps-sensor.service` to prevent two USB readers. Do not also
start a manual direct-reader process. It restarts after each default 1200-sample
session, following the existing restart policy. Enabling it for boot uses a separate `systemctl --user enable` command.
The C SQLite format is unchanged; this does not feed the Python API's JSON-file
import directory.

There is no longer a direct-serial fallback. Reading the receiver without GPSD
means restoring the retired reader from [`archived/`](archived/README.md) or
from git history. For offline work use the simulator instead, which touches
neither GPSD nor the device:

```sh
./build/linux/arm64/release/gps-recorder --sim-file fixtures/ride-stop-outage.json \
  --db /tmp/sim-gps.db --json /tmp/sim-gps.json
```

GPSD/libgps is a required build dependency; there is no compile-time backend
switch or disabled-reader stub. The `gpsd_root` option selects a user-local
libgps installation when it is not installed system-wide.

## Options and behavior

```text
gps-recorder [--sim] [--sim-file PATH] [--gpsd-port PORT] [--gpsd-device PATH]
             [--count N] [--db PATH] [--json PATH] [--no-uwb]
```

Default: discover one active GNSS receiver through localhost GPSD, 1200 samples,
`gps.db`, `gps.json`. A satellite fix is not required for discovery. Multiple
receivers fail closed; select one with `--gpsd-device PATH`. `auto` restores
discovery. The same logic is used by the protobuf dry-run executable.

`find-modules` prints the inventory without opening serial ports or sending
radio commands. UWB USB identities are registered in `src/find_module.c` for
pi0805 (serial `5CDB259119`, peer `AA02`) and pi2304 (serial `5CDB259220`,
peer `AA01`). The recorder starts an independent UWB reader when its adapter
is present, recording to the `uwb_range` table in the same SQLite database.
Missing/ambiguous UWB devices do not stop GPS. LoRa discovery only reports its
configured UART; it never enables a LoRa service.

Use `--no-uwb` for isolated GPSD replay tests on a sensor-equipped Pi.
Simulation bypasses all hardware discovery and UWB recording.

- The adapter returns one sample per second while continuously draining reports.
  It retries daemon connections every two seconds and returns invalid samples
  during outages. A short wait without data is not a connection failure.
- No-fix reports clear position immediately. No fresh TPV for three seconds
  clears all measurement flags; SKY and unrelated devices cannot refresh a fix.
- `gps_open`/`gps_stream(WATCH_ENABLE | WATCH_JSON | WATCH_DEVICE)` subscribe to
  the selected device. `gps_waiting`/`gps_read` handle buffering and JSON decoding.
  The socket is nonblocking so a stalled partial packet cannot block sampling.
  Public update masks and measurement fields are cleared before each read;
  libgps retains ownership of its private receive buffer. Only complete packets
  with relevant update masks and the matching device update the measurement cache.
- Latitude/longitude are degrees, speed converts m/s to km/h, and altitude uses
  `altMSL` only. Optional measurements require both their update mask and valid,
  finite values. The existing contract treats date/time as invalid without a fix.
- `fix_quality` retains the storage schema's NMEA-compatible codes, mapped from
  TPV status. Unknown/non-equivalent statuses remain zero. Satellite count and
  HDOP come exclusively from SKY; their caches expire independently after three
  seconds. Missing satellite count remains zero and missing HDOP remains unknown.
  Raw GGA no longer overrides any field. Old recordings lacking GSA can therefore
  yield different satellite counts from the original direct parser.
- The GPS measurement layout, `fix` table, and JSON schema are unchanged.
  UWB ranges have their own table; they are not included in GPS JSON or JetStream.
  Normal shutdown disables the watch and closes the session. Disconnects clear
  all measurements before reconnecting. Decoded device-deactivation reports
  also clear the cache. libgps 3.25 does not decode the legacy numeric
  `activated: 0` form; those notifications rely on the three-second freshness
  timeout instead.
- SQLite commits each sample immediately at approximately 1 Hz, so history
  publishing and OSRM matching can see it before the next measurement. JSON
  retains its 60-sample snapshots and writes a partial snapshot on shutdown.
  SIGINT/SIGTERM stop recording without inserting committed points again;
  write errors return failure.

## Validation

Build and run the hardware-free checks:

```sh
xmake build find-modules test-find-module test-uwb-recorder test-uwb-sensor
xmake run test-find-module
xmake run test-uwb-recorder
xmake run test-uwb-sensor
xmake build gps-sensor-c gps-recorder test-gpsd test-db-writer test-gps-protobuf
xmake build test-recorder-streaming
xmake run test-recorder-streaming build/linux/arm64/release/gps-recorder
xmake run test-gpsd
xmake run test-db-writer
xmake run test-gps-protobuf
python3 tests/test_gpsd_reader.py
python3 tests/test_gpsd_stream.py
python3 tests/test_sim.py
PYTHONPATH=. python3 -m unittest discover -s tests -p test_simulator.py
build/nanopb-tools/venv/bin/python tests/test_protobuf_integration.py
python3 tests/replay_gpsd.py --output /tmp/argos-gpsd-replay
```

The native module/UWB tests cover discovery, source ambiguity, USB identity,
serial fragmentation, SQLite writes, and disconnect/reconnect without accessing
the real sensors. The unit checks cover libgps conversion and validity masks. Isolated TCP feeds
cover JSON-only WATCH, fragmented/coalesced packets, missing fields, SKY-only
staleness, device filtering/removal, reconnects, and graceful WATCH cancellation.
The replay test starts an isolated real gpsd on a separate port, feeds the saved
NMEA fixture, and checks 60 SQLite/JSON samples against the frozen original C
reference in `fixtures/`. It does not compile or run the archived reader.
All test recordings go to temporary or explicitly supplied output directories.

On 2026-10-09, the builds, five GPSD feed tests, six browser-simulator backend
checks, four offline simulator checks, database/protobuf tests, and protobuf
interoperability check passed. The real-gpsd replay wrote 60 SQLite rows and 60
JSON rows with SQLite integrity `ok`; 40 valid fixes matched the frozen reference
exactly in latitude, longitude, and MSL altitude (maximum speed difference
0.002 km/h). No-fix, silence, disconnect, and recovery checks passed.
Run artifacts: `/tmp/argos-gpsd-libgps-20261009-final/`.

Historical validation artifacts remain in `validation/replay-20261008-1/`.
Their exact raw-GGA diagnostic comparisons describe the earlier adapter.
Hardware reception and USB unplug/replug are not covered by these replay tests.
