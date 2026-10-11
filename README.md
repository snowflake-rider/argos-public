# Argos STM32

NUCLEO-F411RE firmware and the Mac Wi-Fi bridge that show the latest GPS
positions for users 1 and 2 on a Korean-capable TFT. The existing DHT11 and
light-sensor display remains active.

```text
PostgreSQL → Argos read API → Mac bridge → Wi-Fi / ESP-01 → STM32 TFT
```

The board displays coordinates with LIVE, STALE, NO DATA, NO FIX, or OFFLINE
status. Road-name address lookup is not yet connected.

## Layout

- `Core/`, `Drivers/`, linker scripts and CubeIDE files: firmware.
- `Makefile`: portable ARM GCC build.
- `bridge/`: authenticated TCP bridge, service installer and tests.
- `tools/`: Korean font generator and font license.
- [ARGOS.md](ARGOS.md): hardware, build and flash instructions.
- [bridge/README.md](bridge/README.md): API, protocol and service setup.

## Build and test

Create `~/.config/argos/stm32/argos_private.h` from
[config/argos_private.h.example](config/argos_private.h.example) and supply
your own Wi-Fi and device credentials. Use the same device key in the bridge
configuration. The API token stays on the Mac.

```sh
make -j4 CROSS_COMPILE=arm-none-eabi-
cd bridge
python3 -m unittest -v test_bridge.py
```

Firmware outputs default to `~/.config/argos/stm32/build/`. They contain
credentials and must remain private. Generated binaries, private settings,
IDE caches and original-file backups are excluded from Git.

The bridge uses Python's standard library. Copy
[config/bridge.json.example](config/bridge.json.example) to
`~/.config/argos/stm32/bridge.json`, replace its placeholders, and run
`python3 bridge/install.py` to install the per-user macOS LaunchAgent.

## Data API

- `GET https://argos-web-api.example-tailnet.ts.net/v1/gps/latest?user_id=1`
- `GET https://argos-web-api.example-tailnet.ts.net/v1/gps/latest?user_id=2`

Both require `Authorization: Bearer <ARGOS_API_TOKEN>`. Each response includes
`user_id`, nullable `point`, `has_fix`, nullable `age_seconds`, and `stale`.
The bridge reads the same API through Mac loopback on port 8767.

The ESP-01 connection uses authenticated plain TCP on a trusted local LAN.
Keep the Mac awake with Docker/API running and port 8769 private to that LAN.

## Validation

On 2026-10-11 the firmware was built, programmed and verified on the connected
NUCLEO-F411RE. UART captures confirmed both GPS feeds and reconnection after a
bridge restart. User 1 currently has stale demonstration data; user 2 has no
stored GPS data. This is not a test of a live outdoor GPS fix.

Vendor driver licenses are retained under `Drivers/`; font licensing is in
`tools/OFL.txt`.

