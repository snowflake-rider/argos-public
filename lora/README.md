# Paired LoRa GPS exchange

`src/main.c` runs the Pi-to-Pi REYAX link. Each Pi reads its existing local
GPSD service, sends its latest GPS fix or an explicit no-fix message every
five seconds, and acknowledges accepted messages from the other rider.
This service does not change GPS recording, UWB ranging, or database ingestion.

Read the workspace [GPIO.md](../../GPIO.md) before changing wiring. Both LoRa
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

## Status and read-only verification

The service atomically replaces `%t/argos-lora/status.json` (normally
`/run/user/1000/argos-lora/status.json`) while running and removes it on a
clean exit. Consumers must check `observed_at_ms` as well as peer freshness;
a saved file is not proof that the process is still running.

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
ssh pi0805 'systemctl --user is-active argos-lora.service; systemctl --user is-enabled argos-lora.service; cat /run/user/1000/argos-lora/status.json'
```

Compare two status snapshots on each Pi to verify that received and ACK
counters increase. `connected=true` and `delivery_confirmed=true` can accompany
`fix_valid=false`: that proves exchange of no-fix GPS status, not delivery of
valid coordinates. Coordinate delivery requires actual satellite fixes.

## Build and deployment

The runtime is C and reuses `src/src/gpsd_reader.c`, bundled cJSON, and the
existing GPSD 3.25/libgps API 14 runtime. Protocol tests run on the Mac:

```bash
make -C argos-pi/lora test
```

On a provisioned Pi, `make -C ~/argos-pi/lora all test` builds the native
runtime and runs the protocol tests. The normal deployment entry point is
the host-side script, run from the Mac workspace:

```bash
python3 mac-server/lora/deploy.py
```

The script deploys the same LoRa source to both Pis, builds/tests before
stopping the prior LoRa service, and enables the **user** unit
`argos-lora.service`. It backs up existing LoRa source and configuration
under `~/.local/state/argos-lora/<UTC timestamp>/` on each Pi. Per-device UART,
rider, and GPSD paths live in `~/.config/argos-lora/device.env`.

The deployment generates or reuses the private Mac pairing key at
`~/.config/argos/lora-pair.key` and transfers it through SSH standard input
to `~/.config/argos-lora/pair.key`. Keep these files private. The key and raw
GPS packets are not printed in service logs. The key is reapplied at each
startup because REYAX clears it on reset.

The unit uses `Restart=on-failure` with a five-second delay. After a radio
`+READY`/`+RESET` indication, the process stops transmitting and exits with a
failure so systemd can reapply the paired settings and encryption. Three
consecutive failed send commands also trigger recovery. Peer silence alone
does not restart or reconfigure the radio; peer status expires normally.
SIGINT/SIGTERM shut down the GPSD reader and remove the status file.

This reset behavior follows the [REYAX AT command guide](https://reyax.com/upload/products_download/download_file/LoRa%20AT%20Command%20RYLR40x_RYLR89x_EN.pdf):
the radio reports `+READY` after reset, and its encryption key, frequency,
and RF parameters must be reapplied after initialization.

## Retained legacy tools

`lora_uart.py`, `field_monitor.py`, and `argos-lora-field-test.service` remain
legacy STM32 field-test tools. They are not the Pi-to-Pi runtime. The paired
service conflicts with the old field-test unit, which remains disabled.
Do not run those tools concurrently with the paired service or apply their
old radio addresses to this pair.
