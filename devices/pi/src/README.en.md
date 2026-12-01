# Sensor sources

[한국어](README.md) · **English**

All C sources for the Pi's sensors. For the design and a file-by-file map read
[../ARCHITECTURE.md](../ARCHITECTURE.en.md); for operation read
[../docs/STREAM.md](../docs/STREAM.en.md).

## What is built here

| Binary | Built by | Purpose |
| --- | --- | --- |
| `build/argos-sensor-stream` | `make` | The live service: GPS to JetStream; GPS, UWB, rear radar and LoRa to the rider's phone |
| `build/find-modules` | `make` | Read-only inventory of the GPS, UWB and LoRa ports (`--profile pi0805\|pi2304\|pi2305`) |
| `build/uwb-sensor` | `make` | Standalone UWB reader for bench work ([docs/UWB.md](../docs/UWB.en.md)) |

One `Makefile` builds all of it. The root `../Makefile` adds `argosctl` and the
watchdog.

## Build and test on a Pi

Requires Linux on ARM64, a C compiler, make, libgps (GPSD 3.25, API 14),
GLib (`gio-2.0`) and the nats.c static library; see
[../docs/SENSORS-DEPLOY.md](../docs/SENSORS-DEPLOY.en.md) for where each one is
installed. From the repository root:

```sh
export PATH="$HOME/.local/bin:$PATH"
make sensors        # find-modules, uwb-sensor, the stream, argosctl, the watchdog
make test-sensors   # every test below
```

Or only this directory:

```sh
make                # the stream, find-modules and uwb-sensor
make test           # every test in the table below
make test-host      # only the tests that need no Pi library; also runs on the Mac
```

| Test | Covers | Needs |
| --- | --- | --- |
| `tests/test_sensor_stream.c` | The stream itself, compiled in as one unit: queue overflow, phone datagrams and the status snapshot, with a fake REYAX module and UWB on pseudo-terminals | libgps, nats.c, GLib |
| `tests/test_lora_protocol.c`, `tests/test_radar_protocol.c` | Pure packet and frame decoders | C compiler only |
| `tests/test_gps_protobuf.c` | Protobuf encode, decode and validation | C compiler only |
| `tests/test_uwb_sensor.c` | UWB line parsing and serial fragmentation | C compiler only |
| `tests/test_find_module.c`, `tests/test_gpsd.c` | Module discovery; libgps report conversion and validity masks | libgps |
| `tests/test_direct_pipeline.c` | End to end against a disposable broker; never the Mac broker ([STREAM.md](../docs/STREAM.en.md)) | nats.c and a throwaway NATS server |

No test opens a real sensor port. Hardware reception and USB unplug or replug
are checked by hand ([PI0805-CHECKLIST.md](../docs/PI0805-CHECKLIST.en.md)).

## GPS reader

`gpsd_reader.c` is the only GPS acquisition code: a libgps client of the local
GPSD daemon. Its behaviour (one sample per second, three-second expiry,
reconnects) is described in [README-GPSD.md](README-GPSD.en.md). The shared
measurement type is `gps_data_point` in `gps_data.h`.

## Protobuf schema

`proto/gps.proto` defines `argos.GpsBatch` (schema version 1): a session ID, a
user ID and GPS points. `proto/gps.options` limits nanopb to a 36-character
session ID and 60 points using static allocation. The stream sends one point
per message.

Invalid position, altitude, speed, course and GPS time are absent optional
fields. Valid zero values remain present; an HDOP of zero is omitted. GPS UTC
fields keep fractional seconds, and system time is never substituted for a
missing GPS timestamp.

`encode_gps_protobuf()` writes to caller-owned memory and rejects non-finite or
out-of-range values. `decode_gps_protobuf()` validates a message, accepts
unknown fields and rejects unsupported schema versions. Add compatible optional
fields with new field numbers; never reuse a number.

After editing `proto/gps.proto` or `proto/gps.options`, regenerate and commit
`generated/gps.pb.c` and `.h`:

```sh
sh tools/generate-protobuf.sh
```

This development step needs Git, Python with venv and pip, and network access;
it keeps the pinned nanopb generator in ignored `build/` storage. Ordinary
builds use the checked-in files and need no Python. Nanopb:
[upstream](https://github.com/nanopb/nanopb),
[vendored runtime](third_party/nanopb/README.md).
