# STM32 operations

[한국어](STM32.md) · **English**

Use this guide for STM32 tasks. The active firmware is in
[devices/stm32-display/](../../devices/stm32-display/README.en.md), and its Mac feed is the
[reverse-geocoding service](../../server/reverse-geocoding/README.en.md).

## Start, stop, and status

Run these commands on the Mac server:

```sh
stm32ctl start          # Resume the STM32 feed and enable startup at login
stm32ctl stop           # Pause the feed and disable startup at login
stm32ctl status         # Inspect the service and GPS API health
stm32ctl status --json  # The same status as JSON
```

The executable is [devices/stm32-display/tools/stm32ctl](../../devices/stm32-display/tools/stm32ctl).
It uses Python 3's standard library and the existing macOS LaunchAgent
`com.argos.reverse-geocoding`; no new server or firmware is installed.
`~/.local/bin/stm32ctl` links to this executable on this Mac.
From the Argos workspace, the full relative command also works:

```sh
./devices/stm32-display/tools/stm32ctl status
```

Repeated `start` or `stop` calls are safe. `start` waits for the feed's health
endpoint; an already running service is left running. `stop` unloads the feed
and keeps it disabled across login/reboot until `start` is used again.
This controls the Mac feed, not the STM32 firmware's polling switch: while
stopped, the board can still retry connections and shows cached data as
`OFFLINE`. Its local temperature/light display continues, but readings are
stored only while the feed runs.
GPS ingestion, PostgreSQL, and the shared GPS API continue running.

`status` probes health only, without location reads or NAVER calls. A running,
healthy service does not prove that the board is connected or that either
rider has a valid GPS fix. Exit 0 means the command succeeded (including a
stopped status); exit 1 means an operation failed or a loaded feed/upstream
is unhealthy; invalid arguments use exit 2. JSON includes `state`, `enabled`,
`loaded`, `pid`, `endpoint`, `service_healthy`, and `gps_api_healthy`.

## Room sensor readings

The board reads its DHT11 and CDS light sensor every five seconds and adds the
latest values to each location poll (`&t10=…&rh=…&light=…`; `t10` is tenths of
a degree Celsius, `light` is 0 dark to 100 bright, not lux). A reading older
than 30 seconds is not sent. The Mac feed stores each one in PostgreSQL
`argos.app.environment` with the insert-only `argos_environment_writer` login
(`~/.config/argos/reverse-geocoding/db.env`). A storage failure is logged and
never blocks the GPS response. Signed-in iOS riders read the latest row from
`GET /v1/environment/latest` on the Mac API ("아르고스 오늘 날씨"). These are room
readings at the board, not outdoor weather.

```text
DHT11 + CDS → STM32 → ESP-01 poll → reverse-geocoding API (8768)
    → app.environment → Mac API /v1/environment/latest → iOS
```

Verified 2026-10-12: after flashing, rows arrived about every five to ten
seconds (for example 31.4 °C, 41 %, light 72) and the deployed API container
returned the latest row. The iOS spoken command was not exercised end to end.

## When GPS updates reach the display

```text
Rider 1 / Rider 2 GPS → Mac PostgreSQL
    → GPS read API (127.0.0.1:8767)
    → reverse-geocoding API (172.30.1.55:8768) ↔ NAVER
    → ESP-01 Wi-Fi → STM32 nanopb decoder → TFT
```

The feed also subscribes to the Mac broker as `stm32-subscriber`
(`argos.*.phone.gps`): the Mac API announces each rider's newest iPhone fix
there as it stores it. For each rider the feed answers with whichever is newer,
that fix or the stored point. Fixes are held in memory only, so after a restart
the feed shows the stored point until the next upload. `/health` reports
`phone_subscriber` as `connected`, `disconnected` or `disabled` (no credential
file `~/.config/argos/jetstream/stm32-subscriber.json`); the board still polls
and needs no firmware change.

```text
iPhone → Mac API (POST /v1/session/points) → PostgreSQL
                    └→ broker argos.riderN.phone.gps → reverse-geocoding API (stm32-subscriber)
```

The board requests both users in one Protobuf response:
`GET /v1/locations/latest?format=protobuf`, normally every **10 seconds**.
It requests immediately after a successful connection. It does **not** wait
for both riders to submit a fix and there is no push triggered by GPS arrival.
Each user gets their own latest stored measurement and freshness state.
One missing fix does not prevent the other user's position from being shown.

After a point is committed to PostgreSQL, the board gets it on the next
successful poll, normally within about 10 seconds plus API/address lookup
time. Network outages, retries, and upstream failures can delay this further.
Arrival on the live NATS feed alone is not enough: this firmware reads the
database-backed latest-GPS endpoint.

The TFT alternates address and GPS/speed views every five seconds. States:

| State | Meaning |
| --- | --- |
| `LIVE` | Valid GPS fix less than 10 seconds old |
| `STALE` | Valid fix at least 10 seconds old, with unknown time, or future time |
| `NO DATA` | No stored measurement for that user |
| `NO FIX` | A measurement exists without a usable GPS fix |
| `OFFLINE` | Connection lost or no successful response for 25 seconds |

NAVER address failures are reported independently from GPS availability.

## Service and hardware reference

- Mac and STM32 must be on the same reachable LAN. Keep the Mac awake and
  Docker/GPS API running. The current Mac listener is `172.30.1.55:8768`;
  `stm32ctl` reads its address from the installed LaunchAgent configuration.
  The Mac's address is not reserved in the router: on 2026-10-12 it moved from
  `172.30.1.50` to `.55` and the feed stopped for 16 hours. After such a change
  rerun the installer with the new `--bind`, then rebuild and flash the firmware.
- Service definition: `~/Library/LaunchAgents/com.argos.reverse-geocoding.plist`.
- Deployed Python code: `~/.local/share/argos/reverse-geocoding-service/`.
  Confirm this deployed copy when diagnosing runtime behavior; editing the
  workspace alone does not deploy the API.
- Operational log: `~/.config/argos/reverse-geocoding/server.log`.
- Board: NUCLEO-F411RE, ST-Link `066DFF3134584B3043124726`.
  Console `/dev/cu.usbmodem21302` at 115200 baud; its `status` command reports
  Wi-Fi/server state. Device paths can change after reconnecting USB.
- ESP-01 uses USART6 PC6/PC7 at 38400 baud. Read [GPIO.md](GPIO.en.md) before
  changing wiring, pin assignments, or UART connections.
- Build/flash instructions: [devices/stm32-display/ARGOS.md](../../devices/stm32-display/ARGOS.en.md).
  Routine start/stop needs no reflash or reset.
- Wi-Fi/device headers: `~/.config/argos/stm32/argos_private.h` and
  `argos_reverse_private.h` in that directory. NAVER/server keys stay under
  `~/.config/argos/reverse-geocoding/`. Do not print or commit their contents.
- The old TCP bridge on port 8769 has been retired. Both `devices/stm32-display/bridge/`
  and `server/stm32-bridge/`, along with the dormant bridge LaunchAgent,
  were backed up and removed on 2026-10-11. Use the HTTP/Protobuf path above.
- The obsolete `stm32_iot/` workspace was also backed up and removed on
  2026-10-11. Recovery records for both cleanups are below.

If the service is missing, follow the
[service installation guide](../../server/reverse-geocoding/README.en.md#install--update-the-mac-service).
Installing/deploying the service and provisioning device configuration are
separate from the routine CLI commands above.

## History

Verification records, the installed-firmware notes and where the retired TCP
bridges are archived: [docs/records/history/STM32-records-20261011.md](../records/history/STM32-records-20261011.en.md).
