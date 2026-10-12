# Paired LoRa GPS exchange

`src/main.c` runs the Pi-to-Pi REYAX link. Each Pi reads its existing local
GPSD service, sends its latest GPS fix or an explicit no-fix message every
five seconds, and acknowledges accepted messages from the other rider.
This service does not change GPS recording, UWB ranging, or database ingestion.

Read the workspace [GPIO.md](../../GPIO.md) (parent workspace) before changing wiring. Both LoRa
modules use GPIO14/15, 3.3 V, and GND; UART device names differ between Pis.

| Device | Rider | LoRa UART | Radio address | Peer address | GPSD device |
| --- | --- | --- | --- | --- | --- |
| `pi0805` | 1 | `/dev/ttyAMA0` | 201 | 202 | `/dev/ttyAMA2` |
| `pi2304` | 2 | `/dev/serial0` → `/dev/ttyS0` | 202 | 201 | `/dev/ttyAMA3` |

On pi0805, `/dev/serial0` is the separate debug UART; use `/dev/ttyAMA0` for
LoRa. Both radios use UART 115200, network 6, band 920900000 Hz, parameters
`9,7,1,4`, and mode 0. Radio power is left unchanged. The service holds an
exclusive UART lock; do not run another reader or AT tool on that port.

## Protocol and measurement validity

The ASCII payload is versioned as `AG1` and limited to 240 bytes:

```text
AG1,G,<rider>,<session>,<sequence>,<sent_ms>,<fix_ms>,<latitude>,<longitude>
AG1,G,<rider>,<session>,<sequence>,<sent_ms>,0,-,-
AG1,A,<acknowledging_rider>,<original_session>,<original_sequence>,<sent_ms>
```

Each process starts with a random nonzero 64-bit session, encoded as 16
lowercase hexadecimal digits. Sequence numbers increase for each GPS message.
Coordinates have six decimal places. A no-fix message explicitly removes a
previous peer position; missing coordinates are never replaced with zeroes or
synthetic positions.

The sender requires a valid GPSD position and UTC fix time less than three
seconds old. The receiver checks the REYAX sender address, rider ID, declared
payload length, canonical field encoding, coordinate ranges, and timestamps.
Packets expire after 15 seconds; clocks may be at most two seconds ahead.
A received fix must also be less than five seconds older than its packet.
Duplicate and reordered GPS packets are rejected by session/sequence and
strictly increasing send time. Keep both Pi clocks synchronized.

An acknowledgment must identify the current local session and pending
sequence, come from the configured peer, and arrive within 15 seconds.
REYAX `+OK` proves local command completion; only the peer acknowledgment
confirms delivery. Lost updates are superseded by the next five-second
message. Counters reset when the service restarts.

Send timing: rider 1 sends on every fifth wall-clock second and rider 2 2.5 s
later, re-aligned on every send. A position that falls due while an
acknowledgment is going out waits one more second. Sending it straight behind
the acknowledgment made the peer's module miss it every cycle (measured on
2026-10-12: one direction lost for 26 minutes while the other kept working).

## Status and read-only verification

The radio runs on a thread of the sensor stream (`src/lora_link.c`). The stream
writes the link state as the `lora` section of
`/run/user/<uid>/argos-stream/status.json`, refreshed every 250 ms in memory and
written every second. Consumers must check `observed_at_ms` as well as peer
freshness; a saved file is not proof that the process is still running.

| Field | Meaning |
| --- | --- |
| `rider_id`, `peer_rider_id` | Local and expected peer identities |
| `connected` | A valid peer GPS/no-fix packet is less than 15 seconds old |
| `sent_count` | Local GPS sends completed with module `+OK` |
| `received_count` | Newly accepted peer GPS/no-fix packets |
| `ack_count` | Distinct current GPS sends acknowledged by the peer |
| `delivery_confirmed` | A matching peer acknowledgment is less than 15 seconds old |
| `received_at_ms`, `age_ms`, `sent_at_ms` | Peer receipt time, monotonic receipt age, and send time |
| `fix_valid` | Peer has a fresh, valid coordinate fix |
| `latitude`, `longitude`, `fix_at_ms` | Present only while the peer fix is valid |
| `rssi_dbm`, `snr_reported` | Last accepted peer packet's radio measurements; SNR keeps the module's reported integer |

From the Mac workspace:

```bash
mac-server/argosctl/argosctl --host pi0805 status --json
mac-server/argosctl/argosctl --host pi2304 status --json
mac-server/argosctl/argosctl --host pi0805 logs lora --since 3m --limit 25 --json
ssh pi0805 'systemctl --user is-active argos-jetstream.service; cat /run/user/1000/argos-stream/status.json'
```

Compare two status snapshots on each Pi to verify that received and ACK
counters increase. `connected=true` and `delivery_confirmed=true` can accompany
`fix_valid=false`: that proves exchange of no-fix GPS status, not delivery of
valid coordinates. Coordinate delivery requires actual satellite fixes.

## Build and deployment

The protocol (`src/lora_protocol.c`) and radio (`src/lora_link.c`) are C
and built into `src/build/argos-sensor-stream`, which
also owns GPSD; the radio receives the stream's latest GPS point instead of
running its own GPSD client. Protocol tests run on the Mac or the Pi:

```bash
make -C argos-pi/src test
```

The in-process radio (configuration, peer ACK and reset handling) is tested
against a fake REYAX module in the same `make -C src test`.

Per-device UART and rider stay in `~/.config/argos-lora/device.env` (`LORA_PORT`,
`LORA_RIDER`); the stream unit reads that file. `LORA_GPS_DEVICE` is no longer
used. The pairing key stays at `~/.config/argos-lora/pair.key`: generated or
reused from the Mac's `~/.config/argos/lora-pair.key` and transferred through
SSH standard input. Keep these files private. The key and raw GPS packets are
not printed in service logs. The key is reapplied at each startup because REYAX
clears it on reset.

The former `argos-lora.service`, `lora/` directory and `argos-lora` binary (including
`--probe`) are removed from the source and from both Pis, and so is the Mac-side
`mac-server/lora/deploy.py`. There is no separate LoRa deployment: pull `main`,
run `make -C src` and restart `argos-jetstream.service`.

LoRa is required and fail-fast. The stream does not start publishing unless the
module answers, accepts the paired settings and the key. After a radio
`+READY`/`+RESET` indication, or three consecutive failed send commands, the
stream exits with status 1 and systemd restarts it after five seconds, which
reapplies the paired settings and encryption. Peer silence alone does not
restart or reconfigure the radio; peer status expires normally.
