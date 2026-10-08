# Jamsil GPS simulator and monitor

Run `./simulate` from the project root, then open **http://127.0.0.1:9977**.
The simulator and its browser monitor run locally on the Pi. Click **Start ride**;
**Stop** ends the sensor app cleanly. **Download report** exports the observed
metrics as JSON. The app's upstream server transport remains undecided.

The simulator prepares `simulator/runtime/gps_sim.db` with exactly this table:

```sql
CREATE TABLE gps_sim (
    lat REAL NOT NULL CHECK(lat BETWEEN -90 AND 90),
    lon REAL NOT NULL CHECK(lon BETWEEN -180 AND 180)
);
```

Points are read using `ORDER BY rowid` to preserve route order without a third
column. This is the simulator's **input database**. The C application does not
open it or write SQLite. Its working directory is isolated at
`simulator/runtime/app-workdir`; existing project data is untouched.

## Scenario 1

| Waypoint | Full plus code | Latitude | Longitude |
|---|---|---:|---:|
| Origin / destination | 8Q99G494+FJ | 37.5186875 | 127.1065625 |
| Stop en route | 8Q99G3CX+WP | 37.5223125 | 127.0993125 |

The short codes are recovered near Jamsil using Google's
[Open Location Code](https://github.com/google/open-location-code) implementation.
Coordinates are cell centers, not surveyed locations. The cached route in
`scenarios/jamsil.json` came from the Pi's existing OSRM bicycle backend on
`127.0.0.1:5000`, using OpenStreetMap data. Both legs are routed separately.
Short synthetic connectors join the exact requested coordinates to the snapped
bicycle path. These connectors are not verified bicycle access paths. The return
leg overlaps the outbound path; the plot correctly displays that overlap.

Default settings: **1 Hz**, **18 km/h**, **15-second stop**. The roughly **2.08 km**
round trip produces **432 samples over 431 seconds**. Intermediate points are
interpolated along the routed polyline, not a straight line between waypoints.
The stop holds the same coordinate. Speed is a synthetic constant on moving
segments, with shorter steps at endpoints; realistic acceleration, traffic,
altitude, signal loss and GPS noise are not modeled. Frequency and speed are
adjustable separately; choosing 10 Hz does not accelerate the physical ride.

One Hz follows the cadence documented in the existing GPS reader. The physical
receiver was not available during implementation, so its actual configured
navigation rate was not measured.

## How the C application receives points

The supervisor emits checksummed `GNRMC` and `GNGGA` sentences on a pseudo-terminal
at monotonic-clock deadlines. The real application's normal `read_gps()` parser
reads the other end, then validates and encodes the resulting point with nanopb.
No stub reader is used. After the last point is acknowledged, the supervisor sends
SIGTERM so the app exits cleanly. A missed acknowledgment is an error rather than
a silently dropped point. Start/Stop only controls the child app it launched.

The sensor reader accepts `GPS_SENSOR_DEVICE` to override the receiver path.
`GPS_SENSOR_TIMEOUT_DS` controls read timeout in deciseconds (1–255; default 10).
The simulator uses 20 to tolerate scheduling jitter at precisely 1 Hz. Sampling
frequency still comes from the simulator. `GPS_TELEMETRY=1` enables JSON status on
stdout; the monitor captures that pipe in memory. Normal runs are unchanged.

## Metric definitions and limits

- **CPU:** process user + kernel time divided by elapsed time, from procfs.
  100% means one fully occupied core. Short samples may round to zero.
- **Resident RAM:** process `VmRSS`; **file-backed RAM:** `RssFile`, which includes
  executable/library pages and is not a private application cache.
- **OS page cache:** host-wide `/proc/meminfo` `Cached`; not attributable solely to
  the app. Reports also include available RAM and dirty pages.
- **App queue:** zero because sending is synchronous and there is no pending
  application queue. **Serial buffer:** currently unread PTY bytes.
- **Protobuf capacity:** the encoder's maximum byte-buffer capacity, not cached
  GPS history or total process memory.
- **Disk write speed:** delta of process `/proc/PID/io` `write_bytes` per second.
  Total storage bytes are lifetime process counters, including startup. Kernel
  caching/writeback can delay accounting; this is not physical SD wear.
- **Write syscalls / characters:** `syscw` / `wchar`, including pipes and logs.
  Nonzero values alone do not mean SQLite or disk writes.
- **SQLite audit:** `strace` follows only the sensor app and counts successful
  write/pwrite/writev calls whose annotated path ends in `.db`, `.sqlite`, or
  `.sqlite3`, including journal/WAL/SHM suffixes. Directory-wide before/after SHA-256
  hashes independently detect persistent app-workdir changes. No changes plus no
  traced SQLite writes is reported as **No SQLite writes observed**. This is an
  observation, not proof against every possible transient or unconventionally
  named file/mmap write. Without strace, the UI explicitly limits the conclusion
  to unchanged files. The tracer adds overhead; this is an instrumented run.

Simulator/monitor CPU and RAM are shown separately from the C app. The monitor
stores at most 900 history samples and 60 log lines in RAM; reports are saved only
when explicitly downloaded. Preparing `gps_sim` does write the simulator database,
so those writes belong to the monitor process, not the app. Browser resource use,
OSRM resource use, and tracing overhead are not included in either process series.

The definitions follow the [Linux procfs documentation](https://docs.kernel.org/filesystems/proc.html).

## Run and test

```sh
./simulate
# Optional port or alternate executable:
./simulate --port 9978 --binary /absolute/path/to/gps-sensor-c
python3 -m unittest discover -s tests -p test_simulator.py -v
```

Python's standard library supplies the simulator, SQLite, HTTP server, and metrics.
Install `strace` to enable syscall auditing. The frontend has no package, CDN,
map-tile, or Node dependency and works offline with the cached route. Only route
preparation originally required the existing OSRM backend; replay does not.
The server binds loopback and rejects cross-origin control requests.

Tests cover the exact two-column table, route endpoints/stop dwell, spacing,
checksums, trace classification, and a real C app running through a PTY at 1 Hz.
Existing codec/interoperability tests remain available as described in the root README.

Full-run measurements and browser QA: [VALIDATION.md](VALIDATION.md).
