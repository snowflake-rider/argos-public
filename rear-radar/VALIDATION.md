# Rear radar validation — 2026-10-09 (Asia/Seoul)

Installed at `pi0805:/home/pi/argos-pi/rear-radar` with Python 3.13.5,
Bleak 3.0.2 and dbus-fast 5.2.0. `uv sync --locked` succeeded.

- Seven automated tests passed on both the Mac and Pi. These cover parsing,
  fragmentation, invalid input, overflow recovery, warning thresholds, sensor
  freshness, HTTP health responses, and simulated BLE subscription/shutdown.
- Pi Bluetooth discovery found `LJH_RADAR` at `14:C1:9F:CE:F0:D5`.
- The service connected to the actual ESP32, discovered the expected NUS
  characteristic, subscribed, and received valid T packets.
- Live HTTP samples reported `status=ok`, `radar_present=true`, zero targets,
  `alarm=0`, and zero invalid frames. Sequences advanced from 8854 through 8861
  during the initial sampled interval. These were live packets, not replay data.
- A deliberate disconnect of only this ESP32 produced `status=disconnected`,
  null target count, and cleared measurements. Automatic discovery, reconnection,
  and subscription recovered within about four seconds. At recovery the API
  reported connection count 2, frame count 23, sequence 8873, zero invalid frames,
  and `/health` returned HTTP 200.
- `argos-rear-radar.service` is enabled and running as a user service. User
  lingering was already enabled (`Linger=yes`). No Pi reboot was performed.
- The copied firmware `src/main.cpp` SHA-256 matches the supplied file:
  `98bbc233e6f1f2bdc9c31b0ef78855e5b19444f2b08170d66bc1cdbc4c069b36`.

Limits: no moving target was observed during this validation, so real target
distance/speed accuracy and multi-target BLE delivery remain unverified.
Warning transitions, missing-radar N packets, and stale detection were tested
with synthetic data. The supplied firmware was neither rebuilt nor reflashed.
No history database, dashboard integration, or upstream publishing was added.

## Supplied console and GUI integration

Added and adapted `pi_radar.py` and `pi_radar_gui.py` to read the service's API
by default. The imported GUI is the rear-radar display; no changes were made
to the separate Argos dashboards. Direct BLE remains an explicit option.

- All 11 tests passed on the Pi, including client field mapping, fragmented
  direct BLE packets, GUI recovery, and UNKNOWN rendering for waiting/stale data.
- Installed the locked `gui` extra (pygame 2.6.1) in the module's virtual environment.
- Rendered live and simulated GUI screenshots on the Pi using SDL's dummy
  video driver; inspected both screenshots, including Korean labels and target
  rendering. No physical desktop window was launched as part of this check.
- A bounded console run read real sensor data and printed SAFE (zero targets).
- Receiver health remained OK after both GUI runs and the console run, with
  no additional BLE connections beyond the two from the earlier reconnect test.
- LoRa and database forwarding are opt-in and were not started. The imported
  server password default was replaced with environment configuration.
