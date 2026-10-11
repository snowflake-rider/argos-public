# Local Pi sensor simulator

`tools/argos-sim` runs a Python 3 standard-library HTTP server. It implements
every sensor API currently polled by Argos iOS, plus a clearly marked fake
iPhone GPS source for recording and map tests. No Pi, database, service, or
hardware configuration is changed.

The route uses the ten reference pins in the [Notion Scenario](https://app.notion.com/p/kafka-snowflake/Scenario-3f62ae7008718087ae1bda7d8b6964cc).
It closes into a 4.883 km lap around Ilsan Lake Park. Points between pins are
synthetic straight-line interpolation, not surveyed trails or road matching.
UWB and radar events are synthetic test cases; the Notion page specifies GPS
waypoints only. At the default 18 km/h, one lap takes about 16 minutes 17 seconds.

## Start and control

From this repository:

```sh
# Mac/iOS Simulator only, bound to localhost
tools/argos-sim serve --loop

# Instead, allow a physical iPhone on your LAN or Tailscale to connect
tools/argos-sim serve --host 0.0.0.0 --loop
```

Run one server per port. Leave that terminal open; Ctrl-C stops it. The default
port is 18766, separate from the real Pi's 8766. The default bearer token is
`argos-simulation-only`, exclusively for these fake feeds. Set `ARGOS_SIM_TOKEN`
in both the server and app environment to use another simulation token. Keep
this development service on your trusted network; it has no TLS of its own.

In another terminal:

```sh
tools/argos-sim status
tools/argos-sim phase radar-danger
tools/argos-sim phase radar-stale
tools/argos-sim phase healthy
tools/argos-sim phase cycle
tools/argos-sim sample --at 120 --phase uwb-loss
```

`status` includes the active phase, elapsed time, route metadata, sharing lease
state and request counts. `sample` prints deterministic JSON for all feeds,
using a fixed timestamp by default. The live server uses current timestamps.
`--speed-kmh` on `serve` changes travel speed (greater than zero, at most 144).
Without `--loop`, the rider stops at the final point. `--url URL` before a
control command targets another port/host.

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
use the local simulator. A cyan arrow represents the simulated phone; its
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
| `GET /sim/phone` | Explicitly synthetic iPhone coordinates, accuracy, speed, timestamp and course at 1 Hz |
| `GET /sim/status`, `POST /sim/control` | Inspection and CLI phase control |

All endpoints require the simulation bearer token. Team members appear only
while the app renews a sharing lease. No-target radar frames are valid readings;
stale frames are invalid readings, and the app retains the last valid radar
picture. Empty frames clear it normally.

| Phase | Expected behavior |
| --- | --- |
| `healthy` | Live phone/Pi GPS, teammate GPS and UWB; approaching/receding radar traffic |
| `radar-danger` | Close approaching target and urgent rear warning |
| `radar-stale` | Frozen radar picture; Rear Radar light turns red |
| `radar-empty` | Empty radar picture; Rear Radar light stays green |
| `gps-loss` | Local Pi fix lost; Pi light red, phone route continues |
| `peer-gps-loss` | Rider 2 bearing lost; marker/glow hidden, UWB still readable |
| `uwb-loss` | UWB light red; teammate uses fresh GPS only |
| `offscreen` | Teammate far away; directional orange edge glow in the normal follow view |
| `phone-gps-loss` | Phone route stops growing; recovery begins a separate segment |
| `offline` | All fake feed requests return 503; telemetry red, radar picture retained |
| `cycle` | Advances through the ten phases every ten seconds |

Camera streaming is disabled in the current app, so there is no fake video or
WHEP stream. The old Pi archive accumulator is not an active app feed. Simulation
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

Use the test-run filename generated by your installed SDK. For physical UI
testing, configure the `iphoneos` test run with `--url http://YOUR_MAC:18766` and
select `ArgosUITests/SimulationUITests`. It requires an existing real Google
session, launches both normal and simulated mode, exercises sensor failures,
records a route, checks paused/finished relaunch recovery, and compares real
all-rides metrics before/after to catch contamination. Leave the device on the
screen selected by the test. Do not run phase-changing tests or CLI commands
concurrently against the same server.
