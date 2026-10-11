# Argos rear radar

Data path: **LD2451 → UART → ESP32-C3 → BLE → pi0805**. The supplied source
calls the radar LD2451 (rather than LP2451). This independent sensor module
exposes current readings for other Argos processes without changing GPS acquisition.

## Run on the Pi

```sh
cd ~/argos-pi/rear-radar
uv sync --locked
.venv/bin/python receiver.py
curl http://127.0.0.1:8768/latest
```

Python 3.11+, BlueZ, and a powered Bluetooth adapter are required. Dependencies
are isolated in `.venv`. BLE uses [Bleak](https://bleak.readthedocs.io/en/latest/api/client.html).
No pairing or firmware changes are required. Default discovery selects the
advertised name `LJH_RADAR`; the current pi0805 profile uses
`--address 7C:E8:B1:D3:8B:4E --name pi0805_radar`, matching
`config/device-links.json` at the repository root.
Only one receiver should connect to the ESP32 at a time.

Install the user service after syncing dependencies:

```sh
mkdir -p ~/.config/systemd/user
cp ../config/systemd/argos-rear-radar.service ~/.config/systemd/user/
cp -R ../config/pi0805/argos-rear-radar.service.d ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user enable --now argos-rear-radar.service
journalctl --user -u argos-rear-radar.service -n 30 --no-pager
```

Stop with `systemctl --user disable --now argos-rear-radar.service`.
The service retries discovery/connection automatically. After 12 seconds without
a valid packet, it reconnects. Timeout values are configurable on the command line.

## Argos consumer contract

`GET /latest` and `GET /v1/rear-radar` return a JSON snapshot (HTTP 200).
`GET /health` returns that snapshot with HTTP 200 only when radar data is fresh,
otherwise HTTP 503. The API binds to loopback port 8768 by default.
For access from the Mac without changing the bind address:

```sh
ssh -N -L 8768:127.0.0.1:8768 pi0805
```

Consumers must check `status == "ok"` before using measurements:

| Status | Meaning |
| --- | --- |
| `ok` | Fresh T frame, including a valid zero-target frame |
| `waiting` | BLE connected, no valid packet received yet |
| `radar_missing` | ESP32 explicitly sent N: no UART radar frames for 5 seconds |
| `stale` | No valid packet for 2 seconds |
| `disconnected` | ESP32 disconnected, unavailable, or connection failed |

`targets` contains `angle_deg` (negative = left), `distance_m`, `direction`
(1 = approaching, 0 = receding), `speed_kmh`, `snr`, and estimated `ttc_seconds`.
The snapshot includes ESP32 `sequence`, raw radar `alarm`, Pi receive timestamp
`received_at_ms`, monotonic `age_seconds`, frame/error/connection counters,
`target_count`, and the derived `warning`. Sequence is scoped to an ESP32 boot
and wraps at uint32; it is not a global identifier. Receive time is not capture time.

Warnings reproduce the supplied log tool's prototype thresholds, using the most
severe approaching target with nonzero speed: DANGER at ≤10 m or TTC ≤2 s,
WARNING at ≤30 m or TTC ≤4 s, otherwise CAUTION. SAFE means no approaching
moving targets in a fresh frame. TTC = distance / (speed / 3.6); it assumes constant
relative speed. These thresholds are prototype logic, not validated collision predictions.
The raw sensor alarm remains a separate field. Missing/stale/disconnected data
always produces UNKNOWN, empty targets, and null target count/alarm, never SAFE.

No history database or upstream broker publishing is enabled by this module.
Readings live in memory; the firmware retains its existing on-device flash logs.

## Console and Pi display

`pi_radar.py` and `pi_radar_gui.py` were imported from the supplied Pi scripts
and adapted to consume the receiver API by default. The console and GUI can run
together while the service owns the BLE connection.

```sh
cd ~/argos-pi/rear-radar
uv sync --locked --extra gui
.venv/bin/python pi_radar.py --quiet
.venv/bin/python pi_radar_gui.py
# Pi desktop display from SSH (when the desktop uses DISPLAY=:0):
DISPLAY=:0 .venv/bin/python pi_radar_gui.py --fullscreen
```

The GUI keeps the supplied Korean radar view, target list, warning history,
mirror/fullscreen controls, demo mode, and PNG capture. It uses the installed
Argos Noto Sans KR font when available. ESC/Q closes the window; F toggles fullscreen.
Run `--demo` for simulated targets, or `--shot /tmp/radar.png --shot-sec 4` for
a bounded screenshot run. Closing either client leaves the receiver service running.
Both clients accept `--api URL`, custom distance/TTC thresholds, and `--ble`
for standalone operation. Custom client thresholds affect only that client's
display; the receiver JSON retains its documented default thresholds.

Before direct BLE mode, stop `argos-rear-radar.service` and run just one direct
BLE client. Restart the service afterwards. Direct BLE parsing uses the same
validated decoder as the service. Missing or stale GUI data displays UNKNOWN
or an explicit disconnected/missing-radar banner, never a fresh SAFE indication.

The imported GUI's LoRa/environment and database features are **off by default**
because this integration is for rear radar. They are retained as optional code:
install `--extra lora` and pass `--lora` to enable serial acquisition. Forwarding
additionally requires `--db` and a configured `ARGOS_IOT_SERVER_PASSWORD`
environment variable (or `--server-pw`). No embedded password is retained.
LoRa and database forwarding have not been exercised by this integration.

## Firmware and wire format

`firmware/esp32_rear_radar/` preserves the supplied `src/main.cpp`, Arduino
sketch, PlatformIO configuration, and serial log tool. Build using PlatformIO
from that directory (`pio run`). Firmware has not been reflashed by installing
the receiver. Generated files, the source ZIP, and old field recordings are excluded.

Wiring from supplied firmware: LD2451 TX → ESP32 GPIO18 (RX), LD2451 RX → GPIO17
(TX), VCC 5V, GND; UART 115200. BLE name `LJH_RADAR`, Nordic UART service
`6e400001-b5a3-f393-e0a9-e50e24dcca9e`, notify characteristic
`6e400003-b5a3-f393-e0a9-e50e24dcca9e`.

```text
T,sequence,count,alarm[,angle,distance,direction,speed,snr]...\n
N,sequence\n
```

The receiver validates exact counts/ranges (up to 10 targets), supports split
or combined notifications, rejects malformed/oversized lines, and discards
partial data across BLE sessions. No commands are written to the radar.

## Tests

```sh
python3 -m unittest discover -s tests -v
```

Install the `gui` extra to include the GUI tests. Tests exercise fragmentation, malformed packets, resynchronization, maximum
targets, warning thresholds, stale/missing/disconnected states, HTTP responses,
and a simulated BLE subscription/shutdown. Hardware verification is recorded
in `VALIDATION.md` separately from simulated checks.
