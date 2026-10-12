# Direct sensor streaming

Current flow on both Pis:

`GPSD -> argos-sensor-stream (C) -> Mac JetStream -> Mac PostgreSQL`

`UWB / rear radar / LoRa -> argos-sensor-stream (C) -> Mac JetStream (ARGOS_EVENTS)`

One `argos-jetstream` user service runs one process with a thread per sensor
(GPS via GPSD, UWB, LoRa, rear radar) and publishes GPS protobuf on
`argos.riderN.gps.batch`. The Mac raw GPS consumer stores every point in
`app.gps_points` within about a second, so there is no separate live channel;
the `gps.live` subject and its publisher were removed on 2026-10-12. UWB ranges, radar snapshots and LoRa link
snapshots are published as JSON on
`argos.riderN.telemetry.uwb|radar|lora` in `ARGOS_EVENTS`. Radar and LoRa are
sent at most once a second and only when they change. Telemetry is best effort:
a refused event is dropped and that kind is skipped for a minute, so it never
delays GPS. Nothing is written to SQLite on the Pi.

Map matching is not done here. The Mac matches the raw GPS it stores against its
own OSRM engine, so this process needs no OSRM tunnel or map manifest. No-fix GPS
still streams, with null coordinates and no invented position.

The direct binary does not link or open SQLite. Raw GPS and telemetry share a bounded
RAM queue (2,048 messages / 4 MiB). Messages retain exact payload and message ID
until PubAck. When full, new readings are dropped and the counter is visible in
`argosctl doctor`; pending messages are not overwritten. A restart or power loss loses
unpublished RAM contents.

`GpsBatch.source_row_id` now carries a per-session sequence for the direct path,
not a SQLite row ID. Each process creates a fresh random session, preventing
collisions after restart. Raw session names have the usual `r2-` prefix. The
existing raw consumer contract is retained.

`argosctl` reads a single overwritten status snapshot under
`/run/user/<uid>/argos-stream/status.json` on tmpfs and maps GPS/UWB diagnostics to
the stream service. A missing snapshot reports unavailable, never an older reading.
The untracked `config/direct-jetstream` marker of earlier deployments is no longer read.

Deploy the canonical `config/systemd/argos-jetstream.service` together with
`~/.config/argos/direct-stream.env` (see the example). The service retains
the existing private rider NATS credential and GPSD device ownership.

## Sensors in one process

| Sensor | Thread | Required | On failure |
| --- | --- | --- | --- |
| GPS | GPSD client | GPSD (`Requires=`) | No fix is not a failure; no-fix readings still stream |
| UWB | `UWB_DEVICE` serial reader | Yes | Exit 1 if the port does not open or the module does not answer AT mode at start; later a read error reopens the port and keeps reading, and exit 1 only if it stays unopenable for 30 s |
| LoRa | `src/lora_link.c` on `LORA_PORT` | Yes | Exit 1 at start, on module reset or 3 failed commands |
| Rear radar | `src/radar_receiver.c`, GLib/BlueZ | No (`RADAR_ADDRESS`) | Reconnects by itself; status `disabled` when unset |

The UWB start check enters AT mode (`+++` → `AT_MODE`) and returns to ranging
(`AT+EXIT`), because an open port alone only proves the USB serial adapter.
This pauses ranging for about two seconds at each start. A module that is
connected but silent is not detected here; the watchdog's USB power cycle covers
it.

The threads share the latest readings in memory, so there is no local HTTP or
status-file polling between components. LoRa sends the stream's latest GPS
point, so only one GPSD client runs. LoRa reads `LORA_PORT` (and optionally
`LORA_RIDER`, which must equal `ARGOS_RIDER_ID`) from the existing
`~/.config/argos-lora/device.env`, and its key from
`~/.config/argos-lora/pair.key`. The unit's `Conflicts=` stops the former
`argos-lora` and `argos-rear-radar` services, which would hold the same UART
and BLE link. Fail-fast restarts lose unpublished RAM messages, as any restart
does.

The status snapshot carries `gps`, `uwb`, `lora`, `radar` and `publishing`.
`lora` and `radar` keep the field names of the former standalone services.

Sources are in `src/`. Build with `make -C src` and run `make -C src test`. The binary uses libgps API 14 and the
nats.c static library under `~/.local/share/argos-stream-test` (override
`NATS_ROOT`). No Python runtime or SQLite library is required. Credentials come
from `~/.config/argos/jetstream.env`; the broker URL stays `nats://127.0.0.1:14222`,
a loopback SSH tunnel kept by the Mac ([Tailscale networking](TAILSCALE.md)).

`src/build/test-direct-runtime` is a separate test-only build hardwired to
`sim.direct.*`, `SIM_DIRECT_*` streams and `synthetic=true`. It rejects the normal
broker ports. `src/build/test-direct-pipeline` uses this executable with fake GPSD,
pseudo-terminal UWB and LoRa sources (a fake REYAX module), simulator CLI
fixtures and an empty disposable JetStream broker. It checks buffering without
an available stream, subsequent GPS PubAck delivery, one UWB event per range,
and the UWB, LoRa and disabled-radar status sections.
Never run native pipeline integration tests against production NATS.

## Phone feed (UDP)

With `ARGOS_PHONE_UDP=<Tailscale IPv4>:<port>` in `direct-stream.env`, the stream
also sends each latest reading to the rider's phone as one UDP datagram: GPS on
every GPSD report, each UWB range, the radar frame twice a second and the LoRa
snapshot once a second. The Pi only sends; it opens no listening port and expects
no reply. The target must be a Tailscale address (`100.64.0.0/10`), because the
datagrams are plaintext and rely on Tailscale for encryption and access control;
any other address stops the service at start. Unset, the feed is disabled.

```json
{"v":1,"kind":"gps|uwb|radar|lora","device":"pi0805","rider_id":1,"session":"…",
 "seq":42,"sent_at_ms":1791733853332,"body":{}}
```

`body` is the same JSON the stream publishes for that sensor (the radar frame
without receiver diagnostics). `seq` increases across all kinds within a
session. A lost datagram is not resent; the next one supersedes it, and the
phone treats a silent feed as stale. `argosctl status` reports
`publishing.phone_push`, `phone_push_sent` and `phone_push_failed`. The iOS app
listens on port 8770.

## Removed components

The SQLite forwarder and matcher (`gps_forwarder.c`, `gps_matcher.c`) and their
tests were removed after Mac PostgreSQL delivery of the direct stream was
confirmed on 2026-10-12. They were last present at commit `ae756f6`.
