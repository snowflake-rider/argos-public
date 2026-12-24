# Argos reverse geocoding API

[한국어](README.md) · **English**

Mac HTTP service for the latest GPS positions of users **1 and 2**, enriched
with NAVER Maps Reverse Geocoding and rendered by the connected STM32.

Use `stm32ctl status` on the Mac to check the current state, `stm32ctl start`
to resume updates, and `stm32ctl stop` to pause them, including startup at
login. See the workspace [STM32 operations guide](../../docs/hardware/STM32.en.md).

```text
PostgreSQL → existing GPS API (127.0.0.1:8767)
                     ↓
        argos-reverse-geocoding (172.30.1.55:8768)
                     ↔ NAVER Reverse Geocoding over HTTPS
                     ↓ HTTP + binary Protobuf, every 10 seconds
        ESP-01 Wi-Fi → STM32 nanopb decoder → Korean TFT
```

The service also subscribes to the Mac broker (`127.0.0.1:4222`) as
`stm32-subscriber` and holds each rider's newest iPhone fix from
`argos.riderN.phone.gps` in memory ([argos_reverse/phone.py](argos_reverse/phone.py)).
A phone fix is used only while both measurement and receipt are live and
the fix is newer than the GPS report. Only the two display riders are held.
An undated Pi report is ordered by its receipt time, so a fresh loss of fix
supersedes an older phone position. A future phone timestamp cannot block
a correction. The GPS API is still asked on every poll. The subscription starts
only when `~/.config/argos/jetstream/stm32-subscriber.json` exists
(`server/nats/setup.py` creates it) and reconnects by itself; `/health`
shows `phone_subscriber`. The subscriber flushes its subscription before
reporting connected and closes a failed connection before retrying.

Nanopb decodes **binary Protobuf**, not JSON. This API exposes both encodings
of [the same schema](proto/location.proto); the STM32 requests Protobuf.
The nationwide Juso/administrative-boundary import is not used by this service.

## Working LAN addresses

| Request | URL |
| --- | --- |
| Both users, STM32 binary | `http://172.30.1.55:8768/v1/locations/latest?format=protobuf` |
| User 1, JSON | `http://172.30.1.55:8768/v1/locations/latest?user_id=1` |
| User 2, JSON | `http://172.30.1.55:8768/v1/locations/latest?user_id=2` |
| Both users, JSON | `http://172.30.1.55:8768/v1/locations/latest` |
| Health | `http://172.30.1.55:8768/health` |

All location requests require `Authorization: Bearer <ARGOS_REVERSE_TOKEN>`.
The installer provisions this dedicated token into a private STM32 header.
The health endpoint needs no token and reports whether NAVER credentials are
configured; that flag alone does not verify that NAVER accepts them.

The Mac and ESP-01 must share this LAN. Reserve the Mac's address in the router
or rerun the installer and rebuild the firmware after its address changes.
This service is not exposed through Tailscale Funnel or a public hostname.

## NAVER Application registration

Completed on 2026-10-11: application `Argos` has Reverse Geocoding enabled,
the console confirmed this is the representative account, and live requests
using the private credentials succeeded. The steps below are for setup on
another installation.

1. Sign in to the [NAVER Cloud console](https://console.ncloud.com/).
2. Select **VPC → Application Services → Maps**. Complete **이용 신청** if needed.
3. Choose **Application 등록**, name it `Argos`, and enable **Reverse Geocoding**.
   The forward **Geocoding** API is not needed for GPS-to-address lookup.
4. Complete registration and open the application's **인증 정보**.
5. Enter its Client ID and Client Secret into the private file below, without
   committing them or copying them into the chat:

   ```dotenv
   NAVER_MAPS_CLIENT_ID=<Client ID>
   NAVER_MAPS_CLIENT_SECRET=<Client Secret>
   ```

   File: `~/.config/argos/reverse-geocoding/naver.env` (mode `0600`).

Credentials are reread on each request; saving that file is enough. No service
restart or firmware reflash is needed. Registration and terms are completed
by the account owner. See the current [Application guide](https://guide.ncloud-docs.com/docs/application-maps-app-vpc).

Requests go to the current endpoint
`https://maps.apigw.ntruss.com/map-reversegeocode/v2/gc`, using Client ID/Secret
headers and `coords=longitude,latitude`, `EPSG:4326`,
`orders=roadaddr,addr,admcode,legalcode`, `output=json`.
[Official API reference](https://api.ncloud-docs.com/docs/application-maps-reversegeocoding).

## Install / update the Mac service

Prerequisites: `uv`, Python 3.13, the existing Argos GPS API on localhost:8767,
and its `ARGOS_API_TOKEN` in `~/.config/argos/api/api.env`.

```sh
python3 tools/install.py --bind 172.30.1.55
```

The installer preserves existing keys, installs a private Python environment,
deploys the Python package outside Dropbox, and starts the per-user LaunchAgent
`com.argos.reverse-geocoding`. Rerun it after editing server code.

| Private path | Purpose |
| --- | --- |
| `~/.config/argos/reverse-geocoding/naver.env` | NAVER credentials, Mac only |
| `~/.config/argos/reverse-geocoding/server.env` | Dedicated device read token |
| `~/.config/argos/reverse-geocoding/db.env` | Insert-only `argos_environment_writer` password |
| `~/.config/argos/stm32/argos_reverse_private.h` | Generated device host/port/token |
| `~/.local/share/argos/reverse-geocoding-venv/` | Python dependencies |
| `~/.local/share/argos/reverse-geocoding-service/` | Deployed application code |
| `~/.config/argos/reverse-geocoding/server.log` | Operational errors/startup only |

To pause the service, including automatic startup at login:

```sh
stm32ctl stop
```

To resume:

```sh
stm32ctl start
stm32ctl status
```

Without the PATH shortcut, use `../../devices/stm32-display/tools/stm32ctl` from this
directory. These commands reuse the installed LaunchAgent and do not deploy
source changes or rebuild firmware.

When enabled it starts again at login. Keep the Mac awake and Docker/GPS API
running during use. Port 8768 uses authenticated HTTP on the trusted LAN;
the existing ESP-01 firmware cannot use the required SNI for direct NAVER HTTPS.
NAVER and database API credentials remain on the Mac.

## Device sensor readings

The STM32 may add `t10` (tenths of a degree Celsius, -400 to 800), `rh`
(0 to 100) and optionally `light` (0 to 100) to its location request. Valid
values are inserted into `argos.app.environment`; anything else returns 400.
If `db.env` is absent the values are accepted and dropped, and a database
failure is logged without affecting the location response. The installer
creates the login and needs the `app.environment` table, which
`server/postgres/sql/schema.sql` includes.
While the feed is stopped with `stm32ctl stop`, the installer deploys code but
cannot start the disabled LaunchAgent; run `stm32ctl start`.

## Response contract

`schema_version=1`, UTC `generated_at`, `poll_after_ms=10000`, and `locations`.
Each location includes:

- `user_id`, `state`, `has_fix`, `stale`, optional `age_seconds`.
- Optional `point`: original GPS coordinates, times, session/batch identifiers,
  speed, course, altitude, satellites, fix quality and HDOP when available.
- `address`: provider, status, selected address kind, road/lot address,
  administrative/legal areas, building name, postal code, road name/number,
  province, city/district, town/village and available codes.
- `display_text`: UTF-8 address, or coordinates when lookup is unavailable.

Unavailable optional fields are omitted. A Protobuf JSON `uint64`, including
`batch_id`, is a **string** to preserve integers above JavaScript's safe range.
Enums are names in JSON and integer values in binary. This service never
replaces GPS coordinates with an administrative area's center coordinates.

Address preference is road → lot → administrative area → legal area. NAVER
does not return a road/building address for every coordinate. An area result
identifies the containing area; it does not identify the user's building.

| GPS state | Meaning |
| --- | --- |
| `LIVE` | Valid fix measured and received within the last 10 seconds |
| `STALE` | Valid fix with a missing, future or at least 10-second-old timestamp |
| `NO_DATA` | No stored point for this user |
| `NO_FIX` | A record exists without a usable fix |

NAVER status is independently `OK`, `NO_RESULTS`, `NOT_CONFIGURED`,
`AUTH_ERROR`, `RATE_LIMITED`, `UPSTREAM_ERROR`, or `NOT_REQUESTED` (no fix).
A NAVER failure preserves the GPS response with HTTP 200. A failed GPS source
returns HTTP 503, never a false `NO_DATA`. Both checks include truncated
responses even when the received bytes happen to form valid JSON. Invalid requests return 400;
missing/wrong authentication 401; overlapping requests or requests less than
one second apart 429. The STM32 drains the 429 response and retries after two
seconds on the same TCP connection; successful responses restore ten-second
polling. Unknown/repeated query parameters are rejected.
`HEAD` requests do not query NAVER. There are no write endpoints or arbitrary
coordinate lookup endpoints.

Provider text has explicit UTF-8 byte limits. `address.truncated` indicates
shortened text. Maximum binary packet size is 6,450 bytes for two users;
nanopb uses static arrays and accepts fragmented HTTP responses with
Content-Length, without chunked transfer or compression.

## STM32 build

The `devices/stm32-display` Makefile reads this folder as `../../server/reverse-geocoding`
(`REVERSE_API_DIR`). After running the installer:

```sh
cd ../../devices/stm32-display
make -j4 REVERSE_API=1 BUILD_DIR="$HOME/.config/argos/stm32/build-reverse" \
  CROSS_COMPILE="$HOME/.local/share/nostos-toolchains/arm-15.3-extracted/Payload/bin/arm-none-eabi-"
```

Wi-Fi credentials remain in `~/.config/argos/stm32/argos_private.h`.
The portable Makefile is the supported build for this integration; CubeIDE's
generated build does not automatically include the sibling nanopb sources.
See [hardware/flash instructions](../../devices/stm32-display/ARGOS.en.md).

Two panels alternate the address and GPS coordinates/speed every five seconds.
The GPS view uses Korean labels: `위도` and `경도` truncated to three decimal
places on the first line, then `속도` and km/h on the second line.
Address failures have readable Korean messages. GPS freshness stays visible,
and the board marks missing server updates `OFFLINE`. Local DHT11/light sensor
readings remain active. Do not mistake the current old demonstration data for
a live outdoor GPS fix; user 2 currently has no stored data.

## Data handling

The service makes fresh NAVER calls for each valid GPS fix and uses the results
only for the current response/display. It does not put NAVER addresses into
PostgreSQL, disk caches, or response logs. Responses use `Cache-Control:
no-store`. This follows the reuse/storage restrictions in the
[Maps terms](https://www.ncloud.com/policy/terms/maps). Original GPS storage is
unchanged. With two fixes and ten-second polling, steady operation makes
17,280 NAVER requests per day from this device; missing fixes skip calls.
Manual requests and reconnections can add calls.

## Validation on 2026-10-11

- 19 Python/C host tests passed, including address/undefined-behavior sanitizers
  and fragmented HTTP 429 handling.
- Authenticated LAN JSON routes returned HTTP 200 for each user, and the combined
  Protobuf route returned a 487-byte message with live NAVER results.
  Unauthenticated location access returned 401.
- Firmware programmed and verified on ST-Link `066DFF3134584B3043124726`;
  final Korean GPS display image size 230,128 bytes, static data/BSS about
  31 KiB of 128 KiB RAM.
- Actual STM32 UART confirmed connection from `172.30.1.100` to port 8768 and
  repeated nanopb decoding of user 1 `STALE` / `OK` / `LOT` (47 UTF-8 bytes of
  display text), and user 2 `NO_DATA` / `NOT_REQUESTED`.
- NAVER returned a lot address and administrative/legal area information for
  the current user 1 coordinate, without a road address. The service correctly
  selected the lot address. The underlying point remains old demonstration data.
- Restarting the Mac API produced `OFFLINE`, automatic reconnection, and
  successful decoding again. The previous bridge on port 8769 was later
  archived and removed; see [STM32 operations](../../docs/hardware/STM32.en.md) for its recovery record.
- Following the final flash, the ESP initially stopped responding; one additional
  STM32 reset restored Wi-Fi and repeated successful address decoding.
- A 48-second hardware test deliberately overlapped manual user 2 requests with
  board polling: two 429 responses triggered two-second retries, followed by
  successful decoding without disconnects or parser errors. Both users decoded
  successfully four times during the test.
- TFT rendering code runs on the board, but the pixels were not visually inspected.
- Read the final board's display buffer over SWD: `위도37.655 경도126.769`, then
  `속도 8.3 km/h`. These lines occupy 264 and 156 pixels of the 300-pixel content
  width. User 2 displays `GPS 데이터 없음`. The wrapper now honors explicit newlines.
- A redeployment from the other Argos directory had removed `/v1/gps/latest`.
  It was restored in the active `server/api`
  source while preserving `/v1/route`. Both users and public health returned 200
  before the reverse-geocoding service was paused.

## Test / regenerate

```sh
uv run --with-requirements requirements.txt python -m unittest discover -s tests -v
uv run --with nanopb==0.4.9.1 --with grpcio-tools==1.84.0 python tools/generate.py
```

Tests use synthetic fixtures without writing to the real DB or calling NAVER.
They cover API authorization, fallback, freshness, coordinate order, UTF-8
limits and Python-to-C Protobuf compatibility. C tests compile the actual
firmware parser with Clang AddressSanitizer/UndefinedBehaviorSanitizer and
exercise fragmented, incomplete, oversized and malformed responses.
Vendored nanopb's license is retained in `firmware/nanopb/LICENSE.txt`.
