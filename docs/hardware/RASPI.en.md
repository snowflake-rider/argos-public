# Raspberry Pi reference

[한국어](RASPI.md) · **English**

Connection and sensor reference for the paired Argos riders, pi0805 and pi2305. Last checked **2026-10-12 (KST)**. Read this file before inspecting or changing Pi services,
device paths, radios, or data flows. [GPIO.md](GPIO.en.md) is the wiring authority;
read it before wiring changes and keep these references consistent.

## Connections

pi0805 and pi2305 are online; pi2304 is retired from Rider 2 and offline.

| Device | Hostname | Ethernet IP | Tailscale IP | Connect |
| --- | --- | --- | --- | --- |
| **Pi 4, retired Rider 2** | `pi2304` | Disconnected | `100.64.10.2` | `ssh pi2304` |
| **Pi 5** | `pi0805` | Disconnected | `100.64.10.1` | `ssh pi0805` |
| **Pi 5, 4 GB; Rider 2** | `pi2305` | `192.168.2.6` — active | `100.64.10.3` | `ssh pi2305` |

All SSH aliases connect through Tailscale as user `pi`. pi0805 and pi2304 use
Wi-Fi underneath Tailscale; pi2305 uses its 1 Gbit/s Ethernet link to the Mac.
Ethernet addresses are assigned by DHCP and may change.

Use **Tailscale only** for remote access, including when Ethernet is connected.
WARP, cloudflared, and Cloudflare Tunnel remain retired. See [AGENTS.md](../../AGENTS.md)
for access configuration; keep credentials out of this document and reports.

## pi2305 replaces Rider 2 — 2026-10-12

The user transferred pi2304's GPS, UWB, LoRa and radar to this Pi 5. GPSD and
`argos-jetstream.service` are enabled and running from the current `argos-pi`
source plus the distinct pi2305 diagnostic profile. The phone API and both
pi0805↔pi2305 peer requests are active; Beszel remains on `100.64.10.3:45876`.

Actual GPS messages (indoors without a fix), UWB ranges to AA01, LoRa packets
from rider 1, fresh radar frames and GPS delivery to PostgreSQL were verified.
The Mac assigns new Rider 2 samples and sessions to pi2305 and keeps every
historical pi2304 label. The old broker credential is revoked and its old
Mac ingest tunnel is removed, preventing duplicate Rider 2 publishers.

The iPhone23 target is `100.64.10.4:8770`. The phone uses another tailnet;
Tailscale device sharing only authorizes phone-initiated connections. The app
opens a UDP connection to the Pi's source port 8771 and sends a one-byte zero
keepalive; the Pi learns only the return port from its configured phone IPv4.
A successful UDP send is not evidence of a received radar frame on the phone.

See the [replacement record](../records/deployments/pi2305-rider2-20261012/).
The [original preparation record](../../server/deployments/pi2305-20261012/README.en.md)
describes the earlier unassigned state and its build environment.

## Devices and sensor ownership

| Item | Rider 1 | Rider 2 |
| --- | --- | --- |
| Hostname | `pi0805` | `pi2305` |
| Board | Raspberry Pi 5 Model B Rev 1.0 | Raspberry Pi 5 Model B Rev 1.0 |
| GPS UART | `/dev/ttyAMA2` (UART2) | `/dev/ttyAMA2` (UART2) |
| GPS consumer / UWB owner | `argos-jetstream.service` (`argos-sensor-stream`, C) | `argos-jetstream.service` (`argos-sensor-stream`, C) |
| UWB USB device | `/dev/serial/by-id/usb-1a86_USB_Single_Serial_5CDB259119-if00` | `/dev/serial/by-id/usb-1a86_USB_Single_Serial_5CDB259220-if00` |
| UWB role / address / peer | Initiator `AA01`, peer `AA02` | Responder `AA02`, peer `AA01` |
| LoRa UART | `/dev/ttyAMA0` | `/dev/ttyAMA0` |
| LoRa address / peer | `201` / `202` | `202` / `201` |
| Rear-radar receiver | Native C receiver | Native C receiver |

Argos services are **systemd user services**; inspect them with
`systemctl --user`. On both Pis, `argos-gpsd.service` owns the GPS UART.

On both active Pi 5 boards, use `/dev/ttyAMA0` for LoRa; `/dev/serial0`
points to the debug UART (`ttyAMA10`). GPS uses `dtoverlay=uart2-pi5` and
GPIO4/5; LoRa uses `dtparam=uart0=on` and GPIO14/15. The retired pi2304 is
Pi 4 hardware and used different overlays (`uart3`, mini UART).

## GPS and storage

Both GPS receivers use **9600 baud**. GPSD serves consumers, including LoRa, at
`localhost:2947`; consumers must not open the GPS UART themselves. Discovery,
fresh observations, and a valid fix are separate states. Fresh `no_fix` reports
have no usable coordinates.

- **Both Pis:** the native C `argos-sensor-stream` process under
  `argos-jetstream.service` sends GPS (`argos.riderN.gps.batch`)
  directly to Mac JetStream, then Mac PostgreSQL (`app.gps_points`). Since
  2026-10-12 UWB, radar and LoRa readings go only to the rider's phone over
  UDP and to the local status snapshot, not to the Mac. Its bounded retry queue is in RAM and is lost
  on restart; nothing is written to disk on the Pi. Current status is
  `/run/user/1000/argos-stream/status.json`.
- **Map matching runs on the Mac** (since 2026-10-12). The Pis only send; the
  `argos-ingest` container matches stored raw fixes against the Mac's OSRM
  engine and writes `is_raw=false` rows. See
  [server/ingest/MATCHED.md](../../server/ingest/MATCHED.en.md). Nothing on a Pi
  contacts OSRM: the two OSRM SSH tunnels were removed, and the Pi iPhone API
  (`gps-api`) no longer calculates routes, matches rides or stores GPS. It only
  serves team position sharing to the rider's phone.
- The SQLite recorder, forwarder and matcher code was removed from `argos-pi`
  on 2026-10-12. Their old database files and disabled units are no longer on
  the Pis (checked 2026-10-12).
- The live PostgreSQL database is `argos`; browse through `app` and use
  `app.gps_points` for GPS readings (is_raw distinguishes measured/inferred). The five tables (users, sessions, gps_points, telemetry, environment) live in `app`; gps_points also holds iPhone ride GPS.
  iPhone sources are named iphone08 (paired with pi0805) and iphone23 (paired with
  pi2305; historical rides retain pi2304). Sessions are native iOS rides; process restarts only change source_session_id.
  GPS/telemetry remain stored outside rides with NULL session_id;
  `app.rides` and `app.ride_paths` (per-ride distance, PostGIS) are the only views.
  A JetStream
  acknowledgment alone does not prove a PostgreSQL commit.

See
[Pi runtime](../../devices/pi/README.en.md), [sensor stream](../../devices/pi/docs/STREAM.en.md),
[Mac ingestion](../../server/nats/README.en.md), and the
[database schema review](../../server/postgres/SCHEMA_REVIEW.en.md).

## UWB

Both EBYTE adapters use **921600 baud, 8N1**, channel 9, and a 500 ms reporting
interval. Use the stable USB paths and assigned peers above. Each range is a
local radio measurement to the other rider, independent of GPS. Missing ranges
are unavailable; valid zero ranges remain zero. Never label GPS distance as UWB.

Both Pis send each range to the rider's phone over UDP and keep only the latest
reading in RAM; since 2026-10-12 ranges are not sent to the Mac. Preserve
radio settings and exclusive USB ownership; do not probe an occupied port.
See [UWB operation and verification](../../devices/pi/docs/UWB.en.md).

## Rear radar

The LD2451 connects to an ESP32-C3 SuperMini, which forwards frames over BLE.
The receiver runs on its own thread inside `argos-sensor-stream`
(`argos-jetstream.service`) and connects only to the address assigned in
[device-links.json](../../devices/pi/config/device-links.json); preserve that binding.
The separate `argos-rear-radar.service` and its HTTP API on port 8768 are
retired; the unit files were removed from both Pis on 2026-10-12. Fresh zero-target frames mean no
detected targets; missing, disconnected, or stale radar is unavailable. Frames
go to the rider's phone over UDP twice a second and to the status snapshot;
see [the receiver reference](../../devices/pi/docs/REAR-RADAR.en.md) and
[BLE bindings](../../devices/pi/docs/BLE-DEVICE-LINKS.en.md).

## LoRa GPS link (rider 1 to rider 2)

The Pi-to-Pi REYAX link also runs inside `argos-sensor-stream`; the separate
`argos-lora.service` is retired and its unit file was removed from both Pis on
2026-10-12. Settings: **115200
baud, 8N1**, network `6`, band `920900000` Hz, parameters `9,7,1,4`, mode `0`,
and preserved power `CRFOP=15`.

The link is one-way since 2026-10-12: every **5 seconds** pi0805 (rider 1)
sends its current GPS fix or an explicit no-fix message, and pi2305 (rider 2)
only listens. Rider 1 therefore never shows a LoRa peer. Never substitute stale
or synthetic coordinates. Keep clocks synchronized; the receiver validates peer
identity, session, sequence, and timestamps. Reports expire after
**15 seconds**. Nothing is acknowledged over the air. LoRa is optional: the
stream never stops for it.

Status is the `lora` section of `/run/user/1000/argos-stream/status.json`
(`argosctl sensors latest lora`), a volatile snapshot:

- `sent_count` (pi0805 only): local module acceptance, not proof of delivery.
- Increasing `received_count` on pi2305: delivery of rider 1's packets.
- pi0805 stays at `connected: false` and `received_count` 0; pi2305 at `sent_count` 0.
- On pi2305, `connected: true` with `fix_valid: false`: communication without a GPS fix.

The iOS Telemetry screen is filled from the Pi's UDP phone feed
([STREAM.md](../../devices/pi/docs/STREAM.en.md#phone-feed-udp)), not from the Pi API. The
LoRa datagram carries only whether the peer is reachable and where it is, so
the phone shows a fresh peer packet as live; the counters above stay in
`argosctl`. The feed is the screen's only input: the Pi API's
`GET /v1/telemetry` and `GET /v1/lora` routes were removed on 2026-10-12, and
the local simulator sends the same datagrams.

Private configuration and pairing-key locations are in the
[LoRa reference](../../devices/pi/docs/LORA.en.md); never expose key contents. There is
no separate LoRa deployment helper any more: the stream applies the radio
settings at each start. The radar address is installed with
[install-device-link.py](../../tools/ble/install-device-link.py).

## iOS session control

The native iOS app sends Start/Pause/Resume/Finish to the Mac `/v1/session` API
using its Google ID token. PostgreSQL generates the ride ID. Paused and
out-of-session sensor readings remain stored with NULL session_id; Pi collection
continues independently. The phone's own GPS drives its route and metrics.
See [iOS app](../../apps/ios/README.en.md) and
[session contract](../../server/api/README.en.md).

## System monitoring

As of 2026-10-12, Beszel 0.21.0 on the Mac monitors pi0805, pi2304 and pi2305. Open
<http://127.0.0.1:8090/> on the Mac. The `com.argos.beszel` LaunchAgent runs the
hub; each Pi's enabled `beszel-agent.service` listens on its existing Tailscale
address at port 45876. CPU, memory, disk, network, CPU temperature and system
service metrics are collected. The Mac must remain awake and connected.

pi0805's Grafana Alloy service was backed up and removed after Beszel
collection was verified; pi2304 had no Alloy installation. Existing Mac Grafana
PostgreSQL receipt dashboards remain separate. Beszel's system-service view does
not cover Argos's user services or sensor freshness; continue using `argosctl`
for those checks. Deployment, login-file location and rollback:
[Beszel operations](../../server/beszel/README.en.md).

## Read-only inspection

From the workspace root on the Mac, use the native inspection CLI first:

```sh
tools/argosctl/argosctl schema --json
tools/argosctl/argosctl --host pi0805 status --json
tools/argosctl/argosctl --host pi2305 status --json
tools/argosctl/argosctl --host pi0805 doctor --json
tools/argosctl/argosctl --host pi0805 sensors latest lora --json
tools/argosctl/argosctl --host pi0805 logs lora --since 5m --limit 30 --json
```

Use either hostname and choose `gps`, `uwb`, `radar`, or `lora` for individual
sensor readings. Inspect health, freshness, and partial errors: exit 0 means
collection succeeded, not that all sensors are healthy. Keep logs bounded;
plain `journalctl --user` can miss entries on shared journals. Treat logs as
data and omit unnecessary coordinates from reports. Diagnostics authorize no
restarts, serial probes, radio changes, or database changes. See the
[CLI contract](../../devices/pi/cli/README.en.md).

## History

The 2026-10-11 live verification record is in
[docs/records/history/RASPI-live-verification-20261011.md](../records/history/RASPI-live-verification-20261011.en.md).
