# Sensor source package

Scope: GPS + USB UWB recording, rear-radar BLE reception, LoRa UART reception,
and GPS JetStream history/live publishing plus automatic OSRM matching.
All sensors are included. This first profile targets
the existing **pi0805, Pi 5, Debian 13 ARM64** setup. It is a source package,
not a prebuilt image or an unattended machine-provisioning tool.

## Prerequisites

- C compiler, make, xmake, SQLite development headers, curl, GPSD and libgps.
  The verified libgps is 3.25, API 14.
- NATS C headers and static library. The existing installation uses
  `~/.local/share/argos-stream-test/nats.c/src` and
  `~/.local/share/argos-stream-test/nats-build/lib/libnats_static.a`.
- Python 3.11+, uv, BlueZ, and Bluetooth access for the existing radar receiver.
  `make sensor-deps` installs the locked Bleak and pyserial dependencies; GUI
  dependencies are excluded. No new Python runtime implementation is added.
- Serial-device permissions, normally the `dialout` group, and the UART wiring
  and boot settings in [PI0805-SENSORS.md](PI0805-SENSORS.md).
- Tailscale connected on the Pi and master, provisioned NATS credentials and
  stream/consumer configuration, and SSH over Tailscale exposing the broker on
  Pi loopback 14222. [TAILSCALE.md](TAILSCALE.md) documents this required path.
  This package does not create or manage the host-side tunnel.
- For gap matching, the shared Mac OSRM service and loopback SSH tunnel
  described in [OSRM.md](OSRM.md). The native matcher remains on the Pi.
  A Pi-local OSRM executable/map is an optional deployment for larger devices.
- Provision the new live/matched JetStream streams and rider grants with the
  host-only script in [OSRM.md](OSRM.md) before enabling the new publishers.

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
make sensor-deps
make test-sensors
```

The build produces `src/build/linux/arm64/release/gps-recorder`, `find-modules`,
`uwb-sensor`, and `jetstream/build/argos-gps-jetstream`, `argos-gps-live` and
`argos-gps-matcher`, plus `argos-sensor-stream` and `lora/build/argos-lora`.
The retained pi0805 radar receiver uses `rear-radar/.venv/`; the native Rider 2
receiver builds with `make -C rear-radar-c all test`.
Native tests do not open physical sensor ports. JetStream broker integration
is skipped unless `NATS_TEST_URL` points to an isolated disposable broker, as
described in [jetstream/README.md](../jetstream/README.md).

Use the **root** Makefile in the slim package. `src/xmake.lua` also retains
development/legacy targets for the full checkout; `gps-sensor-c` and
`test-libtailscale` require the separately retained libtailscale dependency,
which is deliberately not shipped in this sensor package.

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
service, libtailscale/Go bindings, camera/video/vision apps, GUI dashboards,
and alternative sensor implementations. Retained implementations in the full
checkout remain separate from this sensor deployment profile.

Recordings previously tracked at `src/gps.db` and `lora/received/` are now
ignored and kept on disk. On an existing installation, back up those files
before pulling the commit that stops tracking them: Git may remove a clean
tracked copy when applying its deletion. Repository history is not rewritten,
so old recordings remain in older commits and clone history is not smaller.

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
mkdir -p "$HOME/.local/share/argos-jetstream"
for unit in argos-gpsd gps-sensor-gpsd argos-gps-jetstream argos-gps-live argos-gps-matcher argos-rear-radar argos-lora; do
  cp "config/systemd/$unit.service" "$HOME/.config/systemd/user/"
done
cp -R config/pi0805/argos-gpsd.service.d "$HOME/.config/systemd/user/"
cp -R config/pi0805/gps-sensor-gpsd.service.d "$HOME/.config/systemd/user/"
cp -R config/pi0805/argos-rear-radar.service.d "$HOME/.config/systemd/user/"
cp -n config/jetstream.env.example "$HOME/.config/argos/jetstream.env"
chmod 600 "$HOME/.config/argos/jetstream.env"
```

Set the actual broker credentials in that private environment file before
starting the publisher. With system-installed GPSD, change the installed GPSD
override's executable to `/usr/sbin/gpsd` while retaining its UART2 arguments.
Do not run system GPSD alongside user GPSD. The profile binds to the registered
pi0805 radar address; another Pi needs its own hardware bindings and rider ID.

The legacy `gps-sensor.service` and `argos-lora-field-test.service` must stay
disabled. Missing legacy units on a fresh device are normal. After reviewing
the effective units and configuration, start the complete sensor profile:

```sh
systemctl --user daemon-reload
systemctl --user enable --now gps-sensor-gpsd.service argos-rear-radar.service \
  argos-lora.service argos-gps-jetstream.service
systemctl --user enable --now argos-gps-live.service
# For shared Mac OSRM, first provision the tunnel and matching map manifest,
# then install the remote template under the existing matcher unit name:
cp config/systemd/argos-gps-matcher-remote.service "$HOME/.config/systemd/user/argos-gps-matcher.service"
systemctl --user daemon-reload
systemctl --user enable --now argos-gps-matcher.service
```

GPSD starts through the recorder's dependency. User services require lingering
for unattended boot. Building or packaging alone never installs, enables, or
restarts any service; the existing pi0805 LoRa test remains disabled.

## LoRa and state

Both Pis use the native C paired GPS service described in
[LoRa operation](../lora/README.md). It reads the existing GPSD service, sends a
fresh fix or explicit no-fix report every five seconds, and checks peer replies
and application acknowledgments. Device-specific UART paths and private radio
keys are configured by the Mac deployment helper. Only this process owns the
LoRa UART; the legacy STM32 monitor stays disabled.

Both radios have demonstrated bidirectional no-fix reports and acknowledgments.
Valid-coordinate delivery still needs a measured GPS fix. See the parent
workspace’s `RASPI.md` for current wiring, runtime ownership and verification.

Keep `src/gps.db` (including SQLite WAL/SHM while active) and the publisher's
`~/.local/share/argos-jetstream/outbox.sqlite3` out of release artifacts. Preserve
them together across upgrades; never replace the source with a historical
database or reset its row IDs. Use SQLite backup after a graceful service stop
for a consistent recovery point.
Also retain `~/.local/share/argos-gps-matcher/matches.sqlite3`. Live delivery has
no disk queue and is deliberately separate from these durable history paths.

A no-fix report, missing peer, or disconnected radar does not establish a valid
position, range, or target measurement. Use the timestamp and health checks
in [PI0805-SENSORS.md](PI0805-SENSORS.md) after all devices are powered.
