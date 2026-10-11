# Argos GPS connection

This is the project running on the connected NUCLEO-F411RE. It now connects
through ESP-01 Wi-Fi to the Mac's Argos bridge at `172.30.1.50:8769`. The bridge
reads the authenticated latest-GPS API for users 1 and 2, then sends `NAME` and
`ADDR` lines to the existing TFT interface. The two panels show coordinates and
`LIVE`, `STALE`, `NO DATA`, `NO FIX`, or `OFFLINE` state.

The temperature/light sensor loop is retained. The bridge does not save its
legacy sensor upload to the database. Coordinates are shown as latitude and
longitude; no reverse geocoding is performed.

Wi-Fi, server, and device-login settings are in
`~/.config/argos/stm32/argos_private.h`. That header is intentionally outside
this source folder. The CubeIDE C include paths and portable Makefile reference
its directory. The device login must match
`~/.config/argos/stm32/bridge.json` on the Mac. Keep both files private.

## Build on this Mac

```sh
make -s -j4 \
  CROSS_COMPILE="$HOME/.local/share/nostos-toolchains/arm-15.3-extracted/Payload/bin/arm-none-eabi-"
```

With another installation, provide that toolchain prefix or put
`arm-none-eabi-gcc` on PATH and run `make`. `CONFIG_DIR` and `BUILD_DIR` can be
overridden. Defaults place the credential-bearing ELF/BIN files in
`~/.config/argos/stm32/build`, outside Dropbox. Generated IDE build directories are excluded from Git; use the top-level
Makefile for the portable build.

## Flash the identified board

The current board's ST-Link serial is `066DFF3134584B3043124726`. The installed
OpenOCD can program it without administrator access:

```sh
"$HOME/.local/share/nostos-toolchains/espressif-tools/tools/openocd-esp32/v0.12.0-esp32-20260424/openocd-esp32/bin/openocd" \
  -f interface/stlink.cfg -c 'transport select swd' -f target/stm32f4x.cfg \
  -c "adapter serial 066DFF3134584B3043124726; program $HOME/.config/argos/stm32/build/argos-stm32.elf verify reset exit"
```

Before changing a different board, identify its serial and preserve its own
flash. The original full flash and modified source-file originals from this
board are saved in `~/.config/argos/stm32/backups`. Restoring
`flash-before-argos.bin` at `0x08000000` restores the pre-Argos firmware; this
also restores its old server destination and credentials.

## Console and connection

Console: `/dev/cu.usbmodem21302`, 115200 baud. `status` prints the Wi-Fi IP and
server connection. The ESP-01 is wired to USART6 PC6/PC7 at 38400 baud and
currently obtains `172.30.1.100`. The Mac bridge accepts that configured IP
and the dedicated login key. It starts through the Mac LaunchAgent
`com.argos.stm32-bridge`; logs are in `~/.config/argos/stm32/bridge.log`.

The transport is authenticated plain TCP on the existing trusted LAN. The
module's AT 1.7.4 firmware did not support the SNI command required for the
public HTTPS hostname. The broad database API credential remains on the Mac.

After disconnect, the cached positions are labeled `OFFLINE` before retrying.
After ten seconds without location messages, they also become `OFFLINE`.
Current API data is refreshed every two seconds. A stored measurement older
than ten seconds is `STALE`; it must not be interpreted as a current position.
