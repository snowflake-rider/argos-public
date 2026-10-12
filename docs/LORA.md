# Paired LoRa GPS exchange

`src/lora_link.c` runs the Pi-to-Pi REYAX link on a thread of the sensor
stream. Each Pi sends the stream's latest GPS fix, or an explicit no-fix
message, every six seconds and receives the other rider's. Nothing is
acknowledged over the air. LoRa is optional: it never stops the stream.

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

REYAX `+OK` proves local command completion, not delivery. There is no
acknowledgment: lost updates are superseded by the next six-second message,
and delivery shows as the peer's own `received_count` increasing. Counters reset
when the radio is opened again (stream restart or module reset).

The application acknowledgment (`AG1,A,…`) was removed on 2026-10-12. Only
`argosctl` displayed it, and on these half-duplex radios it collided with the
next position: one direction was lost for 26 minutes that day. A build from
before the removal still sends acknowledgments; they are ignored.

Send timing: rider 1 sends on every sixth wall-clock second and rider 2 3 s
later, re-aligned on every send, so the two radios never transmit together.

The 3 s spacing is required. A module that has just sent misses a frame that
starts less than about 2.5 s after its own send began. With the earlier 5 s
cycle (2.5 s spacing) and no acknowledgment in between, pi2304 received only
20 of 40 reports and pi0805 32 of 40 (measured 2026-10-12; the radios and the
air were fine: a passive listener on the same module received every frame).
With the 6 s cycle both directions delivered 39 of 40, the same as the old
acknowledged exchange. Do not shorten the spacing below 3 s.

## Status and read-only verification

The radio runs on a thread of the sensor stream (`src/lora_link.c`). The stream
writes the link state as the `lora` section of
`/run/user/<uid>/argos-stream/status.json`, refreshed every second in memory and
written every second. Consumers must check `observed_at_ms` as well as peer
freshness; a saved file is not proof that the process is still running.

| Field | Meaning |
| --- | --- |
| `rider_id`, `peer_rider_id` | Local and expected peer identities |
| `connected` | A valid peer GPS/no-fix packet is less than 15 seconds old |
| `sent_count` | Local GPS sends completed with module `+OK` |
| `received_count` | Newly accepted peer GPS/no-fix packets |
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

Compare two status snapshots on each Pi to verify that `received_count`
increases on both. `connected=true` can accompany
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

The in-process radio (configuration, receiving, sending and reopening after a reset) is tested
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

LoRa is optional. Its thread opens the module, applies the paired settings and
the key, and retries every second while the module does not answer (`LoRa
unavailable: …; retrying` in the journal); GPS, UWB and the radar run
meanwhile. After a radio `+READY`/`+RESET` indication, or three consecutive
failed send commands, the thread closes the port and opens it again, which
reapplies the paired settings and encryption; the stream keeps running. Peer silence alone does not
restart or reconfigure the radio; peer status expires normally.
