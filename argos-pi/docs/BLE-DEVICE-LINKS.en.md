# One-to-one rear-radar device links

[한국어](BLE-DEVICE-LINKS.md) · **English**

The public registry is `config/device-links.json`. Each Pi, logical device ID,
and ESP32 Bluetooth address can occur only once. Both ESP32-C3 SuperMini boards were
identified over USB, backed up, built from the same firmware source, and assigned
these BLE identities on 2026-10-10:

| Pi | Advertised name | BLE address | Base MAC / USB serial |
| --- | --- | --- | --- |
| pi0805 | pi0805_radar | 7C:E8:B1:D3:8B:4E | 7C:E8:B1:D3:8B:4C |
| pi2305 | pi2304_radar | 7C:E8:B1:D3:A6:AA | 7C:E8:B1:D3:A6:A8 |

Rider 2's receiver assignment moved from pi2304 to pi2305 on 2026-10-12.
The physical ESP32 was transferred, and its `pi2304_radar` advertisement and
address were observed from pi2305. Its firmware, `device_id`, advertised name
and desired name are unchanged; only the Pi that owns the connection changed.
After stream activation, pi2305 connected and received fresh radar frames
with `radar_present=true` and zero targets on 2026-10-12.

The S3 boards are retired. Both C3 boards use LD2451 TX → GPIO4, RX → GPIO5,
5V and common GND at 115200 baud. iPhone is outside this BLE link. Both Pis run
the C receiver ([REAR-RADAR.md](REAR-RADAR.en.md)) inside the sensor stream, pinned
to their own registered BLE address with `RADAR_ADDRESS`.

Data path: LD2451 → ESP32 BLE peripheral → assigned Pi BLE central → sensor stream.

From the parent Argos workspace on the Mac:

```sh
python3 mac-server/ble/install-device-link.py --pi pi0805
python3 mac-server/ble/install-device-link.py --pi pi0805 --apply
# Rider 2 (the transferred ESP32 keeps the name pi2304_radar):
python3 mac-server/ble/install-device-link.py --pi pi2305 --apply
```

The first command validates the entire registry and previews the systemd drop-in.
The second writes it on the Pi as
`~/.config/systemd/user/argos-jetstream.service.d/90-radar.conf`
(`Environment=RADAR_ADDRESS=<address>`), keeps the previous file as
`90-radar.conf.previous`, copies the registry to
`~/.config/argos/device-links.json` and reloads systemd. It does not restart the
stream: the address takes effect at the next restart of
`argos-jetstream.service`. Add `--restart` to restart it now; GPS, UWB and LoRa
pause for a few seconds. `receiver_runtime` must be `c`; the Python receiver and
the separate radar service are retired. A null address writes an empty
`RADAR_ADDRESS`, which disables the radar until enrollment, so the Pi cannot
connect to another rider's radar while waiting. The installer does not build
anything. The registry is deployment input, not a dynamically reloaded runtime
file; rerun the installer after changing it. An unlisted Pi is rejected.

`device_id` is the registry label; `advertised_name` is the last observed BLE
name; `desired_advertised_name` takes effect only after firmware flashing.
Both desired names were applied by USB firmware flashing and verified by BLE scans.

The existing receiver scans for exactly this address, connects, checks its NUS
service and notify characteristic, and subscribes to radar notifications.
If unavailable, it retries that address; it never falls back to another device
with the same advertised name. GPS, UWB and LoRa are unaffected: the receiver
is an optional thread of the sensor stream, configured with `RADAR_ADDRESS`.
Only this receiver should own the BLE connection; other Argos consumers read
the `radar` section of the stream's status snapshot.

Verify on the Pi:

```sh
systemctl --user show argos-jetstream.service -p Environment
~/argos-pi/cli/build/argosctl sensors latest radar --json
```

Fresh data requires `status: ok`, the registered address, and an advancing
`frames_received` counter. `active` only means the receiver process is running.

## Address selection and pairing

This is an application-level address allowlist, not cryptographic authentication
or an adapter-wide restriction. A name or MAC can be copied. The existing ESP32
firmware permits unencrypted notifications and does not enforce bonding or an
exclusive Pi identity. Calling `bluetoothctl trust` alone does not fix that.
`bonding_enforced` therefore remains false.

For a mutually exclusive authenticated link, update and flash the ESP32 firmware
to enroll the intended Pi during a controlled physical setup, require an encrypted
bonded connection before sending data, retain only the enrolled peer's identity
and keys, and reject every other peer. Enrollment must verify the intended peer
(for example using authenticated out-of-band provisioning); Just Works pairing
alone does not authenticate against an active intermediary. Configure one active
connection and require explicit physical re-enrollment to replace a Pi. The Pi
must also require the enrolled bond before accepting sensor data. Keep bond keys
in protected device storage, never in this registry or Git. Privacy addresses
require bond identity resolution; do not automatically replace the registered
address with a same-name advertisement.

The current deployment implements address selection only. The firmware names
were changed, but pairing/bonding is not required or enforced.
See the [Espressif BLE security documentation](https://docs.espressif.com/projects/esp-techpedia/en/latest/esp-friends/advanced-development/ble-application-note/connection.html#ble-security)
for the distinction between a connection, pairing, and stored bonding keys.

## Firmware repository

The firmware lives in [`argos-esp32/`](../../argos-esp32/) in this repository.
The verified build uses Arduino core 3.3.2, NimBLE-Arduino 2.3.0 and
`tools/build.py pi0805_radar` or `tools/build.py pi2304_radar` in that folder.
Both builds use the same `src/main.cpp`; name is supplied at build time.
USB CDC/JTAG is enabled on boot so both boards retain a USB serial port.
