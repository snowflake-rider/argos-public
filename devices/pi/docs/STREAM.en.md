# Direct sensor streaming

[한국어](STREAM.md) · **English**

Current flow for pi0805 (Rider 1) and pi2305 (Rider 2, replacing pi2304):

`GPSD -> argos-sensor-stream (C) -> Mac JetStream -> Mac PostgreSQL`

`UWB / rear radar / LoRa -> argos-sensor-stream (C) -> rider's phone (UDP)`, never the Mac

One `argos-jetstream` user service runs one process with a thread per sensor
(GPS via GPSD, UWB, LoRa, rear radar) and publishes GPS protobuf on
`argos.riderN.gps.batch`. The Mac raw GPS consumer stores every point in
`app.gps_points` within about a second, so there is no separate live channel;
the `gps.live` subject and its publisher were removed on 2026-10-12. GPS is the only thing
sent to the Mac. Since 2026-10-12 UWB ranges, radar frames and LoRa link
snapshots are not published to JetStream (`argos.riderN.telemetry.*` is no
longer used): they go only to the phone feed below and to the local status
snapshot. Nothing is written to SQLite on the Pi.

Map matching is not done here. The Mac matches the raw GPS it stores against its
own OSRM engine, so this process needs no OSRM tunnel or map manifest. No-fix GPS
still streams, with null coordinates and no invented position.

The direct binary does not link or open SQLite. Raw GPS waits in a bounded
RAM queue (2,048 messages / 4 MiB). Messages retain exact payload and message ID
until PubAck. When full, new readings are dropped and the counter is visible in
`argosctl doctor`; pending messages are not overwritten. A restart or power loss loses
unpublished RAM contents.

Initial broker retries run every two seconds and status snapshots every
second on the monotonic clock. Correcting the Pi's date cannot postpone
either deadline. Measurements and acknowledgements retain their UTC times.

The payload is exactly the `GpsBatch` declared in `src/proto/gps.proto`. The
per-session sequence travels only in the JetStream message ID
(`r<N>:<session>:gps:<seq>`), which the broker uses to discard a resend; the
former trailing protobuf field 5 (`source_row_id`) is no longer sent, and the
Mac never read it. Each process creates a fresh random session, preventing
collisions after restart. Raw session names have the usual `r2-` prefix.

`argosctl` reads a single overwritten status snapshot under
`/run/user/<uid>/argos-stream/status.json` on tmpfs and maps GPS/UWB diagnostics to
the stream service. Its `gps` member is the GPS body of the phone feed below,
unchanged (`fix_valid` is a boolean in both; `argosctl` still accepts the number
that streams built before 2026-10-12 wrote). A missing snapshot reports unavailable, never an older reading.
The untracked `config/direct-jetstream` marker of earlier deployments is no longer read.

Deploy the canonical `config/systemd/argos-jetstream.service` together with
`~/.config/argos/direct-stream.env` (see the example). The service retains
the existing private rider NATS credential and GPSD device ownership.

## Sensors in one process

| Sensor | Thread | Required | On failure |
| --- | --- | --- | --- |
| GPS | GPSD client | GPSD (`Requires=`) | No fix is not a failure; no-fix readings still stream |
| UWB | `UWB_DEVICE` serial reader | No (the setting is still required) | Never stops the stream: a port that does not open, or a read error, is retried every second |
| LoRa | `src/lora_link.c` on `LORA_PORT` | No (the settings are still required) | Never stops the stream: a module that does not answer is retried every second; a module reset or 3 failed commands reopen and reconfigure it |
| Rear radar | `src/radar_receiver.c`, GLib/BlueZ | No (`RADAR_ADDRESS`) | Reconnects by itself; status `disabled` when unset |

UWB is optional: a range is shown on the phone when one arrives. The stream
sends the module no commands and does not check it at start (the AT-mode start
check was removed on 2026-10-12). A module that is connected but silent is not
detected and nothing recovers it automatically: the watchdog no longer acts on
UWB. Recover a frozen module by hand ([watchdog/README.md](../watchdog/README.en.md#frozen-uwb-module)).

The threads share the latest readings in memory, so there is no local HTTP or
status-file polling between components. LoRa sends the stream's latest GPS
point, so only one GPSD client runs. LoRa reads `LORA_PORT` (and optionally
`LORA_RIDER`, which must equal `ARGOS_RIDER_ID`) from the existing
`~/.config/argos-lora/device.env`, and its key from
`~/.config/argos-lora/pair.key`. The former `argos-lora` and
`argos-rear-radar` services are removed from both Pis, and the stream unit no
longer lists them or the older GPS units as conflicts: nothing else on the Pi
opens the UART or the BLE link. Fail-fast restarts lose unpublished RAM
messages, as any restart does.

The status snapshot carries `gps`, `uwb`, `lora`, `radar` and `publishing`.
`lora` and `radar` keep the field names of the former standalone services.

Sources are in `src/`. Build with `make -C src` and run `make -C src test`. The binary uses libgps API 14 and the
nats.c static library under `~/.local/share/argos-stream-test` (override
`NATS_ROOT`). No Python runtime or SQLite library is required. Credentials come
from `~/.config/argos/jetstream.env`; the broker URL stays `nats://127.0.0.1:14222`,
a loopback SSH tunnel kept by the Mac ([Tailscale networking](TAILSCALE.en.md)).

`src/build/test-direct-runtime` is a separate test-only build hardwired to
`sim.direct.*`, `SIM_DIRECT_*` streams and `synthetic=true`. It rejects the normal
broker ports. `src/build/test-direct-pipeline` uses this executable with fake GPSD,
pseudo-terminal UWB and LoRa sources (a fake REYAX module), a fixture file
(`DIRECT_TEST_FIXTURE`) and an empty disposable JetStream broker. It checks buffering without
an available stream, subsequent GPS PubAck delivery, that no UWB, radar or LoRa
telemetry reaches JetStream, the final UWB range, one LoRa receipt with zero
transmissions by rider 2, disabled radar, and no-fix versus silent GPS.
Use a synthetic JSON-lines fixture with at least three GPS events and one UWB
event. Each line needs `sensor` and `data`, with `data.synthetic=true`.
GPS events require `ts_ms`, `latitude` and `longitude`. UWB requires `distance_m`.
Set `NATS_TEST_URL` to the isolated broker's loopback URL and `ARGOS_STREAM_STATUS`
to a new scratch path. Run `./build/test-direct-pipeline` from `src/` after
building both test executables.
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

`body` is the sensor's reading: the same object the status snapshot holds for
GPS and UWB, the radar frame without receiver diagnostics, and a short LoRa
summary. A GPS body with a fix:

```json
{"event_id":"r1:0123456789abcdef0123456789abcdef:gps:4821","rider_id":1,
 "device":"/dev/argos-gps","session":"0123456789abcdef0123456789abcdef",
 "sequence":4821,"synthetic":false,"fix_valid":true,
 "received_at_ms":1791800000000,"ts_ms":1791799999000,
 "latitude":37.6555,"longitude":126.765,"speed_kmh":18.4,"course_deg":271.5,
 "altitude_m":18.2,"satellites_used":11,"fix_quality":1,"hdop":0.8,
 "receiver_reporting":true,"receiver_age_ms":120}
```

| GPS field | Meaning |
| --- | --- |
| `event_id` | `r<N>:<session>:gps:<sequence>`, also the JetStream message ID of the same reading |
| `rider_id`, `device`, `session`, `sequence` | Rider, GPSD device path, this run's session and the reading's number in it |
| `synthetic` | `false` on a Pi; `true` only from the test build (`test-direct-runtime`) |
| `fix_valid` | Boolean: the reading has a position |
| `received_at_ms` | Pi clock when the reading was taken from GPSD |
| `ts_ms` | The receiver's own UTC time, or `null` when it reported none |
| `latitude`, `longitude` | Degrees, or `null` without a fix |
| `speed_kmh`, `course_deg`, `altitude_m`, `hdop` | Present only when the receiver reported them |
| `satellites_used`, `fix_quality` | From GPSD; 0 when unknown |
| `receiver_reporting` | True while GPSD has delivered a report from the receiver in the last three seconds, with or without a fix, so the phone can tell an indoor receiver from a missing one |
| `receiver_age_ms` | Elapsed monotonic milliseconds since the selected device's last GPSD TPV report, measured at this heartbeat. The age survives disconnects. It is `null` before the first report and absent on older streams. |

Without a fix `latitude` and `longitude` are `null` and the optional
measurements are absent. The fields of retired designs (`schema_version`,
`type`, `source`, `row_id`, `inferred`, `recorded_at_ms`) were removed on
2026-10-12; no reader used them. Readers must ignore fields they do not know,
so a phone or `argosctl` build from before that date reads the new body, and
current ones read the old.

A UWB body has three fields. A LoRa body on the listener (pi2305) has at most
six (the last three only while the peer has a GPS fix); on the sender (pi0805) it
is `connected: false`, `fix_valid: false` and `transmitted_at_ms`, the time of
its last send:

```json
{"peer_address":"AA02","received_at_ms":1791764698683,"distance_m":0.41}
{"connected":true,"received_at_ms":1791765155653,"fix_valid":true,
 "latitude":37.65,"longitude":126.77,"fix_at_ms":1791765155000}
```

The LoRa link counters and signal strength stay in the status snapshot for `argosctl`. `seq` increases across all kinds within a
session. A lost datagram is not resent; the next one supersedes it, and the
phone treats a silent feed as stale. `argosctl status` reports
`publishing.phone_push`, `phone_push_sent` and `phone_push_failed`. The iOS app
listens on port 8770.

## Removed components

The SQLite forwarder and matcher (`gps_forwarder.c`, `gps_matcher.c`) and their
tests were removed after Mac PostgreSQL delivery of the direct stream was
confirmed on 2026-10-12. They were last present at commit `ae756f6`.
