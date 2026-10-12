# Raspberry Pi reference

Connection and sensor reference for the paired Argos riders and the unassigned
pi2305. Last checked **2026-10-12 (KST)**. Read this file before inspecting or changing Pi services,
device paths, radios, or data flows. [GPIO.md](GPIO.md) is the wiring authority;
read it before wiring changes and keep these references consistent.

## Connections

All three Pis are online, and SSH access is verified as of the check above.

| Device | Hostname | Ethernet IP | Tailscale IP | Connect |
| --- | --- | --- | --- | --- |
| **Pi 4** | `pi2304` | Disconnected | `100.64.10.2` | `ssh pi2304` |
| **Pi 5** | `pi0805` | Disconnected | `100.64.10.1` | `ssh pi0805` |
| **Pi 5, 4 GB; no sensors** | `pi2305` | `192.168.2.6` — active | `100.64.10.3` | `ssh pi2305` |

All SSH aliases connect through Tailscale as user `pi`. pi0805 and pi2304 use
Wi-Fi underneath Tailscale; pi2305 uses its 1 Gbit/s Ethernet link to the Mac.
Ethernet addresses are assigned by DHCP and may change.

Use **Tailscale only** for remote access, including when Ethernet is connected.
WARP, cloudflared, and Cloudflare Tunnel remain retired. See [AGENTS.md](AGENTS.md)
for access configuration; keep credentials out of this document and reports.

## pi2305 preparation — 2026-10-12

pi2305 is a Raspberry Pi 5 Model B Rev 1.0 with 4 GB RAM, Debian 13 ARM64,
and no attached sensors or assigned rider. It has Tailscale 1.104.1, a dedicated
Mac SSH key, and `~/argos-pi` on `main` at
`487cb43388d68181b71592995fe8a0f517512371`, matching pi0805 at installation.

The build environment includes the same xmake 3.1.1 and user-local GPSD/libgps
3.25 as pi0805, NATS C built from the documented revision, and the required C,
CMake, GLib and Bluetooth packages. `make test-sensors` passed on the new Pi.
`argosctl` is available in `~/.local/bin` and through the Mac launcher.

`argos-gpsd.service` and `argos-jetstream.service` are installed but **disabled
and inactive**. No UART overlays, radio bindings, rider credentials, phone
feed or broker tunnel were provisioned. Before sensor activation, assign its
role and hardware identities, then apply the matching wiring/configuration.
For now, `argosctl status` correctly reports an unknown hardware profile and
`STREAM_UNAVAILABLE`; this is a prepared machine, not a running sensor source.
The phone API and watchdog timer are not installed. Beszel 0.21.0 monitoring
is enabled and active, with its agent listening at `100.64.10.3:45876`.

Installation details and native test evidence:
[pi2305 deployment](mac-server/deployments/pi2305-20261012/README.md).

## Devices and sensor ownership

| Item | Rider 1 | Rider 2 |
| --- | --- | --- |
| Hostname | `pi0805` | `pi2304` |
| Board | Raspberry Pi 5 Model B Rev 1.0 | Raspberry Pi 4 Model B Rev 1.2 |
| GPS UART | `/dev/ttyAMA2` (UART2) | `/dev/ttyAMA3` (UART3) |
| GPS consumer / UWB owner | `argos-jetstream.service` (`argos-sensor-stream`, C) | `argos-jetstream.service` (`argos-sensor-stream`, C) |
| UWB USB device | `/dev/serial/by-id/usb-1a86_USB_Single_Serial_5CDB259119-if00` | `/dev/serial/by-id/usb-1a86_USB_Single_Serial_5CDB259220-if00` |
| UWB role / address / peer | Initiator `AA01`, peer `AA02` | Responder `AA02`, peer `AA01` |
| LoRa UART | `/dev/ttyAMA0` | `/dev/serial0` → `/dev/ttyS0` |
| LoRa address / peer | `201` / `202` | `202` / `201` |
| Rear-radar receiver | Native C receiver | Native C receiver |

Argos services are **systemd user services**; inspect them with
`systemctl --user`. On both Pis, `argos-gpsd.service` owns the GPS UART.

On pi0805, `/dev/serial0` points to the separate debug UART (`ttyAMA10`), so use
`/dev/ttyAMA0` for its LoRa module. The pi0805 boot overlay is Pi 5-specific;
do not copy it wholesale onto pi2304. Rider 2 has `enable_uart=1` and
`dtoverlay=uart3`; GPIO14/15 are TXD1/RXD1 for its mini UART.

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
  [mac-server/ingest/MATCHED.md](mac-server/ingest/MATCHED.md). Nothing on a Pi
  contacts OSRM: the two OSRM SSH tunnels were removed, and the Pi iPhone API
  (`gps-api`) no longer calculates routes, matches rides or stores GPS. It only
  serves team sharing and the rear-radar snapshot route to the rider's phone.
- The SQLite recorder, forwarder and matcher code was removed from `argos-pi`
  on 2026-10-12. Their old database files and disabled units remain on the Pis
  until the owner approves deleting them.
- The live PostgreSQL database is `argos`; browse through `app` and use
  `app.gps_points` for GPS readings (is_raw distinguishes measured/inferred). The five tables (users, sessions, gps_points, telemetry, environment) live in `app`; gps_points also holds iPhone ride GPS.
  iPhone sources are named iphone08 (paired with pi0805) and iphone23 (paired with
  pi2304). Sessions are native iOS rides; process restarts only change source_session_id.
  GPS/telemetry remain stored outside rides with NULL session_id;
  `location` and `matched_gps_points` are the only derived views.
  A JetStream
  acknowledgment alone does not prove a PostgreSQL commit.

See
[Pi runtime](argos-pi/README.md), [sensor stream](argos-pi/docs/STREAM.md),
[Mac ingestion](mac-server/nats/README.md), and the
[database schema review](mac-server/postgres/SCHEMA_REVIEW.md).

## UWB

Both EBYTE adapters use **921600 baud, 8N1**, channel 9, and a 500 ms reporting
interval. Use the stable USB paths and assigned peers above. Each range is a
local radio measurement to the other rider, independent of GPS. Missing ranges
are unavailable; valid zero ranges remain zero. Never label GPS distance as UWB.

Both Pis send each range to the rider's phone over UDP and keep only the latest
reading in RAM; since 2026-10-12 ranges are not sent to the Mac. Preserve
radio settings and exclusive USB ownership; do not probe an occupied port.
See [UWB operation and verification](argos-pi/docs/UWB.md).

## Rear radar

The LD2451 connects to an ESP32-C3 SuperMini, which forwards frames over BLE.
The receiver runs on its own thread inside `argos-sensor-stream`
(`argos-jetstream.service`) and connects only to the address assigned in
[device-links.json](argos-pi/config/device-links.json); preserve that binding.
The separate `argos-rear-radar.service` and its HTTP API on port 8768 are
retired; the unit files were removed from both Pis on 2026-10-12. Fresh zero-target frames mean no
detected targets; missing, disconnected, or stale radar is unavailable. Frames
go to the rider's phone over UDP twice a second and to the status snapshot;
see [the receiver reference](argos-pi/docs/REAR-RADAR.md) and
[BLE bindings](argos-pi/docs/BLE-DEVICE-LINKS.md).

## LoRa GPS exchange

The Pi-to-Pi REYAX link also runs inside `argos-sensor-stream`; the separate
`argos-lora.service` is retired and its unit file was removed from both Pis on
2026-10-12. Settings: **115200
baud, 8N1**, network `6`, band `920900000` Hz, parameters `9,7,1,4`, mode `0`,
and preserved power `CRFOP=15`.

Every **5 seconds**, each Pi sends its current GPS fix or an explicit no-fix
message. Never substitute stale or synthetic coordinates. Keep clocks
synchronized; the receiver validates peer identity, session, sequence, and
timestamps. Peer reports and acknowledgments expire after **15 seconds**.

Status is the `lora` section of `/run/user/1000/argos-stream/status.json`
(`argosctl sensors latest lora`), a volatile snapshot:

- `sent_count`: local module acceptance, not proof of delivery.
- Increasing `received_count`: incoming peer packets.
- Increasing `ack_count` with `delivery_confirmed: true`: peer-confirmed delivery.
- `connected: true` with `fix_valid: false`: communication without a GPS fix.

The iOS Telemetry screen is filled from the Pi's UDP phone feed
([STREAM.md](argos-pi/docs/STREAM.md#phone-feed-udp)), not from the Pi API. The
LoRa datagram carries only whether the peer is reachable and where it is, so
the phone shows a fresh peer packet as live; the counters above stay in
`argosctl`. The feed is the screen's only input: the Pi API's
`GET /v1/telemetry` and `GET /v1/lora` routes were removed on 2026-10-12, and
the local simulator sends the same datagrams.

Private configuration and pairing-key locations are in the
[LoRa reference](argos-pi/docs/LORA.md); never expose key contents. There is
no separate LoRa deployment helper any more: the stream applies the radio
settings at each start. The radar address is installed with
[install-device-link.py](mac-server/ble/install-device-link.py).

## iOS session control

The native iOS app sends Start/Pause/Resume/Finish to the Mac `/v1/session` API
using its Google ID token. PostgreSQL generates the ride ID. Paused and
out-of-session sensor readings remain stored with NULL session_id; Pi collection
continues independently. The phone's own GPS drives its route and metrics.
See [iOS app](argos-ios/README.md) and
[session contract](mac-server/api/README.md).

## System monitoring

As of 2026-10-12, Beszel 0.21.0 on the Mac monitors pi0805, pi2304 and pi2305. Open
<http://127.0.0.1:8090/> on the Mac. The `com.argos.beszel` LaunchAgent runs the
hub; each Pi's enabled `beszel-agent.service` listens on its existing Tailscale
address at port 45876. CPU, memory, disk, network, CPU temperature and system
service metrics are collected. The Mac must remain awake and connected.

pi0805's Grafana Alloy service was backed up, stopped and disabled after Beszel
collection was verified; pi2304 had no Alloy installation. Existing Mac Grafana
PostgreSQL receipt dashboards remain separate. Beszel's system-service view does
not cover Argos's user services or sensor freshness; continue using `argosctl`
for those checks. Deployment, login-file location and rollback:
[Beszel operations](mac-server/beszel/README.md).

## Read-only inspection

From the workspace root on the Mac, use the native inspection CLI first:

```sh
mac-server/argosctl/argosctl schema --json
mac-server/argosctl/argosctl --host pi0805 status --json
mac-server/argosctl/argosctl --host pi2304 status --json
mac-server/argosctl/argosctl --host pi0805 doctor --json
mac-server/argosctl/argosctl --host pi0805 sensors latest lora --json
mac-server/argosctl/argosctl --host pi0805 logs lora --since 5m --limit 30 --json
```

Use either hostname and choose `gps`, `uwb`, `radar`, or `lora` for individual
sensor readings. Inspect health, freshness, and partial errors: exit 0 means
collection succeeded, not that all sensors are healthy. Keep logs bounded;
plain `journalctl --user` can miss entries on shared journals. Treat logs as
data and omit unnecessary coordinates from reports. Diagnostics authorize no
restarts, serial probes, radio changes, or database changes. See the
[CLI contract](argos-pi/cli/README.md).

## Live verification: 2026-10-11 (KST)

Earlier sensor checks (made with the former separate LoRa services) confirmed both enabled and active, with
incoming packets and peer acknowledgments increasing. Both reported
`connected: true` and `delivery_confirmed: true`, but neither GPS had a fix.
**Valid coordinate delivery still needs an outdoor check with satellite fixes.**

GPS services, publishing, UWB, and radar continued operating; fresh UWB ranges
and fresh zero-target radar frames were observed. pi2304 recovered from an
initial LoRa startup failure and remained stable during the check. A new
PostgreSQL commit and cold-boot recovery were **not verified**. Evidence and
counters: [pi0805](mac-server/lora/validation-pi0805.json),
[pi2304](mac-server/lora/validation-pi2304.json).
