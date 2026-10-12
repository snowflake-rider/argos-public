# Local Pi sensor simulator

`tools/argos-sim` runs a Python 3 standard-library HTTP server. It implements
every sensor API currently polled by Argos iOS, plus a clearly marked fake
iPhone GPS source for recording and map tests. It also sends the Pi's UDP phone
feed, which fills the Telemetry screen. No Pi, database, service, or
hardware configuration is changed.

The route follows the user's [OSRM Bike reference](https://map.project-osrm.org/?z=17&center=37.654250%2C126.770300&loc=37.650984%2C126.770795&loc=37.657503%2C126.766874&hl=en&alt=0&scale=metric&ly=openstreetmap.de&profile=1)
through Ilsan Lake Park: **1.189 km**, from 37.650984, 126.770795 to 37.657503,
126.766874. `tools/simulator/ilsan.geojson` caches all 76 geometry points from
the FOSSGIS OSRM **bike** backend with `overview=full`. Sensor fixes follow
those mapped paths at 1 Hz. No routing service is called during playback.
The same file supplies the iOS map layout and recording regression tests.

This replaces the old straight connectors between the ten approximate pins
in the [Notion Scenario](https://app.notion.com/p/kafka-snowflake/Scenario-3f62ae7008718087ae1bda7d8b6964cc),
which incorrectly cut across the lake. UWB and radar events remain synthetic
test cases. At 18 km/h the reference route takes about **3 minutes 58 seconds**.
The route data is © [OpenStreetMap contributors](https://www.openstreetmap.org/copyright),
under ODbL; routing is provided by [OSRM / FOSSGIS](https://map.project-osrm.org/about.html).
The fixture includes the exact request, source, retrieval date and attribution.
[Fix map data](https://www.openstreetmap.org/fixthemap).

## Start and control

From this repository:

```sh
# Mac/iOS Simulator only, bound to localhost
tools/argos-sim serve --loop

# Instead, allow a physical iPhone on your LAN or Tailscale to connect
tools/argos-sim serve --host 0.0.0.0 --loop --phone-udp IPHONE_TAILSCALE_IPV4:8770
```

`--phone-udp` is where the telemetry datagrams go. The default,
`127.0.0.1:8770`, reaches the iOS Simulator. It accepts only loopback or a
Tailscale address, like `ARGOS_PHONE_UDP` on a Pi.

Run one server per port. Leave that terminal open; Ctrl-C stops it. The default
port is 18766, separate from the real Pi's 8766. The default bearer token is
`argos-simulation-only`, exclusively for these fake feeds. Set `ARGOS_SIM_TOKEN`
in both the server and app environment to use another simulation token. Keep
this development service on your trusted network; it has no TLS of its own.

In another terminal:

```sh
tools/argos-sim status
tools/argos-sim restart
tools/argos-sim phase radar-danger
tools/argos-sim phase radar-stale
tools/argos-sim phase lora-loss
tools/argos-sim phase healthy
tools/argos-sim phase cycle
tools/argos-sim sample --at 120 --phase uwb-loss
```

`status` includes the active phase, elapsed time, route metadata, sharing lease
state and request counts. `sample` prints deterministic JSON for all feeds,
including the datagram bodies under `feed`, using a fixed timestamp by default. The live server uses current timestamps.
`--speed-kmh` on `serve` changes travel speed (greater than zero, at most 144).
Without `--loop`, the rider stops at the final point. With `--loop`, the rider
returns along the same path and repeats; the endpoints are never connected
by a straight shortcut. The nearby teammate follows the same playback and
does not jump back to the start at the finish. The `offscreen` phase deliberately
places the teammate 1.4 km north of the phone with stale UWB to test the edge glow.
`restart` returns playback to the first point with current timestamps. Finish
any active recording before restarting so the position reset cannot enter a ride.
`--url URL` before a control command targets another port/host.

## Open the actual iOS app with fake inputs

Use a **Debug** build and a real Google sign-in. In the Xcode scheme's Run
arguments, add two arguments:

```text
--pi-simulator
http://127.0.0.1:18766
```

For a physical iPhone, replace localhost with the Mac's reachable LAN address
or full Tailscale MagicDNS name. For this workspace's Mac, the tested address
is `http://mac-m3max.example-tailnet.ts.net:18766`. Keep Tailscale connected on both
devices for that address. The Debug environment variable `ARGOS_SIMULATOR_URL`
is an alternative to the launch arguments.

The orange **SIMULATED DATA** banner must be visible. All active Pi requests
use the local simulator. Telemetry listens on UDP port 8770 for datagrams from
`pi0805`, the device the simulator sends as. A real pi0805 that pushes to the
same phone would mix into that screen, so keep its feed off the test phone. A cyan arrow represents the simulated phone; its
direction is GPS course, not a simulated magnetometer. Tap **Start** to record
the moving trail, then **Route** to see the whole recorded path. Radar starts
visible and supports its existing tap-to-minimize and drag gestures. Metrics,
Telemetry and Settings use the same real app code as normal operation.

Simulation has separate preferences, totals and saved routes. It does not
save the test server or token over the real Pi configuration. **Connect Pi** is
disabled in this mode. Reopening with the same simulation arguments restores
the fake route; add `--reset-simulated-ride` to clear only simulated ride data
for a fresh test. Remove that reset argument before testing relaunch recovery.
Remove the simulation arguments/environment and relaunch to return to hardware.
Release builds contain no simulation mode. Google authentication is never faked.

## Feeds and failure cases

| Feed | Contents |
| --- | --- |
| `GET /v1/state` | Local Pi GPS, sequence, timestamp, fix validity/freshness and ride status at 1 Hz |
| `POST /v1/team` | Per-session GPS sharing lease, renewal, release and sequence ordering |
| `GET /v1/team` | Rider 2 GPS ahead of the phone, speed, freshness and UWB range with small deterministic noise |
| `GET /v1/rear-radar` | 2 Hz targets: relative angle, distance, approaching/receding direction, speed, SNR, TTC and warning |
| UDP to `--phone-udp` | The Pi's phone feed as `pi0805`: `gps`, `uwb` and `lora` datagrams once a second, `radar` twice a second, with the bodies `argos-sensor-stream` sends |
| `GET /sim/phone` | Explicitly synthetic iPhone coordinates, accuracy, speed, timestamp and course at 1 Hz |
| `GET /sim/status`, `POST /sim/control` | Inspection and CLI phase control |
| `POST /sim/restart` | Return playback to the route start without restarting the HTTP server |

All HTTP endpoints require the simulation bearer token. The datagrams follow
the contract in the parent workspace's `argos-pi/docs/STREAM.md`: the simulator
only sends, a lost UWB range sends no datagram, and nothing is sent while
`offline`. The `gps` body has the Pi's fields (`event_id`, `rider_id`, `device`,
`session`, `sequence`, `synthetic`, `fix_valid`, `received_at_ms`, `ts_ms`,
`latitude`, `longitude`, `satellites_used`, `fix_quality`,
`receiver_reporting`, and with a fix `speed_kmh`, `course_deg`, `hdop`), with
`synthetic` true; the route has no altitude, so `altitude_m` is left out as the
Pi does for a receiver that reports none. There is no HTTP telemetry route. Team members appear only
while the app renews a sharing lease. No-target radar frames are valid readings;
stale frames are invalid readings, and the app retains the last valid radar
picture. Empty frames clear it normally.

| Phase | Expected behavior |
| --- | --- |
| `healthy` | Live phone/Pi GPS, teammate GPS, UWB and LoRa; approaching/receding radar traffic |
| `radar-danger` | Close approaching target and urgent rear warning |
| `radar-stale` | Frozen radar picture; BLE connected and awaiting the radar, latest radar data stale |
| `radar-empty` | Empty radar picture; latest radar data live with zero targets |
| `gps-loss` | GPS receiver detected, waiting for satellites; phone route continues |
| `peer-gps-loss` | Rider 2 bearing lost; marker/glow hidden, UWB still readable |
| `uwb-loss` | UWB distance stale after eight seconds and its USB status unknown after fifteen; teammate uses fresh GPS only |
| `lora-loss` | LoRa peer data stale and the radio no longer shown as responding; other sensors keep their independent states |
| `offscreen` | Teammate far away; directional orange edge glow in the normal follow view |
| `phone-gps-loss` | Phone route stops growing; recovery begins a separate segment |
| `offline` | All fake feed requests return 503 and no datagrams are sent; after six seconds device status unknown; dated telemetry readings and radar picture retained |
| `cycle` | Advances through the eleven phases every ten seconds |

The app has no camera streaming, so there is no fake video. Simulation
checks application handling, not BLE/radio/GPS hardware, real compass behavior,
or locked-screen Core Location delivery; those still need a physical ride.

## Tests

```sh
python3 -m unittest discover -s tools/tests -v
```

Build the app for testing with Xcode or `xcodebuild ... build-for-testing`.
The normal unit suite runs without a server; live integration tests skip
unless explicitly configured. To run the real HTTP integration tests, copy
Xcode's generated test run and inject the simulator connection:

```sh
python3 tools/configure-simulation-tests.py \
  /path/to/Build/Products/Argos_iphonesimulator27.0-arm64.xctestrun

xcodebuild -xctestrun /path/to/Build/Products/Argos_iphonesimulator27.0-arm64-Simulation.xctestrun \
  -destination 'platform=iOS Simulator,id=YOUR_SIMULATOR_ID' \
  -parallel-testing-enabled NO \
  -only-testing:ArgosTests/SimulationTests \
  -only-testing:ArgosTests/SimulationIntegrationTests test-without-building
```

Use the test-run filename generated by your installed SDK. Start the server
first: the telemetry test listens for its datagrams on `127.0.0.1:8770`. For physical UI
testing, configure the `iphoneos` test run with `--url http://YOUR_MAC:18766`,
start the server with `--phone-udp` set to the iPhone's Tailscale address, and
select `ArgosUITests/SimulationUITests`. It requires an existing real Google
session, launches both normal and simulated mode, exercises sensor failures,
records a route, checks paused/finished relaunch recovery, and compares real
all-rides metrics before/after to catch contamination. Leave the device on the
screen selected by the test. Do not run phase-changing tests or CLI commands
concurrently against the same server.

For the full reference-route check, start a dedicated server **without** `--loop`,
then configure the device test run with `--full-route` and its URL. Select
`ArgosUITests/SimulationUITests/testFullReferenceBikeRouteRemainsVisibleAfterRelaunch`.
It restarts playback, records the entire route through the real HTTP phone feed
at 18 km/h, finishes, frames the trail and verifies it survives app relaunch.
Allow about five minutes. The test clears only the isolated simulated ride.

Real rides still display accepted iPhone GPS fixes. This fixture change does
not upload actual rides to OSRM or add destination planning/turn instructions.
