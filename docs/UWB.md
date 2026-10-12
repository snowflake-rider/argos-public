# EBYTE UWB ranging over USB

## Current status

On both Pis `argos-sensor-stream` reads UWB ranges, sends each one to the
rider's phone ([phone feed](STREAM.md#phone-feed-udp)) and keeps the latest in a
local RAM snapshot for `argosctl`. Since 2026-10-12 UWB is not sent to the Mac:
it only lets the two riders see their distance on the phone. No UWB history is recorded on the Pi. pi0805 reads
peer `AA02`; pi2304 reads peer `AA01`. The reader preserves existing radio
settings. At start it sends only `+++` and `AT+EXIT` to prove the module
answers, which pauses ranging for about two seconds; it never changes a
setting. A module that does not answer stops the stream for a systemd restart.
After that, a read error reopens the port, and only a port gone for 30 seconds
restarts the stream (see [STREAM.md](STREAM.md)).
Only matching, valid peer ranges are sent; no range means no event, not
zero distance.

See [the pi0805 profile](PI0805-SENSORS.md) for the complete single-Pi build,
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

`src/uwb_sensor.c` and `uwb_main.c` support the EWM550-7G9T10SP one-to-many firmware
over an EWT550 USB test board (921600 baud, 8N1). The Linux C executable uses
termios, poll, and flock; it needs no Python, GPSD, or third-party libraries.
The earlier Python tool remains available as a reference.

Build from `~/argos-pi/src`:

```sh
# Existing project build system (where xmake is installed):
xmake build uwb-sensor
xmake build test-uwb-sensor
xmake run test-uwb-sensor

# Standalone build supported on both Pis:
mkdir -p build
cc -std=c11 -O2 -Wall -Wextra -Werror -Isrc src/uwb_main.c src/uwb_sensor.c -o build/uwb-sensor
cc -std=c11 -Wall -Wextra -Werror -Isrc tests/test_uwb_sensor.c src/uwb_sensor.c -o build/test-uwb-sensor
./build/test-uwb-sensor
```

The reusable header is `src/uwb_sensor.h`. `uwb_parse()` normalizes one packet;
`uwb_open()`, `uwb_read_line()`, and `uwb_close()` manage the serial connection.
The reader retains fragmented input, rejects invalid/nonfinite values, drops
oversized or NUL-containing frames, and detects disconnects. Configuration
checks readback both before and after resetting the module. Ctrl+C closes the
port and restores its original terminal settings.

Run these commands from `~/argos-pi/src` after the standalone build. Always select a stable USB path explicitly: the webcam
on rider1 also exposes a serial port and must not receive UWB AT commands.

```sh
ls -l /dev/serial/by-id/
./build/uwb-sensor --port /dev/serial/by-id/usb-1a86_USB_Single_Serial_5CDB259119-if00 inspect
```

Rider 1 is the initiator; rider 2 is the responder. Both must use the same
channel. Configuration changes are persistent, logged to stderr before/after,
and read back before the module reset. Only run one serial reader at a time.
The command exits AT mode on failure; partial configuration is not rolled back.
The original modules both used role 0, channel 9, source AA00, peer AA00,
and a 500 ms reporting interval.

```sh
# Rider 1
./build/uwb-sensor --port /dev/serial/by-id/usb-1a86_USB_Single_Serial_5CDB259119-if00 configure --role initiator --address AA01 --peer AA02
# Rider 2
./build/uwb-sensor --port /dev/serial/by-id/usb-1a86_USB_Single_Serial_5CDB259220-if00 configure --role responder --address AA02 --peer AA01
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

Run C checks with `./build/test-uwb-sensor` or `xmake run test-uwb-sensor`.
The EBYTE stated 30 cm accuracy is not a calibration result for this setup.
Keep the antennas clear of metal and facing each other for the initial test.

AT commands are sent without CR/LF. The tested 7530-0-11 firmware rejects
line-terminated setters with `+ERROR 2` and ignores line-terminated version
queries; replies and ranging packets are CRLF-delimited.

Protocol source: [EBYTE English manual](https://www.cdebyte.com/pdf-down.aspx?id=4374),
sections 5, 6.2, and 8. Older one-to-one firmware is incompatible with the
one-to-many version. `inspect` preserves the actual `AT+VERSION` reply.
