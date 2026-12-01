# Validation record — 7 October 2026

[한국어](VALIDATION.md) · **English**

## Environment and method

Target: Raspberry Pi 5 Model B Rev 1.0, 8 GB RAM, Debian 13 arm64. Qt 6.8.2 and GStreamer 1.26.2; exact package revisions are listed in `dependency-versions.txt`. The release executable was clean-built with GCC 14.2.0, CMake and Ninja. The measured application source is commit `5704f0e`.

Qt reported OpenGL on **Broadcom V3D 7.1.7.0**, Mesa 26.2.2. The current compositor is labwc with a **NOOP-1 headless output at 1920×1080**. The application window is 800×480. Both physical HDMI connectors were disconnected. These measurements exercise the GPU and application; they do not establish physical scanout timing or touchscreen latency.

The full benchmark is sequential: 300 seconds without the dashboard, 600 seconds of map/telemetry, and 600 seconds of raw synthetic video preview. Existing Pi services continue running. Samples include startup and are not a controlled idle-system benchmark. Process CPU uses 100% per core; system CPU uses 100% across all four cores. RSS excludes some external GPU/compositor allocations. Temperature is measured from the Pi's thermal zone.

The map has bounded synthetic geometry and a 120-point trail, not online tiles. The video source is 640×360 at 15 fps and has **no codec decoding or network cost**. Those workloads must be evaluated separately with the Jetson.

## Functional checks

- Clean release compilation: passed, with no compiler warnings.
- Actual Wayland launch and V3D/OpenGL rendering: passed.
- Screenshot review: map layout, telemetry, large Camera/Back controls, and displayed synthetic video confirmed.
- Missing RTSP URI, invalid URI, and unreachable endpoint: visible error; event loop continues; process exits successfully when the expected error is observed.
- Credential marker in invalid/unreachable test URLs: absent from application logs.
- Loopback RTSP H.264: passed with `avdec_h264`.
- Loopback RTSP H.265: passed with `avdec_h265` after an initial `v4l2slh265dec` negotiation failure. The application retries once with software decoding and records the fallback. Hardware HEVC decoding is **not qualified** on this stack.
- Stream disconnection, visible failure, and reconnection: passed with the loopback H.264 fixture. Automatic retry is enabled only by the recovery-test flag; normal operation retries through Back → Camera.
- 50 raw synthetic preview open/close cycles: passed. Each cycle required at least four sink-rendered frames, complete pipeline release, and a one-second hidden interval. Late idle RSS increased by approximately 0.55 MiB relative to the post-warmup interval, below the 16 MiB regression threshold.

## Completed measurements and interruption

The Pi became unreachable over SSH and was reported offline by Tailscale during the video phase. The last confirmed video progress was 300 of 600 seconds. Final video results and raw files could not be retrieved; benchmark completion is **unverified**. A network or power cause has not been established.

The completed baseline and map summaries were retrieved before the interruption:

| Phase | Duration | Dashboard CPU mean, one core | System CPU mean, all cores | Dashboard RSS mean / max | Temperature max |
|---|---:|---:|---:|---:|---:|
| Baseline, dashboard stopped | 300 s | — | 2.18% | — | 43.0°C |
| Map and telemetry | 600 s | 1.59% | 1.62% | 129.6 / 129.6 MiB | 43.6°C |

The lower system CPU during the map phase illustrates background-workload variability; do not subtract these means to estimate dashboard cost. Use the measured process CPU instead.

During the partial video run, periodic samples showed about **7–8% of one core and 142.9 MiB RSS**. The last inspected sink counters at 252 seconds were **3,766 rendered, zero sink-dropped frames**. These are observations, not full-run averages or a complete-stream loss measurement.

A machine-readable copy of the retrieved baseline/map aggregates is in [measurements/observed-summary.json](measurements/observed-summary.json). Raw benchmark data remains on the Pi under `results/benchmark-20261007T072428Z/` if its storage is intact. The run began on 7 October 2026 at 16:24 KST.

**Pending because the Pi went offline:** retrieve/finish the ten-minute video measurement and run the additional 50-cycle loopback H.264 decoder lifecycle test. The repeatable integration suite includes that additional check, but it has not yet been executed. The already completed 50-cycle check used raw synthetic video.

## Remaining hardware and deployment checks

- Select and connect the physical touchscreen; validate native resolution, orientation, all touch targets, and input-to-display latency.
- Supply the Jetson RTSP endpoint and representative relay traffic. Measure codec CPU, latency, stream drops, and relay throughput/latency against baseline.
- Qualify a compatible HEVC hardware-decoder/GL-output path before claiming hardware decoding or zero-copy delivery.
- Benchmark actual map-provider/tile workloads before choosing cache limits for production maps.
- Verify resource behavior at the selected panel's native resolution. EGLFS, boot installation, live GPS integration, and production autostart remain outside this prototype.
