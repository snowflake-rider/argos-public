# Sensor source package

[한국어](SENSORS-DEPLOY.md) · **English**

Scope: GPS + USB UWB reading, rear-radar BLE reception, LoRa UART exchange,
and direct JetStream publishing. Map matching is done on the Mac.
All sensors are included. This first profile targets
the existing **pi0805, Pi 5, Debian 13 ARM64** setup. It is a source package,
not a prebuilt image or an unattended machine-provisioning tool.

## Prerequisites

- C compiler, make, curl, GPSD and libgps.
  The verified libgps is 3.25, API 14.
- NATS C headers and static library. The existing installation uses
  `~/.local/share/argos-stream-test/nats.c/src` and
  `~/.local/share/argos-stream-test/nats-build/lib/libnats_static.a`.
- BlueZ, Bluetooth access, `libglib2.0-dev` and `pkg-config` for the native
  radar receiver (`src/radar_receiver.c`).
- Serial-device permissions, normally the `dialout` group, and the UART wiring
  and boot settings in [PI0805-SENSORS.md](PI0805-SENSORS.en.md).
- Tailscale connected on the Pi and master, provisioned NATS credentials and
  stream/consumer configuration, and SSH over Tailscale exposing the broker on
  Pi loopback 14222. [TAILSCALE.md](TAILSCALE.en.md) documents this required path.
  This package does not create or manage the host-side tunnel.
- The Pi needs no OSRM tunnel or map manifest; the Mac matches stored raw GPS
  itself. There is no live GPS stream to provision.

The root Makefile detects the existing user-local GPSD prefix. With a system
libgps installation use `make sensors GPSD_ROOT=`. An alternative NATS dependency
location is selected with `NATS_ROOT=/path/to/argos-stream-test`.

For a fresh matching NATS dependency, the tested source revision is
`d3c6691edd6d8ca355e3bdc9f63059b2e3bb83fa`. Build it separately with Git and CMake:

```sh
deps="$HOME/.local/share/argos-stream-test"
mkdir -p "$deps"
git clone https://github.com/nats-io/nats.c.git "$deps/nats.c"
git -C "$deps/nats.c" checkout d3c6691edd6d8ca355e3bdc9f63059b2e3bb83fa
cmake -S "$deps/nats.c" -B "$deps/nats-build" \
  -DCMAKE_BUILD_TYPE=Release -DNATS_BUILD_LIB_SHARED=OFF \
  -DNATS_BUILD_LIB_STATIC=ON -DNATS_BUILD_EXAMPLES=OFF \
  -DNATS_BUILD_STREAMING=OFF -DNATS_BUILD_WITH_TLS=OFF
cmake --build "$deps/nats-build" --target nats_static
```

This reproduces the existing loopback/SSH-over-Tailscale deployment. It is not suitable for
sending credentials over an unencrypted remote broker connection. Reuse an
existing dependency checkout rather than cloning over it.

## Build and test

On the Pi, from the project root:

```sh
export PATH="$HOME/.local/bin:$PATH"
make sensors
make test-sensors
```

The build produces `src/build/argos-sensor-stream`, `src/build/find-modules`
and `src/build/uwb-sensor`. All
sensor sources are in `src/`; the stream contains the LoRa radio
(`lora_link.c`) and the BLE radar receiver (`radar_receiver.c`). There are no
separate LoRa or radar binaries.
Native tests do not open physical sensor ports or connect to a broker; the
separate broker-backed test is described in [STREAM.md](STREAM.en.md).

Use the **root** Makefile. It runs `src/Makefile` (the stream, the two tools
and their tests), then `cli/` and `watchdog/`.

## Package boundary

On either the Mac or the Pi:

```sh
make test-package
```

This creates and checks `dist/argos-pi-sensors.tar.gz`. The explicit allowlist
is `config/sensors-package.files`. Only listed files enter the archive. Shared
C sources, generated protobuf code, dependency licenses, native tests, current
service templates, and the pi0805 profile are included.

Excluded: live GPS databases/JSON, LoRa captures, credentials, virtual
environments, compiled binaries, caches, `.git`, old readers, the STM32 probe
service, camera/video/vision apps and GUI dashboards.

Recordings were once tracked at `src/gps.db` and `lora/received/`. Neither is
written any more; the `lora/` folder was removed from both Pis on 2026-10-12.
Repository history is not rewritten, so old recordings remain in older commits
and clone history is not smaller.

## Fresh-device installation

After preparing dependencies and verifying that this device matches the
pi0805 hardware profile, extract into `~/argos-pi` and run the build/tests above.
Do not unpack a release over a running installation. Build it in a separate
directory first; stop affected services and preserve state before replacing
code. Host-side SSH/deployment automation belongs in `mac-server/`, not here.

All sensor templates now live in `config/systemd/`. Before replacing installed
units, back them up and inspect existing overrides with `systemctl --user cat`.

```sh
mkdir -p "$HOME/.config/systemd/user" "$HOME/.config/argos"
for unit in argos-gpsd argos-jetstream; do
  cp "config/systemd/$unit.service" "$HOME/.config/systemd/user/"
done
cp -R config/pi0805/argos-gpsd.service.d "$HOME/.config/systemd/user/"
cp -R config/pi0805/argos-jetstream.service.d "$HOME/.config/systemd/user/"
cp -n config/jetstream.env.example "$HOME/.config/argos/jetstream.env"
cp -n config/direct-stream.env.example "$HOME/.config/argos/direct-stream.env"
chmod 600 "$HOME/.config/argos/jetstream.env"
```

Set the actual broker credentials in that private environment file before
starting the publisher. With system-installed GPSD, change the installed GPSD
override's executable to `/usr/sbin/gpsd` while retaining its UART2 arguments.
Do not run system GPSD alongside user GPSD. The profile binds to the registered
pi0805 radar address; another Pi needs its own hardware bindings and rider ID.

The replacement Rider 2 pi2305 is also a Pi 5, so it uses the same GPIO/UART
boot configuration and GPSD override, but **not** pi0805's radar drop-in or
rider credentials. It uses UWB adapter `5CDB259220`, `ARGOS_RIDER_ID=2`, and
LoRa `/dev/ttyAMA0` with `LORA_RIDER=2`. Install its transferred radar binding
from `config/device-links.json` using the Mac installer with `--pi pi2305`.
The direct-stream example now describes this Rider 2 hardware; set each
device's actual values before starting collection. See the parent `RASPI.md`
for the completed hardware transfer and activation status.

After reviewing the effective units and configuration, start the complete
sensor profile:

```sh
systemctl --user daemon-reload
systemctl --user enable --now argos-jetstream.service
```

The stream also reads `~/.config/argos-lora/device.env` (`LORA_PORT`) and
`~/.config/argos-lora/pair.key`; it does not start without them. GPSD starts
through the stream's dependency. User services require lingering for
unattended boot. Building or packaging alone never installs, enables, or
restarts any service.

## LoRa and state

The sensor stream runs the one-way link described in [LoRa operation](LORA.en.md):
pi0805 sends its fresh GPS fix or an explicit no-fix report every five seconds;
pi2305 only listens. There are no application acknowledgments. Device-specific
UART paths and the existing shared radio key are private per-Pi configuration.
Only this process owns the LoRa UART.

The historical pi0805/pi2304 pair demonstrated no-fix communication. After
the Rider 2 transfer on 2026-10-12, pi2305 received fresh no-fix LoRa reports
from pi0805 with increasing `received_count` and `sent_count=0`.
Valid-coordinate delivery still needs a measured GPS fix. See the parent
workspace’s `RASPI.md` for current wiring, runtime ownership and verification.

The stream keeps no state on disk. `src/gps.db`,
`~/.local/share/argos-jetstream/outbox.sqlite3` and
`~/.local/share/argos-gps-matcher/matches.sqlite3` on existing installations are
old data from the removed SQLite recorder, forwarder and matcher. Nothing reads
them; keep them out of release artifacts and delete them only with the owner's
go-ahead.

A no-fix report, missing peer, or disconnected radar does not establish a valid
position, range, or target measurement. Use the timestamp and health checks
in [PI0805-SENSORS.md](PI0805-SENSORS.en.md) after all devices are powered.
