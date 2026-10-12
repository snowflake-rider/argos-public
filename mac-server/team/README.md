# Team GPS over Tailscale

pi0805 (Rider 1) and pi2304 (Rider 2) are paired so each phone can show the
other rider. The code is the Team API in `gps-api/argos_gps/team.py`, installed
on each Pi with `sh gps-api/deploy/install.sh` (see [gps-api](../../gps-api/README.md)).

`deploy.py` in this folder installs the current `gps-api/argos_gps` on both Pis
from the Mac: it copies the modules, removes ones no longer in the source,
rotates the credential the two Pis use with each other, and restarts
`argos-gps-api`. Each phone's own API token is not changed.

Private configuration on each Pi is `~/.config/argos-gps/team.json` (mode 0600):
`peer_id`, `peer_name`, fixed Tailscale `peer_url`, `peer_token`. Never commit
this file. The prototype pairs exactly these two riders; it does not
discover or enroll others.

- Owner token: GET `/v1/team`; POST `/v1/team` with JSON `enabled` boolean,
  `session` string and increasing `sequence` integer.
- Dedicated peer token: GET `/v1/team/position` only; no owner API access.
- A phone's viewing lease defaults off after an API restart and expires after 15
  seconds without a renewal. Sequence checks prevent delayed requests from undoing a newer off.
- Since 2026-10-12 each Pi always gives its fix to the paired Pi, with no phone
  open; the lease only gates what a Pi returns to its own phone. No stale,
  missing or invalid GPS is published. No coordinates are logged or stored by
  this feature. Responses use `Cache-Control: no-store`.

The position comes from the Pi's local GPSD (`?POLL`,
https://gpsd.io/gpsd_json.html#_poll), the same feed `argos-sensor-stream`
reads. It accepts exactly one receiver with mode 2/3, valid coordinates and a
GPS timestamp no older than three seconds; otherwise no position is returned.
Pi clocks must agree with UTC. There is no stored-GPS fallback: the Pi keeps no
GPS database.

The iPhone turns sharing off in the background. A GPS lock is required for map
markers. Live outdoor teammate coordinates remain to be verified: on 2026-10-10
both Pis exchanged sharing state but returned `waiting_for_gps`.

## UWB distance

The Pi API returns no UWB. The iPhone takes the range to the paired radio from
the UDP phone feed that `argos-sensor-stream` pushes
(`argos-pi/docs/STREAM.md`). No GPS-derived substitute is labelled UWB.
