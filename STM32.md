# STM32 operations

Use this guide for STM32 tasks. The active firmware is in
[argos-stm32/](argos-stm32/README.md), and its Mac feed is the
[reverse-geocoding service](argos-reverse-geocoding/README.md).

## Start, stop, and status

Run these commands on the Mac server:

```sh
stm32ctl start          # Resume the STM32 feed and enable startup at login
stm32ctl stop           # Pause the feed and disable startup at login
stm32ctl status         # Inspect the service and GPS API health
stm32ctl status --json  # The same status as JSON
```

The executable is [argos-stm32/tools/stm32ctl](argos-stm32/tools/stm32ctl).
It uses Python 3's standard library and the existing macOS LaunchAgent
`com.argos.reverse-geocoding`; no new server or firmware is installed.
`~/.local/bin/stm32ctl` links to this executable on this Mac.
From the Argos workspace, the full relative command also works:

```sh
./argos-stm32/tools/stm32ctl status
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
    → reverse-geocoding API (172.30.1.50:8768) ↔ NAVER
    → ESP-01 Wi-Fi → STM32 nanopb decoder → TFT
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
  Docker/GPS API running. The current Mac listener is `172.30.1.50:8768`;
  `stm32ctl` reads its address from the installed LaunchAgent configuration.
- Service definition: `~/Library/LaunchAgents/com.argos.reverse-geocoding.plist`.
- Deployed Python code: `~/.local/share/argos/reverse-geocoding-service/`.
  Confirm this deployed copy when diagnosing runtime behavior; editing the
  workspace alone does not deploy the API.
- Operational log: `~/.config/argos/reverse-geocoding/server.log`.
- Board: NUCLEO-F411RE, ST-Link `066DFF3134584B3043124726`.
  Console `/dev/cu.usbmodem21302` at 115200 baud; its `status` command reports
  Wi-Fi/server state. Device paths can change after reconnecting USB.
- ESP-01 uses USART6 PC6/PC7 at 38400 baud. Read [GPIO.md](GPIO.md) before
  changing wiring, pin assignments, or UART connections.
- Build/flash instructions: [argos-stm32/ARGOS.md](argos-stm32/ARGOS.md).
  Routine start/stop needs no reflash or reset.
- Wi-Fi/device headers: `~/.config/argos/stm32/argos_private.h` and
  `argos_reverse_private.h` in that directory. NAVER/server keys stay under
  `~/.config/argos/reverse-geocoding/`. Do not print or commit their contents.
- The old TCP bridge on port 8769 has been retired. Both `argos-stm32/bridge/`
  and `mac-server/stm32-bridge/`, along with the dormant bridge LaunchAgent,
  were backed up and removed on 2026-10-11. Use the HTTP/Protobuf path above.
- The obsolete `stm32_iot/` workspace was also backed up and removed on
  2026-10-11. Recovery records for both cleanups are below.

If the service is missing, follow the
[service installation guide](argos-reverse-geocoding/README.md#install--update-the-mac-service).
Installing/deploying the service and provisioning device configuration are
separate from the routine CLI commands above.

## Verification record — 2026-10-11

Verified `start`, `stop`, `status`, and JSON output against the installed Mac
service. Repeated starts retained the same process; repeated stops succeeded.
After clearing old console input, the physical STM32 reconnected and decoded
fresh responses for users 1 and 2, both `NO FIX`. The service was then stopped
and disabled again, with the shared GPS API still healthy. Use `stm32ctl status`
for the current state. Missing-installation, launchctl-error, and invalid-command
checks also passed.

## Firmware with sensor reporting — 2026-10-12

The board now runs the build that reports room sensor readings: **230,388
bytes**, SHA-256 `3efb5e4439a19bdd919d88bddd7ea1b85a67f1f3fc37bcbd0652e8d642f97cc8`,
flashed and verified with OpenOCD. The previous image and ELF (SHA-256
`a1c4baad…2876`, described below) are saved in
`~/.config/argos/stm32/backups/before-environment-20261012/`. The older
firmware and the older Mac service are not interchangeable in one direction:
the previous service rejects the new query parameters, so deploy the service
before flashing this firmware.

## Installed firmware and obsolete workspace removal — 2026-10-11

A read-only flash read from ST-Link `066DFF3134584B3043124726` confirmed
that **`argos-stm32/` is the installed firmware source**. Both the saved
`~/.config/argos/stm32/build-reverse/argos-stm32.bin` and a fresh build of
the current source matched the installed image byte for byte: **230,128 bytes**,
SHA-256 `a1c4baad5a0d8e39b103b0113d6b0abadef671f33d685c69ac5d9b59182a1876`.
The older TCP firmware did not match. No firmware was flashed or reset.

The entire obsolete `stm32_iot/` workspace, including its nested CubeIDE
projects and caches, was removed after verifying a recovery archive containing
all 1,149 files. No LaunchAgent or workspace symlink referenced that workspace,
and no process had files open there. Its private recovery directory is:

```text
~/.config/argos/stm32/backups/stm32_iot-retired-20261011-220501/
```

`stm32_iot.tar.gz` contains the removed workspace; `verification.json` records
the checksums and comparisons, and `installed-flash.bin` preserves the board's
full flash. These files remain outside Dropbox because firmware and historical
source can contain device credentials.

## Retired TCP bridges — 2026-10-11

Neither `argos-stm32/bridge/` nor `mac-server/stm32-bridge/` was in use:
`com.argos.stm32-bridge` was disabled and unloaded, no process was running
either implementation, no files were open in either directory, and no listener
used port 8769. The deployed reverse-geocoding service had no dependency on
them. The installed firmware uses the HTTP/Protobuf service on port 8768.

Both directories were removed, together with the unused
`argos-stm32/config/bridge.json.example` and
`~/Library/LaunchAgents/com.argos.stm32-bridge.plist`. The launchd disabled
override remains in place. Private device headers, historical private bridge
configuration/logs, and saved firmware images remain available.

The verified recovery archive is outside Dropbox:

```text
~/.config/argos/stm32/backups/stm32-bridges-retired-20261011-221051/stm32-bridges.tar.gz
```

It preserves both source directories, the original UART/flash verification
captures, the LaunchAgent and configuration template, and the previous docs.
The same directory contains file hashes, verification results, and the bridge's
pre-removal staged and unstaged Git patches.

After removal, a fresh firmware build still matched the verified board flash
byte for byte. `stm32ctl status --json` confirmed that the Mac feed remained
stopped and disabled, with the shared GPS API healthy.
