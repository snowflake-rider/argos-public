# Argos iOS

[한국어](README.md) · **English**

Native SwiftUI + MapKit app for iOS 17 and later, with real Google sign-in.
The signed-in tabs are **Navigation**, **History**, **Metrics**, **Telemetry**, and
**Settings**, in that order.

- Pi GPS sharing over Tailscale starts automatically. With location access,
  the open app also shares your iPhone position with your teammate through
  the Argos server, including outside a ride. Settings explains both paths.
- Navigation uses orange teammate markers and edge glows, with GPS direction
  and fresh UWB radio-to-radio distance for approximate positioning.
  Its arrow follows the iPhone's GPS and compass heading.
- The recorded route is a prominent cyan trail with start/end flags. **Route**
  fits the whole ride on the map, and the latest ride survives relaunch.
- Navigation can show rear radar in a square picture-in-picture panel.
- History lists completed server sessions and replays their saved routes by time.
- Telemetry separates device status from latest data for GPS, UWB, LoRa, and Rear Radar.
- Metrics shows total distance, maximum speed, and average speed for the current
  ride and all recorded rides. Navigation's ride controls use the iPhone's GPS.
- Settings accepts Pi MagicDNS, IPv4, or IPv6 and confirms authenticated access.

## Run in Xcode

Paths below are relative to `apps/ios/` in the [Argos repository](../../README.en.md).

1. Open **Argos.xcodeproj** and select **Argos**. Allow Swift packages to resolve.
   GoogleSignIn 10.0.0 is pinned; Firebase and CocoaPods are not needed.
2. Copy `Configuration/Local.example.xcconfig` to `Configuration/Local.xcconfig`.
   Supply your Apple team, bundle identifier, Google iOS client ID and reversed
   client ID. The OAuth iOS client's bundle identifier must match the app exactly.
3. Select your iPhone, enable Developer Mode and press **⌘R**.
4. Tap **Continue with Google** and complete the real sign-in. Cancellation/errors
   remain on Welcome. Previous Google sessions restore through the SDK/Keychain.
5. Allow **Local Network** access when Argos connects to the Pi.
6. Open **Settings** to enter your Pi address/token and tap **Connect Pi**, or sign out
   from the Settings tab after finishing a ride.
7. Tap the Navigation arrow to use iPhone GPS and compass; allow location access
   when prompted. A fresh **iPhone** fix is required to **Start** a ride.
   Use **Pause → Resume** or **Finish** for the PostgreSQL ride session.

To test without sensor hardware, run the workspace's `argos-sensor-sim`
(`../../tools/sensor-sim`) and see [the simulation guide](docs/SIMULATION.en.md).

## Raspberry Pi connection

The app reads each Pi's UDP sensor feed. Team position sharing additionally
uses the small authenticated `devices/pi-gps-api/` service on that Pi.

In **Settings → Raspberry Pi**, enter a Tailscale **MagicDNS name, IPv4 or
IPv6 address**, then tap **Connect Pi**. A short name such as `pi2305` expands
to `pi2305.example-tailnet.ts.net`. Full MagicDNS names from other shared tailnets
are accepted. Enter IP addresses without a port; IPv6 brackets are optional.
Argos uses API port 8766 automatically.

The **Sensor feed** indicator turns green after a fresh GPS datagram arrives
from the selected Pi. The receiver can report even while waiting for a fix.
Continued silence clears the connected state. **Connect Pi** also verifies a
nonblank API token with a read-only `GET /v1/team`. The app saves the selection
and token only after both checks succeed. A typo or an unavailable Pi leaves
the previous settings intact. Saving a replacement token restarts team polling
even if the address stays the same. **Pi team access** shows the sharing status.

Initial defaults for the two registered riders:

| Google account | Default MagicDNS |
| --- | --- |
| `rider1@example.com` | `pi0805.example-tailnet.ts.net` |
| `rider2@example.com` | `pi2305.example-tailnet.ts.net` |

These are editable connection defaults, not server authorization rules. Other
Google accounts must select a Pi explicitly; they never inherit the previous
account's selection. Tailscale sharing/grants and per-Pi API credentials enforce
access. Keep Tailscale connected on the phone and Pi. For a Pi shared from another tailnet, the app initiates a UDP connection
to Pi port 8771 and keeps it open with one-byte packets. The Pi accepts a new
return port only from its configured phone IP and replies with the existing
sensor datagrams. Both the app and the Pi need this transport update; the
original push listener on phone port 8770 remains for older same-tailnet Pis.

The Pi API token is stored at `~/.config/argos-gps/api-token` on its Pi and in the
iPhone Keychain. Tokens do not follow edits to an unrelated Pi address. Existing
credentials for the two known Tailscale IPv4 addresses can be reused with their
matching MagicDNS/IPv6 names. Changing phones still requires credential
provisioning; signing in does not download secrets.

HTTP exceptions are limited to Tailscale `ts.net` hostnames, its IPv4/IPv6 ranges
and private LAN ranges; no global arbitrary-load exception is enabled. Public
numeric IPs are not an intended connection path for this private prototype.
The Pi must run `argos-sensor-stream` and GPSD for fresh sensor data. The app continues
to report missing/stale feeds explicitly.

Argos reads the Pi's position about once per second: from its UDP feed, or from
the local simulator's `/v1/state`. A usable live marker requires valid
coordinates, a valid fix and a sample no older than three seconds (including
time since it arrived). Stale or offline states never become a fake Pi position. Tapping the arrow explicitly selects
iPhone GPS for the map; it does not supply Pi ride measurements.
Before the first fix, the camera shows the reference Seoul area with an explicit
waiting/connection message. Its camera center is not presented as your location.

The installed development app also supports one-time USB provisioning: place
`PiConnection.json` (`address` and `token`) in its Documents container with
`devicectl device copy to`. On opening the riding screen it saves the token in
Keychain, saves the Pi address for the signed-in account, and deletes the
provisioning file. Provision pi2305 with its own token; pi2304 credentials are
not reused for the replacement device. Never bundle or commit this file.
The connected iPhone is provisioned this way so no API token is embedded in the app.

## Telemetry

Telemetry shows **Device** and **Latest data** separately for GPS, UWB, LoRa
and Rear Radar. A connected device can still be waiting for measurements.

| Sensor | Device | Latest data |
| --- | --- | --- |
| GPS | Receiver reporting to the Pi, independently of a fix | Fix acquired / waiting for satellites, with satellite count when available |
| UWB | USB adapter delivering ranges in the last fifteen seconds | Distance and actual last receipt time |
| LoRa | One-way link. Rider 2's Pi listens: verified by a fresh packet from the peer. Rider 1's Pi sends: verified by its radio's last accepted send | Rider 2: peer connected and last incoming packet time. Rider 1: sending position and last send time |
| Rear Radar | BLE connection and radar presence | Target count, including zero, and last frame time |

Green means a verified connection/response or live data, amber means waiting or
stale, red means a detected disconnection, and gray means status is unknown.
Each GPS report or sensor receipt includes relative age and an absolute date/time in the phone's
local timezone. A newer datagram never changes an older receipt timestamp. Previous values
remain visible during an outage with explicit stale/unavailable status; cached
values are cleared when the selected Pi or credentials change.

Telemetry reads the selected Pi's UDP feed on port 8770, the datagrams
`argos-sensor-stream` pushes for GPS, UWB, radar and LoRa. Opening this screen
does not enable web sharing or call a Pi API route. A malformed or missing sensor does
not hide the others. The screen reads the feed while visible and active,
independently of team sharing and the Navigation radar panel. Freshness limits
are three seconds for GPS data, eight for UWB, fifteen for LoRa, and two for
radar, including transit and display time. Six seconds without any datagram
marks the Pi unavailable. A no-fix report alone does not prove the GPS receiver
is present. The local simulator sends the same datagrams. See [contract and validation](docs/TELEMETRY.en.md).
VoiceOver exposes device and latest-data status separately for each sensor.

### Optional web dashboard sharing

**Settings → Web dashboard → Share live sensors** is off by default. Each
Google account has its own preference on this iPhone. When enabled, Argos
shares UWB distance, rear radar target count and LoRa link status about once
a second while the app is active, on any tab, even outside a ride. Only the
signed-in rider's registered Pi can supply these readings. Both the configured
address and the source of the UDP packets must match that Pi. Simulated feeds
and iOS Simulator cannot publish.

Switching the toggle off, leaving the app or signing out stops uploads. The
dashboard hides expired values automatically. The phone skips missed updates
and keeps no retry queue. This setting does not change GPS sharing, ride
recording or local radar alerts. See [the fields shared](docs/TELEMETRY.en.md#web-dashboard).

## Navigation: rear radar picture-in-picture

Tap the radar button beside the map's recenter arrow to show or hide a small
square rear-view panel. Visibility defaults off and is remembered on this phone.
The panel stays over the map and scales down on smaller screens. Tap it to
minimize to one-quarter of its width and height (one-sixteenth of the area),
then tap the icon to restore it. Drag either size to reposition it within the
map, clear of the status and bottom controls. Size and position stay in place
while switching tabs or hiding and showing the panel; a new launch starts
expanded at the top right. The full-screen radar view has been removed.
Navigation now includes the former Optics view, so there is no separate Optics
tab. Ride controls, map interaction, and teammate indicators remain available.

Camera streaming has been removed; the app has no camera player or WebRTC
dependency. The radar lane
retains its last valid frame during a data dropout. The small connection dot
turns gray until fresh readings return; there are no status text tags.

### Rear radar

**Rear radar** shows a live plot from the LD2451 → ESP32 BLE → Pi receiver.
In the plot, the rider is
at the top of a vertical rear-view lane: nearer targets appear toward the top,
farther targets lower down, and negative angles remain on the rider's left.
Vehicle-shaped markers are schematic sensor targets, not vehicle classifications.
The road does not represent detected lanes. Horizontal placement follows bearing;
angles beyond ±90° stay at the respective edge.
Numbered markers identify targets within the current frame, not persistent
target identities. The distance scale expands in 50 m increments to include every target.
Approaching targets have yellow/orange/red warning halos and badges; the lane
edges reflect the most severe approach warning. Empty fresh readings show an
empty lane. Missing or stale readings freeze the last valid targets, warning
colors, and distance scale until another valid frame arrives. The panel has no
“No targets” or “Unavailable” text tags. Before the first valid reading, it
shows only the lane and rider.

On hardware, Navigation and Telemetry both read the Pi's radar UDP feed,
selected by **Settings → Raspberry Pi**. Both measure age against the newest
packet from that Pi, including packets from other sensors. A delayed empty
frame at least two seconds old cannot clear a recent warning or turn the
live indicator on. The Pi is the ESP32's BLE consumer;
the iPhone needs no Bluetooth pairing. The old HTTP radar receiver and port
8768 are retired. In simulation mode only, Navigation polls the simulator's
`/v1/rear-radar` endpoint.

Only validated, connected readings younger than two seconds can replace the
displayed frame. This limit includes server sample age, network transit and
time since the request. A dropout does not refresh the retained frame's age.
The small dot is green for fresh data and gray for stale or missing data;
VoiceOver identifies a retained reading as stale. Minimizing keeps the feed subscription
active and retains the same radar icon and last warning color.
Hiding the panel, leaving Navigation, or backgrounding stops listening and clears
the retained frame. Changing Pi also clears it before listening to the new selection.
Fresh zero-target frames clear old targets normally. Approach warning levels
retain the receiver's documented prototype thresholds; they are not validated
collision predictions.

Debug builds write `RearRadarDiagnostics.json` with receipt time, status,
freshness, sequence and target count for USB verification. It contains no
credentials, video or location data.

## History

History lists only the signed-in rider's sessions with both a start and an end
time, newest first. Finish a ride, then open History; pull down to refresh or
load older rides at the bottom. Select a session to see its route, start/end
flags, distance and recorded time range. Drag the horizontal timeline to move
the cyan point to that time and show its recorded speed. Tap START or END to
jump to the exact boundary, including fixes at fractional milliseconds. The
toolbar button fits the entire route. Reopening History starts a fresh request
even if a previous download is still winding down. The list and route display
**Includes simulated data** for sessions the server marks as synthetic.

The app reads PostgreSQL through the existing Google-authenticated Mac API.
The server prefers iPhone GPS and fills gaps with Pi fixes. Pauses, GPS gaps
over ten seconds and implausible jumps break the route. History measures the
connected segments of that saved route. Its distance can differ from Metrics,
which counts movement from the iPhone alone. The timeline shows
"Paused" or "No GPS at this time" when no position can be determined.
UUID rides use `GET /v1/history/{id}/points`. For older IDs the app uses
`GET /v1/history/points?session_id=…` so punctuation and Unicode survive
pagination. This requires the updated Mac API. History is read-only.

`HistoryTests` checks completed-session validation, route continuity, time
interpolation and authenticated pagination. `HistoryUITests` exercises the tabs,
map and scrubber; its offline fixture is compiled only for Debug Simulator
builds. The physical-iPhone test uses a real Google session and a saved GPS ride.

## iPhone GPS upload

During a server-confirmed ride, the app queues each accepted iPhone GPS point
for `POST /v1/session/points`. It sends about once a second, one request at a
time. If the last point arrives too soon, the app schedules it for the next
interval. A temporary failure triggers another attempt after one second,
doubling the wait up to one minute, even if no more GPS readings arrive.
Pause, Finish and session restore can request an immediate retry.

Before sending, the app saves the batch (up to 200 points) and its UUID in
`Application Support/Argos/PendingPhoneGPS` alongside the newest 20,000 waiting
points. A retry sends the same points and the same `Idempotency-Key` header,
even after a relaunch or further GPS readings. The Mac API returns the original
receipt if it already stored that request. Install the updated API first to
enable this protection. Queues from older app versions receive keys on upload.
Signing out stops retries. The next sign-in for the same account can resume
the saved upload even if the current session lookup fails.

The app checks that the server's `stored` count matches the batch size before
clearing it. Missing configuration and malformed receipts leave points queued.
New batches separate points older than seven days from newer ones. If a retry
crosses the cutoff, the Mac checks for an existing receipt first. Only an HTTP
400 with `point_time_out_of_range` and valid `min_t_ms` and `max_t_ms` bounds
lets the app save and send a smaller batch under a new key. The app keeps
points at both boundaries. Other HTTP 400, 404, 409 or 413 responses retire
the rejected batch.

While the signed-in app is open with location access, it also sends fresh
iPhone positions to the Argos server for the other rider's map in Ready,
Paused and Finished. It sends at most one every three seconds outside recording,
without queuing it. Backgrounding the app stops these outside-ride updates.
The **Share live sensors** switch controls a separate web feature. A newer upload
or signing out cancels any pending position share. The Pi simulator does not
upload positions to the Mac API.

## Rider voice (optional)

With **Settings → Rider voice → Announce the other rider** on, a recording ride
asks the Mac API (`POST /v1/commentary`) every 30 seconds where the other rider
is and speaks the returned Korean sentence: side, distance and both speeds. The
phone adds its Pi's fresh UWB distance when it has one. **Voice** bends the
iPhone's Korean voice (Normal, Chipmunk, Giant, Robot). Nothing is spoken
unless both riders have a GPS fix from the last 15 seconds, or while the app is
in the background.

## Voice commands (optional)

On a build that bundles the voice model, Navigation shows a
microphone button. While it is on and Navigation is visible, say **"아르고스"**
followed by a command:

| Say | Action |
| --- | --- |
| 아르고스 출발 | Start, or Resume when paused |
| 아르고스 정지 | Pause |
| 아르고스 끝 | Opens the existing **Finish this ride?** confirmation |
| 아르고스 오늘 날씨 | Shows the STM32 board's latest room temperature, humidity and light from the Mac API |
| 아르고스 도라에몽 | Reads a snapshot of the current ride using the Mac's Qwen3-TTS voice cloned from the 16-second reference |

Speech without the wake word is ignored. Apple speech recognition (`ko-KR`)
produces the text, on the iPhone when Korean on-device recognition is installed
and otherwise through Apple's servers. MediaPipe Decision Maker (EmbeddingGemma 2,
CPU) then chooses among the label descriptions in `Sources/VoiceCommands.json`;
it acts only when its confidence is at least 0.42. Negations such as
"~지 마" never act. Listening stops when Navigation is hidden or the app leaves
the foreground. Spoken commands call the same code as the buttons, so Start
still needs a fresh iPhone GPS fix.

“도라에몽” posts the current server session ID and the iPhone's current-ride
distance, moving time, maximum speed and fresh current speed to
`POST /v1/session/narration`, using the existing Mac API address and Google ID
token. Paused or unknown speed is sent as null. It accepts a recording or paused
ride, and waits up to 120 seconds for `{session_id,line,audio_wav_base64}`.
The Mac must have the narration service enabled; unavailable service shows a
Korean notice and never substitutes the iPhone's system voice.

Only one narration runs at a time. The app suspends voice recognition and
periodic rider commentary during preparation/playback to avoid feedback and
overlapping speech. Changing/finishing the session, leaving Navigation,
backgrounding, or disabling the microphone cancels it and discards late audio.
Recognition resumes only with the microphone still enabled on visible,
foreground Navigation. The narration is a snapshot taken when requested;
ongoing ride measurement continues normally.

The 388 MB model `embeddinggemma-2-text-vision-440m.litertlm` (Hugging Face
`litert-community`) is not in this repository. `Configuration/Local.xcconfig`
names it (see `Local.example.xcconfig`); without that entry the app builds
normally and the microphone button is hidden. The text-only 270M model does not
run in MediaPipe Tasks 1.1.0 ("Input tensor 10 lacks data"). The descriptions
and the 0.42 threshold were set with the 33 typed phrases in
`VoiceCommandModelTests`, which pass on the Simulator and on an iPhone 15 Pro
Max (about 85 ms per phrase); they are not calibrated on ride recordings, and
spoken commands and Doraemon playback still need an iPhone check.

## Ride measurement and background behavior

- **iPhone GPS is the default ride source.** Start and Resume require location
  permission and a fresh, accurate iPhone fix. A Pi connection is optional.
  Navigation requests When In Use access; if a fix is still pending, wait for
  the ready status and tap Start. Denied access offers a link to Settings.
- Speed, moving time, distance and the cyan route use only iPhone readings.
  Optional Pi GPS is shown as a separate purple marker; a missing, stale
  or restarted Pi does not pause a ride or alter its totals.
- Fixes older than ten seconds or with horizontal accuracy worse than 25 m are
  rejected. Impossible movement above 45 m/s and signal gaps break the route.
  Distance and time count while moving at least 0.8 m/s. Core Location speed is
  preferred; unknown speed is inferred only beyond the accuracy uncertainty.
- Start/Resume exclude fixes from before the button tap. Pause preserves totals
  and breaks route continuity, so paused travel is excluded. Finish resets the
  speed, distance and moving time row to zero; the route stays on the map.
- If a phone clock correction puts the last fix more than two seconds in the
  future, the next usable fix starts a new segment of the same ride. The gap
  adds no distance or moving time. Uploads and position sharing continue.
  Team readings dated after the phone’s current time stay hidden.
- Navigation gives the map most of the screen, with speed, distance and moving
  time in a compact row. A cyan trail with a dark outline marks the path already
  ridden. Green/checkered flags mark its start/end; **Route** frames every
  recorded segment. Pan to inspect it or use the arrow to follow the phone again.
  Finishing automatically fits the completed route. This is a recorded GPS trail,
  not planned turn-by-turn directions or a road-snapped path.
- Metrics displays **Current ride** and **All rides**, with distance in km and
  maximum/average speed in km/h. Maximum speed uses accepted GPS readings;
  average speed is total moving distance divided by total moving time. An
  unknown speed is shown as a dash until a usable measurement is available.
- All-rides totals include the current recording and are saved as accepted
  measurements arrive. They survive finishing, starting another ride, signing
  out, and relaunching, without counting a ride twice. Totals are stored locally
  per Google user ID; switching accounts never reuses another rider's totals.
  This starts with rides recorded after this update; earlier sessions were not
  saved, and totals do not sync between devices.
- **An active ride continues using iPhone background location while locked.**
  Only recording enables background updates, with the system location indicator.
  Pi polling stops in the background. Pause, Finish and sign-out end background
  tracking; no Pi archive is merged into iPhone metrics on return.
- The app saves the confirmed ride ID for this Google account even before the
  first recorded fix arrives. It saves the first fix in each segment immediately,
  then every five seconds and on Pause, Finish and backgrounding. A force quit
  can lose the last few seconds of route points. After relaunch the app waits
  for the server to confirm the ride state before it resumes recording.
  A relaunch or a pause and resume on another client starts a new segment
  when the phone next confirms the change.
  A finished ride stays on the map until a new Start replaces it. Restoring a
  route does not add its measurements to All rides again. Earlier unsaved routes
  cannot be recovered; there is no multi-ride route library or device sync yet.
  The Pi's independent recordings remain on the Pi.
- Pi connection changes and sign-out are available after finishing a ride.

Apple MapKit needs no native API key; uncached map tiles require connectivity.
The native user-location marker represents the iPhone; the separate **Pi GPS**
annotation and teammate markers retain their own data sources.

## Google OAuth

In [Google Cloud Console](https://console.cloud.google.com/), configure the OAuth
branding/audience, add your account as a test user if needed, and create an **iOS**
client for the exact bundle ID. Set these in `Configuration/Local.xcconfig`:

```xcconfig
ARGOS_BUNDLE_ID = com.argos.ride
DEVELOPMENT_TEAM = YOUR_APPLE_TEAM_ID
GOOGLE_CLIENT_ID = YOUR_IOS_CLIENT_ID.apps.googleusercontent.com
GOOGLE_REVERSED_CLIENT_ID = com.googleusercontent.apps.YOUR_IOS_CLIENT_ID
```

The build inserts the ID and callback scheme into Info.plist. An unconfigured
build reports an error and never simulates authentication. No client secret or
additional server client ID is required. The API verifies the native client ID.
Set ARGOS_SESSION_API_URL to the HTTPS endpoint for PostgreSQL sessions.
[Google setup](https://developers.google.com/identity/sign-in/ios/start-integrating),
[sign-in lifecycle](https://developers.google.com/identity/sign-in/ios/sign-in).

## Design, builds and tests

[Figma](https://www.figma.com/design/DLqzn8esWqHv9CNmAIIxmV/Argos-App?node-id=0-1):
welcome `3:733`, riding `10:402`. Original welcome background, SF Pro, bundled
JetBrains Mono with OFL license, 56-point bottom actions, native safe areas and a
live muted MapKit map. Pi status and connection controls extend the reference.

After changing `project.yml`, run `xcodegen generate`. The checked-in project
opens directly. Tests can be run from Xcode or:

```sh
xcodebuild -project Argos.xcodeproj -scheme Argos \
  -destination 'platform=iOS Simulator,name=Argos iPhone 15 Pro Max' \
  -only-testing:ArgosTests/PiSourceTests -only-testing:ArgosTests/RideMetricsTests test
```

See `docs/VALIDATION.md`. Physical field checks require a connected receiver and
fresh satellite fix. Verify recentering, speed, pause/resume, network reconnection,
and background catch-up on a real ride.

### Team GPS sharing

GPS sharing starts automatically for the selected Pi during the signed-in
foreground session. **Settings → Pi team access** shows its status and team
members, with no on/off toggle. A previously saved off preference is ignored;
nothing reads it. The teammate's Pi always shares its fix, so the
teammate's phone need not be open to show their marker on Navigation; their positions do not affect ride metrics or
map centering.
GPS coordinates travel between the paired Pis over Tailscale. UWB continues to
record pairwise distance and does not carry GPS coordinates.

The app renews sharing while foregrounded. Changing Pi, signing out, or
backgrounding hides teammates immediately and releases this phone's viewing
lease. If the phone cannot contact its Pi, the lease expires within 15 seconds.
Returning to the foreground, relaunching, or selecting another Pi automatically
starts sharing again. Peer positions older than three seconds are omitted.
The teammate's Pi GPS receiver needs a current fix.
Where the Pi has none, the app uses the Mac API (`GET /v1/team`, every 3
seconds): the teammate's newest fix from their Pi or their iPhone, shown for up
to 15 seconds. The [iPhone GPS upload](#iphone-gps-upload) works independently
of the Pi sharing lease, including before Start and after Finish.

Last comes LoRa. Rider 2's Pi hears rider 1's position over the one-way LoRa
link and passes it on in its UDP feed; the app uses it only where the Pi and the
Mac API have no position, and on its own when neither answers, so rider 2 still
sees rider 1 without internet. It is shown for at most 15 seconds after the fix.
Rider 1 gets no LoRa position, because rider 2's Pi does not send.

Pairing for the two prototype riders lives in private Pi configuration; see
`devices/pi-gps-api/README.md` in the separate Argos workspace. Settings shows
unavailable when the selected Pi has no pairing. Switching Pi in Settings does
not enroll it into a team.

### iPhone GPS compass button

Tap the arrow at the lower right of Navigation to center on the iPhone's own GPS
and enable heading-following reorientation. Allow location while using Argos
when prompted. The blue user-location marker is the iPhone; the separately
labelled Pi and Team markers retain their existing sources. Panning the map
pauses following; tapping the arrow restores it. The native compass resets the
map to north. Denied location access offers a link to iOS Settings.

This control uses MapKit `userLocation(followsHeading: true, fallback:)`; when
phone location is unavailable, it keeps the current view as its fallback.
Phone map-following stops when Navigation is hidden/backgrounded. An active
iPhone ride continues recording independently; Team GPS sharing uses its
existing Pi data path while the app is in the foreground.

### Teammate position on Navigation

While GPS sharing is active, Navigation shows Rider 2 as a small orange dot with
a soft halo and name. The large GPS/UWB card is removed; detailed status and
measured distance remain in **Settings → Team members**.

A fresh peer GPS fix supplies the position. When both Pis have fresh GPS fixes
and UWB has a fresh range, the app projects that range from the local Pi along
the GPS bearing to Rider 2. This is an approximate position: UWB supplies distance,
not direction. The iPhone is not used as the UWB radio's origin. If a local Pi
fix or range is missing, the marker uses the peer's GPS fix directly. GPS fixes
less than five meters apart do not supply a stable bearing, so the app retains
the peer GPS position; a valid measured zero range can place it at the local Pi.
This affects only the teammate marker, never ride metrics or map centering.

An off-screen rider produces an orange glow on the corresponding map edge.
It follows map panning and rotation. Only the edge facing Rider 2 glows. When
GPS is missing or stale, the marker and glow stay hidden until a direction is
available. No direction is inferred from a scalar UWB range, so a teammate
without GPS is not drawn. A small figure just above the Apple Maps mark gives
the distance to the teammate: the UWB range when it is fresh, otherwise the GPS
distance from this rider (Pi fix, else the iPhone) to the teammate's fix. Ending the sharing
session removes both markers and glows. The glow does not intercept map or radar
gestures.

GPS expires after three seconds and UWB after eight seconds, including network
transit and time on screen. Missing or stale ranges never become zero; a real
measured zero is retained. The recorder commits ranges in five-second batches.

## PostgreSQL sessions

This native app is the ride controller. Start/Pause/Resume/Finish go directly to
the Mac HTTPS `/v1/session` endpoint with the refreshed Google ID token.
PostgreSQL creates the session ID. The iPhone's persisted Start request UUID is
only an idempotency key. Server confirmation controls the displayed state;
network failures show an error and leave the last confirmed state visible.
Retrying Start is safe after an app restart. Pause/Resume keep the same ID;
Finish records stopped_at. Reopening the app restores the server session state.
If the app reopens offline, Resume first checks the saved ride. It resumes
only if that same ride is still paused. If the ride ended elsewhere, starting
a new one requires an explicit Start.

While recording, location callbacks check the ride's own
`GET /v1/session?session_id=…` at most once every five seconds, including when
the screen is locked. A failed check leaves recording active until another
callback can confirm the change. Remote Stop ends background capture and
keeps fixes through the Stop instant. Pause excludes the Pause instant.
The app corrects the local route, moving time, distance and peak speed using
up to 20,000 recent fixes saved with the active route. Earlier measurements
remain in totals. The upload queue retains delayed fixes for the server to
assign by measurement time. If another ride has started, the app asks for
the previous ride separately. An older server that only returns the new
ride cannot supply the previous cutoff.

Pi GPS continues to arrive during pauses and after Finish. Those samples have
NULL session_id. Completed pauses are retained so delayed samples are assigned
correctly. The iPhone records its route and metrics locally and
[uploads GPS points](#iphone-gps-upload) separately from session commands.

`ARGOS_SESSION_API_URL` supplies the HTTPS service URL through xcconfig and
Info.plist. `ARGOS_IOS_GOOGLE_CLIENT_ID` on the server must match GOOGLE_CLIENT_ID.
No shared API token is stored in the app. Debug sensor simulations and unit-test
trackers remain local and do not create production sessions.

See [API contract](../../server/api/README.en.md) and
[deployment verification](../../docs/records/postgres/ios-sessions-verification.md).
