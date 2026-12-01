# GPSD reader in C

[한국어](README-GPSD.md) · **English**

Implementation: `gpsd_reader.c` and `gpsd_reader.h`, using the official
**C libgps API**. The runtime does not use Python. The sensor stream
(`sensor_stream.c`) is its only user in production; the measurement type is in
`gps_data.h`. The earlier direct serial/NMEA readers were removed and remain
in Git history (last present at commit `2a47ddc`). The implementation follows the
[GPSD Client HOWTO](https://gpsd.io/client-howto.html) and
[libgps reference](https://gpsd.io/libgps.html): open, enable JSON streaming,
wait/read, inspect validity masks, disable streaming, and close.

The SQLite/JSON file recorder (`gps-recorder`, `gps-sensor-gpsd.service`) that
also used this reader has been removed; it was last present at commit `ae756f6`.

On pi0805 this project is `/home/pi/argos-pi/src`.
The current UART wiring, clean-build checks, and versioned service overrides
are documented in [the single-Pi setup](../docs/PI0805-SENSORS.en.md).

## Build on pi0805

GPSD/libgps 3.25 (Debian 3.25-5+deb13u2) and libgps-dev are unpacked under
`/home/pi/.local/share/argos-gps/gpsd/runtime`. No sudo or system package changes
were required. The compiled executables carry an rpath to that libgps directory.
GPSD must own the receiver (`argos-gpsd.service`); the stream connects to it on
localhost port 2947 and selects the device named by `GPSD_DEVICE`.

The daemon launcher `gps-logger/run-gpsd` uses the original u-blox USB path.
pi0805 requires the versioned
`config/pi0805/argos-gpsd.service.d/90-sensors.conf` override: read-only GPSD
on `/dev/ttyAMA2`, 9600 baud, localhost port 2947.
The Pi 5 replacement pi2305 uses the same GPSD UART override; its Rider 2
identity, UWB adapter and radar binding remain separate from pi0805.

There is no direct-serial fallback and no compile-time backend switch:
GPSD/libgps is a required build dependency. `GPSD_ROOT` (for `make`) selects a user-local libgps installation when it is not
installed system-wide.

## Behavior

`find-modules` prints the inventory without opening serial ports or sending
radio commands. UWB USB identities are registered in `find_module.c` for
pi0805 (serial `5CDB259119`, peer `AA02`) and pi2305 (serial `5CDB259220`,
peer `AA01`). The retained pi2304 profile describes the previous Rider 2 Pi 4
with that same USB adapter. Missing/ambiguous UWB devices do not stop GPS. LoRa discovery
only reports its configured UART; it never enables a LoRa service.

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
make build/test-find-module build/test-gpsd build/test-uwb-sensor build/test-gps-protobuf
./build/test-find-module && ./build/test-gpsd
./build/test-uwb-sensor && ./build/test-gps-protobuf
```

The native module/UWB tests cover discovery, source ambiguity, USB identity and
serial fragmentation without accessing the real sensors. The unit checks cover
libgps conversion and validity masks. Hardware reception and USB unplug/replug
are not covered.
