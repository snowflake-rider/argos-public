# GPSD reader in C

Implementation: `src/gpsd_reader.c` and `src/gpsd_reader.h`, using the official
**C libgps API**. The runtime does not use Python. The production sensor stream
(`../jetstream/src/sensor_stream.c`) and the `gps-sensor-c` protobuf dry run
share this reader and the measurement type in `src/gps_data.h`. All legacy
serial/NMEA readers are retained under [`archived/`](archived/README.md) and
excluded from the build. The implementation follows the
[GPSD Client HOWTO](https://gpsd.io/client-howto.html) and
[libgps reference](https://gpsd.io/libgps.html): open, enable JSON streaming,
wait/read, inspect validity masks, disable streaming, and close.

The SQLite/JSON file recorder (`gps-recorder`, `gps-sensor-gpsd.service`) that
also used this reader has been removed; it was last present at commit `ae756f6`.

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
xmake build gps-sensor-c

# GPSD must own the receiver; stop other direct serial readers first.
systemctl --user start argos-gpsd.service
xmake run gps-sensor-c --dry-run 7
```

The legacy daemon template uses the original u-blox USB path. pi0805 requires
the versioned `config/pi0805/argos-gpsd.service.d/90-sensors.conf` override:
read-only GPSD on `/dev/ttyAMA2`, 9600 baud, localhost port 2947.

There is no direct-serial fallback. Reading the receiver without GPSD
means restoring the retired reader from [`archived/`](archived/README.md) or
from git history. For offline work use the simulator instead, which touches
neither GPSD nor the device:

```sh
xmake run gps-sensor-c --dry-run 7 --sim-file fixtures/ride-stop-outage.json
```

GPSD/libgps is a required build dependency; there is no compile-time backend
switch or disabled-reader stub. The `gpsd_root` option selects a user-local
libgps installation when it is not installed system-wide.

## Options and behavior

```text
gps-sensor-c --dry-run [USER_ID] [--sim] [--sim-file PATH] [--gpsd-port PORT] [--gpsd-device PATH]
```

Default: discover one active GNSS receiver through localhost GPSD. A satellite
fix is not required for discovery. Multiple receivers fail closed; select one
with `--gpsd-device PATH`. `auto` restores discovery.

`find-modules` prints the inventory without opening serial ports or sending
radio commands. UWB USB identities are registered in `src/find_module.c` for
pi0805 (serial `5CDB259119`, peer `AA02`) and pi2304 (serial `5CDB259220`,
peer `AA01`). Missing/ambiguous UWB devices do not stop GPS. LoRa discovery
only reports its configured UART; it never enables a LoRa service.
Simulation bypasses all hardware discovery.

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
- `fix_quality` retains NMEA-compatible codes, mapped from
  TPV status. Unknown/non-equivalent statuses remain zero. Satellite count and
  HDOP come exclusively from SKY; their caches expire independently after three
  seconds. Missing satellite count remains zero and missing HDOP remains unknown.
  Raw GGA no longer overrides any field. Old recordings lacking GSA can therefore
  yield different satellite counts from the original direct parser.
- Normal shutdown disables the watch and closes the session. Disconnects clear
  all measurements before reconnecting. Decoded device-deactivation reports
  also clear the cache. libgps 3.25 does not decode the legacy numeric
  `activated: 0` form; those notifications rely on the three-second freshness
  timeout instead.
## Validation

Build and run the hardware-free checks:

```sh
xmake build find-modules test-find-module test-uwb-sensor
xmake run test-find-module
xmake run test-uwb-sensor
xmake build gps-sensor-c test-gpsd test-gps-protobuf
xmake run test-gpsd
xmake run test-gps-protobuf
python3 tests/test_gpsd_stream.py
python3 tests/test_sim.py
PYTHONPATH=. python3 -m unittest discover -s tests -p test_simulator.py
build/nanopb-tools/venv/bin/python tests/test_protobuf_integration.py
```

The native module/UWB tests cover discovery, source ambiguity, USB identity and
serial fragmentation without accessing the real sensors. The unit checks cover
libgps conversion and validity masks. The isolated TCP feed covers the default
GPSD-to-protobuf path. Hardware reception and USB unplug/replug are not covered.
