# Argos Pi architecture

What runs on each Raspberry Pi today, and where to read it. The Pis only send:
storage, map matching and the API are on the Mac (see `AGENTS.md` in the parent
workspace). Operational detail is in [docs/STREAM.md](docs/STREAM.md).

## One process, one thread per sensor

`argos-jetstream.service` runs one binary, `src/build/argos-sensor-stream`
(`main()` in [`src/sensor_stream.c`](src/sensor_stream.c)). It keeps no disk
state: readings live in RAM, and the only file it writes is a status snapshot
on tmpfs.

```mermaid
flowchart LR
  GPSD[argos-gpsd.service<br>gpsd on :2947] --> G[read_gps thread]
  UWB[USB UWB module] --> U[read_uwb thread]
  LORA[REYAX LoRa UART] <--> L[read_lora thread]
  BLE[Rear radar, BLE via BlueZ] --> R[read_radar thread]
  G -->|protobuf| Q[RAM queue] --> M[main loop] -->|JetStream publish, SSH tunnel 127.0.0.1:14222| MAC[(Mac broker)]
  G -->|latest fix| L
  G & U -->|JSON datagram| PH[Rider's phone, UDP over Tailscale]
  L & R --> P[push_phone_feed thread] -->|JSON datagram| PH
  M -->|every second| ST[/run/user/UID/argos-stream/status.json/]
  ST --> CTL[argosctl] --> WD[argos-watchdog.timer]
```

| Thread | Does | Goes to |
| --- | --- | --- |
| `read_gps` | One `gps_data_point` per second from GPSD, fix or no fix | Mac (protobuf) and phone (`gps`) |
| `read_uwb` | Range lines from the USB module, filtered to the peer rider's address (`AA02` for rider 1, `AA01` for rider 2) | Phone (`uwb`) |
| `read_lora` | Exchanges this rider's latest GPS point with the peer Pi every 5 s | Shared state, then phone |
| `read_radar` | Only when `RADAR_ADDRESS` is set: BLE notifications from the rear radar | Shared state, then phone |
| `push_phone_feed` | Timer: pushes the radar snapshot twice a second and the LoRa peer state once a second | Phone (`radar`, `lora`) |
| main loop | Publishes the queue head to JetStream, reconnects, writes the status snapshot | Mac, status file |

### GPS to the Mac

- Each reading is encoded as an `argos.GpsBatch` protobuf holding one point
  (`gps_protobuf.c`). The per-run sequence number is not in the payload; it
  travels in the message ID.
- Subject `argos.rider<N>.gps.batch`, expected stream `ARGOS_RIDER<N>_GPS`. The
  message ID `r<N>:<session>:gps:<seq>` lets the broker discard a resend.
- The queue holds at most 2048 messages or 4 MiB. The main loop publishes the
  head synchronously and removes it only after the broker acknowledges it; a
  failed publish stays in RAM and is retried after one second. When the queue
  is full, new readings are dropped and counted (`dropped_messages`).
- The broker is reached at `NATS_URL` (`nats://127.0.0.1:14222`), a loopback
  port the Mac forwards over SSH on Tailscale. A stop or restart loses whatever
  is still queued; the count is logged.

### Everything to the phone

When `ARGOS_PHONE_UDP` is set, every reading is also sent as one JSON datagram
(`v`, `kind`, `device`, `rider_id`, `session`, `seq`, `sent_at_ms`, `body`).
The GPS `body` is built once per reading by `gps_payload()` and is the same
object the status snapshot stores; its fields are listed in
[docs/STREAM.md](docs/STREAM.md#phone-feed-udp).
Nothing is received on that socket and nothing is retried: the next datagram
supersedes a lost one. The target must be a Tailscale address (100.64.0.0/10)
or loopback, because the feed is plaintext. UWB, radar and LoRa leave the Pi
only this way.

### Status snapshot

Once a second the main loop overwrites `ARGOS_STREAM_STATUS`
(`/run/user/<uid>/argos-stream/status.json`) with the latest GPS, UWB, LoRa and
radar readings and the publishing counters. `argosctl` reads this file; when
the stream is not running it reports `unavailable`, never an older reading.

### Fail-fast rules

| Situation | Result |
| --- | --- |
| Missing or invalid environment (`GPSD_DEVICE`, `UWB_DEVICE`, `LORA_PORT`, `LORA_KEY_FILE`, `ARGOS_STREAM_STATUS`, rider, radar or phone address) | Exit 2 before opening hardware |
| UWB port cannot be opened, or the module does not answer AT mode, at start | Exit 1 |
| LoRa module cannot be configured at start | Exit 1 |
| LoRa module resets, or fails three commands in a row | Exit 1 |
| UWB read error | Reopen the port; exit 1 only if it stays gone for 30 s |
| No GPS fix, GPSD down, radar absent, broker unreachable | Keep running and retry |

`Restart=always` in the unit brings the process back after five seconds.

## Reading order for `src/`

| File | What it does |
| --- | --- |
| `sensor_stream.c` | `main()`, the threads above, the RAM queue, phone datagrams and the status snapshot. Start here. |
| `gps_bus.c` | Reads `ARGOS_RIDER_ID` and opens the NATS connection and JetStream context from `NATS_URL`, `NATS_USER`, `NATS_PASSWORD`. |
| `gps_data.h` | `gps_data_point`: the one measurement type, with a `*_valid` flag per field. |
| `gpsd_reader.c` | libgps client. Collects TPV and SKY reports for about a second, returns one point, expires values older than three seconds and reconnects every two. |
| `gps_protobuf.c`, `generated/gps.pb.*`, `proto/` | Validating encode and decode of `argos.GpsBatch` with nanopb. `generated/` is checked in; `tools/generate-protobuf.sh` rebuilds it. |
| `gps_session.c` | UUID v4 from `getrandom`, used as the per-run session ID. |
| `uwb_sensor.c` | Opens and locks the UWB serial port, reads lines, parses range reports, sends AT commands. |
| `lora_link.c` | Drives the REYAX module: enforces radio settings, loads the key, sends this rider's report in its time slot, acknowledges the peer's. |
| `lora_protocol.c` | Pure packet encode, decode, replay and freshness rules for the LoRa exchange. |
| `radar_receiver.c` | BlueZ over D-Bus (GLib): finds the pinned address, connects, subscribes to Nordic UART notifications, keeps a thread-safe snapshot. |
| `radar_protocol.c` | Pure line decoder for radar frames and the per-target warning level. |
| `third_party/nanopb`, `third_party/cjson` | Vendored protobuf runtime and JSON library. |

Not part of the stream binary: `find_module.c` + `find_module_main.c`
(`find-modules`, a read-only inventory of the GPS, UWB and LoRa ports) and
`uwb_main.c` (`uwb-sensor`, a standalone UWB reader for bench work). Like
the stream and every test, both are built by `src/Makefile`.
`src/tests/` holds the C tests; `test_sensor_stream.c` includes
`sensor_stream.c` and drives it with pseudo-terminals and a loopback socket.

## Around the stream

| Path | Role |
| --- | --- |
| `gps-logger/run-gpsd` | Launcher for `argos-gpsd.service`: starts the user-local `gpsd` on the GPS receiver. pi0805 overrides the device in `config/pi0805/argos-gpsd.service.d/`. The stream unit requires this service. |
| `cli/` | `argosctl`: read-only inspection. Combines the status snapshot, `systemctl`, `journalctl` and device discovery into JSON (`status`, `doctor`, `sensors`, `logs`). Never restarts or reconfigures anything. |
| `watchdog/` | `argos-watchdog`, run each minute by `argos-watchdog.timer`: reads `argosctl status --json` and restarts a failed service or, where configured, power-cycles USB for a frozen UWB module. |
| `config/systemd/` | The four unit templates: `argos-gpsd.service`, `argos-jetstream.service`, `argos-watchdog.service`, `argos-watchdog.timer`. |
| `config/*.env.example` | `jetstream.env` (broker URL, credentials, rider), `direct-stream.env` (device paths, radar address, phone target), `watchdog.env`. |
| `config/pi0805/`, `config/device-links.json` | Per-device overrides and the radar pairing table. |
| `config/sensors-package.files`, `tests/` | Allowlist for `make package-sensors` and its membership test. |
| `camera-stream/` | Separate video experiment; not part of the sensor stream and not yet decided. |
