# Running the app without a Pi

[한국어](SIMULATION.md) · **English**

The workspace has one simulator, `argos-sensor-sim`. It is a Python 3
standard-library program that answers the Pi requests Argos iOS makes, sends the
Pi's UDP phone feed that fills the Telemetry screen, and serves a clearly marked
fake iPhone GPS fix for recording and map tests. No Pi, database, service or
hardware configuration is changed.

It lives in the parent workspace, not in this repository: this repository is
expected to sit beside `mac-server/`, so from here the program is
`../mac-server/argos-sensor-sim/argos-sensor-sim`. `make install` in that folder
links it into `~/.local/bin`, after which plain `argos-sensor-sim` works from
anywhere; the commands below use that name. Its own
[README](../../mac-server/argos-sensor-sim/README.en.md) describes every command,
reading and field.

## The route

Both simulated riders follow the user's [OSRM Bike reference](https://map.project-osrm.org/?z=17&center=37.654250%2C126.770300&loc=37.650984%2C126.770795&loc=37.657503%2C126.766874&hl=en&alt=0&scale=metric&ly=openstreetmap.de&profile=1)
through Ilsan Lake Park: **1.189 km**, from 37.650984, 126.770795 to 37.657503,
126.766874, 76 points from the FOSSGIS OSRM **bike** backend. At 18 km/h it
takes about **3 minutes 58 seconds**. Fixes follow the mapped path at 1 Hz and
no routing service is called during playback.

The simulator reads `mac-server/argos-sensor-sim/argos_sensor_sim/ilsan.geojson`.
`Tests/ilsan.geojson` is a copy of that file, kept here so the map layout and
recording tests (`ReferenceBikeRouteTests`, `LayoutTests`) build from a
standalone clone. Change both together. The route data is ©
[OpenStreetMap contributors](https://www.openstreetmap.org/copyright), under
ODbL; routing is provided by [OSRM / FOSSGIS](https://map.project-osrm.org/about.html).
The file includes the exact request, source and retrieval date.

## Start and control

```sh
# Mac and iOS Simulator, bound to localhost
argos-sensor-sim serve --phone-udp 127.0.0.1:8770

# Instead, a physical iPhone over Tailscale (a custom token is required off localhost)
ARGOS_SIM_TOKEN=choose-one argos-sensor-sim serve --host 0.0.0.0 --phone-udp IPHONE_TAILSCALE_IPV4:8770
```

`--phone-udp` is where the telemetry datagrams go; without it none are sent and
Telemetry stays empty. It accepts only loopback or a Tailscale address, like
`ARGOS_PHONE_UDP` on a Pi.

Leave that terminal open; Ctrl-C stops it. The port is 28766, separate from the
real Pi's 8766 (`--port` changes it). The bearer token is
`argos-simulation-only`, exclusively for these fake feeds; set `ARGOS_SIM_TOKEN`
in both the server and the app environment to use another. Keep this development
service on your trusted network; it has no TLS of its own.

In another terminal:

```sh
argos-sensor-sim status
argos-sensor-sim scenario radar-danger
argos-sensor-sim scenario healthy
argos-sensor-sim restart
argos-sensor-sim sample --api --at 120 --scenario uwb-loss
```

`status` shows the active scenario, elapsed time, route length, speed, sharing
lease and request counts. `sample --api` prints the deterministic HTTP replies
for one moment without a server. The riders turn round at the end of the route
and ride it back, without end; `serve --once` stops them at the last point
instead. `restart` returns them to the first point while timestamps carry on.
Finish any active recording before restarting so the jump cannot enter a ride.
`--url URL` on a control command targets another host or port.

## Open the actual iOS app with fake inputs

Use a **Debug** build and a real Google sign-in. In the Xcode scheme's Run
arguments, add two arguments:

```text
--pi-simulator
http://127.0.0.1:28766
```

For a physical iPhone, replace localhost with the Mac's full Tailscale MagicDNS
name, for this workspace's Mac `http://mac-m3max.example-tailnet.ts.net:28766`, and
keep Tailscale connected on both devices. The Debug environment variable
`ARGOS_SIMULATOR_URL` is an alternative to the launch arguments.

The orange **SIMULATED DATA** banner must be visible. All Pi requests then go to
the simulator. Telemetry listens on UDP port 8770 for datagrams from `pi0805`,
the device the simulator sends as. A real pi0805 that pushes to the same phone
would mix into that screen, so keep its feed off the test phone. A cyan arrow
represents the simulated phone; its direction is GPS course, not a simulated
magnetometer. Tap **Start** to record the moving trail, then **Route** to see
the whole recorded path. Radar starts visible and supports its existing
tap-to-minimize and drag gestures. Metrics, Telemetry and Settings use the same
app code as normal operation.

Simulation has separate preferences, totals and saved routes. It does not save
the test server or token over the real Pi configuration. **Connect Pi** is
disabled in this mode. Reopening with the same simulation arguments restores the
fake route; add `--reset-simulated-ride` to clear only simulated ride data for a
fresh test, and remove it before testing relaunch recovery. Remove the
simulation arguments or environment and relaunch to return to hardware. Release
builds contain no simulation mode. Google authentication is never faked.

## What the app reads

| Feed | Contents |
| --- | --- |
| `GET /v1/state` | The Pi's GPS position, fix validity and age at 1 Hz, for the map marker |
| `POST /v1/team` | Per-session GPS sharing lease, renewal, release and sequence ordering |
| `GET /v1/team` | Rider 2's position 32 m ahead along the road and the UWB range to them |
| `GET /v1/rear-radar` | 5 Hz radar frame: targets with angle, distance, direction, speed, SNR, time to collision, and the warning |
| UDP to `--phone-udp` | The Pi's phone feed as `pi0805`: `gps`, `uwb` and `lora` datagrams once a second, `radar` twice a second, with the bodies `argos-sensor-stream` sends |
| `GET /sim/phone` | The fake iPhone fix: coordinates, accuracy, speed, timestamp and course at 1 Hz, marked `synthetic` |
| `GET /sim/status`, `POST /sim/control`, `POST /sim/restart` | Inspection, scenario choice and return to the start, as the CLI commands use them |

All HTTP requests need the simulation bearer token. The datagrams follow
`argos-pi/docs/STREAM.md` in the parent workspace: the simulator only sends, a
lost UWB range sends no datagram, and nothing is sent while `offline`. Team
members appear only while the app renews a sharing lease. A radar frame with no
targets is a valid reading; a stale frame is not, and the app keeps the last
valid radar picture.

On hardware the radar panel and the map position come from the UDP feed. In
simulation mode the app polls them over HTTP (`v1/rear-radar`, `v1/state`) and
only Telemetry reads the datagrams.

| Scenario | Expected behavior |
| --- | --- |
| `healthy` | Live phone and Pi GPS, teammate, UWB and LoRa; a vehicle following at 57 to 73 m |
| `approach` | A vehicle closes from 90 m through CAUTION, WARNING and DANGER, passes and leaves, every 40 seconds |
| `radar-danger` | Close approaching target and urgent rear warning |
| `radar-stale` | Frozen radar picture; BLE connected and awaiting the radar, latest radar data stale |
| `radar-empty` | Empty radar picture; latest radar data live with zero targets |
| `gps-loss` | GPS receiver detected, waiting for satellites; the phone's route continues |
| `peer-gps-loss` | Rider 2's position lost; marker and glow hidden, UWB still readable |
| `uwb-loss` | UWB distance stale after eight seconds and its USB status unknown after fifteen; teammate shown from GPS only |
| `lora-loss` | LoRa stale and the radio no longer shown as responding (the simulated Pi is rider 1, the sender, so its sends stop); other sensors keep their own states |
| `vision-loss` | Nothing in the app; the Nano counts are not shown on the phone |
| `offscreen` | Teammate 1.4 km north with no UWB range; directional orange edge glow in the normal follow view |
| `phone-gps-loss` | The phone's route stops growing; recovery begins a separate segment |
| `offline` | Pi requests return 503 and no datagrams are sent; after six seconds device status unknown; dated telemetry readings and radar picture retained. The phone's own fix continues, as it would beside a switched-off Pi |
| `cycle` | Each scenario above for fifteen seconds in turn |

The app has no camera streaming, so there is no fake video. Simulation checks
application handling, not BLE, radio or GPS hardware, real compass behavior, or
locked-screen Core Location delivery; those still need a physical ride.

## Tests

The simulator's own tests are `make test` in `../mac-server/argos-sensor-sim`.

The normal unit suite runs without a server; the simulator-backed tests skip
unless `ARGOS_SIMULATOR_URL` reaches them. `xcodebuild` passes any variable
prefixed `TEST_RUNNER_` to the tests with the prefix removed, so start the
server and run:

```sh
argos-sensor-sim serve --phone-udp 127.0.0.1:8770

TEST_RUNNER_ARGOS_SIMULATOR_URL=http://127.0.0.1:28766 \
xcodebuild -project Argos.xcodeproj -scheme Argos \
  -destination 'platform=iOS Simulator,name=Argos iPhone 15 Pro Max' \
  -parallel-testing-enabled NO \
  -only-testing:ArgosTests/SimulationIntegrationTests \
  -only-testing:ArgosUITests/SimulationUITests test
```

Add `TEST_RUNNER_ARGOS_SIM_TOKEN=...` if the server uses a custom token. In
Xcode, set the same variables (without the prefix) in the scheme's Test
environment instead. Start the server first: the telemetry test listens for its
datagrams on `127.0.0.1:8770`. Do not run scenario-changing tests or CLI
commands at the same time against one server.

`SimulationIntegrationTests` needs no sign-in. `SimulationUITests` requires an
existing real Google session on the device: it launches both normal and
simulated mode, exercises sensor failures, records a route, checks paused and
finished relaunch recovery, and compares real all-rides metrics before and after
to catch contamination. Leave the device on the screen selected by the test. For
a physical iPhone use `-destination 'platform=iOS,name=...'`, the Mac's Tailscale
URL, and a server started with `--host 0.0.0.0`, a custom token and `--phone-udp`
set to the iPhone's Tailscale address.

For the full reference-route check, start a dedicated server with
`serve --once --phone-udp ...`, add `TEST_RUNNER_ARGOS_FULL_ROUTE_TEST=1`, and
select
`ArgosUITests/SimulationUITests/testFullReferenceBikeRouteRemainsVisibleAfterRelaunch`.
It restarts playback, records the entire route through the HTTP phone fix at
18 km/h, finishes, frames the trail and verifies it survives app relaunch. Allow
about five minutes. The test clears only the isolated simulated ride.

Real rides still display accepted iPhone GPS fixes. The simulator does not
upload rides, call OSRM, or add destination planning or turn instructions.
