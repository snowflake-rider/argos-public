# Argos Seoul bicycle dashboard — OSRM frontend

Archived browser prototype using the actual Project-OSRM/osrm-frontend application. Source lives at `/home/pi/argos-pi/archived/dashboard-osrm-pi-1` on `pi0805`; it is excluded from the sensor package.

## Open on the Pi / VNC

```sh
cd /home/pi/argos-pi/archived/dashboard-osrm-pi-1
./start.sh
```

This starts the Python web server and a dedicated Chromium app window in the Pi desktop. VNC: `100.64.10.1:5900` over Tailscale. The web dashboard is also available directly at `http://100.64.10.1:9966/` from a device on the same tailnet, or `http://127.0.0.1:9966/` on the Pi.

`./stop.sh` stops only this browser and web server. It leaves the OSRM backend running. The two transient user services are `argos-osrm-frontend.service` and `argos-osrm-browser.service`; launch again after a reboot. Logs are in `results/server.log` and `results/browser.log`. `./run.sh` runs the web server in the foreground, and `./open.sh` opens the Pi browser separately.

## Map and bicycle routing

- Initial points use the browser's deterministic 48-point synthetic dataset, eight each around Hongdae, City Hall, Jongno, Yongsan, Gangnam, and Seongsu. An optional dashboard-local `data/sample-points.csv` overrides it; use `server/app.py --sample-csv PATH` for a different CSV. Input must contain 48 valid Seoul-area samples with `id,zone,latitude,longitude,status` columns.
- The first view calculates a six-stop bicycle route, using one actual sample from each zone. **All 48 bike route** visits every sample, grouped by zone and ordered by nearest neighbor within each zone. This is a demonstration ordering, not a globally optimized tour.
- **GPS coordinates** shows original latitude/longitude values. Clicking a sample shows its coordinates and provides route-start/end buttons. The upstream routing panel supports editing waypoints, route instructions, distance and estimated duration. Routing snaps GPS points onto the bicycle network, so route endpoints can differ from the original marker locations.
- **Resample** makes another synthetic set in this browser only and calculates a six-stop route. Reload without a route query to return to the configured CSV or deterministic default. No other dashboard supplies this application's samples.
- The backend is the existing `argos-osrm.service` on `127.0.0.1:5000`, prepared with the Seoul bicycle profile. The frontend proxies through `/osrm` to that local backend. It does not change or install that service. Override the backend with `OSRM_BACKEND_URL` when starting the web server if needed.
- Routes are computed locally. OpenStreetMap base tiles require internet access and normal browser caching. This is not an offline tile package. GPS data is synthetic; routes are demonstrations, not live tracking.

## Dynamic GPS rerouting

Open **Navigate / GPS**. Choose origin and destination coordinates (the fields offer the same 48 samples, and map sample popups can set either endpoint), then click **Plan bicycle route → Start GPS**.

The default source is explicitly labeled **Simulation / synthetic GPS**, moving along the bicycle path at approximately six times a 5 m/s cycling speed. Click **Simulate missed turn** to move the simulated GPS onto a nearby routable road. This is an intentional demo relocation, not a recorded real turn: it bypasses the motion-jump filter only for that relocation. The ordinary deviation detector must still confirm three fresh fixes before requesting a new route. A blue path replaces the current route; the previous path is dashed gray, GPS is green, and the fixed destination is orange. The panel shows next maneuver, GPS coordinates, remaining geometric path length, offset and successful reroute count.

The dashboard calls the local [OSRM Route service](https://project-osrm.org/docs/v5.24.0/api/#route-service) with **current GPS → unchanged destination**. OSRM itself does not subscribe to the GPS receiver. The application owns the tracking and reroute decision:

- Distance is measured to full route segments. More than 40 m off route, for three distinct fresh fixes spanning at least two seconds, triggers a reroute. The threshold increases to twice reported accuracy when available.
- Reject missing/invalid coordinates, fixes older than five seconds, future timestamps, reported accuracy worse than 50 m, and implausible single GPS jumps. Duplicate/out-of-order timestamps do not count as new fixes. Gaps reset deviation confirmation.
- At most one route request is in flight, with an eight-second minimum interval. Stop/endpoint changes cancel pending work; late responses cannot replace a newer route. Errors retain the last valid path and retry after the cooldown. Missing GPS pauses rerouting.
- Three fixes within 25 m of the routable endpoint, with less than 60 m remaining, mark arrival and stop navigation. This is the snapped bicycle endpoint, which can differ from the original destination coordinate.

For hardware GPS select **Live Pi GPS receiver** and enter the existing GPS API bearer token from `/home/pi/.config/argos-gps/api-token` on the Pi. The token stays in this browser ride's memory, is cleared by Stop/Close/reload, and is never embedded in HTML, URLs or browser storage. `/api/gps` forwards that caller-supplied credential to the existing API's `/v1/state` on loopback port 8766; unauthenticated callers still receive 401. The dashboard does not read the token file itself, change GPS recording, or publish location history. Navigation only uses fresh `mode=GPS` fixes; replay data is rejected in live mode. The existing API does not currently expose an accuracy radius, so the baseline 40 m threshold applies there.

At validation the physical receiver had no fresh valid fix. The authenticated feed and stale-state behavior were verified, but physical moving-bike navigation still needs an outdoor ride. This prototype detects distance away from the path; wrong-way travel along the same geometry is not separately detected. It does not perform live map matching or provide voice instructions. The six/all-48 exploration routes remain separate from the two-endpoint GPS navigator.

Run the added navigation tests with `node --test tests/*.test.cjs` and GPS proxy tests with the Python test command below.

## Resources

The Resources toggle shows CPU, used RAM, CPU temperature/fan, estimated board power, Wi-Fi RX/TX and observed peaks, negotiated Wi-Fi link rate/signal, storage, Ethernet RX/TX, uptime/throttle state, Chromium process-tree memory/CPU, OSRM memory/CPU, and server memory/CPU. Collection is once per second; the open panel refreshes every two seconds. Unavailable/stale data is labeled.

Wi-Fi link rate is a negotiated physical rate, not measured internet capacity; peaks are observed since this sampler started. Power is the Pi 5 PMIC rail-voltage × rail-current sum and excludes direct 5 V/USB loads; it is not a wall-plug meter. Chromium uses proportional memory (PSS) to avoid counting shared pages repeatedly. OSRM/server show resident memory. CPU process percentages are normalized to the whole device.

## Source and rebuild

Upstream: https://github.com/Project-OSRM/osrm-frontend, pinned at `831f2d0b86f6d73a5feb60f808c55221938a8c2c` in `vendor/osrm-frontend`. Its license remains in that directory. `scripts/prepare_frontend.py` adds the optional `window.argosReady(L, map, lrmControl)` integration hook and a guard that pauses explorer waypoint clicks while GPS navigation is open. The rest of the customization is in `web/` and `server/`. There is no Node dependency at runtime.

Rebuild on a machine with a Node version supported by upstream Vite (Node 22.13+ or 24+), npm, Python 3 and rsync:

```sh
git clone https://github.com/Project-OSRM/osrm-frontend.git vendor/osrm-frontend
git -C vendor/osrm-frontend checkout 831f2d0b86f6d73a5feb60f808c55221938a8c2c
./scripts/build.sh
node --test tests/*.test.cjs
python3 -m unittest discover -s tests -p 'test_*.py' -v
```

Skip the clone when the vendor checkout already exists. Deploy `dist/`, `web/`, `server/`, scripts and this README to the Pi; `node_modules` is unnecessary. Upstream validation commands are `npm run test:lint`, `npm test -- --runInBand`, and `npm run build` inside the vendor directory. The initial build passed all 637 upstream tests and all five added sample/parser tests.

## Korean / 한국어 and rendering

Use the 한국어 / English selector in the header. New visits default to Korean; saved preferences apply unless a link explicitly specifies `hl=ko` or `hl=en`. Switching languages does not stop GPS or change the destination. Open `http://100.64.10.1:9966/?hl=ko` for Korean, or `http://127.0.0.1:9966/?hl=ko` inside the Pi desktop/VNC session.

Korean controls, resource details, sample labels and turn instructions are supported. Roads retain the names supplied by OSM/OSRM. Noto Sans KR is installed for the Pi user; a fresh Pi can run `python3 scripts/install-korean-font.py`, then restart this dashboard's Chromium service.

Reduced map effects are enabled by default. `?effects=standard` restores the original map animation options for that loaded session. GPS markers and text skip unchanged updates; the trail uses incremental appends and bounded history. See [RENDERING.md](RENDERING.md) for researched trade-offs, measured operation counts and the on-Pi profiling procedure.

`locales/ko.json` and `locales/osrm-ko.json` hold translations. `scripts/prepare_frontend.py` generates `web/i18n.js`, registers the upstream locale and applies reproducible integration/display hooks before the normal build.

## Distance ride simulations / 주행 시뮬레이션

Click **Simulation / 시뮬레이션**, then choose **Start 1 km / 1 km 시작** or **Start 5 km / 5 km 시작**. Both move synthetic GPS at **20 km/h in real time**:

| Scenario | Speed | Riding time |
| --- | --- | --- |
| 1 km | 20 km/h | 3 minutes |
| 5 km | 20 km/h | 15 minutes |

The app requests a bicycle route from the first sample point toward the furthest sample and uses its first 1,000 or 5,000 metres of road geometry. The finish is interpolated on the road, so the distance refers to the traveled path rather than the straight-line separation between coordinates. If the backend cannot provide enough route geometry, preparation fails visibly instead of inventing a road.

A progress bar, distance, elapsed/remaining time, GPS marker, trail and turn instructions update during the ride. **Stop** freezes it; **Restart simulation** starts the same scenario from zero. Completion stops automatically at the exact target distance. Click **Navigate / GPS** to return to ordinary GPS navigation, including the existing missed-turn demo. Korean/English switching preserves the ride.

These presets need no GPS receiver or API token. They run independently in each browser; start them inside the Pi's Chromium window to watch through VNC, or in the remote web dashboard to watch there. The existing accelerated missed-turn demonstration remains separate. Refreshing the page ends the current simulation. A suspended/throttled browser catches up to elapsed time when its next timer fires, so the final on-screen update can occur slightly after the nominal 3 or 15 minutes.
