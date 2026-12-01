# LD2451 rear radar (C)

[한국어](REAR-RADAR.md) · **English**

A BlueZ D-Bus NUS subscriber with an address-pinned connection. It runs on its
own thread inside the sensor stream and is optional: without `RADAR_ADDRESS`
its status is `disabled`, and a lost link never stops GPS, UWB or LoRa.

## Build and deploy

On a Debian Raspberry Pi, install `libglib2.0-dev` and `pkg-config`. The
receiver is built into `src/build/argos-sensor-stream` by `make -C src`, and
`make -C src test` runs its protocol tests.

Set the registered address for the stream, either `RADAR_ADDRESS=` in
`~/.config/argos/direct-stream.env` or a drop-in such as
`config/pi0805/argos-jetstream.service.d/90-radar.conf`. The address must match
`config/device-links.json`. The Mac-side
`mac-server/ble/install-device-link.py` writes that drop-in from the registry
(see [BLE-DEVICE-LINKS.md](BLE-DEVICE-LINKS.en.md)). The former
`argos-rear-radar.service`, its HTTP API on `127.0.0.1:8768` and the
`argos-radar` binary are removed from the source and from both Pis. The receiver uses BlueZ on the system bus and requires the
user's existing Bluetooth permissions. It never connects by name or to an
unregistered address. Only one receiver should own each assigned BLE connection.

The stream writes the frame as the `radar` section of
`/run/user/<uid>/argos-stream/status.json` with the same status and target fields
as the former API. Data becomes stale after two seconds.

A valid `N` notification means `radar_missing`, while `T` with zero targets is a
real empty detection frame. Missing/stale/disconnected data reports UNKNOWN and
no usable targets. Disconnect clears frame and partial-line state. BlueZ restarts
and BLE disconnects trigger discovery/reconnection to the same address.

Warnings use the existing prototype thresholds: approaching targets at <=10m or
TTC <=2s are DANGER; <=30m or TTC <=4s are WARNING; other approaching targets are
CAUTION. Other valid frames are SAFE. This does not certify road safety.

Tests (`src/tests/test_radar_protocol.c`) cover warning levels, real protocol boundaries, truncated targets, integer overflow,
fragmented/coalesced notifications, oversized-line recovery and embedded NULs.
No Python runtime or test dependency is required on the Pi.

## Code layout

| File | What it does | Needs Bluetooth to test? |
| --- | --- | --- |
| `src/radar_protocol.c` | Parses `N`/`T` lines, reassembles BLE fragments, warning level and TTC per target | No |
| `src/radar_receiver.c` | BlueZ connection steps, notifications, the snapshot JSON | Yes, except the disabled/disconnected snapshot |

`radar_receiver.c` reads top to bottom: shared state, BlueZ helpers, the
2-second `tick()` state machine (discover, connect, subscribe), BlueZ signal
handlers, then the thread entry point and snapshot.

The implementation follows the BlueZ [device](https://bluez.readthedocs.io/en/latest/device-api/),
[GATT](https://bluez.readthedocs.io/en/latest/gatt-api/) and
[adapter](https://bluez.readthedocs.io/en/latest/adapter-api/) D-Bus APIs.
Address selection is not authenticated pairing; firmware bonding remains off.
