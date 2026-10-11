# Validation

## OSRM bike route geometry — 2026-10-11

Replaced the simulator's sparse straight-line Notion polygon with the full
76-point geometry from the user's OSRM Bike reference. The 1.189 km path is
cached in `tools/simulator/ilsan.geojson`, including source, bike profile,
attribution and request URL. Both simulator feeds and iOS layout/regression
fixtures use this file. Playback is offline; actual ride GPS is not sent to a
routing service. Real recorded routes still reflect accepted iPhone fixes.

An open route stops at the destination. Repeated playback returns along the
same path, with no straight closing chord or teammate jump between endpoints.
The explicit off-screen teammate phase remains 1.4 km away. Added authenticated
CLI `restart` for repeatable recording checks and attribution in Debug mode.

- Python simulator: 10 tests passed, including full geometry/endpoint checks,
  outbound/return continuity and heading, nearby teammate behavior at endpoints,
  the off-screen phase, restart, authenticated HTTP contracts and sensor phases.
- iPhone 15 Pro Max simulator: 71 tests executed, 68 passed, 3 expected skips,
  zero failures. The new shared-fixture test records one continuous open path
  through every geometry vertex, with the expected distance and speed.
- Live HTTP integration: all 4 tests passed with the corrected bike geometry.
- Physical iPhone: both existing simulation UI tests passed, including radar,
  telemetry failure/recovery, real-data isolation, saved-route recovery and
  banner layout across all tabs.
- iPhone SE layout test passed with live simulation enabled. Visually checked
  the attribution banner, Navigation controls and the complete route fixture
  on SE and iPhone 15 Pro Max sizes.
- Full physical-device playback and relaunch test passed in 264 seconds. The
  phone recorded 1.17 km after Start was tapped, finished the ride and restored
  the same route/distance after relaunch. Visually checked the continuous bike
  path, endpoint flags and expanded/minimized radar over the map.
- The first long replay was interrupted by a test-harness HTTP timeout near
  the end. The harness now waits the known travel time, then checks the actual
  endpoint and recorded distance, instead of polling beside the app throughout
  the ride. The complete rerun passed.
- Debug simulator/device and Release simulator builds succeeded.

Results retained locally:

- `/tmp/argos-bike-regression.xcresult`
- `/tmp/argos-bike-live-integration.xcresult`
- `/tmp/argos-bike-device-regression.xcresult`
- `/tmp/argos-bike-se-layout.xcresult`
- `/tmp/argos-bike-full-route-device-final.xcresult`

## Recorded route and sensor simulation — 2026-10-11

Navigation now prioritizes the map, with one compact row for speed, distance
and moving time. The traveled path has a six-point cyan stroke over a dark
outline, start/end flags, and a Route button that frames all recorded segments.
Finishing frames the route automatically. GPS outages, rejected fixes, pauses
and resumes leave separate segments rather than invented connecting lines.

The latest route and its metrics are stored in an atomic, protected local file
per Google account. Five-second checkpoints and Pause/Finish/background saves
preserve it across launches. An unfinished saved ride returns paused and can
resume after a fresh iPhone fix; a completed ride remains visible until the next
Start. Recovery never recounts totals. Only the latest route is retained;
earlier unsaved routes cannot be recovered. Force quitting can lose the last
few seconds of the route snapshot. All-rides aggregates remain independent.

Added a Python CLI that serves all currently active app sensor APIs: Pi GPS,
team GPS/sharing, UWB range, rear-radar targets/warnings, and fake iPhone GPS.
The ten Notion Scenario pins produce a synthetic 4.883 km Ilsan lap; radar and
UWB events are deterministic test additions. Controllable cases cover sensor
loss, stale/empty/dangerous radar, an off-screen teammate, and HTTP 503 outages.
No production database or Pi service was changed. Camera streaming remains
disabled and is not simulated. See [SIMULATION.md](SIMULATION.md) for commands.

Debug simulation requires explicit launch arguments/environment and real
Google authentication, displays an orange label, isolates preferences/totals/
routes from real rides, and leaves real Pi credentials untouched. Release has
no simulation mode. Fake location delivery validates app behavior, not physical
sensors, satellite reception or locked-screen Core Location delivery.

- Python simulator: 7 tests passed, covering the full lap, displacement limits,
  sensor consistency, all phases, real HTTP contracts, auth and sharing leases.
- iPhone 15 Pro Max simulator regression: 70 executed, 67 passed, 3 skipped,
  zero failures. Skips are one Google configuration case and the two opt-in
  HTTP integration cases. New tests cover saved route statistics/segments,
  account isolation, invalid/corrupt files, framing, checkpoints, paused
  recovery, safe resume, finished recovery and new-ride reset.
- Opt-in live HTTP integration: all 4 tests passed against the CLI. The actual
  Swift clients decoded the feeds; the actual phone tracker recorded distance,
  speed and a new segment after simulated GPS loss. Radar preserved the last
  danger frame when stale, then cleared on a valid empty frame.
- Layout checks passed on iPhone 15 Pro Max and iPhone SE. Inspected a clearly
  labeled full-lap route fixture and the Navigation screen. A separate SE run
  exercised the actual Debug simulation view and live feeds.
- Connected iPhone end-to-end test passed. It recorded a fake ride, checked
  orange teammate marker/edge direction, radar collapse/expand/stale/empty,
  each red/green telemetry transition and recovery from a Pi outage, and
  nonzero current/all-rides metrics. Paused and finished routes survived
  relaunch; real all-rides values matched the pre-simulation baseline.
- The first device attempt was interrupted while the test expected Telemetry;
  its recording shows Navigation instead, followed by a network timeout.
  A rerun completed. Screenshot review then exposed a simulation-label layout
  issue, addressed by placing the label inside each tab's content layout.
- Final device tab-layout test passed for Navigation, Telemetry, Metrics and
  Settings. Inspected the final Navigation and Telemetry screenshots: the label
  remains visible and no longer overlaps the content. The final Debug device
  build and Release simulator build both succeeded.

Results retained locally:

- `/tmp/argos-route-regression.xcresult`
- `/tmp/argos-route-live-integration.xcresult`
- `/tmp/argos-route-se-layout.xcresult`
- `/tmp/argos-route-simulation-se.xcresult`
- `/tmp/argos-route-device-final.xcresult`
- `/tmp/argos-simulation-tabs-final.xcresult`

## Current ride and all-rides metrics — 2026-10-11

Replaced the Metrics placeholder with Current ride and All rides summaries.
Each shows total distance in km, maximum speed, and average moving speed in
km/h. Values update from the same iPhone GPS accumulator used by Navigation;
missing speed measurements show a dash. Maximum speed includes only accepted
readings and survives pauses, signal loss, and Finish until a new ride starts.

All-rides totals include the current recording. Accepted distance/time deltas
and the maximum speed are saved locally under the signed-in Google user ID,
so restarting a ride or relaunching cannot add it twice. Average speed uses
summed distance divided by summed moving time, rather than an average of ride
averages. Signing into another account creates a separate tracker and store.
Only aggregates are persisted, not locations or routes. Earlier unsaved rides
cannot be recovered, and totals are not synchronized across devices.

- Full iPhone 15 Pro Max simulator suite: 62 executed, 61 passed, one
  configuration-dependent Google test skipped, zero failures. Tests cover
  maximum-speed filtering, inferred speed, pause/resume, repeated fixes and
  Finish, new rides, weighted overall averages, relaunch, account isolation,
  anonymous storage, and damaged saved totals.
- iPhone SE simulator layout check passed. Inspected labeled sample metrics
  on both simulator sizes and the empty Metrics screen on the actual iPhone.
  Compact screens can scroll to the remaining metrics.
- Physical iPhone UI test passed: both summaries expose all three readings
  and units, tab changes retain the screen, and relaunch retains all-rides
  values. Nonzero persistence is covered by the injected-location unit test;
  the physical device had no recorded totals during this check.
- Installed the signed app and opened Metrics on the connected iPhone. The
  Debug tab-selection argument still requires real Google authentication.

Simulator result:
`/tmp/argos-tabs-build/Logs/Test/Test-Argos-2026.10.11_15-14-17-+0900.xcresult`.
SE layout result:
`/tmp/argos-tabs-build/Logs/Test/Test-Argos-2026.10.11_15-15-48-+0900.xcresult`.
Device result:
`/tmp/argos-tabs-device-build/Logs/Test/Test-Argos-2026.10.11_15-14-18-+0900.xcresult`.

## Automatic GPS sharing without a toggle — 2026-10-11

Removed the Share my GPS switch from Settings. The app now always requests
sharing during the signed-in foreground session. Settings retains the sharing
status and teammate readings. Legacy `shareTeamGPS` preferences are removed
on initialization, so an old saved off choice cannot disable sharing after an
upgrade, relaunch, or Pi change.

Backgrounding, signing out, or changing Pi releases the current lease and
clears teammate data. Returning or relaunching automatically starts sharing
again. UWB Telemetry uses the automatically enabled team feed.

- Full iPhone 15 Pro Max simulator suite: 58 executed, 57 passed, one
  configuration-dependent Google test skipped, zero failures. The migration
  regression checks a saved false preference, relaunch, suspension, and Pi change.
- Both physical iPhone 15 Pro Max UI tests passed. Settings has no sharing
  switch; sharing starts without interaction and resumes after backgrounding
  and relaunch. Navigation and Telemetry remain accessible with four tabs.
- Installed the signed update and opened Settings on the connected iPhone.

Simulator result:
`/tmp/argos-tabs-build/Logs/Test/Test-Argos-2026.10.11_14-45-15-+0900.xcresult`.
Device result:
`/tmp/argos-tabs-device-build/Logs/Test/Test-Argos-2026.10.11_14-45-17-+0900.xcresult`.

## Telemetry sensor status tab — 2026-10-11

The tab order is Navigation, Metrics, Telemetry, Settings. Telemetry contains
GPS (Pi), UWB, and Rear Radar rows, each with a green light for a fresh valid
reading and a red light otherwise. The screen contains no diagnostic text;
VoiceOver exposes each sensor name and data availability.

Pi GPS and UWB reuse the existing signed-in session feeds and their three- and
eight-second freshness checks. UWB comes from the existing Team API, which
does not expose ranges while GPS sharing is off; Telemetry shows red rather
than changing that preference. Radar is checked independently while Telemetry
is visible and active, even when its Navigation panel is hidden. Leaving the
tab or backgrounding stops those radar requests. Switching Pi clears the radar
reading before polling the new selection. A retained stale radar frame never
produces a green light, while a fresh zero-target frame does.

- Full iPhone 15 Pro Max simulator suite: 58 executed, 57 passed, one
  configuration-dependent Google test skipped, zero failures. Expanded radar
  freshness assertions cover stale retained frames, request failures, stopping,
  and recovery with a fresh zero-target reading.
- iPhone SE simulator layout check passed with zero failures. The layout suite
  includes an explicitly labeled fixture with both green and red sensor lights.
- All three physical iPhone 15 Pro Max UI checks passed: Telemetry tab order,
  sensor accessibility values, background/foreground and tab transitions,
  preserving GPS sharing off; existing Settings/sharing lifecycle; and floating
  radar minimization, dragging, rotation, and visibility.
- Inspected the actual iPhone screen: Pi GPS and UWB were red with no fresh
  readings, and Rear Radar was green. Positive Pi GPS availability is covered
  by the existing GPS validation tests and labeled layout fixture.
- Installed the signed app and opened Telemetry on the connected iPhone. The
  Debug tab-selection argument does not bypass Google authentication.

Simulator result:
`/tmp/argos-tabs-build/Logs/Test/Test-Argos-2026.10.11_14-36-17-+0900.xcresult`.
SE layout result:
`/tmp/argos-tabs-build/Logs/Test/Test-Argos-2026.10.11_14-38-06-+0900.xcresult`.
Device result:
`/tmp/argos-tabs-device-build/Logs/Test/Test-Argos-2026.10.11_14-36-18-+0900.xcresult`.

## Retain rear radar during data dropouts — 2026-10-11

Removed the radar's status-text footer, including the alternating “No targets”
and “Unavailable” labels. Invalid, stale, disconnected, or failed responses
now leave the last validated radar frame in place, including targets, warning
colors, and scale. The original timestamp is retained. A fresh frame replaces
it normally, including a fresh empty frame clearing old targets.

The small dot is green for fresh data and gray otherwise, in both panel sizes.
The minimized icon stays the same. VoiceOver identifies retained readings as
stale. Before any valid reading, the lane and rider remain visible without
status text. Stopping polling or switching Pis still clears the retained frame.

- Full iPhone 15 Pro Max simulator suite: 58 executed, 57 passed, one
  configuration-dependent Google test skipped, zero failures.
- Three new model tests cover failed/stale/invalid response retention without
  refreshing the timestamp, recovery with zero targets, empty initial state,
  and clearing the retained frame when polling stops.
- Inspected labeled fresh/stale target fixtures and empty/unavailable fixtures.
  The stale target frame keeps the same markers and warning colors, and no
  status text appears below the lane.
- iPhone SE simulator layout passed after restarting the simulator. The first
  attempt could not create a window scene and stalled during test cleanup;
  the unchanged build passed after the restart.
- Physical iPhone 15 Pro Max radar UI test passed for tap-to-minimize, dragging,
  edge clamping, map gestures, rotation, visibility, and app lifecycle. Inspected
  the actual Navigation screenshot and installed the updated signed build.
  Retaining targets through a dropout was verified with tests and fixtures.

Simulator result:
`/tmp/argos-tabs-build/Logs/Test/Test-Argos-2026.10.11_14-18-35-+0900.xcresult`.
Final SE layout result:
`/tmp/argos-tabs-build/Logs/Test/Test-Argos-2026.10.11_14-23-00-+0900.xcresult`.
Device result:
`/tmp/argos-tabs-device-build/Logs/Test/Test-Argos-2026.10.11_14-18-35-+0900.xcresult`.

## Orange teammate position and directional edge glow — 2026-10-11

Removed the large Rider 2 GPS/UWB card from Navigation. Detailed readings stay
in Settings. Navigation now shows a small orange marker and rider name. Fresh
GPS from both Pis supplies the bearing, and a fresh UWB radio-to-radio range
sets the approximate distance from the local Pi. Missing local GPS or UWB falls
back to the peer GPS fix. Near-coincident GPS fixes do not supply a bearing;
valid measured zero ranges are retained.

An off-screen rider produces a localized orange glow where the direction to
that rider intersects the map edge. It follows map panning and heading. There
is no full-map border glow: without a fresh peer GPS position, both marker and
glow stay hidden. A scalar UWB range alone never invents a direction. The overlay
does not consume map or floating-radar gestures.

- Full iPhone 15 Pro Max simulator suite: 55 executed, 54 passed, one
  configuration-dependent Google test skipped, zero failures. Seven new tests
  cover GPS/UWB estimation, stale and missing sources, measured zero, coincident
  fixes, antimeridian wrapping, all four edges/corners, map heading, and hiding
  the glow when direction is unavailable.
- Visually inspected labeled map fixtures: orange GPS/UWB marker, localized
  off-screen glow, and no glow when GPS is unavailable.
- Final iPhone SE simulator layout check passed with zero failures.
- Physical iPhone 15 Pro Max sharing UI test passed: distance stays in Settings,
  the large Navigation card is absent, sharing off removes teammate indicators,
  and the saved preference survives backgrounding and relaunch.
- The floating/minimizable radar UI regression also passed during this change,
  including dragging, rotation, and map interaction.
- The connected phone had no fresh peer GPS during validation. Real peer
  positioning still needs an outdoor field check; positive position/glow states
  were verified using labeled fixtures. The updated signed app is installed.

Full simulator result:
`/tmp/argos-tabs-build/Logs/Test/Test-Argos-2026.10.11_14-07-02-+0900.xcresult`.
Final SE layout result:
`/tmp/argos-tabs-build/Logs/Test/Test-Argos-2026.10.11_14-08-17-+0900.xcresult`.
Final sharing device result:
`/tmp/argos-tabs-device-build/Logs/Test/Test-Argos-2026.10.11_14-07-03-+0900.xcresult`.
Radar regression result:
`/tmp/argos-tabs-device-build/Logs/Test/Test-Argos-2026.10.11_14-01-47-+0900.xcresult`.

## Floating, minimizable rear radar — 2026-10-11

Tapping the Navigation radar now switches between its existing square panel
and a radar icon with one-quarter of the width and height (one-sixteenth of
the area). The full-screen radar sheet and target-list view are removed.
Either size can be dragged, with bounds that keep it inside the map and clear
of GPS status and map controls. Short landscape maps place the radar beside
the GPS status. Position and size survive hiding/showing, tab changes, and
backgrounding in the current session; a new launch starts expanded at the
top right. The existing show/hide preference still persists across launches.

Minimizing leaves polling active. The small icon retains the current warning
color and uses a crossed-out gray symbol for unavailable readings. VoiceOver
exposes the radar status, size toggle, and four movement actions. The visible
miniature can be smaller on small screens while retaining a 44-point touch area.

- Full iPhone 15 Pro Max simulator suite: 48 executed, 47 passed, one
  configuration-dependent Google test skipped, zero failures.
- Final iPhone SE simulator checks: layout and four bounds/size tests passed.
- Physical iPhone 15 Pro Max UI test passed: 176-to-44-point tap toggle,
  dragging both sizes without panning the map, edge clamping, expansion at a
  corner, map interaction, visibility preference, tab/background transitions,
  landscape rotation, and relaunch. Inspected expanded, floating, miniature,
  landscape, and labeled warning/unavailable fixture screenshots.
- The connected phone displayed fresh zero-target radar readings. Moving
  targets and warning colors were checked with labeled fixtures, not a field test.

Full simulator result:
`/tmp/argos-tabs-build/Logs/Test/Test-Argos-2026.10.11_13-34-59-+0900.xcresult`.
Final SE layout and bounds result:
`/tmp/argos-tabs-build/Logs/Test/Test-Argos-2026.10.11_13-39-58-+0900.xcresult`.
Final device result:
`/tmp/argos-tabs-device-build/Logs/Test/Test-Argos-2026.10.11_13-45-12-+0900.xcresult`.

## Rear radar picture-in-picture on Navigation — 2026-10-11

The `feature/merge-navigation-optics` branch merges Optics into Navigation.
The tab bar now contains Navigation, Metrics, and Settings. The radar button
beside the recenter arrow toggles a square panel over the map. Visibility
defaults off and persists across launches. Tapping the panel opens the full
radar lane and target list using the same polling model.

Polling runs only while radar is shown and Navigation is active. Hiding it,
switching tabs, and backgrounding stop polling and discard readings. Selecting
another Pi restarts the connection. The panel retains the existing validation,
two-second freshness limit, target placement, and warning colors. Unavailable
readings never render as clear-road data.

- iPhone 15 Pro Max simulator: 44 tests executed, 43 passed, one Google
  configuration test skipped, zero failures.
- iPhone SE simulator: layout check passed. Inspected both phone sizes and
  labeled simulated approaching-target/stale-data fixtures.
- Physical iPhone 15 Pro Max: radar UI test passed for square dimensions,
  show/hide, full details, map recentering and dragging, tab changes,
  background/foreground transitions, and saved on/off choices after relaunch.
- The existing physical GPS sharing test also passed with the three-tab layout.
- The Pi reported its ESP32 disconnected during the device check. The panel
  and detail view displayed unavailable; live moving targets were verified
  only as explicitly labeled test fixtures, not as a hardware field test.

Screenshot: [Navigation radar panel](screenshots/navigation-radar-pip-15-pro-max.png).
Simulator result:
`/tmp/argos-tabs-build/Logs/Test/Test-Argos-2026.10.11_13-00-05-+0900.xcresult`.
SE layout result:
`/tmp/argos-tabs-build/Logs/Test/Test-Argos-2026.10.11_13-01-36-+0900.xcresult`.
Final radar device result:
`/tmp/argos-tabs-device-build/Logs/Test/Test-Argos-2026.10.11_13-06-35-+0900.xcresult`.
GPS sharing device result (the TeamUITests test passed):
`/tmp/argos-tabs-device-build/Logs/Test/Test-Argos-2026.10.11_13-00-53-+0900.xcresult`.

The branch carries the existing iPhone GPS edits in a separate baseline commit;
the original checkout remains unchanged. Xcode stalled in NSFileCoordinator
while reading the Dropbox project after regeneration. Builds used an exact
local copy at `/tmp/argos-navigation-build-source`, with the existing ignored
local signing configuration. Source edits remain in the feature worktree.

## GPS sharing in Settings and interface text cleanup — 2026-10-11

The signed-in tab bar now contains Navigation, Optics, Metrics, and Settings.
Settings contains the GPS sharing switch, sharing status, and team members.
Sharing defaults on and remembers a manual off/on choice across relaunches,
background/foreground transitions, and Pi changes. Backgrounding still releases
the sharing lease; returning resumes the saved preference. Navigation retains
teammate markers and UWB distance cards.

Removed the explanatory GPS/Pi, map, ride-finish, and radar notes and replaced
the Metrics future-update copy with a concise empty state. Connection errors,
GPS availability, permissions, and ride controls remain visible when needed.

- Simulator suite: 44 tests executed, 43 passed, one configuration-dependent
  Google test skipped, zero failures. Inspected the Navigation, Settings, and
  Optics layout screenshots.
- Signed build installed on the connected iPhone 15 Pro Max. The physical UI
  test verified four tabs with no Team tab, GPS sharing in Settings, a teammate
  card on Navigation, and the sharing preference after backgrounding and
  relaunching. The UI test passed with zero failures.
- The first device build encountered a revoked development certificate. Xcode
  automatic provisioning refreshed signing and the subsequent build and test
  succeeded. Test targets used the existing development team via a command-line
  override; project signing settings were not changed.
- Rider 2 GPS and UWB readings were unavailable during this check; the app
  displayed that state explicitly. This does not validate a live peer GPS fix.

Simulator result:
`/tmp/argos-tabs-build/Logs/Test/Test-Argos-2026.10.11_12-43-12-+0900.xcresult`.
Device result:
`/tmp/argos-tabs-device-build/Logs/Test/Test-Argos-2026.10.11_12-44-48-+0900.xcresult`.

## Settings: Pi address and verified connection — 2026-10-10

Settings now contains a MagicDNS/IPv4/IPv6 field, a separate secure API-token
field, Connect Pi, and a gray/amber/green status light with text. Connect Pi
first authenticates against `/v1/state` and decodes the response; only a
successful request saves the choice and sets connected state. Input edits
cancel pending attempts and remove confirmation. Polling clears connected
state on failures; unavailable GPS/camera/radar does not imply a network error.

Pi choices are stored by normalized Google email, with the user's requested
Rider 1/Rider 2 defaults. Unknown accounts inherit neither default nor previous
global settings. Camera and radar follow the selected Pi. Credentials remain
in Keychain, with exact known IP/MagicDNS aliases for existing provisioning;
editing to an unrelated host never copies the previous token into the form.

All 17 targeted simulator tests passed, covering both IP formats, short/full
MagicDNS names, malformed input rejection, account isolation, known credential
aliases, camera endpoints/redirects, and existing GPS freshness/ride behavior.
A physical iPhone 15 Pro Max UI test tapped Connect Pi and observed Pi connected;
its retained screenshot confirms the green indicator and a separate waiting-for-
GPS message. Signed device builds passed. IPv6 parsing is tested, but no live
IPv6-only connection is claimed. The `--pi-settings` Debug argument selects the
Settings tab only after normal Google authentication.

The iPhone 14 Pro UI runner timed out enabling automation mode before executing
the test. This is not recorded as an app connectivity failure or a passing
hardware check. The updated app is installed for manual Settings verification.

## Switch back to Tailscale — 2026-10-10

Built and installed the signed update on both physical iPhones. Added narrowly
scoped HTTP exceptions for the two Pi Tailscale IPv4 addresses and Rider 2's
full Tailscale hostname; removed the Cloudflare Mesh IP exception and connection
guidance. Provisioned the iPhone 15 Pro Max for `pi0805` (`100.64.10.1`) and
the iPhone 14 Pro for `pi2304` (`100.64.10.2`) over paired USB, with separate
Pi API tokens and camera viewer passwords. Temporary Mac provisioning files
were deleted; phone files import into Keychain on opening the relevant views.

Installed the standard GPS API and pinned MediaMTX relay on Rider 2. Its API
binds only to its Tailscale IPv4 address. User lingering was already enabled.
Both Pis' authenticated `/v1/state` endpoints returned 200 from the Mac over
Tailscale, and anonymous reads returned 401. WARP is inactive and disabled on
both Pis. Rider 1's Mesh firewall exceptions and the three Argos Cloudflare
Gateway allow rules were disabled; the Mesh block was retained.

Neither Pi currently publishes camera video. Rider 1's earlier temporary webcam
test expired. Rider 2 has no configured logger source at `~/gps-sensor/data`,
so its API explicitly reports an unavailable source and no valid GPS fix.
Tailscale installation was confirmed on both phones and the client opened on
each. Enrollment/connection is still pending; both phones need connected
Tailscale sessions before end-to-end validation. Earlier live
camera/radar results below do not establish current phone connectivity.

## Camera over Cloudflare Mesh — 2026-10-10

Built and installed the signed app, updated the camera connection guidance,
and provisioned `http://100.96.0.2:8889/camera/whep` with the existing viewer
credential through the one-use USB import. Added a scoped administrator Gateway
rule and three interface/port-specific Pi firewall exceptions; MediaMTX now
advertises CloudflareWARP alongside existing interfaces. Anonymous WHEP through
Mesh returned HTTP 401. No public tunnel or publishing permission was added.

Verified on the physical iPhone with Cloudflare One connected: camera Live at
1280×720 and simultaneous fresh rear radar (`ok`, sequence 2789, zero targets).
To distinguish video from signaling, temporarily excluded the relay's direct
LAN traffic to the phone and reconnected. The established WebRTC session used
the phone's Mesh address `100.96.0.3`; decoded frame count rose from 43 to 911
over 29 seconds (about 30 fps). Thus media, not only WHEP, traversed Cloudflare.
Temporary test blocks were removed; the three permanent camera rules were
verified after a service restart. No packet payloads or camera frames were saved.

The USB publisher remains a one-hour transient test, restarted at 15:12 KST
(expires approximately 16:12 KST). It is not enabled at boot. A Pi reboot and
cellular handover were not tested in this check.

## Persistent rear-view lane — 2026-10-10

The rear-view lane and rider marker now remain visible when readings are missing,
stale or disconnected. The unavailable status remains explicit; target markers
and warning illumination still require fresh data. The signed device build
succeeded and was installed on the physical iPhone.

## Reference-style rear view — 2026-10-10

Replaced the circular radar plot with a vertical, tapered rear-view lane based
on the user's reference. The blue rider marker is at the top; sensor distance
places targets farther down and sensor bearing places them left/right without
mirroring. White vehicle-shaped symbols represent unclassified radar targets.
Approaching targets receive warning-colored halos and badges, and the lane edges
reflect the current warning. No predicted motion or vehicle classification is
added. Existing freshness checks and target rows remain in place.

Signed iPhone build and installation succeeded; opened Optics for testing.
All seven targeted radar/layout tests passed. Visually checked a clearly labeled
simulated layout with left/right, near/far, approaching and receding targets:
`screenshots/rear-lane-sample-15-pro-max.png`. The fixture exists only in the test
bundle; it is never injected into live radar readings. Actual multi-target
placement and warnings remain subject to sensor field testing.

## Optics and rear radar — 2026-10-10

Renamed Camera Streaming to Optics and added the ESP32 rear radar below the
camera. The card includes a rear-oriented position plot and numbered target rows
with distance, speed, direction and bearing. Targets and approach status require
fresh validated data; stale, missing, disconnected and malformed readings cannot
become a clear-road indication. Polling runs only while Optics is active.

Added an authenticated `/v1/rear-radar` bridge to the existing Pi API, leaving the
BLE receiver on loopback 8768. Verified live ESP32 packets on the Pi, an HTTP 401
for anonymous access, and a fresh authenticated zero-target snapshot (sequence
891, age 0.315 seconds). The Pi API service restarted successfully after deployment.

Checks: all 28 Python API tests passed. The iPhone simulator suite executed 30
tests: 29 passed, one Google-configuration test skipped, zero failures. New radar
checks cover fresh zero-target data, approach/bearing decoding, effective sample
age including request transit, invalid ranges, missing sensor states, and target
count consistency. Reviewed the unavailable-state Optics layout screenshot at
`screenshots/optics-unavailable-15-pro-max.png`.

The signed device build succeeded and installed on the physical iPhone after one
USB installation timeout and a successful retry. Mac Tailscale DNS was temporarily
unavailable; the deployed Pi API was verified over its known LAN address.
Opened Optics on the phone and retrieved its diagnostic report: status `ok`,
fresh `true`, ESP32 sequence 908 and zero targets. This confirms the complete
ESP32 → Pi → authenticated API → iPhone path. Moving-target geometry and real
approach warning behavior still require a field test with detected targets.
The same launch also decoded 645 camera frames at 1280×720 while the radar view
was active, confirming both data sources run together in Optics.

## Live camera streaming — 2026-10-10

Implemented the native WebRTC/WHEP receiver in Camera Streaming, pinned to
WebRTC 154.0.0. Viewer credentials are saved in Keychain; redirects are refused
and session cleanup only sends credentials to the original origin. The player
reports Live only after receiving decoded frames, handles startup/stall errors,
offers manual retry and closes its session when leaving the tab/backgrounding.

Physical iPhone validation: the signed build installed and launched successfully.
The private one-time viewer provisioning file was imported and removed (the app's
Documents folder contains only the health report). The Pi reported a connected
authenticated WebRTC reader and the phone reported 269 decoded 1280×720 frames.
The user confirmed live video works. No camera images were saved. The Pi USB
webcam publisher is a transient one-hour test service, not enabled at boot.

Simulator suite: 24 tests executed, 23 passed, one configuration-dependent test
skipped, zero failures. Includes camera endpoint validation, same-origin session
cleanup checks, existing GPS/ride regressions and screen layouts. Fixed a layout
test startup race by waiting for SwiftUI's window scene before hosting views.
The first run failed only on that missing-window-scene race; the final complete
suite passed. Reconnect after real network loss and prolonged streaming remain
field checks, and no measured camera-to-screen latency is claimed.

## Metrics tab — 2026-10-10

Added Metrics between Camera Streaming and Settings, showing a “Metrics coming
soon” placeholder with no data or calculation logic. The signed iPhone build
succeeded and was installed on `kafka-iphone` for user testing. The earlier
simulator test results below predate this additional tab.

## Post-login tabs — 2026-10-10

Added native Navigation, Camera Streaming and Settings tabs after real Google
sign-in. The signed-in container owns the Pi tracker so changing tabs does not
stop foreground polling or discard the current ride. Settings contains Pi
connection and sign-out, retaining the active/paused ride restrictions. Camera
Streaming displays a setup state; actual video playback is not integrated.

Simulator build and unit/layout suite succeeded on Argos iPhone 15 Pro Max
(iOS 27.0): 22 tests executed, 21 passed, one skipped, zero failures. Visually
checked the navigation tab bar below the ride controls and the camera/settings
layouts. Screenshot: `screenshots/navigation-tabs-15-pro-max.png`.
The simulator has no valid Pi API token, so these checks do not verify live GPS
or camera streaming. The signed device build subsequently succeeded and was
installed on the connected physical iPhone 15 Pro Max (`kafka-iphone`) for user
testing. Live GPS and video playback remain unverified by this deployment.

## Earlier validation — 2026-10-08

## Tailscale connection update

Rebuilt and installed with an ATS HTTP exception scoped to
`pi0805.example-tailnet.ts.net`, then provisioned the iPhone to use that hostname on
port 8766. The app imported the endpoint and token and removed the one-use
provisioning file. The API responds successfully over this Tailscale endpoint
from the Mac. The Pi reports peer `iphone-15max` offline, so successful requests
from the physical iPhone remain unverified. GPS samples are fresh but still
have no satellite fix. Shared Wi-Fi is unnecessary when both Tailscale clients
are connected and their access rules permit the API connection.

## Raspberry Pi GPS update

The Pi now supplies both map positioning and ride measurements. The app no
longer requests iPhone Location Services. Local Network permission, an endpoint,
and a Keychain-stored API token are required. The earlier location sections below
describe superseded builds.

All 19 unit/layout tests passed on the iPhone 15 Pro Max simulator, with zero
failures or runtime warnings; see `pi-gps-tests.json`. Coverage includes freshness,
replay rejection, archive catch-up, duplicate readings, invalid fixes, segment
changes, missing speed, pause/resume, database replacement, pagination validation,
and exclusion of samples recorded before Start.

The signed device build succeeded and was installed on the connected iPhone 15
Pro Max. The phone shows the authenticated riding screen. Its API token was
provisioned through USB, imported into Keychain, and the provisioning file was
removed from the app's Documents folder.

Live hardware check: the Pi detects the u-blox USB receiver at `/dev/ttyACM0`.
Both `gps-sensor.service` and `argos-gps-api.service` are active. The API supplies
fresh GPS-mode samples, but the receiver reports zero satellites and no valid
fix. The iPhone's requests to `pi0805.local:8766` time out. The Pi is on Wi-Fi
`kcci603_5G` (10.10.16.210) and Ethernet (192.168.2.3); a reachable shared network
and a satellite fix remain necessary before end-to-end riding verification.
No real movement, recentering, or background catch-up on hardware is claimed.

## Location origin update

The riding screen now requests When In Use permission on opening and uses a
separate current-location value to center the map before Start. Foreground map
updates never accumulate ride metrics. Backgrounding stops those updates unless
a ride is recording. The location arrow retries locating; returning from Settings
recovers the map after permission is granted. Pause/Finish leave foreground map
positioning available while ending background recording.

The updated iPhone device build succeeded. All 15 targeted location-state and
ride-calculation tests passed on the iPhone 15 Pro Max simulator; result summary:
`location-origin-tests.json`. This includes four new tests for pre-Start origin,
foreground/background transitions, denial recovery, and stale/late location events.
The initial validation below describes the earlier build.

## Initial build

Built and tested with Xcode 27.0 (27A266a), iOS 27.0 simulator. Deployment target:
iOS 17.0. Physical-device signing was disabled for the simulator build.

| Destination | Checks | Result |
| --- | --- | --- |
| iPhone 15 Pro Max, 430 × 932 pt | Full suite: 15 unit/layout tests + 1 UI test | 16 passed, 0 failures |
| iPhone SE (3rd generation), 375 × 667 pt | Layout rendering + welcome UI test | 2 passed, 0 failures |

Machine-readable result summaries: `iphone-15-pro-max-tests.json` and
`iphone-se-tests.json`. The final suites report no runtime warnings.

Verified:

- Original Figma welcome image loads from the asset catalog; crop/gradient and
  text/button placement were visually compared with frame 3:733.
- JetBrains Mono loads from the bundled font, and the riding metric panel matches
  frame 10:402's layout. Native safe areas replace its drawn system bars.
- Both bottom buttons use the shared 56-point style. UI automation measured the
  welcome button at 56 points and checked horizontal and bottom clearance.
- Live Apple map tiles render in the riding layout; map imagery is never a Figma
  screenshot. Apple's muted dark rendering is bluer than the reference basemap.
- Calculations: moving distance/time/average, stationary jitter, GPS jumps, poor
  accuracy, stale/out-of-order fixes, pause gaps and missing speed.
- Permission state transitions: Start waits for permission; grant begins updates;
  denial stays idle; Settings grant needs retry; pause/finish/revocation stop updates;
  cached pre-Start locations are excluded. These use a location-service test double.
- Missing Google client ID and mismatched callback schemes are rejected. The
  unconfigured app remains signed out after restoration/sign-in attempts. UI
  automation tapped Continue, checked the error, dismissed it and confirmed that
  the Start button was not reachable.

Screenshots in `screenshots/`: `welcome-running.png` captures the running app,
including the native status bar. The remaining welcome/riding screenshots come
from XCTest-hosted views on each simulator, so system bars are not captured. The
riding view is rendered directly for layout testing, with no authentication mock
and no authentication-bypass launch argument in the app.

Still requires user configuration/device verification:

- Real Google OAuth, cancellation, Keychain restoration and sign-out against the
  user's Google project. No OAuth client ID was supplied during implementation.
- The system location permission prompt and outdoor GPS accuracy on an iPhone,
  including background/locked-phone recording and reduced accuracy.
- iOS 17 hardware/runtime validation; only the installed iOS 27 runtime was used.

Ride history is intentionally not implemented: measurements persist only in memory
for the current app session. The README documents the complete setup and field
verification steps.

## Team tab — 2026-10-10

- Added Team first, then Navigation, Optics, Metrics, Settings.
- Existing simulator suite: 34 tests, one configuration-dependent skip, no
  failures; Team freshness/off-state tests: two additional passes.
- Real signed-in Rider 1 iPhone: Team toggle on, Navigation transition, return to
  Team retaining sharing, toggle off all passed. Screenshot attached to
  `/tmp/argos-tabs-device-build/Logs/Test/Test-Argos-2026.10.10_20-18-51-+0900.xcresult`.
- Device test initially tapped the encompassing SwiftUI row; targeting the child
  switch resolved the test interaction. No authentication bypass was added.
- Signed build installed on both connected iPhones; Rider 2 app launched.
- Both deployed Pi Team APIs accepted opt-in/off and exchanged authenticated peer
  status. GPSD supplies Team fixes directly, avoiding obsolete import paths.
- No current outdoor GPS fix on either Pi: real teammate map positioning remains
  a field check. Invalid, stale and missing positions were rejected in tests.

## iPhone GPS reorientation — 2026-10-10

- Navigation arrow now selects MapKit's iPhone user-location/heading mode and
  shows the native phone position marker. Pi updates cannot overwrite this mode.
- Signed device build succeeded. Hardware UI check passed on Rider 1: arrow
  enables heading follow, a map swipe pauses it, a second tap restores it.
  Result: `/tmp/argos-tabs-device-build/Logs/Test/Test-Argos-2026.10.10_20-28-25-+0900.xcresult`.
- Screenshot visually confirms the live phone marker and a map rotated toward
  east. Permission handling offers iOS Settings if access is denied.
- Initial test identifier propagation was corrected by scoping rideMap to the
  map before overlays. A subsequent run lost its first tap during a SpringBoard
  interruption; rerunning the unchanged build passed the complete check.
- Latest signed build installed on both connected phones. Physical movement and
  compass calibration can now be checked by the riders.

## Team UWB distance — 2026-10-10

- Navigation teammate marker labels and the persistent teammate card now show
  fresh UWB distance independently of GPS availability. Team displays the same
  reading. Selecting a card centers on an available teammate GPS fix.
- 38 GPS API tests passed, including four SQLite range tests. Three targeted
  iOS Team/UWB tests passed for source independence, zero and stale handling.
- Connected Rider 1 iPhone UI test passed: enable Team, view Navigation teammate
  distance card, return and disable sharing. Screenshot was visually checked.
  Result: `/tmp/argos-tabs-device-build/Logs/Test/Test-Argos-2026.10.10_20-38-42-+0900.xcresult`.
- Both deployed Pi APIs read their actual recorder database and expected radio
  ID; both currently report no saved ranges. The device correctly displayed
  `No recent UWB data`. Live RF range display remains a hardware field check.
- Only the connected iPhone 15 Pro Max was tested and installed for this change,
  per the user's instruction. The disconnected iPhone 14 Pro was not updated.

## Radar-only Optics — 2026-10-10

- Removed the camera surface, stream controls, connection sheet, and player
  lifecycle from Optics. Opening the tab starts only rear radar polling.
- The radar lane remains visible without readings; its existing freshness and
  unavailable-state behavior is preserved.
- Signed device build succeeded. Installed and launched the update on both
  connected devices: iPhone 15 Pro Max and iPhone 14 Pro, opening Optics through
  the existing debug tab-selection argument.
- Existing simulator layout test passed; the exported Optics screenshot was
  visually checked and shows the radar lane with no camera section.
  Result: `/tmp/argos-tabs-build/Logs/Test/Test-Argos-2026.10.10_20-51-01-+0900.xcresult`.
