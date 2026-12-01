# Argos Pi dashboard

[한국어](README.md) · **English**

Qt Quick/QML + C++ ride dashboard for Raspberry Pi 5, with a native MapLibre moving map, read-only GPS telemetry, durable local tracks, GPX routes and an on-demand GStreamer camera view. Existing sensor acquisition, recording and stream-relay services remain independent.

![Map and telemetry](docs/map.png)

The map is the primary screen and defaults to **real OpenStreetMap streets through OpenFreeMap**, with no API key. Drag to explore; Recenter resumes following. Start/Pause/Resume/Stop controls a separate local recording worker that continues in Camera. Configure a read-only GPS socket for live fixes; `--demo` alone is entirely offline and uses fictional CC0 streets and deterministic replay (pictured above). Add `--map online` to preview the real map with simulated GPS. Camera uses a raw synthetic test source with `--demo`, or `ARGOS_VIDEO_URI`. Closing Camera stops and destroys its entire preview pipeline. Nothing is installed as an autostart service.

**Build, GPS/map configuration, recording/export commands, architecture, offline workflow and target checklist:** [Moving map and tracks](docs/TRACKING.en.md). [Dependency versions/licenses](docs/DEPENDENCIES.en.md). [Milestone validation](docs/TRACKING_VALIDATION.en.md).

## Build on the Pi

The previous video prototype was tested on Debian 13 arm64 with Qt 6.8 and GStreamer 1.26. Its exact versions remain in [docs/dependency-versions.txt](docs/dependency-versions.txt); this milestone’s cloud checks and remaining Pi checks are recorded separately.

```sh
./scripts/setup.sh --tests
./scripts/build-maplibre.sh
cmake -S . -B build -G Ninja -DCMAKE_BUILD_TYPE=Release -DCMAKE_PREFIX_PATH="$PWD/.deps/maplibre"
cmake --build build -j2
./scripts/run.sh --demo
```

For a real street map with simulated GPS and video (internet required):

```sh
./scripts/run.sh --demo --map online
# Live GPS instead, using ARGOS_GPS_SOCKET or --gps-socket:
./scripts/run.sh
```

Online maps load vector tiles, street/place labels, fonts and icons from `tiles.openfreemap.org`. GPS replay remains labelled **REPLAY**; simulated tracks are not road routing. The map footer includes clickable OpenFreeMap, OpenMapTiles and OpenStreetMap credits. If map data is unavailable, Retry reloads it while GPS recording continues.

The setup script installs OS packages with sudo. Omit `--tests` if loopback RTSP fixtures are unnecessary. Run as the user owning the active Wayland session. `run.sh` defaults to `/run/user/$(id -u)` and `wayland-0`, and explicitly selects Qt's Wayland platform. It never stops the desktop. EGLFS/direct-display deployment is not qualified by this prototype.

## Video

```sh
# Standalone synthetic preview; no encoding or decoding cost
./scripts/run.sh --demo --camera

# Real stream, without putting its URI in command arguments
cp .env.example .env
# Edit .env locally, then export its assignment:
set -a
. ./.env
set +a
./scripts/run.sh
```

Use Camera to connect, Back to release the preview, then Camera to retry a failed stream. Stream loss reports an error and tears down the pipeline. Preview failure does not affect the external relay. `rtsps://` is also accepted if supported by the installed plugins.

Ask the Jetson for a separate **640×360 at 15 fps** preview initially. The dashboard does not transcode, rescale the encoded stream before decode, or configure the Jetson. H.264/H.265 decoder selection follows installed GStreamer capabilities and is logged by factory name. Pi 5 has a hardware HEVC decoder but lacks H.264 hardware decoding; actual HEVC acceleration depends on the installed driver/plugin path and must be measured. A GPU-rendered video surface is not proof of hardware decoding. If the Pi V4L2 HEVC decoder fails before producing four frames, this prototype retries once with an available libav software decoder and keeps that choice for the process lifetime. It logs the fallback explicitly; it does not change system-wide plugin ranks.

RTSP uses TCP, a 150 ms jitter-buffer target, a three-second TCP timeout, and an eight-second no-frame timeout. The post-decode queue holds at most two frames and drops old frames under load. The preview is opt-in and releases the decoder, pipeline, and associated GL resources when closed.

Application logs include safe status text, error domain/code, and decoder factory names. Raw GStreamer error strings and debug logging are disabled because they can expose URLs. Do not commit `.env`, recordings, or credential-bearing logs.

## Validation and measurements

```sh
python3 tests/integration.py
python3 scripts/benchmark.py
# A separate real-stream benchmark, once a Jetson URI exists:
python3 scripts/benchmark.py --real-video
```

The benchmark covers a five-minute baseline, ten minutes each of stationary map, moving replay, bounded long-track display, recording and video, plus ten Camera/Back cycles while recording. It writes CSV samples, per-second application JSONL, logs, and a summary into timestamped `results/` directories. All phases include startup; no warmup is silently removed. Keep the Wayland window visible for representative rendering measurements.

- Process CPU: **100% = one CPU core** (maximum about 400% on this four-core Pi). System CPU: **100% = all cores**. System measurements include unrelated services.
- RSS includes the process's mapped resident pages; it does not account for all GPU/compositor allocations. Temperature is the Pi thermal-zone reading.
- `render_cpu_p95_ms` measures CPU time between Qt's before/after-render signals, not GPU completion or full input-to-display latency.
- `present_interval_p95_ms` includes intentional idle intervals in this event-driven UI; it is not a missed-frame count. GPS demo ingestion runs at 1 Hz, UI snapshots at up to 2 Hz, synthetic video at 15 fps. Unchanged positions do not update the map.
- `video_rendered` and `video_dropped` are the GStreamer sink's cumulative counters for the current preview session. The leaky queue may discard additional frames upstream of the sink, so sink drops are not total stream losses.
- `event_loop_max_delay_ms` measures lateness of a 20 ms GUI timer, not physical touchscreen latency.

The integration suite uses local loopback RTSP servers (port 18554) for H.264, H.265, and disconnect/recovery tests. These fixtures encode on the same Pi and are **functional tests, not representative performance benchmarks**. The lifecycle checks each open/close preview 50 times with raw synthetic video and with loopback H.264, sample RSS/CPU/threads, verify teardown, and flag more than 16 MiB of late idle RSS growth after allocator warmup. The H.264 check exercises decoder teardown as well as pipeline and GL resources.

See [docs/VALIDATION.md](docs/VALIDATION.en.md) for measured results and pending hardware checks.

## Implementation boundaries

- GPS ingestion and durable local recording run in a dedicated worker; GPX file jobs run separately. Existing edge services are never reconfigured or claimed.
- Native MapLibre Qt rendering has bounded display geometry and a 32 MiB in-memory tile cache. The default OpenStreetMap basemap needs internet; `--demo` or `--map offline` selects the embedded fictional fixture. Real offline regional maps require a separately prepared licensed package.
- The interface defaults to 800×480; physical touch, real GPS, real video, relay load and Pi performance require the on-device checklist.
- Routing, turn-by-turn navigation, rerouting, elevation, Komoot accounts, regional data production and autostart/service installation are out of scope.

Useful diagnostic flags: `--run-seconds N`, `--camera`, `--cycles N`, `--metrics PATH`, and `--screenshot PATH`. The test-only `--expect-video`, `--expect-error`, and `--expect-recovery` flags make failed expectations return a nonzero exit code. SIGINT/SIGTERM request orderly pipeline shutdown.

## Upstream references

- [Qt on embedded Linux](https://doc.qt.io/qt-6/embedded-linux.html)
- [Qt and GStreamer integration](https://doc.qt.io/qt-6/qtmultimedia-gstreamer.html)
- [qml6glsink and shared GL display requirements](https://gstreamer.freedesktop.org/documentation/qml6/qml6glsink.html)

Dependencies retain their upstream licenses. This private prototype does not assign a redistribution license to the application source; review dependency obligations before distributing binaries.
