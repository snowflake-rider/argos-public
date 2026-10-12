# Device and latest-data telemetry — 2026-10-11

The selected Pi supplies GPS, UWB, LoRa and Rear Radar. Each sensor has two
independent fields, with text/icons as well as color. Normal operation never
substitutes synthetic measurements.

| Sensor | Device evidence | Latest data |
| --- | --- | --- |
| GPS | GPSD's active, identified GNSS inventory, or on the Pi feed `receiver_reporting`, a fix or satellites in use (`Receiver detected`) | Valid fix or waiting for satellites; satellite count when available |
| UWB | Registered USB adapter detected | Last measured peer distance |
| LoRa | Fresh incoming packet; from the simulator also a recent ACK or an increasing module-accepted send counter | Peer connected (Pi feed) or peer confirmation, and incoming packet receipt |
| Rear Radar | BLE connected and radar present | Valid target count, including zero |

A periodic no-fix GPS recorder report does **not** establish receiver presence.
UWB USB detection does **not** establish fresh ranging. LoRa UART configuration
alone is amber (`awaiting response`); a counter increase proves local module
acceptance, while peer ACK proves delivery. All freshness evidence expires.

Green means detected/connected/responding or live data. Amber means waiting or
stale; red means a detected disconnection; gray means unknown/unavailable.
The screen shows relative age plus an absolute timestamp in the phone's local
timezone. GPS uses the native report's received/recorded time; UWB, LoRa and
radar use `received_at_ms`. The iPhone's HTTP poll time never replaces those
sensor timestamps. Ages include server age, network time and time on screen.
GPS data expires after 3 seconds, UWB after 8, LoRa after 15, radar after 2.

Validated last readings remain visible during dropouts and tab/background
pauses, marked stale/unavailable. They are held only in this screen model's
memory and cleared on Pi/credential changes or model destruction. A malformed
sensor or partial CLI collection does not hide the remaining sensors. Missing,
future, invalid, or wrong-peer measurements cannot become live readings.

## Read-only API

Authenticated `GET /v1/telemetry` on port 8766 invokes the existing native C
`~/argos-pi/cli/build/argosctl status --json --timeout-ms 2500`, with a 3-second
subprocess deadline. It forwards `schema_version`, `device`, `observed_at_ms`,
`ok` and `data.inventory` / `data.sensors`. Native exit 1 can still contain
useful partial results. Service/storage/publishing details are omitted.
Invalid or unavailable helper output returns HTTP 503; every response is
`no-store`, and this endpoint requires an owner token even if the API is
otherwise configured without authentication. `/v1/lora` remains compatible.

The screen polls once per second while visible and foregrounded. It is
independent of team-sharing availability and Navigation radar visibility.
Navigation GPS/team/radar behavior remains on its existing APIs.

The user approved the small forwarding adapter in the existing Python API as
an exception to the workspace's C-runtime rule. It is deployed on both Pis.
Only `argos-gps-api.service` was restarted; sensor process IDs were checked
before and after. Both Pis returned authenticated HTTP 200, unauthorized 401,
and working pre-existing GPS/radar/LoRa routes. Backups, source hashes and
sanitized evidence are in the parent workspace:
`mac-server/deployments/ios-telemetry-details-20261011/`.

## Validation

- 11 focused Swift tests cover independent device/data status, both Pi pairs,
  no-fix reports, zero-target radar, timestamp aging, network delay, dropout
  retention, partial/malformed data, invalid/future timestamps, and LoRa
  module/peer evidence. The existing layout test renders the scrolling screen
  on iPhone SE alongside the other app layouts.
- Local HTTP simulator: 12 Python tests, including fixed receipt dates during
  outages and independent device/measurement states.
- Real HTTP integration: 2 Swift tests cover independent failures, HTTP 503
  recovery, polling cancellation and retained dated readings.
- Existing Python API suite: 44 tests. The local legacy matcher dependency is
  in an archived directory; the suite ran in a temporary mirror with that
  matcher verified against the deployed dependency. No matcher was changed.
- Signed physical-device build and simulator builds succeeded. The updated app
  was installed and launched on the connected iPhone 15 Pro Max.

Result bundles: `/tmp/argos-telemetry-device-and-data.xcresult` and
`/tmp/argos-telemetry-details-final-http.xcresult`. Earlier physical UI automation
attempts in this conversation failed before executing tests because iOS timed
out enabling automation mode. Installation/launch is verified; physical UI
interaction assertions remain unverified. No device settings were changed.

![Scrollable device and latest-data rows on iPhone SE, using explicitly synthetic data](screenshots/telemetry-four-sensors-se.png)
