# Seoul dashboard: rendering research and implemented changes

2026-10-08 — pi0805, `/home/pi/argos-pi/dashboard-osrm-pi-1`

## Recommendation

Keep the current OSRM + Leaflet browser dashboard for interactive bicycle navigation. First remove avoidable updates and measure the Pi's actual frame delivery. Retain SVG for 48 interactive points; evaluate Canvas with a larger measured workload before changing renderers. This is an engineering recommendation for this app, not a claim that SVG always outperforms Canvas.

## What is installed

- Raspberry Pi 5 Model B Rev 1.0, 8 GB; Debian 13; Chromium 154.0.8037.92.
- Leaflet 1.9.4, Leaflet Routing Machine 3.2.12, OSRM text instructions 0.15.0.
- Chromium already launches with GPU rasterization, ANGLE GLES and Wayland. Its GPU process opens `/dev/dri/renderD128` and `/dev/dri/card1` and loads Mesa EGL/GBM. This confirms GPU-device access; it does **not** prove every drawing operation is accelerated or establish FPS. No additional GPU flags were added. Raspberry Pi describes its supported labwc/Wayland desktop path in its [OS release notes](https://www.raspberrypi.com/news/a-new-release-of-raspberry-pi-os/).
- One post-deployment idle sample reported browser PSS 482.1 MiB, OSRM RSS 316.0 MiB and web server RSS 28.7 MiB. These are different memory accounting methods and not a controlled before/after performance benchmark. Other services, including LVGL, remain running.

## Changes applied

| Area | Change | Why / trade-off |
| --- | --- | --- |
| GPS marker | Move/recolor only when the displayed position or stale state changes | Removes identical path updates; every fresh fix still reaches the deviation and arrival detectors. |
| GPS trail | Skip identical consecutive coordinates; append with `addLatLng`; at 2,001 vertices discard the oldest 250 | Avoids repeatedly converting the full history; visible history remains bounded at 1,751–2,000 vertices after filling. A GPS gap starts a new trail. |
| Text | Write text/translation attributes only when changed | Reduces DOM mutations. Language switching preserves input values, route and running GPS session. |
| Map effects | Disable zoom, marker zoom and tile fade animations by default | Reduces transitional frames, particularly useful through VNC. Load `/?effects=standard` to restore the original animation settings for that page session. |
| Tile updates | `updateWhenIdle: true`, `updateWhenZooming: false` | Fetch newly exposed tiles after a pan/zoom completes; quick movement may briefly expose unloaded areas. Existing tiles remain visible. |
| Polling | Skip resources/health fetches while the document is hidden | Avoids unnecessary background requests. Live GPS processing is not tied to this visual optimization. |

Leaflet's [1.9.4 polyline implementation](https://github.com/Leaflet/Leaflet/blob/v1.9.4/src/layer/vector/Polyline.js) supports incremental appends and already simplifies display geometry. `addLatLng` still invokes redraw/projection; it is not a constant-time paint. The full OSRM geometry remains available to the GPS detector. Tile behavior follows the [1.9.4 GridLayer options](https://github.com/Leaflet/Leaflet/blob/v1.9.4/src/layer/tile/GridLayer.js). The motivation for reducing DOM mutations is consistent with Google's [layout-performance guidance](https://web.dev/articles/avoid-large-complex-layouts-and-layout-thrashing).

## Controlled regression comparison

The same 60 stationary, fresh GPS fixes were passed through the old and new navigation render functions with instrumented Leaflet layers:

| Operation over 60 fixes | Before | After |
| --- | ---: | ---: |
| GPS marker position updates | 60 | 1 |
| GPS marker style updates | 60 | 1 |
| Full trail resets | 59 | 0 |
| Accepted latest GPS timestamp | 60 | 60 |

A moving 2,100-fix workload performs 2,098 incremental appends and one history trim, instead of rebuilding the trail on every update. Sixty repetitions of an unchanged navigation label produce zero DOM mutations. These are operation counts from a deterministic Node/jsdom test, **not measured Pi GPU time, frame rate, energy savings or VNC latency**. Fresh repeated positions still count toward confirmed off-route/arrival conditions.

## Options to profile next

1. **SVG versus Canvas:** at 48 sample circles, per-object interaction and SVG's targeted updates are reasonable. For thousands of points or many live paths, benchmark a dedicated Canvas renderer. Leaflet Canvas batches redraws and tracks dirty regions, but redraw/hit-testing costs depend on the workload; `preferCanvas` is not a promise of GPU acceleration. See the [Canvas renderer source](https://github.com/Leaflet/Leaflet/blob/v1.9.4/src/layer/vector/Canvas.js). No Canvas/WebGL migration is included in this release.
2. **Dense route instructions:** the 48-stop itinerary creates a large table. If traces show layout cost, render only an expanded leg or a window of rows. Avoid changing the simple six-stop view without evidence.
3. **Tiles and startup:** the optional cycling overlay adds another tile layer. Compare it enabled/disabled using the Layers control. Preserve HTTP tile caching. For reliable offline use, provision a licensed offline tile source or your own tiles; do not bulk-prefetch the public OSM service. See the [OSM tile policy](https://operations.osmfoundation.org/policies/tiles/). The frontend bundle is approximately 1.51 MB uncompressed; serving compressed static assets is a separate startup/network improvement, not a map FPS fix.
4. **VNC versus local display:** profile at the same 1500×960 application window, route, zoom and warm tile cache. Compare actual Pi screen frame delivery separately from the VNC client's perceived smoothness. VNC encoding and network latency can dominate even when page rendering is fast.

For a repeatable on-Pi graphics measurement: enable Chrome DevTools Rendering → Frame rendering stats and Paint flashing; capture a Performance trace for idle, 30 seconds of pan/zoom, the 48-stop route, GPS simulation, and one missed turn. Compare normal effects with reduced effects. Record dropped frames, frame-time percentiles, main-thread tasks, CPU/PSS, temperature and throttling. Chrome documents what those overlays measure in [Rendering performance](https://developer.chrome.com/docs/devtools/rendering/performance). No Pi FPS result is claimed by this change.

## Separate LVGL prototype

The native `/home/pi/argos-pi/dashboard-lvgl-pi-1` app still exists independently. This release changes the OSRM browser app. For future LVGL work, retain decoded tile caching, update changed labels/markers only, and measure flush time versus drawing time before changing buffers. LVGL distinguishes partial, direct and full render modes, with different buffer requirements; two buffers help overlap work only when the display transfer can proceed independently. Choose based on the actual X11/Wayland/DRM driver, not an MCU-only assumption. See [LVGL 9.3 display setup](https://lvgl.github.io/open-docs/HTML/9.3/details/main-modules/display/setup.html).

## Korean support

The header's 한국어 / English selector translates custom controls, navigation statuses, sample zones/statuses, resource cards, upstream route controls and turn directions without restarting a ride. Preference is saved per browser; an explicit `hl=ko` or `hl=en` link takes precedence. New visits default to Korean. Road names remain those supplied by the map/OSRM dataset; raster tile labels cannot be changed by the UI language selector. Directions reuse the existing [OSRM Korean translation](https://github.com/Project-OSRM/osrm-text-instructions/blob/master/languages/translations/ko.json).

The Pi user font is installed at `/home/pi/.local/share/fonts/argos/NotoSansKR[wght].ttf`, with its OFL license. `fc-match :lang=ko` resolves Noto Sans KR. Reinstall with `python3 scripts/install-korean-font.py`; no sudo is needed. No large CJK font is downloaded on each page load.
