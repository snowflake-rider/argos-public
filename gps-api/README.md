# Argos Pi API for the rider's phone

A small Python 3.10+ service on each Pi for the native iPhone app: team
position sharing and the rear-radar snapshot. Uses only the Python standard
library. It stores nothing: since 2026-10-12 it has no database, file import,
ride history, routing or matching. GPS history lives in Mac PostgreSQL and the
iPhone reads ride history from the central API.

## Local development

From `gps-api`:

```sh
python3 -m argos_gps
```

The default listener is loopback, port 8766.

## Raspberry Pi installation

Copy `gps-api` to the Pi. Run as the user that runs the Argos sensor services:

```sh
sh gps-api/deploy/install.sh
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

## Removed features

Route calculation, ride matching, file import and the SQLite ride store were
removed on 2026-10-12; `/v1/route`, `/v1/state` and `/v1/rides` return 404. Map
matching runs on the Mac (`mac-server/ingest/MATCHED.md`).

`/v1/telemetry` and `/v1/lora` were removed the same day and return 404. The
iOS Telemetry screen is filled only from the UDP phone feed that
`argos-sensor-stream` pushes (`argos-pi/docs/STREAM.md`); sensor status for
people is `argosctl status` on the Pi. Existing
`~/.local/share/argos-gps/gps.sqlite3` files on the Pis are old data that
nothing reads any more.

## HTTP contract

Send `Authorization: Bearer YOUR_TOKEN` for a LAN install. All GET responses are
JSON with `Cache-Control: no-store`. No CORS is enabled. Mutations return 405.

| Endpoint | Response |
|---|---|
| `GET /v1/team` | Team sharing state and the peer's position while this phone holds a lease (no UWB: the phone reads it from the UDP feed) |
| `POST /v1/team` | This phone's viewing lease `{session, sequence, enabled}` |
| `GET /v1/team/position` | This rider's position for the paired Pi, always shared (no phone needed); needs the team credential |
| `GET /v1/rear-radar` | The local radar receiver snapshot (see below) |

## Tests

```sh
python3 -m unittest discover -s tests -v
```

These cover team sharing rules, the radar forward and actual HTTP requests
with authorization.

## Rear radar for the iPhone

`GET /v1/rear-radar` uses the same bearer authentication as the GPS endpoints.
It forwards the existing local radar receiver snapshot from
`http://127.0.0.1:8768/v1/rear-radar` with a one-second timeout and a 16 KiB
response limit. No caller credentials are sent to the loopback service.
Receiver failure returns HTTP 503 with UNKNOWN status and no targets. The
receiver's disconnected, waiting, missing-sensor and stale snapshots are
preserved; consumers must still check freshness before displaying targets.
The radar service's listener remains loopback-only and acquisition is unchanged.
