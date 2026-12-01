# EBYTE UWB ranging over USB

[한국어](UWB.md) · **English**

## Current status

On both Pis `argos-sensor-stream` reads UWB ranges, sends each one to the
rider's phone ([phone feed](STREAM.en.md#phone-feed-udp)) and keeps the latest in a
local RAM snapshot for `argosctl`. Since 2026-10-12 UWB is not sent to the Mac:
it only lets the two riders see their distance on the phone. No UWB history is recorded on the Pi. pi0805 reads
peer `AA02`; pi2305 reads peer `AA01`. The reader preserves existing radio
settings: it sends the module no commands and only reads. UWB is optional: a
port that does not open, or a read error, is retried every second and never
stops the stream (see [STREAM.md](STREAM.en.md)).
Only matching, valid peer ranges are sent; no range means no event, not
zero distance.

Rider 2's USB adapter `5CDB259220` moved from pi2304 to pi2305 on 2026-10-12.
The module retains its radio settings; the dated pi23/pi2304 measurements below
are historical records of the same hardware on the previous host.

See [the pi0805 profile](PI0805-SENSORS.en.md) for the complete single-Pi build,
wiring, service installation, and current verification limits.

## Native C verification (2026-10-10)

Both Pis built and ran the C implementation at commit `1c62b87`. The C tool
configured the pair, verified all settings before and after module reset,
and captured 30 seconds of live ranging. Both commands exited successfully,
each with 59 matching range packets and no unrecognized serial lines.

| Pi | Peer | Samples | Reported distance | Mean |
| --- | --- | --- | --- | --- |
| rider1 / pi0805 | AA02 | 59 | 5–27 cm | 17.31 cm |
| rider2 / pi23 | AA01 | 59 | 5–26 cm | 16.97 cm |

Captures are saved on each Pi as
`~/.local/state/argos-uwb/verification-c-20261010.jsonl`. These are reported
ranges, not a calibration result. No Pi reboot or USB power cycle was tested.
The parser and serial-framing tests passed on both Pis; rider1 also passed
the xmake release build/test. AddressSanitizer and UndefinedBehaviorSanitizer
passed on the Mac and rider1. Rider2 passed UndefinedBehaviorSanitizer;
AddressSanitizer could not initialize its address space on that Pi.

## Earlier Python verification (2026-10-10, 15:44 KST)

Both USB modules detected and ranged to each other using reader commit
`2891141`. Both report firmware `7530-0-11`, channel 9, one responder, and a
500 ms reporting interval. Each 30-second capture exited successfully with
60 matching range packets and no unrecognized serial lines.

| Pi | Role / address | Peer | Samples | Reported distance | Mean |
| --- | --- | --- | --- | --- | --- |
| rider1 / pi0805 | Initiator AA01 | AA02 | 60 | 16–25 cm | 20.63 cm |
| rider2 / pi23 | Responder AA02 | AA01 | 60 | 16–24 cm | 20.12 cm |

Example live frames: rider1 `P0,02AA,18cm,16dB`; rider2 `P,01AA,21cm`.
These are radio-ranging observations, not calibrated ground-truth distances.
Both Pis passed all seven parser/serial-command tests. The configuration was
read back and each module reset before this capture. No full Pi reboot or USB
power-cycle test was performed. Captures are saved on each Pi under
`~/.local/state/argos-uwb/verification-20261010.jsonl`.

## Operation

`src/uwb_sensor.c` reads the EWM550-7G9T10SP one-to-many firmware over an
EWT550 USB test board (921600 baud, 8N1) with termios, poll and flock. The
stream and the bench reader `uwb_main.c` (`uwb-sensor`) both use it, and
neither sends the module a command.

Build from `~/argos-pi/src`:

```sh
make build/uwb-sensor build/test-uwb-sensor
./build/test-uwb-sensor
```

The reusable header is `src/uwb_sensor.h`. `uwb_parse()` normalizes one packet;
`uwb_open()`, `uwb_read_line()`, and `uwb_close()` manage the serial connection.
The reader retains fragmented input, rejects invalid/nonfinite values, drops
oversized or NUL-containing frames, and detects disconnects. Ctrl+C closes the
port and restores its original terminal settings.

Always select a stable USB path explicitly: the webcam on rider1 also exposes a
serial port.

```sh
ls -l /dev/serial/by-id/
```

Read actual range packets on both Pis. `--require-range` exits 2 if the
specified peer does not produce a valid distance during the capture window.
Status lines or RSSI alone do not count as successful ranging. This verifies
RF communication independently of Tailscale or LAN connectivity.

```sh
# Rider 1
./build/uwb-sensor --port /dev/serial/by-id/usb-1a86_USB_Single_Serial_5CDB259119-if00 read --duration 20 --peer AA02 --require-range
# Rider 2
./build/uwb-sensor --port /dev/serial/by-id/usb-1a86_USB_Single_Serial_5CDB259220-if00 read --duration 20 --peer AA01 --require-range
```

Output is JSON Lines with a UTC receive timestamp (`timestamp_ms`, Unix milliseconds), raw packet, peer address,
distance in centimeters/meters, optional SNR in dB, slot, and sleep flag.
The tested 7530-0-11 firmware prints addresses low byte first (`02AA` for
configured peer `AA02`): `peer_address` is normalized to the configured address,
and `peer_address_raw` retains the packet representation.
Unrecognized lines are preserved as `serial` events. Omit `--duration` for
continuous foreground reading. No separate UWB service is needed:
`argos-jetstream.service` owns the UWB port on both Pis. Stop it before
using the standalone tool, then restart it afterwards.

The EBYTE stated 30 cm accuracy is not a calibration result for this setup.
Keep the antennas clear of metal and facing each other for the initial test.

## Module settings

The settings are stored in the module, so they stay with it when its USB
adapter moves to another Pi. Both modules run firmware `7530-0-11` on channel
9 with one responder and a 500 ms interval:

| Pi | Role | Address | Peer |
| --- | --- | --- | --- |
| rider1 / pi0805 | Initiator (`ROLE` 1) | `AA01` | `AA02` |
| rider2 / pi2305 | Responder (`ROLE` 0) | `AA02` | `AA01` |

A new module starts with role 0, channel 9, source `AA00`, peer `AA00` and a
500 ms interval, and has to be paired before it ranges.

`uwb-sensor` no longer has `inspect` and `configure` (removed 2026-10-12; the
last version with them is commit `f78a8d5`). To read or change the settings,
stop `argos-jetstream.service`, open the port in a serial terminal at 921600
baud, 8N1, and type the commands without CR/LF: the firmware rejects
line-terminated setters with `+ERROR 2` and ignores line-terminated version
queries. Replies and ranging packets are CRLF-delimited.

| Send | Reply |
| --- | --- |
| `+++` | `AT_MODE`; ranging stops |
| `AT+VERSION` | `VERSION:7530-0-11` |
| `AT+ROLE=?`, `AT+CH=?`, `AT+RESPONDER_NUM=?`, `AT+INTV=?` | `ROLE:1`, `CH:9`, `RESPONDER_NUM:1`, `INTV:500` |
| `AT+SRCADDR=?` | `SRC_ADDR:AA01` |
| `AT+DSTADDR=?` | `DST_ADDR:AA020000000000000000`, or five lines `DST_ADDR1:AA02` … `DST_ADDR5:0000` |
| `AT+ROLE=1`, `AT+CH=9`, `AT+RESPONDER_NUM=1`, `AT+INTV=500` | `+OK` |
| `AT+SRCADDR=AA01` | `+OK` |
| `AT+DSTADDR=AA020000000000000000` | `+OK` |
| `AT+RESET` | `+OK`; the module restarts. Send `+++` again and read the settings back |
| `AT+EXIT` | ranging resumes |

Changes are persistent. Both modules must use the same channel.

Protocol source: [EBYTE English manual](https://www.cdebyte.com/pdf-down.aspx?id=4374),
sections 5, 6.2, and 8. Older one-to-one firmware is incompatible with the
one-to-many version.
