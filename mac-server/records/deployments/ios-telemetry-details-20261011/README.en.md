# iOS device and latest-data telemetry API — 2026-10-11

[한국어](README.md) · **English**

The user approved the existing Python API's small native-status adapter.
`GET /v1/telemetry` now forwards the inventory and sensor fields from native
`argosctl status --json --timeout-ms 2500`. The iPhone can distinguish device
detection/connection from fix, range, radio delivery and radar freshness.
Actual native sample timestamps are preserved, including partial results.
No sensor runtime, serial-port configuration, database or radio setting changed.
The older `/v1/lora` remains available.

Applied to **pi0805** and **pi2304** at 23:03 KST. `apply.py` checks the previous
server SHA, backs up the server, writes the adapter/server atomically, restarts
only `argos-gps-api.service`, and rolls back on verification failure. It is a
recorded one-time deployment script; its baseline/absent-file guards prevent
blind reapplication to a modified installation.

Verification on both Pis:

- Authenticated telemetry HTTP 200; missing owner token HTTP 401.
- Existing GPS, rear-radar and LoRa APIs HTTP 200.
- GPSD, GPS acquisition, LoRa and rear-radar MainPIDs unchanged. UWB acquisition
  shares the existing GPS recorder/streamer.
- Source hashes and each sensor's state/freshness are in [pi0805.json](pi0805.json)
  and [pi2304.json](pi2304.json). HTTP success is collection success, not proof
  of a GPS fix or live measurements from every sensor.

Backups on both hosts:
`~/.local/state/argos-gps/ios-telemetry-details-20261011-230331/server.py`.
Rollback restores that file, removes the new `telemetry.py`, and restarts only
`argos-gps-api.service`. Retain backups and sensor data.

All 44 existing API tests passed in a temporary source mirror with the archived
legacy matcher whose SHA matches the deployed matcher. The new tests cover
partial-result forwarding, bounded execution, malformed output, owner auth,
no-store and HTTP 503. The iOS prototype simulator has 12 passing tests and
supports `/v1/telemetry`; it remains separate from the canonical sensor CLI.
