# Single-Pi sensor setup: pi0805

This profile records GPS and UWB on the Raspberry Pi 5 named `pi0805` (or
`rider1-pi`) and receives rear-radar frames over BLE. LoRa is a required component
of the [sensor package](SENSORS-DEPLOY.md) and runs the paired
[LoRa GPS exchange](LORA.md) inside the sensor stream.

To move pi0805 to the one-process stream step by step, follow
[PI0805-CHECKLIST.md](PI0805-CHECKLIST.md).

## Wiring

GPIO numbers are BCM numbers; the final column is the physical 40-pin header.
This is the user's reported wiring, with UART reception verified on the Pi.
Power pins were not electrically measured. Check the exact GPS breakout's
supply rating before using this wiring on another module. Power off before
rewiring; UART signals must be 3.3 V, never 5 V or RS-232 levels.

| Module signal | Pi connection | Physical pin |
| --- | --- | --- |
| GPS VCC | 3.3 V | 1 |
| GPS GND | GND | 6 |
| GPS TX | GPIO5 / UART2 RX | 29 |
| GPS RX (optional) | GPIO4 / UART2 TX | 7 |
| REYAX VDD | 3.3 V | 17 |
| REYAX RX | GPIO14 / UART0 TX | 8 |
| REYAX TX | GPIO15 / UART0 RX | 10 |
| REYAX GND | GND | 9 |

UWB uses USB adapter `1a86:55d4`, serial `5CDB259119`, at 921600 baud.
Its stable path is
`/dev/serial/by-id/usb-1a86_USB_Single_Serial_5CDB259119-if00`.
The existing radio configuration is initiator `AA01`, peer `AA02`, channel 9,
500 ms interval. See [UWB.md](UWB.md). The stream never sends AT commands.

Rear radar uses the registered ESP32-C3 `pi0805_radar`, BLE address
`7C:E8:B1:D3:8B:4E`, as specified in
[`config/device-links.json`](../config/device-links.json).
The LD2451 connects to that ESP32, not the Pi's UART pins.

## Boot and dependencies

Merge [`config/pi0805/boot-config.txt`](../config/pi0805/boot-config.txt) into
`/boot/firmware/config.txt`; do not replace the whole boot configuration.
It enables UART2 on GPIO4/5 and preserves UART0 for LoRa. A boot-config change
requires a reboot. These settings are already active on pi0805; do not reboot
or rewire just to deploy a source update. This overlay is Pi 5-specific.

Verify after a fresh setup:

```sh
pinctrl get 4-5
pinctrl get 14-15
ls -l /dev/ttyAMA2 /dev/ttyAMA0
```

Expect TXD2/RXD2 on GPIO4/5 and TXD0/RXD0 on GPIO14/15. Do not substitute
`/dev/serial0`: on this Pi it points to the separate debug UART, `ttyAMA10`.
Only GPSD should open `/dev/ttyAMA2`; only the sensor stream should open the UWB port.

Build prerequisites are a C compiler, xmake, pthreads,
and GPSD/libgps. The tested Pi uses Debian 13 ARM64 and user-local GPSD/libgps
3.25 under `~/.local/share/argos-gps/gpsd/runtime`. For a fresh matching OS,
unpack `gpsd`, `libgps30t64`, and `libgps-dev` Debian packages at that prefix
(the executables also need their normal Debian shared-library dependencies).
Alternatively install the distribution's GPSD and libgps development packages,
omit `--gpsd_root` below, and change the GPSD override's executable to
`/usr/sbin/gpsd`. Do not run a system GPSD and the user GPSD simultaneously.
The user needs serial-device access, normally through the `dialout` group.

The radar receiver (`src/src/radar_receiver.c`) is part of the sensor stream,
built by `make sensors`.

## Clean build and tests

From a clean checkout of this repository on the Pi:

```sh
cd ~/argos-pi/src
xmake f -c -m release --ccache=n --gpsd_root="$HOME/.local/share/argos-gps/gpsd/runtime"
xmake build find-modules uwb-sensor test-find-module test-uwb-sensor test-gpsd test-gps-protobuf
xmake run test-find-module
xmake run test-uwb-sensor
xmake run test-gpsd
xmake run test-gps-protobuf
```

The native tests use isolated TCP/filesystem/PTY fixtures. They cover GPS
discovery without a fix, ambiguous/inactive devices, registered USB identity,
fragmented range frames, peer filtering and unit conversion.
They do not open the real sensor ports. `make test-sensors` from the project
root also runs the stream, CLI, LoRa, radar and watchdog tests.

## User services

Install these templates only on pi0805, after building successfully. Back up
existing unit files and binaries before replacing them. The `90-sensors.conf`
files override the earlier `20-uart2.conf` settings.
Keep any unrelated overrides and verify the effective units with `systemctl cat`.

```sh
cd ~/argos-pi
mkdir -p "$HOME/.config/systemd/user"
cp config/systemd/argos-gpsd.service "$HOME/.config/systemd/user/"
cp config/systemd/argos-jetstream.service "$HOME/.config/systemd/user/"
cp -R config/pi0805/argos-gpsd.service.d "$HOME/.config/systemd/user/"
cp -R config/pi0805/argos-jetstream.service.d "$HOME/.config/systemd/user/"
systemctl --user disable --now argos-rear-radar.service argos-lora.service 2>/dev/null || true
rm -rf "$HOME/.config/systemd/user/argos-rear-radar.service.d"
systemctl --user daemon-reload
systemctl --user enable argos-jetstream.service
systemctl --user restart argos-gpsd.service argos-jetstream.service
```

The stream also needs `~/.config/argos/jetstream.env` and
`~/.config/argos/direct-stream.env`; see [SENSORS-DEPLOY.md](SENSORS-DEPLOY.md).
GPSD is started by the stream's `Requires=` dependency. Enable user lingering with `sudo loginctl enable-linger
pi` if user services must run from boot without an interactive login.

The stream runs GPS, UWB, LoRa and the radar (address in the pi0805 drop-in)
in one process, publishes to JetStream and writes nothing to disk. A missing UWB
peer produces no range events and does not stop GPS. A UWB adapter or LoRa module
that does not answer at start stops the whole stream until it does (fail-fast). A
UWB read error later only reopens the port; the stream exits if the port stays
gone for 30 seconds.

## Verification and limits

```sh
cd ~/argos-pi/src
./build/linux/arm64/release/find-modules
systemctl --user is-active argos-gpsd.service argos-jetstream.service
~/argos-pi/cli/build/argosctl sensors latest radar --json
~/argos-pi/cli/build/argosctl sensors latest gps --json
~/argos-pi/cli/build/argosctl sensors latest uwb --json
```

`find-modules` is read-only: GPS `found` means GPSD identified a receiver, UWB
`found` means its registered USB adapter exists, and LoRa `configured` means
the UART is mapped. None of these alone proves a GPS fix or a radio link.
Check freshness, not just that a reading exists. Do not run `uwb-sensor` against
the live port while the stream owns it.

During the 2026-10-11 indoor check, GPS NMEA was arriving on UART2 but no
satellites/fix were available. The UWB module answered configuration queries;
the other module was off, so fresh distance measurements could not be tested.
Rear-radar BLE frames were fresh with zero invalid frames. LoRa answered local
module queries earlier but remains disabled at the user's request. Outdoor GPS,
two-module UWB ranging, and future Pi-to-Pi LoRa remain separate acceptance tests.
Later in the same check the radar became unavailable; the user confirmed that
its ESP32 was powered off/disconnected. This is not a new successful live radar
test, and the address binding and receiver implementation remain unchanged.
