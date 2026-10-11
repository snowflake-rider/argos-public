# Argos iOS

Native SwiftUI + MapKit app for iOS 17 and later, with real Google sign-in.
The signed-in tabs are **Navigation**, **Optics**, **Metrics**, and **Settings**,
with Navigation first.

- Settings controls Pi GPS sharing over Tailscale, enabled by default.
- Navigation displays teammate GPS positions and UWB radio-to-radio distance.
  Its arrow follows the iPhone's GPS and compass heading.
- Optics currently shows rear radar only; camera streaming is disabled.
- Metrics is a placeholder. The ride controls in Navigation use the Pi's GPS
  for current speed, moving time, distance, and average speed.
- Settings accepts Pi MagicDNS, IPv4, or IPv6 and confirms authenticated access.

This repository contains the app from the Argos workspace's `iphone/Argos`
folder. Open `Argos.xcodeproj` at the repository root. Pi services and hardware
firmware are separate dependencies and are not included here.

## Run in Xcode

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
   when prompted. A fresh **Pi** fix is separately required to **Start** a ride.
   Use **Pause → Resume** or **Finish** for the ride session.

## Raspberry Pi connection

The app requires the Argos GPS API on each Pi (the separate workspace component
`gps-api/`). Team additionally requires the paired Team/UWB API deployment:

In **Settings → Raspberry Pi**, enter a Tailscale **MagicDNS name, IPv4 or
IPv6 address**, then tap **Connect Pi**. A short name such as `pi2304` expands
to `pi2304.example-tailnet.ts.net`. Full MagicDNS names from other shared tailnets
are accepted. Enter IP addresses without a port; IPv6 brackets are optional.
Argos uses API port 8766 automatically. The retained camera configuration uses
port 8889, but camera streaming is currently disabled.

The connection indicator is gray when disconnected, amber while checking,
and green only after the selected Pi returns an authenticated, decoded API
response. An invalid address, token or failed request cannot be confirmed.
A successful connection saves the Pi selection for the signed-in Google account;
changing the input removes the previous confirmation. Continued polling clears
the connected state if the Pi stops responding. Green indicates API access,
not a live GPS fix, active camera publisher or fresh radar readings.

Initial defaults for the two registered riders:

| Google account | Default MagicDNS |
| --- | --- |
| `rider1@example.com` | `pi0805.example-tailnet.ts.net` |
| `rider2@example.com` | `pi2304.example-tailnet.ts.net` |

These are editable connection defaults, not server authorization rules. Other
Google accounts must select a Pi explicitly; they never inherit the previous
account's selection. Tailscale sharing/grants and per-Pi API credentials enforce
access. Keep Tailscale connected on the phone and Pi.

The Pi API token is stored at `~/.config/argos-gps/api-token` on its Pi and in the
iPhone Keychain. Tokens do not follow edits to an unrelated Pi address. Existing
credentials for the two known Tailscale IPv4 addresses can be reused with their
matching MagicDNS/IPv6 names. Changing phones still requires credential
provisioning; signing in does not download secrets. Camera credentials remain
separate, but its endpoint now follows the Pi selected in Settings.

HTTP exceptions are limited to Tailscale `ts.net` hostnames, its IPv4/IPv6 ranges
and private LAN ranges; no global arbitrary-load exception is enabled. Public
numeric IPs are not an intended connection path for this private prototype.
The Pi must run its GPS API and a logger for fresh GPS data. The app continues
to report missing/stale feeds explicitly.

Argos polls `/v1/state` about once per second. A usable live marker requires a
`GPS` feed, valid coordinates, a valid fix, no import error and a sample no older
than three seconds (including time since the response). Stale/offline/replay
states never become a fake Pi position. Tapping the arrow explicitly selects
iPhone GPS for the map; it does not supply Pi ride measurements.
Before the first fix, the camera shows the reference Seoul area with an explicit
waiting/connection message. Its camera center is not presented as your location.

The installed development app also supports one-time USB provisioning: place
`PiConnection.json` (`address` and `token`) in its Documents container with
`devicectl device copy to`. On opening the riding screen it saves the token in
Keychain and deletes the provisioning file. Never bundle or commit this file.
The connected iPhone is provisioned this way so no API token is embedded in the app.

## Optics: rear radar only

Camera streaming is temporarily disabled. Optics does not instantiate a camera
player, make a WHEP connection, or offer camera controls. Its radar lane remains
visible even when sensor readings are unavailable.

Camera receiver, configuration, Keychain and native WebRTC components remain in
source for a future re-enable. WebRTC is pinned to
[stasel/WebRTC 154.0.0](https://github.com/stasel/WebRTC/tree/154.0.0).
Camera provisioning is inactive while this feature is disabled.
The legacy Debug argument `--camera-stream` selects Optics after real Google
authentication; it does not enable streaming or bypass login.

### Rear radar

**Rear radar** shows a live plot and target list from the
LD2451 → ESP32 BLE → Pi receiver. Target rows include distance, relative speed,
approaching/moving-away direction and sensor bearing. In the plot, the rider is
at the top of a vertical rear-view lane: nearer targets appear toward the top,
farther targets lower down, and negative angles remain on the rider's left.
Vehicle-shaped markers are schematic sensor targets, not vehicle classifications.
The road does not represent detected lanes. Horizontal placement follows bearing;
angles beyond ±90° stay at the respective edge, with exact bearings in the rows.
Numbered markers correspond to the current frame's rows, not persistent target
identities. The distance scale expands in 50 m increments to include every target.
Approaching targets have yellow/orange/red warning halos and badges; the lane
edges reflect the most severe approach warning. Empty fresh readings show an
empty lane. The lane and rider remain visible while readings are missing or stale,
with an unavailable status and no target markers or warning illumination.

Argos polls the authenticated `/v1/rear-radar` endpoint on the existing Pi GPS
API at port 8766 twice per second while Optics is active. It uses **Settings → Pi
connection** and the existing Keychain token; no new credentials or Bluetooth
pairing are needed on the iPhone. The Pi remains the ESP32's only BLE consumer.
The underlying radar receiver stays on loopback port 8768.

The card only renders targets from validated, connected, fresh readings. The
2-second freshness limit includes server sample age, network transit and time
since the request; leaving Optics or backgrounding clears the readings. Missing
radar, disconnected ESP32, invalid payloads and stale samples display unavailable,
never a clear-road indication. Zero targets is shown only for a fresh zero-target
frame. Approach warning levels retain the receiver's documented prototype
thresholds; they are not validated collision predictions.

Debug builds write `RearRadarDiagnostics.json` with receipt time, status,
freshness, sequence and target count for USB verification. It contains no
credentials, video or location data.

## Ride measurement and background behavior

- **Start requires a fresh Pi fix.** The first new reading anchors the ride.
  No Pi archive from before Start is counted.
- Current speed is the receiver's `speed_kmh`; distance sums geographic movement
  while speed is at least 0.8 m/s. Moving time uses GPS timestamp intervals.
  Average speed is distance divided by moving time.
- The API does not supply horizontal accuracy. Argos does not invent it or infer
  moving speed when the receiver provides no speed. Invalid fixes, missing speed,
  logger segment changes, gaps over ten seconds, and movement above 45 m/s break
  the recorded line and do not bridge distance/time.
- `/v1/rides/{id}/track` provides paginated readings. Persistent Pi sequence IDs
  prevent double counting. Start/Resume establish a new cursor so paused travel
  is excluded. A new logger session starts a new route segment.
- **When the phone is locked/backgrounded, app polling stops but the Pi logger
  continues.** Reopening Argos catches up from the last cursor. The map/current
  speed are live again once a fresh response arrives. Pause is temporarily
  unavailable while a background backlog is being synchronized. A network outage
  is shown explicitly and automatically retried.
- A Pi database replacement or replay feed pauses the ride rather than combining
  unrelated data. Finish retains the metrics until a new ride starts.
- The iPhone session is in memory only: force-quitting/relaunching does not restore
  its Start/Pause boundaries. The Pi's own independent recordings remain on the Pi.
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
server client ID is required for this app's local authentication flow.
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

**Settings → GPS sharing** contains `Share my GPS`, enabled by default, and the
team member list. The switch controls the selected Pi's team-sharing lease and
remembers the choice on this phone. Both riders need sharing on to see fresh
teammate markers on Navigation; their positions do not affect your ride metrics
or map centering.
GPS coordinates travel between the paired Pis over Tailscale. UWB continues to
record pairwise distance and does not carry GPS coordinates.

The app renews sharing while foregrounded. Turning off, changing Pi, signing out,
or backgrounding hides teammates immediately and requests sharing off. If the
phone cannot contact its Pi, the lease expires within 15 seconds. Returning to
the foreground, relaunching, or selecting another Pi restores the saved sharing
preference. An explicit off stays off. Peer positions older than three seconds
are omitted. Both Pi GPS receivers need a current fix.

Pairing for the two prototype riders lives in private Pi configuration; see
`mac-server/team/README.md` in the separate Argos workspace. Settings shows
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
Phone location display stops when Navigation is hidden/backgrounded. Pi ride
metrics and Team GPS sharing remain on their existing Pi data paths.

### Teammate distance on Navigation

With Team sharing enabled, Navigation shows a teammate card containing their
GPS availability and the range measured by your Pi's UWB radio to their radio.
A fresh GPS fix places their marker on the map; its label includes the UWB range.
Tap the teammate card to center the map on their GPS position. The iPhone arrow
returns to following your own phone.

UWB and GPS have independent availability: a range can appear while GPS is
waiting, and a GPS marker can appear without a range. Missing/stale UWB is shown
as `No recent UWB data`, never zero or a GPS-derived estimate. Valid measured zero
is retained. Readings expire after eight seconds, including time spent in transit
and on screen. The existing recorder commits ranges in five-second batches;
the card displays the range age. UWB measures radio-to-radio distance, not a
bearing or a road distance. It does not change the GPS-derived map position.
