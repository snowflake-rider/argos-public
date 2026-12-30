# Argos ESP32 rear radar

[한국어](README.md) · **English**

ESP32-C3 SuperMini firmware for LD2451 radar acquisition, BLE notifications to a Raspberry
Pi, and bounded on-device LittleFS logs. Both boards use the same source in
`src/main.cpp`; only the advertised device name changes between builds.

| Pi assignment | BLE name | Board base MAC / USB serial |
| --- | --- | --- |
| pi0805 | `pi0805_radar` | `7C:E8:B1:D3:8B:4C` |
| pi2304 | `pi2304_radar` | `7C:E8:B1:D3:A6:A8` |

Both replacement boards were identified over USB as ESP32-C3 revision 0.4, with
4MB embedded flash. The ESP32-S3 boards are retired. Base MAC is not the Bluetooth address. Read the boot
message `BLE address:` or verify BLE advertisements before configuring a receiver.
Serial port names can change; use the USB serial to identify the board.
`devices.json` records the observed base and BLE addresses and Pi assignments.
It mirrors the Argos workspace registry at deployment time; update both records
when replacing a board. BLE addresses were observed in advertisements rather
than inferred solely from the base MAC.

## Build

The Arduino CLI build uses ESP32 Arduino core **3.3.2**, NimBLE-Arduino **2.3.0**,
hardware USB CDC/JTAG enabled on boot, 4MB flash in DIO mode, and the `default`
4MB partition scheme (1.25MB application slots, 1.375MB filesystem). Build outputs
are separated under `.build/esp32c3/` so S3 binaries cannot be confused with C3
images. Source compilation rejects non-C3 targets.

```sh
arduino-cli core update-index --additional-urls https://espressif.github.io/arduino-esp32/package_esp32_index.json
arduino-cli core install esp32:esp32@3.3.2 --additional-urls https://espressif.github.io/arduino-esp32/package_esp32_index.json
arduino-cli lib install NimBLE-Arduino@2.3.0
python3 tools/build.py pi0805_radar
python3 tools/build.py pi2304_radar
```

`--arduino-cli /path/to/arduino-cli` selects an alternate CLI binary. Outputs are
under `.build/esp32c3/<device>/output/`, ignored by Git. The script builds canonical
`src/main.cpp` without changing the default name in source. `esp32_dht.ino` is the
retained Arduino IDE sketch; keep behavioral changes in sync with `src/main.cpp`.

`platformio.ini` also provides the two named profiles, with its own pinned
platform/toolchain. Arduino CLI is the deployment build; PlatformIO output must
be validated separately before substituting it.

## Flashing and identity

First read chip identity and flash size with esptool, match the board's base MAC
to the table, and save a full flash backup outside Git. Backups may contain logs
and device state. Never select a board just because it occupies the same USB port
as a previous session.

Use the named build's bootloader, partition table and application for a new
board. For an existing installation, inspect the current partition layout and
active application slot before writing; avoid overwriting NVS, OTA metadata or
LittleFS logs. `tools/build.py` deliberately does not upload or erase flash.

The Pi device assignments live in `devices/pi/config/device-links.json` in the
parent Argos workspace. Its host-side installer pins the existing receiver by
Bluetooth address with no name fallback. This firmware currently allows open
BLE notifications: address selection is not authenticated pairing or bonding.
Enforcing an exclusive bonded Pi requires firmware enrollment and security work.

## Hardware and protocol

LD2451 TX → ESP32 GPIO4 (RX), LD2451 RX → GPIO5 (TX), power 5V and common GND.
Radar UART is 115200 baud. Startup configures maximum range 100m and minimum
speed 2km/h while retaining radar direction and absence delay settings.

Nordic UART BLE service: `6e400001-b5a3-f393-e0a9-e50e24dcca9e`.
Notify characteristic: `6e400003-b5a3-f393-e0a9-e50e24dcca9e`.
The `...0002...` write characteristic is reserved and currently unused.

Notifications are newline-delimited, at most 10 radar frames per second:

```text
T,sequence,target_count,alarm[,angle_deg,distance_m,direction,speed_kmh,snr]...
N,sequence
```

Direction 1 means approaching; 0 means receding. `N` reports no UART radar frame
for five seconds, not an empty/clear road. `RADAR_SIM` remains 0: no simulated
targets are sent. The Pi owns warning calculations. USB serial runs at 115200;
commands `info`, `dump`, and `clear` inspect, export, and erase local radar logs.
`tools/radar_log.py` is the optional host-side log reader.

The firmware accepts a zero-length empty UART report or a two-byte count and
alarm followed by exactly five bytes per target (up to ten). An incomplete
report, a count mismatch or a direction outside 0–1 leaves the previous
frame and its receive time untouched. Once the timeout expires, only `N`
can be sent until the next valid report.

Run `sh tests/test_radar_frames.sh` here with a C++11 compiler to compare both
firmware entry points and exercise the parser, timeout and BLE output on the host.

`radar-restart` requests an LD2451 software restart over UART (command `0x00A3`).
It preserves sensor settings and ESP32 logs. An acknowledgement only confirms
the command was accepted; compare successive `info` frame counters and frame
age to verify that real sensor reporting resumes. Failure to enable configuration
means no valid response was received and does not identify a wiring or power fault
by itself. No automatic restart or simulated data is used to hide missing frames.

## Repository contents

Only firmware source, public device identifiers, build configuration and host
tools belong here. Build outputs, full flash backups, sensor recordings,
credentials and BLE bonding keys are excluded.
