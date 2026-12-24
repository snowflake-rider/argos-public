# Device and latest-data telemetry

[한국어](TELEMETRY.md) · **English**

The selected Pi supplies GPS, UWB, LoRa and Rear Radar. Each sensor has two
independent fields, with text/icons as well as color. Normal operation never
substitutes synthetic measurements.

| Sensor | Device evidence | Latest data |
| --- | --- | --- |
| GPS | `receiver_reporting`, a fix or satellites in use (`Receiver detected`) | Valid fix or waiting for satellites; satellite count when available |
| UWB | A range received in the last fifteen seconds (`USB connected`) | Last measured peer distance |
| LoRa | Rider 2 (listener): a fresh packet from the peer. Rider 1 (sender): a fresh send accepted by its radio (`Responding`) | Rider 2: `Peer connected` while fresh, otherwise the last packet receipt. Rider 1: `Sending position` while fresh, otherwise `Position sent` |
| Rear Radar | BLE connected and radar present | Valid target count, including zero |

A no-fix GPS report alone does **not** establish receiver presence. A UWB
range shows the adapter for fifteen seconds but is live ranging for only
eight. All freshness evidence expires.

Green means detected/connected/responding or live data. Amber means waiting or
stale; red means a detected disconnection; gray means unknown/unavailable.
The screen shows relative age plus an absolute timestamp in the phone's local
timezone. A sample must already exist when the Pi sends its datagram. The app
uses its age at send time plus the larger elapsed interval measured on the
Pi or the phone between packets. It then adds time since the newest packet
arrived. A delayed packet cannot make another sensor's expired data live again.
GPS data expires after 3 seconds, UWB after 8, LoRa after 15, radar after 2.

Validated last readings remain visible during dropouts and tab/background
pauses, marked stale/unavailable. They are held only in this screen model's
memory and cleared on Pi or credential changes, stream restarts, backwards
Pi clock jumps over one second or model destruction. The Pi numbers packets
across all sensors. The phone uses those sequence numbers to order packets
and ignores delayed packets from recent sessions. A malformed
or missing sensor does not hide the remaining sensors. Missing, future,
invalid, or wrong-peer measurements cannot become live readings.

## One input: the Pi's UDP feed

The screen is filled only from the datagrams `argos-sensor-stream` pushes to
the phone on port 8770 (see the parent workspace's
`devices/pi/docs/STREAM.md`, "Phone feed (UDP)"). The app only listens; it calls
no Pi API route for this screen. `PiFeed` keeps the latest datagram per kind
for each Pi, and `TelemetryModel` reads the body fields directly:

| Kind | Fields used |
| --- | --- |
| `gps` | `fix_valid`, `received_at_ms`, `latitude`, `longitude`, `satellites_used`, `receiver_reporting` |
| `uwb` | `received_at_ms`, `distance_m`, `peer_address` (`AA02` from pi0805, `AA01` from pi2305) |
| `radar` | `status`, `connected`, `stale`, `radar_present`, `received_at_ms`, `age_seconds`, `target_count`, `targets` |
| `lora` | `connected`, `received_at_ms`, `transmitted_at_ms` |

The ride map's supplementary Pi position (`PiFeedState.position`) reads the
same `gps` body: `fix_valid`, `received_at_ms`, `latitude`, `longitude` and
`speed_kmh`. The optional web publisher also checks the `synthetic` flag.
Other body fields are ignored.
On 2026-10-12 the Pi stopped sending `schema_version`, `type`, `source`,
`row_id`, `inferred` and `recorded_at_ms` in the `gps` body; the app never read
them, so builds from before and after that date read both bodies alike
(`PiFeedTests.testOldAndNewPiGPSDatagramsDecodeToTheSameReading`, with
datagrams captured from both Pi encoders).

The LoRa link is one-way and unacknowledged: rider 1's Pi only sends and rider
2's only listens. On rider 2 a fresh packet from the peer is the proof of the
link; on rider 1 the proof is `transmitted_at_ms`, the last send its radio
accepted. Without any datagram for six seconds the Pi
is shown as unavailable and every device as unknown. A stale radar frame has no
`radar_present`, so the device reads `BLE connected · awaiting radar`.

The screen reads the feed twice a second while visible and foregrounded. It is
independent of team-sharing availability and Navigation radar visibility.

The local simulator (`argos-sensor-sim serve --phone-udp 127.0.0.1:8770`) sends
the same datagrams as pi0805, so simulated and real telemetry run through the
same code. See [SIMULATION.md](SIMULATION.en.md).

The Pi API's `GET /v1/telemetry` and `GET /v1/lora` routes, which this screen
used until 2026-10-12, were removed from `gps-api` and from both Pis.

## Web dashboard

**Settings → Web dashboard → Share live sensors** opts the current Google
account in on this phone. It defaults to off. The app must be active and
the selected address must match the account's registered Pi, including known
IPv4 and IPv6 aliases. Each datagram must come from that Pi's Tailscale IP.
Simulator sessions, synthetic markers and unverified senders are excluded.

At most once per second, the app takes the latest validated readings from
the existing UDP listener and sends an authenticated `POST /v1/session/sensors`
to the Mac API. The body contains the Pi's `device` label, the phone's Unix
time in `sent_at_ms` and the following optional objects.

| Object | Fields | Live while |
| --- | --- | --- |
| `uwb` | `age_ms`, `distance_m` from 0 through 500 | Age under 8 seconds |
| `radar` | `age_ms`, `targets` count from 0 through 10 | Age under 2 seconds |
| `lora` | `age_ms` only | Age under 15 seconds |

Each age includes time on the Pi and elapsed time on the phone. The phone
omits missing and stale values. If all live readings disappear it sends one
empty update containing just `device` and `sent_at_ms`. The dashboard also
expires old values if the phone goes offline. There is no upload queue or
sensor history. This endpoint receives no GPS coordinates, LoRa packet
contents, raw frames, hardware addresses or individual radar targets.

## Validation

- `WebSensorSharingTests` checks per-account consent, Pi ownership, UDP
  sources, simulator exclusion, the exact JSON fields, freshness limits,
  timeouts and cancellation. All requests use a stub transport.
- Swift unit tests (`TelemetryTests`, `PiFeedTests`) cover independent
  device/data status, both Pis, no-fix reports, zero-target radar, stale and
  disconnected radar, timestamp aging, a silent feed, dropout retention,
  malformed or missing sensors, invalid/future timestamps, the wrong UWB peer
  and LoRa peer silence. The layout test renders the scrolling screen on
  iPhone SE alongside the other app layouts.
- `SimulationIntegrationTests.testTelemetryFollowsTheUDPFeedAndRetainsDatedReadingsWhileStopped`
  runs the real listener against `argos-sensor-sim serve` on the iOS Simulator:
  healthy, GPS loss, LoRa loss, stale radar, outage, recovery and stop.
- `make test` in `tools/sensor-sim` covers the simulated datagrams.
- Physical UI interaction assertions remain unverified.

![Scrollable device and latest-data rows on iPhone SE, using explicitly synthetic data](screenshots/telemetry-four-sensors-se.png)
