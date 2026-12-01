# iOS LoRa telemetry API — 2026-10-11 KST

[한국어](README.md) · **English**

The user approved adding a small Python adapter to the existing iPhone API as
an exception to the C-only rule. All sensor acquisition and status inspection
remain in the existing native programs. The API forwards
`~/argos-pi/cli/build/argosctl sensors latest lora --json` at authenticated
`GET /v1/lora`, with a one-second timeout and output validation.

Applied only `gps-api/argos_gps/server.py` and the new `lora.py` to the existing
installed package on both Pis. `apply.py` verified the original server checksum,
saved it, atomically replaced those files, restarted only `argos-gps-api.service`,
and checked the new authenticated response and existing GPS/radar endpoints.
It includes rollback on verification failure. This is a one-time migration;
the baseline guard deliberately rejects rerunning it against the changed source.

- Both Pis: LoRa HTTP 200, unauthorized HTTP 401, GPS HTTP 200, radar HTTP 200.
- Both Pi snapshots: recent peer data and delivery acknowledgement, no GPS fix.
- GPSD, recorder/streamer, LoRa and radar PIDs stayed unchanged on each Pi.
- API host suite: all 41 tests passed using a temporary mirror with the
  deployed matcher's exact source (`cd5347188dba348c51d11ac652e1fe28dec935afb64f2b9879a32ae52d15efe3`).
  The workspace's old `osrm-benchmark` path is absent; the matching archived
  module was supplied only to the temporary validation layout.
- iOS: 28 sensor/layout unit checks and 2 actual HTTP simulator checks passed,
  plus all 11 local simulator tests. Debug/Release simulator builds and the
  signed device build succeeded. The connected iPhone 15 Pro Max received
  the app and launched Telemetry; its UI suite could not initialize iOS
  automation mode on either of two attempts. This is not a physical UI pass.

See `pi0805.json` and `pi2304.json` for sanitized responses, source checksums,
sensor PIDs and the remote backup directory. No credentials are included.
On each Pi, the original server is saved at:

`~/.local/state/argos-gps/ios-telemetry-lora-20261011-223138/server.py`

To roll back, restore that file to
`~/.local/share/argos-gps/app/gps-api/argos_gps/server.py`, remove only the newly
added `lora.py`, and restart `argos-gps-api.service`. The app then shows LoRa
unavailable; other sensor paths remain present.
