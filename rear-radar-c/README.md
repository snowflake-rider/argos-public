# LD2451 BLE receiver (C)

A BlueZ D-Bus NUS subscriber with an address-pinned connection and a read-only
JSON API on `127.0.0.1:8768`. This supplies pi2304's previously missing radar
receiver. pi0805 retains its existing legacy Python receiver; both consume the
same ESP32-C3 firmware protocol and expose compatible status/target fields.

## Build and deploy

On a Debian Raspberry Pi, install `libglib2.0-dev` and `pkg-config`, then:

```sh
make all test
```

From the parent Argos workspace on the Mac, after copying/building this directory:

```sh
python3 mac-server/ble/install-device-link.py --pi pi2304 --apply
```

The registry must select `receiver_runtime: c` and a verified Bluetooth address.
The base unit stays disabled by ExecCondition until the installer supplies an
address drop-in. It is a user service; enable user lingering for boot operation.
The receiver uses BlueZ on the system bus and requires the user's existing
Bluetooth permissions. It never connects by name or to an unregistered address.
Only one receiver should own each assigned BLE connection.

`GET /latest` and `/v1/rear-radar` return current state. `/health` returns HTTP 200
only for fresh radar frames, otherwise 503. Data becomes stale after two seconds.
A valid `N` notification means `radar_missing`, while `T` with zero targets is a
real empty detection frame. Missing/stale/disconnected data reports UNKNOWN and
no usable targets. Disconnect clears frame and partial-line state. BlueZ restarts
and BLE disconnects trigger discovery/reconnection to the same address.

Warnings use the existing prototype thresholds: approaching targets at <=10m or
TTC <=2s are DANGER; <=30m or TTC <=4s are WARNING; other approaching targets are
CAUTION. Other valid frames are SAFE. This does not certify road safety.

Tests cover real protocol boundaries, truncated targets, integer overflow,
fragmented/coalesced notifications, oversized-line recovery and embedded NULs.
No Python runtime or test dependency is required on the Pi.

The implementation follows the BlueZ [device](https://bluez.readthedocs.io/en/latest/device-api/),
[GATT](https://bluez.readthedocs.io/en/latest/gatt-api/) and
[adapter](https://bluez.readthedocs.io/en/latest/adapter-api/) D-Bus APIs.
Address selection is not authenticated pairing; firmware bonding remains off.
