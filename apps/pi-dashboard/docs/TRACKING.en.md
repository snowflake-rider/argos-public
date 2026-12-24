# Moving map and local GPS tracks

[한국어](TRACKING.md) · **English**

This milestone replaces the synthetic QML canvas with MapLibre Native's **Qt C++ integration**, rendered into a Qt Quick framebuffer. There is no browser or web view. North-up, 2D map controls pan and zoom; dragging suspends following until Recenter. Position, accuracy, speed, fix/connection state, distance, active recording time, and recorder state remain visible. Camera retains the existing GStreamer controller and full pipeline teardown.

## Build and run on Raspberry Pi OS / Debian 13 ARM64

Use the existing user's Wayland session. Do not stop the desktop or change any acquisition/relay service. A source build needs disk space for MapLibre and its vendored dependencies and can take a while on a Pi. Default dependency compilation uses two jobs. Qt 6.8.2, GCC 14, CMake >=3.25 and GStreamer 1.26 are the qualified baseline; see DEPENDENCIES.md for exact renderer revisions and licenses.

```sh
./scripts/setup.sh --tests
./scripts/build-maplibre.sh
cmake -S . -B build -G Ninja -DCMAKE_BUILD_TYPE=Release \
  -DCMAKE_PREFIX_PATH="$PWD/.deps/maplibre"
cmake --build build --parallel 2
ctest --test-dir build --output-on-failure
./scripts/run.sh --demo --route "$PWD/assets/demo/planned.gpx"
```

`--demo` alone ignores provider configuration and uses a fixed, deterministic GPS loop, fictional inline local geometry, and synthetic video. It needs no credentials, GPS, glyph server, tiles, sprites, fonts downloaded at runtime, or internet. Add `--map online` to use real OpenStreetMap geography with the same clearly labelled GPS replay and synthetic video; that combination requires internet. The simulated loop is not snapped to roads and is not a route recommendation. Offline map assets are compiled into the executable. DejaVu Sans is supplied by the OS. `--stationary` holds the demo position fixed. Start ride begins recording; Pause excludes paused time and samples, Resume starts a new segment, Stop finalizes the ride. Active recording time includes GPS outages but excludes pauses. Camera/Back does not change recording state.

Tracks default to `$XDG_DATA_HOME/argos-dashboard/recordings` (normally `~/.local/share/argos-dashboard/recordings`). Use a **dedicated local directory**, not the history server's storage, sensor recorder directory, network filesystem, or removable media without validated fsync semantics:

```sh
./scripts/run.sh --demo --record --recordings-dir "$HOME/argos-dashboard-tracks"
# In the UI, GPX imports a planned route or exports the current/last track.
# The track UUID is in tracks.sqlite3; list IDs read-only, if sqlite3 CLI is installed:
sqlite3 "$HOME/argos-dashboard-tracks/tracks.sqlite3" \
  'SELECT id,state,started_ms,distance_m FROM tracks ORDER BY rowid DESC;'
# Export without a GUI, concurrently with a running recorder if needed:
./build/argos-track --recordings-dir "$HOME/argos-dashboard-tracks" \
  --export TRACK_UUID --output "$HOME/ride.gpx"
# Import a route at startup (convenient on a screen without a keyboard):
./scripts/run.sh --route "$HOME/routes/planned.gpx"
```

The GPX dialog also accepts absolute local paths. An onscreen file browser/keyboard is not bundled. Export resolves symbolic links before replacing the destination atomically. Choose a file you intend to replace. The recorder refuses the open database, its side files, the writer lock and unresolved links. Export includes all committed valid samples, original UTC timestamps, optional accuracy/speed/heading extensions and segment boundaries. Single-point segments are preserved in GPX but have no line to draw. There is no upload to the history service or remote provider.

## Read-only GPS interface

Repository inspection found no live GPS acquisition adapter in the dashboard. The adjacent Argos repository's `proto/argos/v1/history.proto` is a historical MQTT contract (Pi-assigned sessions, batches of raw/processed GPS points and traffic), not a configured local fix-status feed; its points omit accuracy, speed, heading and explicit fix validity. No broker, credentials or deployed GPS publisher was available. The dashboard therefore does **not** subscribe to production MQTT, allocate those session IDs, acknowledge historical messages, open a serial device, or alter acquisition configuration. Its UUIDs identify only its local dashboard tracks.

An existing acquisition service or an independently deployed adapter can publish this small interface. The dashboard connects to an existing Unix-domain stream socket read-only, sends **no bytes**, and retries every two seconds. Socket creation, ownership and access controls belong to the publisher. It does not unlink or create the production socket. Configure the directory/socket permissions to allow the dashboard user to read. A suggested path is `/run/argos/gps.ndjson.sock`:

```sh
ARGOS_GPS_SOCKET=/run/argos/gps.ndjson.sock ./scripts/run.sh
# Equivalent:
./scripts/run.sh --gps-socket /run/argos/gps.ndjson.sock
# Hardware-free deterministic file adapter; timestamps are preserved using a virtual clock:
./scripts/run.sh --replay /absolute/path/replay.ndjson --record
```

One UTF-8 JSON object followed by a newline per observation, at up to **20 Hz**:

```json
{"timestamp":"2026-10-08T01:00:00.000Z","latitude":37.5665,"longitude":126.978,"valid":true,"accuracy_m":4.0,"speed_mps":3.2,"heading_deg":90.0}
```

`timestamp` is mandatory ISO 8601 with an explicit timezone; `valid` is a mandatory JSON boolean. For valid fixes, latitude [-90,90] and longitude [-180,180] are mandatory finite numbers. Optional values must be finite, nonnegative; accuracy <=100000 m, speed <=1000 m/s, heading <=360 degrees. Unknown keys are ignored. Invalid-fix messages may omit coordinates. These are schema bounds, not a promise that an extreme reading is plausible.

Records are limited to 4096 bytes including newline and socket buffering to 64 KiB. Processing yields after 32 records. The socket applies backpressure if disk is slower than ingestion. The publisher must tolerate a slow or disconnected subscriber. This interface has no replay acknowledgement or delivery guarantee. Malformed frames create a gap. Oversized frames disconnect and retry. A rejected replay file cannot start a new recording.

Valid telemetry timestamps must increase within a process. On the live feed, fixes at least 5 seconds old or more than 2 seconds in the future are rejected. Synchronize the Pi and publisher clock. The five-second freshness limit includes the age of the fix at delivery. A monotonic clock tracks the remaining time, and a slightly fast receiver cannot extend the limit. The last position stays visible in gray once stale and speed becomes unavailable. Source timestamps remain unchanged in storage.

`--replay` accepts <=10 MiB / 100000 monotonically timestamped records, paced by their time differences without looping; after EOF, GPS becomes stale/disconnected. `--demo` uses `demoFix(index)` at 1 Hz with a fixed source epoch. Neither adapter is labelled live GPS. Demo route distance is not proof of real GPS quality.

## Ownership, persistence and geometry

- **GUI thread:** QML controls and bounded latest-state snapshots, up to 2 Hz. Only one snapshot request is pending. Camera visibility does not control GPS acquisition or recording.
- **Tracking worker thread:** read-only socket/replay, fix validation, distance filtering, SQLite writes, recovery, bounded track display geometry. Full valid samples are committed independently of GUI polling. A write failure stops this recorder and displays an error rather than silently dropping samples.
- **One background file-job thread:** GPX parsing/export. Only one import/export runs at a time. Export reads a consistent SQLite snapshot without claiming the writer lock; import doesn't stop acquisition.
- **MapLibre:** asynchronous resource loading/tile processing and an OpenGL Qt Quick renderer. Sources are updated with bounded geometry, independently of GPS ingestion. No render timer runs in the map item; unchanged coordinates avoid map updates. Qt/MapLibre may render multiple frames to settle a changed scene. The hidden map keeps only the latest position/geometry snapshots and defers native map updates until Back, while recording continues. It does not request rendering while Camera is open.
- **Video worker:** unchanged existing ownership, queues and stop acknowledgement. No process/service restart, RTSP reconfiguration, relay control or GPS device ownership.

SQLite uses WAL, synchronous FULL, a 1-second busy timeout, and transactions that atomically commit each point with the updated distance. Record buffers are bounded; recorded history resides on disk. A lock admits one dashboard writer per track directory, separate from other services. Live state is recovered as `interrupted` after a crash, never auto-resumed across an unknown gap. Last committed rows remain exportable. Elapsed time is checkpointed every second, so a forced termination can lose up to approximately one second of elapsed time; a power loss can still lose data not delivered to the app or undermine persistence on storage that lies about fsync. Graceful shutdown stops the current ride. New Start creates a new UUID. The directory is private (0700); WAL and exports contain location data. Free disk space and backup/retention are operator responsibilities. There is no automatic deletion of completed tracks.

Every accepted, timestamp-ordered valid fix is stored, including stationary noise and samples excluded from distance. Invalid/stale/out-of-order telemetry is not a valid record. Distance uses haversine geodesics between noise-gated anchors: displacement must reach `max(3 m, mean of both accuracy radii)` before adding distance; the anchor then advances. A fix with accuracy >100 m, or a consecutive jump exceeding `55 m/s × elapsed seconds + min(50 m, sum of accuracy radii)`, contributes no distance. An excluded jump is isolated in its own segment; the next observation starts a new segment. Invalid fixes, disconnection, >=5 s sample gaps, pauses and resumption also break the path. No distance crosses any segment boundary. This conservative policy can undercount slow/tight movement and is not map matching or a calibrated sports algorithm.

The displayed trail retains at most **2048 points / 64 segments**, decimating each segment independently while preserving its endpoints; older segments are removed as necessary. Geometry never joins separate segments. This is a schematic preview with no fixed metre-error guarantee; GPX and SQLite retain full samples. Restart previews the latest 8192 recorded rows, reduced to the same bounds. The planned route is similarly simplified, but imports with >64 segments are rejected, not silently joined. GPX limits are 10 MiB, 100000 points, 64 segments, and depth 32; DTDs/entities, malformed XML, invalid coordinates, empty files and malformed segment nesting are rejected. GPX `<rte>` and multiple `<trk>/<trkseg>` are supported. Waypoints alone are not a route.

## Maps, licensing and offline deployment

MapLibre is the renderer. Normal startup now uses **OpenStreetMap data hosted by OpenFreeMap**, with its Liberty street style, labels, buildings, roads, parks and water. No API key or account is required. The embedded fictional CC0 fixture is used only by plain `--demo` or explicit `--map offline`; it must not be used for navigation. North is up; WGS84 longitude/latitude is projected to Web Mercator, with latitude at extreme poles clamped to the viewport range. Zoom is limited to 2–19. The position marker, trail strokes and route strokes retain screen-stable sizes. Route calculation, turn instructions, rerouting, elevation analysis and Komoot integration remain outside this milestone.

```sh
./scripts/run.sh --demo --map online  # Real streets; simulated GPS/video, labelled REPLAY
./scripts/run.sh                     # Real streets; read-only live GPS adapter
./scripts/run.sh --demo              # Fully offline fictional fixture
```

`--map online|offline` explicitly selects a built-in basemap and takes precedence over `--map-config` / `ARGOS_MAP_CONFIG`. Without `--map`, a non-demo run uses custom map configuration if supplied, otherwise OpenFreeMap. Plain `--demo` ignores custom configuration to remain reliably offline. Basemap choice does not select or reconfigure GPS/video sources.

### Source and service record

| Item | Built-in online basemap |
| --- | --- |
| Style endpoint | `https://tiles.openfreemap.org/styles/liberty` |
| Data / rendering | OpenStreetMap → OpenMapTiles vector schema → native MapLibre Qt |
| Hosting / source | [OpenFreeMap](https://github.com/hyperknot/openfreemap); global coverage, subject to OSM completeness |
| Updates | Provider advertises weekly planet generation; this app does not guarantee a map-data date |
| Coordinates | WGS84 longitude/latitude, Web Mercator display; GPS distances remain metres |
| Attribution | Visible linked OpenFreeMap, © OpenMapTiles, © OpenStreetMap contributors; OSM data under ODbL |
| Requests / limits | On-demand viewport resources; provider currently advertises no API keys or request limits; no bulk download |
| Cache / outage | 32 MiB memory cache; no persistent offline region; visible unavailable status and Retry; recording continues |
| GPS overlay | Live fixes from the configured socket, or explicitly labelled deterministic replay; no map matching |

Allow HTTPS to `tiles.openfreemap.org` for styles, TileJSON, vector tiles, glyphs and sprites. If the provider changes resource hosts, those hosts will also need approval in a restricted environment. Follow provider service/license changes before deployment. Map data can be incomplete or stale; the map does not supply turn-by-turn navigation.

For another provider or an offline region, obtain a compatible **MapLibre style v8 plus every referenced resource** from a provider permitting your intended use, or generate a dataset from appropriately licensed source data. Copy `config/map.example.json` to ignored `config/map.local.json` and supply a full local-file or HTTPS style URL with required attribution:

```sh
cp config/map.example.json config/map.local.json
# Edit style_url and attribution locally. Do not put keys in Git or shell arguments.
ARGOS_MAP_CONFIG="$PWD/config/map.local.json" ./scripts/run.sh
```

The attribution configured here and attribution reported by MapLibre are displayed in the map footer. OpenFreeMap, OpenMapTiles and OpenStreetMap names link to their official attribution pages; other provider text is escaped. These links open the system browser when tapped. Check custom providers' requirements for copyright wording, visible links/logo, font/sprite licenses, tile-use limits, account terms, caching, offline redistribution and required updates before deployment. Providers requiring other links/logos need additional UI work. Do not use undocumented Google endpoints, or bulk-download the public OpenStreetMap tile service. No bulk downloader is included.

A reproducible local deployment workflow is to prepare a directory containing `style.json`, tile pyramids (PBF/PNG as appropriate), glyph ranges, sprite JSON/PNG and any GeoJSON. Rewrite **all** style, TileJSON, sprite, glyph and tile URLs to the copied package. For sources using templates, serve the directory on loopback only; remote absolute URLs will not become offline automatically:

```sh
# Obtain/build the licensed region package separately; this repository does not supply one.
python3 -m http.server 8765 --bind 127.0.0.1 --directory "$HOME/maps/region"
# Set style_url to http://127.0.0.1:8765/style.json in map.local.json,
# and resource URLs to that same loopback package. In another terminal:
ARGOS_MAP_CONFIG="$PWD/config/map.local.json" ./scripts/run.sh
```

The simple loopback server is an explicit development/local-package process, not an installed service. It does not configure production edge services. For fully file-based sources use absolute `file:///...` resource URLs; the embedded demo proves an entirely file/resource-based map works. Regional data generation, source-specific style conversion, tile-server production operations, MBTiles/PMTiles conversion, and regional packaging tools/data are **not included or validated**. Copying a style alone is insufficient for offline use.

The renderer uses a **32 MiB in-memory tile database cache**, with no persistent online cache or bulk download. This is a cache budget, not a cap on the entire process/GPU memory; viewport tile/render resources and imported geometry add memory. Regional source complexity, source count, large raster tiles and GPU allocations still need Pi measurements. Request only the layers needed for 2D riding. Missing/failed map data shows a visible error with Retry, while GPS and recording continue. Provider URLs and credentials are not included in application metrics; native provider diagnostic strings are suppressed to avoid leaking URL keys. Treat local configuration, recordings, exports and unreviewed logs as private; they are ignored by Git.

## Validation and on-device checks

Run `ctest --test-dir build --output-on-failure`, `python3 tests/integration.py` in a graphical session, and (with Xvfb and xdotool installed) `xvfb-run -a -s '-screen 0 1024x768x24' python3 tests/map_ui.py`. Tests use isolated directories under ignored `results/`. `tests/map_ui.py` checks real mouse controls and recording through an active synthetic Camera/Back session, plus provider failure and settled stationary rendering. It does not simulate physical multitouch.

`python3 scripts/benchmark.py` now covers baseline, stationary, moving replay, million-point display preload, recording, 10 camera transitions while recording, and video. Defaults: 300 s baseline and 600 s each continuous phase; transitions end after all ten cycles. A short functional measurement is `--baseline-seconds 2 --phase-seconds 30`. Each phase has its own track directory and includes startup. Process CPU 100%=one core; system CPU 100%=all cores. Output includes RSS, GUI timer lateness, CPU render timing, present intervals (including intentional idle), and GStreamer sink counters (not all upstream losses). MapLibre does not expose a map dropped-frame counter. Optional `ARGOS_POWER_MICROWATTS_PATH=/sys/.../power1_input` samples a known sensor; absent power/temperature sensors produce null, not zero. An external power meter is needed when no board-power sensor exists. Do not compare cloud software-rendering numbers to Pi power/performance.

Before deploying the milestone, verify:

1. Clean ARM64 build on the Pi, Wayland/V3D renderer selection and 800×480 panel orientation; all controls and one/two-finger gestures on physical touch, including pan suspends following and Recenter restores it.
2. Real publisher ownership, timestamp/units, socket permissions, stale/invalid fixes, disconnect/reconnect, and expected GPS noise on stationary and moving rides; verify no serial-device contention.
3. Full sample count, segments and GPX against the original feed; test crash/reboot and low-disk errors on the actual storage. Recovered ride must be interrupted, then new Start creates a new track.
4. Real Camera/Back and 50 cycles with the chosen Jetson codec; pipeline/decoder release, GPS sample continuity, UI latency under realistic relay/recording load. Preserve all existing service settings.
5. Offline region with external network disabled; all glyphs/sprites/tiles available, attribution correct, clear unavailable state outside package bounds, continued GPS recording.
6. Repeat all benchmark phases and a real-video run on target hardware, with workload/version metadata, thermals, power if available, RSS and upstream relay throughput. No lower-power or verified Pi-performance claim follows from cloud tests.
