# Argos GPS connection

[한국어](ARGOS.md) · **English**

This is the project running on the connected NUCLEO-F411RE. It connects through
ESP-01 Wi-Fi to the Mac API at `172.30.1.50:8768`, requesting
`/v1/locations/latest?format=protobuf` every ten seconds. The sibling
[reverse-geocoding](../../server/reverse-geocoding/README.en.md) service reads the
existing GPS API, queries NAVER Reverse Geocoding, and returns both users in
one message. The board decodes nanopb and alternates Korean address and GPS
coordinates/speed views, with `LIVE`, `STALE`, `NO DATA`, `NO FIX`, or `OFFLINE`.
The GPS view shows `위도` and `경도` truncated to three decimal places on the
first line, and `속도` in km/h on the second line.

The temperature/light readings are shown locally and sent with each poll
(`&t10=…&rh=…&light=…`) for storage in `app.environment`. NAVER results are not stored
in the database. The previous PostGIS address import is stopped and the old
push bridge on port 8769 has been retired and removed.

Wi-Fi, server, and device-login settings are in
`~/.config/argos/stm32/argos_private.h`. That header is intentionally outside
this source folder. The CubeIDE C include paths and portable Makefile reference
its directory. The reverse service installer also creates
`~/.config/argos/stm32/argos_reverse_private.h` with the API host, port and
dedicated device token. This overrides the old bridge destination. Keep
both headers private. The NAVER keys remain exclusively on the Mac.

## Build on this Mac

```sh
make -s -j4 \
  BUILD_DIR="$HOME/.config/argos/stm32/build-reverse" \
  CROSS_COMPILE="$HOME/.local/share/nostos-toolchains/arm-15.3-extracted/Payload/bin/arm-none-eabi-"
```

With another installation, provide that toolchain prefix or put
`arm-none-eabi-gcc` on PATH and run `make`. `CONFIG_DIR` and `BUILD_DIR` can be
overridden. Defaults place the credential-bearing ELF/BIN files in
`~/.config/argos/stm32/build`, outside Dropbox. Generated IDE build directories are excluded from Git; use the top-level
Makefile for the new nanopb integration. First run
`python3 ../../server/reverse-geocoding/tools/install.py --bind 172.30.1.50`.

## Flash the identified board

The current board's ST-Link serial is `066DFF3134584B3043124726`. The installed
OpenOCD can program it without administrator access:

```sh
"$HOME/.local/share/nostos-toolchains/espressif-tools/tools/openocd-esp32/v0.12.0-esp32-20260424/openocd-esp32/bin/openocd" \
  -f interface/stlink.cfg -c 'transport select swd' -f target/stm32f4x.cfg \
  -c "adapter serial 066DFF3134584B3043124726; program $HOME/.config/argos/stm32/build-reverse/argos-stm32.elf verify reset exit"
```

Before changing a different board, identify its serial and preserve its own
flash. The original full flash and modified source-file originals from this
board are saved in `~/.config/argos/stm32/backups`. Restoring
`flash-before-argos.bin` at `0x08000000` restores the pre-Argos firmware; this
also restores its old server destination and credentials.

## Console and connection

Console: `/dev/cu.usbmodem21302`, 115200 baud. `status` prints the Wi-Fi IP and
server connection. The ESP-01 is wired to USART6 PC6/PC7 at 38400 baud and
currently obtains `172.30.1.100`. The device sends its dedicated Bearer token
to the Mac's read-only endpoint. The active LaunchAgent is
`com.argos.reverse-geocoding`; operational logs are in
`~/.config/argos/reverse-geocoding/server.log`. UART prints decode status and
byte counts without recording NAVER address text.

The transport is authenticated HTTP on the existing trusted LAN. The
module's AT 1.7.4 firmware did not support the SNI command required for the
public HTTPS hostname. The broad database API credential remains on the Mac.

After disconnect, the cached positions are labeled `OFFLINE` before retrying.
After 25 seconds without successful location responses, they also become
`OFFLINE`. A request times out after 15 seconds and reconnects. A stored measurement older
than ten seconds is `STALE`; it must not be interpreted as a current position.

## Legacy recovery

The complete pre-reverse flash is saved as
`~/.config/argos/stm32/backups/flash-before-reverse-20261011-162945.bin`.
The original TCP build outputs were deleted on 2026-10-12; that flash image restores it.
Both old TCP bridge source directories, their configuration template, and the
dormant `com.argos.stm32-bridge` LaunchAgent were backed up and removed on
2026-10-11. The archive preserves their source and original hardware evidence;
see the [STM32 operations guide](../../docs/hardware/STM32.en.md) for its location. Any historical
TCP recovery requires the matching archived service and firmware. The current
firmware uses the reverse-geocoding HTTP service.
