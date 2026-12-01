# One-way LoRa GPS link (rider 1 to rider 2)

[한국어](LORA.md) · **English**

`src/lora_link.c` runs the Pi-to-Pi REYAX link on a thread of the sensor
stream. It is one-way: pi0805 (rider 1) sends the stream's latest GPS fix, or
an explicit no-fix message, every five seconds, and pi2305 (rider 2) only
listens. Rider 1 therefore never shows a LoRa peer. Nothing is acknowledged
over the air. LoRa is optional: it never stops the stream.

Read the workspace [GPIO.md](../../../docs/hardware/GPIO.en.md) (parent workspace) before changing wiring. Both LoRa
modules use GPIO14/15, 3.3 V, and GND; UART device names differ between Pis.

| Device | Rider | LoRa UART | Radio address | Peer address | GPSD device |
| --- | --- | --- | --- | --- | --- |
| `pi0805` | 1 | `/dev/ttyAMA0` | 201 | 202 | `/dev/ttyAMA2` |
| `pi2305` | 2 | `/dev/ttyAMA0` | 202 | 201 | `/dev/ttyAMA2` |

Both are Pi 5 boards: `/dev/serial0` is the separate debug UART; use
`/dev/ttyAMA0` for LoRa. Rider 2's hardware moved from pi2304 on 2026-10-12;
that Pi 4 used `/dev/serial0` → `/dev/ttyS0` for LoRa and `/dev/ttyAMA3` for GPS.
The radio addresses, roles and shared pairing key stay with the transferred
hardware. Both radios use UART 115200, network 6, band 920900000 Hz, parameters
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
acknowledgment: lost updates are superseded by the next five-second message,
and delivery shows as `received_count` increasing on pi2305. Counters reset
when the radio is opened again (stream restart or module reset).

The application acknowledgment (`AG1,A,…`) was removed on 2026-10-12. Only
`argosctl` displayed it, and on these half-duplex radios it collided with the
next position: one direction was lost for 26 minutes that day. A build from
before the removal still sends acknowledgments; they are ignored.

Send timing: rider 1 sends every five seconds; rider 2 never sends.

The link was two-way until 2026-10-12. It was made one-way because a REYAX
module that has just sent misses a frame starting less than about 2.5 s after
its own send began: with both riders sending 2.5 s apart and no acknowledgment
in between, pi2304 received only 20 of 40 reports (the radios and the air were
fine: a passive listener on the same module received every frame). A listener
that never sends has no such gap. To make it two-way again, keep at least 3 s
between the two riders' sends (a 6 s cycle delivered 39 of 40 both ways).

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
| `transmitted_at_ms` | Sender only (pi0805): wall-clock time of the last such send. It is also in the phone's LoRa body, where rider 1's phone shows it as the working radio |
| `received_count` | Newly accepted peer GPS/no-fix packets |
| `received_at_ms`, `age_ms`, `sent_at_ms` | Peer receipt time, monotonic receipt age, and send time |
| `fix_valid` | Peer has a fresh, valid coordinate fix |
| `latitude`, `longitude`, `fix_at_ms` | Present only while the peer fix is valid |
| `rssi_dbm`, `snr_reported` | Last accepted peer packet's radio measurements; SNR keeps the module's reported integer |

From the Mac workspace:

```bash
tools/argosctl/argosctl --host pi0805 status --json
tools/argosctl/argosctl --host pi2305 status --json
tools/argosctl/argosctl --host pi0805 logs lora --since 3m --limit 25 --json
ssh pi0805 'systemctl --user is-active argos-jetstream.service; cat /run/user/1000/argos-stream/status.json'
```

Compare two status snapshots: `sent_count` increases on pi0805 and
`received_count` on pi2305 (pi0805 stays at `connected=false`, `received_count`
0, and pi2305 at `sent_count` 0). `connected=true` can accompany
`fix_valid=false`: that proves exchange of no-fix GPS status, not delivery of
valid coordinates. Coordinate delivery requires actual satellite fixes.

## Build and deployment

The protocol (`src/lora_protocol.c`) and radio (`src/lora_link.c`) are C
and built into `src/build/argos-sensor-stream`, which
also owns GPSD; the radio receives the stream's latest GPS point instead of
running its own GPSD client. Protocol tests run on the Mac or the Pi:

```bash
make -C devices/pi/src test
```

The in-process radio (configuration, receiving, sending and reopening after a reset) is tested
against a fake REYAX module in the same `make -C src test`.

Per-device UART and rider stay in `~/.config/argos-lora/device.env` (`LORA_PORT`,
`LORA_RIDER`); the stream unit reads that file. `LORA_GPS_DEVICE` is no longer
used. The pairing key stays at `~/.config/argos-lora/pair.key`. For the pi2305
replacement it was copied through SSH from the active key file selected by
pi0805's running stream, preserving the existing pair. The Mac's private
`~/.config/argos/lora-pair.key` is the original provisioning copy. Keep these
files private. The key and raw GPS packets are
not printed in service logs. The key is reapplied at each startup because REYAX
clears it on reset.

The former `argos-lora.service`, `lora/` directory and `argos-lora` binary (including
`--probe`) are removed from the source and from both Pis, and so is the Mac-side
`server/lora/deploy.py`. There is no separate LoRa deployment: pull `main`,
run `make -C src` and restart `argos-jetstream.service`.

LoRa is optional. Its thread opens the module, applies the paired settings and
the key, and retries every second while the module does not answer (`LoRa
unavailable: …; retrying` in the journal); GPS, UWB and the radar run
meanwhile. After a radio `+READY`/`+RESET` indication, or three consecutive
failed send commands, the thread closes the port and opens it again, which
reapplies the paired settings and encryption; the stream keeps running. Peer silence alone does not
restart or reconfigure the radio; peer status expires normally.
