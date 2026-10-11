# Validation — 2026-10-08

## Dynamic GPS rerouting

- JavaScript sample/navigation tests: 15 passed. Coverage includes sparse route geometry, normal GPS jitter, three-fix confirmation, stale/invalid/future/duplicate fixes, motion jumps, accuracy thresholds, GPS gaps, fixed destinations, reroute cooldown, in-flight requests, Stop/changed-destination races, backend failures/retries and arrival.
- Python tests: 5 passed locally and on the Pi, including real HTTP proxy tests proving missing/wrong GPS credentials receive 401 and valid callers receive only the current-position fields with no caching. The existing hardware API was also verified through the deployed proxy without printing or storing its token.
- Upstream frontend after adding the navigator click guard: lint, all 637 tests, and production build passed.
- Browser test with the then-current sample CSV: planned an origin/destination bicycle route, started synthetic GPS, moved it onto another routable road, confirmed three off-route fixes, and received a replacement route. Reroute count incremented to 1, GPS returned to 0 m offset on the new path, and destination stayed `37.553242, 127.054365`.
- The simulation is labeled and uses a deliberate GPS relocation for the missed-turn button. This does not establish real GPS accuracy or prove an outdoor ride.
- Map background clicks while navigating leave the explorer's existing waypoints unchanged.
- Browser live-mode checks: missing token is rejected before polling; an intentionally invalid test token receives a visible authentication error and shows no current GPS position. Stop clears the credential field. No real token was entered into the test browser.
- Navigation sample visibility toggled from 48 markers to 0 and back, independently of route/GPS layers. Chromium on the Pi was restarted with the final assets; browser and web services remained active.
- At validation the physical GPS API reported `mode=GPS`, `stale=true`, `fix_valid=false` and no current position. Hardware moving-bike validation remains pending a fresh outdoor GPS fix.
- The pre-change application source is saved on the Pi as `results/before-dynamic-rerouting-20261008.tar.gz`.

## Original map and sample routing

- Upstream OSRM frontend: lint passed, 38 suites / 637 tests passed, Vite production build passed.
- Argos sample ordering and CSV parsing: 5 tests passed; Python parser tests also passed on the Pi.
- Pi backend confirmed healthy via `/api/health`, with its existing local bicycle profile. Direct API responses include `cycling` and `pushing bike` modes.
- Browser loaded the 48 points from the then-current sample CSV and displayed 48 coordinate-table rows.
- Browser six-stop bicycle route rendered: 30.56 km / 137 minutes with the current sample set.
- Browser all-48 bicycle route rendered: 72.15 km / 358 minutes using the zone-grouped nearest-neighbor order. This is a demonstration tour, not an optimized itinerary.
- Verified sample visibility toggle, GPS dialog, browser-only resampling and recalculated routing, and live Resources dialog. No browser console errors or warnings were recorded.
- Every Chromium process in the tracked process tree exposed PSS memory. At the final check Chromium used approximately 489 MiB PSS and the OSRM engine approximately 316 MiB RSS; values vary with map activity and other processes.
- Web server listens on loopback and the Pi's Tailscale address, port 9966. VNC remains on Tailscale port 5900. Web server, Chromium and bicycle backend were running at handoff.
- Chromium was restarted with the final assets and left showing the six-stop route in the Pi desktop. The browser UI was exercised through the same Pi-hosted web server from the connected desktop.

## 2026-10-08 Korean and rendering update

- Upstream ESLint, production build and 637 tests (38 suites) passed.
- Custom Node suite: 23 tests passed; Python suite: 5 tests passed. Total: 665.
- Locale preparation is idempotent: running `scripts/prepare_frontend.py` twice leaves generated i18n and upstream entry hashes unchanged.
- Browser validation against the deployed Pi: Korean and English switch without reloading; an active simulated GPS route continues with the same destination; Korean turn instructions render; a simulated missed turn increments the reroute count to 1 and keeps destination `37.553242, 127.054365`.
- All 48 coordinate rows show localized area/status names, and all 14 resource cards survive repeated language changes. Resource polling shows fresh Pi data in Korean. No browser console warnings/errors during this flow.
- Noto Sans KR installed in the Pi user's font directory; `fc-match :lang=ko` resolves it. Chromium restarted to load the font and updated app.
- Controlled old/new rendering comparison: 60 stationary GPS fixes reduce marker movement/style calls from 60 each to 1 each, and full trail resets from 59 to 0. These are instrumented layer-operation counts, not Pi FPS measurements. See `RENDERING.md` for method and limits.
- GPS receiver hardware was not used for this localization regression; the reroute check used explicitly labeled synthetic GPS.
- Rollback source snapshot: `results/before-korean-rendering-20261008.tar.gz` (rebuild after restoring source). User font addition is independent of the app source snapshot.

## 2026-10-08 distance ride simulations

- Added dedicated Simulation / 시뮬레이션 chooser with 1 km and 5 km presets at 20 km/h, progress, elapsed/remaining time, automatic finish, Stop and Restart.
- Custom Node suite: 33 tests passed; Python suite: 5 tests passed. Upstream bundle is unchanged by this feature.
- Core and UI tests use a controlled clock to cover the entire 180-second and 900-second rides, exact stopping, no premature GPS-arrival stop, irregular ticks, Stop/Restart, Korean switching, cancellation during route preparation and backend failure.
- Checked both presets against a real route from the local Pi OSRM engine: source route 15,121.1 m / 534 vertices. Prefixes measure 1,000.000026 m (37 vertices) and 4,999.999992 m (151 vertices); simulated odometers clamp to exactly 1,000 and 5,000 m at 180 and 900 seconds. See `results/distance-simulation-real-route-check.json`.
- The 5 km browser ride was started and observed progressing at 20 km/h, then stopped to test the other preset. Its full 15-minute lifecycle is covered by the controlled-clock tests.
- Source backup before this feature: `results/before-distance-simulation-20261008.tar.gz`.
- Live browser completion: the 1 km preset ran for three real-time minutes and finished at `1.00 / 1.00 km`, elapsed `03:00`, remaining `00:00`; GPS matched the finish coordinate `37.556117, 126.922927`. Stop disabled and Restart enabled after completion. No console warnings/errors.
- Verified Korean and English scenario controls and the final toolbar layout: header bottom and map top both 122 px at the browser's 1280-pixel viewport. Toolbar height follows wrapping through ResizeObserver.
