# Argos Pi API for the rider's phone

[한국어](README.md) · **English**

A small Python 3.10+ service on each Pi for the native iPhone app: team
position sharing. Uses only the Python standard library. It stores nothing: since 2026-10-12 it has no database, file import,
ride history, routing or matching. GPS history lives in Mac PostgreSQL and the
iPhone reads ride history from the central API.

## Local development

From `gps-api`:

```sh
python3 -m argos_gps
```

The default listener is loopback, port 8766.

## Raspberry Pi installation

Copy this folder (`devices/pi-gps-api`) to the Pi as `~/gps-api`. Run as the user that runs the Argos sensor services:

```sh
sh ~/gps-api/deploy/install.sh
systemctl --user status argos-gps-api
journalctl --user -u argos-gps-api -f
```

The installer creates a separate service and a random API token, without changing
the sensor services. It starts the API on port 8766. User lingering is
needed for startup without login (already documented for the existing Pi logger).
The install script updates and restarts only `argos-gps-api.service`. It
copies files and does not delete modules that were removed from the source;
remove those from `~/.local/share/argos-gps/app/gps-api/argos_gps` by hand.

Configure the bind address in `~/.config/argos-gps/service.env`.
The wildcard bind supports DHCP address changes; use only on your private network,
with no router port forwarding. All API reads require the generated bearer token.
The token is stored on the iPhone in Keychain. The prototype uses HTTP over the
password-protected hotspot. For another network, use HTTPS with a trusted certificate.

Stop/remove startup using `systemctl --user disable --now argos-gps-api`; this
does not stop GPS recording or delete either database or JSON files.

## Deploying to both Pis from the Mac

```sh
python3 devices/pi-gps-api/deploy/deploy.py
```

`deploy/deploy.py` installs the current `argos_gps` on pi0805 and pi2305: it
copies the modules, removes ones no longer in the source, rotates the credential
the two Pis use with each other, and restarts `argos-gps-api`. Each phone's own
API token is not changed. Replaced files are kept on the Pi under
`~/.local/state/argos-team/<time>/`.

## Team GPS over Tailscale

pi0805 (Rider 1) and pi2305 (Rider 2) are paired so each phone can show the
other rider. The code is `argos_gps/team.py`.

pi2305 replaces pi2304 for Rider 2 and iPhone23 from 2026-10-12. Its phone
API listens only at `100.64.10.3:8766`, with its own owner token in
`~/.config/argos-gps/api-token`. The two active Pis use a newly generated peer
credential; the owner tokens remain separate and are not changed by peer
deployment.

Private configuration on each Pi is `~/.config/argos-gps/team.json` (mode 0600):
`peer_id`, `peer_name`, fixed Tailscale `peer_url`, `peer_token`. Never commit
this file. The prototype pairs exactly these two riders; it does not
discover or enroll others.

- Owner token: GET `/v1/team`; POST `/v1/team` with JSON `enabled` boolean,
  `session` string and increasing `sequence` integer.
- Dedicated peer token: GET `/v1/team/position` only; no owner API access.
- A phone's viewing lease defaults off after an API restart and expires after 15
  seconds without a renewal. Sequence checks prevent delayed requests from
  undoing a newer off. The Pi remembers up to 128 sessions in memory. When
  full it reuses the oldest slot only after 30 seconds of inactivity in that
  session. A burst of 128 recent sessions can temporarily block new sessions.
- Since 2026-10-12 each Pi always gives its fix to the paired Pi, with no phone
  open; the lease only gates what a Pi returns to its own phone. No stale,
  missing or invalid GPS is published. No coordinates are logged or stored by
  this feature. Responses use `Cache-Control: no-store`.

The position comes from the Pi's local GPSD (`?POLL`,
https://gpsd.io/gpsd_json.html#_poll), the same feed `argos-sensor-stream`
reads. It accepts exactly one receiver with mode 2/3, valid coordinates and a
GPS timestamp no older than three seconds. The receiving Pi checks the age
both as sent and with request time added. Invalid or expired reports carry no
position.
Pi clocks must agree with UTC. There is no stored-GPS fallback: the Pi keeps no
GPS database.

The iPhone turns sharing off in the background. A GPS lock is required for map
markers. Live outdoor teammate coordinates remain to be verified: on 2026-10-10
both Pis exchanged sharing state but returned `waiting_for_gps`.

## UWB distance

The Pi API returns no UWB. The iPhone takes the range to the paired radio from
the UDP phone feed that `argos-sensor-stream` pushes
(`devices/pi/docs/STREAM.md`). No GPS-derived substitute is labelled UWB.

## Removed features

Route calculation, ride matching, file import and the SQLite ride store were
removed on 2026-10-12; `/v1/route`, `/v1/state` and `/v1/rides` return 404. Map
matching runs on the Mac (`server/ingest/MATCHED.md`).

`/v1/telemetry` and `/v1/lora` were removed the same day and return 404. The
iOS Telemetry screen is filled only from the UDP phone feed that
`argos-sensor-stream` pushes (`devices/pi/docs/STREAM.md`); sensor status for
people is `argosctl status` on the Pi. The old
`~/.local/share/argos-gps/gps.sqlite3` files are no longer on the Pis.

## HTTP contract

Send `Authorization: Bearer YOUR_TOKEN` for a LAN install. All GET responses are
JSON with `Cache-Control: no-store`. No CORS is enabled. The only write is the
viewing lease on `POST /v1/team`.

| Endpoint | Response |
|---|---|
| `GET /v1/team` | Team sharing state and the peer's position while this phone holds a lease (no UWB: the phone reads it from the UDP feed) |
| `POST /v1/team` | This phone's viewing lease `{session, sequence, enabled}` |
| `GET /v1/team/position` | This rider's position for the paired Pi, always shared (no phone needed); needs the team credential |

## Tests

```sh
python3 -m unittest discover -s tests -v
```

These cover team sharing rules and actual HTTP requests with authorization.

Rear-radar, UWB and LoRa readings do not pass through this API: the sensor
stream pushes them to the phone over UDP (see `devices/pi/ARCHITECTURE.md`).
