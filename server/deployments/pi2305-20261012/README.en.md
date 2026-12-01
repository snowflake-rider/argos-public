# pi2305 installation — 2026-10-12 KST

[한국어](README.md) · **English**

Prepared the new, sensorless Pi with the current pi0805 build environment.
This is an unassigned device; it does not publish as either existing rider.

## Device and access

- Raspberry Pi 5 Model B Rev 1.0, 4 GB RAM, Debian 13.7 ARM64.
- Hostname `pi2305`; Ethernet MAC `2c:cf:67:12:98:a5`.
- Bootstrap DHCP address `192.168.2.6`; 1 Gbit/s full-duplex Ethernet to the Mac.
- Tailscale `100.64.10.3`, `pi2305.example-tailnet.ts.net`.
- Connect from this Mac with `ssh pi2305`, as user `pi`.
- Dedicated key `~/.ssh/pi2305_ed25519`; the bootstrap host key is pinned in
  `~/.ssh/pi2305_known_hosts`. The original Mac SSH configuration was preserved
  at `~/.config/argos/new-pi-setup/ssh-config.before-pi2305`.
- The user confirmed that the bootstrap account uses pi0805's existing login.
  No password or Tailscale authentication material is recorded in this report.

Initial access used the directly attached Ethernet link. After the user
completed Tailscale enrollment, SSH and the Mac `argosctl` launcher were
verified over Tailscale. Future access uses Tailscale only.

## Installed environment

- Tailscale **1.104.1**, matching pi0805, from the official Debian Trixie
  [stable repository](https://pkgs.tailscale.com/stable/#debian-trixie).
  `tailscaled.service` is enabled and active; user lingering is enabled.
- `~/argos-pi`: clean shallow Git checkout, branch `main`, commit
  `487cb43388d68181b71592995fe8a0f517512371`. This matched both the Mac source
  and pi0805's clean tracked source at installation. No GitHub credential was
  copied. Later on 2026-10-12 the checkout was given its own read access: a key
  generated on this Pi (`~/.ssh/id_ed25519_argos_pi_pi2305`), registered on the
  repository as the read-only deploy key "pi2305 read-only checkout", with origin
  `git@github.com:snowflake-rider/argos-pi.git`. It was then fast-forwarded to
  `4982f2c`; nothing was rebuilt.
- xmake **3.1.1+20261006**, copied from pi0805's user-local installation.
- GPSD/libgps **3.25**, at `~/.local/share/argos-gps/gpsd/runtime`, copied from
  pi0805. No system GPSD service was added.
- NATS C at `~/.local/share/argos-stream-test/nats.c`, revision
  `d3c6691edd6d8ca355e3bdc9f63059b2e3bb83fa`; the static library was built on
  pi2305 with the documented loopback/SSH configuration (TLS/shared libraries,
  examples and legacy streaming disabled).
- Installed or verified: build-essential, Git, CMake, pkg-config, GLib/GIO
  development packages, BlueZ, USB/Bluetooth/D-Bus runtime libraries, curl,
  CA certificates, rsync, Ninja, GDB, htop, strace, ethtool, gpiod, ncdu, tree,
  zsh, and the Tailscale archive keyring. No distribution upgrade was performed.
- `~/.local/bin/argosctl` and `argos-sensor-stream` point at their built binaries.
  A fresh login finds these commands and xmake on PATH.

The copied runtime fingerprints matched pi0805 exactly:

| File | SHA-256 |
| --- | --- |
| `~/.local/bin/xmake` | `0b4ed35ab7a35de28da9b4899800a141b10ea3eec37d4607e795eae6f3d76140` |
| GPSD runtime `usr/sbin/gpsd` | `5cb7fb4f9b409a28d7809e826c9ecc5dc587db2a9ea532ba0b8ca66b0c0ff1b7` |
| GPSD runtime `usr/lib/aarch64-linux-gnu/libgps.so.30` | `a11311c7d3c58394a1cf6a0a06d5b9c5fe8a8fef5bc64d229ef364d3ed22c678` |

## Sensor state

Canonical `argos-gpsd.service` and `argos-jetstream.service` are installed as
user units, **disabled and inactive**. The watchdog binary is built, but its
timer is not installed or enabled. The phone API is not configured.

At the owner's follow-up request, Beszel **0.21.0** monitoring was installed
and enabled on 2026-10-12. The agent uses the same unit and pinned release as
pi0805, listens only on `100.64.10.3:45876`, and has its own pairing token.
The existing Mac hub collects its system metrics. See
[Beszel operations](../../beszel/README.en.md) and
[verification](../../../docs/records/beszel/validation-pi2305-20261012.json).

No sensor devices are attached. UART overlays, hardware-specific service
overrides, USB/BLE bindings, rider identity, NATS credentials, LoRa pairing
keys, phone UDP target and Mac ingest tunnel remain unconfigured. Configure
these for this device before starting collection; do not clone the running
pi0805 or pi2304 identities. The shared application's supported rider/device
labels also need to be respected when deciding this machine's future role.

`argosctl status` returns exit 1 with `STREAM_UNAVAILABLE`, inactive services,
and `profile: unknown`, as expected for this staged, unregistered hardware.
This is not a successful sensor or live-publishing test.

## Verification

- `make test-sensors` passed: native discovery, UWB, GPSD, protobuf, OSRM
  client fixture, stream, LoRa, radar, CLI and watchdog policy tests.
  These use isolated fixtures; no synthetic samples were sent to the live broker.
  Full output: [build-tests.log](build-tests.log).
- The stream's shared libraries all resolve, including the user-local libgps.
- Git working tree is clean. AppleDouble metadata introduced by the initial
  Mac archive was removed; the retained Mac source archive was regenerated
  with `COPYFILE_DISABLE=1`.
- Tailscale enrollment, MagicDNS, key-authenticated `ssh pi2305`, and
  `tools/argosctl/argosctl --host pi2305 status --json` were verified.
  The expected sensorless status is [status-no-sensors.json](status-no-sensors.json).
- No failed system services; checked temperature 45.5 °C and throttling `0x0`.
- Existing Mac ingestion remained current: both pi0805 and pi2304 committed
  20 GPS records in the preceding 20 seconds, newest receipts under one second old.

Mac-only [remote.py](remote.py) was used for deployment orchestration; no
Python was added to the Pi sensor pipeline. Source/runtime transfer archives
are in `~/.cache/argos-bootstrap/20261012/` on pi2305; the Mac copies in
`~/.config/argos/new-pi-setup/` were deleted on 2026-10-12 (pi2305 pulls `argos-pi` from GitHub). No reboot was required.
