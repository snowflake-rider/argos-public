# GPS protobuf streaming

## Jamsil simulator and monitoring app

Run `./simulate` and open **http://127.0.0.1:9977**. Scenario 1 replays the bicycle
route G494+FJ → G3CX+WP → G494+FJ at 1 Hz through the real NMEA reader.
The `gps_sim(lat, lon)` input table lives in `simulator/runtime/gps_sim.db`.
The dashboard monitors CPU, RAM, buffers, OS cache, disk-write speed and SQLite
write evidence. Application SQLite recording stays disabled.
See [simulator/README.md](simulator/README.md) for metric definitions and controls.

## Streaming application

Reads GPS measurements through localhost GPSD for the configured u-blox USB receiver and encodes each
reading as an `argos.GpsBatch` for a streaming send callback. The server endpoint
and transport are still undecided. The application currently supports an explicit
dry run that exercises capture and encoding without transmitting data.

The application writes no SQLite database, JSON snapshot, or protobuf snapshot.
The earlier database and JSON modules remain available in source but are excluded
from the application build. Existing data files are left untouched.

## Build and dry run

Requires Linux, a C compiler, Xmake, and libgps (GPSD 3.25 / API 14). Nanopb 0.4.9.2 and generated protobuf C
files are included. The default streaming target requires neither SQLite nor Python/protoc.
GPSD setup and optional recording targets are described in [README-GPSD.md](README-GPSD.md).

On this Pi, configure the existing user-local libgps installation first:

```sh
xmake f -m release --gpsd_root=/home/pi/.local/share/argos-gps/gpsd/runtime
xmake
xmake run gps-sensor-c --dry-run 7
```

The user ID defaults to `0` if omitted. Each reading is encoded immediately and
reported on stderr as **not transmitted**. Press Ctrl+C to stop. GPSD is the default
backend, connecting to localhost port 2947. Use `--gpsd-port` and `--gpsd-device`
to select another local daemon port or source. GPSD must own the receiver; stop
other direct serial readers before starting it (see [README-GPSD.md](README-GPSD.md)).
During GPSD outages, samples are marked invalid and the adapter retries.
Running without `--dry-run` reports that the server transport is not configured.

Select `--backend nmea` explicitly for the original direct reader; the simulator
does this automatically. Direct-reader errors and timeouts return a nonzero exit
status. Its receiver path and baud rate are configured in `src/gps_reader.c`.
The original reader and header are preserved in `backup/`; active copies remain
for the NMEA fallback and shared GGA diagnostics.

## Connecting a server later

`src/gps_stream.h` exposes:

- `init_gps_stream()` creates a UUID v4 session in memory and registers a sender
  callback plus its context.
- `send_gps_stream()` encodes 1–60 points and passes the bytes to that callback.
  The application dispatches one reading at a time.
- The callback receives one **unframed** protobuf message and its byte length.
  Its buffer is valid only during the callback; asynchronous transports must copy
  it. Return `0` after accepting the complete message or `-1` on failure.

Once the server contract is chosen, replace the dry-run callback with its transport
adapter. That adapter owns framing, authentication, delivery acknowledgments,
retries, and reconnect behavior. No wire framing or network protocol has been
selected. The GPSD backend opens only a local GPSD connection.

## Calling OSRM from C

`src/osrm_client.h` and `src/osrm_client.c` provide `osrm_request_route()` for
initial routing and rerouting from a current GPS fix to a destination. The
`osrm-client` static library is a dependency of the application target. OSRM is
still managed by `argos-osrm.service`; this client does not start the daemon.

The client calls the existing localhost bicycle engine on port 5000 using the
installed `curl` executable (7.76 or newer). It passes arguments directly without
a shell, ignores curl configuration and proxy settings, and uses a ten-second
timeout by default. No libcurl development package is required.

Given a fresh `gps_data_point fix` from the initialized GPSD reader:

```c
#include "osrm_client.h"

// Caller-owned storage; reserve space for the full route and turn instructions.
static char route_json[1024 * 1024];
size_t route_size;
osrm_status status = osrm_request_route(
    &fix, 37.515, 127.105, NULL,
    route_json, sizeof route_json, &route_size);
```

The result is OSRM JSON with full GeoJSON geometry, distance, duration, and turn
steps. `OSRM_OK` reports HTTP success; check JSON `code == "Ok"` and `routes`
before accepting a route. HTTP error bodies are retained for errors such as
`NoRoute` and `NoSegment`; other failures clear the output. Keep the previously
accepted route separately until a replacement succeeds.

Call this blocking function from a routing worker on a route request or confirmed
departure, using the latest fresh fix and unchanged destination. Off-route
detection, cooldowns, and sending the result to the iPhone are caller responsibilities;
the GPS capture loop does not call this function automatically.

```sh
xmake build test-osrm-client
python3 tests/test_osrm_client.py
```

The test uses an isolated HTTP fixture. API reference:
[OSRM Route service](https://project-osrm.org/docs/v5.24.0/api/#route-service).

## Protobuf schema

`proto/gps.proto` defines `argos.GpsBatch` (schema version 1). Each batch carries
its session UUID, user ID, and GPS points. `proto/gps.options` limits nanopb to a
36-character session ID and 60 points using static allocation.

Invalid position, altitude, speed, course, and GPS time are absent optional fields.
Valid zero values remain present; HDOP of zero is omitted. GPS UTC fields preserve
fractional seconds without substituting system time for a missing GPS timestamp.

`encode_gps_protobuf()` writes to caller-owned memory; `decode_gps_protobuf()`
validates a message and returns a generated batch struct. The encoder rejects
nonfinite/out-of-range valid fields. The decoder accepts unknown fields but rejects
unsupported schema versions. Add compatible optional fields with new field numbers;
never reuse existing numbers.

## Tests

```sh
xmake build test-gps-protobuf
xmake run test-gps-protobuf
```

For simulated capture, verification that application runs create or change no data
files, and decoding the stream callback's bytes with Google's Python protobuf:

```sh
sh tools/generate-protobuf.sh
build/nanopb-tools/venv/bin/python tests/test_protobuf_integration.py
```

The retained SQLite module can be tested separately with `xmake build test-db-writer`
and `xmake run test-db-writer`; only that optional target requires SQLite.

## Regenerate the schema

After editing `proto/gps.proto` or `proto/gps.options`, run:

```sh
sh tools/generate-protobuf.sh
```

This development step requires Git, Python with venv/pip, and network access. It
uses the pinned nanopb generator in ignored `build/` storage and regenerates
`src/generated/gps.pb.c` and `.h`. Include both files with schema changes.

Nanopb source/license: [upstream](https://github.com/nanopb/nanopb),
[vendored runtime](third_party/nanopb/README.md).

## Consolidated project (2026-10-08)

`~/argos-pi` is the canonical Pi project. The active Python field logger and its
archives are in `../gps-logger/`; service names stay unchanged. The old
`~/gps-sensor` directory has been retired. GPSD is required at compile time and is the default reader for both C applications:

```sh
xmake f -m release --gpsd_root=/home/pi/.local/share/argos-gps/gpsd/runtime
xmake
xmake build gps-recorder test-gpsd nmea-reference
xmake run test-gpsd
```

`gps-sensor-c --dry-run 7 --backend gpsd` encodes protobuf without writing files.
`gps-recorder --backend gpsd --count 60 --db /tmp/gps.db --json /tmp/gps.json`
is the explicitly selected file recorder. Stop the direct Python logger before
starting the GPSD daemon. The optional recorder does not feed the JSON archive API.

GPSD replay: `python3 tests/replay_gpsd.py --output /tmp/argos-gpsd-replay`.

## Embedded Tailscale library

The upstream library is vendored at third_party/libtailscale, pinned to commit
59d4bb82744915815178e0f0776d60026a397ee7. Rebuild its ARM64 static archive with
sh tools/build-libtailscale.sh (Go required). The Xmake application target has
the include/link settings. xmake run test-libtailscale checks the C ABI without
starting a network connection. See third_party/libtailscale/ARGOS.md.

Additional GPSD streaming check: python3 tests/test_gpsd_stream.py.
