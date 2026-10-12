# Team GPS over Tailscale

Run `python3 mac-server/team/deploy.py` from the Mac to pair pi0805 (Rider 1) and
pi2304 (Rider 2). It backs up replaced files under `~/.local/state/argos-team/`,
installs the Team API, preserves service/source paths, generates a separate
random peer credential, and restarts the GPS API with sharing off. Re-running
rotates that credential. No owner API tokens are copied between Pis.

Private configuration is `~/.config/argos-gps/team.json` (mode 0600): peer_id,
peer_name, fixed Tailscale peer_url, peer_token. Never commit this file. The
prototype pairs exactly these two riders; it does not discover or enroll other
riders automatically.

- Owner token: GET `/v1/team`; POST `/v1/team` with JSON `enabled` boolean,
  `session` string and increasing `sequence` integer.
- Dedicated peer token: GET `/v1/team/position` only; no owner API access.
- Sharing defaults off after API restart and expires after 15 seconds without a
  renewal. Sequence checks prevent delayed requests from undoing a newer off.
- Both Pis must be sharing before a peer is returned to the phone. No stale,
  missing, invalid, or import-error GPS is published. No coordinates are logged
  or persisted by this feature. Responses use `Cache-Control: no-store`.
- UWB remains the existing distance recorder. This feature does not change radio
  roles, open serial ports, or attempt GPS transport over the ranging firmware.

The iPhone turns sharing off in the background; background location sharing is
not implemented. Each Pi's switch applies to that Pi (one controlling phone per
rider in this prototype). A GPS lock is required for map markers.

Validation 2026-10-10: 33 GPS API tests passed, including lease expiry, out-of-order
off/renewal, scoped authentication and fix validation. Deployed Pis successfully
exchanged sharing state in both directions; both returned waiting_for_gps, so
live outdoor teammate coordinates remain to be verified.

The deployed pair uses `gps_source: "gpsd"` to query the same local GPSD service
as the C recorder. This avoids obsolete JSON-import folders and the recorder's
one-minute batch cadence. It accepts exactly one receiver with mode 2/3, valid
coordinates, and a GPS timestamp no older than three seconds; missing or
ambiguous receivers return no position. Pi clocks must agree with UTC. The
legacy store remains available for other configurations, but is not a fallback
for missing GPSD fixes. Protocol: https://gpsd.io/gpsd_json.html#_poll.
The additional GPSD fix-validation test brings the API suite to 34 passing tests.

## UWB distance

Private pairing also specifies `peer_uwb_address` and `uwb_db`. Rider 1 reads
AA02 from `~/argos-pi/gps-sensor-c/gps.db`; Rider 2 reads AA01 from
`~/.local/state/argos-gps/gps.db`, matching the deployed recorders' working
directories. The API opens SQLite read-only and does not acquire the serial port
or modify the recorder. Its `members[].uwb` object contains `status`, `distance_m`
and `sample_age_s`. This is the local radio's observation, independent of peer
GPS availability; it remains gated by the viewer's Team toggle.

Only the latest row matching the paired radio is considered. Negative/nonfinite
ranges, missing databases/tables, and local wall-clock or monotonic ages outside
0–8 seconds yield no distance. Eight seconds accommodates the existing five-second
commit interval; the phone also expires a displayed range without a new response.
No GPS-derived substitute is labelled UWB. API tests cover wrong-peer exclusion,
zero preservation, stale/future timestamps, invalid data, and missing storage.
