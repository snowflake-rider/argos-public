# Moving-map milestone validation — 8 October 2026 (KST)

[한국어](TRACKING_VALIDATION.md) · **English**

## Scope and environment

Implementation is based on `a0ea1d65dadd5b43ff6da8b2178b98158d904359`, in feature branch `feat/live-map-gps-tracking`. The separate checkout is `Argos/argos-pi`; existing Argos firmware/history/recording/relay services were not changed. No Pi SSH or device credentials were used.

Cloud: Debian 13 x86_64, GCC 14, Qt 6.8.2, GStreamer 1.26.2, ICU 76.1, SQLite 3.46.1, Mesa llvmpipe software OpenGL. Pinned MapLibre Native Qt v3.0.0 and its exact native-engine gitlink compiled from source. A separate Debian multiarch cross-build produced Linux **AArch64 ELF** dashboard and GPX exporter binaries with ARM64 Qt/GStreamer/ICU/SQLite. This validates compile/link compatibility, **not Pi execution or V3D performance**. The repeatable container recipe/toolchain is in `tests/container/`.

Application builds and functional/graphical tests ran in containers with `--network none`; only loopback was available to RTSP fixtures. Assets and sample data were local. Qt Quick was rendered/reviewed at 800×480 with Xvfb/xcb, and a Weston headless compositor also exercised the normal Wayland launcher. The screenshot in `docs/map.png` shows this milestone's native map, planned route and current replay position. Compositor/graphics software results are not physical panel, touch or GPU measurements.

## Functional evidence

| Check | Result |
|---|---|
| MapLibre Qt 3.0.0 + Qt 6.8.2 native build | Passed. Upstream widgets-disabled configuration references `Qt::OpenGLWidgets`; enabling its widget build option fixes configuration. App links core only; Qt Location disabled. |
| Application + CLI, native and ARM64 cross-builds | Passed, Release. No application compiler warnings. ARM64 `readelf/file` identifies AArch64 and `/lib/ld-linux-aarch64.so.1`. |
| QtTest core/worker suite | Passed: strict telemetry, deterministic replay, stale/invalid/out-of-order/future fixes, reconnection, state transitions, noise/jump/gap policy, durable recovery, writer exclusion and concurrent read-only export, full sample/segment GPX round-trip, million-point display cap, malformed/oversized GPX and point/segment limits, malformed-replay rejection, real local socket ingestion. |
| Crash recovery | Child process writes 50 samples and exits without destructors; a new writer recovers `interrupted`, all 50 rows and export, distance and last elapsed checkpoint. This is process-crash testing, not physical power-cut testing. |
| UI interaction | Actual mouse drag suspends follow; Recenter restores it. Pause/Resume/Stop reflected in metrics and stored segments. Full GPX export sample count equals SQLite count. |
| Camera/Back while recording | Samples increase during active preview; Back releases the pipeline; recording remains active. |
| Provider failure | Unreachable loopback style URL produces a persistent visible unavailable state; replay recording continues. A secret marker in the provider URL is absent from logs. |
| Offline demo and idle rendering | Passed without external networking. Stationary scene stops presenting frames after settling; recorded/map data needs no online assets. |
| Video regressions | Synthetic preview; missing/invalid/unreachable URI; loopback H.264 and H.265; stream disconnection/recovery all passed. Credential marker absent from logs. |
| Repeated teardown + recording | 50 synthetic cycles and 50 loopback H.264 cycles passed with recording enabled and GPS sample continuity. Late idle RSS growth was 1.89 MiB and 0.82 MiB respectively, below the existing 16 MiB threshold. |
| Wayland smoke | Weston headless GL/llvmpipe: three synthetic Camera/Back cycles while recording, at least four sink frames per cycle, no remaining pipeline after each close; exit 0. Physical Wayland/V3D deployment remains pending. |

The legacy camera suite was rerun with isolated recording directories and recording enabled. The final style-transition change was additionally checked by the map UI suite and ten-cycle recording benchmark. Style loading resets MapLibre's paint-transition defaults, so the app reapplies zero-duration transitions after every style load. Native tile/placement settling can still require multiple frames; 2 Hz UI snapshots are not a 2 fps render guarantee.

## Repeatable commands

Native dependency/application build and Pi commands: `docs/TRACKING.md`. Cloud image setup and ARM64 toolchain: `tests/container/README.md`.

```sh
ctest --test-dir build --output-on-failure
QT_QPA_PLATFORM=xcb xvfb-run -a -s '-screen 0 1024x768x24' python3 tests/map_ui.py
QT_QPA_PLATFORM=xcb xvfb-run -a -s '-screen 0 1024x768x24' python3 tests/integration.py
QT_QPA_PLATFORM=xcb xvfb-run -a -s '-screen 0 1024x768x24' \
  python3 scripts/benchmark.py --baseline-seconds 2 --phase-seconds 30
```

For the extra Wayland smoke, run Weston `--backend=headless-backend.so --renderer=gl --socket=wayland-argos --width=800 --height=480 --idle-time=0` in a private 0700 `XDG_RUNTIME_DIR`; point `WAYLAND_DISPLAY` there and run `scripts/run.sh --demo --record --cycles 3 --expect-video --run-seconds 20` with an isolated `--recordings-dir`. The ephemeral compositor is test-only, not a replacement for the Pi's session.

## Short cloud measurements

This is a functional benchmark smoke run, not the default ten-minute-per-phase target measurement. Baseline is two seconds; continuous phases are thirty seconds; camera transitions stop after ten completed cycles. Startup is included. No earlier Pi measurement is reused for this milestone. CPU and software rendering vary with cloud load; these numbers do not establish lower power use, Pi performance, touch responsiveness or relay safety.

Process CPU uses **100% = one CPU core**. System CPU uses 100% across all available cores and includes unrelated processes. RSS excludes some compositor/GPU allocations. CPU render timing is the CPU-side elapsed interval around Qt rendering, not GPU completion. Present intervals include intended idle time. GStreamer sink counters exclude upstream queue drops. Temperature and power were **unavailable** in this cloud environment; values remain null. No map dropped-frame counter is exposed by the pinned Qt integration.

| Phase | Process CPU mean (one core) | System CPU mean (all cores) | RSS mean / max MiB | Median render CPU p95 ms | Max GUI lateness ms | Final sink rendered / dropped |
|---|---:|---:|---:|---:|---:|---:|
| baseline | 0.00% | 1.70% | 0.0 / 0.0 | — | — | — |
| stationary | 4.46% | 5.84% | 208.8 / 208.9 | 0.900 | 88 | 0 / 0 |
| moving | 71.54% | 18.96% | 211.1 / 211.5 | 0.621 | 46 | 0 / 0 |
| long-track | 92.16% | 22.66% | 214.9 / 215.3 | 1.167 | 8 | 0 / 0 |
| recording | 68.80% | 17.68% | 210.2 / 210.8 | 0.620 | 6 | 0 / 0 |
| camera-transitions | 83.61% | 20.45% | 248.0 / 253.3 | 0.770 | 2 | 5 / 0 |
| video | 25.03% | 8.32% | 236.1 / 237.8 | 0.173 | 4 | 418 / 0 |

Run: `benchmark-20261007T161322Z` (timestamps in artifact names are UTC; 8 October in KST). The machine-readable summary is [cloud-map-summary.json](measurements/cloud-map-summary.json). The cloud exposed 5 logical CPUs. The stationary phase presented **0 frames after the first five seconds**. The million-input-point display phase retained **1502 points**, under the 2048-point cap. Full valid recording samples are retained separately in SQLite and GPX. Raw logs, test tracks and per-second files remain in ignored `results/`, not Git.

## OpenStreetMap provider follow-up

Normal startup now selects OpenFreeMap's Liberty vector basemap; `--demo --map online` combines that real geography with explicitly labelled replay. Plain `--demo` remains offline. The map footer provides linked OpenFreeMap, OpenMapTiles and OpenStreetMap attribution.

Validation in the same isolated cloud images:

- Native build and ARM64 cross-build passed; the cross-built executable reports AArch64.
- QtTest: 14 passed, 0 failed (including offline demo isolation, online map plus replay/recording, and the normal-startup provider).
- Native UI suite passed pan/recenter, pause/resume/stop, Camera/Back recording continuity, GPX export, provider outage reporting and stationary rendering checks.
- An additional 18-second `--demo --map online --record` run with container networking disabled exited successfully and retained at least 15 samples while reporting the map unavailable. This validates outage behavior, **not** remote map rendering.

Live style/tile/glyph/sprite downloads and an actual online-map screenshot remain unverified here: the managed environment's enforced host allowlist does not include `tiles.openfreemap.org`. No alternate routing or placeholder tiles were used to claim online success. The earlier screenshot and benchmark table above use the fictional offline fixture. Online map performance and real-map visual/attribution checks still require provider network access and the Pi.

## Outstanding target checks

Use the focused checklist in [TRACKING.md](TRACKING.en.md#validation-and-on-device-checks): Pi 5 native runtime/Wayland/V3D, real 800×480 touch and pinch gestures, real GPS publisher and noise calibration, actual Jetson camera/codec/relay load, storage power-cut/low-disk recovery, licensed regional offline data/attribution and full-duration CPU/RSS/frame/temperature/power measurements. None is established by cross-compilation or cloud software rendering. The prior prototype’s Pi measurements in `VALIDATION.md` remain historical evidence for that earlier source only.
