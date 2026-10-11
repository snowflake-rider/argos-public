# Argos database to STM32 over Wi-Fi

The connected NUCLEO-F411RE now receives users 1 and 2 through this path:

```text
PostgreSQL → authenticated Argos API on Mac loopback :8767
           → Mac bridge 172.30.1.50:8769
           → local Wi-Fi → ESP-01 172.30.1.100 → USART6 → STM32 TFT
```

The bridge polls `GET /v1/gps/latest?user_id=1` and `?user_id=2` every two
seconds, authenticates with the existing API token, and translates the results
into the STM32's existing `NAME` and `ADDR` messages. It supplies coordinates,
not reverse-geocoded street addresses. A genuine zero coordinate stays valid.
Missing data, a missing fix, stale data, and API failures have distinct labels.

The public HTTPS endpoints remain available for other clients:

- `https://argos-web-api.example-tailnet.ts.net/v1/gps/latest?user_id=1`
- `https://argos-web-api.example-tailnet.ts.net/v1/gps/latest?user_id=2`

They require `Authorization: Bearer <ARGOS_API_TOKEN>`. The API server project maintains the full contract in `mac-server/api/STM32.md`.

## Why the local bridge

The actual ESP-01 reports AT firmware `1.7.4.0` / SDK `3.0.5-dev` and returns
`ERROR` for `AT+CIPSSLCSNI?`. Its existing application uses a TCP line protocol.
The bridge reuses that transport and display while keeping the broad API token
on the Mac. The new device credential permits only this two-user feed.

The device connection is **plain TCP on the trusted local Wi-Fi**, authenticated
with its own key and restricted to its configured source IP. It is not a public
HTTPS or encrypted TCP endpoint; do not expose port 8769 to the internet. The
public API's HTTPS and authentication remain in place. For direct internet use,
the Wi-Fi module would need a firmware/hardware upgrade with supported TLS
certificate validation and SNI. Espressif documents SNI in its
[ESP-AT TCP/IP commands](https://docs.espressif.com/projects/esp-at/en/latest/esp32/AT_Command_Set/TCP-IP_AT_Commands.html#at-cipsslcsni-query-or-set-ssl-client-server-name-indication-sni).

## Running service

Installed LaunchAgent: `com.argos.stm32-bridge`. It starts at user login and
restarts after failure. The Mac must remain awake, with Docker and the API
running. The STM32 and Mac must be on the same reachable LAN. Reserve
`172.30.1.50` for the Mac and `172.30.1.100` for the STM32 in the router's DHCP
settings, or update the private configuration and firmware when addresses change.

```sh
launchctl print "gui/$(id -u)/com.argos.stm32-bridge"
launchctl kickstart -k "gui/$(id -u)/com.argos.stm32-bridge"
tail -n 30 "$HOME/.config/argos/stm32/bridge.log"
```

Private files, outside Dropbox/source control:

- `~/.config/argos/stm32/bridge.json`: listener, allowed device, dedicated key,
  API configuration path, and polling interval.
- `~/.config/argos/stm32/argos_private.h`: Wi-Fi settings, bridge address, and
  matching device login, consumed at firmware build time.
- `~/.config/argos/api/api.env`: existing database/API credentials; never sent
  to the STM32.
- `~/.config/argos/stm32/build/`: built firmware, which embeds the device and
  Wi-Fi credentials and must remain private.
- `~/.config/argos/stm32/backups/`: original source files and the complete
  512 KiB flash image from before the change.

The STM32 sends `[ARGOS_STM32:<dedicated-key>]` once after connecting. No newline
is required for this login. After authentication, each user receives two lines:

```text
[ARGOS]NAME@1@User 1 (STALE)
[ARGOS]ADDR@1@37.655800, 126.769100
[ARGOS]NAME@2@User 2 (NO DATA)
[ARGOS]ADDR@2@No GPS data
```

The firmware marks cached positions `OFFLINE` after losing the connection or
ten seconds without display updates. It reconnects automatically. DHT11/CDS
measurements still run and appear on the existing display; their legacy uplink
is consumed by this read bridge but is **not inserted into PostgreSQL**.

To reinstall the service from this directory:

```sh
python3 install.py
```

To stop it:

```sh
launchctl bootout "gui/$(id -u)/com.argos.stm32-bridge"
```

## Tests and hardware evidence

```sh
python3 -m unittest -v test_bridge.py
```

Five tests cover device authentication, both user feeds, API failures, missing
data/fixes, valid zeros, invalid coordinates, and mismatched user responses.
Private hardware verification captures remain in the Argos workspace at
`mac-server/stm32-bridge/verification/`. The API has its own 17 tests, including
database integration tests.

Hardware identity: NUCLEO-F411RE, ST-Link serial `066DFF3134584B3043124726`;
console `/dev/cu.usbmodem21302` at 115200 baud. ESP-01 uses USART6 at 38400 baud.
The firmware lives at the root of this `argos-stm32` repository; see
[../ARGOS.md](../ARGOS.md) for build and flash commands. The original source
folder was preserved when this repository was created.
