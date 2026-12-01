# Argos STM32

[한국어](README.md) · **English**

NUCLEO-F411RE firmware that requests the latest GPS positions and NAVER
addresses for users 1 and 2 over Wi-Fi, decodes them with nanopb, and renders
them on a Korean-capable TFT. The DHT11 and light-sensor display remains active, and each poll reports the
latest reading to the Mac for `app.environment` (see [STM32.md](../../docs/hardware/STM32.en.md)).

```text
PostgreSQL → Argos read API → Mac reverse-geocoding API ↔ NAVER Maps
                                      ↓ HTTP / Protobuf
                                ESP-01 → STM32 TFT
```

The active server is the separate sibling directory
[reverse-geocoding](../../server/reverse-geocoding/README.en.md). The board polls
both users every ten seconds and alternates address and GPS/speed views every
five seconds. LIVE, STALE, NO DATA, NO FIX and OFFLINE states remain explicit.
Address lookup failures are displayed independently from GPS availability.
The nationwide address-data import has been stopped; NAVER results are used
only for the current response/display and are not stored in PostgreSQL.

For start/stop commands, service status, and GPS timing, read the workspace
[STM32 operations guide](../../docs/hardware/STM32.en.md). On the Mac, use `stm32ctl start`,
`stm32ctl stop`, and `stm32ctl status`; the executable is
[tools/stm32ctl](tools/stm32ctl). This controls the existing Mac feed and needs
no firmware reflash.

## Layout

- `Core/`, `Drivers/`, linker scripts and CubeIDE files: firmware.
- `Makefile`: portable ARM GCC build.
- `tools/`: Korean font generator and font license.
- [ARGOS.md](ARGOS.en.md): hardware, build and flash instructions.
- [Reverse API README](../../server/reverse-geocoding/README.en.md): NAVER registration, API and service setup.

## Build and test

Create `~/.config/argos/stm32/argos_private.h` from
[config/argos_private.h.example](config/argos_private.h.example) and supply
your own Wi-Fi credentials. Run the sibling API's installer to provision
`~/.config/argos/stm32/argos_reverse_private.h` with the host and dedicated
device read token. NAVER and database API credentials stay on the Mac.

```sh
python3 ../../server/reverse-geocoding/tools/install.py --bind 172.30.1.50
make -j4 CROSS_COMPILE=arm-none-eabi- BUILD_DIR="$HOME/.config/argos/stm32/build-reverse"
cd ../../server/reverse-geocoding
uv run --with-requirements requirements.txt python -m unittest discover -s tests -v
```

Firmware outputs default to `~/.config/argos/stm32/build/`. They contain
credentials and must remain private. Generated binaries, private settings,
IDE caches and original-file backups are excluded from Git.

`REVERSE_API=1` is the default. The portable Makefile includes the sibling
project's HTTP parser, generated messages and nanopb runtime. Use this Makefile
for the new integration; CubeIDE's generated build does not include them.

## Device API

- STM32: `GET http://172.30.1.50:8768/v1/locations/latest?format=protobuf`
- User 1 JSON: `GET http://172.30.1.50:8768/v1/locations/latest?user_id=1`
- User 2 JSON: `GET http://172.30.1.50:8768/v1/locations/latest?user_id=2`

These require `Authorization: Bearer <ARGOS_REVERSE_TOKEN>`, already provisioned
in the private firmware header. The broad Argos GPS API still runs on localhost
8767 and at `https://argos-web-api.example-tailnet.ts.net`; the reverse service reads
it through loopback. See [its documentation](../../server/api/README.en.md) for that separate API.

The ESP-01 connection uses authenticated HTTP on the trusted local LAN.
Keep the Mac awake with Docker/API running and port 8768 private to that LAN.

## Validation

On 2026-10-11 the firmware was built, programmed and verified on the connected
NUCLEO-F411RE. UART confirmed requests to port 8768 and successful nanopb
decoding of both users with real NAVER results. Nineteen host tests cover the
API and C decoder, including fragmented HTTP 429 responses. On a busy response,
the board keeps TCP connected and retries after two seconds.
User 1 currently has stale demonstration data and a successful lot-address
result (NAVER returned no road address for this point); user 2 has no stored
GPS data. The ESP initially stopped responding after the final flash; an
additional STM32 reset restored repeated successful decoding. This is not a
test of a live outdoor GPS fix or a visual inspection of the TFT pixels.

Vendor driver licenses are retained under `Drivers/`; font licensing is in
`tools/OFL.txt`.
